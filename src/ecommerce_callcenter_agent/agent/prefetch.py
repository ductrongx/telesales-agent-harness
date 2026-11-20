"""Read-tool calls the host issues before the model runs (design 6.4, 18.5.4).

Which products and prices a turn needs is often plain from the customer's words and the
stage. Asking the model to decide to look them up costs a round trip, so the host does it,
through exactly the path a model's call takes: every guard, the trace and the quote ledger
see the result as a tool result, and the verifier accepts it as a source.

Reads only. A prefetch can never create an order, change one, book a callback or transfer a
call, so the worst a wrong guess costs is one unneeded lookup.
"""
from __future__ import annotations

import os
import re
from uuid import uuid4

from ecommerce_callcenter_agent.agent.checkout import checkout_view, tool_events
from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
from ecommerce_callcenter_agent.agent.working import normalise, quote_status

PREFETCH_ENV = "SUDO_PREFETCH"
MAX_ORDER_SKUS = 3

PRICE_ASK = re.compile(
    r"\b(?:bao nhieu|gia sao|gia bn|nhieu tien|het bao nhieu|con (?:km|khuyen mai)|"
    r"khuyen mai|giam gia)\b")
STOCK_ASK = re.compile(r"\b(?:con hang|het hang|con khong|co san)\b")


def enabled() -> bool:
    return (os.environ.get(PREFETCH_ENV) or "").strip() == "1"


def _call(name: str, args: dict) -> dict:
    return {"id": f"call_{uuid4().hex}", "name": name, "args": args}


def _turn_sku(state: dict) -> str | None:
    """The product this turn is about: one the customer named now, else the one in focus."""
    turn_id = state.get("turn_id")
    for entity in (state.get("perception") or {}).get("entities") or []:
        if isinstance(entity, dict) and entity.get("name") == "sku" \
                and entity.get("source_turn_id") == turn_id and entity.get("value"):
            return str(entity["value"])
    focus = (checkout_view(state).get("focus") or {})
    return focus.get("parent_sku") or None


def _read_pair(sku: str, call_date: str) -> list[dict]:
    return [_call("pricing_get_quote", {"sku": sku, "on": call_date}),
            _call("inventory_check", {"sku": sku, "on": call_date})]


def _quoted_this_turn(state: dict, sku: str) -> bool:
    return any(event.get("name") == "pricing_get_quote" and event.get("ok")
               and event.get("turn_id") == state.get("turn_id")
               and (event.get("args") or {}).get("sku") == sku
               for event in tool_events(state))


def prefetch_plan(state: dict) -> list[dict]:
    """The read calls to issue before the model's first pass of this turn, or ``[]``."""
    if not enabled() or (state.get("orchestration") or {}).get("prefetched"):
        return []
    call_date = state["call_date"]
    flat = normalise(current_customer_message(state))
    sku = _turn_sku(state)
    stage = state.get("stage")

    plan: list[dict] = []
    if sku and (PRICE_ASK.search(flat) or STOCK_ASK.search(flat)):
        plan += _read_pair(sku, call_date)
    elif stage == "S5" and state.get("cart") and quote_status(state)[0] != "valid":
        lines = [{"sku": line["sku"], "qty": int(line.get("qty") or 1)}
                 for line in state["cart"] if line.get("sku")][:MAX_ORDER_SKUS]
        if lines:
            plan.append(_call("pricing_quote_order", {"lines": lines, "on": call_date}))
            for line in lines:
                plan.append(_call("inventory_check", {"sku": line["sku"], "on": call_date}))
    elif stage == "S3" and sku and not _quoted_this_turn(state, sku):
        plan += _read_pair(sku, call_date)
    return plan
