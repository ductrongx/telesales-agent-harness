"""How to address this customer, decided from data instead of guessed by the model.

The model was told "gọi anh/chị theo cách khách tự xưng" and, having no field to read, wrote
"Anh/chị" in a third of its replies. The address form is a fact: the CRM record carries an
``honorific`` once identity resolves, and before that the customer's own self-reference
("chị muốn...", "cho anh hỏi...") says it. This module reads both, and a deterministic
post-pass rewrites the generic forms the model still produces.

It also owns the customer-facing wording of internal limits: no reply may tell a customer
about "hệ thống", "nội bộ" or "định danh"; those are the host's words, not the shop's.
"""
from __future__ import annotations

import re
from collections import Counter

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.working import normalise

HONORIFICS = ("anh", "chị", "cô", "chú", "bác", "em")
_FOLDED = {normalise(h): h for h in HONORIFICS}
_SELF_REFERENCE = re.compile(
    r"(?:^|[\s,.!?])(anh|chi|co|chu|bac)\s+(?:muon|hoi|can|o|dang|vua|lay|dat|mua|thay|doc|"
    r"nghe|tinh|de|thi|da|chua|cung|khong|ko|van|se|goi|nhan|xem|ok|chot|len|duoc)\b"
    r"|\bcho (anh|chi|co|chu|bac)\b|\b(anh|chi|co|chu|bac) (?:nhe|nha|nhe em|voi)\b"
    r"|\bcua (anh|chi|co|chu|bac)\b|\b(?:vo|chong|con|nha) (anh|chi|co|chu|bac)\b")


_DIRECT_SELF = re.compile(
    r"^(?:(?:da|vang|em oi|cam on em)[\s,.!?]+)*(anh|chi|co|chu|bac)\s+"
    r"(?:(?:chi|dang|se|vua|da|tu)\s+)*(?:hoi|muon|lay|mua|can|khong can|tham khao|goi lai|nhan lai)\b"
)


def explicit_self_reference(text: str) -> str | None:
    """The speaker's own title in a first-person sentence."""
    match = _DIRECT_SELF.match(normalise(text).lstrip())
    return _FOLDED[match.group(1)] if match else None


def _direct_honorific(state: dict) -> str | None:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            title = explicit_self_reference(message.content)
            if title:
                return title
    return None


def crm_honorific(state: dict) -> str | None:
    identity = state.get("identity") or {}
    if identity.get("status") != "resolved":
        return None
    for match in identity.get("matches") or []:
        if match.get("customer_ref") == identity.get("customer_ref"):
            value = (match.get("customer_data") or {}).get("honorific")
            folded = normalise(value) if isinstance(value, str) else ""
            if folded in _FOLDED:
                return _FOLDED[folded]
    return None


def self_reference(state: dict) -> str | None:
    """The address form the customer uses for themself in this call, if consistent."""
    counts: Counter = Counter()
    for message in state.get("messages") or []:
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            for match in _SELF_REFERENCE.finditer(normalise(message.content)):
                word = next(group for group in match.groups() if group)
                counts[word] += 1
    if not counts:
        return None
    (word, top), *rest = counts.most_common()
    if rest and rest[0][1] == top:
        return None
    return _FOLDED.get(word)


def customer_honorific(state: dict) -> str | None:
    return _direct_honorific(state) or crm_honorific(state) or self_reference(state)


def persona_projection(state: dict) -> dict:
    direct = _direct_honorific(state)
    crm = crm_honorific(state)
    honorific = direct or crm or self_reference(state)
    source = "crm" if not direct and crm else ("self_reference" if honorific else "unknown")
    default_address = "mình" if state.get("channel") == "hotline" else "anh/chị"
    projection = {"agent_self": "em", "address_customer_as": honorific or default_address,
                  "source": source}
    if honorific is None:
        projection["note"] = ("Chưa biết xưng hô: tránh dùng 'anh/chị' dạng gạch chéo; "
                              "dùng câu không cần đại từ hoặc 'mình'.")
    return projection


_GENERIC = re.compile(r"\b(anh\s*/\s*chị|anh\s+chị|quý khách|bạn)\b", re.IGNORECASE)
_SELF = re.compile(r"\btôi\b", re.IGNORECASE)


def _cased(word: str, like: str) -> str:
    return word[:1].upper() + word[1:] if like[:1].isupper() else word


def apply_persona(reply: str, state: dict) -> str:
    """Replace generic address forms with the known one; agent always says "em"."""
    if not isinstance(reply, str) or not reply:
        return reply
    honorific = customer_honorific(state)
    text = _SELF.sub(lambda m: _cased("em", m.group(0)), reply)
    if honorific:
        text = _GENERIC.sub(lambda m: _cased(honorific, m.group(0)), text)
    elif state.get("channel") == "hotline":
        text = re.sub(r"\banh(?:\s*/\s*|\s+)chị\b", lambda m: _cased("mình", m.group(0)), text, flags=re.IGNORECASE)
    else:
        text = re.sub(r"\b([Aa])nh\s*/\s*chị\b", lambda m: m.group(1) + "nh chị", text)
    return text


