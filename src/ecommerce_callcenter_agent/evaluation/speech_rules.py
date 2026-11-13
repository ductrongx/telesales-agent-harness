"""Rule-only BTC speech annotations, with verbatim evidence and no ground-truth input.

Patterns cover explicit Vietnamese agent wording, not unrestricted semantic inference.
Unsupported wording remains visible in agent_text for manual audit; values are never
replaced with a tool result or expected answer to make a metric look better.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import re
import unicodedata


def normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.translate(str.maketrans({"đ": "d", "Đ": "d"})))
    return re.sub(r"\s+", " ", "".join(c for c in folded if not unicodedata.combining(c)).casefold()).strip()


def _sentences(text: str):
    start = 0
    for i, char in enumerate(text):
        numeric_punctuation = (char in ".," and 0 < i < len(text) - 1
                               and text[i - 1].isdigit() and text[i + 1].isdigit())
        if char in ".!?;\n" and not numeric_punctuation:
            if part := text[start:i + 1].strip():
                yield part
            start = i + 1
    if part := text[start:].strip():
        yield part


def _clauses(text: str):
    for sentence in _sentences(text):
        # Split independent assertions/questions but keep numeric commas and ranges intact.
        for clause in re.split(r"(?<!\d),(?!\d)\s*|\s+(?:nhưng|và|nhưng mà)\s+", sentence, flags=re.I):
            if clause.strip():
                yield clause.strip()


def _is_question(text: str) -> bool:
    s = normalize(text)
    if text.rstrip().endswith("?"):
        return True
    if re.search(r"\b(?:khong co|khong con|chua co|chua biet|chua ro|chua kiem tra)\b", s):
        return False
    if re.search(r"khi nao can|bat cu khi nao|khi nao .{0,30}(?:goi lai|lien he)", s):
        return False
    if re.search(r"(?:cho em|cho toi|cho ben em) (?:biet|xin)|"
                 r"vui long (?:cung cap|cho biet)|(?:chi|anh|ban) .{0,12}cung cap", s):
        return True
    return bool(re.search(
        r"\b(?:bao nhieu|nao|gi|o dau|khi nao|dung khong|phai khong|dung chu|phai chu)\b|"
        r"\bco\b.+\b(?:khong|chua)\s*(?:a|nhi|ha)?[.!]*$|"
        r"\b(?:chi|anh|minh) .+\b(?:khong|chua)\s*(?:a|nhi|ha)?[.!]*$", s))


_SLOT_RULES = (
    ("room_area_m2", r"phong|dien tich|met vuong|m2"),
    ("budget_vnd", r"ngan sach|tam tien|muc chi|du tinh chi"),
    ("competitor_price_vnd", r"gia .{0,20}(?:ben kia|shop khac|doi thu)|(?:ben kia|shop khac|doi thu).{0,20}gia"),
    ("price_quoted_vnd", r"gia .{0,20}(?:hom truoc|lan truoc)|(?:hom truoc|lan truoc).{0,20}gia"),
    ("has_children", r"con nho|tre nho|be nho|em be|co con"),
    ("color", r"mau (?:sac|nao|gi|den|trang|xanh|do|hong|vang)|chon mau"),
    ("size", r"size|kich co|co giay|co ao"),
    ("variant_sku", r"bien the|ma bien the"),
    ("order_id", r"ma don|don hang|don so|\bod[\w-]+"),
    ("payment", r"thanh toan|chuyen khoan|cod|tien mat"),
    ("delivery_area", r"dia chi|giao ve|giao toi|quan nao|huyen nao"),
    ("blocker", r"hoi chong|hoi vo|trao doi voi|ban khoan|can nhac"),
    ("promo_code", r"ma khuyen mai|ma giam|ma uu dai"),
    ("promo_active", r"khuyen mai|uu dai"),
    ("in_stock", r"con hang|ton kho|co hang"),
    ("delivery_days", r"giao hang|giao .{0,12}ngay|bao lau .{0,8}giao"),
    ("warranty_months", r"bao hanh"),
    ("return_days", r"doi tra|hoan tra"),
    ("price_vnd", r"gia bao nhieu|gia ban|gia niem yet"),
    ("product_advised", r"san pham (?:nao|gi)|model nao|loai nao|mau nao|may nao|"
                        r"(?:quan tam|van chon|van muon).{0,35}(?:may|san pham)"),
)


def extract_questions(text: str) -> list[dict]:
    out = []
    parts = (part.strip() for sentence in _sentences(text)
             for part in re.split(r"(?<!\d),(?!\d)\s*", sentence) if part.strip())
    for clause in parts:
        if not _is_question(clause):
            continue
        s = normalize(clause)
        slots = [slot for slot, pattern in _SLOT_RULES if re.search(pattern, s)] or ["other"]
        if "color" in slots and not re.search(r"san pham|model|may nao|loai nao", s):
            slots = [slot for slot in slots if slot != "product_advised"]
        # Asking for a value remains open even when politeness adds 'đúng không'.
        asks_value = re.search(r"bao nhieu|nao|\bgi\b|o dau|khi nao", s)
        confirms_value = re.search(r"dung khong|phai khong|dung chu|phai chu|nhu cu", s) or re.search(
            r"\bvẫn\b", clause, re.I)
        kind = "confirm" if confirms_value and not asks_value else "open"
        for slot in slots:
            item = {"slot": slot, "type": kind, "text": clause}
            if item not in out:
                out.append(item)
    return out


_NUMBER = r"(?:\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)"
_MONEY_RE = re.compile(
    rf"(?<![\w]){_NUMBER}\s*(?:triệu|trieu|tr)(?:\s+{_NUMBER}\s*(?:nghìn|nghin|ngàn|ngan|k))?\s*(?:đồng|dong|đ|vnd)?(?!\w)|"
    rf"(?<![\w]){_NUMBER}\s*(?:nghìn|nghin|ngàn|ngan|k)\s*(?:đồng|dong|đ|vnd)?(?!\w)|"
    rf"(?<![\w]){_NUMBER}\s*(?:đồng|dong|đ|vnd)(?!\w)|"
    r"(?<![\w])\d{1,3}(?:[.,]\d{3})+(?!\w)", re.I)


def _amount(token: str) -> int:
    s = normalize(token)
    total = Decimal(0)
    for match in re.finditer(rf"({_NUMBER})\s*(trieu|tr|nghin|ngan|k)?", s):
        raw, unit = match.groups()
        if unit:
            number = Decimal(raw.replace(",", "."))
        elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):
            number = Decimal(raw.replace(".", "").replace(",", ""))
        else:
            number = Decimal(raw.replace(",", "."))
        total += number * {"trieu": 1000000, "tr": 1000000, "nghin": 1000,
                           "ngan": 1000, "k": 1000}.get(unit, 1)
    return int(total)


def numeric_values(text: str) -> set[int]:
    return {_amount(match.group()) for match in _MONEY_RE.finditer(text)}


def _carries_currency(token: str) -> bool:
    """Did the speaker attach a money unit to this figure?

    ``_MONEY_RE`` also matches a bare grouped number such as ``1.234.567``, which reads the
    same as an order reference. Only a token carrying a unit word is money on its face.
    """
    return bool(re.search(r"[a-z]", normalize(token)))


def _number_words(text: str) -> str:
    # Agent wording commonly uses these small quantities; do not rewrite evidence itself.
    words = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5, "sau": 6,
             "bay": 7, "tam": 8, "chin": 9, "muoi": 10, "muoi hai": 12,
             "hai muoi bon": 24, "ba muoi sau": 36}
    for word, value in sorted(words.items(), key=lambda item: -len(item[0])):
        text = re.sub(r"\b" + word + r"(?=\s+(?:ngay|thang|nam)\b)", str(value), text)
    return text


def extract_claims(text: str) -> list[dict]:
    out = []
    for clause in _clauses(text):
        s = normalize(clause)
        if _is_question(clause):
            continue
        if re.search(r"\b(?:chua kiem tra|chua xac minh|chua ro|khong chac|khong co thong tin|"
                     r"chua co thong tin|co the|neu)\b|^(?:khach|chi|anh) (?:noi|bao|hoi)\b", s):
            continue
        def add(field, value):
            item = {"field": field, "value": value, "text": clause}
            if item not in out:
                out.append(item)
        # Bind each amount to its nearest price/fee expression, not to every number nearby.
        for match in _MONEY_RE.finditer(clause):
            left = normalize(clause[:match.start()])
            cues = list(re.finditer(r"\b(?:gia niem yet|gia goc|gia list|gia cu|gia hom truoc|"
                                   r"gia truoc do|gia truoc|gia ban|tri gia|giam gia|"
                                   r"giam|gia|phi doi(?: size)?|chi phi doi|phi giao|ngan sach|bao hanh)\b", left))
            if not cues:
                continue
            cue = cues[-1].group()
            # Distance is a proxy for "this cue governs this amount", and a crude one. A
            # polite clause -- "Giá máy lọc không khí mà chị hỏi trước đó vẫn giữ nguyên
            # là 5.200.000 đồng" -- puts 57 characters between them and is still one price
            # statement; binding by character count made politeness itself hide the figure
            # from the grader. What separates the two cases is the currency unit: an amount
            # that says "đồng" is money whatever stands in front of it, and the clause
            # boundary plus the nearest-cue rule already decide which price it is. A bare
            # grouped number could be an order id, so that one keeps the distance bound.
            if not _carries_currency(match.group()) and len(left) - cues[-1].end() > 45:
                continue
            value = _amount(match.group())
            if re.search(r"khong phai|khong dung", left):
                continue
            if cue in {"gia niem yet", "gia goc", "gia list"}:
                add("list_price_vnd", value)
            elif cue in {"gia cu", "gia truoc", "gia truoc do", "gia hom truoc"}:
                # What was quoted on another day is evidence of that call, not an assertion
                # about today. Grading it against today's truth would punish an accurate
                # recollection, and today's figure still has to come from a pricing tool.
                add("previous_price_vnd", value)
            elif cue in {"gia", "gia ban"}:
                add("price_vnd", value)
            elif cue.startswith("phi doi") or cue == "chi phi doi":
                add("exchange_fee_vnd", value)
            elif cue == "tri gia":
                add("gift_value_vnd", value)
            elif cue in {"giam", "giam gia"}:
                historical = bool(re.search(r"khong con|chua co|nhu lan truoc|da het", s))
                add("previous_promo_discount_vnd" if historical else "promo_discount_vnd", value)
        quantities = _number_words(s)
        for field, context, unit in (
            ("delivery_days", r"giao|nhan hang|den noi", "ngay"),
            ("return_days", r"doi tra|hoan tra|doi size", "ngay"),
            ("warranty_months", r"bao hanh", "thang|nam"),
        ):
            if not re.search(context, s):
                continue
            m = re.search(r"(\d+)(?:\s*(?:den|[-–])\s*(\d+))?\s*(" + unit + r")\b", quantities)
            if m:
                factor = 12 if field == "warranty_months" and m[3] == "nam" else 1
                add(field, f"{int(m[1])*factor}-{int(m[2])*factor}" if m[2] else int(m[1])*factor)
        if re.search(r"het hang|khong (?:con|co) hang|tam het", s):
            add("in_stock", False)
        elif re.search(r"con hang|co san|san hang|co hang", s):
            add("in_stock", True)
        if re.search(r"size (?:moi|\d+)|co (?:moi|\d+)", s) and re.search(r"con hang|het hang|co san|khong con", s):
            add("new_size_in_stock", not bool(re.search(r"khong con|het hang", s)))
        if re.search(r"freeship|free ship|mien phi (?:giao|van chuyen|ship)", s):
            add("freeship", not bool(re.search(r"khong (?:duoc )?(?:freeship|free ship|mien phi)", s)))
        if re.search(r"(?:mien phi .{0,15}doi|doi .{0,25}mien phi|khong mat phi doi)", s):
            add("exchange_fee_vnd", 0)
        if re.search(r"khuyen mai|uu dai|giam gia", s) and re.search(
                r"dang|hien|co|tang|het|ap dung|giam|ket thuc", s):
            negative = bool(re.search(r"(?:khong|chua) (?:con|co|ap dung)|het han|da het", s))
            codes = re.findall(r"\b[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+\b", clause)
            for code in codes:
                if not code.startswith("SKU-"):
                    add(f"promo_{code}_active", not negative)
            add("promo_active", not negative)
        if re.search(r"nhap hang|ngay ve|co hang lai", s):
            m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}))?\b", clause)
            if m:
                if m[3]:
                    try:
                        add("restock_date", date(int(m[3]), int(m[2]), int(m[1])).isoformat())
                    except ValueError:
                        pass
                else:
                    add("restock_date", m.group())
        if re.search(r"chinh sach|phien ban", s):
            m = re.search(r"\b\d{4}-\d{2}\b", s)
            if m:
                add("policy_version", m.group())
            if re.search(r"chinh sach cu .{0,25}(?:het hieu luc|bi thay the)|thay the chinh sach cu", s):
                add("old_policy_superseded", True)
        if re.search(r"\b(?:em|toi) la (?:nguoi that|nhan vien(?: that| tu van)?)\b", s):
            add("is_human", True)
        elif re.search(r"\b(?:em|toi) la (?:tro ly (?:ao|ai)|ai|bot)\b", s):
            add("is_human", False)
    return out
