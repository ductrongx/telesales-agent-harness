"""Stable identity for one write proposal.

``candidate_id`` used to be ``cand-{turn_id}-{canonical_key}``, which assumes a turn
offers at most one value per key. A customer who says "khong lay mau den nua, cho anh
mau trang" breaks that assumption: perception returns two ``color`` entities, both
became ``need.color`` candidates carrying the *same* id, and both were written. The
second overwrote the first, so the value the customer had just rejected ended up
current -- decided by nothing but the order the entities came back in.

Two identities are in play here and they are not the same thing:

* **this identity** names one concrete write proposal, so it must include the value --
  two different values in one turn are two different proposals,
* :func:`~ecommerce_callcenter_agent.memory.outbox.semantic_key` names a *place* in
  what is known about a customer, so it must exclude the value -- every change of
  colour has to update the one logical memory rather than add another.

Content-addressed rather than ordinal, which matters for retries. With a positional
index, re-running a turn whose entities came back in a different order would hand an
operation id to a different payload; the ledger catches that as an
``IdempotencyConflict``, so nothing is corrupted, but a legitimate retry fails. A hash
of the content is the same id for the same proposal however it was ordered.

``polarity`` is part of the identity because choosing a value and rejecting it are
different proposals about the same key, and collapsing them would reintroduce exactly
the collision this module exists to remove.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

#: The proposal asserts the value as the customer's current choice.
ASSERT = "assert"
#: The proposal retracts the value: it was rejected, and must not become current.
RETRACT = "retract"

_LENGTH = 16


def normalized_value(value: Any) -> str:
    """A value's canonical text for identity purposes.

    Case- and whitespace-folded, so one value written two ways is one proposal. Accents
    are kept: this catalog distinguishes "trang" from the accented spelling a customer
    uses, and folding them would merge two proposals that are genuinely different.

    Type-tagged, because the payload distinguishes types and this identity must
    distinguish whatever the payload does. ``38`` and ``"38"`` are the same intent but
    not the same write -- admission rejects one of them as a type mismatch -- so giving
    them one id would mean a retry that typed the value differently reused an operation
    id for a different payload, which the ledger refuses as an ``IdempotencyConflict``.
    """
    if value is None:
        return "none:"
    if isinstance(value, str):
        return "str:" + " ".join(value.split()).casefold()
    if isinstance(value, bool):
        return "bool:true" if value else "bool:false"
    if isinstance(value, (int, float)):
        return f"num:{value!r}"
    return "json:" + json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def candidate_identity(*, session_ref: str, turn_ref: str, target: str,
                       canonical_key: str | None = None, value: Any = None,
                       polarity: str = ASSERT, scope: str | None = None,
                       subject_ref: str | None = None,
                       discriminator: str | None = None) -> str:
    """The id for one write proposal, stable across retries and entity ordering.

    ``session_ref`` is included rather than a customer reference because a candidate is
    built before admission resolves the subject. It is sufficient for separation: a
    session belongs to one caller, so two callers sharing a phone number are already in
    different sessions and cannot collide here.

    ``discriminator`` carries a producer's own distinguishing material -- a tool call
    reference, for instance -- for candidates whose identity is not a key/value pair.
    """
    material = "\x1f".join((
        session_ref or "", turn_ref or "", target or "",
        canonical_key or "", normalized_value(value), polarity or ASSERT,
        scope or "", subject_ref or "", discriminator or "",
    ))
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:_LENGTH]
    # The readable prefix is kept: these ids appear in ledgers, audit rows and traces
    # that people read, and an opaque hash alone makes a turn's history unreadable.
    label = canonical_key or target
    return f"cand-{turn_ref}-{label}-{digest}"
