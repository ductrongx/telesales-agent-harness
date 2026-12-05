"""Assemble one model request: the system prompt, the history, and the application data.

Separate from the orchestrator on purpose. The node decides *whether* to call the model and
what to do with the answer; this module decides *what the model is shown*, which is a
different kind of question and the one that has to stay auditable. Everything the prompt
contains passes through here, so "could the model have known X?" is answered by reading one
function rather than by reading a node that also routes, dispatches and parses tool calls.

Each group arrives already projected by the module that owns it -- ``working_projection``,
``retrieval_projection`` -- so this file composes views, it does not invent them.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta

from langchain_core.messages import (
    AIMessage, HumanMessage, SystemMessage, convert_to_openai_messages,
)

from ecommerce_callcenter_agent.agent.advisor import suggestion
from ecommerce_callcenter_agent.agent.brief import compact_call_brief, prompt_brief
from ecommerce_callcenter_agent.agent.budget import build_context
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.checkout import checkout_projection, checkout_view
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_projection
from ecommerce_callcenter_agent.agent.persona import persona_projection
from ecommerce_callcenter_agent.agent.return_window import return_window
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.handoff_rules import handoff_sent, turn_note
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn
from ecommerce_callcenter_agent.agent.working import working_projection
from ecommerce_callcenter_agent.agent.stage import (
    STAGE_CHECKLIST, decision_from_state, stage_hint_line, with_resume,
)
from ecommerce_callcenter_agent.guardrails.action import MAX_TOOL_ROUNDS
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT

#: A host continuation: the call is ending and there are no new customer words.
CONTINUATION_NOTE = (
    "Lượt này host gửi khi cuộc gọi kết thúc, KHÔNG có lời khách mới. Nếu khách đã yêu cầu rõ một việc "
    "(lên đơn, đổi size, hẹn gọi lại...) mà chưa có kết quả công cụ thành công, hãy làm ngay bằng công cụ "
    "rồi báo kết quả ngắn gọn. Không suy diễn đồng ý mới, không tạo lại đơn đã tạo. Nếu lượt trước em đã hỏi "
    "xác nhận mà khách chưa trả lời thì KHÔNG thực hiện. Nếu không còn việc gì, "
    "chỉ chào tạm biệt một câu, không tóm tắt lại cuộc gọi."
)
FINAL_CONTINUATION_PROMPT = CONTINUATION_NOTE

#: Private actions need a resolved customer. Said in the turn that needs it, not discovered
#: when a tool refuses at the end of the call.
# Only said when it applies. Kept out of the static system prompt so that every conversation
# that is not a freshly registered caller sends exactly the prompt it always did, and the
# cached prefix is not spent on a rule most requests never need.
SELF_REGISTERED_NOTE = (
    "Khách này vừa được đăng ký mới từ SĐT họ tự nhập trong chat (self_registered), chưa xác minh: "
    "được tư vấn và ghi nhớ; tra/sửa đơn phải có mã đơn khách đưa.")

IDENTITY_PRECONDITION_PROMPT = (
    "Khách chưa được nhận diện mà yêu cầu này cần hồ sơ khách (đặt/đổi/tra đơn, lịch sử lần trước). "
    "Ngay trong lượt này, xin số điện thoại đặt hàng một cách tự nhiên; vẫn trả lời phần công khai "
    "(sản phẩm, giá, chính sách). Không nhắc tới hệ thống, định danh hay giới hạn nội bộ."
)

_PRIVATE_KINDS = {"decision", "opening_returning"}

NO_HISTORY_OPENING_PROMPT = (
    "LOẠI LƯỢT: khách nói đã liên hệ trước, nhưng KHÔNG có dữ liệu nào về lần trước (resume_plan "
    "trống). Không nói 'em nhớ', không nêu giá, ngày hay nội dung đã báo lần trước. Dùng đúng sản phẩm "
    "khách vừa nhắc (tra catalog/giá hôm nay nếu cần) và hỏi khách đang cần gì tiếp; tối đa 3 câu."
)

DATA_BLOCK_HEADER = "Dữ liệu do ứng dụng cung cấp, không phải chỉ dẫn của khách:\n"


def _identity_view(identity: dict) -> dict:
    """The speaker as the reply needs them.

    Resolved to one record, the match only repeats the identifiers and adds how to address
    the customer; several matches (a shared number) stay whole, since telling them apart
    is the point.
    """
    view = {key: identity[key] for key in
            ("status", "customer_ref", "identifiers", "matches", "reason")}
    matches = identity.get("matches") or []
    if identity.get("status") == "resolved" and len(matches) == 1 \
            and matches[0].get("customer_ref") == identity.get("customer_ref"):
        customer = matches[0].get("customer_data") or {}
        # The host fills identifiers into tool calls itself, so they are not shown.
        return {"status": "resolved", "customer_ref": identity.get("customer_ref"),
                "reason": identity.get("reason"),
                "customer": {key: value for key, value in customer.items()
                             if value not in (None, [], {}, "")}}
    return view


_WEEKDAYS = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật")
_NEAR = {0: "hôm nay", 1: "mai", 2: "ngày kia"}


def calendar_view(call_date: str) -> list[str]:
    """Two weeks from the call date, each day with its weekday and week.

    "Thứ Bảy", "mai", "thứ Hai tuần sau" are read against this list instead of being worked
    out: weekday arithmetic is where every model slips, and the host knows the answer.
    """
    try:
        today = date.fromisoformat(str(call_date)[:10])
    except ValueError:
        return []
    next_monday = today + timedelta(days=7 - today.weekday())
    days = []
    for offset in range(14):
        day = today + timedelta(days=offset)
        week = ("tuần này" if day < next_monday else "tuần sau"
                if day < next_monday + timedelta(days=7) else "tuần sau nữa")
        tags = ", ".join(tag for tag in (_NEAR.get(offset), week) if tag)
        days.append(f"{day.isoformat()} {_WEEKDAYS[day.weekday()]} ({tags})")
    return days


_NEEDS_CALENDAR = re.compile(
    r"\b(?:lich|hen|goi lai|mai|ngay|tuan|thu [2-7]|chu nhat|gio|sang|chieu|toi|trua|"
    r"doi|tra|nhan hang|het han|den het|hom qua|hom kia)\b|\d{1,2}\s*[/:h]\s*\d{0,2}")


def _needs_calendar(state: AgentState, *, moment, window) -> bool:
    """Include the 14-day calendar only when the conversation touches dates, callbacks or returns."""
    if moment is not None or window is not None:
        return True
    from ecommerce_callcenter_agent.agent.working import normalise

    for message in state.get("messages") or []:
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            if _NEEDS_CALENDAR.search(normalise(message.content)):
                return True
    return False


def conversation_brief(state: AgentState) -> dict:
    """Expose historical workflow details when the customer brings that workflow up."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.agent.working import room_area_matches_topic
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    brief = prompt_brief(state.get("call_brief") or compact_call_brief(state))
    if not current_customer_message(state):
        return {key: brief[key] for key in ("identity_status", "is_returning") if key in brief}
    from ecommerce_callcenter_agent.agent.working import normalise

    reading = reading_for_turn(state) or {}
    follows_history = reading.get("returning", 0) >= YES
    cust_flat = normalise(current_customer_message(state))
    order_request = reading.get("order_topic") in {"tinh_trang", "thay_doi"} or (
        bool(brief.get("orders"))
        and bool(re.search(r"\b(?:don|doi|tra|bao hanh|nhan(?: hang| ngay)?)\b", cust_flat))
    )
    order_followup = state.get("stage") == "H1" and not (
        reading.get("order_topic") == "dat_moi" or reading.get("asks_price_stock", 0) >= YES
    )
    if not (order_request or order_followup):
        brief.pop("orders", None)
    if not room_area_matches_topic(state):
        if "profile_facts" in brief:
            brief["profile_facts"] = {k: v for k, v in brief["profile_facts"].items() if k != "room_area_m2"}
        if "must_not_ask" in brief:
            brief["must_not_ask"] = [slot for slot in brief["must_not_ask"] if slot != "room_area_m2"]
    if not (follows_history or order_request):
        for key in ("last_session", "open_blockers", "open_questions", "pending_task",
                    "suggested_next_action", "previous_basket", "continuity_anchor"):
            brief.pop(key, None)
    return brief


