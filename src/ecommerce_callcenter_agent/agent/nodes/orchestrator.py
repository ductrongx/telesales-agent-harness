"""The controller: routes a turn through its gates, in code, and never calls the model.

Every pass of the turn comes back here (after identity, retrieval, a tool round). The
controller looks at state and picks the next node: identity, retrieval, the host's own reads
(prefetch), a transfer the playbook requires, a write already decided (callback, order),
or ``agent``, the node that holds the model
call. Nothing in this module builds a prompt or talks to a provider.
"""
import asyncio
import re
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
_VOICE_STOCK_QUESTION = re.compile(
    r"(?:(?:da|alo|shop oi|em oi|cho (?:anh|chi|em|minh) hoi)\s+)*"
    r"(?:(?P<product>.+?)\s+)?(?:con hang|co hang|co san|het hang|con(?=\s+(?:khong|chua)\b))"
    r"(?:\s+(?P<question>khong|chua))?"
    r"(?:\s+(?:a|em|anh|chi|shop|nha|vay))*"
)

_CANCEL_CALLBACK = re.compile(
    r"\b(?:huy|bo)\s+(?:giup\s+(?:(?:anh|chi|em|minh|toi)\s+)?)?(?:lich(?: hen)?|cuoc hen|hen)\b")
_CONDITIONAL_CANCEL = re.compile(r"\b(?:khong|dung|chua|khoi can|neu|co nen|co the)\b")
_CALLBACK_LOOKUP = re.compile(r"\b(?:lich (?:hen )?|cuoc hen )goi lai\b")
_MISSED_VOICE_CALLBACK = re.compile(
    r"\b(?:hen|cho|lich)\b.{0,45}\bgoi lai\b.{0,65}\b(?:chua (?:thay|duoc|co)|khong thay)"
    r".{0,25}\b(?:goi|lien he)\b"
)
_NEW_CALLBACK_TIME = re.compile(r"\b(?:goi lai|hen)\b.{0,20}\b(?:hom nay|ngay mai|mai|ngay kia|\d+ gio)\b")
_STATUS_QUESTION = re.compile(
    r"\b(?:may gio|gio nao|ngay nao|luc nao|khi nao|hien tai|hien dang|dang la|bi (?:thay )?doi|"
    r"kiem tra lai|xac nhan lai|nhac lai|con dung)\b")


def _cancel_clause(text: str) -> str | None:
    from ecommerce_callcenter_agent.perception.intent import fold

    if "?" in text:
        return None
    clauses = re.split(r"[.!;\n]+|\b(?:vẫn\s+)?giữ\b", text, flags=re.IGNORECASE)
    requested = [part for part in clauses if _CANCEL_CALLBACK.search(fold(part))
                 and not _CONDITIONAL_CANCEL.search(fold(part))]
    return requested[0] if len(requested) == 1 else None


def callback_cancel_requested(text: str) -> bool:
    return _cancel_clause(text) is not None


def callback_move_parts(text: str) -> tuple[str, str] | None:
    """Separate the old and new times in 'dời lịch ... sang ...'."""
    from ecommerce_callcenter_agent.agent.nodes.tool import _callback_change_text

    if not _callback_change_text(text):
        return None
    parts = re.split(r"\b(?:sang|thành)\b", text, maxsplit=1, flags=re.IGNORECASE)
    return (parts[0], parts[1]) if len(parts) == 2 else None


def _callback_target_candidates(rows, plan):
    return [
        row for row in rows
        if (not plan.get("target_id") or row["id"] == plan["target_id"])
        and (
            row["callback_at"] == plan.get("target_at")
            or not plan.get("target_at") and (
                row["callback_at"][:10] == plan.get("target_date")
                or row["callback_at"][11:16] == plan.get("target_clock")
                or row["callback_at"][8:10] == plan.get("target_day")
                or not plan.get("target_required")
            )
        )
    ]


def _callback_day_number(text: str) -> str | None:
    match = re.fullmatch(r"(?:ngày\s+)?(0?[1-9]|[12][0-9]|3[01])", text.strip(), re.I)
    return match[1].zfill(2) if match else None


def _expand_callback_day(text: str, today) -> str:
    import calendar

    match = re.search(r"\bngày\s+(0?[1-9]|[12][0-9]|3[01])\b(?!\s*(?:[/.-]\s*\d|tháng\b))", text, re.I)
    if not match:
        return text
    day = int(match[1])
    year, month = today.year, today.month
    while (year, month, day) < (today.year, today.month, today.day) or day > calendar.monthrange(year, month)[1]:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return text[:match.start(1)] + f"{day:02d}/{month:02d}/{year}" + text[match.end(1):]


def callback_move_confirmation(text: str) -> tuple[str, str] | None:
    """Read a verb with an omitted object. Callers must supply callback context."""
    from ecommerce_callcenter_agent.agent.turn_kind import _acknowledged
    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.perception.datetimes import names_a_moment

    if "?" in text:
        return None
    parts = re.split(r"\b(?:đổi|dời|chuyển)(?:\s+hẳn)?\s+sang\s+", text, maxsplit=1, flags=re.I)
    if len(parts) == 2 and not re.search(r"\bneu\b", normalise(parts[1])) and names_a_moment(parts[1]):
        prefix = re.sub(r"\bxac nhan\b", "duoc", normalise(parts[0])).strip()
        if not prefix or _acknowledged(prefix):
            return parts[0], parts[1]
    return None


def _callback_cancel(state: AgentState, context: LLMContext) -> dict | None:
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.perception.datetimes import Slot, callback_slot, names_a_moment

    reader = getattr(getattr(context, "trust", None), "open_callbacks", None)
    if not reader or context.final_continuation:
        return None
    text = current_customer_message(state)
    previous = next((message for message in reversed(state["messages"])
                     if isinstance(message, AIMessage) and message.content), None)
    from ecommerce_callcenter_agent.perception.intent import fold

    clarification = (
        previous is not None and previous.additional_kwargs.get("callback_cancel_clarification")
        and re.match(r"^\s*(?:(?:lịch|lúc|ngày|vào)\b|\d)", text, re.IGNORECASE)
        and "?" not in text and not _CONDITIONAL_CANCEL.search(fold(text)) and names_a_moment(text))
    cancel_text = _cancel_clause(text)
    if not cancel_text and not clarification:
        return None
    if classify_turn(state)["handoff"]["verdict"] == "required":
        return None
    ref = state["identity"].get("customer_ref") if state["identity"]["status"] == "resolved" else None
    candidates = reader(ref) if ref else []
    target_text = cancel_text or text
    if names_a_moment(target_text):
        # Read the moment from the words as said: a hotline's canonical text already has
        # "mai" written out as a date counted from call_date, not from the callback clock.
        said = _turn_said_text(state) or target_text
        slot = callback_slot(_cancel_clause(said) or said, callback_today(state, context))
        candidates = [row for row in candidates if isinstance(slot, Slot) and row["callback_at"] == slot.at]
    notice = None
    if len(candidates) == 1:
        target = candidates[0]
        notice = {"action": "cancel", "turn_id": state["turn_id"], "customer_ref": ref,
                  "target_id": target["id"], "expected_at": target["callback_at"],
                  "callback_at": target["callback_at"]}
        reply = "Dạ, em đã hủy lịch hẹn gọi lại theo yêu cầu ạ."
    elif ref:
        reply = "Dạ, chị cho em xin ngày và giờ của lịch gọi lại cần hủy để em kiểm tra ạ?"
    else:
        reply = "Dạ, em cần xác minh thông tin khách hàng trước khi hủy lịch gọi lại ạ."
    patch = {**_route(state, "respond"), "callback_plan": None, "messages": [AIMessage(
        content=reply, additional_kwargs={"turn_id": state["turn_id"],
                                         "callback_cancel_clarification": bool(ref and not notice)})]}
    if notice:
        patch["callback_notices"] = [*(state.get("callback_notices") or []), notice]
    return patch


