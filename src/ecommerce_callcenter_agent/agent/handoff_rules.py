"""Whether this turn calls for a transfer to a person, decided by code.

BTC's playbook says when a call goes to a person and when it does not:

* PB-06: a medical, child-safety or medicine question is not answered; it is transferred.
* PB-07: the customer may ask for a real person; then they get one.
* PB-05: a question the documents do not answer is *not* transferred: the agent says
  "hiện em chưa có thông tin về…", notes it and offers a follow-up -- also when the customer
  asks for "bên kỹ thuật" to check it (team decision, 2026-11-17). PB-05 has no "first time
  only": the 2026-11-17 rule that transferred it when asked again in a later call was dropped
  on 2026-11-21, as it has no basis in the playbook and BTC counts over-escalation.
* A call after one that ended in a transfer, asking what came of it, is transferred again:
  the PB-07 request was not met (``pending_transfer_followup``).
* An exchange or return is done with ``order.update`` (DT-07), not passed on.
* Anything a tool or the policy answers (price, stock, order, delivery, a refusal the
  policy dictates) is answered, not passed on.

Left to the model, transfers went both ways wrong on the team test set: questions about a
baby bottle's leaching or a car seat's crash test got a callback, while a stock check, an
expired-price refusal or the end of a call got "em đã gửi yêu cầu nhân viên…". So the
decision is made here from the customer's own words, the same way the order-consent guard
reads them, and the model only words it:

``required``  the turn must be transferred (PB-06, PB-07);
``allowed``   a reason a person may be needed is present (an exception or a complaint, a
              bulk deal, deleting data, internal information, a call about an earlier one
              that left something open, a request no tool performs); the model judges;
``forbidden`` no such reason, or no customer words at all (the call is ending): answer,
              use a tool, or say the information is not available yet (PB-05).

Patterns are written per kind of situation, not copied from test scenarios. They match the
lowercased text with its diacritics, because folding merges words that must stay apart
("đau" pain / "dấu" mark / "đầu" head, "hư" broken / "chưa" not yet).
"""
from __future__ import annotations

import re
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage

Verdict = Literal["required", "allowed", "forbidden"]

_W = r"[^.?!\n]{0,30}"   # a short stretch inside one sentence

# -- required -----------------------------------------------------------------------

#: The customer asks for a person (PB-07 and plain requests).
_ASKS_PERSON = re.compile(
    r"(?:\b(?:chuyển|nối máy|nối|kết nối|gặp|nói chuyện (?:với|cùng)|cho \w+ gặp|muốn gặp|"
    r"gọi cho|liên hệ)" + _W +
    r"(?:nhân viên|người thật|người phụ trách|quản lý|cấp trên|bộ phận|kỹ thuật viên|"
    r"dược sĩ|tổng đài viên|tư vấn viên|chuyên viên|người khác)\b"
    # "em chuyển giúp chị tư vấn thêm": the person is implied. Not a bank transfer, a
    # size or colour change, or moving an address or an order.
    r"|\bem chuyển (?:giúp|cho|hộ|dùm)\b"
    r"(?! (?:\w+ )?(?:khoản|tiền|sang|qua size|size|màu|địa chỉ|đơn)))")
_DECLINES_PERSON = re.compile(
    r"\b(?:không cần|khỏi|đừng|không muốn|chưa cần)\s+(?:\w+\s+){0,3}"
    r"(?:chuyển|gặp|nối|nói chuyện)\b")

