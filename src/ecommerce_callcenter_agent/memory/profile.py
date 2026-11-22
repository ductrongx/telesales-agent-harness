"""L4 for profile facts: read the current row, decide the op, build the write."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.keys import KeySpec
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, LifecycleStatus, ProfileFact, Provenance, WriteOp,
    turn_ordinal,
)
from ecommerce_callcenter_agent.memory.store import MemoryStore, ProfileQuery, WriteCommand

_CONFIRMATION_RANK: dict[ConfirmationStatus, int] = {
    ConfirmationStatus.DISPUTED: 0,
    ConfirmationStatus.STATED: 1,
    ConfirmationStatus.CONFIRMED: 2,
}


def canonical_value(value: Any) -> str:
    """A stable text form of a value, for comparison and hashing only."""
    return json.dumps(_fold(value), sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def _fold(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFKC", value).strip().casefold()
    if isinstance(value, dict):
        return {key: _fold(item) for key, item in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_fold(item) for item in value]
    return value


def make_write_key(customer_ref: str, canonical_key: str, value: Any,
                   confirmation_status: ConfirmationStatus,
                   source_turn_ref: str | None) -> str:
    """Content identity for one write."""
    material = "\u001f".join([
        customer_ref, canonical_key, canonical_value(value),
        str(confirmation_status), source_turn_ref or "",
    ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProfileDecision:
    """What L4 decided, and the write that carries it out."""

    op: WriteOp
    reason_code: str | None = None
    command: WriteCommand | None = None
    current: ProfileFact | None = None

    @property
    def writes(self) -> bool:
        return self.command is not None


NAMED_OBJECT_KEYS = frozenset({"need.product_interest", "need.product_advised"})
_DSTROKE = str.maketrans({"đ": "d", "Đ": "d"})


def _words(value: Any) -> frozenset[str]:
    """The words of a product name, accent- and case-insensitive."""
    if not isinstance(value, str):
        return frozenset()
    folded = unicodedata.normalize("NFD", value.translate(_DSTROKE)).lower()
    stripped = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return frozenset(word for word in re.split(r"[^0-9a-z]+", stripped) if word)


def _retracts(retracts: tuple[Any, ...], current: Any) -> bool:
    """Whether this turn explicitly rejected the value that is currently stored.

    Compared through the same normalisation the write identity uses, so "Den" and "den"
    are the one value here as well.
    """
    if not retracts:
        return False
    from ecommerce_callcenter_agent.memory.identity import normalized_value

    target = normalized_value(current)
    return any(normalized_value(item) == target for item in retracts)


def is_generic_restatement(canonical_key: str, stored: Any, proposed: Any) -> bool:
    """Is the proposed value the same object named less precisely?"""
    if canonical_key not in NAMED_OBJECT_KEYS:
        return False
    old, new = _words(stored), _words(proposed)
    if not old or not new or old == new:
        return False
    return new < old


class ProfileService:
    """Reconciles proposed profile facts against what is stored."""

    def __init__(self, store: MemoryStore, clock: BusinessClock) -> None:
        self._store = store
        self._clock = clock


    def current_fact(self, customer_ref: str, canonical_key: str) -> ProfileFact | None:
        """The one row that currently occupies this key, stale or not."""
        rows = self._store.load_profile(ProfileQuery(
            customer_ref=customer_ref, call_date=self._clock.call_date,
            canonical_keys=frozenset({canonical_key})))
        return rows[0] if rows else None

    def current_facts(self, customer_ref: str) -> tuple[ProfileFact, ...]:
        return self._store.load_profile(ProfileQuery(
            customer_ref=customer_ref, call_date=self._clock.call_date))


    def decide(self, *, customer_ref: str, canonical_key: str, value: Any,
               confirmation_status: ConfirmationStatus, provenance: Provenance,
               times: BusinessTime, operation_id: str,
               evidence: tuple[dict, ...] = (),
               btc_call_ref: str | None = None,
               retracts: tuple[Any, ...] = ()) -> ProfileDecision:
        """Choose between create, promote, supersede, no-op, defer and reject.

        ``retracts`` are values the same turn explicitly rejected. A merely stated value
        must not overwrite a confirmed one -- that guard stops a passing mention
        rewriting a settled choice -- but a customer who says "khong lay mau den nua,
        cho anh mau trang" has not passingly mentioned anything: they named the stored
        value and refused it. Without this, such a turn deferred, so a change of mind
        could never land and the old value stayed current across every later call.
        """
        spec = keys.spec_for_canonical(canonical_key)
        if spec is None:
            return ProfileDecision(WriteOp.REJECT, "key_not_in_registry")
        if confirmation_status is ConfirmationStatus.INFERRED:
            return ProfileDecision(WriteOp.REJECT, "inferred_value")
        if not keys.accepts_source(spec, provenance.source_kind):
            return ProfileDecision(WriteOp.REJECT, "source_kind_not_allowed")
        if keys.declared_type(value) != spec.value_type:
            return ProfileDecision(WriteOp.REJECT, "value_type_mismatch")

        current = self.current_fact(customer_ref, canonical_key)
        if current is None:
            return self._create(spec, customer_ref, value, confirmation_status,
                                provenance, times, operation_id, evidence, btc_call_ref)

        same_value = canonical_value(current.value) == canonical_value(value)
        proposed_rank = _CONFIRMATION_RANK[confirmation_status]
        stored_rank = _CONFIRMATION_RANK[current.confirmation_status]

        if same_value:
            if (not current.is_fresh_at(self._clock.call_date)
                    and times.effective_at > current.times.effective_at):
                return self._revise(WriteOp.SUPERSEDE, spec, customer_ref, value,
                                    confirmation_status, provenance, times, operation_id,
                                    evidence, btc_call_ref, current)
            if proposed_rank <= stored_rank:
                return ProfileDecision(WriteOp.NO_OP, "already_known", current=current)
            return self._revise(WriteOp.PROMOTE, spec, customer_ref, value,
                                confirmation_status, provenance, times, operation_id,
                                evidence, btc_call_ref, current)

        if is_generic_restatement(spec.canonical_key, current.value, value):
            return ProfileDecision(WriteOp.NO_OP, "generic_restatement", current=current)

        if (current.confirmation_status is ConfirmationStatus.CONFIRMED
                and current.is_fresh_at(self._clock.call_date)
                and confirmation_status is not ConfirmationStatus.CONFIRMED
                and not _retracts(retracts, current.value)):
            return ProfileDecision(WriteOp.DEFER, "conflict_with_confirmed", current=current)

        return self._revise(WriteOp.SUPERSEDE, spec, customer_ref, value,
                            confirmation_status, provenance, times, operation_id,
                            evidence, btc_call_ref, current)

    def dispute(self, *, customer_ref: str, canonical_key: str, provenance: Provenance,
                times: BusinessTime, operation_id: str,
                btc_call_ref: str | None = None) -> ProfileDecision:
        """Record that the customer denied the stored value, keeping the value itself."""
        spec = keys.spec_for_canonical(canonical_key)
        if spec is None:
            return ProfileDecision(WriteOp.REJECT, "key_not_in_registry")
        current = self.current_fact(customer_ref, canonical_key)
        if current is None:
            return ProfileDecision(WriteOp.NO_OP, "nothing_stored_to_dispute")
        if current.confirmation_status is ConfirmationStatus.DISPUTED:
            return ProfileDecision(WriteOp.NO_OP, "already_disputed", current=current)
        return self._revise(WriteOp.PROMOTE, spec, customer_ref, current.value,
                            ConfirmationStatus.DISPUTED, provenance, times, operation_id,
                            (), btc_call_ref, current)

    def apply(self, decision: ProfileDecision):
        """Persist a decision that writes, or return None for one that does not."""
        if decision.command is None:
            return None
        return self._store.apply(decision.command)

    def reconcile(self, **kwargs):
        """Decide and write in one step, returning ``(decision, receipt_or_None)``."""
        decision = self.decide(**kwargs)
        return decision, self.apply(decision)


    def _create(self, spec: KeySpec, customer_ref: str, value: Any,
                confirmation_status: ConfirmationStatus, provenance: Provenance,
                times: BusinessTime, operation_id: str, evidence: tuple[dict, ...],
                btc_call_ref: str | None) -> ProfileDecision:
        fact = self._build_fact(spec, customer_ref, value, confirmation_status, provenance,
                                times, revision=1, supersedes=None, evidence=evidence)
        return ProfileDecision(WriteOp.CREATE, command=WriteCommand(
            operation_id=operation_id, op=WriteOp.CREATE, customer_ref=customer_ref,
            write_key=fact.write_key, profile_fact=fact, evidence=evidence,
            btc_call_ref=btc_call_ref,
            btc_turn_ordinal=turn_ordinal(provenance.source_turn_ref)))

    def _revise(self, op: WriteOp, spec: KeySpec, customer_ref: str, value: Any,
                confirmation_status: ConfirmationStatus, provenance: Provenance,
                times: BusinessTime, operation_id: str, evidence: tuple[dict, ...],
                btc_call_ref: str | None, current: ProfileFact) -> ProfileDecision:
        fact = self._build_fact(spec, customer_ref, value, confirmation_status, provenance,
                                times, revision=current.revision + 1,
                                supersedes=current.fact_id, evidence=evidence)
        return ProfileDecision(op, command=WriteCommand(
            operation_id=operation_id, op=op, customer_ref=customer_ref,
            write_key=fact.write_key, profile_fact=fact, evidence=evidence,
            expected_revision=current.revision, supersedes_fact_id=current.fact_id,
            btc_call_ref=btc_call_ref,
            btc_turn_ordinal=turn_ordinal(provenance.source_turn_ref)),
            current=current)

    def _build_fact(self, spec: KeySpec, customer_ref: str, value: Any,
                    confirmation_status: ConfirmationStatus, provenance: Provenance,
                    times: BusinessTime, *, revision: int, supersedes: str | None,
                    evidence: tuple[dict, ...]) -> ProfileFact:
        write_key = make_write_key(customer_ref, spec.canonical_key, value,
                                   confirmation_status, provenance.source_turn_ref)
        return ProfileFact(
            fact_id=f"pf-{write_key[:32]}",
            customer_ref=customer_ref,
            canonical_key=spec.canonical_key,
            btc_export_key=spec.btc_export_key,
            value=value,
            value_type=spec.value_type,
            confirmation_status=confirmation_status,
            lifecycle_status=LifecycleStatus.ACTIVE,
            provenance=provenance,
            times=times,
            valid_until=spec.valid_until(times.effective_at),
            revision=revision,
            supersedes_fact_id=supersedes,
            privacy_class=spec.privacy_class,
            retention_policy=spec.retention_policy,
            evidence_refs=tuple(item["evidence_id"] for item in evidence),
            write_key=write_key,
            registry_version=keys.REGISTRY_VERSION)
