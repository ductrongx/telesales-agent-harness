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


def application_data(state: AgentState, plan) -> dict:
    """The structured block beside the history: state as data, never as instruction.

    Unresolved identity is a filter, not a flag: private messages and private pending items
    are dropped before the model sees them rather than marked for it to respect.
    """
    identity = state["identity"]
    orchestration = state["orchestration"]
    pending = [item for item in state["pending_items"] if identity["status"] == "resolved"
               or item["subject_ref"].startswith(("public:", "identity:"))]
    data = {
        # No raw perception: the model reads the customer's own words in the history, and
        # a second, machine-extracted copy of them only gives it two versions to reconcile.
        "identity": _identity_view(identity),
        # Policy and lookup status only; the node owns that shape.
        "retrieval_context": retrieval_projection(state),
        # Composed by the brief node after retrieval. Recomposed here only on the paths
        # that skip retrieval entirely, such as a host-requested final continuation.
        # Through ``prompt_brief`` so the object serialized here is the same one the
        # budget was measured on: ``_budget_meta`` is a diagnostic, never a model input.
        "call_brief": prompt_brief(state.get("call_brief") or compact_call_brief(state)),
        # A filtered view, not the state group: no identifier-named slot, nothing
        # belonging to a product the conversation has moved off, and size-capped.
        # What the customer said is in the history; working memory repeats it only when the
        # history was cut and the words are no longer there.
        "working": working_projection(state, full=bool(plan.trimmed)),
        "pending_items": pending,
        "call_date": state["call_date"],
        "calendar": calendar_view(state["call_date"]),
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
        "checkout": checkout_projection(state),
        "persona": persona_projection(state),
    }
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
    moment = customer_time(state)
    if moment:
        data["customer_time"] = moment
    # Days since the order was received and which policy version it falls under: counted by the
    # host (agent.return_window); the model states the conclusion.
    window = return_window(state)
    if window:
        data["return_window"] = window
    # What the catalog check says fits the customer's stated needs (agent.advisor): the
    # comparison is the host's, on the catalog's own attributes; the model words the advice.
    advice = suggestion(state)
    if advice:
        data["shop_suggestion"] = advice
    return data


def customer_time(state: AgentState) -> dict | None:
    """The moment the customer just named, read by the host, or the readings it could have.

    The calendar arithmetic is the host's (perception.datetimes): ``at`` is the moment to
    use as is; ``candidates`` means the words fit more than one, and the customer is asked.
    """
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot, callback_slot

    reading = callback_slot(current_customer_message(state), state.get("call_date") or "")
    if isinstance(reading, Slot):
        return {"at": reading.at}
    if isinstance(reading, Ambiguous):
        if reading.reason == "time_window" and len(reading.candidates) == 2:
            return {"window": list(reading.candidates), "start": reading.candidates[0]}
        return {"candidates": list(reading.candidates)}
    return None


def resume_plan(state: AgentState) -> dict | None:
    """For a returning customer: recap, focus product, dated price, blockers, next step.

    Built by code from the brief so every returning call opens the same way, whatever the
    scenario: the model is handed a plan rather than asked to find one in JSON.
    """
    brief = state.get("call_brief") or {}
    if not brief.get("is_returning"):
        return None
    view = checkout_view(state)
    focus = view.get("focus") or {}
    resolver = default_resolver()
    previous = next((q for q in brief.get("products_advised") or []
                     if isinstance(q, dict) and resolver.same_product(
                         q.get("variant_sku") or q.get("sku"), focus.get("parent_sku"))), None)
    plan = {
        "product": focus.get("name"), "sku": view.get("target_sku") or focus.get("parent_sku"),
        "price_quoted_before_vnd": (previous or {}).get("price_quoted_vnd"),
        "quoted_on": (previous or {}).get("quoted_on"),
        "price_today_vnd": (view.get("quote") or {}).get("final_price_vnd"),
        # call_brief already carries the last session and its pending task; the plan adds
        # only what is not there.
        "next_step": None if brief.get("pending_task") else (
            brief.get("suggested_next_action")
            or ("chốt đơn nếu khách sẵn sàng" if focus else "hỏi nhu cầu hiện tại")),
    }
    return {key: value for key, value in plan.items() if value not in (None, [], "")}