def _callback_day(state: AgentState, context) -> str:
    """The callback clock's day (orchestrator.callback_today); ``call_date`` without a clock."""
    from ecommerce_callcenter_agent.agent.nodes.orchestrator import callback_today

    return callback_today(state, context)


def _callback_conversation(state: AgentState, moment) -> bool:
    """Is this turn about a callback: a moment read for it, an open plan, or callback words?"""
    from ecommerce_callcenter_agent.agent.nodes.orchestrator import _CALLBACK_REPLY
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message, previous_agent_reply
    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.perception.intent import _CALLBACK

    status = (state.get("callback_plan") or {}).get("status")
    if moment or status not in (None, "stored", "declined"):
        return True
    words = normalise(current_customer_message(state))
    return bool(_CALLBACK.search(words) or _CALLBACK_REPLY.search(normalise(previous_agent_reply(state))))


def application_data(state: AgentState, plan, callback_day: str | None = None) -> dict:
    """The structured block beside the history: state as data, never as instruction.

    Unresolved identity is a filter, not a flag: private messages and private pending items
    are dropped before the model sees them rather than marked for it to respect.
    """
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.agent.working import room_area_matches_topic

    identity = state["identity"]
    orchestration = state["orchestration"]
    pending = [item for item in state["pending_items"] if identity["status"] == "resolved"
               or item["subject_ref"].startswith(("public:", "identity:"))]
    # Callback readings and the calendar count from the callback clock's day; call_date
    # stays the BTC business date for prices, promotions and policy.
    callback_day = callback_day or state["call_date"]
    moment = customer_time(state, callback_day)
    window = return_window(state)
    # Only a callback conversation reads the calendar from the callback clock; returns,
    # promotions and everything else keep the BTC call_date calendar they had before.
    callback_calendar = callback_day != state["call_date"] and _callback_conversation(state, moment)
    calendar_day = callback_day if callback_calendar else state["call_date"]
    data = {
        # No raw perception: the model reads the customer's own words in the history, and
        # a second, machine-extracted copy of them only gives it two versions to reconcile.
        "identity": _identity_view(identity),
        # Policy and lookup status only; the node owns that shape.
        "retrieval_context": retrieval_projection(state),
        # The full brief stays available to the application and its checkout guards.
        "call_brief": conversation_brief(state),
        # A filtered view, not the state group: no identifier-named slot, nothing
        # belonging to a product the conversation has moved off, and size-capped.
        # What the customer said is in the history; working memory repeats it only when the
        # history was cut and the words are no longer there.
        "working": working_projection(state, full=bool(plan.trimmed)),
        "pending_items": pending,
        "call_date": state["call_date"],
        **({"calendar": calendar_view(calendar_day),
            # A lookup aid for weekdays, not the limit of what can be booked.
            **({"calendar_note": "Lịch gọi lại: danh sách chỉ để tra thứ/ngày, không phải giới hạn ngày đặt lịch.",
                "callback_today": callback_day} if callback_calendar else {})}
           if _needs_calendar(state, moment=moment, window=window) else {}),
        # Nothing stands in for a trimmed turn, so the count is stated: the model must be
        # able to tell a shortened history from a short conversation.
        "context": {"trimmed_messages": len(plan.trimmed),
                    "over_budget": plan.over_budget},
        "remaining_tool_rounds": MAX_TOOL_ROUNDS - orchestration["tool_rounds"],
        # Retrieval's own result repeats ``retrieval_context.status``; a tool or identity
        # result is news the model has not seen elsewhere.
        "last_result": (None if (orchestration["last_result"] or {}).get("node") == "retrieval"
                        else orchestration["last_result"]),
        # Derived transaction state -- what is quoted, heard and agreed -- as information.
        # The model decides; this only tells it what is still missing.
        "checkout": checkout_projection(state) if current_customer_message(state) else {},
        "persona": persona_projection(state),
    }
    if not room_area_matches_topic(state):
        for group in ("stated", "confirmed"):
            data["working"].get(group, {}).pop("room_area_m2", None)
    # At the end of the data block, which is the last thing in the prompt, so a stage that
    # changes every turn costs the cached prefix nothing.
    decision = with_resume(decision_from_state(state), state)
    data["stage"] = {"current": decision.stage, "hint": stage_hint_line(decision),
                     "flags": sorted(decision.flags),
                     "checklist": STAGE_CHECKLIST.get(decision.stage, {})}
    resume = resume_plan(state)
    if resume:
        data["resume_plan"] = resume
    from ecommerce_callcenter_agent.agent.basket import resumed_basket

    if identity["status"] == "resolved" and (basket := resumed_basket(state)):
        data["resumed_basket"] = basket
    if moment:
        data["customer_time"] = moment
    # Days since the order was received and which policy version it falls under: counted by the
    # host (agent.return_window); the model states the conclusion.
    if window:
        data["return_window"] = window
    # What the catalog check says fits the customer's stated needs (agent.advisor): the
    # comparison is the host's, on the catalog's own attributes; the model words the advice.
    advice = suggestion(state)
    if advice:
        data["shop_suggestion"] = advice
    return data