#: PB-06: health, medicine and child safety. Words about effects on a body or a child's
#: safety, not product categories: "bình sữa giá bao nhiêu" is a sales question.
_SAFETY = re.compile(
    r"\b(?:thuốc|bệnh|y tế|y khoa|bác sĩ|dược sĩ|chữa (?:bệnh|đau|trị)|điều trị|trị liệu|"
    r"đau (?:gối|lưng|chân|khớp|cổ|vai|bụng|đầu)|giảm đau|bị đau|thấy đau|làm đau|"
    r"dị ứng|kích ứng|hen suyễn|viêm|"
    r"an toàn (?:cho|với) (?:bé|trẻ|con|em bé|trẻ em|trẻ nhỏ|trẻ sơ sinh)|"
    r"mức nào (?:thì |là )?(?:cho )?an toàn|"
    r"crash[- ]?test|(?:thử nghiệm|kiểm nghiệm|kiểm định) (?:\w+ ){0,2}va chạm|"
    r"va chạm (?:bên hông|trực diện|phía trước|phía sau)|"
    r"thôi nhiễm|bpa|độc hại|độc tố|chất độc|"
    r"mang thai|bà bầu|cho con bú)\b")

#: "An toàn" alone is a word for many things (a safe payment, a safe address); it is a
#: child-safety question only when the same message is about goods a child uses. The
#: nouns are kinds of goods, not brands or models.
_SAFE_WORD = re.compile(r"(?<!\w)an toàn(?!\w)")
_CHILD_GOODS = re.compile(
    r"(?<!\w)(?:ghế (?:ngồi )?(?:ô tô|xe hơi)|xe đẩy|nôi|cũi|bình sữa|núm ti|máy hút sữa|"
    r"địu|đồ chơi|cho bé|trẻ|em bé|sơ sinh)(?!\w)")

#: A customer on a third or later contact whose earlier one(s) left it unresolved. Both
#: parts are needed: "lần thứ ba chị hỏi giá" is only a repeated question, an answerable one.
_MANY_CONTACTS = re.compile(
    r"(?:lần thứ (?:ba|3|tư|4|năm|5)|gọi (?:mấy|nhiều|bao nhiêu) lần|mấy lần rồi|"
    r"lần trước (?:\w+ )?(?:bảo|nói|hứa)(?: \w+){0,3} chuyển)")
_STILL_UNRESOLVED = re.compile(
    r"(?:chưa (?:được )?(?:tư vấn|giải quyết|hỗ trợ|xử lý|gọi lại|ai gọi|có ai)|"
    r"(?:hoài|mãi) (?:không|chưa))")


def repeat_unresolved(text: str) -> bool:
    low = _lower(text)
    return bool(_MANY_CONTACTS.search(low) and _STILL_UNRESOLVED.search(low))


# -- allowed ------------------------------------------------------------------------

