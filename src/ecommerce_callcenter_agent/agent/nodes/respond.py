"""Finalize the orchestrator's existing answer without another model call."""
from langchain_core.messages import AIMessage

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.guardrails.output import validate_output


async def respond_node(state: AgentState) -> dict:
    message = state["messages"][-1]
    if not isinstance(message, AIMessage) or message.tool_calls or message.invalid_tool_calls:
        raise ValueError("Respond requires a final assistant message, not a pending tool call")
    return {
        # The final guard checks claims that can only come from a live Commerce result.
        "final_response": validate_output(message.content, state),
        "orchestration": {
            **state["orchestration"], "next_action": None,
            "step_count": state["orchestration"]["step_count"] + 1,
        },
    }