def _callback_status(state: AgentState, context: LLMContext) -> dict | None:
    """Answer schedule questions from the same committed rows that staff see."""
    from ecommerce_callcenter_agent.agent.nodes.respond import _format_callback_vi
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.agent.working import normalise

    reader = getattr(getattr(context, "trust", None), "open_callbacks", None)
    if not reader or context.final_continuation:
        return None
    text = current_customer_message(state)
    words = normalise(text)
    asks_status = _CALLBACK_LOOKUP.search(words) and _STATUS_QUESTION.search(words)
    missed_voice = (getattr(context, "output_mode", None) == "speech" and _MISSED_VOICE_CALLBACK.search(words)
                    and not _NEW_CALLBACK_TIME.search(words))
    if (not (asks_status or missed_voice) or callback_move_parts(text)
            or classify_turn(state)["handoff"]["verdict"] == "required"):
        return None
    identity = state["identity"]
    ref = identity.get("customer_ref") if identity["status"] == "resolved" else None
    rows = reader(ref) if ref else []
    if not ref:
        reply = "Dạ, em cần xác minh hồ sơ trước khi kiểm tra lịch gọi lại ạ."
    elif not rows:
        reply = "Dạ, hiện em chưa thấy lịch gọi lại đang mở trong hồ sơ ạ."
    else:
        times = [_format_callback_vi(row["callback_at"]) for row in rows]
        reply = (f"Dạ, lịch gọi lại hiện là {times[0]} ạ." if len(times) == 1 else
                 f"Dạ, mình đang có {len(times)} lịch gọi lại: {', '.join(times)} ạ.")
    return {**_route(state, "respond"), "messages": [AIMessage(
        content=reply, additional_kwargs={"turn_id": state["turn_id"]})]}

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


def _callback_slot_for_turn(state: AgentState, today: str | None = None):
    """Use the current request, or the immediately preceding offer it accepts.

    ``today`` is the callback day (``callback_today``); without one -- the eval runner, the
    CLI -- the BTC ``call_date`` stays the reference, as before.
    """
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
    today = today or state["call_date"]
    # Canonical speech can drop "sáng/tối" when rendering HH:MM. Keep the customer's
    # original masked utterance so 7:30 in the morning does not become 19:30.
    text = messages[index].content
    previous = previous_agent_reply(state, before_index=index)
    reading = read(previous, text)
    if reading["revokes"] >= YES:
        return None
    move = callback_move_parts(text)
    said = callback_slot(move[1] if move else text, today)
    if said is not None:
        if reading["callback_agreed"] < YES:
            return None
        if isinstance(said, Ambiguous) and said.reason == "more_than_one_moment":
            # Resolve a bare repetition ("8h gọi anh", "lúc chín giờ") against an explicit
            # moment named earlier in THIS same call (question or agreement) or accepted
            # in the agent's preceding reply. Do not infer it from a past call.
            if previous and isinstance(prior := callback_slot(previous, today), Slot) \
                    and _CALLBACK.search(fold(previous)) and prior.at in said.candidates:
                return prior
            for earlier in reversed(messages[:index]):
                if not isinstance(earlier, HumanMessage) or not isinstance(earlier.content, str):
                    continue
                if read("", earlier.content)["revokes"] >= YES:
                    break
                prior = callback_slot(earlier.content, today)
                if prior is not None:
                    if isinstance(prior, Slot) and _CALLBACK.search(fold(earlier.content)) \
                            and prior.at in said.candidates:
                        return prior
                    break
        return said
    offer = next(iter(reversed(sentences(previous))), "")
    if offer.endswith("?") and "?" not in text and _CALLBACK.search(fold(offer)) and _acknowledged(text) \
            and isinstance(proposed := callback_slot(offer, today), Slot):
        return proposed
    return None


def _callback_moment(state: AgentState, today: str | None = None) -> str | None:
    from ecommerce_callcenter_agent.callback_rules import check_callback_time, mandatory_callback_move
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot

    slot = _callback_slot_for_turn(state, today)
    if isinstance(slot, Slot):
        return slot.at
    if isinstance(slot, Ambiguous) and slot.reason == "time_window":
        return slot.candidates[0]
    if isinstance(slot, Ambiguous) and slot.reason == "outside_callback_hours":
        requested = slot.candidates[0]
        if mandatory_callback_move(requested, check_callback_time(requested)):
            return requested
    return None