#: The turn that opens a call: the customer has connected and said nothing yet. A returning
#: customer is greeted by what they were told before (the Call Brief), not asked again; a new one
#: gets a greeting. The shop is an AI assistant and says so. Nothing here states a price or a
#: promotion: those come from the brief only while it says they are still valid.
OPENING_NOTE = (
    "Cuộc gọi vừa nối máy, khách chưa nói gì: bạn mở đầu cuộc gọi. Chào khách và nói ngay mình là "
    "trợ lý ảo của shop. Nếu Call Brief cho biết khách đã liên hệ trước đây, xác nhận tiếp nối bằng "
    "điều đã trao đổi (sản phẩm đã tư vấn, điều còn vướng, giá hoặc khuyến mãi chỉ khi brief ghi và "
    "còn hiệu lực), rồi hỏi một câu xác nhận hoặc hỏi khách đã quyết định chưa; không hỏi lại điều "
    "brief đã có. Nếu là khách mới thì hỏi mình có thể giúp gì. Chỉ một đến hai câu ngắn.")
#: Standing in for the customer's missing words, so a provider that needs a user turn has one.
#: It is only in the request; it never enters the conversation history.
OPENING_TRIGGER = "(Cuộc gọi vừa được nối máy. Hãy mở đầu theo ghi chú ở trên.)"

#: Said when the reply will be read aloud on a phone call. How to word it, not what to claim:
#: the facts, prices and guards are the same as in chat. Only used for ``output_mode="speech"``.
SPEECH_NOTE = (
    "Câu trả lời lượt này sẽ được đọc thành tiếng cho khách qua điện thoại, khách không đọc được "
    "chữ. Nói tự nhiên như đang trò chuyện: câu đầu ngắn (khoảng tám đến mười hai từ) và vào thẳng "
    "kết luận cho điều khách vừa hỏi, không tự mở đầu bằng câu hẹn chờ kiểu «để em kiểm tra một chút» "
    "hay «chờ em xíu» (đường dây điện thoại đã tự đệm lúc tra cứu); tối đa hai câu, cả lượt khoảng hai mươi "
    "lăm từ (đọc thành tiếng mất chừng mười giây, khách không chờ được lâu hơn); không liệt kê, không gạch "
    "đầu dòng, không ký hiệu; nêu tối đa hai lựa chọn rồi hỏi khách có muốn nghe thêm không. Số tiền, số "
    "điện thoại, ngày giờ vẫn viết bằng chữ số như thường lệ.")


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
    if getattr(context, "opening_call", False):
        parts.append(OPENING_NOTE)
    if context.final_continuation:
        parts.append(CONTINUATION_NOTE)
    elif turn["kind"] == "opening_returning" and not resume_plan(state):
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
    from ecommerce_callcenter_agent.agent.basket import resumed_basket
    from ecommerce_callcenter_agent.agent.checkout import tool_events, unmatched_returning_quote

    if resumed_basket(state):
        parts.append("Khách đang tiếp tục nguyên giỏ đã báo trong resumed_basket. Dùng đủ SKU và số lượng "
                     "từ giỏ này; câu hỏi thêm về một món chưa đổi thành phần giỏ. Lấy giá mới từ "
                     "pricing_quote_order. Nếu điều khoản khác, đọc lại giỏ và chờ xác nhận mới.")
    elif unmatched_returning_quote(state):
        parts.append("Khách nhắc giá cũ nhưng chưa xác định được mẫu khớp với lịch sử. "
                     "Hỏi một câu ngắn để xác định mẫu, rồi mới báo giá hoặc tạo đơn.")
    for event in reversed(tool_events(state)):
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
    if checkout_info.get("cod_allowed") is False:
        parts.append(
            "Tổng giá trị đơn đang xét vượt 10.000.000đ nên theo chính sách KHÔNG hỗ trợ thanh toán COD: "
            "ngay ở bước báo giá hoặc đọc tóm tắt xác nhận đơn, phải nói rõ đơn trên 10 triệu cần chuyển "
            "khoản trước (hoặc gợi ý giảm số lượng xuống ≤ 10.000.000đ nếu khách muốn COD); tuyệt đối "
            "không hẹn giao COD cho đơn trên 10 triệu."
        )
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
    "trong lượt này, không hỏi lại trước khi tạo. Khách chỉ hỏi, kể một vấn đề hay nêu nhu cầu thì "
    "trả lời và hỏi khách có muốn làm không, chưa gọi. "
    "Cách trả lời: mở bằng \"Dạ\" và kết luận cho điều khách vừa hỏi; tối đa 3 câu (trừ khi báo "
    "đơn vừa tạo); chỉ một hai điểm khớp nhu cầu khách, không liệt kê thông số; nếu hỏi thì câu "
    "cuối là một câu hỏi cụ thể cho bước tiếp theo, không hỏi \"cần thêm thông tin gì không\"; "
    "chỉ mời đặt hàng khi khách đã có tín hiệu mua.")

