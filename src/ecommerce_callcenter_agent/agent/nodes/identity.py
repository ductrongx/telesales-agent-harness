"""CRM lookup node: retain masked identifiers and every matching record in state."""
from langgraph.runtime import get_runtime

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.identity.context import invalidate_private_context
from ecommerce_callcenter_agent.identity.resolver import resolve_identity
from ecommerce_callcenter_agent.guardrails.result import mask_crm
from ecommerce_callcenter_agent.guardrails.pii import TOKEN




async def identity_node(state: AgentState) -> dict[str, object]:
    services = get_runtime().context
    trust = services.trust
    if trust is None:
        raise RuntimeError("Identity requires trusted session context")
    perception = PerceptionResult.model_validate(state["perception"])
    changed = any(e.name == "speaker_changed" and e.value is True
                  and e.source_turn_id == state["turn_id"] for e in perception.entities)
    if changed:
        trust.identifiers = {}
        trust.lookup_key = None
    # Only a token already known to the host's vault can become a lookup input.
    identifiers = dict(trust.identifiers)
    supplied = {}
    for entity in perception.entities:
        kinds = {"phone_ref": ("phone", "PHONE"), "fb_id_ref": ("fb_id", "FB"),
                 "zalo_id_ref": ("zalo_id", "ZALO")}
        if entity.name in kinds and entity.source_turn_id == state["turn_id"]:
            key, kind = kinds[entity.name]
            raw = trust.vault.resolve(entity.value, kind)
            if raw:
                supplied[key] = raw
    replace_not_found_identifier = bool(
        supplied and trust.identity
        and trust.identity.identity_status == "not_found"
        and any(key not in identifiers or identifiers[key] != value
                for key, value in supplied.items())
        and not any(key in identifiers and identifiers[key] != value
                    for key, value in supplied.items()))
    if replace_not_found_identifier:
        # A failed channel handle is not evidence against a newly supplied identifier.
        # Retry with the new evidence, while retaining this same speaker's deferred facts.
        identifiers = {}
    if any(key in identifiers and identifiers[key] != value for key, value in supplied.items()):
        identifiers = {}
        changed = True
    identifiers.update(supplied)
    if identifiers != trust.identifiers:
        trust.lookup_key = None
        trust.identifiers = identifiers
    key = tuple(sorted(identifiers.items()))
    if not changed and trust.identity is not None and trust.lookup_key == key:
        result = trust.identity.model_copy(update={"identity_changed": False})
    else:
        result = await resolve_identity(identifiers, trust.identity, services.crm_client)
        trust.identity = result
        # A transport/protocol error is retryable on a later turn.
        trust.lookup_key = None if result.identity_status == "error" else key
    update = {}
    if changed or result.identity_changed or (
        state["identity"]["status"] == "resolved" and result.identity_status != "resolved"
    ):
        update.update(invalidate_private_context(state, state["turn_id"]))
        current_tokens = {
            token
            for message in state["messages"]
            if message.type == "human"
            and message.additional_kwargs.get("turn_id") == state["turn_id"]
            and isinstance(message.content, str)
            for token in TOKEN.findall(message.content)
        }
        trust.vault.retain(current_tokens)
    masked_identifiers = {
        f"{kind}_ref": trust.vault.token(
            value, {"phone": "PHONE", "fb_id": "FB", "zalo_id": "ZALO"}[kind])
        for kind, value in result.identifiers.items()
    }
    input_revision = state["identity"]["input_revision"] + int(
        masked_identifiers != state["identity"]["identifiers"])
    matches = []
    for record in mask_crm(result.matches, trust.vault):
        record_identifiers = dict(masked_identifiers)
        if record.get("phone"):
            record_identifiers["phone_ref"] = record["phone"]
        for kind, value in (record.get("identities") or {}).items():
            if kind in {"fb_id", "zalo_id"} and value:
                record_identifiers[f"{kind}_ref"] = value
        matches.append({
            "customer_ref": record["customer_id"],
            "identifiers": record_identifiers,
            "customer_data": {key: value for key, value in record.items()
                              if key not in {"customer_id", "phone", "identities"}},
        })
    update.update(
        identity={
            "status": result.identity_status, "customer_ref": result.customer_ref,
            "reason": result.reason, "identifiers": masked_identifiers, "matches": matches,
            "input_revision": input_revision,
            "checked_revision": input_revision if result.identity_status != "error" else None,
        },
        orchestration={
            **state["orchestration"], "next_action": None,
            "identity_attempted_for_turn_id": state["turn_id"],
            "last_result": {"node": "identity", "status": result.identity_status,
                            "reason": result.reason},
            "step_count": state["orchestration"]["step_count"] + 1,
        },
    )
    return update
