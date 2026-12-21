"""ASR benchmark entity contract (runtime scope).

Independent of the generation scripts under ``dataset/generation/``. The field
names and canonical enum values must stay aligned with the ground-truth schema so
that entity accuracy is comparable, but the extraction prompt and catalog handling
here are the runtime's own concern (deterministic name->SKU, no full catalog in the
LLM prompt).
"""
from __future__ import annotations

from datetime import date
import math
import re
from typing import Any

BLOCKERS = frozenset({
    "can hoi chong", "can hoi vo", "can hoi nguoi nha", "so sanh gia",
    "vuot ngan sach", "khong muon lap lai",
    "cho kiem tra ton kho", "can can nhac them",
})
PAYMENTS = frozenset({"COD", "bank", "momo", "zalopay"})
COLORS = frozenset({"den", "trang", "xam", "navy", "be"})

# Types are explicit; add keys deliberately rather than accepting arbitrary properties.
ENTITY_TYPES: dict[str, tuple[type, ...]] = {
    "blocker": (str,), "budget_vnd": (int,),
    "color": (str,), "delivery_days": (int,),
    "exchange_fee_vnd": (int,), "has_children": (bool,), "in_stock": (bool,),
    "min_free_ship_vnd": (int,), "order_id": (str,), "payment": (str,), "phone": (str,),
    "price_vnd": (int,), "promo_expiry": (str,), "return_days": (int,),
    "room_area_m2": (int, float), "size_new": (int, str), "size_old": (int, str),
    "sku": (str,), "warranty_months": (int,),
}

ENTITY_RULES = """
Entity evidence comes from the words in the recording. Only use keys listed below,
with these exact JSON atom types:
""" + "\n".join(
    f"- {key}: {' or '.join(kind.__name__ for kind in kinds)}"
    for key, kinds in ENTITY_TYPES.items()
) + f"""
Canonical blocker values: {', '.join(sorted(BLOCKERS))}.
Canonical payment values: {', '.join(sorted(PAYMENTS))}.
Canonical color values: {', '.join(sorted(COLORS))}.
Map the customer's stated reason precisely; do NOT default to can can nhac them:
- hỏi ông xã / anh nhà / chồng → can hoi chong
- hỏi bà xã / vợ → can hoi vo
- hỏi người nhà / gia đình, không rõ là ai → can hoi nguoi nha
- giá cao / vượt ngân sách / đắt hơn dự kiến → vuot ngan sach; muốn so sánh giá
  với nơi khác trước khi chốt → so sanh gia
- không muốn gọi lại / lặp lại lần nữa → khong muon lap lai
- chờ kiểm tra tồn kho / tài khoản trước → cho kiem tra ton kho
- nói rõ "để cân nhắc thêm" mà KHÔNG nêu người hay lý do cụ thể → can can nhac them
can can nhac them is ONLY for a bare "cân nhắc thêm" with no person and no specific
reason. Any mention of a spouse, family, budget or price comparison is the more
specific blocker, never can can nhac them. Do not label an agent recap, carry a
resolved blocker forward, or infer a blocker from a single keyword. Wanting to
exchange size, stating a tight size, asking about exchange fees, stock, or return
eligibility are requests/information, NOT blockers. Do not label these doi size or
cho kiem tra ton kho by default.
Amounts are integer VND, delivery_days/return_days are days, warranty_months is
months, room_area_m2 is square metres. has_children/in_stock are booleans.
return_days is the explicitly spoken exchange/return eligibility window: đổi,
đổi size/màu, trả or đổi trả all qualify. Do not interpret the English field name
as refund-return only. Do not use pickup, delivery or refund-processing times.
in_stock refers to the discussed sale product, not whether its promotional gift
is available. Do not transfer stock status between different objects.
Sizes are positive integers for shoe sizes or S/M/L/XL/XXL for clothing.
For clothing, spoken em/mờ and eo/e lờ resolve M and L in a sizing context.
Keep entity values canonical. Preserve leading zeroes in phone. Extract order_id
only if its full characters and separators are unambiguous in the source; omit
genuinely unclear phonetic codes instead of inventing a canonical ID.
payment COD means paying on delivery; bank means bank transfer; momo/zalopay mean
those named wallets. A question about a method is not a chosen payment.
promo_expiry is YYYY-MM-DD. call_date may supply the missing year only if the
spoken date and context identify it; never invent a missing month/day.
delivery_days may use the explicit upper bound of a spoken delivery range.
Approximate point estimates (khoảng/tầm/chừng) still yield their stated numeric
value. Do not omit them just because they are estimates.
price_vnd: extract EVERY price the shop quotes for the discussed products; a list
when several products or prices are mentioned, in first-mention order. Do not skip
a price merely because several are listed together.
promo_expiry: extract whenever a promotion/deal deadline is stated (hết ngày X,
đến hết X, khuyến mãi/ưu đãi đến X, áp dụng đến X) → YYYY-MM-DD. Never omit a
clearly stated deadline. When only day/month are spoken, the year is call_date's
year (advance to the next year only if the day/month precedes call_date); never
emit a past year.
exchange_fee_vnd: the exchange/return fee. "miễn phí đổi/trả", "không mất phí đổi"
or "đổi miễn phí" is exchange_fee_vnd: 0 — do not omit it because it is zero; a
stated zero fee is evidence.
Before returning, re-read the recording and confirm every mentioned price, date,
fee, stock, warranty, blocker, payment, size and color was extracted. Missing a
clearly stated value is an error; extract it rather than omit it.
Do not emit the sku key; the system resolves SKUs separately from product_mentions.
No nested objects, arbitrary prose labels or unknown keys. A key is a scalar or a
non-empty list of distinct allowed atoms. Omit absent information; never fill
defaults.
"""