def callback_time_authorized(state: AgentState, requested: str, today: str | None = None) -> bool:
    """A write must be for a named minute or inside an explicit customer window."""
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot

    if callback_question(_turn_said_text(state)):
        # "9h mai được không?" names a moment but asks about it: the workflow answers with a
        # confirmation question, and the model's tool call is held to the same rule.
        return False
    slot = _callback_slot_for_turn(state, today)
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
    from ecommerce_callcenter_agent.agent.turn_kind import _acknowledged, current_customer_message

    if context.final_continuation or context.crm_client is None:
        return None
    if state["identity"]["status"] != "resolved":
        return None
    today = callback_today(state, context)
    reading = (state.get("intents") or {}).get(state["turn_id"])
    if reading is None or reading["revokes"] >= NO:
        return None
    if reading.get("callback_agreed", 0.0) < YES and not (
            _acknowledged(current_customer_message(state)) and _callback_moment(state, today)):
        return None
    if reading["asks"] >= YES:
        return None
    from ecommerce_callcenter_agent.agent.nodes.tool import _callback_additional_text, _callback_change_requested
    if not _callback_change_requested(state, today) and not _callback_additional_text(current_customer_message(state) or "") and any(
            event.get("name") == "schedule_callback" and event.get("ok")
            for event in tool_events(state)):
        return None
    if any(isinstance(m, AIMessage) and m.additional_kwargs.get("origin") == HOST_WRITE
           and m.additional_kwargs.get("turn_id") == state["turn_id"] for m in state["messages"]):
        return None
    if classify_turn(state)["handoff"]["verdict"] == "required":
        return None
    moment = _callback_moment(state, today)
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
    from ecommerce_callcenter_agent.agent.basket import revised_basket_order
    from ecommerce_callcenter_agent.agent.checkout import (
        assemble_order_create, checkout_view, order_args_from_view, order_refusal,
        priced_delivery_order, retracted_skus, stated_multi_qty, tool_events,
    )
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
    from ecommerce_callcenter_agent.perception.intent import NO, YES, reading_for_turn

    if context.final_continuation or context.crm_client is None:
        return None
    if (classify_turn(state)["handoff"]["verdict"] == "required"
            or any(isinstance(message, AIMessage) and message.additional_kwargs.get("origin") == HOST_WRITE
                   and message.additional_kwargs.get("turn_id") == state["turn_id"] for message in state["messages"])
            or any(event["name"] == "order_create" and event["ok"] for event in tool_events(state))):
        return None
    if revision := revised_basket_order(state):
        args = assemble_order_create(state, revision)
        refusal = order_refusal(state, args)
        if refusal is None or (context.require_checkout_readback and refusal == "basket_confirmation_required"):
            return {"id": f"call_{uuid4().hex}", "name": "order_create", "args": args}
    if (delivery := priced_delivery_order(state)) is not None:
        args = assemble_order_create(state, delivery)
        if order_refusal(state, args) is None:
            return {"id": f"call_{uuid4().hex}", "name": "order_create", "args": args}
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
    view = checkout_view(state)
    if view.get("price_changed_since_heard"):
        return None
    args = order_args_from_view(view)
    if args is None:
        return None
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
            or identity["status"] == "ambiguous"
            or (identity["status"] == "error" and bool((state.get("callback_plan") or {}).get("confirmed_at"))))


def _route(state: AgentState, target: str) -> dict:
    return {"orchestration": {
        **state["orchestration"], "next_action": target, "task": None,
        "step_count": state["orchestration"]["step_count"] + 1,
    }}


