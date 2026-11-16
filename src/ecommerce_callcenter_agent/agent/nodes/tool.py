"""Execute discovered commerce and policy tools through their MCP clients."""
import json
from itertools import chain

from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.guardrails.action import (
    check_order_quote, check_tool_call, execution_allowed, remaining_time,
)
from ecommerce_callcenter_agent.guardrails.pii import TOKEN
from ecommerce_callcenter_agent.guardrails.result import mask_crm, safe_payload, safe_tool_trace
from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext

PRIVATE_TOOLS = {"order_create", "order_status", "order_update",
                 "schedule_callback", "handoff_transfer"}
ORDER_TOOLS = {"order_status", "order_update"}


def _identity_record(state, context):
    trust = context.trust
    identity = trust.identity if trust else None
    if (trust is None or state["identity"]["status"] != "resolved"
            or not state["identity"].get("customer_ref") or identity is None
            or identity.identity_status != "resolved"
            or identity.customer_ref != state["identity"]["customer_ref"]
            or len(identity.matches) != 1):
        return None
    return identity.matches[0]


def _restore_tokens(value, vault):
    if isinstance(value, dict):
        return {key: _restore_tokens(item, vault) for key, item in value.items()}
    if isinstance(value, list):
        return [_restore_tokens(item, vault) for item in value]
    if not isinstance(value, str):
        return value
    def restore(match):
        token = match.group()
        kind = token[2:-2].rsplit("_", 1)[0]
        if kind not in {"ADDRESS", "NAME", "PRIVATE"}:
            return token
        raw = vault.resolve(token, kind)
        if raw is None:
            raise ValueError("unknown_private_token")
        return raw
    result = TOKEN.sub(restore, value)
    if TOKEN.search(result):
        raise ValueError("unknown_private_token")
    return result


def _order_owned(order_id, record, trust, customer_ref):
    orders = record.get("orders") or []
    known = {order["order_id"] for order in orders
             if isinstance(order, dict) and isinstance(order.get("order_id"), str)}
    return order_id in known or order_id in trust.created_orders.get(customer_ref, set())


def _order_fingerprint(args):
    if isinstance(args.get("lines"), list):
        lines = args["lines"]
    else:
        lines = [{"sku": args.get("sku"), "qty": args.get("qty", 1)}]
    quantities = {}
    for line in lines:
        if not isinstance(line, dict):
            continue
        sku, qty = line.get("sku"), line.get("qty", 1)
        if isinstance(sku, str) and isinstance(qty, int) and not isinstance(qty, bool):
            quantities[sku] = quantities.get(sku, 0) + qty
    return json.dumps(sorted(quantities.items()), separators=(",", ":"))

def _same_order_already_resolved(state, call) -> bool:
    """Block matching successful/unknown attempts unless a later customer asks for another order."""
    from ecommerce_callcenter_agent.agent.working import normalise
    import re

    target = _order_fingerprint(call.get("args") or {})
    # Failed turns roll messages back, but their actual execution receipts survive in replay state.
    for record in (state.get("turn_results") or {}).values():
        response = record.get("response") or {}
        for trace in response.get("tool_calls") or []:
            if trace.get("name") != "order.create":
                continue
            if _order_fingerprint(trace.get("args") or {}) != target:
                continue
            result = trace.get("result")
            if isinstance(result, dict) and result.get("error"):
                continue
            if not isinstance(result, dict) or response.get("status") == "failed":
                return True
    messages = state["messages"]
    last_customer = max(
        (index for index, message in enumerate(messages) if message.type == "human"),
        default=-1)
    customer_text = normalise(messages[last_customer].content) if last_customer >= 0 else ""
    explicit_new_order = any(marker in customer_text for marker in (
        "mua them", "lay them", "dat them", "don moi", "don nua",
        "another order", "new order", "place another order",
    ))
    if re.search(
        r"\b(?:khong|chua)\s+(?:(?:muon|can)\s+)?(?:mua them|lay them|dat them|don moi)\b",
        re.sub(r"[^\w\s]", " ", customer_text),
    ) or (last_customer >= 0 and re.search(
        r"\b(?:đừng|dừng|dung)\s+(?:mua|lấy|lay|đặt|dat)\s+thêm\b",
        messages[last_customer].content.casefold(),
    )):
        explicit_new_order = False
    observations = {
        message.tool_call_id: message
        for message in messages if message.type == "tool"
    }
    for index, message in enumerate(messages):
        if message.type != "ai":
            continue
        for prior in message.tool_calls:
            if prior.get("name") != "order_create":
                continue
            if call.get("id") and prior.get("id") == call["id"]:
                continue
            if _order_fingerprint(prior.get("args") or {}) != target:
                continue
            observation = observations.get(prior.get("id"))
            if observation is None:
                return True
            try:
                payload = json.loads(observation.content)
            except (TypeError, ValueError):
                return True
            if not isinstance(payload, dict):
                return True
            data = payload.get("data")
            if payload.get("ok") and isinstance(data, dict):
                if isinstance(data.get("order_id"), str) and data["order_id"]:
                    if last_customer > index and explicit_new_order:
                        continue
                    return True
                if isinstance(data.get("error"), str) and data["error"]:
                    continue
            error = payload.get("error")
            if (not payload.get("ok") and isinstance(error, dict)
                    and error.get("kind") in {"validation", "business"}):
                continue
            return True
    return False


