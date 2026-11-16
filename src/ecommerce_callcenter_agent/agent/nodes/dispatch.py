"""Dispatch native control calls without passing them to commerce MCP."""
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.guardrails.action import CONTROL_ROUTES, check_control_batch
from ecommerce_callcenter_agent.agent.state import AgentState


async def dispatch_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    message = state["messages"][-1]
    calls = message.tool_calls
    invalid = message.invalid_tool_calls
    controls = [c for c in calls if c["name"] in CONTROL_ROUTES]
    if not controls and not any(c["name"] in CONTROL_ROUTES for c in invalid):
        return {}
    orchestration = dict(state["orchestration"])
    decision = check_control_batch(calls, invalid)
    if decision.allowed:
        call = controls[0]
        orchestration.update(next_action=CONTROL_ROUTES[call["name"]], task={
            "action": call["name"], "call_id": call["id"], "arguments": call["args"],
        })
        return {"orchestration": orchestration}
    # Reject the entire batch: no partial side effects or unpaired tool calls.
    orchestration.update(next_action="respond", task=None, tool_outcomes=[{
        "id": call["id"], "name": call["name"], "payload": {
            "ok": False, "error": {"kind": "validation", "code": decision.code,
                "message": "Use exactly one control call with its required nonblank arguments, without commerce calls."},
        },
    } for call in [*calls, *invalid]])
    return {"orchestration": orchestration}


async def capability_result_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    orchestration = dict(state["orchestration"])
    task = orchestration["task"]
    if task is None:
        return {}
    result = orchestration["last_result"] or {}
    ok = result.get("ok", result.get("status") not in {"failed", "error", "unavailable", "partial"})
    orchestration.update(task=None, next_action=None, tool_outcomes=[{
        "id": task["call_id"], "name": task["action"], "payload": {
            "ok": ok, "data": result,
        },
    }])
    return {"orchestration": orchestration}
