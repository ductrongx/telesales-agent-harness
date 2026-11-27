"""A reply may say the shop already did something only when the call shows that it did.

"Yêu cầu của chị đã được ghi nhận", "đơn đã được tạo", "đã hẹn gọi lại lúc 9 giờ": each states
an action of the shop as done. The customer hears it as a promise kept, so a customer who asks
"was my request recorded?" and is told yes by a model that checked nothing is misled in the way
that costs most. The sources that can make such a sentence true are, and are only:

* a tool result of this call: the write the sentence is about, succeeded;
* the customer's record from earlier calls (the call brief): an action, an order, an outcome.

The customer's own words are never a source ("cuộc gọi đó đã được ghi nhận, đúng không?" is the
question, not the answer). Without a source the sentence is replaced by the one the playbook
gives for what is not known (PB-05: "hiện em chưa có thông tin về ..."), by the host, in place:
no second model call, and the rest of the reply is untouched.

The sentences are classified by what they claim (a request recorded, sent to staff, an order
placed, a callback booked, an order changed), not by their wording around it; each class asks
for the evidence of its own kind.
"""
from __future__ import annotations

import re

from ecommerce_callcenter_agent.agent.turn_kind import sentences

#: What each kind of claim says the shop did. Each is "đã" (or "đã được") plus the act.
_ACTS: dict[str, str] = {
    # "Em đã ghi nhận yêu cầu của anh" is the agent saying it heard the customer, which the playbook
    # asks of it (PB-05); only the status of a record ("yêu cầu đã được ghi nhận") is a claim.
    "request": r"(?!)",
    "sent": r"(?:gửi|chuyển)(?: \w+){0,3}? (?:yêu cầu|đề nghị|phản ánh|nhân viên|bộ phận|chuyên viên|người phụ trách)",
    "ordered": r"(?:tạo|lên|đặt|chốt)(?: \w+){0,2}? (?:đơn|hàng)",
    # Giờ hẹn nằm giữa hành động và tân ngữ: "đã đặt lịch 15:00 ngày 27/11 gọi lại" là đúng
    # cách một câu xác nhận lịch được viết, nên khoảng chen phải đủ rộng cho một mốc thời
    # gian. Với {0,2} câu đó lọt qua guard, và một lịch chưa hề được đặt vẫn được khẳng định.
    # ``[^\s,;]+`` chứ không phải ``\w+``: mốc thời gian chen vào có dấu hai chấm và dấu
    # gạch chéo ("15:00 ngày 27/11"), mà ``\w+`` không trùm được, nên câu lọt qua guard.
    # Dấu phẩy và chấm phẩy vẫn là biên: chúng kết thúc mệnh đề đang nói về lịch hẹn.
    "callback": (r"(?:(?:hẹn|đặt lịch|lên lịch|đặt hẹn)(?: [^\s,;]+){0,6}? "
                 r"(?:gọi|liên hệ|lại|phản hồi)|(?:ghi|đặt|lên|chốt) lịch\b)"),
    "changed": (r"(?:(?:đổi|huỷ|hủy|cập nhật|hoàn)(?: \w+){0,2}? (?:size|màu|đơn|địa chỉ|tiền|sản phẩm|hàng)"
                r"|(?:ghi|lưu|sửa) địa chỉ\b)"),
    # No tool writes a note on an order or a delivery: such a sentence can never be true.
    "noted": r"(?:ghi chú|lưu ý|note)",
}
#: With "đã được" the subject already names the object ("đơn hàng đã được đặt"), so the verb alone is
#: enough there; the active form ("em đã tạo đơn") needs its object.
_PASSIVE: dict[str, str] = {
    "request": r"(?:ghi nhận|tiếp nhận|xử lý|lưu)",
    "sent": r"(?:gửi|chuyển)",
    "ordered": r"(?:tạo|đặt|lên|chốt)",
    "callback": r"(?:hẹn|đặt hẹn|lên lịch|đặt lịch)",
    "changed": r"(?:đổi|huỷ|hủy|cập nhật|hoàn)",
    "noted": r"(?:ghi chú|lưu ý|ghi lại)",
}
_CLAIM = {
    kind: re.compile(r"\bđã (?:(?P<passive>được )" + _PASSIVE[kind] + r"\b|" + act + ")", re.IGNORECASE)
    for kind, act in _ACTS.items()}