async def _voice_inventory(state: AgentState, context: LLMContext) -> dict | None:
    """Route an explicit one-product availability question through the guarded inventory read."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message, previous_agent_reply
    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    if context.output_mode != "speech" or context.final_continuation or context.crm_client is None:
        return None
    raw = current_customer_message(state)
    text = normalise(re.sub(r"[,.!?…]+", " ", raw))
    match = _VOICE_STOCK_QUESTION.fullmatch(text)
    if match is None:
        return None
    product_text = match["product"] or ""
    if classify_turn(state)["handoff"]["verdict"] == "required":
        return None
    resolver = default_resolver()
    clarifying = "Dạ, mình muốn kiểm tra tồn kho mẫu nào ạ?"
    referring = not product_text or re.fullmatch(r"(?:(?:mau|may|san pham|cai) )?(?:do|nay|kia)", product_text)
    is_question = bool(match["question"] or "?" in raw)
    if referring and not is_question:
        return None
    spoken = previous_agent_reply(state) if referring else product_text
    skus = {sku for _, sku in product_mentions(spoken)}
    if referring and len(skus) != 1:
        return _voice_inventory_reply(state, clarifying)
    if len(skus) != 1:
        if is_question and re.fullmatch(r"[a-z0-9]{2,}(?:-[a-z0-9]+)+", product_text):
            return _voice_inventory_reply(state, "Dạ, em chưa nghe rõ mã sản phẩm. Mình nhắc lại giúp em ạ?")
        if _brand_only(product_text, resolver):
            return _voice_inventory_reply(state, clarifying)
        return None
    sku, = skus
    product = resolver.product(sku)
    if product is None or resolver.has_variants(sku):
        return None
    name = product["name"]
    brand = product.get("brand")
    brand_match = re.search(rf"\b{re.escape(brand)}\b", name, re.I) if brand else None
    short_name = name[brand_match.start():] if brand_match else name
    # A product mention inside a longer request is insufficient for a one-sentence answer.
    if not referring and product_text not in {normalise(name), normalise(short_name), normalise(sku)}:
        if _brand_only(product_text, resolver):
            return _voice_inventory_reply(state, clarifying)
        return None

    orchestration = state["orchestration"]
    turn_id = state["turn_id"]
    attempts = [e for e in tool_events(state) if e["turn_id"] == turn_id
                and e["name"] == "inventory_check" and e["args"].get("sku") == sku]
    if attempts:
        last = attempts[-1]
        data = last["data"]
        if not last["ok"] or data.get("sku") != sku or not isinstance(data.get("in_stock"), bool):
            return None
        availability = ("đã ngừng bán" if data.get("discontinued") is True
                        else "còn hàng" if data["in_stock"] else "hiện hết hàng")
        return _voice_inventory_reply(state, f"Dạ, {short_name} {availability} ạ.")
    if orchestration.get("prefetched") or orchestration.get("tool_rounds", 0):
        return None
    if not any(spec.mcp_name == "inventory_check" for spec in await context.crm_client.list_tools()):
        return None
    patch = _route(state, "tools")
    patch["orchestration"]["prefetched"] = True
    return {**patch, "messages": [AIMessage(content="", tool_calls=[{
        "id": f"call_{uuid4().hex}", "name": "inventory_check",
        "args": {"sku": sku, "on": state["call_date"]},
    }], additional_kwargs={"turn_id": turn_id, "origin": "voice_inventory",
                            "visibility": "conversation"})]}


def _brand_only(text: str, resolver) -> bool:
    from ecommerce_callcenter_agent.agent.working import normalise

    label = re.sub(r"^(?:mau|may|san pham|cai) | (?:do|nay|kia)$", "", text)
    return bool(label and any(normalise(product.get("brand", "")) == label
                              for product in resolver.products.values()))


def _voice_inventory_reply(state: AgentState, text: str) -> dict:
    return {**_route(state, "respond"), "messages": [AIMessage(
        content=text, additional_kwargs={"turn_id": state["turn_id"], "visibility": "conversation"})]}


async def _callback_workflow(state: AgentState, context: LLMContext) -> dict | None:
    """Advance the operational callback without asking the model to reconstruct consent."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.nodes.respond import _format_callback_vi
    from ecommerce_callcenter_agent.agent.nodes.tool import (
        _callback_additional_text, _callback_change_text, _identity_record,
    )
    from ecommerce_callcenter_agent.agent.turn_kind import _acknowledged, previous_agent_reply
    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.callback_rules import check_callback_time, mandatory_callback_move
    from ecommerce_callcenter_agent.perception.datetimes import (
        Ambiguous, Slot, callback_clock_hint, callback_date_hint, callback_slot, callback_window_hint,
        names_a_moment,
    )
    from ecommerce_callcenter_agent.perception.intent import YES, read
    from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext

    trust = getattr(context, "trust", None)
    if not getattr(trust, "open_callbacks", None) or context.final_continuation or context.crm_client is None:
        return None
    if classify_turn(state)["handoff"]["verdict"] == "required":
        return None
    turn_id = state["turn_id"]
    text = next((m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage)
                 and isinstance(m.content, str) and m.additional_kwargs.get("turn_id") == turn_id), "")
    plan = dict(state.get("callback_plan") or {})
    previous_plan = plan.copy()
    clock = _callback_clock(state, context)
    business_date = clock.date().isoformat()

    def reply(content, status, **fields):
        updated = {**plan, **fields, "status": status}
        return {**_route(state, "respond"), "callback_plan": updated,
                "messages": [AIMessage(content=content, additional_kwargs={"turn_id": turn_id})]}

    def propose(at, reason):
        when = f"{_format_callback_vi(at)}/{at[:4]}"
        return reply(f"Dạ, {reason}. Chị có đồng ý để em gọi lại lúc {when} không ạ?",
                     "awaiting_confirmation", confirmed_at=None, proposed_at=at,
                     proposal_turn=turn_id, attempt_turn=None)

    if plan.get("attempt_turn") == turn_id:
        events = [e for e in tool_events(state) if e["name"] == "schedule_callback" and e["turn_id"] == turn_id]
        if any(n.get("turn_id") == turn_id for n in state.get("callback_notices") or []):
            action = "dời lịch" if plan["operation"] == "reschedule" else "đặt lịch"
            when = _format_callback_vi(plan["confirmed_at"])
            return reply(f"Dạ, em đã {action} gọi lại vào {when} ạ.", "awaiting_commit")
        error = (events[-1].get("error") or {}) if events else {}
        if error.get("code") == "callback_change_unidentified":
            return reply("Dạ em chưa xác định được lịch cần đổi. Chị cho em xin cả ngày giờ cũ và ngày giờ mới ạ?",
                         "awaiting_target", confirmed_at=None)
        proposed = error.get("proposed_callback_at")
        if proposed:
            return propose(proposed, error.get("reason") or "khung giờ làm việc đã thay đổi")
        return reply("Dạ em chưa lưu được lịch. Chị có thể yêu cầu em thử lại ạ.", "error")

    reading = read("", text)
    # Interpret short assent in the callback context without changing purchase consent.
    assent = re.sub(r"\b(?:dong y|chot(?: (?:gio|lich)(?: do| nay)?)?|nhan cuoc goi)\b",
                    "duoc", normalise(text))
    if plan.get("status") == "awaiting_confirmation":
        assent = re.sub(r"\b(?:toi |anh |chi |em )?xac nhan (?:lich|gio) goi lai(?: (?:do|nay))?\b",
                        "duoc", assent)
    assent = re.sub(r"\b(?:oki|okey)\b", "oke", assent)
    assent = re.sub(r"\be\b", "em", assent)
    ack = "?" not in text and _acknowledged(assent)
    active = plan.get("status") not in (None, "stored", "declined")
    move = callback_move_parts(text)
    if (not move and plan.get("status") == "awaiting_target" and plan.get("requested_at")
            and "?" not in text and names_a_moment(text)
            and not reading["order_topic"] and reading["revokes"] < YES):
        move = (text, plan["requested_at"].replace("T", " "))
    shorthand_move = False
    if not move and "?" not in text and reading["revokes"] < YES and not reading["order_topic"]:
        parts = re.split(r"\s+sang\s+", text, maxsplit=1, flags=re.I)
        if len(parts) == 2 and (_callback_day_number(parts[0]) or re.fullmatch(
                r"(?:lúc\s+)?\d{1,2}\s*(?:h\s*\d{0,2}|:\d{2}|giờ(?:\s+\d{1,2})?)"
                r"(?:\s+(?:sáng|trưa|chiều|tối))?", parts[0].strip(), re.I)) \
                and names_a_moment(parts[1]):
            ref = state["identity"].get("customer_ref") if state["identity"]["status"] == "resolved" else None
            if (active and plan.get("operation") == "reschedule") or (ref and trust.open_callbacks(ref)):
                move = (parts[0], parts[1])
                shorthand_move = True
    # The answer to "lịch cũ là lúc nào?" names the old appointment: it continues the plan.
    target_answer = bool(move) and plan.get("status") == "awaiting_target"
    contextual_move = False
    if (not move and reading["revokes"] < YES and reading["acts_now"] < YES
            and (parts := callback_move_confirmation(text))):
        # A confirmation can omit the object ("xác nhận đổi hẳn sang ...").
        # Resolve it as a callback only in this verified conversation's callback context.
        ref = state["identity"].get("customer_ref") if state["identity"]["status"] == "resolved" else None
        if (active and plan.get("operation") == "reschedule") or (ref and trust.open_callbacks(ref)):
            move, contextual_move = parts, True
    time_text = move[1] if move else text
    if not move:
        # A rejected old time or a promise to keep another appointment is not
        # another candidate for the requested callback.
        clauses = re.split(r"[,.!;\n]+|\b(?:vẫn\s+)?giữ\b", text, flags=re.IGNORECASE)
        requested_clauses = [part for part in clauses
                             if names_a_moment(part) and read("", part)["callback_agreed"] >= YES]
        if len(requested_clauses) == 1:
            time_text = requested_clauses[0]
    if move:
        time_text = _expand_callback_day(time_text, clock.date())
    mentions_time = names_a_moment(time_text)
    retry = "?" not in text and bool(re.search(r"\bthử lại\b", text, re.I))
    retry_preview = (retry and plan.get("status") == "error"
                     and not plan.get("confirmed_at") and plan.get("requested_at"))
    # A reply that only names a moment ("Ngày 5/12/2026 được không em?", "9 giờ tối nhé")
    # answers the callback being discussed. Read here, by structure, so the model is never
    # asked to redo the calendar; outside a callback context nothing changes.
    current = next((i for i in range(len(state["messages"]) - 1, -1, -1)
                    if isinstance(state["messages"][i], HumanMessage)
                    and state["messages"][i].additional_kwargs.get("turn_id") == turn_id), None)
    in_context = (not move and not retry and reading["revokes"] < YES and not reading["order_topic"]
                  and callback_reply_in_context(text, previous_agent_reply(state, before_index=current),
                                                active=active))
    # An open plan does not make every sentence with a date a callback answer: "giao hàng
    # ngày 10/12 được không" changes business, and the plan is left exactly as it was.
    named = (shorthand_move or contextual_move or target_answer or reading["callback_agreed"] >= YES
             or (in_context and not (active and ack)))
    # Outside an open plan, a bare moment is not consent: the customer is asked to confirm it.
    confirm_first = in_context and not active and reading["callback_agreed"] < YES
    if active and (reading["revokes"] >= YES or (
            not named and re.match(r"^(?:dạ[, ]+)?(?:không được|không tiện|thôi khỏi|không cần)\b", text, re.I))):
        return reply("Dạ, em sẽ để nguyên lịch hiện tại ạ.", "declined", confirmed_at=None)
    if named and not mentions_time and not active:
        operation = "reschedule" if _callback_change_text(text) else "add" if _callback_additional_text(text) else "create"
        plan = {"operation": operation}
        return reply("Dạ, chị muốn em gọi lại vào ngày nào, lúc mấy giờ ạ?", "awaiting_time")
    if (named and mentions_time) or retry_preview:
        day = callback_date_hint(time_text, business_date)
        slot = Slot(plan["requested_at"]) if retry_preview else callback_slot(time_text, business_date)
        clock_hint = callback_clock_hint(time_text)
        has_period = bool(re.search(r"\b(?:sáng|trưa|chiều|tối)\b", time_text, re.I))
        if (active or in_context) and not retry_preview:
            saved_day = plan.get("date_hint")
            # A clock alone completes the day already given in this plan ("9h30" after
            # "ngày 5/12"); a day alone completes the clock already given (below).
            combined = (callback_slot(f"{time_text} {saved_day}", business_date)
                        if not day and slot is None and saved_day else None)
            if combined is not None:
                slot, day = combined, saved_day
            elif day and slot is None and (plan.get("time_hint") or plan.get("clock_hint")) \
                    and not has_period:
                # The stored phrase keeps both ends of a window ("3 tới 5 giờ chiều").
                slot = callback_slot(f"{day} {plan.get('time_hint') or plan['clock_hint']}", business_date)
            elif not day and (slot is None and has_period or isinstance(slot, Ambiguous)
                              and slot.reason == "invalid_or_ambiguous_time"):
                day = plan.get("date_hint")
        old = callback_slot(move[0], business_date) if move else None
        kind = "reschedule" if move or _callback_change_text(text) else "add" if _callback_additional_text(text) else "create"
        if active and kind == "create":
            kind = plan.get("operation", "create")
        target_at = old.at if isinstance(old, Slot) else None
        if isinstance(old, Ambiguous) and old.reason == "outside_callback_hours":
            target_at = old.candidates[0]
        target_day = _callback_day_number(move[0]) if move else None
        explicit_target = bool(move and (target_day or names_a_moment(move[0])))
        target_date = target_clock = None
        if explicit_target and old is None:
            target_date = callback_date_hint(move[0], business_date)
            if not target_date:
                target_clock = callback_clock_hint(move[0])
        target_hints = dict(target_date=target_date, target_clock=target_clock, target_day=target_day)
        if active and not explicit_target:
            target_hints = {key: plan.get(key) for key in target_hints}
        if not explicit_target and active:
            target_at = plan.get("target_at")
        target_id = plan.get("target_id") if active and not explicit_target else None
        target_required = explicit_target or (active and plan.get("target_required", False))
        if isinstance(slot, Slot):
            requested = slot.at
        elif isinstance(slot, Ambiguous) and slot.reason in ("outside_callback_hours", "time_window"):
            requested = slot.candidates[0]
        else:
            partial = {**target_hints, "operation": kind, "target_at": target_at, "target_id": target_id,
                       "target_required": target_required, "confirmed_at": None, "proposed_at": None,
                       "date_hint": day or plan.get("date_hint"),
                       "clock_hint": clock_hint or plan.get("clock_hint"),
                       "time_hint": plan.get("time_hint")}
            window = callback_window_hint(time_text) if not day else None
            if window:
                # Spoken-window form, both ends 24 h: "15 tới 17 giờ", read back as a window.
                end_minute = window[1][3:]
                partial["time_hint"] = (f"{int(window[0][:2])} tới {int(window[1][:2])} giờ"
                                        + (f" {end_minute}" if end_minute != "00" else ""))
            if slot is None and day:
                partial["clock_hint"] = partial["time_hint"] = None
                return reply("Dạ, chị muốn em gọi lại lúc mấy giờ ạ?", "awaiting_time", **partial)
            if day:
                partial["clock_hint"] = partial["time_hint"] = None
                prompt = ("Dạ, giờ gọi lại chưa hợp lệ. Chị cho em một giờ khác ạ?"
                          if isinstance(slot, Ambiguous) and slot.reason == "invalid_or_ambiguous_time"
                          else "Dạ, chị chọn giúp em một giờ gọi lại cụ thể ạ?")
                return reply(prompt, "awaiting_time", **partial)
            if clock_hint or plan.get("clock_hint") or window:
                partial.update(date_hint=None, needs_callback_date=True)
                reason = {"invalid_date": "ngày chị nêu không hợp lệ",
                          "weekday_date_mismatch": "thứ và ngày chị nêu chưa khớp"}.get(
                              slot.reason if isinstance(slot, Ambiguous) else "")
                if reason is None and window:
                    return reply(f"Dạ, chị muốn em gọi lại trong khoảng {window[0]}–{window[1]} vào ngày nào ạ?",
                                 "awaiting_time", **partial)
                if reason is None and (kept := partial["clock_hint"]):
                    # The clock is kept; only the day is missing. Never assume today.
                    return reply(f"Dạ, chị muốn em gọi lại lúc {kept} vào ngày nào ạ?",
                                 "awaiting_time", **partial)
                reason = reason or "em chưa xác định được ngày"
                return reply(f"Dạ, {reason}. Chị cho em ngày gọi lại cụ thể ạ?", "awaiting_time", **partial)
            return reply("Dạ, chị cho em một ngày và giờ gọi lại cụ thể ạ?", "awaiting_time", **partial)
        plan = {**target_hints, "requested_at": requested, "operation": kind, "time_hint": None,
                "date_hint": requested[:10], "clock_hint": requested[11:],
                "target_at": target_at, "target_id": target_id, "target_required": target_required}
        if kind == "reschedule" and not plan["target_id"] and state["identity"]["status"] == "resolved":
            candidates = _callback_target_candidates(trust.open_callbacks(state["identity"]["customer_ref"]), plan)
            if len(candidates) == 1:
                plan.update(target_id=candidates[0]["id"], target_at=candidates[0]["callback_at"])
        decision = check_callback_time(requested, now=clock)
        # “Hẹn gọi lúc 10:30 để tư vấn” commits to the time. A question about
        # availability (“gọi lúc 10:30 được không?”) still needs confirmation.
        time_request = re.sub(r"\bđể\s+(?:tư vấn|báo giá|kiểm tra(?: giúp)?)\b",
                              "để", text, flags=re.IGNORECASE)
        asks_about_time = confirm_first or callback_question(text) or reading["asks"] >= YES and (
            time_request == text or bool(re.search(r"\bneu\b", normalise(text)))
            or read("", time_request)["asks"] >= YES)
        same_agreement = (previous_plan.get("requested_at") == requested
                          and previous_plan.get("confirmed_at") == decision.callback_at
                          and previous_plan.get("operation") == kind
                          and previous_plan.get("target_at") == plan.get("target_at")
                          and all(previous_plan.get(key) == plan.get(key) for key in target_hints))
        if same_agreement and not asks_about_time:
            plan = previous_plan
        elif not asks_about_time and mandatory_callback_move(requested, decision):
            plan.update(confirmed_at=decision.callback_at, calendar_move_reason=decision.reason)
        elif decision.reason_code:
            name = getattr(context.crm_client, "resolve", lambda _: None)("callback_preview")
            if isinstance(name, str) and decision.reason_code != "callback_in_past":
                preview = await context.crm_client.call_tool(
                    name, {"callback_at": requested}, trusted_context=TrustedContext("preview callback hours"))
                if not preview.ok or not isinstance(preview.data, dict) \
                        or preview.data.get("callback_at") != decision.callback_at:
                    return reply("Dạ em chưa kiểm tra được giờ hẹn. Chị có thể yêu cầu em thử lại ạ.", "error")
            return propose(decision.callback_at, decision.reason)
        elif asks_about_time:
            when = f"{_format_callback_vi(requested)}/{requested[:4]}"
            return reply(f"Dạ, chị có muốn em đặt lịch gọi lại lúc {when} không ạ?",
                         "awaiting_confirmation", proposed_at=requested, proposal_turn=turn_id)
        else:
            plan["confirmed_at"] = requested
    elif ack and plan.get("status") == "awaiting_confirmation":
        # A late hotline greeting can arrive after the scheduling prompt. Only a
        # conversational reply can supersede the proposal the customer is answering.
        previous = next((m for m in reversed(state["messages"])
                         if isinstance(m, AIMessage) and m.content and not m.tool_calls
                         and not m.additional_kwargs.get("call_opening")), None)
        if previous is None or previous.additional_kwargs.get("turn_id") != plan.get("proposal_turn"):
            return None
        plan["confirmed_at"] = plan.get("proposed_at")
    elif not plan.get("confirmed_at") or plan.get("status") not in ("awaiting_contact", "error"):
        return None
    elif not (ack or any(e.get("source_turn_id") == turn_id and e.get("name") in
                         ("phone_ref", "customer_name", "name_ref")
                         for e in (state.get("perception") or {}).get("entities", []))
              or retry):
        return None

    confirmed = plan["confirmed_at"]
    decision = check_callback_time(confirmed, now=clock)
    if decision.reason_code:
        return propose(decision.callback_at, decision.reason)
    record = _identity_record(state, context) or {}
    phone = record.get("phone") or (record.get("customer") or {}).get("phone")
    if not phone:
        if state["identity"]["status"] == "error":
            return reply("Dạ em chưa kiểm tra được thông tin liên hệ. Chị có thể yêu cầu em thử lại ạ?", "error")
        if state["identity"]["status"] == "ambiguous":
            return reply("Dạ, chị cho em xin tên để xác định đúng hồ sơ ạ?", "awaiting_contact")
        return reply("Dạ, chị cho em xin số điện thoại để gọi lại ạ?", "awaiting_contact")
    ref = state["identity"]["customer_ref"]
    rows = trust.open_callbacks(ref)
    operation = plan["operation"]
    if (plan.get("target_id") and any(r["id"] == plan["target_id"] and r["callback_at"] == confirmed for r in rows)):
        return reply(f"Dạ, lịch gọi lại hiện là {_format_callback_vi(confirmed)} ạ.", "stored")
    if (operation == "create" and not rows and previous_plan.get("status") == "stored"
            and previous_plan.get("customer_ref") == ref
            and previous_plan.get("confirmed_at") == confirmed):
        return reply("Dạ, giờ hẹn này đã được ghi nhận rồi ạ.", "stored", customer_ref=ref)
    if operation == "create" and rows:
        operation = "reschedule"
    if operation == "reschedule":
        candidates = _callback_target_candidates(rows, plan)
        if len(candidates) != 1:
            return reply("Dạ em chưa xác định được lịch cần đổi. Chị cho em xin ngày giờ của lịch cũ ạ?",
                         "awaiting_target", confirmed_at=None)
        plan.update(target_id=candidates[0]["id"], target_at=candidates[0]["callback_at"])
    if any(r["callback_at"] == confirmed and (operation != "reschedule" or r["id"] == plan["target_id"])
           for r in rows):
        return reply(f"Dạ, lịch gọi lại hiện là {_format_callback_vi(confirmed)} ạ.", "stored")
    plan.update(operation=operation, customer_ref=ref, status="executing", attempt_turn=turn_id)
    call = {"id": f"call_{uuid4().hex}", "name": "schedule_callback",
            "args": {"callback_at": confirmed, "note": _callback_note(state)}}
    return {**_route(state, "tools"), "callback_plan": plan, "messages": [AIMessage(
        content="", tool_calls=[call], additional_kwargs={
            "turn_id": turn_id, "origin": HOST_WRITE, "visibility": "private"})]}


