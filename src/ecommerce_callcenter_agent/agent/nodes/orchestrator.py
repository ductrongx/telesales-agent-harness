"""The controller: routes a turn through its gates, in code, and never calls the model.

Every pass of the turn comes back here (after identity, retrieval, a tool round). The
controller looks at state and picks the next node: identity, retrieval, the host's own reads
(prefetch), a transfer the playbook requires, a write already decided (callback, order),
or ``agent``, the node that holds the model
call. Nothing in this module builds a prompt or talks to a provider.
"""
import asyncio
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_needed
from ecommerce_callcenter_agent.agent.handoff_brief import build_required_brief
from ecommerce_callcenter_agent.agent.handoff_rules import handoff_sent
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn

#: Origin of a write the host makes itself, because what to write is already decided.
HOST_WRITE = "host_write"

def _required_transfer(state: AgentState, context: LLMContext) -> dict | None:
    """The ``handoff_transfer`` call the host makes this turn, or None.

    Only for a required verdict, only if nothing was sent in the session, and only once per
    turn: after a failed attempt the model explains instead of the host trying again.
    """
    if context.final_continuation or context.crm_client is None or handoff_sent(state):
        return None
    verdict = classify_turn(state)["handoff"]
    if verdict["verdict"] != "required":
        return None
    if any(isinstance(m, AIMessage) and m.additional_kwargs.get("origin") == "harness_handoff"
           and m.additional_kwargs.get("turn_id") == state["turn_id"] for m in state["messages"]):
        return None
    return {"id": f"call_{uuid4().hex}", "name": "handoff_transfer",
            "args": {"brief": build_required_brief(state, verdict)}}


def _callback_slot_for_turn(state: AgentState):
    """Use the current request, or the immediately preceding offer it accepts."""
    from ecommerce_callcenter_agent.agent.turn_kind import (
        _acknowledged, previous_agent_reply, sentences,
    )
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot, callback_slot
    from ecommerce_callcenter_agent.perception.intent import YES, _CALLBACK, fold, read

    messages = state.get("messages") or []
    index = next((i for i in range(len(messages) - 1, -1, -1)
                  if isinstance(messages[i], HumanMessage) and isinstance(messages[i].content, str)
                  and messages[i].additional_kwargs.get("turn_id") == state.get("turn_id")), None)
    if index is None:
        return None
    # Canonical speech can drop "sáng/tối" when rendering HH:MM. Keep the customer's
    # original masked utterance so 7:30 in the morning does not become 19:30.
    text = messages[index].content
    previous = previous_agent_reply(state, before_index=index)
    reading = read(previous, text)
    if reading["revokes"] >= YES:
        return None
    said = callback_slot(text, state["call_date"])
    if said is not None:
        if reading["callback_agreed"] < YES:
            return None
        if isinstance(said, Ambiguous) and said.reason == "more_than_one_moment":
            # Resolve a bare repetition ("8h gọi anh") only against a time the customer
            # had already specified during this same call. Do not infer it from a past booking.
            for earlier in reversed(messages[:index]):
                if not isinstance(earlier, HumanMessage) or not isinstance(earlier.content, str):
                    continue
                if read("", earlier.content)["callback_agreed"] >= YES:
                    prior = callback_slot(earlier.content, state["call_date"])
                    if isinstance(prior, Slot) and prior.at in said.candidates:
                        return prior
                    break
        return said
    offer = next(iter(reversed(sentences(previous))), "")
    if offer.endswith("?") and "?" not in text and _CALLBACK.search(fold(offer)) and _acknowledged(text) \
            and isinstance(proposed := callback_slot(offer, state["call_date"]), Slot):
        return proposed
    return None


def _callback_moment(state: AgentState) -> str | None:
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot

    slot = _callback_slot_for_turn(state)
    if isinstance(slot, Slot):
        return slot.at
    if isinstance(slot, Ambiguous) and slot.reason == "time_window":
        return slot.candidates[0]
    return None