#: The customer is the one who did it: "chị đã đặt hàng hôm qua".
_CUSTOMER_DID = re.compile(r"(?:chị|anh|bạn|khách|cô|chú|mình|bác)\s+(?:vừa\s+)?$", re.IGNORECASE)
#: A sentence that does not assert it: refusal, future, condition, an offer, a question.
_NOT_ASSERTED = re.compile(
    r"(?<!\w)(?:chưa|không|chẳng|nếu|khi nào|sẽ|để|liệu|có thể|hay|hoặc|muốn|cần|nên|phải|"
    r"xin|vui lòng)(?!\w)", re.IGNORECASE)
_CALLBACK_PROMISE = re.compile(
    r"\b(?:em|shop|bên em)\s+sẽ\s+(?:gọi lại|liên hệ lại)\b.{0,64}"
    r"\b(?:(?:lúc|vào|đúng)\s+\w+|\d{1,2}(?::\d{2}|\s*(?:h|giờ))|(?:sáng|chiều|tối) (?:nay|mai))",
    re.I)
_CALLBACK_CHANGE_CLAIM = re.compile(
    r"\b(?:đã (?:dời|đổi|hủy|huỷ|cập nhật) (?:lịch|cuộc hẹn)|"
    r"(?:lịch(?: hẹn)?|cuộc hẹn) đã (?:được )?(?:dời|đổi|hủy|huỷ|cập nhật))\b", re.I)
_PRICE_CHANGE_SUBJECT = re.compile(r"\b(?:báo giá|mức giá|giá)\b", re.I)
_ORDER_CHANGE_SUBJECT = re.compile(r"\b(?:đơn|địa chỉ|yêu cầu|đổi trả)\b", re.I)
_ADDRESSED_ORDER = re.compile(
    r"\bđịa chỉ\b.{0,100}\bđã\s+(?:ghi nhận|ghi|lưu|sửa|cập nhật)\b.{0,30}"
    r"\b(?:vào|trên|trong|cho)\s+đơn\b", re.IGNORECASE)

#: The tool results that prove each kind.
_PROOF = {
    "request": {"order_update", "order_create", "handoff_transfer", "schedule_callback"},
    "sent": {"handoff_transfer"},
    "ordered": {"order_create"},
    "callback": {"schedule_callback"},
    "changed": {"order_update"},
    "noted": set(),
}
#: The brief's outcome of an earlier call that proves each kind.
_PROOF_OUTCOME = {"sent": {"chuyen_may"}, "callback": {"hen_goi_lai"}, "request": {"chuyen_may", "hen_goi_lai"}}

_UNKNOWN = {
    "request": "việc yêu cầu của {h} đã được ghi nhận",
    "sent": "việc yêu cầu đã được chuyển cho nhân viên",
    "ordered": "việc đơn hàng đã được tạo",
    "callback": "lịch gọi lại đã được hẹn",
    "changed": "việc thay đổi đơn hàng đã được thực hiện",
    "noted": "việc ghi chú này được lưu cho đơn hàng",
}


def _proved(kind: str, state: dict, sentence: str) -> bool:
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    events = [event for event in tool_events(state) if event.get("ok")]
    brief = state.get("call_brief") or {}
    if kind == "ordered":
        from ecommerce_callcenter_agent.agent.prefetch import _ORDER_ID

        mentioned = {code.casefold() for code in _ORDER_ID.findall(sentence)}
        if mentioned:
            orders = list(brief.get("orders") or [])
            for event in events:
                if event["name"] == "order_create":
                    orders.append(event["data"])
                elif event["name"] == "order_status":
                    orders.extend(event["data"].get("orders") or [])
            known = {row["order_id"].casefold() for row in orders
                     if isinstance(row, dict) and isinstance(row.get("order_id"), str)}
            return mentioned <= known
    if {event["name"] for event in events} & _PROOF[kind]:
        return True
    last = brief.get("last_session") or {}
    if kind == "request" and last.get("actions"):
        return True
    if kind == "ordered" and brief.get("orders"):
        return True
    return str(last.get("outcome") or "") in _PROOF_OUTCOME.get(kind, set())