#: Words a reply may hold besides the moment itself and still be only a moment:
#: politeness, address, assent/question tails and the vocabulary of dates and clocks.
_MOMENT_ONLY_WORDS = re.compile(
    r"\b(?:da|vang|u|um|ok|oke|okay|okie|vay|the|thi|nhe|nha|nhen|a|ah|duoc|khong|ko|k|"
    r"em|e|chi|c|anh|minh|toi|tui|cho|di|la|cung|luon|voi|hay|hoac|con|"
    r"lich|goi|lai|hen|luc|vao|khoang|tam|tai|tu|den|"
    r"gio|g|h|phut|ruoi|kem|buoi|ngay|thang|nam|thu|chu|nhat|cn|t[2-7]|"
    r"mai|kia|mot|hom|nay|tuan|sau|sang|trua|chieu|dem|"
    r"hai|ba|bon|bay|chin|muoi|gieng|chap|thoi|de|roi|chot|giup|dum|nhu|nao|ha|sao|nhi|phai)\b"
    r"|\b\d+(?:[/:.-]\d+)*(?:[hg]\d*)?\b|[,.!?;:]")
#: An agent reply that was about the callback: the customer's next words answer it.
_CALLBACK_REPLY = re.compile(
    r"\b(?:goi lai|lich goi|lich hen|hen goi|gio hen|dat lich|doi lich|doi sang)\b")


