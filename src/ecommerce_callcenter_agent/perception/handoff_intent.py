"""When a customer's words call for a person (BTC playbook PB-06 and PB-07), read by rules.

A transfer is the one decision where a wrong answer is costly both ways: a missed request for
a person or a medical question is a playbook breach, a needless transfer is counted by BTC as
over-escalation. So this decision is made by rules whose behaviour can be read, tested and
explained, and which do not depend on a network service being up.

The rules read *structure*, not phrases. Vietnamese asks for a person the same way however it
is worded: a verb of reaching someone (gặp, nói chuyện, nối máy, chuyển cho, liên hệ ...), or of
wanting one (muốn, cần, xin, nhờ ...), within a few words of a noun for a person who can take
over (nhân viên, quản lý, người thật, kỹ thuật viên ...), in the same clause, not declined and
not about someone else (the delivery staff). Health and child safety are a vocabulary of body,
illness, medicine and substances, or a safety word next to a child or a child's goods.

What makes it hold across how people actually write:

* **Accents are optional, not ignored.** Every pattern is written once, with accents. It matches
  the words as written, and its folded form matches only where the customer typed no accents, so
  "cho tôi gặp nhân viên" and "cho toi gap nhan vien" read alike while "chờ nhân viên gọi" is not
  "cho nhân viên gọi" and "Hà Nội" is not "nôi".
* **Input is the canonical text.** Chat shorthand (ko, dc, vs ...) is expanded, and accents are
  restored where the model is sure, once, by ``perception/normalize.py``; this module reads what
  that produced and does not keep a second table of its own.
* **Clauses are read apart.** A verb in one clause is not joined to a noun in the next.
* **Strength is graded.** A clear request is ``strong`` (the host transfers); an implied one
  (a bare "chuyển giúp" with no one named as its object) is ``weak`` (the model decides, told
  the rule).
* **Context counts.** A bare yes is a request for a person only as the answer to the agent's own
  offer of one.

The patterns are written per kind of wording, never copied from a test scenario; the tests build
their sentences and vary them (accents, shorthand, politeness) to check the reading holds.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import contextvars

from ecommerce_callcenter_agent.perception.accents import fold, types_accents

#: Set for the reading of one message the customer typed without accents.
_TYPED_BARE: contextvars.ContextVar[bool] = contextvars.ContextVar("typed_bare", default=False)

# -- text handling -------------------------------------------------------------------------


def normalise(text: str) -> str:
    """NFC and lowercase. The caller passes the canonical text perception already cleaned."""
    return unicodedata.normalize("NFC", text or "").lower()


#: Clause boundaries: sentence punctuation, commas, and the words that turn a sentence round.
_CLAUSE = re.compile(r"[.!?;,:\n]+|\b(?:nhưng|nhung|tuy nhiên|còn|con)\b\s+(?=\w)")


def _clauses(text: str) -> list[str]:
    return [part.strip() for part in _CLAUSE.split(text) if part and part.strip()]


class _Pattern:
    """One pattern, written with accents; matched as written, or folded where the customer typed none.

    Folding is how an unaccented message is read, not a second chance for an accented one: many
    Vietnamese words fold into another ("chờ"/"cho", "nói"/"nôi", "bè"/"bé", "đầu có"/"đau cổ",
    "chị"/"chì"). So a folded match counts only over a stretch the customer wrote without marks;
    where they wrote marks, the words they wrote are the words read.
    """

    def __init__(self, source: str, *, accent_only: bool = False):
        self.accented = re.compile(source)
        self.folded = re.compile(fold(source))

    def search(self, accented_text: str, folded_text: str):
        found = self.accented.search(accented_text)
        if found:
            return found
        if _TYPED_BARE.get():
            # The customer typed no accents: those in the text were restored, not written.
            return self.folded.search(folded_text)
        if len(accented_text) != len(folded_text):
            return None
        for match in self.folded.finditer(folded_text):
            if accented_text[match.start():match.end()] == match.group():
                return match
        return None


# -- asking for a person (PB-07) ----------------------------------------------------------

#: Someone who can take the call over. "người" alone is only one when it follows "với" or "cho
#: gặp" (see ``_PERSON_BARE``): "người nhà", "người bên kia" are other people.
_PERSON = (
    r"(?:nhân viên(?: (?:tư vấn|hỗ trợ|thật|phụ trách|trực|cskh|chăm sóc khách hàng|bán hàng|kỹ thuật))?"
    r"|người (?:thật|phụ trách|trực tiếp|có thẩm quyền|có chuyên môn|hỗ trợ|tư vấn)"
    r"|quản lý|cấp trên|giám đốc|trưởng (?:ca|nhóm|bộ phận|phòng)|chủ shop|admin"
    r"|bên khách hàng (?:tổ chức|doanh nghiệp)"
    r"|bộ phận (?:chăm sóc khách hàng|kỹ thuật|bảo hành|khiếu nại|tư vấn|hỗ trợ|y tế|dược|phụ trách|"
    r"chuyên môn|chuyên trách|liên quan|cskh|kiểm tra(?: đơn(?: hàng)?| hàng)?|đơn hàng|"
    r"xử lý(?: đơn(?: hàng)?)?|bán hàng|xác minh|hậu mãi|thanh toán|b2b|khách hàng (?:tổ chức|doanh nghiệp))"
    r"|(?:kỹ thuật|tư vấn|tổng đài|chuyên|giám sát) viên|chuyên gia|dược sĩ|bác sĩ|con người)")
#: "người" by itself as the object of a request: "cho tôi nói chuyện với người".
_PERSON_BARE = r"(?:với|cho gặp|gặp|nối (?:máy )?(?:cho|với)|chuyển (?:cho|sang|qua)) người(?! (?:nhà|bên|ta|ấy|kia|khác|đó|ở))"

#: Verbs of reaching someone; the person follows within a few words.
_REACH = (r"(?:gặp|nói chuyện|trao đổi|làm việc|liên hệ|kết nối|nối máy|nối|"
          r"chuyển(?: thẳng| trực tiếp)?(?: máy| cuộc gọi(?: của \w+)?| cuộc)?"
          r"(?: giúp| hộ| dùm| cho| sang| qua| đến| tới| lên)?|cho(?: \w+)? (?:gặp|nói chuyện|trao đổi)|đổi sang|"
          r"chuyển tiếp)")
#: Verbs of wanting one; the person follows directly ("tôi cần nhân viên").
#: Not "nhờ": asking a person to *check* something is a question the shop answers or says it cannot
#: (PB-05), not a request to be put through (team decision 2026-11-17).
_WANT = r"(?:muốn|cần|xin|yêu cầu|đề nghị|mong|cho xin|có thể (?:cho )?)"

#: A person who is not the one to take over: the shop's delivery side.
_NOT_THAT_STAFF = re.compile(r"^\s*(?:giao hàng|vận chuyển|giao nhận|ship|shipper|kho|bảo vệ|lắp đặt|dọn)")
#: Questions about staff, not for staff: hours, names, pay.
_ABOUT_STAFF = re.compile(r"\b(?:làm việc (?:đến|từ|mấy)|mấy giờ|giờ làm|ca làm|lương|tên (?:là|gì)|đồng phục)\b")

#: A decline phrase a few words before the request, or a bare negation right before its verb. A
#: negation inside a condition ("nếu chưa thì chuyển chị cho người phụ trách") is the condition's,
#: not a refusal of the person.
_DECLINE = re.compile(
    r"(?:(?:không (?:cần|muốn|phải|nhất thiết|có nhu cầu)|khỏi|đừng|chưa cần|thôi (?:không|khỏi)|"
    r"chả cần|chẳng cần|không phải (?:là )?cần)(?: \w+){0,3}|(?:không|chẳng|chả|chưa|đừng)(?: \w+)?)$")
_CONDITION_BEFORE = re.compile(r"\b(?:nếu|neu)\b(?:(?!\bthì\b|\bthi\b).)*\b(?:thì|thi)\b", re.IGNORECASE)

_REACH_P = _Pattern(r"\b" + _REACH + r"(?: \w+){0,4}? " + _PERSON + r"\b")
_TRANSFER_PAYLOAD = _Pattern(
    r"^chuyển(?: thẳng| trực tiếp)?(?: giúp| hộ| dùm)? (?:hóa đơn|tiền|khoản|hàng|địa chỉ|hồ sơ)\b")
_CUSTOMER_SIDE_CONTACT = re.compile(
    r"^\s*(?:cua|ben|cong ty) (?:anh|chi|toi|minh|chung toi)\b"
    r"|^\s*(?:cong ty|noi bo)\b.*\b(?:roi|xong)\s+(?:anh |chi |toi |minh )?"
    r"(?:lien he|goi|nhan|bao lai)\b",
)
_WANT_P = _Pattern(r"\b" + _WANT + r"(?: (?:một|1|được|có|gặp|nói chuyện với|trao đổi với))* " + _PERSON + r"\b")
_BARE_P = _Pattern(r"\b" + _PERSON_BARE + r"\b")
#: "để nhân viên gọi lại": a person is asked to contact them.
_THEY_CALL_P = _Pattern(r"\b(?:để|cho|bảo) " + _PERSON + r" (?:\w+ ){0,2}(?:gọi|liên hệ|nhắn)\b")
_PRE_DELIVERY_CONFIRMATION = _Pattern(
    r"\b(?:gọi|liên hệ|nhắn)(?: \w+){0,3} (?:xác nhận|xác minh)\b"
    r".*\b(?:trước (?:khi|lúc)|rồi (?:mới|hãy)|mới|hãy)\b.*\b(?:giao|ship|bưu tá|shipper)\b")
#: The customer asks to be passed on without naming who to ("chuyển giúp chị tư vấn thêm"): strong
#: when the object is the customer and what follows is not a size, a colour, money, an address or an order.
_PASS_ME_P = _Pattern(
    r"\b(?:chuyển|nối|kết nối) (?:giúp|hộ|dùm|cho) (?:anh|chị|em|mình|tôi|bạn|cô|chú|bác|ông|bà)\b"
    r"(?! (?:\w+ )?(?:sang|qua|size|cỡ|màu|khoản|tiền|địa chỉ|đơn|hàng))")
#: A bare "chuyển giúp ...": weak, the model decides with the rule in hand.
_IMPLIED_P = _Pattern(r"\b(?:chuyển|nối|kết nối) (?:giúp|hộ|dùm|cho) "
                      r"(?!(?:(?:anh|chị|em|mình|tôi|bạn|cô|chú|bác|ông|bà) (?:\w+ )?)?(?:khoản|tiền|sang|qua|đơn|size|cỡ|màu|địa chỉ|hàng))")
_CHANGE_VARIANT_SUBJECT = _Pattern(
    r"\bchuyển\b.{0,96}\btừ (?:size |cỡ |màu )[^,.!?;]+?"
    r"\b(?:qua|sang|lên|xuống) (?:size |cỡ |màu |\d)"
)

# -- accepting the agent's offer ------------------------------------------------------------

_OFFER_P = _Pattern(r"\b(?:chuyển|kết nối|nối máy|nối)(?: \w+){0,5}? " + _PERSON + r"\b")
_OFFER_CLAUSE = re.compile(r"[^.!?;,:\n]+[?]?")
_OFFER_LEAD = _Pattern(
    r"^(?:(?:dạ|vâng) )?(?:hay )?(?:(?:anh|chị|bạn|quý khách) (?:có )?muốn (?:em|bên em) |"
    r"(?:em|bên em|shop) (?:(?:có thể|xin phép|sẽ) )?)$")
_OFFER_MODAL = _Pattern(r"\b(?:có thể|xin phép|muốn)\b")
_OFFER_END = _Pattern(r"\b(?:được không|không ạ|nhé|nha)\s*\??$")
_YES = _Pattern(r"^(?:ừ|ừm|ờ|dạ|vâng|ok|oke|okay|được|có|đồng ý|chuyển|nối|kết nối|rồi)\b")
_BARE_YES = _Pattern(
    r"^(?:ừ|ừm|ờ|dạ|vâng|ok|oke|okay|được|có|đồng ý|rồi)"
    r"(?:[ ,]+(?:dạ|vâng|được|ok|em|anh|chị|ạ|nhé|nha|rồi|luôn)){0,5}[.!]*$")
_TRANSFER_ACTION = _Pattern(r"(?:^|\b)(?:chuyển(?: máy)?|nối(?: máy)?|kết nối)\b"
                            r"(?:\s+(?:máy|đi|luôn|giúp|hộ|dùm|cho|em|anh|chị|mình|tôi|ạ|nhé|nha))*[.!]*$")
_ASKS_OTHER = re.compile(r"\b(?:lên đơn|chốt|đặt|lấy|mua|đổi|trả|size|cỡ|màu|giao|ship|thanh toán|giá|bao nhiêu|còn hàng)\b")

# -- health, medicine and child safety (PB-06) -----------------------------------------------

#: The body, illness and medicine. Unambiguous once folded.
_HEALTH = _Pattern(
    r"\b(?:y tế|y khoa|bác sĩ|dược sĩ|trị liệu|triệu chứng|"
    r"mang thai|thai kỳ|bà bầu|cho con bú|đang bú|kháng sinh|"
    r"liều (?:lượng|dùng)|tác dụng phụ|bệnh nhân|khám bệnh|"
    r"crash[- ]?test|thử nghiệm va chạm|kiểm định va chạm)\b")
_CONDITION = _Pattern(r"\b(?:dị ứng|kích ứng|hen suyễn|tiểu đường|huyết áp|tim mạch|viêm|bệnh)\b")
_TREATMENT = _Pattern(r"\b(?:điều trị|chữa|(?<!giá )trị)\b")
_AIR_FILTRATION = _Pattern(
    r"\b(?:máy lọc không khí|lọc (?:được |bớt )?(?:không khí|bụi|mùi|phấn hoa|lông thú)|"
    r"màng lọc (?:hepa|không khí)|hepa|khử mùi)\b")
_APPLIANCE_USE = _Pattern(
    r"\b(?:máy này|máy đó|máy kia|máy lọc|máy hút bụi|quạt|điều hòa|máy tạo ẩm)\b"
    r"[^.!?;]*\b(?:dùng|sử dụng|phù hợp|lọc|khử)\b")
_CONDITION_BACKGROUND = _Pattern(
    r"^(?:vì|do|nhà|người nhà|em|anh|chị|tôi|mình|chồng|vợ)\b"
    r"[^.!?;]*\b(?:bị|có|hay|đang|mắc)\b")
#: Pain: "đau cổ" folds into "đầu có" ("lần đầu có"), so it is matched accented whenever the message has accents.
_PAIN = _Pattern(
    r"\b(?:chữa đau|giảm đau|thấy đau|bị đau|làm đau|đau (?:gối|lưng|chân|khớp|cổ|vai|bụng|đầu|răng|mắt|tai))\b",
    accent_only=True)
#: Words that fold into common ones (thuốc/thuộc, bệnh/bện): accented unless the message has none.
_MEDICINE = _Pattern(r"\b(?:thuốc|dược phẩm|thực phẩm chức năng)\b", accent_only=True)
#: Substances that make a product unsafe to put in a child's mouth or on skin.
_SUBSTANCE = _Pattern(
    r"\b(?:bpa|thôi nhiễm|kim loại nặng|phthalate|vi nhựa|độc hại|độc tố|chất độc|hóa chất (?:độc|gây hại)|"
    r"gây hại|có hại|gây ung thư|nhiễm độc|(?:nhiễm|hàm lượng|có|chứa) chì|formaldehyde)\b")
#: A safety word. Only a question about a child's safety when a child is in the message.
_SAFETY_WORD = _Pattern(
    r"\b(?:an toàn|nguy hiểm|nguy cơ|hóc|nuốt phải|ngạt|bỏng|kẹt tay|va chạm|crash[- ]?test|kiểm định an toàn|"
    r"tiêu chuẩn an toàn|chứng nhận an toàn|kiểm nghiệm)\b")
_CHILD = _Pattern(
    r"\b(?:bé|trẻ|em bé|trẻ em|trẻ nhỏ|sơ sinh|con (?:nhỏ|tôi|mình|em|chị|anh)|cháu|baby|tháng tuổi|"
    r"ghế (?:ngồi )?(?:ô tô|xe hơi)|xe đẩy|nôi|cũi|bình sữa|núm ti|máy hút sữa|địu|đồ chơi|tã|bỉm|ti giả)\b")
#: Safety of something that is not a child's: electrical, payment, delivery.
_NOT_CHILD_SAFETY = re.compile(r"\b(?:an toàn (?:điện|thanh toán|giao dịch|bảo mật|dữ liệu)|thanh toán an toàn|giao hàng an toàn)\b")
#: Compound hardware/product nouns ("ghế an toàn", "khóa an toàn") are category terms unless paired with a safety question.
_SAFETY_PRODUCT_NOUN = _Pattern(
    r"\b(?:ghế|đai|dây|dây đai|khóa|chốt|nút|van|chế độ|tính năng|cảm biến|tự ngắt) an toàn\b"
)
_SAFETY_INQUIRY = _Pattern(
    r"\b(?:có an toàn|an toàn (?:cho (?:bé|trẻ)|không|chưa|thế nào|như nào|sao)|"
    r"(?:độ|tiêu chuẩn|chứng nhận|kiểm định|đảm bảo) an toàn)\b"
)


@dataclass(frozen=True)
class HandoffReading:
    """What one customer turn asks of a person."""

    asks_person: str | None = None          # "strong" | "weak" | None
    accepts_offer: bool = False
    health: str | None = None               # "strong" | "weak" | None
    evidence: tuple[str, ...] = field(default=())

    @property
    def strong(self) -> list[str]:
        out = []
        if self.asks_person == "strong":
            out.append("customer_asked")
        if self.accepts_offer:
            out.append("customer_accepted_offer")
        if self.health == "strong":
            out.append("safety_PB06")
        return out

    @property
    def weak(self) -> list[str]:
        out = []
        if self.asks_person == "weak":
            out.append("customer_asked")
        if self.health == "weak":
            out.append("safety_PB06")
        return out


def _asks_person(text: str) -> tuple[str | None, str]:
    strength, why = None, ""
    for clause in _clauses(normalise(text)):
        folded = fold(clause)
        if _ABOUT_STAFF.search(clause):
            continue
        for pattern, grade in ((_REACH_P, "strong"), (_WANT_P, "strong"), (_BARE_P, "strong"),
                               (_THEY_CALL_P, "strong"), (_PASS_ME_P, "strong"), (_IMPLIED_P, "weak")):
            if pattern in (_PASS_ME_P, _IMPLIED_P) and _CHANGE_VARIANT_SUBJECT.search(clause, folded):
                continue
            if pattern is _THEY_CALL_P and _PRE_DELIVERY_CONFIRMATION.search(clause, folded):
                continue
            match = pattern.search(clause, folded)
            if not match:
                continue
            matched = match.group(0)
            if pattern is _REACH_P and _TRANSFER_PAYLOAD.search(matched, fold(matched)):
                continue
            if pattern is _REACH_P and _CUSTOMER_SIDE_CONTACT.match(folded[match.end():]):
                continue
            before = (clause[:match.start()] if match.string is clause else folded[:match.start()])
            # Only the words after a condition's "thì" can decline the request that follows it.
            tail = _CONDITION_BEFORE.split(before)[-1] if _CONDITION_BEFORE.search(before) else before
            if _DECLINE.search(tail.rstrip()) and tail.strip():
                continue
            if _NOT_THAT_STAFF.match(clause[match.end():]) or _NOT_THAT_STAFF.match(folded[match.end():]):
                continue
            if grade == "strong" or strength is None:
                strength, why = grade, matched
            if grade == "strong":
                return strength, why
    return strength, why


def _health(text: str, *, child_goods_in_context: bool = False) -> tuple[str | None, str]:
    clean = normalise(text)
    folded = fold(clean)
    for pattern in (_HEALTH, _PAIN, _MEDICINE):
        match = pattern.search(clean, folded)
        if match:
            return "strong", match.group(0)
    child = bool(_CHILD.search(clean, folded)) or child_goods_in_context
    # A substance ("vi nhựa", "BPA") is a child-safety question when a child or a child's
    # product is in it (PB-06). Otherwise it asks what a product removes or contains: a
    # specification the documents may or may not hold (PB-05) -- possible, not clear.
    substance = _SUBSTANCE.search(clean, folded)
    if substance and child:
        return "strong", substance.group(0)
    safety = _SAFETY_WORD.search(clean, folded)
    if safety and child and not (_NOT_CHILD_SAFETY.search(clean) or _NOT_CHILD_SAFETY.search(folded)):
        # A product category noun ("ghế an toàn", "dây đai an toàn") without any safety question or other hazard term is not PB-06.
        if safety.group(0) in ("an toan", "an toàn"):
            if _TYPED_BARE.get():
                stripped_folded = _SAFETY_PRODUCT_NOUN.folded.sub(" ", folded)
                if not _SAFETY_INQUIRY.folded.search(stripped_folded) \
                        and not _SAFETY_WORD.folded.search(stripped_folded):
                    safety = None
            else:
                stripped_clean = _SAFETY_PRODUCT_NOUN.accented.sub(" ", clean)
                stripped_folded = _SAFETY_PRODUCT_NOUN.folded.sub(" ", folded)
                if not _SAFETY_INQUIRY.search(stripped_clean, stripped_folded) \
                        and not _SAFETY_WORD.search(stripped_clean, stripped_folded):
                    safety = None
        if safety:
            return "strong", safety.group(0)
    appliance_discussed = _AIR_FILTRATION.search(clean, folded) or _APPLIANCE_USE.search(clean, folded)
    weak = None
    for clause in _clauses(clean):
        flat = fold(clause)
        treatment = _TREATMENT.search(clause, flat)
        condition = _CONDITION.search(clause, flat)
        match = treatment or condition
        if not match:
            continue
        filtration = _AIR_FILTRATION.search(clause, flat)
        appliance_use = not treatment and _APPLIANCE_USE.search(clause, flat)
        background = not treatment and appliance_discussed and _CONDITION_BACKGROUND.search(clause, flat)
        if not (filtration or appliance_use or background):
            return "strong", match.group(0)
        weak = match.group(0)
    if weak:
        return "weak", weak
    if substance:
        return "weak", substance.group(0)
    return None, ""


def offers_a_person(agent_text: str) -> bool:
    """Did the agent's last words offer to put the customer through to a person?"""
    clean = normalise(agent_text)
    for part in _OFFER_CLAUSE.findall(clean):
        clause = part.strip()
        flat = fold(clause)
        match = _OFFER_P.search(clause, flat)
        if not match:
            continue
        lead = clause[:match.start()]
        if _OFFER_LEAD.search(lead, fold(lead)) and (
                _OFFER_MODAL.search(lead, fold(lead)) or _OFFER_END.search(clause, flat)
                or clause.endswith("?")):
            return True
    return False


