"""Publish paired observations and BTC-shaped traces from actual executions."""
from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState




async def observe_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    import json

    orchestration = dict(state["orchestration"])
    outcomes = orchestration["tool_outcomes"]
    # The calls being settled are the last assistant message's. A round the host issued
    # itself (prefetch, a required transfer, a host write) is not one of the model's, so it does not use up
    # a round.
    issued = next((m for m in reversed(state["messages"])
                   if getattr(m, "type", None) == "ai" and getattr(m, "tool_calls", None)), None)
    host_round = bool(issued and issued.additional_kwargs.get("origin") in (
        "prefetch", "voice_inventory", "harness_handoff", "host_write"))
    visibility = "private" if state["identity"]["status"] == "resolved" else "conversation"
    messages = [ToolMessage(content=json.dumps(outcome["payload"], ensure_ascii=False),
                tool_call_id=outcome["id"], name=outcome["name"],
                status="success" if outcome["payload"]["ok"] else "error",
                additional_kwargs={"turn_id": state["turn_id"], "visibility": visibility})
                for outcome in outcomes]
    repairs = orchestration["tool_repairs"] + int(any(
        outcome["payload"].get("error", {}).get("kind") == "validation" for outcome in outcomes))
    fatal = any(not outcome["payload"]["ok"]
                and outcome["payload"].get("error", {}).get("kind") != "validation"
                for outcome in outcomes)
    orchestration.update(step_count=orchestration["step_count"] + 1,
                         next_action=None, tool_outcomes=[],
                         tool_rounds=orchestration["tool_rounds"] + (0 if host_round else 1),
                         tool_repairs=repairs,
                         # Rejections are returned to the model as ToolMessages. Let it
                         # repair arguments or explain what is missing; the round cap is
                         # the bounded stop condition, not a generic early final.
                         stop_reason="tool_error" if fatal else "final")
    return {"messages": messages,
            "tool_calls": [*state["tool_calls"], *[o["trace"] for o in outcomes if "trace" in o]],
            "orchestration": orchestration}