def callback_reply_in_context(text: str, previous_reply: str, *, active: bool) -> bool:
    """Does ``text`` only name a moment, said while a callback is being discussed?

    "Ngày 5/12/2026 được không em?", "9 giờ tối nhé", "09:00 ngày 05/12/2026" answer the
    callback the agent just spoke about (or the plan still open) even without "gọi"/"hẹn".
    Anything else in the sentence -- "giao hàng", "đơn", "khuyến mãi" -- makes it another
    matter, and it is left to the rest of the turn as before.
    """
    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.perception.datetimes import names_a_moment

    if not text or not names_a_moment(text):
        return False
    if not (active or _CALLBACK_REPLY.search(normalise(previous_reply or ""))):
        return False
    return not _MOMENT_ONLY_WORDS.sub(" ", normalise(text)).split()


def _callback_clock(state, context):
    from datetime import datetime

    clock = getattr(getattr(context, "trust", None), "callback_clock", None)
    return clock().replace(second=0, microsecond=0) if clock else datetime.fromisoformat(state["call_date"])


def callback_today(state, context) -> str:
    """The one day every callback reading counts from: the callback clock's date.

    ``call_date`` stays the BTC business date for prices, promotions and policy. Callback
    parsing, the calendar shown to the model, validation, authorization and finding the
    appointment to move or cancel all count from this day, so they cannot disagree.
    """
    from datetime import datetime

    trust = getattr(context, "trust", None)
    clock = getattr(trust, "callback_clock", None)
    if not callable(clock):
        return str(state["call_date"])[:10]
    # One day per turn: "mai" read before midnight and checked after it would otherwise
    # name two different days. The write itself is still checked against the live clock.
    pinned = getattr(trust, "callback_day_pin", None)
    if isinstance(pinned, tuple) and pinned[0] == state.get("turn_id"):
        return pinned[1]
    now = clock()
    if not isinstance(now, datetime):
        return str(state["call_date"])[:10]
    day = now.date().isoformat()
    try:
        trust.callback_day_pin = (state.get("turn_id"), day)
    except AttributeError:
        pass
    return day


