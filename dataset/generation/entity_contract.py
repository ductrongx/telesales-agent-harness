"""Typed, evidence-grounded entity contract shared by generation and validation."""
from __future__ import annotations

from datetime import date
import re
import math
from typing import Any

BLOCKERS = frozenset({
    "can hoi chong", "can hoi vo", "can hoi nguoi nha", "so sanh gia",
    "vuot ngan sach", "khong muon lap lai",
    "cho kiem tra ton kho", "can can nhac them",
})
PAYMENTS = frozenset({"COD", "bank", "momo", "zalopay"})
COLORS = frozenset({"den", "trang", "xam", "navy", "be"})

# Canonical objection codes (BTC scenario facts_established/memory_expectation).
# Kept short and stable so memory checks do not depend on verbatim wording. The
# only code published by BTC is "dat_qua" (SAMPLE-02); the rest are team-defined
# and must stay consistent across calls. Do NOT invent synonyms per call.
OBJECTIONS = frozenset({
    "dat_qua",            # giá đắt hơn đối thủ / quá ngân sách
    "so_sanh_gia",        # muốn so sánh giá với nơi khác trước khi chốt
    "chua_ro_bao_hanh",   # chưa rõ điều kiện / mốc bắt đầu bảo hành
    "chua_nhan_callback", # chưa nhận được cuộc gọi lại / lịch hẹn đã cam kết
    "muon_chuyen_khoan",  # chỉ muốn thanh toán chuyển khoản, chưa có tài khoản chính thức
    "cho_xac_minh",       # chờ xác minh thông tin (tồn kho, tài khoản, chứng nhận)
    "doi_qua_han",        # đổi/trả quá hạn chính sách
    "het_hang",           # phản đối do sản phẩm hết hàng
})
OBJECTION_MEANINGS: dict[str, str] = {
    "dat_qua": "khách phản đối giá đắt hơn đối thủ hoặc quá ngân sách",
    "so_sanh_gia": "khách muốn so sánh giá với nơi khác trước khi quyết định",
    "chua_ro_bao_hanh": "khách chưa rõ điều kiện hoặc mốc bắt đầu bảo hành",
    "chua_nhan_callback": "khách chưa nhận được cuộc gọi lại/lịch hẹn đã cam kết",
    "muon_chuyen_khoan": "khách chỉ muốn thanh toán chuyển khoản, cần tài khoản chính thức",
    "cho_xac_minh": "khách chờ xác minh thông tin (tồn kho, tài khoản, chứng nhận)",
    "doi_qua_han": "khách đổi/trả quá hạn chính sách",
    "het_hang": "khách phản đối vì sản phẩm hết hàng",
}

# Types are explicit; add keys deliberately rather than accepting arbitrary properties.
ENTITY_TYPES: dict[str, tuple[type, ...]] = {
    "blocker": (str,), "budget_vnd": (int,), "bulky_fee_vnd": (int,),
    "color": (str,), "competitor_price_vnd": (int,), "delivery_days": (int,),
    "exchange_fee_vnd": (int,), "has_children": (bool,), "in_stock": (bool,),
    "min_free_ship_vnd": (int,), "order_id": (str,), "payment": (str,), "phone": (str,),
    "price_vnd": (int,), "promo_expiry": (str,), "return_days": (int,),
    "room_area_m2": (int, float), "size_new": (int, str), "size_old": (int, str),
    "sku": (str,), "warranty_months": (int,),
}

