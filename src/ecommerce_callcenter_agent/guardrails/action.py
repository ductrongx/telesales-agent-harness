"""Execution admission and existing control/tool authorization rules."""
import asyncio
import os
from collections import Counter
from dataclasses import dataclass

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.tools.mcp_client import TRUSTED_ARGS



MAX_TOOL_ROUNDS = 3
#: A soft budget for one turn's tool loop, counted from the first orchestrator pass. It is
#: separate from ``turn_timeout`` (the hard stop, 120 s in an evaluation) because a turn that
#: has to finish within a few seconds needs to stop *planning* well before it is cut off.
#: 9 s, up from 6.5: one model call measures ~1.5 s (p50, DeepSeek Flash), so 6.5 s left room
#: for two rounds and turned away lookups -- and transfers -- the customer had asked for, while
#: the tools themselves take milliseconds. 9 s fits the three rounds MAX_TOOL_ROUNDS allows.
TURN_SOFT_BUDGET_S = float(os.environ.get("SUDO_TURN_BUDGET_S", "9"))
#: Time the final answer needs. The baseline measured an orchestrator call at 1.34 s on
#: average with no per-call p95 recorded, so this is a rounded-up estimate; set it from the
#: measured p95 once there is one.
R_FINAL_S = float(os.environ.get("SUDO_R_FINAL_S", "2.5"))
T_READ_S = 1.5     # timeout for one read tool
#: The dense policy search (Jina on CPU) answers in 0.2-0.6 s once loaded, but a stall of
#: tens of seconds was measured (an evicted model). Past this it falls back to BM25.
T_POLICY_S = 2.5
T_WRITE_S = 3.0    # timeout for one write tool
DEADLINE_NOTE = (
    "Đã hết thời gian tra cứu cho lượt này. Trả lời bằng dữ liệu đang có; phần chưa có thì nói "
    "sẽ kiểm tra và báo lại. Không gọi công cụ.")
#: Tools that finish what the customer asked for. The soft budget exists to stop *looking
#: things up* late in a turn; it must never be the reason an agreed order is not placed.
#: Those tools take milliseconds, so they stay available (and are not refused) after the soft
#: budget is spent; only the hard turn deadline can still stop them.
#: ``handoff_transfer`` is deliberately not here. A transfer the playbook requires is made by
#: the host and is exempt by its origin; offered to the model when time is short it became an
#: escape hatch (an eval showed more over-escalation, on exactly the slow turns).
BUDGET_EXEMPT_TOOLS = frozenset({"order_create", "order_update", "schedule_callback"})
DEADLINE_WRITE_NOTE = (
    "Đã hết thời gian tra cứu cho lượt này: không tra cứu thêm. Nếu khách đã đồng ý rõ một việc "
    "(lên đơn, sửa đơn, hẹn gọi lại) và đủ thông tin thì gọi công cụ đó ngay; nếu không, "
    "trả lời bằng dữ liệu đang có và nói sẽ kiểm tra rồi báo lại. Không chuyển máy chỉ vì hết giờ.")
CONTROL_ROUTES = {
    "route_identity": "identity",
    "select_customer": "identity",
}
#: The exact, nonblank string arguments each control call takes.
CONTROL_ARGS = {
    "route_identity": {"reason"},
    "select_customer": {"candidate_ref"},
}


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    code: str | None = None


def _order_lines_digest(lines: object) -> list[dict] | None:
    """Order lines reduced to the commerce fields, with nothing identifying.

    ``args`` also carries an address and a resolved phone. Neither tells a reader
    anything about why a quote predicate failed, and this record outlives the run, so
    only sku, qty and price are taken.
    """
    if not isinstance(lines, list):
        return None
    digest = []
    for line in lines[:20]:
        if not isinstance(line, dict):
            digest.append({"invalid": True})
            continue
        digest.append({key: line.get(key) for key in ("sku", "qty", "price_vnd")
                       if key in line})
    return digest


