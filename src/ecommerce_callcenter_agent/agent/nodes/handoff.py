"""Report that handoff is not configured; never create tickets or transfer ownership."""
from ecommerce_callcenter_agent.agent.state import AgentState


async def handoff_node(state: AgentState) -> dict:
    return {
        "handoff": {**state["handoff"], "status": "failed", "reason": "not_configured"},
        "orchestration": {
            **state["orchestration"], "next_action": None,
            "step_count": state["orchestration"]["step_count"] + 1,
            "last_result": {"node": "handoff", "ok": False, "status": "not_configured"},
        },
    }
