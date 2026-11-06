"""Fill the retrieval groups memory can answer; report the rest as unconfigured.

Policy retrieval is still not wired up, so its error stays. Profile and episodic are answered
from long-term memory when a store is configured and the caller is identified. The three
answers are kept apart on purpose: "no memory configured" is a defect, "memory configured and
this customer is new" is a fact, and conflating them hides the first behind the second.
"""
from langgraph.runtime import get_runtime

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
    runtime = get_runtime()
    services = getattr(runtime.context, "memory", None) if runtime else None
    context = dict(state["retrieval_context"])
    errors = ["not_configured"]
    recalled = None
    if services is not None:
        from ecommerce_callcenter_agent.agent.memory import recall_patch
        try:
            recalled = recall_patch(state, services)
        except Exception as error:  # noqa: BLE001 - a read fault degrades, never fails
            errors = [f"memory_unavailable:{type(error).__name__}"]
    if recalled is not None:
        context.update(recalled)
        # Policy retrieval remains unconfigured; saying otherwise would claim a source the
        # agent does not have.
        errors = ["policy_not_configured"]
    return {
        "retrieval_context": {
            **context,
            "status": {
                "policy_turn_id": state["turn_id"], "episodic_scope": scope,
                "profile_turn_id": state["turn_id"] if scope else None,
                "errors": errors,
            },
        },
        "orchestration": {
            **state["orchestration"], "next_action": None,
            "step_count": state["orchestration"]["step_count"] + 1,
            "last_result": {"node": "retrieval", "ok": recalled is not None,
                            "status": "ok" if recalled is not None else errors[0]},
        },
    }
