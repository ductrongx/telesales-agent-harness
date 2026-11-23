"""Conservative, deterministic recovery of explicit facts from tokenized speech."""
from __future__ import annotations

import re

from ecommerce_callcenter_agent.agent.contracts import Entity
from ecommerce_callcenter_agent.perception.audio_dates import normalize_audio_dates
from ecommerce_callcenter_agent.perception.entity_schema import (
    normalize_color, normalize_payment, normalize_size,
)
from ecommerce_callcenter_agent.perception.numbers import money_values, parse_spoken_number

_TOKEN_NAMES = {
    "PHONE": "phone_ref", "ADDR": "address_ref", "NAME": "name_ref",
    "EMAIL": "email_ref", "ZALO": "zalo_id_ref", "FB": "fb_id_ref",
}
_TOKEN_RE = re.compile(r"\[\[(?:PHONE|ADDR|NAME|EMAIL|ZALO|FB)_\d+\]\]")
_NUMBER_WORD = r"(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|linh|lẻ)"
_CARDINAL = r"(?:[0-9]+|" + _NUMBER_WORD + r"(?:\s+" + _NUMBER_WORD + r")*)"
_MONEY_UNIT = r"(?:triệu|nghìn|ngàn|tỷ|tỉ|ty|tr|k|đồng|vnđ|vnd|đ)"
_MONEY_ATOM = r"(?:[0-9]+(?:[.,][0-9]+)*(?:" + _MONEY_UNIT + r")?|" + _NUMBER_WORD + r"|" + _MONEY_UNIT + r")"
_MONEY = re.compile(r"(?<![\w.,])" + _MONEY_ATOM + r"(?:\s+" + _MONEY_ATOM + r")*(?!\w)", re.I)
_CLAUSE_BREAK = re.compile(r"[;!?\n]|(?<!\d)[,.]|[,.](?!\d)")
_CALLBACK_CUE = re.compile(r"(?<!\w)(?:gọi|liên hệ|hẹn|callback)(?!\w)", re.I)
_DATE = re.compile(
    r"(?<!\w)(?:ngày\s+mai|ngày\s+kia|ngày\s+mốt|hôm\s+nay|mai|"
    r"(?:ngày\s+)?\d{1,2}[/-]\d{1,2}(?:[/-]\d{4})?|"
    r"thứ\s+(?:hai|ba|tư|năm|sáu|bảy|[2-7])\s+tuần\s+sau|chủ\s+nhật\s+tuần\s+sau)(?!\w)",
    re.I,
)


def _clause_containing(text: str, start: int, end: int) -> str:
    """Return the local clause containing one evidence span."""
    left = max((text.rfind(mark, 0, start) for mark in ";!?\n."), default=-1) + 1
    rights = [text.find(mark, end) for mark in ";!?\n."]
    right = min((value for value in rights if value >= 0), default=len(text))
    return text[left:right].strip()


def assertion_context(text: str, evidence: str) -> str:
    """Classify a purported fact as assertion/question/conditional/unverified.

    This is deliberately conservative.  A boolean fact can be persisted only
    from a direct assertion, never merely because its words occur in a question
    or a policy condition.
    """
    start = text.casefold().find(evidence.casefold())
    clause = _clause_containing(text, start, start + len(evidence)) if start >= 0 else text
    folded = clause.casefold()
    if re.search(r"\b(?:nếu|khi|miễn\s+là|trường\s+hợp)\b", folded) or re.search(
            r"\b(?:còn|có)\s+hàng\s+mới\b|\bmới\s+(?:đổi|giao|đặt)\s+được\b", folded):
        return "conditional"
    if ("?" in clause or re.search(
            r"\b(?:còn|có|hết)\s+hàng\s+(?:không|chưa|không\s+ạ|chứ)\b|"
            r"\b(?:kiểm\s+tra|xem|tra)\b.{0,45}\b(?:còn|hết)\s+hàng\b", folded)):
        return "question"
    if re.search(r"\b(?:chưa\s+(?:xác\s+minh|kiểm\s+tra)|không\s+rõ|chưa\s+biết)\b", folded):
        return "unverified"
    return "assertion"