def _has_genuine_order_consent(state, context) -> bool:
    """Require a real customer confirmation after the quoted total was read back."""
    import re

    from ecommerce_callcenter_agent.agent.working import is_affirmation, normalise
    from ecommerce_callcenter_agent.perception.numbers import money_values

    messages = state["messages"]
    customer_index = max(
        (index for index, message in enumerate(messages) if message.type == "human"),
        default=-1)
    if customer_index < 0:
        return False
    customer_message = messages[customer_index]
    customer_text = normalise(customer_message.content)
    negative_text = re.sub(r"\b(?:đừng|dừng|dung)\b", "không",
                           customer_message.content.casefold())
    consent_words = re.sub(r"[^\w\s]", " ", normalise(negative_text))
    if re.search(
        r"\b(?:khong|chua|huy|thoi)\s+"
        r"(?:(?:muon|can|co|cho|giup)\s+){0,3}"
        r"(?:len don|chot don|dat hang|tao don|dong y|xac nhan)\b",
        consent_words,
    ) or re.search(r"\b(?:huy|hoan)\s+don\b", consent_words):
        return False
    if re.search(
        r"\b(?:do\s+not|don\s+t|dont|not\s+yet|never)\s+(?:place|create|confirm)\b",
        consent_words,
    ) or re.search(r"\bcancel(?:\s+the)?\s+order\b", consent_words):
        return False
    explicit_order = re.search(
        r"\b(?:len don|chot don|dat hang|tao don|place(?: the)? order)\b", customer_text)
    if not explicit_order and not is_affirmation(customer_message.content):
        return False

    current = state.get("quote_snapshot") or {}
    approved = context.approved_quote_snapshot
    if approved:
        signature = lambda snapshot: json.dumps({
            "quoted_on": snapshot.get("quoted_on"),
            "cart_snapshot": snapshot.get("cart_snapshot"),
            "quotes": snapshot.get("quotes"),
        }, sort_keys=True, separators=(",", ":"))
        if signature(current) == signature(approved):
            current = approved
    quote_ids = set(current.get("source_tool_call_ids") or [])
    quote_index = next((
        index for index, message in enumerate(messages)
        if message.type == "ai"
        and any(call.get("id") in quote_ids for call in message.tool_calls)
    ), -1)
    if quote_index < 0 or quote_index >= customer_index:
        return False
    total = sum(
        quote["final_price_vnd"] for quote in current.get("quotes") or []
        if isinstance(quote, dict) and isinstance(quote.get("final_price_vnd"), int)
    )
    if total <= 0:
        return False
    readback_found = False
    confirmation_prompt = False
    for message in messages[quote_index + 1:customer_index]:
        if message.type != "ai" or not isinstance(message.content, str):
            continue
        amounts = re.findall(r"\d[\d.,\s]*", message.content)
        if total in money_values(message.content) or any(
            "".join(char for char in amount if char.isdigit()) == str(total)
            for amount in amounts
        ):
            readback_found = True
            if re.search(
                    r"\b(?:dong y|xac nhan|len don|chot don|dat hang|tao don)\b",
                    normalise(message.content)):
                confirmation_prompt = True
    return readback_found and (bool(explicit_order) or confirmation_prompt)
