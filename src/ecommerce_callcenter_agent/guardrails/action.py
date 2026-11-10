"""Execution admission and existing control/tool authorization rules."""
import asyncio
from collections import Counter
from dataclasses import dataclass

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.tools.mcp_client import TRUSTED_ARGS



MAX_TOOL_ROUNDS = 4
CONTROL_ROUTES = {
    "route_identity": "identity",
    "route_retrieval": "retrieval",
}


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    code: str | None = None


def check_order_quote(call: dict, state: AgentState) -> GuardDecision:
    """Require current order-level quote evidence for multi-unit line orders."""
    if call.get("name") != "order_create":
        return GuardDecision(True)
    args = call.get("args") or {}
    lines = args.get("lines")
    if lines is None:
        qty = args.get("qty", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            return GuardDecision(False, "invalid_arguments")
        return (GuardDecision(False, "order_level_quote_requires_lines")
                if qty >= 2 else GuardDecision(True))
    if not isinstance(lines, list) or not lines:
        return GuardDecision(False, "invalid_arguments")
    quantity = 0
    submitted: Counter = Counter()
    for line in lines:
        if not isinstance(line, dict):
            return GuardDecision(False, "invalid_arguments")
        sku, price, qty = line.get("sku"), line.get("price_vnd"), line.get("qty", 1)
        if (not isinstance(sku, str) or not sku
                or not isinstance(price, int) or isinstance(price, bool) or price < 0
                or not isinstance(qty, int) or isinstance(qty, bool) or qty < 1):
            return GuardDecision(False, "invalid_arguments")
        quantity += qty
        submitted[(sku, price)] += qty
    from ecommerce_callcenter_agent.agent.working import quote_status
    status, _ = quote_status(state)
    snapshot = state.get("quote_snapshot") or {}
    if status != "valid":
        return GuardDecision(False, "quote_required")
    if quantity >= 2 and snapshot.get("source_tool") != "pricing_quote_order":
        return GuardDecision(False, "order_level_quote_required")
    basket: Counter = Counter()
    for line in snapshot.get("cart_snapshot") or []:
        if not isinstance(line, dict) or not isinstance(line.get("sku"), str):
            return GuardDecision(False, "quote_price_mismatch")
        qty = line.get("qty", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            return GuardDecision(False, "quote_price_mismatch")
        basket[line["sku"]] += qty
    submitted_basket = Counter()
    for line in lines:
        submitted_basket[line["sku"]] += line.get("qty", 1)
    if submitted_basket != basket:
        return GuardDecision(False, "quote_price_mismatch")
    expected: Counter = Counter()
    for unit in snapshot.get("quotes") or []:
        if (not isinstance(unit, dict) or not isinstance(unit.get("sku"), str)
                or not isinstance(unit.get("final_price_vnd"), int)
                or isinstance(unit.get("final_price_vnd"), bool)):
            return GuardDecision(False, "quote_price_mismatch")
        expected[(unit["sku"], unit["final_price_vnd"])] += 1
    if submitted != expected:
        return GuardDecision(False, "quote_price_mismatch")
    return GuardDecision(True)

def execution_allowed(state: AgentState, context: LLMContext | None) -> bool:
    return (context is not None and state["owner"] == "agent" and
            (context.owner_guard is None or context.owner_guard()))


def remaining_time(context: LLMContext) -> float | None:
    remaining = context.deadline - asyncio.get_running_loop().time() if context.deadline else None
    if remaining is not None and remaining <= 0:
        raise TimeoutError("Turn deadline exceeded")
    return remaining


def check_control_batch(calls: list, invalid: list) -> GuardDecision:
    controls = [call for call in calls if call["name"] in CONTROL_ROUTES]
    if not controls and not any(call["name"] in CONTROL_ROUTES for call in invalid):
        return GuardDecision(True)
    if len(calls) == 1 and not invalid and len(controls) == 1:
        args = calls[0]["args"]
        if set(args) == {"reason"} and isinstance(args["reason"], str) and args["reason"].strip():
            return GuardDecision(True)
    return GuardDecision(False, "invalid_control_batch")


def check_tool_call(call: dict, specs: dict) -> GuardDecision:
    code = call.get("error")
    if call["name"] not in specs:
        code = "tool_not_allowed"
    elif isinstance(call["args"], dict) and TRUSTED_ARGS.intersection(call["args"]):
        code = "trusted_argument_requires_context"
    return GuardDecision(code is None, code)