ENTITY_RULES = """
Entity evidence comes from the words in each turn. Earlier turns may resolve a
reference or the meaning of a response, but must not supply unspoken attributes.
Only use keys listed below, with these exact JSON atom types:
""" + "\n".join(
    f"- {key}: {' or '.join(kind.__name__ for kind in kinds)}"
    for key, kinds in ENTITY_TYPES.items()
) + f"""
Canonical blocker values: {', '.join(sorted(BLOCKERS))}.
Canonical payment values: {', '.join(sorted(PAYMENTS))}.
Canonical color values: {', '.join(sorted(COLORS))}.
Use canonical labels: asking an ông xã/anh nhà is can hoi chong, asking a bà xã
is can hoi vo, and asking family without a specified relation is can hoi nguoi nha.
An earlier customer turn may establish the current motive: if the customer later
expresses hesitation in that context, label its blocker (for example, comparing
prices may resolve cân nhắc thêm as so sanh gia). Do not label an agent recap,
carry a resolved blocker forward, or infer one from a keyword alone.
Wanting to exchange size, stating a tight size, asking about exchange fees, stock,
or return eligibility are requests/information, NOT blockers. Do not label these
doi size or cho kiem tra ton kho by default. A customer explicitly saying they
will cân nhắc thêm before deciding is can can nhac them.
Amounts are integer VND, delivery_days/return_days are days, warranty_months is
months, room_area_m2 is square metres. has_children/in_stock are booleans.
return_days is the explicitly spoken exchange/return eligibility window: đổi,
đổi size/màu, trả or đổi trả all qualify. Do not interpret the English field name
as refund-return only. Do not use pickup, delivery or refund-processing times.
in_stock refers to the discussed sale product, not whether its promotional gift
is available. Do not transfer stock status between different objects.
Sizes are positive integers for shoe sizes or S/M/L/XL/XXL for clothing.
For clothing, spoken em/mờ and eo/e lờ resolve M and L in a sizing context.
English size may be pronounced sai; this phonetic syllable does not change the
meaning to the Vietnamese adjective wrong. Keep entity values canonical.
Preserve leading zeroes in phone. Extract order_id only if its full characters and
separators are unambiguous in the source; omit genuinely unclear phonetic codes
instead of inventing a canonical ID or guessing separators from CRM.
payment COD means paying on delivery; bank means bank transfer; momo/zalopay
mean those named wallets. A question about a method is not a chosen payment.
A shop listing available payment methods does not establish a chosen payment.
promo_expiry is YYYY-MM-DD. call_date may supply the missing year only if the
spoken date and context identify it; never invent a missing month/day.
delivery_days may use the explicit upper bound of a spoken delivery range.
Approximate point estimates (khoảng/tầm/chừng/ba chục mét vuông) still yield their
stated numeric value, as in BTC: tầm ba chục mét vuông becomes room_area_m2: 30.
Do not omit these just because they are estimates. Distinguish them from a one-
sided customer constraint (không quá/ít nhất), which is not an exact room area.
An explicitly stated product coverage rating is its numeric rated area.
Preserve exact spoken SKU/order identifiers, including leading zeroes in phone.
Resolve a product to a base SKU from an explicit same-call identity, including an
unambiguous later reference such as mẫu này or yêu cầu đổi cũ. Do not require name
repetition at every turn. If several products remain possible, omit the SKU.
Never use identity to enrich price, stock, gifts or other unspoken attributes.
Keep stated size and color separate; do not invent variant SKU suffixes.
min_free_ship_vnd is only the explicitly stated minimum order value for free
shipping; do not label shipping fees or payment limits as this threshold.
No nested objects, SKU-keyed values, arbitrary prose labels or unknown keys.
A key is a scalar or a non-empty list of distinct allowed atoms if several
values are mentioned in that turn. Omit absent information; never fill defaults.
"""



def _is_type(value: Any, allowed: tuple[type, ...]) -> bool:
    return any(type(value) is kind for kind in allowed)


def _validate_atom(key: str, value: Any) -> None:
    allowed = ENTITY_TYPES[key]
    if not _is_type(value, allowed):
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
    if key in {"delivery_days", "return_days", "warranty_months", "price_vnd", "budget_vnd", "competitor_price_vnd", "bulky_fee_vnd", "exchange_fee_vnd", "min_free_ship_vnd"} and value < 0:
        raise ValueError(f"{key} cannot be negative")
    if key == "room_area_m2" and (value <= 0 or (type(value) is float and not math.isfinite(value))):
        raise ValueError("room_area_m2 must be a finite positive number")


def validate_entities(value: Any) -> dict[str, Any]:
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


def aggregate_entities(turns: list[Any]) -> tuple[dict[str, Any], list[str]]:
    gathered: dict[str, list[Any]] = {}
    for turn in turns:
        entities = turn.get("entities", {}) if isinstance(turn, dict) else getattr(turn, "entities", None)
        if entities is None:
            continue
        for key, value in validate_entities(entities).items():
            values = value if isinstance(value, list) else [value]
            bucket = gathered.setdefault(key, [])
            for item in values:
                if not any(type(old) is type(item) and old == item for old in bucket):
                    bucket.append(item)
    aggregate = {key: values[0] if len(values) == 1 else values for key, values in gathered.items()}
    # The organisers list the multi-valued fields sorted ("price_vnd", "sku"), not in the order
    # they were first mentioned; it is a set of names, so one fixed order is the whole rule.
    return aggregate, sorted(key for key, values in gathered.items() if len(values) > 1)


__all__ = ["ENTITY_RULES", "aggregate_entities", "validate_entities",
           "BLOCKERS", "OBJECTIONS", "OBJECTION_MEANINGS", "PAYMENTS", "COLORS"]