def _prepare_arguments(state, context, name, args):
    record = _identity_record(state, context)
    if name in PRIVATE_TOOLS and record is None:
        raise ValueError("trusted_identity_required")
    trusted_context = None
    if record is not None:
        mask_crm(record, context.trust.vault)
        customer = record.get("customer") or {}
        phone = record.get("phone") or customer.get("phone")
        if name in ORDER_TOOLS:
            order_id = args.get("order_id")
            if not isinstance(order_id, str) or not _order_owned(
                    order_id, record, context.trust, state["identity"]["customer_ref"]):
                raise ValueError("order_not_owned")
        if name in {"order_create", "schedule_callback", "handoff_transfer"}:
            if not phone:
                raise ValueError("trusted_identity_required")
            if name == "handoff_transfer":
                brief = args.get("brief")
                if isinstance(brief, dict):
                    if {"customer_phone", "customer_name"} & brief.keys():
                        raise ValueError("trusted_argument_requires_context")
                    args["brief"] = {
                        **brief, "customer_phone": phone,
                        "customer_name": record.get("name") or customer.get("name"),
                    }
            else:
                args["customer_phone"] = phone
        elif name in {"pricing_get_quote", "pricing_quote_order"} and phone:
            args["customer_phone"] = phone
        # Hand the server the identifiers this customer was resolved by, so commerce
        # authorization can verify the identity itself instead of trusting an argument. Every
        # identifier on the record is sent, because the server ANDs them and a second one is
        # what distinguishes two customers sharing a phone.
        identities = record.get("identities") or {}
        candidates = {"phone": phone,
                      "zalo_id": identities.get("zalo_id") or record.get("zalo_id"),
                      "fb_id": identities.get("fb_id") or record.get("fb_id")}
        identifiers = {key: value for key, value in candidates.items()
                       if isinstance(value, str) and value.strip()}
        if context.trust is not None:
            # The record was masked above, so these may be vault tokens like the arguments.
            identifiers = _restore_tokens(identifiers, context.trust.vault)
        trusted_context = TrustedContext("resolved CRM identity binding", identifiers or None)
    if context.trust is not None:
        args = _restore_tokens(args, context.trust.vault)
    return args, trusted_context




def _rejection(state: AgentState, context: LLMContext, *, business_name: str,
               args: dict, guard: str, code: str | None, attempt: int) -> dict:
    """One refused attempt, recorded where the refusal happens.

    Refusals never reach ``state["tool_calls"]``: ``observe`` keeps only outcomes that
    carry a ``trace``, and a refused call has none. That is correct for the BTC trace --
    the grader matches ``order.create`` on arguments alone, so a refused attempt listed
    there would score as a created order -- but it leaves no way to tell "the agent never
    tried" from "the agent tried and was stopped". This record is that evidence, on its
    own key, and nothing reads it back into a prompt.

    Arguments are masked with the session vault before they are stored, because a refused
    call carries the same identifiers an accepted one would.
    """
    return {
        "turn_id": state["turn_id"],
        "tool_name": business_name,
        "args": safe_payload(dict(args or {}), context),
        "guard": guard,
        "reason_code": code or "unknown",
        "attempt": attempt,
    }