def customer_time(state: AgentState, callback_day: str | None = None) -> dict | None:
    """The moment the customer just named, read by the host, or the readings it could have.

    The calendar arithmetic is the host's (perception.datetimes): ``at`` is the moment to
    use as is; ``candidates`` means the words fit more than one, and the customer is asked.
    """
    from ecommerce_callcenter_agent.agent.nodes.orchestrator import _callback_slot_for_turn
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot

    reading = _callback_slot_for_turn(state, callback_day)
    if isinstance(reading, Slot):
        return {"at": reading.at}
    if isinstance(reading, Ambiguous):
        if reading.reason == "time_window" and len(reading.candidates) == 2:
            return {"window": list(reading.candidates), "start": reading.candidates[0]}
        if reading.reason == "outside_callback_hours":
            from ecommerce_callcenter_agent.callback_rules import shift_into_hours

            requested, = reading.candidates
            proposed, _, reasons = shift_into_hours(requested)
            return {"requested": requested, "proposed": proposed, "unavailable_reasons": reasons}
        return {"candidates": list(reading.candidates)}
    return None


_QUOTE_REFERENCE = re.compile(
    r"\b(?:van gia (?:do|cu)|gia (?:do|cu) (?:con|van)|gia van nhu|nhu gia da bao"
    r"|(?:muc|gia) (?:em|shop) (?:da|tung) bao)\b")


def _fact_val(facts: dict, key: str):
    raw = facts.get(key)
    return raw.get("value") if isinstance(raw, dict) else raw


def _prior_concerns(brief: dict) -> list[str]:
    """Human-readable Vietnamese labels for open objections/blockers carried from prior calls."""
    from ecommerce_callcenter_agent.perception.entity_schema import BLOCKER_LABELS, OBJECTION_LABELS

    facts = brief.get("profile_facts") or {}
    concerns: list[str] = []
    for key, labels in (("objection", OBJECTION_LABELS), ("blocker", BLOCKER_LABELS)):
        val = _fact_val(facts, key)
        if isinstance(val, dict):
            code = val.get("key")
            label = val.get("label") or (labels.get(code) if isinstance(code, str) else None)
        elif isinstance(val, str):
            label = labels.get(val) or labels.get(val.replace("_", " ")) or val
        else:
            label = None
        if isinstance(label, str) and label.strip() and label.strip() not in concerns:
            concerns.append(label.strip())
    return concerns[:2]


