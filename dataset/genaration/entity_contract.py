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
PROMO_CONDITIONS = frozenset({"order_created_by_expiry", "minimum_order", "in_stock"})

# Types are explicit; add keys deliberately rather than accepting arbitrary properties.
ENTITY_TYPES: dict[str, tuple[type, ...]] = {
    "blocker": (str,), "budget_vnd": (int,), "bulky_fee_vnd": (int,),
    "color": (str,), "competitor_price_vnd": (int,), "delivery_days": (int,),
    "exchange_fee_vnd": (int,), "has_children": (bool,), "in_stock": (bool,),
    "min_free_ship_vnd": (int,), "order_id": (str,), "payment": (str,), "phone": (str,),
    "price_vnd": (int,), "promo_expiry": (str,), "return_days": (int,),
    "room_area_m2": (int, float), "size_new": (int, str), "size_old": (int, str),
    "sku": (str,), "warranty_months": (int,), "promo_gift": (str,),
    "promo_gift_quantity": (int,), "quantity": (int,), "promo_condition": (str,),
    "shipping_fee_vnd": (int,), "shipping_threshold_vnd": (int,), "payment_threshold_vnd": (int,),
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
Canonical promo_condition values: {', '.join(sorted(PROMO_CONDITIONS))}.
Different ways of expressing the same blocker must use the same canonical label:
asking an ông xã/anh nhà is can hoi chong, asking a bà xã is can hoi vo, asking
family without a specified relation is can hoi nguoi nha. A resolved blocker is
not a current blocker; never infer one just because its keyword appears.
blocker is a CUSTOMER'S explicitly expressed obstacle to deciding or proceeding,
not their intent, topic, complaint by itself, or the session's outcome.
Only label blocker on C turns that express a current obstacle. It may occur early
or late; do not move it to the closing turn and do not carry it to later turns.
Wanting to exchange size, stating a tight size, asking about exchange fees, stock,
or return eligibility are requests/information, NOT blockers. Do not label these
doi size, cho kiem tra ton kho, or can can nhac them by default.
cho kiem tra ton kho requires the customer to explicitly postpone a decision until
stock is confirmed. khong muon lap lai requires refusal to proceed because they
are being asked to repeat information, not a routine complaint.
An agent's restatement of a customer's obstacle does not create a blocker label.
Repeat a blocker only when that customer turn itself re-expresses the obstacle;
mere continuation of the same subject is not new blocker evidence.
Amounts are integer VND, delivery_days/return_days are days, warranty_months is
months, room_area_m2 is square metres. has_children/in_stock are booleans.
in_stock refers to the discussed sale product, not whether its promotional gift
is available. Do not transfer stock status between different objects.
Sizes are positive integers for shoe sizes or S/M/L/XL/XXL for clothing.
Preserve leading zeroes in phone and exact spoken characters of order_id.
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
promo_gift is the gift's short ordinary noun phrase, e.g. màng lọc, not an ID/SKU
or a whole promotional sentence. promo_gift_quantity is the spoken gift count;
quantity is the spoken product/order count. Do not assume either quantity is one.
promo_condition order_created_by_expiry means the order must be created by the
expiry, minimum_order means a stated minimum purchase is required, in_stock means
the offer requires availability. Do not infer conditions from receiving a benefit.
order_created_by_expiry requires deadline/offer-period wording in that turn;
an order created today being eligible is not by itself a stated deadline rule.
shipping_fee_vnd is a quoted shipping fee, shipping_threshold_vnd is a stated
shipping-policy order-value threshold, payment_threshold_vnd is a stated payment-
policy order-value threshold. These thresholds are not the order's price.
Use product_identity only to resolve a spoken product to an existing base SKU,
never to enrich price, stock, gift or any other unspoken fact. Keep stated size
and color separate; do not invent variant SKU suffixes. Omit unresolved identity.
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
    if key == "promo_condition" and value not in PROMO_CONDITIONS:
        raise ValueError(f"non-canonical promo condition: {value!r}")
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
    if key == "promo_gift" and (not value.strip() or value != " ".join(value.split())
                               or value.upper().startswith(("SKU-", "GIFT-"))):
        raise ValueError("promo_gift must be a spoken noun phrase, not an identifier")
    if key in {"quantity", "promo_gift_quantity", "delivery_days", "return_days", "warranty_months", "price_vnd", "budget_vnd", "competitor_price_vnd", "bulky_fee_vnd", "exchange_fee_vnd", "min_free_ship_vnd", "shipping_fee_vnd", "shipping_threshold_vnd", "payment_threshold_vnd"} and value < 0:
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
    return aggregate, [key for key, values in gathered.items() if len(values) > 1]


__all__ = ["ENTITY_RULES", "aggregate_entities", "validate_entities"]