# -- internal limits, in the shop's words ------------------------------------------

#: Rejection/limit codes the host can hit, rendered as something a shop assistant says.
CUSTOMER_WORDING = {
    "trusted_identity_required": (
        "{H} cho em xin số điện thoại đặt hàng để em kiểm tra và hỗ trợ {h} tiếp nhé."),
    "order_not_owned": "{H} cho em xin mã đơn hoặc số điện thoại đặt đơn để em kiểm tra giúp {h} nhé.",
    "quote_required": "Em kiểm tra lại giá hôm nay cho {h} trước khi lên đơn nhé.",
    "customer_confirmation_required": "{H} xác nhận giúp em là mình lên đơn với giá này nhé?",
    "out_of_stock": "Mẫu này hiện đang tạm hết hàng, em báo {h} ngày có hàng lại nhé.",
    "not_completed": "Dạ yêu cầu này em chưa hoàn tất ngay được, em kiểm tra lại và báo {h} sớm nhất ạ.",
}

_INTERNAL = re.compile(
    r"[^.!?\n]*(?:hệ thống(?!\s+(?:cửa hàng|chi nhánh|siêu thị|lọc|điều khiển|an toàn|khóa|làm mát))|"
    r"lỗi kỹ thuật(?!\s*(?:do|từ|của)\s*(?:nhà\s*sản\s*xuất|nsx|hãng|sản\s*phẩm|thiết\s*bị|máy)\b)|"
    r"thông tin nội bộ|"
    r"theo (?:dữ liệu|thông tin) nội bộ|định danh|xác thực danh tính|chưa xác minh được (?:thông tin|danh tính)|"
    r"báo giá chi tiết từng máy|quy trình nội bộ|công cụ|tool|token|CRM|host)[^.!?\n]*[.!?]?", re.IGNORECASE)

_PRODUCT_DEFECT_CONTEXT = re.compile(
    r"\b(?:bảo hành|nhà sản xuất|nsx|motor|bo mạch|cảm biến|hao mòn|phụ kiện|linh kiện)\b",
    re.IGNORECASE,
)
_SYSTEM_ERROR_CONTEXT = re.compile(
    r"\b(?:hệ thống|kết nối|máy chủ|nội bộ|tạm thời|trục trặc|ứng dụng|phần mềm|công cụ|tool|crm|host)\b",
    re.IGNORECASE,
)


#: A bracketed span that is not a PII token: ``[[PHONE_1]]`` is restored for the customer
#: later and must survive; ``[handoff-transfer reason: ...]`` or ``[CL-04]`` is not speech.
_BRACKET_NOTE = re.compile(r"(?<!\[)\[(?!\[)[^\[\]]*\](?!\])")
#: English instruction words the host writes to the model, never to a customer.
_NOTE_WORDS = re.compile(
    r"(?<!\w)(?:reason:|handoff|escalation|customer_phone|customer_name|do not(?!\w)|"
    r"identity resolved|brief(?!\w))", re.IGNORECASE)


def _is_host_label(sentence: str) -> bool:
    """An all-capitals label such as "CHUYỂN NHÂN VIÊN." or "CHUYỂN NHÂN VIÊN: BẮT BUỘC ..."."""
    head = sentence.split(":", 1)[0] if ":" in sentence[:60] else sentence
    letters = [c for c in head if c.isalpha()]
    return len(letters) >= 6 and head.isupper()


#: A tool call written into the text instead of made: the provider's own call syntax
#: (DeepSeek's ``<｜DSML｜invoke ...>``, ``<tool_call>``, ``<function_calls>``) as a tag.
TOOL_MARKUP = re.compile(
    r"<\s*/?\s*(?:[｜|]+\s*DSML\s*[｜|]+[^>]*|tool_calls?\b[^>]*|function_calls?\b[^>]*|"
    r"invoke\b[^>]*|parameter\b[^>]*)>", re.IGNORECASE)