def callback_intent(text: str, evidence: str) -> bool:
    """True only when the clause schedules or requests a future callback."""
    start = text.casefold().find(evidence.casefold())
    clause = _clause_containing(text, start, start + len(evidence)) if start >= 0 else text
    folded = clause.casefold()
    if re.search(r"\b(?:gọi\s+lại\s+hỏi|gọi\s+về|đã\s+gọi|liên\s+hệ\s+\w*\s*lần)\b", folded):
        return False
    if re.search(r"\btối\s+đa\b|\bhai\s+chiều\b", folded):
        return False
    requested = re.search(
        r"\b(?:hẹn|nhờ|vui\s+lòng|có\s+thể|sẽ|muốn|để|khi\s+nào)\b"
        r".{0,45}\b(?:gọi|liên\s+hệ|callback)\b", folded)
    scheduled = re.search(
        r"\b(?:gọi|liên\s+hệ|callback)(?:\s+lại)?\b.{0,35}"
        r"\b(?:vào|lúc|tầm|khoảng|sáng|chiều|trưa|tối|mai|ngày|thứ)\b", folded)
    appointment = re.search(
        r"\bhẹn\b.{0,25}\b(?:sáng|chiều|trưa|tối|mai|ngày|thứ)\b", folded)
    return bool(requested or scheduled or appointment)


def payment_is_selected(text: str, evidence: str) -> bool:
    """Separate an offered/discussed method from a selected payment method."""
    folded_text = text.casefold()
    needle = evidence.casefold()
    starts = [match.start() for match in re.finditer(re.escape(needle), folded_text)]
    for start in starts:
        clause = _clause_containing(text, start, start + len(evidence))
        folded = clause.casefold()
        local = folded.find(needle)
        before = folded[max(0, local - 65):local]
        after = folded[local + len(evidence):local + len(evidence) + 35]
        if re.search(r"\b(?:hay|hoặc)\b", folded) and re.search(
                r"\b(?:chọn|phương\s+thức|thanh\s+toán)\b", folded):
            continue
        if (re.search(r"\b(?:nếu|có\s+nhận|có\s+hỗ\s+trợ)\b", folded)
                and not re.search(r"\b(?:chốt|xác\s+nhận|đặt\s+luôn)\b", folded)):
            continue
        if (re.search(r"\b(?:chọn|chốt|xác\s+nhận|thanh\s+toán|trả|dùng|muốn)\b[^,;.!?]{0,45}$", before)
                or re.search(r"\b(?:thanh\s+toán|trả)\s*$", before)
                or re.match(r"\s*(?:nhé|nha|ạ|đặt|chốt|miễn\s+phí\s+thu\s+hộ)", after)
                or re.search(r"\bthanh\s+toán\s+" + re.escape(needle), folded)):
            return True
    return False


def _money_slot(prefix: str) -> str | None:
    """Use only the current clause; never turn order/promotion thresholds into prices."""
    recent = re.split(r"[;!?\n]|(?<!\d)\.|\.(?!\d)", prefix)[-1].lower()[-140:]
    if re.search(
            r"ngân sách(?:(?:\s+(?:tối đa|của|chị|anh|em|tôi|là|khoảng|tầm|chừng|dưới|trên|không quá))|[, :])*$",
            recent):
        return "budget_vnd"
    if re.search(r"ngân\s+sách[^.!?;]{0,70}(?:khoảng|tầm|chừng|là|tối\s+đa)\s*$", recent):
        return "budget_vnd"
    prefix = _CLAUSE_BREAK.split(prefix)[-1].lower()[-100:]
    if re.search(r"(?:ngân sách|giá)\s+(?:không quá|tối đa|khoảng|tầm|chừng)\s*$", prefix):
        return "budget_vnd"
    if re.search(r"(?:tổng(?:\s+tiền)?|ngân sách)\s+(?:về\s+)?(?:gần|khoảng|tầm|chừng)\s*$", prefix):
        return "budget_vnd"
    if re.search(r"(?:đơn(?:\s+hàng)?\s+)?cod\s+(?:từ|trên|dưới|đạt)\s*$", prefix):
        return "cod_confirmation_threshold_vnd"
    if re.search(r"(?:đơn(?:\s+hàng)?|hóa đơn|tổng)\s+(?:từ|trên|dưới|đạt)|tối thiểu|giảm giá|giảm còn", prefix):
        return None
    if re.search(r"chênh lệch|chênh|cao hơn|thấp hơn|rẻ hơn|đắt hơn|vượt\s*$", prefix):
        return "price_difference_vnd"
    if re.search(r"đối thủ|bên kia|hãng khác|cửa hàng khác", prefix):
        return "competitor_price_vnd"
    cues = list(re.finditer(
        r"(?P<budget>ngân sách|tầm tiền|dự chi)|"
        r"(?P<exchange>phí đổi(?: trả)?|phí đổi hàng)|"
        r"(?P<delivery>phí vận chuyển|phí giao hàng|phí ship)|"
        r"(?P<payment>phí thu hộ|phí thanh toán)|"
        r"(?P<total>tổng\s+cod|tổng\s+tiền|tổng\s+cộng)|"
        r"(?P<price>giá(?: bán)?|bán với giá)", prefix))
    if not cues:
        return None
    return {"budget": "budget_vnd", "exchange": "exchange_fee_vnd",
            "delivery": "delivery_fee_vnd", "payment": "payment_fee_vnd",
            "total": "total_vnd",
            "price": "price_vnd"}[cues[-1].lastgroup]


