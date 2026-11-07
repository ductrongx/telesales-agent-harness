"""Execute discovered commerce and policy tools through their MCP clients."""
from itertools import chain

from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.guardrails.action import check_tool_call, execution_allowed, remaining_time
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
        elif name == "pricing_get_quote" and phone:
            args["customer_phone"] = phone
        trusted_context = TrustedContext("resolved CRM identity binding")
    if context.trust is not None:
        args = _restore_tokens(args, context.trust.vault)
    return args, trusted_context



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
    for call in chain(message.tool_calls, message.invalid_tool_calls):
        if not execution_allowed(state, context):
            break
        name = call["name"]
        args = dict(call["args"]) if isinstance(call["args"], dict) else {}
        decision = check_tool_call(call, specs)
        if not decision.allowed:
            outcomes.append({"id": call["id"], "name": name, "payload": {
                "ok": False, "error": {"kind": "validation", "code": decision.code,
                "message": "Lời gọi công cụ bị từ chối; hãy sửa tên hoặc tham số."}}})
            continue
        client = rag if name in rag_specs else commerce
        if name in rag_specs:
            if set(args) != {"query"} or not isinstance(args["query"], str) or not args["query"].strip():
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
        if name in PRIVATE_TOOLS or name == "pricing_get_quote":
            try:
                args, trusted_context = _prepare_arguments(state, context, name, args)
            except ValueError as error:
                outcomes.append({"id": call["id"], "name": name, "payload": {
                    "ok": False, "error": {"kind": "validation", "code": str(error),
                    "message": "Không thể thực thi với định danh hoặc dữ liệu hiện tại."}}})
                continue
        if name in ("inventory_check", "pricing_get_quote", "order_create", "order_update"):
            args["on"] = state["call_date"]
        remaining = remaining_time(context)
        trace = safe_tool_trace({"name": specs[name].business_name, "args": args}, context)
        # Preserve attempts if the enclosing turn cancels while awaiting MCP.
        context.executed_calls.append(trace)
        result = await client.call_tool(name, args, timeout=remaining, correlation_id=call["id"],
                                        trusted_context=trusted_context)
        data = result.data
        if name in PRIVATE_TOOLS and result.ok:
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
            context.executed_calls.pop()
        outcomes.append(outcome)
    orchestration = {
        **orchestration, "step_count": orchestration["step_count"] + 1,
        "next_action": None, "tool_outcomes": outcomes,
    }
    return {"orchestration": orchestration}
