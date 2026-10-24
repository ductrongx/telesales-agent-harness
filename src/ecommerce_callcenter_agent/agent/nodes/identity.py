"""Identity node — task #6, owner: PhuongThao-2005.

Interface after dependency binding:
async identity_node(state: AgentState) -> dict[str, object].
Delegate to identity.resolver using trusted identifiers/evidence and the shared
MCP client. Validate IdentityResult; return identity_status/customer_ref updates
and invalidate private context when required before the planner can read it.
Never store clients, raw CRM candidates or token maps in graph state. Message
removal respects add_messages via explicit RemoveMessage updates.
"""
from langgraph.runtime import get_runtime

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.identity.context import invalidate_private_context
from ecommerce_callcenter_agent.identity.resolver import resolve_identity


async def identity_node(state: AgentState) -> dict[str, object]:
    services = get_runtime().context
    trust = services.trust
    if trust is None:
        raise RuntimeError("Identity requires trusted session context")
    perception = PerceptionResult.model_validate(state["perception"])
    changed = any(e.name == "speaker_changed" and e.value is True
                  and e.source_turn_id == state["turn_id"] for e in perception.entities)
    if changed:
        trust.evidence = ()
        trust.lookup_key = None
    # Only a token already known to the host's vault can become a lookup hint.
    identifiers = dict(trust.identifiers)
    for entity in perception.entities:
        kinds = {"phone_ref": ("phone", "PHONE"), "fb_id_ref": ("fb_id", "FB"),
                 "zalo_id_ref": ("zalo_id", "ZALO")}
        if entity.name in kinds and entity.source_turn_id == state["turn_id"]:
            key, kind = kinds[entity.name]
            raw = trust.vault.resolve(entity.value, kind)
            if raw:
                if identifiers.get(key) not in (None, raw):
                    changed = True
                    trust.evidence = ()
                identifiers[key] = raw
    if identifiers != trust.identifiers:
        changed = changed or bool(trust.identifiers) or bool(state["customer_ref"])
        trust.lookup_key = None
        trust.identifiers = identifiers
    evidence = tuple(e for e in trust.evidence if e.session_id == state["session_id"] and e.valid())
    key = (tuple(sorted(identifiers.items())), evidence)
    if not changed and trust.identity is not None and trust.lookup_key == key:
        result = trust.identity.model_copy(update={"identity_changed": False})
    else:
        result = await resolve_identity(identifiers, perception, trust.identity, evidence,
                                        services.crm_client)
        trust.identity = result
        # Transport failures should be retried on a later turn, not cached indefinitely.
        trust.lookup_key = None if result.reason == "lookup_failed" else key
    update = {}
    if changed or result.identity_changed or (
        state["identity_status"] == "verified" and result.identity_status != "verified"
    ):
        update.update(invalidate_private_context(state, state["turn_id"]))
    update.update(identity_status=result.identity_status, customer_ref=result.customer_ref)
    checks = [{"id": f"identity:{index}", "kind": "identity_verification",
               "subject_ref": "identity:current", "question": question,
               "proposed_value": None, "source_turn_id": state["turn_id"]}
              for index, question in enumerate(result.pending_checks)]
    remaining = [p for p in update.get("pending_items", state["pending_items"])
                 if p["kind"] != "identity_verification"]
    update["pending_items"] = remaining + checks
    return update
