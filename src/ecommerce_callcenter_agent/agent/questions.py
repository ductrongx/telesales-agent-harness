"""What the customer asked this turn, and whether the reply answered each part.

A customer turn often asks several things at once ("giá bao nhiêu, còn hàng không, bảo hành bao
lâu?"). The model tends to answer the first one or two and move on to selling, so the part it
dropped is never answered, and a part the documents do not cover is never told "hiện em chưa có
thông tin" either. Both are the same failure: a question left unaccounted for.

This module makes the accounting the host's. A turn is split into its asked parts (a clause with
a question mark, a question word, or a request to check/tell); each part is reduced to the shop
words it is about (bảo hành, phí ship, COD, tồn kho, ...), from a closed vocabulary of what a shop
can be asked, never from a test. A reply answers a part when it talks about that part's subject,
or says it has no information. A part that the reply does not touch is reported, and the agent
node asks the model, once, to complete the reply.
"""
from __future__ import annotations

import re

from ecommerce_callcenter_agent.perception.accents import fold

#: What a shop can be asked about, as folded words, by subject. A part of the customer's turn is
#: about every subject one of whose words it contains; the reply covers it with any word of it.
SUBJECTS: dict[str, tuple[str, ...]] = {
    "gia": ("gia", "bao nhieu tien", "tong", "thanh toan", "tra bao nhieu", "chi phi"),
    "khuyen_mai": ("khuyen mai", "uu dai", "giam", "qua", "tang", "ma giam", "voucher", "chuong trinh"),
    "ton_kho": ("con hang", "co hang", "het hang", "ton", "co san", "con khong", "con mau", "con size"),
    "giao_hang": ("giao", "ship", "van chuyen", "nhan hang", "nhan duoc", "bao lau thi nhan", "may ngay",
                  "ngay lam viec", "du kien"),
    "phi": ("phi", "phu thu", "mien phi", "free"),
    "cod": ("cod", "thu ho", "tra tien khi nhan", "thanh toan khi nhan"),
    "bao_hanh": ("bao hanh",),
    "doi_tra": ("doi", "tra hang", "hoan tien", "hoan tra", "het han", "qua han", "gia han"),
    "don_hang": ("don", "ma don", "trang thai", "tinh trang"),
    "hoa_don": ("hoa don", "vat", "xuat"),
    "thong_so": ("chong nuoc", "chat lieu", "vai", "on", "do on", "cong suat", "dien tich", "kich thuoc",
                 "trong luong", "chung nhan", "kiem dinh", "thong so", "chi so", "tieu chuan",
                 "chay lien tuc", "hoat dong lien tuc", "van hanh lien tuc"),
    "lich_giao": ("giao gan nhau", "giao cung ngay", "giao cung luc", "ghi chu giao"),
    "co_giay": ("size", "co giay", "bang size", "bang co", "chan dai", "chieu dai ban chan"),
    "giu": ("giu gia", "giu hang", "giu muc", "giu cho", "giu nguyen"),
    "goi_lai": ("goi lai", "hen", "lien he lai"),
}
_UNKNOWN_SAID = re.compile(r"chua co thong tin|khong co thong tin|chua co (?:thong so|so lieu|du lieu)|"
                           r"chua (?:the )?xac (?:nhan|minh) duoc|chua nam duoc|chua ro")
_QUESTION_END = re.compile(
    r"\b(?:bao nhieu|bao lau|bao gio|khi nao|the nao|nhu nao|o dau|sao|gi|nao|khong|chua|ko|hong|"
    r"dung khong|phai khong|duoc khong|chu|ha|a)\b(?: (?:em|anh|chi|a|shop|ban|nhe|nha))?\s*[?.!]*$")
_REQUEST = re.compile(r"\b(?:kiem tra|xem giup|cho (?:anh|chi|em|minh|toi) (?:biet|hoi)|bao giup|tinh giup|"
                      r"xac nhan giup|bao (?:anh|chi|minh|toi) biet)\b")
_PART = re.compile(r"[^.?!;\n]+[.?!;]*")
#: A subject only counts when its word stands alone: "on" (noise) is not the "on" in "ổn".
_WORD_EDGE = r"(?<![a-z0-9]){}(?![a-z0-9])"


def _subjects(folded: str) -> set[str]:
    return {name for name, words in SUBJECTS.items()
            if any(re.search(_WORD_EDGE.format(re.escape(word)), folded) for word in words)}


def asked_parts(text: str) -> list[dict]:
    """The parts of a customer turn that ask something, each with the subjects it is about."""
    parts = []
    for match in _PART.finditer(text or ""):
        raw = match.group().strip()
        folded = re.sub(r"\s+", " ", re.sub(r"[^\w\s?]", " ", fold(raw))).strip()
        if not folded:
            continue
        asking = "?" in raw or _QUESTION_END.search(folded) or _REQUEST.search(folded)
        subjects = _subjects(folded)
        if asking and subjects:
            parts.append({"text": raw, "subjects": sorted(subjects)})
    return parts


def unanswered(parts: list[dict], reply: str) -> list[dict]:
    """The asked parts the reply neither talks about nor declares unknown."""
    folded = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", fold(reply or "")))
    if not folded.strip():
        return list(parts)
    covered = _subjects(folded)
    says_unknown = bool(_UNKNOWN_SAID.search(folded))
    missing = []
    for part in parts:
        subjects = set(part["subjects"])
        if {"gia", "ton_kho"} <= subjects:
            # Unit price and inventory are independent facts, even in one spoken clause.
            labels = {"gia": "giá", "ton_kho": "còn hàng hay hết hàng"}
            pending = [label for subject, label in labels.items() if subject not in covered]
            if pending:
                missing.append({**part, "pending_topics": pending})
            continue
        if "lich_giao" in subjects and "lich_giao" not in covered:
            missing.append({**part, "pending_topics": ["khả năng phối hợp thời điểm giao các đơn"]})
            continue
        if "co_giay" in subjects:
            from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

            part_digits = re.findall(r"\b(?:size|co)\s*(\d{2})\b", fold(canonical(part["text"])))
            reply_sizes = re.findall(r"\b(?:size|co)\s*(\d{2})\b", folded)
            if "co_giay" not in covered or (part_digits and not any(sz in reply_sizes for sz in part_digits)):
                missing.append({**part, "pending_topics": ["size phù hợp và căn cứ trong bảng cỡ (viết rõ 'size <số>')"]})
                continue
        if subjects & covered:
            continue
        if says_unknown and len(parts) == 1:
            continue
        missing.append(part)
    return missing


COMPLETE_FEEDBACK = (
    "Câu trả lời chưa đáp phần khách hỏi: {parts}. Viết tiếp, trả lời đúng từng phần đó bằng dữ "
    "kiện trong lịch sử, kết quả công cụ hay tài liệu; phần nào không có dữ kiện thì nói \"hiện em "
    "chưa có thông tin về ...\" và đề nghị hẹn phản hồi. Không chào lại, không lặp điều đã nói, "
    "không mời đặt hàng trong câu này.")


def completion_feedback(missing: list[dict]) -> str:
    parts = []
    for part in missing:
        label = ", ".join(part.get("pending_topics", ()))
        parts.append(f"«{part['text']}» (còn thiếu: {label})" if label else f"«{part['text']}»")
    return COMPLETE_FEEDBACK.format(parts="; ".join(parts))