#: The whole written call, opening tag to closing tag, with what sits between.
TOOL_MARKUP_BLOCK = re.compile(
    r"<\s*[｜|]+\s*DSML\s*[｜|]+\s*(?:function_)?calls?\s*>.*?"
    r"<\s*/\s*[｜|]+\s*DSML\s*[｜|]+\s*(?:function_)?calls?\s*>"
    r"|<\s*(tool_calls?|function_calls?)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL)


def strip_internal_notes(reply: str) -> str:
    """Remove host notes the model copied into its answer.

    The turn notes the host sends the model ("CHUYỂN NHÂN VIÊN: BẮT BUỘC ...") are
    instructions; one call read such a note out to the customer, bracketed English and all.
    Sentences that are an all-capitals label, contain an instruction keyword, or sit in
    square brackets are dropped; ordinary sentences, and PII tokens, are untouched.
    """
    if not isinstance(reply, str):
        return reply
    text = _BRACKET_NOTE.sub(" ", TOOL_MARKUP_BLOCK.sub(" ", reply))
    text = TOOL_MARKUP.sub(" ", text)
    kept, changed = [], text != reply
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        if not sentence.strip():
            continue
        if _is_host_label(sentence) or _NOTE_WORDS.search(sentence):
            changed = True
            continue
        kept.append(sentence)
    return " ".join(kept) if changed else reply


_STAFF = r"(?:nhân viên|chuyên viên|bộ phận|quản lý|dược sĩ|tư vấn viên)"
#: "đã gửi yêu cầu cho nhân viên", "yêu cầu đã được chuyển", "nhân viên sẽ xác minh/liên hệ".
_TRANSFER_CLAIM = re.compile(
    r"(?:đã (?:được )?(?:gửi|chuyển|ghi nhận)[^.!?]{0,60}?" + _STAFF + r"|"
    + _STAFF + r" (?:sẽ|đang) (?:xác minh|kiểm tra|liên hệ|gọi|phản hồi|hỗ trợ))")


def strip_unsent_transfer_claim(reply: str, state: dict) -> str:
    """Drop "em đã gửi yêu cầu cho nhân viên" when the transfer was refused.

    Only when every transfer attempt in the conversation failed, so a sentence about an
    earlier call's transfer, or one that went through, is never touched. Sentences that say
    it was *not* sent ("chưa", "không") stay.
    """
    from ecommerce_callcenter_agent.agent.handoff_rules import handoff_failed

    if not isinstance(reply, str) or not handoff_failed(state):
        return reply
    sentences = re.split(r"(?<=[.!?])\s+", reply.strip())
    kept = [sentence for sentence in sentences
            if not _TRANSFER_CLAIM.search(sentence.lower())
            or re.search(r"(?<!\w)(?:chưa|không)(?!\w)", sentence.lower())]
    if len(kept) == len(sentences):
        return reply
    if kept:
        return " ".join(kept)
    honorific = customer_honorific(state) or "mình"
    return f"Dạ em chưa chuyển được yêu cầu này cho nhân viên lúc này, em xin lỗi {honorific} ạ."


def customer_wording(code: str, state: dict) -> str | None:
    template = CUSTOMER_WORDING.get(code)
    if template is None:
        return None
    honorific = customer_honorific(state) or "mình"
    return template.format(h=honorific, H=honorific[:1].upper() + honorific[1:])


def _is_internal_leak(sentence: str) -> bool:
    if not _INTERNAL.search(sentence):
        return False
    # Warranty policy phrases ("lỗi kỹ thuật", e.g. BH-02) describe hardware defects, not host outages.
    without_defect = re.sub(r"\blỗi kỹ thuật\b", "", sentence, flags=re.IGNORECASE)
    if (not _INTERNAL.search(without_defect)
            and _PRODUCT_DEFECT_CONTEXT.search(sentence)
            and not _SYSTEM_ERROR_CONTEXT.search(sentence)):
        return False
    return True


def scrub_internal(reply: str, state: dict) -> str:
    """Replace sentences that expose internal limits with the shop-language equivalent."""
    if not isinstance(reply, str) or not _INTERNAL.search(reply):
        return reply
    if (state.get("identity") or {}).get("status") != "resolved":
        replacement = customer_wording("trusted_identity_required", state)
    else:
        replacement = customer_wording("not_completed", state)
    parts = []
    used = False
    for sentence in re.split(r"(?<=[.!?])\s+", reply):
        if _is_internal_leak(sentence):
            if replacement and not used:
                parts.append(replacement)
                used = True
            continue
        parts.append(sentence)
    text = " ".join(part for part in parts if part.strip())
    return text or (replacement or reply)


def closing_line(state: dict) -> str:
    honorific = customer_honorific(state) or "mình"
    return f"Dạ, em cảm ơn {honorific} đã liên hệ, cần gì {honorific} cứ nhắn em nhé."


def acknowledgement_line(state: dict) -> str:
    honorific = customer_honorific(state) or "mình"
    return f"Dạ vâng ạ, {honorific} cần em hỗ trợ thêm gì cứ nói em nhé."


def checking_line(state: dict) -> str:
    honorific = customer_honorific(state) or "mình"
    return f"Dạ em kiểm tra lại chính xác thông tin này rồi báo {honorific} ngay ạ."