_ALLOWED = (
    # Asking for what the policy does not give. Keeping an expired price or gift is not
    # here: the playbook answers that with a refusal, not a transfer.
    ("exception", re.compile(
        r"\b(?:ngoại lệ|linh động|châm chước|đặc cách|du di|trường hợp đặc biệt)\b")),
    ("complaint", re.compile(
        r"\b(?:khiếu nại|phàn nàn|bức xúc|bực mình|thất vọng|không hài lòng|"
        r"lần thứ (?:ba|3|tư|4|năm|5)|gọi (?:mấy|nhiều|bao nhiêu) lần|mấy lần rồi|"
        r"(?:hoài|mãi) (?:không|chưa)|bồi thường|đền bù)\b")),
    ("bulk", re.compile(
        r"\b(?:số lượng lớn|mua sỉ|giá sỉ|chiết khấu|"
        r"(?:mười|hai mươi|ba mươi|năm mươi|một trăm|\d{2,})\s+(?:cái|chiếc|máy|đôi|bộ|hộp|thùng))\b")),
    ("delete_data", re.compile(
        r"\b(?:xóa|xoá|hủy|huỷ)\s+(?:\w+\s+){0,3}(?:thông tin|dữ liệu|hồ sơ|số điện thoại|tài khoản)\b")),
    ("internal", re.compile(
        r"\b(?:nội bộ|giá nhập|giá vốn|doanh số|tiền lương|hoa hồng|thông tin (?:của )?nhân viên)\b")),
    # Asking for a person to look into something, without asking to be put through.
    # A call about an earlier one that left something open: PB-05's "first time" is over.
    ("returning", re.compile(
        r"\b(?:hôm (?:trước|qua|kia)|lần trước|tuần trước|bữa trước|bữa qua|trước đó|"
        r"gọi lại (?:về|vụ|hỏi|để|cho|yêu cầu|việc)|nhắn lại|đang chờ|hỏi tiếp|kiểm tra tiếp|nhắn tiếp|"
        r"hỏi lại (?:vụ|chuyện|về))\b")),
    # Another person's record on a shared number.
    ("other_person", re.compile(r"\b(?:dùng chung|xài chung|số chung)\b")),
    # Requests no tool performs: changing a saved address, a delivery note, a stock alert.
    ("no_tool_task", re.compile(
        r"\b(?:(?:đổi|cập nhật|thay|sửa) (?:lại )?địa chỉ|ghi chú (?:giúp|cho|lại|giao)|"
        r"giao (?:gần nhau|cùng lượt|cùng lúc)|"
        r"báo (?:lại |giúp |cho \w+ )?khi (?:có hàng|về hàng|hàng về)|"
        # Dropping one item from an order: order.update exchanges, returns or readdresses,
        # it does not remove a line.
        r"(?:bỏ|bớt) (?:\w+ ){0,3}(?:khỏi đơn|ra khỏi đơn)|không lấy (?:\w+ ){0,3}nữa|"
        r"chỉ (?:giữ|còn) (?:lại )?(?:máy|đôi|cái|món|bộ))\b")),
    ("defect", re.compile(
        r"\b(?:bị lỗi|lỗi (?:máy|kỹ thuật|sản phẩm)|bị hỏng|hỏng rồi|bị hư|hư rồi|"
        r"không lên nguồn|không hoạt động|bị bể|bị vỡ|bị rách|bị móp)\b")),
)

#: The agent's own offer of a person, which a bare "ừ" then accepts.
_OFFERED_PERSON = re.compile(r"\b(?:chuyển|kết nối|nối máy)" + _W +
                             r"(?:nhân viên|người phụ trách|quản lý|bộ phận|dược sĩ)\b")
_YES = re.compile(r"^\W*(?:ừ|ừm|dạ|vâng|ok|oke|được|có|đồng ý)\b")


def _lower(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower())


def _customer_texts(state: dict) -> tuple[str, list[str]]:
    """This turn's customer words and every earlier customer message of this call."""
    turn_id = state.get("turn_id")
    current, earlier = "", []
    for message in state.get("messages") or []:
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            if message.additional_kwargs.get("turn_id") == turn_id:
                current = message.content
            else:
                earlier.append(message.content)
    return current, earlier


def _previous_agent(state: dict) -> str:
    turn_id = state.get("turn_id")
    for message in reversed(state.get("messages") or []):
        if (isinstance(message, AIMessage) and isinstance(message.content, str)
                and message.content.strip()
                and message.additional_kwargs.get("turn_id") != turn_id):
            return message.content
    return ""


def asks_for_person(text: str) -> bool:
    low = _lower(text)
    return bool(_ASKS_PERSON.search(low)) and not _DECLINES_PERSON.search(low)


def safety_question(text: str) -> bool:
    low = _lower(text)
    return bool(_SAFETY.search(low)) or bool(_SAFE_WORD.search(low) and _CHILD_GOODS.search(low))


#: Catalog categories whose safety questions are PB-06 whatever the customer calls the item.
_CHILD_CATEGORIES = ("me-be",)