_CONCERN_LABELS = {
    "can hoi chong": "hỏi ý chồng",
    "can hoi vo": "hỏi ý vợ",
    "can hoi nguoi nha": "hỏi ý người nhà",
    "can can nhac them": "cân nhắc thêm",
    "so sanh gia": "so sánh giá nơi khác",
    "vuot ngan sach": "vượt ngân sách",
    "khong muon lap lai": "không muốn nhắc lại thông tin cũ",
    "cho kiem tra ton kho": "chờ kiểm tra lại thông tin/tồn kho",
    "dat_qua": "băn khoăn giá cao",
    "so_sanh_gia": "so sánh giá bên khác",
    "cho_xac_minh": "chờ xác minh thông tin",
    "doi_qua_han": "đổi trả quá hạn",
    "chua_ro_bao_hanh": "băn khoăn bảo hành",
    "chua_nhan_callback": "chưa nhận cuộc gọi hẹn trước",
    "muon_chuyen_khoan": "ưu tiên chuyển khoản",
}


def _is_first_reply_of_call(state: AgentState) -> bool:
    """True until the agent has delivered its first spoken/text reply in this call."""
    return not any(
        isinstance(m, AIMessage) and not m.tool_calls
        and isinstance(m.content, str) and m.content.strip()
        for m in (state.get("messages") or [])
    )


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
            "Nếu gợi ý bỏ bớt món để vừa ngân sách/COD, luôn nêu rõ tổng tiền gốc của cả giỏ trước."
        )
    return " ".join(parts)


def _style_reminder(state: AgentState) -> str:
    """Final recency reminder: static style rules plus conditional high-salience hints.

    Dynamic additions fire only when applicable (Turn 1 returning call with an open
    concern, or >= 2 products quoted in this call) so non-returning single-SKU requests
    stay byte-identical.
    """
    parts = [STYLE_REMINDER]
    brief = state.get("call_brief") or {}
    anchor = brief.get("continuity_anchor") if isinstance(brief, dict) else None
    concerns = anchor.get("concern") if isinstance(anchor, dict) else None
    if (brief.get("is_returning") and state.get("identity", {}).get("status") == "resolved"
            and _is_first_reply_of_call(state)):
        labels = [_CONCERN_LABELS.get(c.strip(), c.strip()) for c in (concerns or [])
                  if isinstance(c, str) and c.strip()]
        cues = []
        if labels:
            cues.append(f"vướng mắc đã trao đổi ({', '.join(labels)})")
        if isinstance(anchor, dict) and anchor.get("product"):
            cues.append("tên sản phẩm đã trao đổi")
        if brief.get("pending_task"):
            cues.append("việc đang chờ xử lý")
        if isinstance(anchor, dict) and anchor.get("order_id"):
            cues.append("đơn hàng liên quan")
        if not cues and brief.get("last_session"):
            cues.append("một chi tiết cụ thể từ phiên gần nhất")
        if cues:
            parts.append(
                "NỐI TIẾP LẦN TRƯỚC (lượt đầu khách quay lại): ghép một mệnh đề ngắn từ Call Brief "
                f"vào câu trả lời hiện tại, chọn chi tiết liên quan nhất ({', '.join(cues)}). "
                "Xác nhận nhẹ với khách nếu họ chưa nói gì; nếu khách chuyển chủ đề thì theo yêu cầu "
                "hiện tại. Không hỏi lại điều Call Brief đã có."
            )
    ledger = _multi_quote_summary(state)
    if ledger:
        parts.append(ledger)
    return " ".join(parts)