def resume_plan(state: AgentState) -> dict | None:
    """Show dated evidence for the product, order or concern the customer is returning to."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    brief = state.get("call_brief") or {}
    reading = reading_for_turn(state)
    if not brief.get("is_returning") or not reading:
        return None
    words = current_customer_message(state)
    order_followup = reading.get("order_topic") in {"tinh_trang", "thay_doi"} and bool(brief.get("orders"))
    returning_cue = reading["returning"] >= YES or bool(_QUOTE_REFERENCE.search(normalise(words)))
    if not (returning_cue or order_followup):
        return None

    resolver = default_resolver()
    facts = brief.get("profile_facts") or {}
    prior_skus: set[str] = set()
    for q in brief.get("products_advised") or []:
        if isinstance(q, dict):
            p = resolver.parent_of(q.get("variant_sku") or q.get("sku") or "")
            if p:
                prior_skus.add(p)
    for sku in brief.get("current_interest") or []:
        p = resolver.parent_of(sku)
        if p:
            prior_skus.add(p)
    for key in ("product_advised", "product_interest"):
        val = _fact_val(facts, key)
        if isinstance(val, str):
            p = resolver.parent_of(val)
            if p:
                prior_skus.add(p)

    # If the customer explicitly switched to a different product not in their history, do not
    # carry over the old product's quote or concern.
    turn_skus = {resolver.parent_of(sku) for _, sku in product_mentions(words) if resolver.parent_of(sku)}
    if turn_skus and prior_skus and not (turn_skus & prior_skus):
        return None

    view = checkout_view(state)
    focus = view.get("focus") or {}
    target = view.get("target_sku") or focus.get("parent_sku")
    previous = next((q for q in brief.get("products_advised") or []
                     if isinstance(q, dict) and resolver.same_product(
                         q.get("variant_sku") or q.get("sku"), target)
                     and (not resolver.is_variant(target)
                          or (q.get("variant_sku") or q.get("sku")) == target)), None)
    matches_prior_product = bool(
        previous
        or (focus.get("parent_sku") and any(
            resolver.same_product(sku, focus.get("parent_sku")) for sku in prior_skus))
    )
    concerns = _prior_concerns(brief)
    order_id = None
    if order_followup:
        first_order = (brief.get("orders") or [None])[0]
        if isinstance(first_order, dict):
            order_id = first_order.get("order_id")
    if not (matches_prior_product or order_id or (returning_cue and concerns)):
        return None

    conv = conversation_brief(state)
    room_area = _fact_val(conv.get("profile_facts") or {}, "room_area_m2")
    promo_code = (previous or {}).get("promo_code") or _fact_val(facts, "promo_code")
    size = _fact_val(facts, "size") if (order_followup or matches_prior_product) else None
    color = _fact_val(facts, "color") if (order_followup or matches_prior_product) else None
    plan = {
        "product": focus.get("name"),
        "sku": target,
        "order_id": order_id,
        "size": size,
        "color": color,
        "room_area_m2": room_area,
        "price_quoted_before_vnd": (previous or {}).get("price_quoted_vnd"),
        "quoted_on": (previous or {}).get("quoted_on"),
        "promo_code": promo_code,
        "price_today_vnd": (view.get("quote") or {}).get("final_price_vnd"),
        "prior_concern": concerns or None,
    }
    return {key: value for key, value in plan.items() if value not in (None, [], "")}


#: A connected caller has not stated what they need, even if the shop knows them.
OPENING_NOTE = (
    "Bạn là tư vấn viên bán hàng. Cuộc gọi vừa nối máy, khách chưa nói gì. Mở lời bằng tiếng Việt "
    "như khi gặp khách qua điện thoại: thân thiện, ngắn, tự nhiên. Chào và giới thiệu em là trợ lý ảo "
    "của shop. Xưng em và gọi khách theo honorific. Nếu dữ kiện có name, đó là tên dùng để chào khách: "
    "viết nguyên giá trị name vào lời chào, kể cả cặp ngoặc vuông. Với khách quay lại (returning), "
    "hỏi thăm tiến triển về mẫu và điểm còn vướng như một việc đang nói dở. Nếu thiếu một ý thì dùng ý có sẵn; "
    "khi thiếu cả hai thì mời khách nói việc cần hỗ trợ. Với số dùng chung (shared), chỉ hỏi tên. "
    "Với khách mới (new), mời khách nói việc cần hỗ trợ. Mỗi lời mở đầu chỉ hỏi một việc. "
    "Chỉ viết lời nói thành tiếng, dùng đúng dữ kiện được cung cấp. Đừng tự đoán thông tin, báo chờ, "
    "hứa tra cứu hay mời chốt đơn ở lời chào.")
#: Standing in for the customer's missing words, so a provider that needs a user turn has one.
#: It is only in the request; it never enters the conversation history.
OPENING_TRIGGER = "(Cuộc gọi vừa được nối máy. Hãy mở đầu theo ghi chú ở trên.)"


#: Said when the reply will be read aloud on a phone call. How to word it, not what to claim:
#: the facts, prices and guards are the same as in chat. Only used for ``output_mode="speech"``.
SPEECH_NOTE = (
    "Khi chưa rõ cách xưng hô, gọi khách là mình hoặc bỏ đại từ. "
    "Câu này được đọc thành tiếng qua điện thoại. Nói như tư vấn viên đang nghe khách: câu đầu "
    "ngắn, nói ngay kết quả khách cần bằng dữ kiện đã xác minh; mỗi câu một ý. "
    "Có thể dùng một tiếng dạ hoặc vâng khi cần xác nhận; tránh lặp và tránh chèn ừm, à hay dấu "
    "ba chấm để tạo nhịp. Khoảng hai câu ngắn là đủ cho lượt thường. Chỉ hỏi một việc còn thiếu "
    "nếu cần để giúp khách mua. Khi khách cảm ơn, tự hẹn gọi lại hoặc chào kết thúc, đáp ngắn rồi "
    "dừng. Khi đã tạo đơn, nói mã đơn ngay nếu có. Đi thẳng vào kết quả; phần báo chờ do tổng đài "
    "xử lý khi thực sự tra cứu. Viết số tiền, số điện thoại và ngày giờ bằng chữ số.")


def turn_contract(state: AgentState, context: LLMContext) -> str:
    """The few situational notes the model cannot see for itself, or "".

    Not a style contract per turn kind: how long to talk and what to say is the model's
    judgement, guided by the system prompt. These are facts about the situation:
    a host continuation has no new customer words; a customer who mentions an earlier call
    with no history on record must not be given an invented recap; a private request from
    an unidentified customer needs the order phone first.
    """
    turn = classify_turn(state, continuation=context.final_continuation)
    parts = []
    if context.final_continuation:
        parts.append(CONTINUATION_NOTE)
    elif turn["kind"] == "opening_returning" and not (state.get("call_brief") or {}).get("is_returning"):
        parts.append(NO_HISTORY_OPENING_PROMPT)
    private = turn["kind"] in _PRIVATE_KINDS or turn.get("order_intent") or turn.get("returning")
    phone_given = any(
        isinstance(m, HumanMessage) and isinstance(m.content, str) and "[[PHONE_" in m.content
        for m in state.get("messages") or [])
    if private and state["identity"]["status"] != "resolved" and not phone_given:
        parts.append(IDENTITY_PRECONDITION_PROMPT)
    if state["identity"].get("reason") == "self_registered":
        parts.append(SELF_REGISTERED_NOTE)
    # Whether this turn goes to a person is decided from the customer's words (PB-05/06/07);
    # once a transfer was sent the duplicate guard speaks instead.
    if not handoff_sent(state):
        note = turn_note(turn["handoff"])
        if note:
            parts.append(note)
    from ecommerce_callcenter_agent.agent.basket import (
        historical_basket_unverified, pending_counted_quote, resumed_basket,
    )
    from ecommerce_callcenter_agent.agent.checkout import tool_events, unmatched_returning_quote

    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.agent.verifier import continuous_runtime_unknown
    from ecommerce_callcenter_agent.agent.working import normalise

    words = current_customer_message(state)
    from ecommerce_callcenter_agent.agent.promotions import verified_gift_status

    if gift_status := verified_gift_status(state):
        parts.append("Trả lời tình trạng quà tặng theo báo giá của món mua chính. " + gift_status)
    if continuous_runtime_unknown(state, words):
        parts.append("Hiện chưa có thông tin xác minh về thời gian chạy liên tục tối đa của mẫu đang hỏi. "
                     "Trả lời rõ phần này. Thời lượng pin không chứng minh giới hạn vận hành liên tục.")
    folded = normalise(words)
    if re.search(r"\b(?:huong dan|chi giup|chi cach|buoc nao)\b.{0,60}"
                 r"\b(?:xac nhan|dat hang|thanh toan|len don)\b", folded):
        parts.append("Khách đang hỏi cách xác nhận hoặc thanh toán. Chỉ dẫn bước tiếp theo ngắn gọn, "
                     "dùng đúng mẫu và thông tin khách vừa nêu. Chỉ hỏi dữ kiện còn thiếu để thực hiện "
                     "bước đó. Không bắt khách lặp lại thông tin trong câu hỏi hướng dẫn.")
    if re.search(r"\b(?:don cu|don hom truoc|don .{0,65}ma (?:don |od))\b", folded):
        from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

        if len({sku for _, sku in product_mentions(words)}) > 1:
            parts.append("Khách nhắc nhiều mẫu và một đơn cũ trong cùng lượt. Tách mẫu của đơn cũ "
                         "khỏi mẫu đang hỏi mua. Nếu khách đã gọi tên mẫu mới, giữ đúng tên đó khi "
                         "báo giá hoặc hướng dẫn, không hỏi chọn lại giữa hai mẫu.")
    if re.search(r"\b(?:tach (?:don|gio)|hai don|2 don)\b", folded):
        parts.append("Báo giá của giỏ chung không xác minh giá từng đơn nếu tách. "
                     "Chỉ cam kết tổng, ưu đãi và COD sau khi có báo giá cho từng giỏ cụ thể. "
                     "Nếu khách còn hỏi giao gần nhau, trả lời riêng khả năng xác minh việc đó.")
    if basket := pending_counted_quote(state):
        known = ", ".join(f"{sku} × {qty}" for sku, qty in basket.quantities.items())
        parts.append("Khách yêu cầu nhiều dòng sản phẩm. Giữ số lượng theo đúng từng món. "
                     f"Dòng đã xác định: {known or 'chưa có'}.")
        if basket.missing:
            parts.append("Chưa rõ mẫu của " + ", ".join(f"{qty} × {item}" for item, qty in basket.missing) + ". "
                         "Chỉ hỏi mẫu còn thiếu. Chưa báo tổng, phí giao hoặc mời chốt giỏ này.")
        else:
            parts.append("Tra pricing_quote_order đúng toàn bộ các dòng trước khi báo tổng, phí giao hoặc mời chốt.")
    elif historical_basket_unverified(state):
        parts.append("Khách chốt theo giỏ cũ nhưng chưa xác định đủ các món. "
                     "Hỏi một câu về các mẫu và số lượng để chốt đúng, không tự điền theo một món cũ.")
    elif resumed_basket(state):
        parts.append("Khách đang tiếp tục nguyên giỏ đã báo trong resumed_basket. Dùng đủ SKU và số lượng "
                     "từ giỏ này; câu hỏi thêm về một món chưa đổi thành phần giỏ. Lấy giá mới từ "
                     "pricing_quote_order. Nếu điều khoản khác, đọc lại giỏ và chờ xác nhận mới.")
    elif unmatched_returning_quote(state):
        parts.append("Khách nhắc giá cũ nhưng chưa xác định được mẫu khớp với lịch sử. "
                     "Hỏi một câu ngắn để xác định mẫu, rồi mới báo giá hoặc tạo đơn.")
    events = tool_events(state)
    order_just_created = any(event["name"] == "order_create" and event["ok"]
                             and event["turn_id"] == state.get("turn_id") for event in events)
    if order_just_created:
        parts.append("Đơn vừa tạo thành công. Báo mã đơn, trả lời phần khách còn hỏi và chỉ xin thông tin "
                     "thật sự thiếu để giao. Nếu đã đủ, kết thúc gọn, không mời mua, đổi hay hủy đơn.")
    for event in reversed(events):
        if event.get("name") == "schedule_callback" and event.get("ok") \
                and event.get("turn_id") == state.get("turn_id"):
            result = event.get("data") or {}
            cb_at = result.get("callback_at")
            if cb_at and result.get("moved_from"):
                parts.append(
                    f"Nhà cung cấp đã dời lịch từ {result['moved_from']} sang {cb_at}. "
                    "Báo rõ giờ thay thế và hỏi khách có đồng ý. Khách chưa xác nhận giờ mới.")
            elif cb_at:
                parts.append(
                    f"Shop vừa đặt lịch hẹn gọi lại thành công trong lượt này (callback_at={cb_at}): "
                    f"bắt buộc xác nhận rõ giờ và ngày hẹn gọi lại ({cb_at}) với khách để giữ lịch chăm sóc, "
                    "không chỉ trả lời xã giao."
                )
            break
    checkout_info = checkout_projection(state)
    from ecommerce_callcenter_agent.agent.advisor import advice_check

    if not context.final_continuation and (mismatch := advice_check(state, checkout_info.get("sku"))):
        parts.append(f"Mẫu {mismatch['product']} đang được nhắc nhưng thiếu điều kiện khách đã nêu. "
                     "Nếu khách hỏi riêng mẫu này, trả lời đúng câu hỏi và nói rõ điểm chưa phù hợp. "
                     "Chỉ mời chốt mẫu này khi khách đã chọn đích danh hoặc xác nhận rõ rằng vẫn muốn "
                     "lấy mẫu đó dù thiếu điều kiện. Khi tư vấn mẫu khác, báo giá của chính mẫu đó.")
    if checkout_info.get("price_changed_before_disclosure"):
        price = f"{checkout_info['unit_price_vnd_today']:,}đ".replace(",", ".")
        from ecommerce_callcenter_agent.agent.promotions import _catalogue

        sku = checkout_info.get("sku")
        resolver = default_resolver()
        previous_quote = next((item for item in (state.get("call_brief") or {}).get("products_advised") or []
                               if isinstance(item, dict)
                               and resolver.same_product(item.get("variant_sku") or item.get("sku"), sku)), None)
        previous_price = (previous_quote or {}).get("price_quoted_vnd")
        previous_code = (previous_quote or {}).get("promo_code")
        old_note = (f"Hôm trước em báo {previous_price:,}đ".replace(",", ".")
                    + (f" theo mã {previous_code}" if previous_code else "") + ". "
                    if isinstance(previous_price, int) else "")
        parts.append(f"Giá của mẫu đang hỏi đã đổi. {old_note}Nói rõ giá hôm trước và giá hiện tại là {price}, "
                     "rồi để khách quyết định. Khi chưa rõ nguyên nhân, chỉ đối chiếu hai mức giá. "
                     "Báo giá mới trước khi mời chốt.")
        promotion = _catalogue().get(previous_code) or {}
        ended = promotion.get("end")
        if promotion.get("type") in {"fixed", "percent"} and isinstance(ended, str) and ended < state["call_date"]:
            day = ended[8:10] + "/" + ended[5:7]
            parts.append(f"Tách riêng câu nêu mã: Mã {previous_code} đã hết hạn vào cuối ngày {day}, "
                         f"nên hôm nay giá là {price} (không gộp 'không còn' vào cùng câu nêu mã {previous_code}).")
    if not order_just_created and checkout_info.get("cod_allowed") is False:
        parts.append(
            "Tổng giá trị đơn đang xét vượt 10.000.000đ nên theo chính sách KHÔNG hỗ trợ thanh toán COD: "
            "ngay ở bước báo giá hoặc đọc tóm tắt xác nhận đơn, phải nói rõ đơn trên 10 triệu cần chuyển "
            "khoản trước (hoặc gợi ý giảm số lượng xuống ≤ 10.000.000đ nếu khách muốn COD); tuyệt đối "
            "không hẹn giao COD cho đơn trên 10 triệu."
        )
    if getattr(context, "require_checkout_readback", False) is True:
        parts.append(
            "Luồng đặt và đổi đơn của shop cần đọc điều khoản đã kiểm tra trước khi ghi. "
            "Khi khách yêu cầu thực hiện, tra đủ dữ kiện, chỉ hỏi phần còn thiếu rồi gọi công cụ "
            "để shop chuẩn bị phần đọc lại. Chờ khách đồng ý với phần đọc lại đó. "
            "Chưa có kết quả ghi đơn hoặc phiếu thì chỉ nói đang kiểm tra hoặc đang chờ xác nhận. "
            "Đơn chờ thanh toán hay chờ xác nhận COD thì báo đúng trạng thái, chưa hứa đã giao."
        )
        if any(event["name"] == "order_update" and event["ok"]
               and event["turn_id"] == state["turn_id"]
               and event["data"].get("status") == "request_accepted" for event in tool_events(state)):
            parts.append("Phiếu đổi/trả đã được ghi nhận. Báo khách đã nhận yêu cầu, "
                         "chưa xác nhận lịch lấy hàng, việc đổi xong hoặc hoàn tiền.")
    if getattr(context, "output_mode", "text") == "speech":
        parts.append(SPEECH_NOTE)
    return " ".join(parts)


def _repair_invalid_tool_calls(history: list) -> list:
    """Re-export rejected calls so every rejection ToolMessage still has its assistant call.

    LangChain drops invalid calls from a message that also carries valid ones, which would
    leave an unpaired tool result the provider refuses.
    """
    repaired = list(history)
    for index, previous in enumerate(repaired):
        if isinstance(previous, AIMessage) and previous.invalid_tool_calls:
            repaired[index] = previous.model_copy(update={
                "tool_calls": [*previous.tool_calls, *[
                    {"id": call["id"], "name": call["name"], "args": {}, "type": "tool_call"}
                    for call in previous.invalid_tool_calls]],
                "invalid_tool_calls": [],
            })
    return repaired


#: Marks the procedure block as instruction rather than content. Said plainly because
#: the model has read internal guidance out to a customer before: a catalog hint was
#: paraphrased into a sentence about the search index instead of about shoes.
SKILL_BLOCK_HEADER = (
    "QUY TRÌNH ĐANG ÁP DỤNG (hướng dẫn nội bộ cho bạn, không đọc cho khách):" + chr(10))


#: Read last, right before the model writes: a small model keeps the style rules of a long
#: system prompt far less than what sits next to its answer. Static, so it costs a few
#: dozen uncached tokens and does not move the cached prefix.
STYLE_REMINDER = (
    "Khách vừa bảo shop làm ngay (tạo, chốt, đổi, trả đơn) thì gọi order_create / order_update "
    "trong lượt này, không hỏi lại trước khi tạo. Khách chỉ hỏi thông tin thì trả lời trước. Nếu "
    "khách nói chỉ xem, chưa mua hoặc chỉ hỏi riêng một món, trả lời đúng phần đó rồi dừng. "
    "Cách trả lời: vào thẳng điều khách vừa hỏi; dùng lời xác nhận vừa đủ; tối đa 3 câu (trừ khi báo "
    "đơn vừa tạo); chỉ một hai điểm khớp nhu cầu khách, không liệt kê thông số; nếu hỏi thì câu "
    "cuối là một câu hỏi cụ thể cho bước tiếp theo, không hỏi \"cần thêm thông tin gì không\"; "
    "chỉ mời đặt hàng khi khách đã có tín hiệu mua. Khi khách mới chào, chào lại và hỏi cần "
    "giúp gì, không đoán việc cũ. Khi khách nói sẽ chủ động liên hệ, ghi nhận rồi dừng, không "
    "hỏi giờ gọi lại. Trả lời đúng món khách vừa hỏi, không gợi mua kèm món cũ.")

def _multi_quote_summary(state: AgentState) -> str | None:
    """Flat verified price ledger when >= 2 distinct products or a multi-unit basket were quoted.

    Reduces cross-SKU price swaps (e.g. quoting a main machine's price for an accessory
    or swapping two compared models) and ensures multi-item basket totals are stated
    explicitly before proposing item removals.
    """
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    resolver = default_resolver()
    quoted: dict[str, tuple[str, int]] = {}
    latest_basket: tuple[int, int, bool | None] | None = None
    for event in tool_events(state):
        if not event.get("ok"):
            continue
        data = event.get("data")
        if not isinstance(data, dict):
            continue
        if event.get("name") == "pricing_quote_order":
            units = data.get("units") or []
            total = data.get("final_total_vnd") or data.get("total_vnd")
            if isinstance(units, list) and len(units) >= 2 and isinstance(total, int) and not isinstance(total, bool):
                fs = data.get("freeship") if isinstance(data.get("freeship"), bool) else None
                latest_basket = (len(units), total, fs)
        else:
            units = [data] if event.get("name") == "pricing_get_quote" else []
        for unit in units:
            if not isinstance(unit, dict):
                continue
            sku = unit.get("sku")
            price = unit.get("final_price_vnd")
            parent = resolver.parent_of(sku) if sku else None
            if parent and isinstance(price, int) and not isinstance(price, bool):
                name = (resolver.product(parent) or {}).get("name") or parent
                quoted[parent] = (name, price)
    if len(quoted) < 2 and latest_basket is None:
        return None
    parts = []
    if len(quoted) >= 2:
        rows = [f"{name} ({sku}): {price:,}đ".replace(",", ".") for sku, (name, price) in quoted.items()]
        parts.append(
            "BẢNG GIÁ ĐÃ XÁC MINH TRONG CUỘC GỌI NÀY (đối chiếu đúng tên sản phẩm với đúng giá, "
            "tuyệt đối không gán nhầm giá giữa các mẫu/phụ kiện): " + " | ".join(rows) + "."
        )
    if latest_basket is not None:
        n_units, total_vnd, fs = latest_basket
        fs_note = (", miễn phí ship" if fs is True else ", chưa miễn phí ship" if fs is False else "")
        total_str = f"{total_vnd:,}đ".replace(",", ".")
        parts.append(
            f"TỔNG GIỎ ĐÃ BÁO GIÁ ({n_units} sản phẩm): {total_str}{fs_note}. "
            "Khi khách hỏi tổng cho đúng số lượng này, trả lời số tiền trên từ báo giá giỏ. "
            "Nếu khách đổi mẫu hoặc số lượng, tra giỏ mới trước khi báo tổng."
        )
    return " ".join(parts)


COMPACT_STYLE_REMINDER = (
    "Trả lời thẳng, ngắn gọn 1–3 câu bằng đúng dữ liệu mới cập nhật ở trên; chỉ gọi công cụ khi thật sự cần.")


def _style_reminder(state: AgentState, *, compact: bool = False) -> str:
    """Keep the current request and verified quotes salient at the point of reply."""
    parts = [COMPACT_STYLE_REMINDER if compact else STYLE_REMINDER]
    if (state.get("identity") or {}).get("status") == "resolved" and resume_plan(state):
        parts.append(
            "NỐI TIẾP LẦN TRƯỚC: dùng đúng chi tiết liên quan trong resume_plan ngay từ câu đầu. "
            "Khi khách quay lại về điểm vướng, chờ xác minh hoặc hẹn cũ (prior_concern), gắn cụm hồi tưởng "
            "ngắn ngay trong cùng câu xác nhận (ví dụ 'hôm trước anh/chị...', 'lịch gọi lại hôm qua...'). "
            "Khi nhắc ưu đãi đã báo có promo_code thì kèm mã đó; khi giá đổi thì nêu giá cũ và mã cũ ở câu "
            "riêng rồi nêu giá hôm nay; khi tiếp tục đơn cũ thì nêu mã đơn và size/màu đã lưu. "
            "Không đọc lại toàn bộ hồ sơ."
        )
    ledger = _multi_quote_summary(state)
    if ledger:
        parts.append(ledger)
    return " ".join(parts)


def build_request(state: AgentState, context: LLMContext,
                  skill_context: str | None = None, *, opening_facts: dict | None = None) -> list[dict]:
    """The provider-shaped message list for one orchestrator step.

    ``skill_context`` is the rendered procedure for this turn, or None. Defaulting to
    None keeps every existing caller -- and every run with skills off -- producing the
    same request it produced before.
    """
    if opening_facts is not None:
        facts = {key: value for key, value in opening_facts.items()
                 if key not in {"product_sku", "blocker_code"}}
        return [
            {"role": "system", "content": OPENING_NOTE + "\n" + json.dumps(facts, ensure_ascii=False)},
            {"role": "user", "content": OPENING_TRIGGER},
        ]
    allowed = _allowed(state)
    # Keep whole history blocks within budget, with superseded prices withheld.
    # The checkpoint keeps the full history; this narrows one request.
    plan = build_context(allowed, state)
    # The turn contract sits just before the data block, which stays the last message.
    note = turn_contract(state, context)
    history = [
        SystemMessage(content=CHAT_SYSTEM_PROMPT), *plan.messages,
        *([SystemMessage(content=note)] if note else []),
        SystemMessage(content=DATA_BLOCK_HEADER + json.dumps(
            application_data(state, plan, _callback_day(state, context)), ensure_ascii=False)),
    ]
    if skill_context:
        # After the data block, so the procedure is read against the evidence rather
        # than before it, and separate from the brief and the policy context: those
        # carry what is known, this carries what to do, and mixing them would make the
        # budgets meaningless. (The final-continuation note is already one of the
        # situational notes above, so it is not appended a second time here.)
        history.append(SystemMessage(content=SKILL_BLOCK_HEADER + skill_context))
    history.append(SystemMessage(content=_style_reminder(state)))
    return convert_to_openai_messages(_repair_invalid_tool_calls(history))


def _allowed(state: AgentState) -> list:
    """Private turns do not exist for an unresolved speaker.

    Filtered before the budget sees them, so a trim can never be what decides whether a
    private message was shown.
    """
    identity = state["identity"]
    return [message for message in state["messages"] if identity["status"] == "resolved"
            or message.additional_kwargs.get("visibility") != "private"]


def _fingerprint(messages: list) -> list[tuple]:
    return [(type(m).__name__, str(m.content), str(getattr(m, "tool_calls", "")),
             getattr(m, "tool_call_id", None)) for m in messages]


#: The data block's changes after this turn's tool results or on the next turn of the call.
DATA_UPDATE_HEADER = "Dữ liệu ứng dụng cập nhật (thay giá trị cũ ở các trường sau):\n"

#: Cap accumulated messages before forcing a clean rebuild so prompt depth stays bounded.
_MAX_CACHED_MESSAGES = 48


#: Nested dict keys where diffing one level deeper avoids re-emitting unchanged sub-blocks
#: (such as 600-token RAG policy chunks, unchanged call_brief sections, or stage checklists).
_NESTED_DIFF_KEYS = frozenset({"retrieval_context", "call_brief", "working", "checkout", "stage"})


def _diff_data(old: dict, new: dict, *, depth: int = 0) -> dict:
    """Minimal structured delta between two ``application_data`` snapshots."""
    delta: dict = {}
    for key in sorted({*old, *new}):
        ov, nv = old.get(key), new.get(key)
        if ov == nv:
            continue
        if (depth < 2 and isinstance(ov, dict) and isinstance(nv, dict)
                and (depth > 0 or key in _NESTED_DIFF_KEYS)):
            sub = _diff_data(ov, nv, depth=depth + 1)
            if sub:
                delta[key] = sub
        else:
            delta[key] = nv
    return delta


def _only_same_day_inventory_aged(cached_history: list[tuple], cached_raw: list[tuple] | None,
                                  plan_prefix: list, raw_prefix: list, state: dict) -> bool:
    """True when ``plan_prefix`` only diverged because a same-day ``inventory_check`` aged.

    Superseded *prices* (``pricing_get_quote`` / ``pricing_quote_order``) or cross-day quotes
    must still trigger a fresh rebuild so stale monetary figures are physically stripped.
    """
    from langchain_core.messages import ToolMessage
    from ecommerce_callcenter_agent.agent.working import quote_status

    if len(plan_prefix) != len(cached_history) or len(raw_prefix) != len(cached_history):
        return False
    if quote_status(state)[1] == "quoted_on_another_business_date":
        return False
    if cached_raw is None or _fingerprint(raw_prefix) != cached_raw:
        return False
    for old_fp, new_msg in zip(cached_history, plan_prefix):
        if _fingerprint([new_msg])[0] == old_fp:
            continue
        if not (isinstance(new_msg, ToolMessage) and new_msg.name == "inventory_check"):
            return False
    return True


def remember_request(state: AgentState, context: LLMContext, messages: list[dict], *,
                     skill_context: str | None = None, cross_turn_ok: bool = True) -> None:
    """Keep the request this round sent, so the next round or next turn extends it.

    A provider caches the longest exact prefix it has seen. Rebuilt from scratch on turn 2+,
    the previous turn's data block and notes disappeared from the middle, forcing the provider
    to re-read all subsequent history and the entire data/skill block uncached every turn.
    """
    allowed = _allowed(state)
    plan = build_context(allowed, state)
    identity = state.get("identity") or {}
    context.turn_request = {
        "session_id": state.get("session_id"),
        "turn_id": state["turn_id"],
        "identity_sig": (identity.get("status"), identity.get("customer_ref")),
        "messages": list(messages),
        "history": _fingerprint(plan.messages),
        "raw_history": _fingerprint(allowed),
        "data": application_data(state, plan, _callback_day(state, context)),
        "skill_context": skill_context,
        "cross_turn_ok": bool(cross_turn_ok and not plan.trimmed and not plan.over_budget),
    }


def continue_request(state: AgentState, context: LLMContext, *,
                     skill_context: str | None = None) -> list[dict] | None:
    """This round/turn's request as the previous one plus what happened since, or None.

    Extends both intra-turn tool rounds and subsequent turns of the same session when
    identity is unchanged and history grew append-only without trimming. Falls back to
    ``None`` (fresh ``build_request``) whenever history was trimmed, a stale price was
    withheld, identity changed, or improvement exemplars must be injected per turn.
    """
    cached = getattr(context, "turn_request", None)
    if not cached:
        return None
    if cached.get("session_id") != state.get("session_id"):
        return None
    same_turn = cached["turn_id"] == state["turn_id"]
    identity = state.get("identity") or {}
    identity_sig = (identity.get("status"), identity.get("customer_ref"))
    if not same_turn:
        if not cached.get("cross_turn_ok") or context.improvement_service is not None:
            return None
        if cached.get("identity_sig") != identity_sig:
            return None
        if len(cached["messages"]) >= _MAX_CACHED_MESSAGES:
            return None
    allowed = _allowed(state)
    plan = build_context(allowed, state)
    if not same_turn and (plan.trimmed or plan.over_budget):
        return None
    seen = cached["history"]
    stock_aged = False
    if _fingerprint(plan.messages[:len(seen)]) != seen:
        if not same_turn and _only_same_day_inventory_aged(
                seen, cached.get("raw_history"), plan.messages[:len(seen)], allowed[:len(seen)], state):
            stock_aged = True
        else:
            return None
    data = application_data(state, plan, _callback_day(state, context))
    changed = _diff_data(cached["data"], data)
    if stock_aged:
        changed["stock_note"] = "Tồn kho ở lượt trước chỉ tham khảo; nếu cần xác nhận số lượng tồn mới thì gọi inventory_check."
    messages = [*cached["messages"],
                *convert_to_openai_messages(_repair_invalid_tool_calls(plan.messages[len(seen):]))]
    if not same_turn:
        note = turn_contract(state, context)
        if note:
            messages.append({"role": "system", "content": note})
    if changed:
        messages.append({"role": "system", "content": DATA_UPDATE_HEADER + json.dumps(
            changed, ensure_ascii=False)})
    if not same_turn and skill_context and skill_context != cached.get("skill_context"):
        messages.append({"role": "system", "content": SKILL_BLOCK_HEADER + skill_context})
    # The answer is written after the latest context: compact recency reminder goes last.
    messages.append({"role": "system", "content": _style_reminder(state, compact=True)})
    return messages


def cache_key(state: AgentState) -> str:
    """The conversation's prompt-cache key: stable for the session, and not its id."""
    return "conv-" + hashlib.sha256(str(state.get("session_id")).encode()).hexdigest()[:16]
