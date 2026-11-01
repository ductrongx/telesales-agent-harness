"""Projections to the evaluation contracts. Built by code, never asserted by a model.

Two outputs, graded two different ways, and the difference decides their shape:

* ``facts_used`` feeds ``context_carryover_rate``, which is a **set intersection** against the
  scenario's ``must_carry_over``. So the names must be the flat export names, with no scope
  prefix: ``room_area_m2``, never ``trait.room_area_m2``. A prefixed name does not fail
  loudly, it simply does not match, and the score comes out lower with nothing to point at.
* ``memory_writes`` feeds ``memory_checks``, which looks for the expected value as a
  **substring** of the serialised writes. So the value has to go in as the value, not as a
  description of it, and it must already be free of raw identifiers — the admission gate is
  what guarantees that, and a test here asserts it rather than assuming it.

``source`` is assembled here and only here. The ledger stores the call locator and the turn
ordinal in separate columns precisely so that the joined ``"call_1#turn3"`` string exists in
one place; a stored joined string invites being joined a second time.
"""
from __future__ import annotations

import json
from typing import Iterable

from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.models import WriteOp, WriteReceipt


def trace_source(btc_call_ref: str | None, btc_turn_ordinal: int | None) -> str | None:
    """``"call_1#turn3"``, or ``None`` when either half is missing.

    Returning ``None`` rather than a half-built locator: ``"call_1#turnNone"`` would point a
    grader at a turn that does not exist, which is worse than admitting the write cannot be
    located in the trace.
    """
    if not btc_call_ref or btc_turn_ordinal is None:
        return None
    return f"{btc_call_ref}#turn{btc_turn_ordinal}"


def memory_writes_from(store, receipts: Iterable[WriteReceipt]) -> list[dict]:
    """Project committed writes to ``trace_log.memory_writes``.

    Takes receipts rather than decisions, because a decision is an intention: only a receipt
    says the row is actually there. A no-op, a defer and a conflict all produce no entry, and
    that absence is itself graded — a replayed turn inventing a second ``set`` would read as
    memory having changed when it did not.
    """
    operation_ids = tuple(receipt.operation_id for receipt in receipts)
    entries: list[dict] = []
    for row in store.load_write_projections(operation_ids):
        trace_op = WriteOp(row["op"]).btc_trace_op()
        if trace_op is None or row["btc_export_key"] is None:
            # No trace op, or the write was an episode or journey row rather than a fact.
            # memory_writes is about facts; events are visible through the brief instead.
            continue
        entries.append({
            "key": row["btc_export_key"],
            "value": json.loads(row["value_json"]),
            "op": trace_op,
            "source": trace_source(row["btc_call_ref"], row["btc_turn_ordinal"]),
            "customer_id": row["customer_ref"],
        })
    return entries


def facts_used_from(manifest: Iterable) -> list[str]:
    """Project a recall manifest to ``trace_log.facts_used``.

    Restricted to slots the registry marks as carry-over, and deliberately so. Three slots —
    ``budget_vnd``, ``has_children``, ``payment`` — appear only in ``must_not_ask``: they have
    to be *known* so the agent does not ask openly, but claiming them as carried over asserts
    something the scenario never asked for.

    On this tool set ``facts_used`` is the only route to carry-over credit at all: the grader
    also counts tool argument names, and none of the eleven carry-over slots matches an
    argument of the four commerce read tools. ``variant_sku`` is not the ``sku`` argument.
    """
    seen: list[str] = []
    for item in manifest:
        name = getattr(item, "btc_export_key", None)
        if name and keys.is_exportable_as_carry_over(name) and name not in seen:
            seen.append(name)
    return seen