def build_request(state: AgentState, context: LLMContext,
                  skill_context: str | None = None) -> list[dict]:
    """The provider-shaped message list for one orchestrator step.

    ``skill_context`` is the rendered procedure for this turn, or None. Defaulting to
    None keeps every existing caller -- and every run with skills off -- producing the
    same request it produced before.
    """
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
            application_data(state, plan), ensure_ascii=False)),
    ]
    if skill_context:
        # After the data block, so the procedure is read against the evidence rather
        # than before it, and separate from the brief and the policy context: those
        # carry what is known, this carries what to do, and mixing them would make the
        # budgets meaningless. (The final-continuation note is already one of the
        # situational notes above, so it is not appended a second time here.)
        history.append(SystemMessage(content=SKILL_BLOCK_HEADER + skill_context))
    if getattr(context, "opening_call", False):
        history.append(HumanMessage(content=OPENING_TRIGGER))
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


#: The data block's changes after this turn's tool results, placed after them.
DATA_UPDATE_HEADER = "Dữ liệu ứng dụng cập nhật sau kết quả công cụ (thay giá trị cũ):\n"


def remember_request(state: AgentState, context: LLMContext, messages: list[dict]) -> None:
    """Keep the request this round sent, so the next round of the turn extends it.

    A provider caches the longest prefix it has seen. Rebuilt from scratch, the next round
    would put this round's tool call and results *before* the data block and the notes,
    and everything after the history would be read again uncached.
    """
    allowed = _allowed(state)
    context.turn_request = {
        "turn_id": state["turn_id"], "messages": list(messages),
        "history": _fingerprint(allowed),
        "data": application_data(state, build_context(allowed, state))}


def continue_request(state: AgentState, context: LLMContext) -> list[dict] | None:
    """This round's request as the previous one plus what happened since, or None.

    None (build afresh) on a new turn, or when the history changed other than by appending
    -- a speaker resolved mid-turn showing private messages, say. The data block is not
    restated: what changed in it follows the new messages, and the model reads the later
    value as the current one.
    """
    cached = getattr(context, "turn_request", None)
    if not cached or cached["turn_id"] != state["turn_id"]:
        return None
    allowed = _allowed(state)
    seen = cached["history"]
    if _fingerprint(allowed[:len(seen)]) != seen:
        return None
    data = application_data(state, build_context(allowed, state))
    changed = {key: data.get(key) for key in {*data, *cached["data"]}
               if data.get(key) != cached["data"].get(key)}
    messages = [*cached["messages"],
                *convert_to_openai_messages(_repair_invalid_tool_calls(allowed[len(seen):]))]
    if changed:
        messages.append({"role": "system", "content": DATA_UPDATE_HEADER + json.dumps(
            dict(sorted(changed.items())), ensure_ascii=False)})
    # The answer is written after the tool results: the reminder goes last again.
    messages.append({"role": "system", "content": _style_reminder(state)})
    return messages


def cache_key(state: AgentState) -> str:
    """The conversation's prompt-cache key: stable for the session, and not its id."""
    return "conv-" + hashlib.sha256(str(state.get("session_id")).encode()).hexdigest()[:16]