def _products_in_discussion(state: dict) -> list[str]:
    """SKUs this turn is about: named in it, held in the session's product slot, or carried
    in from earlier calls by the Call Brief. A returning customer says "mấy mẫu đó"."""
    from ecommerce_callcenter_agent.agent.working import PRODUCT_SLOT

    turn_id = state.get("turn_id")
    skus = [str(entity.get("value")) for entity in (state.get("perception") or {}).get("entities") or []
            if entity.get("name") in {"sku", "product_name"} and entity.get("source_turn_id") == turn_id
            and entity.get("value")]
    slot = (state.get("working_slots") or {}).get(PRODUCT_SLOT) or {}
    if slot.get("value"):
        skus.append(str(slot["value"]))
    brief = state.get("call_brief") or {}
    skus.extend(str(sku) for sku in brief.get("current_interest") or [] if sku)
    advised = (brief.get("profile_facts") or {}).get("product_advised")
    if isinstance(advised, dict):
        advised = advised.get("value")
    if advised:
        skus.append(str(advised))
    skus.extend(str(item.get("sku")) for item in brief.get("products_advised") or []
                if isinstance(item, dict) and item.get("sku"))
    return list(dict.fromkeys(skus))


def child_goods_in_discussion(state: dict) -> bool:
    """Is a product under discussion a mother-and-baby item, by its catalog category?"""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    for sku in _products_in_discussion(state):
        try:
            product = resolver.product(resolver.parent_of(sku) or sku)
        except Exception:  # noqa: BLE001 - an unknown SKU is simply not child goods
            product = None
        category = str((product or {}).get("category") or "")
        if category.startswith(_CHILD_CATEGORIES):
            return True
    return False


def safety_question_in_context(state: dict, text: str) -> bool:
    """PB-06 for this turn: the words alone, or "an toàn" about a mother-and-baby product
    the customer only refers to ("tiêu chuẩn an toàn của mấy mẫu đó")."""
    if safety_question(text):
        return True
    return bool(_SAFE_WORD.search(_lower(text))) and child_goods_in_discussion(state)


def allowed_reasons(text: str) -> list[str]:
    low = _lower(text)
    return [name for name, pattern in _ALLOWED if pattern.search(low)]


def handoff_verdict(state: dict, *, continuation: bool = False) -> dict:
    """``{"verdict": "required"|"allowed"|"forbidden", "reasons": [...]}`` for this turn.

    ``required`` comes only from this turn's words; a reason said earlier in the call
    still makes a transfer ``allowed`` (the customer asked at turn 2, the agent offered at
    turn 3, the transfer is sent at turn 4).
    """
    current, earlier = _customer_texts(state)
    if continuation:
        # No new words, but a reason given earlier in the call still stands: the customer
        # asked at turn 1 and the transfer is sent as the call closes.
        earlier = [*earlier, current] if current else earlier
        current = ""
    required = []
    if asks_for_person(current):
        required.append("customer_asked")
    elif _YES.search(_lower(current)) and _OFFERED_PERSON.search(_lower(_previous_agent(state))):
        required.append("customer_accepted_offer")
    if safety_question_in_context(state, current):
        required.append("safety_PB06")
    if repeat_unresolved(current):
        required.append("repeat_unresolved")
    if not continuation and pending_transfer_followup(state):
        required.append("transfer_followup")
    if required:
        return {"verdict": "required", "reasons": required}
    reasons: list[str] = []
    for text in (current, *earlier):
        for reason in [*allowed_reasons(text),
                       *(["customer_asked"] if asks_for_person(text) else []),
                       *(["safety_PB06"] if safety_question_in_context(state, text) else [])]:
            if reason not in reasons:
                reasons.append(reason)
    if reasons:
        return {"verdict": "allowed", "reasons": reasons}
    return {"verdict": "forbidden", "reasons": ["no_customer_words"] if continuation else []}


# -- what the model is told ------------------------------------------------------------

_REASON_TEXT = {
    "customer_asked": "khách yêu cầu gặp/chuyển nhân viên",
    "customer_accepted_offer": "khách đồng ý lời đề nghị chuyển nhân viên",
    "repeat_unresolved": "khách liên hệ lại nhiều lần mà việc cũ chưa được giải quyết (PB-10)",
    "transfer_followup": "cuộc trước đã chuyển nhân viên, khách gọi lại hỏi kết quả mà việc đó "
                         "chưa được giải quyết (PB-07)",
    "safety_PB06": "câu hỏi y tế / an toàn cho trẻ / thuốc (PB-06): không tư vấn, chỉ nêu "
                   "thông số hãng công bố nếu có",
}