def callback_time_authorized(state: AgentState, requested: str) -> bool:
    """A write must be for a named minute or inside an explicit customer window."""
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot

    slot = _callback_slot_for_turn(state)
    if isinstance(slot, Slot):
        return requested == slot.at
    if isinstance(slot, Ambiguous) and slot.reason == "time_window":
        start, end = slot.candidates
        return start <= requested <= end
    if isinstance(slot, Ambiguous) and slot.reason == "outside_callback_hours":
        return requested in slot.candidates  # the provider must still reject an unavailable slot
    return False


def _callback_note(state: AgentState) -> str:
    """What the callback is about, for the person who makes it: a template, not model text."""
    from ecommerce_callcenter_agent.agent.checkout import checkout_view
    from ecommerce_callcenter_agent.perception.intent import reading_for_turn

    reading = reading_for_turn(state) or {}
    reason = {"hoi_nguoi_nha": "khách hỏi ý kiến người nhà",
              "can_nhac": "khách cân nhắc thêm"}.get(reading.get("deferral"), "khách hẹn gọi lại")
    try:
        name = ((checkout_view(state).get("focus") or {}).get("name"))
    except Exception:  # noqa: BLE001 - a note is still useful without the product
        name = None
    return f"Gọi lại theo hẹn: {reason}" + (f", đang quan tâm {name}" if name else "") + "."


def _host_callback(state: AgentState, context: LLMContext) -> dict | None:
    """The ``schedule_callback`` call the host makes this turn, or None.

    The customer agreed to a callback (read by the classifier) and their words, or the
    agent's proposal they accepted, name exactly one moment (read by structure): booking it
    is bookkeeping, so the host does it instead of asking the model to do calendar
    arithmetic. Anything less certain -- no reading, an unsure one, an ambiguous or missing
    moment, an earlier booking in this call, a required transfer -- is left to the model.
    """
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.perception.intent import NO, YES

    if context.final_continuation or context.crm_client is None:
        return None
    if state["identity"]["status"] != "resolved":
        return None
    reading = (state.get("intents") or {}).get(state["turn_id"])
    if reading is None or reading.get("callback_agreed", 0.0) < YES \
            or reading["revokes"] >= NO:
        return None
    if reading["asks"] >= YES:
        return None
    from ecommerce_callcenter_agent.agent.nodes.tool import _callback_additional_text, _callback_change_requested
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    if not (_callback_change_requested(state) or _callback_additional_text(current_customer_message(state))) and any(
            event.get("name") == "schedule_callback" and event.get("ok")
            for event in tool_events(state)):
        return None
    if any(isinstance(m, AIMessage) and m.additional_kwargs.get("origin") == HOST_WRITE
           and m.additional_kwargs.get("turn_id") == state["turn_id"] for m in state["messages"]):
        return None
    if classify_turn(state)["handoff"]["verdict"] == "required":
        return None
    moment = _callback_moment(state)
    if moment is None:
        return None
    return {"id": f"call_{uuid4().hex}", "name": "schedule_callback",
            "args": {"callback_at": moment, "note": _callback_note(state)}}