def _claim_kind(sentence: str) -> str | None:
    if sentence.rstrip().endswith("?") or _NOT_ASSERTED.search(sentence):
        return None
    # The more specific acts first: "lịch gọi lại đã được đặt hẹn" is a callback, not an order.
    for kind in ("noted", "callback", "sent", "request", "changed", "ordered"):
        for found in _CLAIM[kind].finditer(sentence):
            subject = re.split(r"[,;]", sentence[:found.start()])[-1]
            if not found["passive"] and _CUSTOMER_DID.search(subject):
                continue
            if kind == "changed" and _PRICE_CHANGE_SUBJECT.search(subject) \
                    and not _ORDER_CHANGE_SUBJECT.search(subject):
                continue
            return kind
    return None


_UNVERIFIED_HOLD = re.compile(
    r"\b(?:em|shop|bên em|bên shop)\s+(?:(?:sẽ|vẫn|có thể|cam kết)\s+)?"
    r"(?:giữ|bảo lưu|khóa)\s+(?:(?:đúng|nguyên|mức|mã)\s+){0,3}"
    r"(?:giá|khuyến mãi|ưu đãi|mã giảm)\b", re.I)


def ground_actions(text: str, state: dict) -> tuple[str, list[str]]:
    """The reply with each unsupported "the shop did it" sentence replaced; the kinds replaced."""
    from ecommerce_callcenter_agent.agent.persona import customer_honorific
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    honorific = customer_honorific(state) or "mình"
    address_result = next((event["data"] for event in reversed(tool_events(state))
                           if event["ok"] and event["name"] == "order_update"
                           and (event["data"].get("action") or event["args"].get("action"))
                           == "update_address"), None)
    new_callback = any(event["ok"] and event["name"] == "schedule_callback"
                       and event["turn_id"] == state.get("turn_id") for event in tool_events(state))
    pending = next((notice for notice in reversed(state.get("callback_notices") or [])
                    if notice.get("turn_id") == state.get("turn_id") and notice.get("action")), None)
    out: list[str] = []
    replaced: list[str] = []
    for sentence in sentences(text):
        if _UNVERIFIED_HOLD.search(sentence) and "?" not in sentence \
                and not re.search(r"\b(?:tạm|chưa chắc|nếu còn hiệu lực)\b", sentence, re.I):
            out.append(f"Khi {honorific} quyết, em kiểm tra lại giá và ưu đãi lúc đó nhé.")
            replaced.append("offer_hold")
            continue
        kind = _claim_kind(sentence)
        changing = _CALLBACK_CHANGE_CLAIM.search(sentence) and "?" not in sentence
        promise = _CALLBACK_PROMISE.search(sentence) and "?" not in sentence
        if pending and pending["action"] != "cancel" and (changing or promise or kind == "callback"):
            from ecommerce_callcenter_agent.agent.nodes.respond import _format_callback_vi

            action = "dời lịch" if pending["action"] == "reschedule" else "đặt lịch"
            out.append(f"Dạ, em đã {action} gọi lại vào {_format_callback_vi(pending['callback_at'])} ạ.")
            replaced.append("callback")
            continue
        if changing:
            if not (pending and pending["action"] == "cancel"):
                out.append("Dạ, em chưa xác nhận được thay đổi lịch gọi lại ạ.")
                replaced.append("callback")
                continue
        if promise:
            if not new_callback:
                out.append("Dạ, em chưa xác nhận được lịch gọi lại ạ.")
                replaced.append("callback")
                continue
        if ((kind == "changed" and re.search(r"\bđịa chỉ\b", sentence, re.IGNORECASE))
                or (not sentence.endswith("?") and not _NOT_ASSERTED.search(sentence)
                    and _ADDRESSED_ORDER.search(sentence))):
            if address_result and address_result.get("status") == "updated":
                out.append(sentence)
                continue
            replaced.append("changed")
            if address_result and address_result.get("status") == "requested":
                out.append("Dạ, em đã gửi yêu cầu cập nhật địa chỉ cho đơn này ạ.")
            else:
                out.append("Dạ, hiện em chưa có thông tin về việc cập nhật địa chỉ cho đơn này ạ.")
        elif kind is None or (kind != "callback" or not state.get("callback_observed")) \
                and _proved(kind, state, sentence):
            out.append(sentence)
        else:
            replaced.append(kind)
            out.append(f"Dạ, hiện em chưa có thông tin về {_UNKNOWN[kind].format(h=honorific)}, "
                       f"em có thể hẹn gọi lại để kiểm tra nếu {honorific} muốn ạ.")
    if not replaced:
        return text, []
    # Two replaced sentences of one reply say it once.
    seen: set[str] = set()
    unique = [s for s in out if not (s in seen or seen.add(s))]
    return " ".join(unique), replaced
