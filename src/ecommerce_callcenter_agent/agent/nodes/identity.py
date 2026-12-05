"""CRM lookup node: retain masked identifiers and every matching record in state."""
import re
import unicodedata

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.runtime import get_runtime

from ecommerce_callcenter_agent.agent.contracts import IdentityResult, PerceptionResult
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.identity.context import invalidate_private_context
from ecommerce_callcenter_agent.identity.resolver import resolve_identity
from ecommerce_callcenter_agent.identity.self_identification import select_candidate
from ecommerce_callcenter_agent.guardrails.result import mask_crm
from ecommerce_callcenter_agent.guardrails.pii import TOKEN
from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext

#: Control call the orchestrator issues to pick a candidate the caller named.
SELECT_ACTION = "select_customer"


async def _register_new_customer(state, trust, services, identifiers,
                                 prior: IdentityResult) -> IdentityResult:
    """A caller whose phone is not in the CRM: register them in the overlay and treat them
    as resolved. Any failure leaves the original not_found answer standing.
    """
    channel = state.get("channel") or "other"
    from_hotline = channel == "hotline"         and identifiers.get("phone") == trust.request_phone
    args = {"phone": identifiers["phone"], "channel": channel,
            **{k: v for k, v in identifiers.items() if k in ("zalo_id", "fb_id")}}
    try:
        outcome = await services.crm_client.call_tool(
            "crm.register_customer", args,
            trusted_context=TrustedContext("identity: register new caller"))
    except Exception:
        return prior
    if not outcome.ok or not isinstance(outcome.data, dict)             or outcome.data.get("found") is not True:
        return prior
    record = {k: v for k, v in outcome.data.items() if k not in {"found", "ambiguous"}}
    return IdentityResult(
        identity_status="resolved", customer_ref=record["customer_id"],
        reason="resolved" if from_hotline else "self_registered",
        identifiers=prior.identifiers, matches=[record], identity_changed=False)


def _customer_texts(state: AgentState, *, this_turn: bool) -> list[str]:
    return [message.content for message in state["messages"]
            if isinstance(message, HumanMessage) and isinstance(message.content, str)
            and (not this_turn or message.additional_kwargs.get("turn_id") == state["turn_id"])]


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def _self_identified(result: IdentityResult, ref: str) -> IdentityResult:
    record = dict(next(item for item in result.matches if item.get("customer_id") == ref))
    # The CRM leaves contact fields out of shared-number candidates. The identifiers this
    # lookup used are the ones that matched the candidate, so they are its own: without
    # them a chosen caller could not be transferred or ordered for at all.
    for key in ("phone", "zalo_id", "fb_id"):
        if not record.get(key) and result.identifiers.get(key):
            record[key] = result.identifiers[key]
    return IdentityResult(identity_status="resolved", customer_ref=ref,
                          reason="self_identified", identifiers=result.identifiers,
                          matches=[record], identity_changed=False)


def _select_among_candidates(state, trust, result: IdentityResult, task: dict, *, same_lookup: bool):
    """Resolve an ambiguous lookup to the one candidate the caller introduced themselves as.

    Three sources, strictest last: a choice already made earlier in this session; the
    caller introducing themselves in this turn; and an explicit ``select_customer`` call
    from the model. In every case the code, not the model, decides: something the customer
    said in this session has to introduce exactly that candidate and nobody else.
    """
    candidates = [item for item in result.matches if isinstance(item, dict)]
    refs = {item.get("customer_id") for item in candidates}
    # Customer messages are masked once the CRM has returned the names, so a name may
    # appear as its vault token; the matcher accepts either spelling.
    aliases = {}
    for item in candidates:
        if isinstance(item.get("name"), str) and item["name"].strip():
            aliases.setdefault(_squash(item["name"]), []).append(
                trust.vault.token(item["name"], "NAME"))
    if task.get("action") == SELECT_ACTION:
        args = task.get("arguments") or {}
        ref = args.get("candidate_ref")
        if ref not in refs:
            return result, {"ok": False, "code": "unknown_candidate"}
        if not any(select_candidate([text], candidates, aliases) == ref
                   for text in _customer_texts(state, this_turn=False)):
            return result, {"ok": False, "code": "customer_did_not_introduce_candidate"}
        trust.selected_ref = ref
        return _self_identified(result, ref), {"ok": True, "code": "selected"}
    if trust.selected_ref in refs:
        return _self_identified(result, trust.selected_ref), None
    previous_reply = next((message for message in reversed(state["messages"]) if isinstance(message, AIMessage)
                           and not message.tool_calls and message.content), None)
    answering_name_question = (same_lookup and state["identity"]["status"] == "ambiguous"
                               and previous_reply is not None
                               and previous_reply.additional_kwargs.get("copilot") != "pending"
                               and previous_reply.additional_kwargs.get("identity_name_requested")
                               == state["identity"]["input_revision"])
    chosen = select_candidate(_customer_texts(state, this_turn=True), candidates, aliases,
                              answering_name_question=answering_name_question)
    if chosen is not None:
        trust.selected_ref = chosen
        return _self_identified(result, chosen), None
    return result, None


def _last_result(result: IdentityResult, selection: dict | None) -> dict:
    last = {"node": "identity", "status": result.identity_status, "reason": result.reason}
    if selection is not None and not selection["ok"]:
        # Paired to the select_customer call as a failed outcome the model can act on.
        last.update(status="failed", code=selection["code"], message=(
            "Chưa chọn được hồ sơ: khách chưa tự giới thiệu đúng tên của ứng viên đó. Hỏi tên khách bằng câu hỏi mở, không gợi ý "
            "tên; chưa phân biệt được thì vẫn tư vấn phần công khai hoặc chuyển nhân viên."))
    return last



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
    same_lookup = not changed and identifiers == trust.identifiers
    if identifiers != trust.identifiers:
        trust.lookup_key = None
        trust.identifiers = identifiers
    if changed:
        # A different speaker is not the person the previous one introduced themselves as.
        trust.selected_ref = None
    key = tuple(sorted(identifiers.items()))
    if not changed and trust.identity is not None and trust.lookup_key == key:
        result = trust.identity.model_copy(update={"identity_changed": False})
    else:
        result = await resolve_identity(identifiers, trust.identity, services.crm_client)
        trust.identity = result
        # A transport/protocol error is retryable on a later turn.
        trust.lookup_key = None if result.identity_status == "error" else key
        if result.identity_status == "not_found" and result.reason == "not_found"                 and identifiers.get("phone") and services.crm_client is not None:
            result = await _register_new_customer(state, trust, services, identifiers, result)
            trust.identity = result
    task = state["orchestration"].get("task") or {}
    selection = None
    if result.identity_status == "ambiguous":
        result, selection = _select_among_candidates(state, trust, result, task, same_lookup=same_lookup)
        if result.identity_status == "resolved":
            trust.identity = result
    elif task.get("action") == SELECT_ACTION:
        selection = {"ok": False, "code": "not_ambiguous"}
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
            "last_result": _last_result(result, selection),
            "step_count": state["orchestration"]["step_count"] + 1,
        },
    )
    return update