def _host_order(state: AgentState, context: LLMContext) -> dict | None:
    """The ``order_create`` call the host makes this turn, or None.

    The customer told the shop to place a new order (read by the classifier) and the checkout
    is complete in code: one product, its variant chosen, today's price quoted and heard,
    identity known, no change of price since. Creating it is then bookkeeping, done in this
    turn -- which matters when the go-ahead is the customer's last words -- and the model's
    reply reads the created order back (PB-09). Anything incomplete (size/colour to choose,
    several items, no quote, a change to an existing order, no or an unsure reading) is the
    model's to handle, and every guard of the tool node still runs on this call.
    """
    from ecommerce_callcenter_agent.agent.checkout import (
        assemble_order_create, checkout_view, order_args_from_view, order_refusal,
        retracted_skus, stated_multi_qty, tool_events,
    )
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
    from ecommerce_callcenter_agent.perception.intent import NO, YES, reading_for_turn

    if context.final_continuation or context.crm_client is None:
        return None
    reading = reading_for_turn(state)
    if reading is None or reading["acts_now"] < YES or reading.get("order_topic") != "dat_moi" \
            or reading["revokes"] >= NO:
        return None
    # High-risk irreversible write: only use the single-unit host shortcut when the basket
    # is unambiguously a single product with no retractions or multi-item references.
    if len(state.get("cart") or []) > 1 or retracted_skus(state):
        return None
    customer_msg = current_customer_message(state)
    if stated_multi_qty(customer_msg) is not None:
        return None
    named_now = {sku for _, sku in product_mentions(customer_msg)}
    if len(named_now) > 1:
        return None
    advised_brief = (state.get("call_brief") or {}).get("products_advised") or []
    if len(advised_brief) > 1 and not named_now:
        return None
    if any(isinstance(m, AIMessage) and m.additional_kwargs.get("origin") == HOST_WRITE
           and m.additional_kwargs.get("turn_id") == state["turn_id"] for m in state["messages"]):
        return None
    if classify_turn(state)["handoff"]["verdict"] == "required":
        return None
    view = checkout_view(state)
    if view.get("price_changed_since_heard"):
        return None
    args = order_args_from_view(view)
    if args is None:
        return None
    if any(event.get("name") == "order_create" and event.get("ok")
           for event in tool_events(state)):
        return None  # one order per call from the host; a second is the model's call
    args = assemble_order_create(state, args)
    if order_refusal(state, args) is not None:
        return None
    return {"id": f"call_{uuid4().hex}", "name": "order_create", "args": args}


def _identity_needed(state: AgentState) -> bool:
    identity = state["identity"]
    if state["orchestration"]["identity_attempted_for_turn_id"] == state["turn_id"]:
        return False
    entities = state.get("perception", {}).get("entities", [])
    supplied = any(
        e.get("source_turn_id") == state["turn_id"] and (
            (e.get("name") == "speaker_changed" and e.get("value") is True) or
            (e.get("name") in {"phone_ref", "fb_id_ref", "zalo_id_ref"} and
             e.get("value") != identity["identifiers"].get(e["name"])))
        for e in entities)
    # A shared number stays ambiguous until the caller says who they are. Re-entering the
    # node each turn costs no CRM call (the lookup is cached) and lets a name said in any
    # later turn select the caller, so what they say is remembered against them.
    return (supplied or identity["checked_revision"] != identity["input_revision"]
            or identity["status"] == "ambiguous")


def _route(state: AgentState, target: str) -> dict:
    return {"orchestration": {
        **state["orchestration"], "next_action": target, "task": None,
        "step_count": state["orchestration"]["step_count"] + 1,
    }}