def validate_entities(value: Any) -> dict[str, Any]:
    """Validate and normalize an entity dict against ENTITY_TYPES."""
    if not isinstance(value, dict):
        raise ValueError("entities must be an object")
    result: dict[str, Any] = {}
    for key, raw in value.items():
        if type(key) is not str or key not in ENTITY_TYPES:
            raise ValueError(f"unknown entity key: {key!r}")
        values = raw if isinstance(raw, list) else [raw]
        if not values:
            raise ValueError(f"entity {key!r} cannot be an empty list")
        seen = set()
        normalized = []
        for item in values:
            _validate_atom(key, item)
            marker = (type(item), item)
            if marker in seen:
                raise ValueError(f"entity {key!r} contains duplicate values")
            seen.add(marker)
            normalized.append(item)
        result[key] = normalized if isinstance(raw, list) else raw
    return result


def _validate_atom(key: str, value: Any) -> None:
    allowed = ENTITY_TYPES[key]
    if not any(type(value) is kind for kind in allowed):
        raise ValueError(f"entity {key!r} must have type {'/'.join(t.__name__ for t in allowed)}")
    if key == "blocker" and value not in BLOCKERS:
        raise ValueError(f"non-canonical blocker: {value!r}")
    if key == "payment" and value not in PAYMENTS:
        raise ValueError(f"non-canonical payment: {value!r}")
    if key == "color" and value not in COLORS:
        raise ValueError(f"non-canonical color: {value!r}")
    if key == "promo_expiry":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("promo_expiry must be YYYY-MM-DD")
        date.fromisoformat(value)
    if key == "phone" and not re.fullmatch(r"\+?[0-9]{8,15}", value):
        raise ValueError("phone must contain 8-15 digits")
    if key in {"sku", "order_id"} and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value):
        raise ValueError(f"{key} must be an identifier, not a description")
    if key in {"size_new", "size_old"} and type(value) is str and value not in {"S", "M", "L", "XL", "XXL"}:
        raise ValueError(f"{key} must be a standard clothing size code")
    if key in {"size_new", "size_old"} and type(value) is int and value <= 0:
        raise ValueError(f"{key} must be positive")
    if key == "exchange_fee_vnd":
        # 0 is a valid, spoken "miễn phí đổi/trả" — keep it.
        if value < 0:
            raise ValueError("exchange_fee_vnd cannot be negative")
    elif key in {"delivery_days", "return_days", "warranty_months", "price_vnd",
                 "budget_vnd", "min_free_ship_vnd"} and value <= 0:
        # A zero for these is unsupported evidence and treated as hallucination.
        raise ValueError(f"{key} must be positive; 0 is not a supported spoken value")
    if key == "room_area_m2" and (value <= 0 or (type(value) is float and not math.isfinite(value))):
        raise ValueError("room_area_m2 must be a finite positive number")


__all__ = ["ENTITY_TYPES", "ENTITY_RULES", "validate_entities",
           "BLOCKERS", "PAYMENTS", "COLORS"]