def _turn_said_text(state) -> str:
    """This turn's customer words as said (masked), not the canonical rule text."""
    return next((m.content for m in reversed(state.get("messages") or []) if isinstance(m, HumanMessage)
                 and isinstance(m.content, str) and m.additional_kwargs.get("turn_id") == state.get("turn_id")), "")


_QUESTION_TAIL = re.compile(
    r"\b(?:duoc khong|duoc ko|duoc k|khong a|khong em|khong vay|khong nhi|co duoc khong|"
    r"duoc chu|chua a|chua em|nhe khong|phai khong|sao|ha)\s*[.!]*$")


def callback_question(text: str) -> bool:
    """Is the customer asking about a time rather than agreeing to it? Spoken text has no "?"."""
    from ecommerce_callcenter_agent.agent.working import normalise

    return "?" in (text or "") or bool(_QUESTION_TAIL.search(normalise(text or "")))



def _noop_continuation_reply(state: AgentState, context: LLMContext) -> str | None:
    """Short-circuit end-of-call host continuations that have no permitted pending write.

    A host continuation has no new customer words; ``tool.py`` already blocks
    ``schedule_callback`` and blocks ``order_create``/``order_update`` without prior
    consent or when an agent question went unanswered. Skipping the LLM call when no
    executable write is pending avoids a full uncached turn just to say goodbye.
    """
    if not context.final_continuation or context.crm_client is None:
        return None
    orchestration = state.get("orchestration") or {}
    if orchestration.get("tool_rounds", 0) > 0:
        return None
    from ecommerce_callcenter_agent.agent.checkout import (
        asked_after_customer, checkout_view, consent_refusal, tool_events,
    )
    from ecommerce_callcenter_agent.agent.persona import persona_projection

    events = tool_events(state)
    if any(ev.get("turn_id") == state.get("turn_id") for ev in events):
        return None
    honorific = persona_projection(state).get("address_customer_as") or "anh/chị"
    closing = f"Dạ vâng, em cảm ơn {honorific} đã liên hệ, cần hỗ trợ thêm {honorific} cứ gọi lại shop nhé ạ."
    if handoff_sent(state):
        return closing
    if any(ev.get("name") in {"order_create", "order_update"} and ev.get("ok") for ev in events):
        return closing
    # Let the model run whenever an unexecuted order/update has consent, or when an
    # active quoted checkout ended with an unanswered confirmation question.
    if consent_refusal(state) is None or consent_refusal(state, changing=True) is None:
        return None
    if asked_after_customer(state) and checkout_view(state).get("quote") is not None:
        return None
    return closing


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
    if readback := getattr(context, "checkout_readback", None):
        context.checkout_readback = None
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=readback["reply"], additional_kwargs={
                "turn_id": state["turn_id"],
                "checkout_readback": {key: value for key, value in readback.items() if key != "reply"},
            })]}
    if _identity_needed(state):
        return _route(state, "identity")
    from ecommerce_callcenter_agent.agent.privacy_request import ERASURE_CONFIRMATION, erasure_reply

    if reply := erasure_reply(state, continuation=context.final_continuation):
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=reply, id=f"privacy-{state['turn_id']}", additional_kwargs={
                "turn_id": state["turn_id"], "erasure_confirmation": reply == ERASURE_CONFIRMATION,
                "privacy_response": True,
            })]}
    if reply := _noop_continuation_reply(state, context):
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=reply, additional_kwargs={"turn_id": state["turn_id"]})]}
    if (identity["status"] == "ambiguous" and not context.final_continuation and not context.opening_call
            and not any(message.additional_kwargs.get("identity_name_requested") == identity["input_revision"]
                        and message.additional_kwargs.get("copilot") != "pending"
                        for message in state["messages"])
            and classify_turn(state)["handoff"]["verdict"] != "required"):
        return {**_route(state, "respond"), "messages": [AIMessage(
            content="Dạ, anh/chị cho em xin tên để em xác định đúng hồ sơ ạ?",
            additional_kwargs={"turn_id": state["turn_id"], "identity_name_requested": identity["input_revision"]},
        )]}
    if cancel := _callback_cancel(state, context):
        return cancel
    if callback := _callback_status(state, context):
        return callback
    if callback := await _callback_workflow(state, context):
        return callback
    if not context.final_continuation:
        from ecommerce_callcenter_agent.agent.checkout import tool_events
        from ecommerce_callcenter_agent.agent.nodes.respond import _format_callback_vi
        from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

        reading = reading_for_turn(state) or {}
        if reading.get("callback_agreed", 0) >= YES and reading.get("asks", 0) < YES:
            moved = next((event["data"] for event in reversed(tool_events(state))
                          if event["name"] == "schedule_callback" and event["ok"]
                          and event["turn_id"] == state["turn_id"]
                          and event["data"].get("moved_from") and event["data"].get("callback_at")), None)
            if moved:
                when = _format_callback_vi(moved["callback_at"])
                reply = f"Dạ, khung giờ anh/chị chọn ngoài lịch làm việc. Em đã đặt lịch gọi lại lúc {when} ạ."
                return {**_route(state, "respond"), "messages": [AIMessage(
                    content=reply, additional_kwargs={"turn_id": state["turn_id"]})]}
    if not context.final_continuation and getattr(getattr(context, "trust", None), "open_callbacks", None):
        from ecommerce_callcenter_agent.agent.checkout import tool_events

        errors = [item.get("error") or {} for item in tool_events(state)
                  if item["name"] == "schedule_callback" and item["turn_id"] == state["turn_id"]]
        reply = None
        if errors and errors[-1].get("code") == "callback_change_unidentified":
            reply = "Dạ em chưa xác định được lịch cần đổi. Chị cho em xin cả ngày giờ cũ và ngày giờ mới ạ?"
        if errors and errors[-1].get("proposed_callback_at"):
            from ecommerce_callcenter_agent.agent.nodes.respond import _format_callback_vi

            proposed = errors[-1]["proposed_callback_at"]
            when = f"{_format_callback_vi(proposed)}/{proposed[:4]}"
            reason = errors[-1].get("reason") or "khung giờ đó nằm ngoài lịch của tổng đài"
            reply = f"Dạ, {reason}. Chị có đồng ý để em gọi lại lúc {when} không ạ?"
        if reply:
            return {**_route(state, "respond"), "messages": [AIMessage(
                content=reply, additional_kwargs={"turn_id": state["turn_id"]})]}
    from ecommerce_callcenter_agent.agent.turn_kind import opening_greeting, order_acknowledgement

    if not context.final_continuation and (reply := opening_greeting(state) or order_acknowledgement(state)):
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=reply, additional_kwargs={"turn_id": state["turn_id"]})]}
    if not context.final_continuation and retrieval_needed(state):
        return _route(state, "retrieval")
    if context.opening_call:
        return _route(state, "agent")
    if stock := await _voice_inventory(state, context):
        return stock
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
    from ecommerce_callcenter_agent.agent.return_window import public_return_window_reply
    from ecommerce_callcenter_agent.agent.checkout import (
        adequate_delivery_detail, current_owned_order, pending_address_update, stated_address_change,
        stated_exchange_order, tool_events,
    )

    live_checkout = (getattr(context, "require_checkout_readback", False) is True
                     and not context.final_continuation and context.crm_client is not None)
    if live_checkout:
        checks = [event for event in tool_events(state)
                  if event["name"] == "order_update" and event["turn_id"] == state["turn_id"]]
        if checks and not any(event["ok"] for event in checks):
            code = (checks[-1].get("error") or {}).get("code")
            explanation = {
                "delivery_not_confirmed": "Trạng thái giao hàng của đơn chưa được xác minh. Em chưa tạo yêu cầu đổi trả. Anh/chị cho em kiểm tra lại với bộ phận giao hàng nhé?",
                "return_window_unknown": "Em chưa có ngày giao đã xác minh để tính hạn đổi trả. Em chưa tạo yêu cầu đổi trả cho đơn này ạ.",
                "return_window_expired": "Theo ngày giao đã ghi nhận, đơn đã quá hạn đổi trả thông thường ạ.",
                "after_sale_request_pending": "Đơn đang có yêu cầu đổi trả chờ xử lý. Em sẽ kiểm tra trạng thái yêu cầu hiện tại trước khi ghi lần tiếp theo ạ.",
                "after_sale_terms_unverified": "Em chưa xác minh được giá trị sản phẩm sau lần đổi gần nhất. Mình cần nhân viên kiểm tra trước khi làm yêu cầu mới ạ.",
            }.get(code)
            if explanation:
                return {**_route(state, "respond"), "messages": [AIMessage(
                    content=explanation, additional_kwargs={"turn_id": state["turn_id"]},
                )]}

    if not context.final_continuation and (reply := public_return_window_reply(state)):
        return {**_route(state, "respond"), "messages": [AIMessage(
            content=reply, additional_kwargs={"turn_id": state["turn_id"], "verified_return_policy": True})]}

    host_already_wrote = any(isinstance(message, AIMessage)
                             and message.additional_kwargs.get("origin") == HOST_WRITE
                             and message.additional_kwargs.get("turn_id") == state["turn_id"]
                             for message in state["messages"])
    address_update = None
    if (context.crm_client is not None and identity["status"] == "resolved"
            and not context.final_continuation and not host_already_wrote):
        if change := stated_address_change(state):
            address = change.get("reason")
            vault = getattr(getattr(context, "trust", None), "vault", None)
            stated = vault.restore(address) if vault and address else address
            if not adequate_delivery_detail(stated):
                order = current_owned_order(state) or {}
                prefix = "Đơn chưa xuất kho. " if order.get("status") == "created" else ""
                return {**_route(state, "respond"), "messages": [AIMessage(
                    content=f"Dạ, {prefix}mình cho em xin số nhà, tên đường hoặc tên nơi nhận cụ thể để gửi yêu cầu đổi địa chỉ ạ.",
                    additional_kwargs={"turn_id": state["turn_id"]},
                )]}
            address_update = change
        else:
            address_update = pending_address_update(state)
    approved = None
    if live_checkout and not host_already_wrote:
        from ecommerce_callcenter_agent.agent.checkout_readback import accepted_readback

        if offer := accepted_readback(state):
            approved = {"id": f"call_{uuid4().hex}", "name": offer["name"], "args": offer["args"]}
        elif (not getattr(context, "staff_copilot", False) and identity["status"] == "resolved"
              and (selection := stated_exchange_order(state))):
            approved = {"id": f"call_{uuid4().hex}", "name": "order_update", "args": selection}
    write = ({"id": f"call_{uuid4().hex}", "name": "order_update", "args": address_update}
             if address_update else _host_callback(state, context) or approved or _host_order(state, context))
    if write:
        # A write whose content is already decided (a callback at the one moment the customer
        # agreed to; an order the customer told the shop to place, complete in code): the
        # host makes it, and the model's reply is about the result.
        return {"orchestration": {**orchestration, "next_action": "tools", "task": None,
                                  "step_count": orchestration["step_count"] + 1},
                "messages": [AIMessage(content="", tool_calls=[write], additional_kwargs={
                    "turn_id": state["turn_id"], "origin": HOST_WRITE,
                    "visibility": "private"})]}
    if not context.final_continuation:
        from ecommerce_callcenter_agent.agent.basket import basket_total_reply

        if reply := basket_total_reply(state):
            return {**_route(state, "respond"), "messages": [AIMessage(
                content=reply, additional_kwargs={"turn_id": state["turn_id"]},
            )]}
    return _route(state, "agent")