def money_slot_contexts(text: str, value: int) -> set[str]:
    """Return explicit semantic slots for occurrences supporting one amount."""
    slots = set()
    for match in _MONEY.finditer(text):
        supported = money_values(match.group())
        if not supported:
            # Whisper often joins the yes/no word “không” immediately after a
            # complete amount.  It is not a zero digit in that context.
            supported = money_values(re.sub(r"\s+không\s*$", "", match.group(), flags=re.I))
        if value in supported:
            slot = _money_slot(text[:match.start()])
            if slot:
                slots.add(slot)
    return slots


def fallback_entities(text: str, turn_id: str, call_date: str, *,
                      recording_context: bool = False) -> list[Entity]:
    """Recover explicit facts only; never concatenate turns or guess missing units."""
    found: list[tuple[int, Entity]] = []

    def add(name: str, value, evidence: str, start: int) -> None:
        if not any(e.name == name and type(e.value) is type(value) and e.value == value
                   for _, e in found):
            found.append((start, Entity(name=name, value=value, source_turn_id=turn_id,
                                        source_text=evidence)))

    for match in _TOKEN_RE.finditer(text):
        token = match.group()
        add(_TOKEN_NAMES[token[2:].split("_", 1)[0]], token, token, match.start())
    for match in re.finditer(r"(?<![\w-])(?:SKU|ORDER)-[A-Z0-9]+(?:-[A-Z0-9]+)*(?![\w-])", text, re.I):
        key = "sku" if match.group().upper().startswith("SKU-") else "order_id"
        add(key, match.group(), match.group(), match.start())
    for match in re.finditer(
            r"(?P<label>SKU|mã\s+SKU|mã\s+đơn(?: hàng)?|order\s+id|mã\s+(?:khuyến mãi|promo|KM))"
            r"(?:\s*[:：#]\s*|\s+)(?P<code>[A-Z0-9][A-Z0-9_-]{2,})(?![\w-])", text, re.I):
        label = match["label"].lower()
        key = "sku" if "sku" in label else "order_id" if re.search(r"đơn|order", label) else "promo_code"
        if recording_context or key != "promo_code":
            add(key, match["code"], match.group(), match.start())
    for match in _MONEY.finditer(text):
        span = match.group().strip()
        values = money_values(span)
        prefix = text[:match.start()]
        key = _money_slot(prefix)
        if recording_context and key is None:
            clause_prefix = _CLAUSE_BREAK.split(prefix)[-1]
            following = re.split(r"[;!?\n]", text[match.end():], maxsplit=1)[0][:100]
            if (re.search(r"đơn(?: hàng)?\s+(?:từ|trên)\s*$", clause_prefix, re.I)
                    and re.search(r"miễn phí\s+(?:ship|siếp|giao|vận chuyển)", following, re.I)):
                key = "min_free_ship_vnd"
        if not values and key:
            clause_prefix = _CLAUSE_BREAK.split(prefix)[-1]
            span = clause_prefix + match.group()
            values = money_values(span)
        if len(values) == 1 and key and (recording_context or key == "budget_vnd"):
            if key == "budget_vnd":
                cues = list(re.finditer(r"ngân sách|giá\s+(?:không quá|tối đa)", prefix, re.I))
                if cues:
                    span = text[cues[-1].start():match.end()]
            add(key, next(iter(values)), span, match.start())
    # The threshold may follow the free-shipping claim ("giao miễn phí vì đơn
    # trên 2 triệu") or precede it. Keep one short clause as the evidence and
    # require a delivery cue; COD/payment thresholds are different facts.
    for clause in re.finditer(r"[^;.!?\n]+", text):
        part = clause.group()
        if not (re.search(r"miễn\s+phí", part, re.I)
                and re.search(r"(?:giao|ship|vận\s+chuyển)", part, re.I)
                and re.search(r"(?:đơn|mỗi\s+máy|mỗi\s+sản\s+phẩm)", part, re.I)):
            continue
        for threshold in re.finditer(
                r"(?:đơn|mỗi\s+máy|mỗi\s+sản\s+phẩm)[^;.!?\n]{0,35}?"
                r"(?:từ|trên|đạt)\s+([\d.,]+\s*(?:triệu|nghìn|ngàn|đồng|vnd)|"
                r"(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)\s+triệu)", part, re.I):
            values = money_values(threshold[1])
            if len(values) == 1 and not re.search(r"đơn\s+cod", threshold.group(), re.I):
                add("min_free_ship_vnd", next(iter(values)), part.strip(),
                    clause.start() + threshold.start())
    for pattern, name in (
            (r"(?<!\w)(" + _CARDINAL + r")\s*(?:m2|m²|mét vuông)(?!\w)", "room_area_m2"),
            (r"(?<!\w)(" + _CARDINAL + r")\s*(?:cái|chiếc|bộ|sản phẩm)(?!\w)", "qty")):
        for match in re.finditer(pattern, text, re.I):
            value = parse_spoken_number(match[1])
            if value is not None and value > 0:
                add(name, value, match.group(), match.start())
    # Normalize each date with its own context, never pair a date to another date's evidence.
    for clause in re.finditer(r"[^;!?\n]+", text):
        if not _CALLBACK_CUE.search(clause.group()):
            continue
        for match in _DATE.finditer(clause.group()):
            if not callback_intent(clause.group(), match.group()):
                continue
            prefix = clause.group()[:match.start()]
            canonical = normalize_audio_dates(prefix + match.group(), call_date)[len(prefix):]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", canonical):
                add("callback_date", canonical, match.group(), clause.start() + match.start())
        for match in re.finditer(r"(?<!\w)(sáng|chiều|trưa|tối)(?!\w)", clause.group(), re.I):
            if callback_intent(clause.group(), match.group()):
                add("callback_period", match.group().lower(), match.group(), clause.start() + match.start())
    # promo_expiry: "đến hết ngày 22 tháng 10" / "hết 22/10" -> YYYY-MM-DD.
    for match in re.finditer(
            r"(?:đến\s+hết\s+|hết\s+)(?:ngày\s+)?(\d{1,2})\s+tháng\s+(\d{1,2})(?!\w)", text, re.I):
        canonical = normalize_audio_dates(f"ngày {match[1]} tháng {match[2]}", call_date)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", canonical):
            add("promo_expiry", canonical, match.group(), match.start())
    # ISO dates are expiry facts only when attached to an explicit promo end cue.
    for match in re.finditer(
            r"(?:áp dụng\s+(?:đến|tới)|đến hết|hết|tới|đến)\s+(?:ngày\s+)?"
            r"(\d{4}-\d{2}-\d{2})(?![\w-])", text, re.I):
        clause_prefix = _CLAUSE_BREAK.split(text[:match.start()])[-1]
        if re.search(r"áp dụng|mã\b|khuyến mãi|ưu đãi|chương trình|giảm giá", clause_prefix + match.group(), re.I):
            add("promo_expiry", match[1], match.group(), match.start())
    # in_stock: "hết hàng" -> false, "còn hàng"/"còn N máy/cái/đôi" -> true.
    for match in re.finditer(r"(?<![\w])(?:hết\s+hàng|không\s+còn\s+hàng)(?!\w)", text, re.I):
        if assertion_context(text, match.group()) == "assertion":
            add("in_stock", False, match.group(), match.start())
    for match in re.finditer(
            r"(?<![\w])(?:còn\s+(?:hàng|" + _CARDINAL
            + r"\s*(?:máy|cái|đôi|chiếc|sản\s+phẩm))|hiện\s+có\s+hàng)(?!\w)", text, re.I):
        before = text[max(0, match.start() - 8):match.start()]
        if not re.search(r"không\s*$", before, re.I) and assertion_context(text, match.group()) == "assertion":
            add("in_stock", True, match.group(), match.start())
    for match in re.finditer(
            r"(?<!\w)hiện\s+còn\s+màu\s+[^;.!?\n]{1,60}?\s+mỗi\s+màu\s+(\d+)\s+đôi(?!\w)",
            text, re.I):
        if int(match[1]) > 0 and assertion_context(text, match.group()) == "assertion":
            add("in_stock", True, match.group(), match.start())
    # Explicitly free exchange/return; delivery-free language is not an exchange fee.
    for match in re.finditer(
            r"(?<!\w)(?:đổi|đổi trả|trả hàng)[^;,.!?\n]{0,45}?(?:miễn phí|không mất phí)(?!\w)",
            text, re.I):
        if not re.search(r"không\s+(?:được\s+)?miễn phí|giao hàng|vận chuyển", match.group(), re.I):
            add("exchange_fee_vnd", 0, match.group(), match.start())
    # color: "màu đen" -> den (canonical).
    for match in re.finditer(r"(?<![\w])(?:màu|mầu)\s+([a-zA-Zà-ỹ]+)(?!\w)", text, re.I):
        color = normalize_color(match[1])
        if color:
            add("color", color, match.group(), match.start())
    # payment: "COD" / "chuyển khoản" / "momo" -> canonical.
    for match in re.finditer(
            r"(?<![\w])(COD|chuyển\s+khoản|momo|mô\s+mô|zalopay|zalo\s+pay|cê\s+ô\s+đê|thanh\s+toán\s+khi\s+nhận\s+hàng)(?!\w)", text, re.I):
        payment = normalize_payment(match[1])
        if payment and payment_is_selected(text, match.group()):
            add("payment", payment, match.group(), match.start())
    # Payment method phrase is accepted only when the surrounding clause is payment-related.
    for match in re.finditer(r"(?<!\w)chuyển\s+khoảng(?!\w)", text, re.I):
        clause = _CLAUSE_BREAK.split(text[:match.start()])[-1].lower()
        if re.search(r"thanh toán|trả tiền|phương thức", clause) or re.match(
                r"\s+(?:đặt|chốt|thanh toán|trả tiền)\b", text[match.end():], re.I):
            if payment_is_selected(text, match.group()):
                add("payment", normalize_payment("chuyển khoản"), match.group(), match.start())
    # size: "sai 42" / "size M" -> int shoe size or canonical clothing code.
    # Extract both ends of an explicit exchange-size relation.
    relation_spans = []
    for match in re.finditer(
            r"(?<!\w)đổi\s+(?:sai|xai)\s+(em|mờ|eo|e\s+lờ|[SML]|XL|XXL)\s+sang\s+(em|mờ|eo|e\s+lờ|[SML]|XL|XXL)(?!\w)",
            text, re.I):
        old, new = normalize_size(match[1]), normalize_size(match[2])
        if old is not None and new is not None:
            add("size_old", old, match.group(), match.start())
            add("size_new", new, match.group(), match.start())
            relation_spans.append(match.span())
    for match in re.finditer(
            r"(?<!\w)(?:sai|xai|size|cỡ|kích\s+cỡ)\s*(?:số\s*)?(\d{1,2}|[SML]|XL|XXL|em|mờ|eo|e\s+lờ)(?!\w)", text, re.I):
        if any(a <= match.start() < b for a, b in relation_spans):
            continue
        if re.match(r"[.,]\d|\s*(?:ngày|tháng|năm|giờ)\b", text[match.end():], re.I):
            continue
        if re.search(r"đổi\s+(?:sai|xai)\s+\d+\s+ngày", text[max(0, match.start()-12):match.end()+12], re.I):
            continue
        size = normalize_size(match[1])
        if size is not None:
            add("size", size, match.group(), match.start())
    return [entity for _, entity in sorted(found, key=lambda item: item[0])]
