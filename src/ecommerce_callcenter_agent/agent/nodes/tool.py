"""Execute discovered public commerce and policy tools through MCP clients."""
from itertools import chain

from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.guardrails.action import check_tool_call, execution_allowed, remaining_time
from ecommerce_callcenter_agent.guardrails.result import safe_payload, safe_tool_trace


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
        if name in ("inventory_check", "pricing_get_quote"):
            args["on"] = state["call_date"]
        remaining = remaining_time(context)
        trace = safe_tool_trace({"name": specs[name].business_name, "args": args}, context)
        # Preserve attempts if the enclosing turn cancels while awaiting MCP.
        context.executed_calls.append(trace)
        result = await client.call_tool(name, args, timeout=remaining, correlation_id=call["id"])
        payload = {"ok": result.ok, "data": result.data}
        if result.error:
            # Do not forward transport exception bodies or raw provider diagnostics.
            payload["error"] = {"kind": result.error.kind, "code": result.error.code,
                                "message": "Tra cứu chưa thành công; không coi đây là kết quả xác nhận."}
        outcome = {"id": call["id"], "name": name, "payload": safe_payload(payload, context)}
        if result.error is None or result.error.kind != "validation":
            trace.update(safe_tool_trace(result.as_tool_call(), context))
            outcome["trace"] = trace
        else:
            context.executed_calls.pop()
        outcomes.append(outcome)
    orchestration = {
        **orchestration, "step_count": orchestration["step_count"] + 1,
        "next_action": None, "tool_outcomes": outcomes,
    }
    return {"orchestration": orchestration}