async def orchestrator_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    """Pick the next node for this turn. Pure routing: no prompt, no model call.

    Order of the gates is fixed: identity, retrieval, prefetch, required transfer, a write
    already decided (a callback, an order), then the agent. The model decides what to say and
    which tool to call; the host acts only where the decision is already made: prefetched
    reads, a required transfer, a callback whose moment and agreement were both read, and an
    order the customer told the shop to place with a complete checkout (``host_write``).
    """
    context = runtime.context
    now = asyncio.get_running_loop().time()
    if state["orchestration"].get("budget_started_at") is None:
        # Patched into ``state`` rather than into each return: every result below is built
        # from ``state["orchestration"]``, so the start time rides along on all of them.
        state = {**state, "orchestration": {**state["orchestration"], "budget_started_at": now}}
    orchestration = state["orchestration"]
    identity = state["identity"]
    if _identity_needed(state):
        return _route(state, "identity")
    from ecommerce_callcenter_agent.agent.privacy_request import ERASURE_CONFIRMATION, erasure_reply

    if reply := erasure_reply(state, continuation=context.final_continuation):
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=reply, id=f"privacy-{state['turn_id']}", additional_kwargs={
                "turn_id": state["turn_id"], "erasure_confirmation": reply == ERASURE_CONFIRMATION,
                "privacy_response": True,
            })]}
    from ecommerce_callcenter_agent.agent.turn_kind import opening_greeting, order_acknowledgement

    if not context.final_continuation and (reply := opening_greeting(state) or order_acknowledgement(state)):
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=reply, additional_kwargs={"turn_id": state["turn_id"]})]}
    if not context.final_continuation and retrieval_needed(state):
        return _route(state, "retrieval")
    if context.opening_call:
        from ecommerce_callcenter_agent.agent.persona import customer_honorific

        who = customer_honorific(state) or "mình"
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=f"Dạ, em là trợ lý ảo của shop. {who.capitalize()} cần em giúp gì ạ?",
            additional_kwargs={"turn_id": state["turn_id"]})]}
    # Reads the stage says this turn needs, made by the host before the model is asked.
    # A tool error is not answered here with a fixed sentence: the agent node calls the
    # model with tool_choice=none and the model explains it in the shop's voice.
    # Before the model's first pass only: once it has run a tool round it is fetching what it
    # needs itself, and a read issued after that only adds a step to the turn.
    model_started = orchestration.get("tool_rounds", 0) > 0
    prefetch = [] if context.final_continuation or model_started else prefetch_plan(state)
    if prefetch:
        # Only reads this deployment's commerce server offers: one it lacks would be refused
        # by the action guard and leave a refusal record for a call nobody asked for.
        offered = ({spec.mcp_name for spec in await context.crm_client.list_tools()}
                   if context.crm_client is not None else set())
        prefetch = [call for call in prefetch if call["name"] in offered]
    if prefetch:
        # The host's own reads, run through the same path as the model's tool calls. Marked
        # as prefetch so they are not counted against the model's tool rounds.
        return {"orchestration": {**orchestration, "prefetched": True, "next_action": "tools",
                                  "task": None, "step_count": orchestration["step_count"] + 1},
                "messages": [AIMessage(content="", tool_calls=prefetch, additional_kwargs={
                    "turn_id": state["turn_id"], "origin": "prefetch",
                    "visibility": "private" if identity["status"] == "resolved"
                    else "conversation"})]}
    transfer = _required_transfer(state, context)
    if transfer:
        # Design 11.5: when the playbook requires a transfer, the host makes it. The model is
        # not asked to remember to, and the reply it writes next is about the result.
        return {"orchestration": {**orchestration, "next_action": "tools", "task": None,
                                  "step_count": orchestration["step_count"] + 1},
                "messages": [AIMessage(content="", tool_calls=[transfer], additional_kwargs={
                    "turn_id": state["turn_id"], "origin": "harness_handoff",
                    "visibility": "private" if identity["status"] == "resolved"
                    else "conversation"})]}
    from ecommerce_callcenter_agent.agent.checkout import pending_address_update

    host_already_wrote = any(isinstance(message, AIMessage)
                             and message.additional_kwargs.get("origin") == HOST_WRITE
                             and message.additional_kwargs.get("turn_id") == state["turn_id"]
                             for message in state["messages"])
    address_update = (pending_address_update(state) if context.crm_client is not None
                      and identity["status"] == "resolved" and not context.final_continuation
                      and not host_already_wrote else None)
    write = ({"id": f"call_{uuid4().hex}", "name": "order_update", "args": address_update}
             if address_update else _host_callback(state, context) or _host_order(state, context))
    if write:
        # A write whose content is already decided (a callback at the one moment the customer
        # agreed to; an order the customer told the shop to place, complete in code): the
        # host makes it, and the model's reply is about the result.
        return {"orchestration": {**orchestration, "next_action": "tools", "task": None,
                                  "step_count": orchestration["step_count"] + 1},
                "messages": [AIMessage(content="", tool_calls=[write], additional_kwargs={
                    "turn_id": state["turn_id"], "origin": HOST_WRITE,
                    "visibility": "private"})]}
    return _route(state, "agent")
