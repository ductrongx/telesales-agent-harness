"""L3: decide whether a candidate may enter memory, and supply what it could not.

This is the trust boundary. Everything above it is a proposal, including proposals a model
wrote; everything below it has a verified subject. Two properties make that true, and both are
structural rather than enforced by review:

* **The subject comes from resolved identity, never from the candidate.** ``MemoryCandidate``
  has no ``customer_ref`` field at all, so there is no payload for a model to put one in. This
  layer reads it from the identity the host resolved against CRM.
* **The write key is minted here.** Content identity is derived from the verified subject, so
  a candidate cannot aim its write at a key belonging to someone else's row.

Why this cannot move to the MCP server: it needs session trust — the vault, the resolved
identity — which exists only inside the harness process. Pushing admission across the tool
boundary would force the server to believe a ``customer_ref`` its caller sent it, which is the
single assumption this design is built to avoid.

A rejection is a normal outcome, not an error. It is recorded in ``admission_audit``, which
deliberately has no customer column: a candidate refused before identity resolved has no
subject to file under, and one refused for carrying forbidden data must not have that data
stored in order to explain why it was refused.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Literal

from ecommerce_callcenter_agent.guardrails.pii import TOKEN, safe_text
from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.models import (
    AdmissionDecision, AdmissionResult, ConfirmationStatus, MemoryCandidate, PrivacyClass,
    SourceKind,
)
from ecommerce_callcenter_agent.memory.profile import make_write_key

IdentityStatus = Literal["resolved", "unresolved", "not_found", "ambiguous", "error"]


@dataclass(frozen=True)
class SessionSubject:
    """The verified subject of a session, as the host resolved it.

    Constructed by the harness from identity state, never from anything a model produced.
    ``confirmed_slots`` holds the canonical keys the customer explicitly agreed to this
    session; it is the only route by which a candidate can reach ``confirmed``, which is why
    it lives here beside the identity rather than on the candidate.
    """

    status: IdentityStatus
    customer_ref: str | None = None
    confirmed_slots: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        if self.status == "resolved" and not (self.customer_ref or "").strip():
            raise ValueError("a resolved identity names its customer")
        if self.status != "resolved" and self.customer_ref:
            raise ValueError(
                "an unresolved identity has no customer; carrying one would attach memory "
                "to a guess")

    @property
    def is_resolved(self) -> bool:
        return self.status == "resolved" and bool(self.customer_ref)


class AdmissionGuard:
    """Admits, rejects or defers candidates, and records the two refusals."""

    def __init__(self, store, clock) -> None:
        self._store = store
        self._clock = clock

    def admit(self, candidate: MemoryCandidate,
              subject: SessionSubject) -> AdmissionResult:
        """Decide one candidate.

        Order matters. Identity is checked first because a candidate that cannot be attributed
        must not be inspected for policy and then half-processed; its outcome is ``defer``, not
        ``reject``, because nothing is wrong with it except that nobody knows whose it is yet.
        """
        if not subject.is_resolved:
            return self._refuse(candidate, AdmissionDecision.DEFER,
                                "identity_not_resolved")
        if candidate.target == "profile_fact":
            refusal = self._check_profile(candidate)
        else:
            refusal = self._check_event(candidate)
        if refusal is not None:
            return self._refuse(candidate, refusal[0], refusal[1])
        confirmation = self._confirmation_for(candidate, subject)
        return AdmissionResult(
            candidate_id=candidate.candidate_id,
            decision=AdmissionDecision.ACCEPT,
            customer_ref=subject.customer_ref,
            confirmation_status=confirmation,
            write_key=make_write_key(
                subject.customer_ref, candidate.canonical_key or candidate.candidate_id,
                candidate.value, confirmation, candidate.provenance.source_turn_ref))

    # ------------------------------------------------------------------ checks

    def _check_profile(
            self, candidate: MemoryCandidate
    ) -> tuple[AdmissionDecision, str] | None:
        spec = keys.spec_for_canonical(candidate.canonical_key or "")
        if spec is None:
            # Group 7 of the business spec is refused by there being nothing to store it as.
            # A denylist would have to be kept in step with the registry; an absent entry
            # cannot drift out of step with itself.
            return AdmissionDecision.REJECT, "key_not_in_registry"
        if candidate.proposed_confirmation is ConfirmationStatus.INFERRED:
            return AdmissionDecision.REJECT, "inferred_value"
        if not keys.accepts_source(spec, candidate.provenance.source_kind):
            return AdmissionDecision.REJECT, "source_kind_not_allowed"
        if keys.declared_type(candidate.value) != spec.value_type:
            return AdmissionDecision.REJECT, "value_type_mismatch"
        if spec.privacy_class is PrivacyClass.FORBIDDEN:
            return AdmissionDecision.REJECT, "privacy_forbidden"
        # Identifiers first, or an object holding both a stray field and a phone number
        # reaches the audit under the weaker of the two reasons.
        unsafe = self._check_payload_safety(candidate)
        if unsafe is not None:
            return unsafe
        if spec.allowed_fields and isinstance(candidate.value, dict):
            if set(candidate.value) - spec.allowed_fields:
                # The code names no field: the refused field is the thing not to record.
                return AdmissionDecision.REJECT, "value_field_not_allowed"
        return None

    def _check_event(
            self, candidate: MemoryCandidate
    ) -> tuple[AdmissionDecision, str] | None:
        if (candidate.provenance.source_kind is SourceKind.TOOL_RESULT
                and candidate.provenance.tool_call_ref is None):
            return AdmissionDecision.REJECT, "tool_event_without_call"
        return self._check_payload_safety(candidate)

    def _check_payload_safety(
            self, candidate: MemoryCandidate
    ) -> tuple[AdmissionDecision, str] | None:
        """Refuse a candidate whose value or payload carries an identifier or a mask token.

        A mask token is refused as firmly as a raw identifier. It means something only inside
        the session vault that minted it, so storing one leaves a value that is either
        meaningless later or resolvable by whoever still holds that vault — and the trace
        contract forbids it outright.
        """
        for text in _text_parts(candidate.value) + _text_parts(candidate.payload):
            if TOKEN.search(text):
                return AdmissionDecision.REJECT, "masked_token_in_value"
            try:
                safe_text(text)
            except ValueError:
                return AdmissionDecision.REJECT, "raw_identifier_in_value"
        return None

    def _confirmation_for(self, candidate: MemoryCandidate,
                          subject: SessionSubject) -> ConfirmationStatus:
        """Promote to ``confirmed`` only on evidence the host holds.

        The candidate asked for ``stated``; this is the one place that can answer with more,
        and it does so from ``confirmed_slots`` — what the customer actually agreed to — not
        from how definite the sentence sounded.
        """
        if (candidate.target == "profile_fact"
                and candidate.canonical_key in subject.confirmed_slots):
            return ConfirmationStatus.CONFIRMED
        return ConfirmationStatus.STATED

    # ------------------------------------------------------------------ refusals

    def _refuse(self, candidate: MemoryCandidate, decision: AdmissionDecision,
                reason_code: str) -> AdmissionResult:
        """Record the refusal without a subject and without the value that caused it."""
        self._store.record_admission(
            self._audit_id(candidate, reason_code), candidate.candidate_id,
            str(decision), reason_code,
            business_session_ref=candidate.provenance.source_session_ref,
            source_turn_ref=candidate.provenance.source_turn_ref,
            canonical_key=candidate.canonical_key)
        return AdmissionResult(
            candidate_id=candidate.candidate_id, decision=decision,
            reason_code=reason_code)

    @staticmethod
    def _audit_id(candidate: MemoryCandidate, reason_code: str) -> str:
        """Derived, so replaying a turn records the refusal once rather than once per retry."""
        material = f"{candidate.candidate_id}|{reason_code}"
        return f"aud-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:24]}"


def _text_parts(value: object) -> list[str]:
    """Every string anywhere inside a value, so a nested one cannot slip past the gate."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        parts: list[str] = []
        for key, item in value.items():
            parts.extend(_text_parts(key))
            parts.extend(_text_parts(item))
        return parts
    if isinstance(value, (list, tuple)):
        parts = []
        for item in value:
            parts.extend(_text_parts(item))
        return parts
    return []
