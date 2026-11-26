"""Conservative, deterministic recovery of explicit facts from tokenized speech."""
from __future__ import annotations

import re

from ecommerce_callcenter_agent.agent.contracts import Entity
from ecommerce_callcenter_agent.perception.audio_dates import normalize_audio_dates
from ecommerce_callcenter_agent.perception.entity_schema import (
    normalize_color, normalize_payment, normalize_size,
)
from ecommerce_callcenter_agent.perception.numbers import (
    is_valid_order_qty_span, money_values, parse_spoken_number,
)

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


def _money_slot(prefix: str) -> str | None:
    """Use only the current clause; never turn order/promotion thresholds into prices."""
    recent = re.split(r"[;!?\n]|(?<!\d)\.|\.(?!\d)", prefix)[-1].lower()[-140:]
    if re.search(
            r"ngân sách(?:(?:\s+(?:tối đa|của|chị|anh|em|tôi|là|khoảng|tầm|chừng|dưới|trên|không quá))|[, :])*$",
            recent):
        return "budget_vnd"
    prefix = _CLAUSE_BREAK.split(prefix)[-1].lower()[-100:]
    if re.search(r"(?:ngân sách|giá)\s+(?:không quá|tối đa)\s*$", prefix):
        return "budget_vnd"
    if re.search(r"(?:tổng(?:\s+tiền)?|ngân sách)\s+(?:về\s+)?(?:gần|khoảng|tầm|chừng)\s*$", prefix):
        return "budget_vnd"
    if re.search(r"(?:đơn(?:\s+hàng)?|hóa đơn|tổng)\s+(?:từ|trên|dưới|đạt)|tối thiểu|giảm giá|giảm còn", prefix):
        return None
    if re.search(r"chênh lệch|chênh|cao hơn|thấp hơn|rẻ hơn|đắt hơn", prefix):
        return "price_difference_vnd"
    if re.search(r"đối thủ|bên kia|hãng khác|cửa hàng khác", prefix):
        return "competitor_price_vnd"
    cues = list(re.finditer(
        r"(?P<budget>ngân sách|tầm tiền|dự chi)|"
        r"(?P<exchange>phí đổi(?: trả)?|phí đổi hàng)|"
        r"(?P<delivery>phí vận chuyển|phí giao hàng|phí ship)|"
        r"(?P<payment>phí thu hộ|phí thanh toán)|"
        r"(?P<price>giá(?: bán)?|bán với giá|tổng\s+cod|tổng\s+tiền)", prefix))
    if not cues:
        return None
    return {"budget": "budget_vnd", "exchange": "exchange_fee_vnd",
            "delivery": "delivery_fee_vnd", "payment": "payment_fee_vnd",
            "price": "price_vnd"}[cues[-1].lastgroup]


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
    for pattern, name in (
            (r"(?<!\w)(" + _CARDINAL + r")\s*(?:m2|m²|mét vuông|met vuong)(?!\w)", "room_area_m2"),
            (r"(?<!\w)(" + _CARDINAL + r")\s*(?:cái|chiếc|bộ|sản phẩm)(?!\w)", "qty")):
        for match in re.finditer(pattern, text, re.I):
            value = parse_spoken_number(match[1])
            if value is not None and value > 0:
                if name == "qty" and not is_valid_order_qty_span(text, match.start(1), match.end(1), value):
                    continue
                add(name, value, match.group(), match.start())
    # has_children: explicit mention of small children/babies in the household (accented or unaccented).
    for match in re.finditer(
            r"(?<!\w)(?:có\s+(?:con\s+nhỏ|bé\s+nhỏ|trẻ\s+nhỏ|em\s+bé(?:\s+nhỏ)?|trẻ\s+em|con\s+nít|sơ\s+sinh)"
            r"|co\s+(?:con\s+nho|be\s+nho|tre\s+nho|em\s+be(?:\s+nho)?|tre\s+em|con\s+nit|so\s+sinh)"
            r"|(?:phòng|nhà|gia\s+đình)\s+(?:cho\s+|của\s+)?(?:bé|em\s+bé|trẻ\s+nhỏ|con\s+nhỏ))(?!\w)",
            text, re.I):
        prefix_tail = text[max(0, match.start() - 16):match.start()]
        if re.search(r"(?:không|chưa|chẳng|khong|chua|ko)\s*$", prefix_tail, re.I):
            continue
        add("has_children", True, match.group(), match.start())
    # Normalize each date with its own context, never pair a date to another date's evidence.
    for clause in re.finditer(r"[^;!?\n]+", text):
        if not _CALLBACK_CUE.search(clause.group()):
            continue
        for match in _DATE.finditer(clause.group()):
            prefix = clause.group()[:match.start()]
            canonical = normalize_audio_dates(prefix + match.group(), call_date)[len(prefix):]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", canonical):
                add("callback_date", canonical, match.group(), clause.start() + match.start())
        for match in re.finditer(r"(?<!\w)(sáng|chiều|trưa|tối)(?!\w)", clause.group(), re.I):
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
    for match in re.finditer(r"(?<![\w])(?:hết\s+hàng|đã\s+hết|hết\s+rồi)(?!\w)", text, re.I):
        add("in_stock", False, match.group(), match.start())
    for match in re.finditer(
            r"(?<![\w])còn\s+(?:hàng|\d+\s*(?:máy|cái|đôi|chiếc|sản\s+phẩm))(?!\w)", text, re.I):
        add("in_stock", True, match.group(), match.start())
    for match in re.finditer(
            r"(?<!\w)hiện\s+còn\s+màu\s+[^;.!?\n]{1,60}?\s+mỗi\s+màu\s+(\d+)\s+đôi(?!\w)",
            text, re.I):
        if int(match[1]) > 0:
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
        if payment:
            add("payment", payment, match.group(), match.start())
    # Payment method phrase is accepted only when the surrounding clause is payment-related.
    for match in re.finditer(r"(?<!\w)chuyển\s+khoảng(?!\w)", text, re.I):
        clause = _CLAUSE_BREAK.split(text[:match.start()])[-1].lower()
        if re.search(r"thanh toán|trả tiền|phương thức", clause) or re.match(
                r"\s+(?:đặt|chốt|thanh toán|trả tiền)\b", text[match.end():], re.I):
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
    _SPOKEN_SIZE = _NUMBER_WORD + r"(?:\s+" + _NUMBER_WORD + r"){0,3}"
    for match in re.finditer(
            r"(?<!\w)(?:sai|xai|size|cỡ|kích\s+cỡ)\s*(?:số\s*)?"
            r"(\d{1,2}|[SML]|XL|XXL|em|mờ|eo|e\s+lờ|" + _SPOKEN_SIZE + r")(?!\w)", text, re.I):
        if any(a <= match.start() < b for a, b in relation_spans):
            continue
        if re.match(r"[.,]\d|\s*(?:ngày|tháng|năm|giờ)\b", text[match.end():], re.I):
            continue
        if re.search(r"đổi\s+(?:sai|xai)\s+\d+\s+ngày", text[max(0, match.start()-12):match.end()+12], re.I):
            continue
        raw_size = match[1].strip()
        size = normalize_size(raw_size)
        if size is None:
            parsed = parse_spoken_number(raw_size)
            if parsed is not None and 20 <= parsed <= 60:
                size = normalize_size(parsed)
        if size is not None:
            add("size", size, match.group(), match.start())
    return [entity for _, entity in sorted(found, key=lambda item: item[0])]
