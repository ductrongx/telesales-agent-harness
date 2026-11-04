"""Projections to the evaluation contracts."""
from __future__ import annotations

import json
from typing import Iterable

from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.models import WriteOp, WriteReceipt


def trace_source(btc_call_ref: str | None, btc_turn_ordinal: int | None) -> str | None:
    '''"call_1#turn3", or None when either half is missing.'''
    if not btc_call_ref or btc_turn_ordinal is None:
        return None
    return f"{btc_call_ref}#turn{btc_turn_ordinal}"


def memory_writes_from(store, receipts: Iterable[WriteReceipt]) -> list[dict]:
    """Project committed writes to trace_log.memory_writes."""
    operation_ids = tuple(receipt.operation_id for receipt in receipts)
    entries: list[dict] = []
    for row in store.load_write_projections(operation_ids):
        trace_op = WriteOp(row["op"]).btc_trace_op()
        if trace_op is None or row["btc_export_key"] is None:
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
    """Project a recall manifest to trace_log.facts_used."""
    seen: list[str] = []
    for item in manifest:
        name = getattr(item, "btc_export_key", None)
        if name and keys.is_exportable_as_carry_over(name) and name not in seen:
            seen.append(name)
    return seen
