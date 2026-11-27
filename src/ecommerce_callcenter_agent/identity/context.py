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
        # The brief is the previous caller's memory, compacted. It goes with them.
        "call_brief": None,
        "profile_update": None,
        "final_response": None,
        "callback_plan": None,
        # Working slots are what this session heard from whoever was speaking, so a new
        # speaker keeps none of them. Fail-closed by scope, like the groups below it.
        "working_slots": {k: v for k, v in state.get("working_slots", {}).items()
                          if k.startswith("public:")},
        "confirmed_slots": {k: v for k, v in state.get("confirmed_slots", {}).items()
                            if k.startswith("public:")},
        "pending_items": [p for p in state.get("pending_items", [])
                          if p["subject_ref"].startswith("public:")],
        "quote_snapshot": None, "cart": [],
        # These candidates contain this speaker's private utterances. Never carry them
        # across a speaker/identity boundary, even when the new speaker is unresolved.
        "deferred_candidates": [],
        # Catalog mappings are public facts, but their keys are things this caller
        # said, so they go with the rest of the private context.
        "resolved_skus": {}, "known_products": [],
        "tool_calls": [], "turn_results": {},
        "messages": [RemoveMessage(id=m.id) for m in state.get("messages", [])
                     if m.id and m.id not in keep_ids] + [
            # The words of the turn being answered belong to whoever is speaking now. They
            # were tagged private under the previous identity; left so, an unresolved
            # speaker's request would carry no customer message at all and the provider
            # refuses an empty conversation.
            m.model_copy(update={"additional_kwargs": {
                **m.additional_kwargs, "visibility": "conversation"}})
            for m in retained
            if m.id and m.additional_kwargs.get("turn_id") == turn_id
            and m.additional_kwargs.get("visibility") == "private"],
    }
    if perception:
        update["perception"] = perception
    return update
