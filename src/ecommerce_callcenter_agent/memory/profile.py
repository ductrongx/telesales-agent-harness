"""L4 for profile facts: read the current row, decide the op, build the write.

This is the layer the design calls *Domain Decision*, and it is deliberately code with no
model in it. The decision is a function of three things only — the stored row, the proposed
value, and the business date — so the same turn replayed twice decides the same way, which is
what makes ``memory_writes`` assertable in the evaluation harness.

The comparison key is the **pair** ``(canonical(value), confirmation_status)``, never the value
alone. The most common shape in this business is a customer stating a value and then
confirming that same value a turn later; comparing values alone collapses that into a no-op
and eats the promotion, and ``confirmed`` is the precondition for acting on a fact at all.
That is why ``write_key`` hashes the confirmation status too: without it the unique index would
turn the promotion into a duplicate.

What this module does **not** do: it does not decide whether the candidate was allowed in.
Verifying the subject, filtering forbidden data and supplying ``customer_ref`` all belong to
admission (L3), which needs session trust that never crosses the MCP boundary. Two guards are
duplicated here on purpose — an unknown key and a value of the wrong type are refused again,
because a repair script or a second caller does not pass through L3 and a malformed fact is a
graded failure rather than a crash.
"""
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

#: How far the customer went, as an order. ``disputed`` sits *below* ``stated`` rather than
#: outside the scale: the customer denied the value, so re-stating it is a step back up and
#: not a fresh claim. ``inferred`` is absent because it never reaches a stored fact.
_CONFIRMATION_RANK: dict[ConfirmationStatus, int] = {
    ConfirmationStatus.DISPUTED: 0,
    ConfirmationStatus.STATED: 1,
    ConfirmationStatus.CONFIRMED: 2,
}


