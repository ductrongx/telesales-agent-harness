"""Fail-closed removal of private working context using LangGraph reducers."""
from langchain_core.messages import RemoveMessage

from ecommerce_callcenter_agent.agent.state import initial_identity, initial_retrieval_context


def invalidate_private_context(state: dict, turn_id: str) -> dict:
    retained = [m for m in state.get("messages", [])
                if m.additional_kwargs.get("turn_id") == turn_id
                or m.additional_kwargs.get("visibility") == "public"]
    keep_ids = {m.id for m in retained}
    perception = dict(state.get("perception") or {})
    if perception:
        retained_turns = {m.additional_kwargs.get("turn_id") for m in retained}
        perception["entities"] = [e for e in perception.get("entities", [])
                                  if e["source_turn_id"] in retained_turns]
    retrieval = initial_retrieval_context()
    retrieval["policy"] = state["retrieval_context"]["policy"]
    update = {
        "identity": {
            **initial_identity(state["identity"]["input_revision"]),
            "identifiers": state["identity"]["identifiers"],
        },
        "retrieval_context": retrieval,
        "profile_update": None,
        "final_response": None,
        # Working slots are what this session heard from whoever was speaking, so a new
        # speaker keeps none of them. Fail-closed by scope, like the groups below it.
        "working_slots": {k: v for k, v in state.get("working_slots", {}).items()
                          if k.startswith("public:")},
        "confirmed_slots": {k: v for k, v in state.get("confirmed_slots", {}).items()
                            if k.startswith("public:")},
        "pending_items": [p for p in state.get("pending_items", [])
                          if p["subject_ref"].startswith("public:")],
        # The summary folds what the previous speaker said, so it goes with them. Clearing
        # the text without the source range would leave blocks marked folded and gone.
        "conversation_summary": "", "summary_meta": None,
        "quote_snapshot": None, "cart": [],
        "handoff": {"status": "none", "reason": None, "ticket_ref": None},
        "tool_calls": [], "turn_results": {},
        "messages": [RemoveMessage(id=m.id) for m in state.get("messages", [])
                     if m.id and m.id not in keep_ids],
    }
    if perception:
        update["perception"] = perception
    return update
