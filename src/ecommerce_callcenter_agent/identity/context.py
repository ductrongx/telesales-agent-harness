"""Fail-closed removal of private working context using LangGraph reducers."""
from langchain_core.messages import RemoveMessage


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
    update = {
        "customer_ref": None, "identity_status": "unverified",
        "memory_context": {"query": "", "items": []},
        "confirmed_slots": {k: v for k, v in state.get("confirmed_slots", {}).items()
                            if k.startswith("public:")},
        "pending_items": [p for p in state.get("pending_items", [])
                          if p["subject_ref"].startswith("public:")],
        "conversation_summary": "", "quote_snapshot": None, "cart": [],
        "tool_calls": [], "turn_results": {},
        "messages": [RemoveMessage(id=m.id) for m in state.get("messages", [])
                     if m.id and m.id not in keep_ids],
    }
    if perception:
        update["perception"] = perception
    return update