def canonical_value(value: Any) -> str:
    """A stable text form of a value, for comparison and hashing only.

    Never stored in place of the value. Strings are NFKC-folded and case-folded so that
    ``"Xanh"`` confirming an earlier ``"xanh"`` is recognised as the same value being
    confirmed, not as a different value replacing it. Objects are serialised with sorted keys
    so that two dicts that differ only in insertion order hash alike.
    """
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
    """Content identity for one write.

    Includes ``confirmation_status`` because a promotion carries the same value: leaving it
    out would make the promotion collide with the row it is promoting and be silently
    discarded as a duplicate. Includes the turn so that the same fact stated in two different
    turns is two writes, which is what the trace's ``source`` field has to point at.
    """
    material = "\u001f".join([
        customer_ref, canonical_key, canonical_value(value),
        str(confirmation_status), source_turn_ref or "",
    ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProfileDecision:
    """What L4 decided, and the write that carries it out.

    ``command`` is ``None`` for every decision that writes nothing. That is three different
    outcomes with three different meanings, so they are not merged: ``NO_OP`` means the store
    already says this, ``DEFER`` means ask again before overwriting, and ``REJECT`` means this
    never belonged in memory.
    """

    op: WriteOp
    reason_code: str | None = None
    command: WriteCommand | None = None
    current: ProfileFact | None = None

    @property
    def writes(self) -> bool:
        return self.command is not None


#: Keys whose value is a product *name*, where one naming can be a less precise version of
#: another. Deliberately a short list rather than a rule for every string key: a size, a
#: colour or a payment method has no general/specific relation, and treating one as though it
#: did would silently refuse a real change.
NAMED_OBJECT_KEYS = frozenset({"need.product_interest"})

#: NFD leaves "đ" alone -- it is its own letter, not a d with a diacritic -- so without this
#: "Giày" and "giay" compare as different words.
_DSTROKE = str.maketrans({"đ": "d", "Đ": "d"})


def _words(value: Any) -> frozenset[str]:
    """The words of a product name, accent- and case-insensitive."""
    if not isinstance(value, str):
        return frozenset()
    folded = unicodedata.normalize("NFD", value.translate(_DSTROKE)).lower()
    stripped = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return frozenset(word for word in re.split(r"[^0-9a-z]+", stripped) if word)


def is_generic_restatement(canonical_key: str, stored: Any, proposed: Any) -> bool:
    """Is the proposed value the same object named less precisely?

    Decided by word containment, not by length: "giày" is every word of itself inside "Giày
    sneaker Urban Classic", while "Giày sneaker Road Runner" is a different product however
    many words it shares. Length would also make "XL" replace "L" meaningless and would fire
    on numbers, which is why this is scoped to ``NAMED_OBJECT_KEYS``.

    The relation is one-directional on purpose. A *more* specific later mention is allowed
    through to supersede -- learning the exact model is an improvement, and the evidence for
    it travels with the new row.
    """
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

    # ------------------------------------------------------------------ reads

    def current_fact(self, customer_ref: str, canonical_key: str) -> ProfileFact | None:
        """The one row that currently occupies this key, stale or not.

        Stale rows are returned, because a stale value is what tells the agent to re-confirm
        rather than to ask as if nothing had been said. A query that filtered them would leave
        the ``must_not_ask`` projection with nothing to work from.
        """
        rows = self._store.load_profile(ProfileQuery(
            customer_ref=customer_ref, call_date=self._clock.call_date,
            canonical_keys=frozenset({canonical_key})))
        return rows[0] if rows else None

    def current_facts(self, customer_ref: str) -> tuple[ProfileFact, ...]:
        return self._store.load_profile(ProfileQuery(
            customer_ref=customer_ref, call_date=self._clock.call_date))

    # ------------------------------------------------------------------ L4

    def decide(self, *, customer_ref: str, canonical_key: str, value: Any,
               confirmation_status: ConfirmationStatus, provenance: Provenance,
               times: BusinessTime, operation_id: str,
               evidence: tuple[dict, ...] = (),
               btc_call_ref: str | None = None) -> ProfileDecision:
        """Choose between create, promote, supersede, no-op, defer and reject."""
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
            if proposed_rank <= stored_rank:
                # Includes the case the design calls out explicitly: a later ``stated`` does
                # not demote a ``confirmed`` value back down.
                return ProfileDecision(WriteOp.NO_OP, "already_known", current=current)
            return self._revise(WriteOp.PROMOTE, spec, customer_ref, value,
                                confirmation_status, provenance, times, operation_id,
                                evidence, btc_call_ref, current)

        if is_generic_restatement(spec.canonical_key, current.value, value):
            # The customer naming the same thing less precisely is not a change of mind.
            # Observed: "Giày sneaker Urban Classic" was replaced by the bare word "giày",
            # because the only protection here was for *confirmed* values and both of these
            # were merely stated. The specific name survives; the mention adds nothing to
            # supersede with.
            return ProfileDecision(WriteOp.NO_OP, "generic_restatement", current=current)

        if (current.confirmation_status is ConfirmationStatus.CONFIRMED
                and current.is_fresh_at(self._clock.call_date)
                and confirmation_status is not ConfirmationStatus.CONFIRMED):
            # A value the customer confirmed is not overwritten by one they merely mentioned.
            # The turn asks them which is right, and the candidate comes back confirmed.
            return ProfileDecision(WriteOp.DEFER, "conflict_with_confirmed", current=current)

        return self._revise(WriteOp.SUPERSEDE, spec, customer_ref, value,
                            confirmation_status, provenance, times, operation_id,
                            evidence, btc_call_ref, current)

    def dispute(self, *, customer_ref: str, canonical_key: str, provenance: Provenance,
                times: BusinessTime, operation_id: str,
                btc_call_ref: str | None = None) -> ProfileDecision:
        """Record that the customer denied the stored value, keeping the value itself.

        A separate entry point rather than a branch of :meth:`decide`, because a denial is not
        a proposed value: there is nothing to extract. ``decide`` would see the same value at
        a lower confirmation and correctly answer no-op, which is why a dispute cannot arrive
        that way.

        The value stays in the row. Deleting it would invite the agent to ask the same
        question as if nothing had been said, while using it would contradict the customer —
        ``is_usable_as_current`` is what keeps it retrievable and unusable at once.

        Carries ``WriteOp.PROMOTE`` because that op means "same value, different confirmation,
        nothing replaced", which is structurally this case; the name only describes the
        commoner direction. Renaming it touches the approved op vocabulary and the BTC
        projection, so it is a reviewed change rather than one made here.
        """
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
        """Persist a decision that writes, or return ``None`` for one that does not.

        Deciding and writing stay separate calls so a caller can log, project or inspect the
        decision without having committed it — the evaluation adapter needs exactly that.
        """
        if decision.command is None:
            return None
        return self._store.apply(decision.command)

    def reconcile(self, **kwargs):
        """Decide and write in one step, returning ``(decision, receipt_or_None)``."""
        decision = self.decide(**kwargs)
        return decision, self.apply(decision)

    # ------------------------------------------------------------------ builders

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
            # Derived from the write key, so replaying a turn produces the same identifier
            # instead of a second row that only the unique index catches.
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
            # TTL runs from the business date the fact took effect, not from the moment the
            # row was written: a scenario replayed next month must expire on the same day.
            valid_until=spec.valid_until(times.effective_at),
            revision=revision,
            supersedes_fact_id=supersedes,
            privacy_class=spec.privacy_class,
            retention_policy=spec.retention_policy,
            evidence_refs=tuple(item["evidence_id"] for item in evidence),
            write_key=write_key,
            registry_version=keys.REGISTRY_VERSION)