#: The note for a turn, or "" when the model judges (``allowed``).
REQUIRED_NOTE = (
    "CHUYỂN NHÂN VIÊN: BẮT BUỘC trong lượt này ({reasons}). Gọi handoff_transfer với brief đủ "
    "escalation_reason, conversation_summary, open_questions, next_action, rồi báo khách ngắn gọn "
    "là đã gửi yêu cầu. Không thay bằng hẹn gọi lại."
)
FORBIDDEN_NOTE = (
    "CHUYỂN NHÂN VIÊN: KHÔNG trong lượt này (không có lý do chuyển theo playbook). Trả lời bằng "
    "công cụ hoặc chính sách; câu nào tài liệu không có thì nói \"hiện em chưa có thông tin về "
    "...\", ghi nhận và đề nghị hẹn phản hồi (schedule_callback) nếu khách muốn (PB-05). Không nói "
    "đã gửi yêu cầu cho nhân viên."
)
FORBIDDEN_FEEDBACK = (
    "Transfer refused: nothing in the customer's words calls for a person under the shop "
    "playbook (no request for a person, no medical or child-safety question, no exception, "
    "complaint, bulk deal or task without a tool). Answer with the tools or the policy. If the "
    "documents do not have the answer, say \"hiện em chưa có thông tin về ...\", note the "
    "question and offer a callback (schedule_callback). Do not tell the customer a request was sent."
)
REQUIRED_RETRY = (
    "Theo playbook, lượt này phải chuyển nhân viên ({reasons}) nhưng bản nháp chưa gọi "
    "handoff_transfer. Gọi handoff_transfer ngay với brief đủ bốn mục, không thay bằng hẹn gọi lại."
)


def reason_text(verdict: dict) -> str:
    return "; ".join(_REASON_TEXT.get(reason, reason) for reason in verdict.get("reasons") or [])


def turn_note(verdict: dict) -> str:
    if verdict.get("verdict") == "required":
        return REQUIRED_NOTE.format(reasons=reason_text(verdict))
    if verdict.get("verdict") == "forbidden" and verdict.get("reasons") != ["no_customer_words"]:
        # A host continuation already has its own note, and it says to act only on what
        # the customer asked; adding this one there would only repeat it.
        return FORBIDDEN_NOTE
    return ""