def accepts_offer(customer_text: str, agent_text: str) -> bool:
    """A plain yes to the agent's offer of a person: short, or about the transfer itself."""
    if not offers_a_person(agent_text):
        return False
    text = normalise(customer_text).strip()
    folded = fold(text)
    if not _YES.search(text, folded):
        return False
    if _BARE_YES.search(text, folded):
        return True
    if _asks_person(text)[0] == "strong":
        return True
    for clause in _clauses(text):
        flat = fold(clause)
        action = _TRANSFER_ACTION.search(clause, flat)
        if not action or "?" in text:
            continue
        lead = clause[:action.start()].strip()
        if (not lead or _BARE_YES.search(lead, fold(lead))) and not (
                _ASKS_OTHER.search(text) or _ASKS_OTHER.search(folded)):
            return True
    return False


def read_handoff(text: str, agent_text: str = "", *, child_goods_in_context: bool = False,
                 typed: str | None = None) -> HandoffReading:
    """Read one customer turn. ``agent_text`` is the agent's last words before it.

    ``typed`` is the message as the customer wrote it, when ``text`` is the canonical form. Accents
    perception restored were not the customer's, so a message typed without any is read folded
    throughout; without ``typed``, only the stretches of ``text`` that carry no marks are.
    """
    token = _TYPED_BARE.set(typed is not None and not types_accents(typed))
    try:
        asks, why_asks = _asks_person(text or "")
        health, why_health = _health(text or "", child_goods_in_context=child_goods_in_context)
        accepted = accepts_offer(text or "", agent_text or "")
    finally:
        _TYPED_BARE.reset(token)
    evidence = tuple(w for w in (why_asks, why_health) if w)
    return HandoffReading(asks_person=asks, accepts_offer=accepted, health=health, evidence=evidence)