def _trace_order_quote(decision: GuardDecision, predicate: str | None,
                       observed: dict) -> GuardDecision:
    """Record why the guard decided what it did, then return that decision unchanged.

    Three different failures shared the code ``quote_price_mismatch`` -- an unusable
    cart snapshot, a basket that does not match the quoted one, and a genuine price
    difference -- so the trace could say an order was refused but not which predicate
    refused it. Three of the seven official scenarios ended here, and the audit could
    get no further than the category.

    Pass-through by construction: the decision is built by the caller and returned as
    given, so the trace cannot change whether an order is allowed. Off unless the
    capture trace is switched on.
    """
    try:
        from ecommerce_callcenter_agent.memory import capture_trace

        if capture_trace.enabled():
            capture_trace.record(
                "guard", guard="check_order_quote", action="order.create",
                decision="allow" if decision.allowed else "reject",
                reason_code=decision.code, failed_predicate=predicate, **observed)
    except Exception:  # noqa: BLE001 - a trace must never decide an order
        pass
    return decision


def check_order_quote(call: dict, state: AgentState) -> GuardDecision:
    """Require current order-level quote evidence for multi-unit line orders."""
    if call.get("name") != "order_create":
        return GuardDecision(True)
    args = call.get("args") or {}
    lines = args.get("lines")
    # Gathered as the predicates run, so the record carries both what was submitted and
    # what it was compared against -- an outcome alone does not explain a mismatch.
    observed: dict = {"submitted_lines": _order_lines_digest(lines),
                      "legacy_sku": args.get("sku"),
                      "legacy_price_vnd": args.get("price_vnd"),
                      "legacy_qty": args.get("qty") if lines is None else None,
                      "source_turn_id": state.get("turn_id")}

    def allow() -> GuardDecision:
        return _trace_order_quote(GuardDecision(True), None, observed)

    def reject(code: str, predicate: str) -> GuardDecision:
        return _trace_order_quote(GuardDecision(False, code), predicate, observed)

    if lines is None:
        qty = args.get("qty", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            return reject("invalid_arguments", "legacy_qty_invalid")
        return (reject("order_level_quote_requires_lines", "legacy_multi_unit_needs_lines")
                if qty >= 2 else allow())
    if not isinstance(lines, list) or not lines:
        return reject("invalid_arguments", "lines_missing_or_not_a_list")
    quantity = 0
    submitted: Counter = Counter()
    for line in lines:
        if not isinstance(line, dict):
            return reject("invalid_arguments", "line_not_an_object")
        sku, price, qty = line.get("sku"), line.get("price_vnd"), line.get("qty", 1)
        if (not isinstance(sku, str) or not sku
                or not isinstance(price, int) or isinstance(price, bool) or price < 0
                or not isinstance(qty, int) or isinstance(qty, bool) or qty < 1):
            return reject("invalid_arguments", "line_fields_invalid")
        quantity += qty
        submitted[(sku, price)] += qty
    if quantity >= 2:
        return _check_against_order_quotes(state, submitted, quantity, observed, allow, reject)
    from ecommerce_callcenter_agent.agent.working import quote_status
    status, status_reason = quote_status(state)
    snapshot = state.get("quote_snapshot") or {}
    observed.update({
        "quote_status": status, "quote_status_reason": status_reason,
        "snapshot_present": bool(snapshot),
        "snapshot_source_tool": snapshot.get("source_tool"),
        "snapshot_quoted_on": snapshot.get("quoted_on"),
        "call_date": state.get("call_date"),
        "snapshot_cart": _order_lines_digest(snapshot.get("cart_snapshot")),
        "state_cart": _order_lines_digest(state.get("cart")),
        "snapshot_quotes": [
            {key: unit.get(key) for key in ("sku", "final_price_vnd") if key in unit}
            for unit in (snapshot.get("quotes") or [])[:20] if isinstance(unit, dict)],
        "submitted_quantity": quantity,
    })
    if status != "valid":
        # ``quote_status_reason`` is the part that was missing: "quote_required" does not
        # distinguish no snapshot at all from one invalidated by a changed cart.
        return reject("quote_required", f"quote_status:{status_reason or status}")
    if quantity >= 2 and snapshot.get("source_tool") != "pricing_quote_order":
        return reject("order_level_quote_required", "multi_unit_needs_order_level_quote")
    basket: Counter = Counter()
    for line in snapshot.get("cart_snapshot") or []:
        if not isinstance(line, dict) or not isinstance(line.get("sku"), str):
            return reject("quote_price_mismatch", "snapshot_cart_line_invalid")
        qty = line.get("qty", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            return reject("quote_price_mismatch", "snapshot_cart_qty_invalid")
        basket[line["sku"]] += qty
    submitted_basket = Counter()
    for line in lines:
        submitted_basket[line["sku"]] += line.get("qty", 1)
    if submitted_basket != basket:
        observed["basket_submitted"] = dict(submitted_basket)
        observed["basket_quoted"] = dict(basket)
        return reject("quote_price_mismatch", "basket_mismatch")
    expected: Counter = Counter()
    for unit in snapshot.get("quotes") or []:
        if (not isinstance(unit, dict) or not isinstance(unit.get("sku"), str)
                or not isinstance(unit.get("final_price_vnd"), int)
                or isinstance(unit.get("final_price_vnd"), bool)):
            return reject("quote_price_mismatch", "quoted_unit_invalid")
        expected[(unit["sku"], unit["final_price_vnd"])] += 1
    if submitted != expected:
        observed["priced_submitted"] = [
            {"sku": sku, "price_vnd": price, "qty": qty}
            for (sku, price), qty in sorted(submitted.items())]
        observed["priced_quoted"] = [
            {"sku": sku, "price_vnd": price, "qty": qty}
            for (sku, price), qty in sorted(expected.items())]
        return reject("quote_price_mismatch", "unit_price_mismatch")
    return allow()

def _check_against_order_quotes(state, submitted: Counter, quantity: int, observed: dict,
                                allow, reject) -> GuardDecision:
    """A multi-unit order, checked against the order quote the tool returned in this call.

    Evidence is read from the conversation itself -- the paired ``pricing_quote_order``
    results -- not from a derived cart/quote snapshot, which drifts from them when the
    cart is rebuilt between turns and then refuses an order the customer agreed to at the
    quoted prices. Every submitted unit (SKU, price) must be a unit of one such quote.
    Single-unit orders keep the snapshot path below.
    """
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    observed["submitted_quantity"] = quantity
    quoted_any = False
    last_expected: Counter | None = None
    for event in reversed(tool_events(state)):
        if event.get("name") != "pricing_quote_order" or not event.get("ok"):
            continue
        quoted_any = True
        units = (event.get("data") or {}).get("units")
        if not isinstance(units, list):
            continue
        expected: Counter = Counter(
            (unit["sku"], unit["final_price_vnd"]) for unit in units
            if isinstance(unit, dict) and isinstance(unit.get("sku"), str)
            and isinstance(unit.get("final_price_vnd"), int)
            and not isinstance(unit.get("final_price_vnd"), bool))
        if expected == submitted:
            return allow()
        last_expected = last_expected or expected
    if not quoted_any:
        return reject("order_level_quote_required", "no_order_level_quote_in_call")
    observed["priced_submitted"] = [
        {"sku": sku, "price_vnd": price, "qty": qty}
        for (sku, price), qty in sorted(submitted.items())]
    observed["priced_quoted"] = [
        {"sku": sku, "price_vnd": price, "qty": qty}
        for (sku, price), qty in sorted((last_expected or Counter()).items())]
    return reject("quote_price_mismatch", "unit_price_mismatch")


def execution_allowed(state: AgentState, context: LLMContext | None) -> bool:
    return (context is not None and (state["owner"] == "agent" or
            (context.staff_copilot and state["owner"] == "staff")) and
            (context.owner_guard is None or context.owner_guard()))


def budget_left(orchestration: dict, now: float) -> float:
    """Seconds left of the soft budget; the whole budget before the first pass has started it."""
    started = orchestration.get("budget_started_at")
    return TURN_SOFT_BUDGET_S if started is None else TURN_SOFT_BUDGET_S - (now - started)


def may_start_round(orchestration: dict, now: float) -> bool:
    """Is there time for another tool round and the answer that follows it?"""
    return budget_left(orchestration, now) >= R_FINAL_S + T_READ_S


def may_start_tool(name: str, orchestration: dict, now: float, write_tools) -> bool:
    """Is there time to run this tool and still answer?"""
    need = (T_WRITE_S if name in write_tools else T_READ_S) + R_FINAL_S
    return budget_left(orchestration, now) >= need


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
        if (set(args) == CONTROL_ARGS[calls[0]["name"]]
                and all(isinstance(value, str) and value.strip() for value in args.values())):
            return GuardDecision(True)
    return GuardDecision(False, "invalid_control_batch")


def check_tool_call(call: dict, specs: dict) -> GuardDecision:
    code = call.get("error")
    if call["name"] not in specs:
        code = "tool_not_allowed"
    elif isinstance(call["args"], dict) and TRUSTED_ARGS.intersection(call["args"]):
        code = "trusted_argument_requires_context"
    return GuardDecision(code is None, code)
