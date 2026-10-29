"""Report unconfigured retrieval while tracking routing attempts, not successful reads."""
from ecommerce_callcenter_agent.agent.state import AgentState


def retrieval_needed(state: AgentState) -> bool:
    retrieval = state["retrieval_context"]
    status = retrieval["status"]
    if status["policy_turn_id"] != state["turn_id"]:
        return True
    if state["identity"]["status"] == "resolved":
        scope = {"session_id": state["session_id"],
                 "customer_ref": state["identity"]["customer_ref"]}
        if status["episodic_scope"] != scope:
            return True
        if status["profile_turn_id"] != state["turn_id"]:
            return True
    return False


async def retrieval_node(state: AgentState) -> dict:
    scope = {"session_id": state["session_id"],
             "customer_ref": state["identity"]["customer_ref"]} if (
        state["identity"]["status"] == "resolved") else None
    return {
        "retrieval_context": {
            **state["retrieval_context"],
            "status": {
                "policy_turn_id": state["turn_id"], "episodic_scope": scope,
                "profile_turn_id": state["turn_id"] if scope else None,
                "errors": ["not_configured"],
            },
        },
        "orchestration": {
            **state["orchestration"], "next_action": None,
            "step_count": state["orchestration"]["step_count"] + 1,
            "last_result": {"node": "retrieval", "ok": False, "status": "not_configured"},
        },
    }