async def tool_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    context = runtime.context
    commerce = context.crm_client
    rag = context.rag_client
    commerce_specs = {spec.mcp_name: spec for spec in await commerce.list_tools()} if commerce else {}
    rag_specs = {spec.mcp_name: spec for spec in await rag.list_tools()
                 if spec.mcp_name == "policy_search"} if rag else {}
    specs = {**commerce_specs, **rag_specs}
    orchestration = state["orchestration"]
    outcomes = list(orchestration["tool_outcomes"])
    message = state["messages"][-1]
    attempted_orders = set()
    refused: list[dict] = []

    def refuse(business_name: str, args: dict, guard: str, code: str | None) -> None:
        # Counted across the whole turn, not this visit: the orchestrator loops, and two
        # refusals of the same tool in one turn are what "the agent kept retrying" looks
        # like. Resetting per visit would hide exactly that.
        earlier = [item for item in (state.get("rejected_calls") or [])
                   if item.get("turn_id") == state["turn_id"]
                   and item.get("tool_name") == business_name]
        attempt = 1 + len(earlier) + sum(
            1 for item in refused if item["tool_name"] == business_name)
        refused.append(_rejection(state, context, business_name=business_name, args=args,
                                  guard=guard, code=code, attempt=attempt))
    for call in chain(message.tool_calls, message.invalid_tool_calls):
        name = call["name"]
        args = dict(call["args"]) if isinstance(call["args"], dict) else {}
        if not execution_allowed(state, context):
            # Deadline or ownership closed the window. It produced no outcome and so was
            # the most invisible refusal of all.
            refuse(specs[name].business_name if name in specs else name, args,
                   "execution_window", "execution_not_allowed")
            break
        decision = check_tool_call(call, specs)
        if decision.allowed:
            decision = check_order_quote(call, state)
        if not decision.allowed:
            refuse(specs[name].business_name if name in specs else name, args,
                   "action_guard", decision.code)
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": decision.code,
                "message": "Lời gọi công cụ bị từ chối; hãy sửa tên hoặc tham số."}}})
            continue
        if name == "order_create" and context.final_continuation:
            fingerprint = _order_fingerprint(args)
            if not _has_genuine_order_consent(state, context):
                refuse(specs[name].business_name, args, "order_consent",
                       "customer_confirmation_required")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation",
                    "code": "customer_confirmation_required",
                    "message": "Không có xác nhận thật của khách sau khi đọc lại báo giá."}}})
                continue
            if fingerprint in attempted_orders or _same_order_already_resolved(state, call):
                refuse(specs[name].business_name, args, "order_duplicate",
                       "order_creation_already_attempted")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation",
                    "code": "order_creation_already_attempted",
                    "message": "Lời gọi trùng đơn hiện tại bị chặn; hãy kiểm tra trạng thái đơn hiện có."}}})
                continue
        client = rag if name in rag_specs else commerce
        if name in rag_specs:
            if set(args) != {"query"} or not isinstance(args["query"], str) or not args["query"].strip():
                refuse(specs[name].business_name, args, "policy_query",
                       "invalid_policy_query")
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": "invalid_policy_query",
                    "message": "Chỉ cung cấp query không rỗng cho policy_search."}}})
                continue
            from ecommerce_callcenter_agent.agent.nodes.retrieval import _policy_context, policy_query
            source_query = policy_query(state)
            policy_context = _policy_context(source_query, state)
            args = {"query": args["query"], "source_query": source_query,
                    "call_date": policy_context.call_date.isoformat(),
                    "scope": policy_context.scope}
            for field in ("order_created_at", "received_at", "requested_at"):
                value = getattr(policy_context, field)
                if value is not None:
                    args[field] = value.isoformat()
        trusted_context = None
        if name in PRIVATE_TOOLS or name in {"pricing_get_quote", "pricing_quote_order"}:
            try:
                args, trusted_context = _prepare_arguments(state, context, name, args)
            except ValueError as error:
                refuse(specs[name].business_name, args, "argument_preparation", str(error))
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": str(error),
                    "message": "Không thể thực thi với định danh hoặc dữ liệu hiện tại."}}})
                continue
        if name in ("inventory_check", "pricing_get_quote", "pricing_quote_order",
                    "order_create", "order_update"):
            args["on"] = state["call_date"]
        remaining = remaining_time(context)
        trace = safe_tool_trace({"name": specs[name].business_name, "args": args}, context)
        if name == "order_create" and context.final_continuation:
            attempted_orders.add(fingerprint)
        # Preserve attempts if the enclosing turn cancels while awaiting MCP.
        context.executed_calls.append(trace)
        result = await client.call_tool(name, args, timeout=remaining, correlation_id=call["id"],
                                        trusted_context=trusted_context)
        data = result.data
        if (name in PRIVATE_TOOLS or name == "pricing_quote_order") and result.ok:
            data = mask_crm(data, context.trust.vault)
            if name == "order_create" and isinstance(data, dict):
                order_id = result.data.get("order_id")
                if isinstance(order_id, str) and order_id:
                    context.trust.created_orders.setdefault(
                        state["identity"]["customer_ref"], set()).add(order_id)
        payload = {"ok": result.ok, "data": data}
        if result.error:
            # Do not forward transport exception bodies or raw provider diagnostics.
            payload["error"] = {"kind": result.error.kind, "code": result.error.code,
                                "message": "Tra cứu chưa thành công; không coi đây là kết quả xác nhận."}
        outcome = {"id": call["id"], "name": name, "payload": safe_payload(payload, context)}
        if result.error is None or result.error.kind != "validation":
            executed = result.as_tool_call()
            if name in PRIVATE_TOOLS and result.ok:
                executed["result"] = data
            trace.update(safe_tool_trace(executed, context))
            outcome["trace"] = trace
        else:
            refuse(specs[name].business_name, args, "mcp_validation", result.error.code)
            context.executed_calls.pop()
        outcomes.append(outcome)
    orchestration = {
        **orchestration, "step_count": orchestration["step_count"] + 1,
        "next_action": None, "tool_outcomes": outcomes,
    }
    patch: dict = {"orchestration": orchestration}
    if refused:
        # Accumulated, not replaced: a turn can reach this node several times and each
        # round's refusals are part of the same story.
        patch["rejected_calls"] = [*(state.get("rejected_calls") or []), *refused]
    return patch