def handoff_sent(state: dict) -> bool:
    """A transfer request already succeeded in this conversation."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    return any(event.get("name") == "handoff_transfer" and event.get("ok")
               and not (event.get("data") or {}).get("error")
               for event in tool_events(state))


def handoff_failed(state: dict) -> bool:
    """A transfer was tried in this conversation and no attempt went through.

    Then nothing was sent: any "em đã gửi yêu cầu cho nhân viên" would be untrue.
    """
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    attempts = [event for event in tool_events(state) if event.get("name") == "handoff_transfer"]
    return bool(attempts) and not any(
        event.get("ok") and not (event.get("data") or {}).get("error") for event in attempts)


# -- a returning customer asking for the result of an earlier request -------------------
#
# "Hôm trước em hẹn kiểm tra, giờ có kết quả chưa?" is answered by what the lookup finds,
# not by the words: stock, an order or a price are looked up and answered; something the
# tools and documents still do not have is the second time of PB-05's "first time", and
# goes to a person. So the decision is made after the lookup, on the reply the model drafts.

_RETURNING_CUE = re.compile(
    r"\b(?:hôm (?:trước|qua|kia)|lần trước|tuần trước|bữa trước|bữa qua|trước đó|"
    r"gọi lại|nhắn lại|hỏi tiếp|kiểm tra tiếp|nhắn tiếp|hỏi lại)\b")
_ASKS_RESULT = re.compile(
    r"(?:\bchưa\b(?:\s+(?:em|ạ|vậy|ha|nhỉ|chị|anh|cô|cháu))?\s*(?:[?.;,!]|$)|"
    r"\bcó kết quả\b|\b(?:kiểm tra|xác nhận|xác minh|tra|rà soát|tìm) được\b|\bcó thông tin\b)")
_ASKS_AGAIN = re.compile(r"\b(?:hỏi tiếp|hỏi lại|kiểm tra tiếp|nhắn tiếp|gọi lại hỏi)\b")
#: What a lookup answers: asked again, it is looked up, not passed on.
_LOOKUP_TOPIC = re.compile(
    r"\b(?:có hàng|còn hàng|hết hàng|hàng về|về hàng|tồn kho|ngày về|"
    r"vận đơn|giao hàng|điểm quét|trạng thái đơn|đơn hàng|"
    r"giá|mã giảm|mã|khuyến mãi|ưu đãi|còn giảm)\b")
#: The draft still has no answer.
_ABSTAINS = re.compile(
    r"(?:chưa có thông tin|không có thông tin|chưa (?:xác nhận|xác minh|kiểm tra|tra) được|"
    r"chưa thể (?:xác nhận|xác minh)|chưa nắm được|chưa có kết quả|chưa có dữ liệu)")
#: Tools that look something up (model-facing names).
LOOKUP_TOOLS = frozenset({"catalog_search", "inventory_check", "order_status", "pricing_get_quote",
                          "pricing_quote_order", "policy_search", "promo_check", "shipping_quote"})

LOOKUP_FIRST_FEEDBACK = (
    "Transfer refused for now: the customer is asking again about something a lookup answers "
    "(stock, restock date, an order, delivery, a price or a promotion). Look it up first with the "
    "matching tool and answer from the result. Transfer only if the tools still have no answer."
)


def pending_transfer_followup(state: dict) -> bool:
    """The last call ended in a transfer and the customer now asks what came of it.

    PB-07: a customer who asked for a person gets one. If that call's transfer went
    unanswered and the customer comes back asking for the result, the request still stands;
    the agent has nothing more to say about it, so it goes to a person again. Read from the
    Call Brief's last session, so it needs long-term memory (the memory-less baseline never
    sees it). Asking *new* questions on a return call is not this: those are answered, or
    handled under PB-05.
    """
    last = (state.get("call_brief") or {}).get("last_session") or {}
    if str(last.get("outcome") or "") != "chuyen_may":
        return False
    current, earlier = _customer_texts(state)
    if not _ASKS_RESULT.search(_lower(current)):
        return False
    return any(_RETURNING_CUE.search(_lower(text)) for text in (current, *earlier))


def followup_question(state: dict) -> bool:
    """This turn asks for the result of something raised in an earlier call.

    The customer may say they are calling back in the first turn and ask "kiểm tra được
    chưa?" in the second, so the cue is looked for anywhere in this call so far.
    """
    current, earlier = _customer_texts(state)
    low = _lower(current)
    # "Chị hỏi tiếp bảo hành motor": asking again is itself the request for the result.
    if _ASKS_AGAIN.search(low):
        return True
    if not _ASKS_RESULT.search(low):
        return False
    return any(_RETURNING_CUE.search(_lower(text)) for text in (current, *earlier))


def lookup_topic(state: dict) -> bool:
    current, _ = _customer_texts(state)
    return bool(_LOOKUP_TOPIC.search(_lower(current)))


def abstains(draft: str) -> bool:
    return bool(_ABSTAINS.search(_lower(draft)))


def looked_up_this_turn(state: dict) -> bool:
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    turn_id = state.get("turn_id")
    return any(event.get("turn_id") == turn_id and event.get("name") in LOOKUP_TOOLS
               for event in tool_events(state))
