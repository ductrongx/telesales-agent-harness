"""Promotion validity next to a quote: when each promotion the quote names runs.

The pricing tool reports which promotions apply, expired or were ineligible, but not their
dates. Asked "quà tặng đến hết hôm nào?", the agent had no
source and answered "em chưa có thông tin", although the public promotion catalogue says.
This adds, to a successful quote, the start and end date of every promotion the quote
names. Data only; nothing here decides a price.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ecommerce_callcenter_agent.catalog.search import DEFAULT_CATALOG

PROMOTIONS = Path(DEFAULT_CATALOG).with_name("promotions.json")


@lru_cache(maxsize=1)
def _catalogue() -> dict[str, dict]:
    if not PROMOTIONS.exists():
        return {}
    payload = json.loads(PROMOTIONS.read_text(encoding="utf-8"))
    rows = payload["promotions"] if isinstance(payload, dict) else payload
    return {row["promo_code"]: row for row in rows if isinstance(row, dict) and row.get("promo_code")}


def _codes(quote: dict) -> set[str]:
    codes = set()
    for key in ("applied_promos", "ineligible_promos", "not_applied_exclusive"):
        for item in quote.get(key) or []:
            code = item.get("promo_code") if isinstance(item, dict) else item
            if isinstance(code, str):
                codes.add(code)
    codes.update(code for code in quote.get("expired_promos") or [] if isinstance(code, str))
    for unit in quote.get("units") or []:
        if isinstance(unit, dict):
            codes |= _codes(unit)
    return codes


def with_validity(quote: dict, sku: str | None, on: str) -> dict:
    """The quote plus ``promo_validity`` for the promotions it names."""
    catalogue = _catalogue()
    if not catalogue or not isinstance(quote, dict):
        return quote
    validity = {code: {"start": catalogue[code].get("start"), "end": catalogue[code].get("end")}
                for code in sorted(_codes(quote)) if code in catalogue}
    enriched = dict(quote)
    if validity:
        enriched["promo_validity"] = validity
    # Promotions that have not started are deliberately not listed: a programme that is
    # not yet running is not announced, and the agent must not promise it.
    return enriched


def promo_applies_to(code: str, sku: str, category: str = "", *, include_wildcard: bool = False) -> bool:
    """Whether a catalog promotion code targets ``sku`` (or its ``category``)."""
    row = _catalogue().get(code)
    if not isinstance(row, dict):
        return False
    targets = row.get("applies_to") or []
    for target in targets:
        if target == "*":
            if include_wildcard:
                return True
            continue
        if target == sku:
            return True
        if isinstance(target, str) and target.startswith("category:") and category:
            if category.startswith(target.split(":", 1)[1]):
                return True
    return False



def gift_quote_focus(text: str, named: set[str], remembered: list[str]) -> str | None:
    """Resolve the purchased product for a gift enquiry, not the gift's retail SKU."""
    import re

    from ecommerce_callcenter_agent.agent.working import normalise

    flat = normalise(text)
    if not re.search(r"\b(?:qua|tang kem|chuong trinh tang)\b", flat):
        return None
    if not re.search(r"\b(?:ap dung|het han|tang|khuyen mai|chuong trinh|qua\s+(?:mang|loi|kem|tang))\b", flat):
        return None
    if re.search(r"\b(?:mua rieng|bao gia rieng|gia thay)\b", flat):
        return None
    gifts = [row for row in _catalogue().values() if row.get("type") == "gift"]
    targets = {sku for row in gifts for sku in row.get("applies_to") or [] if sku.startswith("SKU-")}
    explicit = named & targets
    if explicit:
        return next(iter(explicit)) if len(explicit) == 1 else None
    gift_skus = {row.get("gift_sku") for row in gifts}
    if named - gift_skus:
        return None
    candidates = set(remembered) & targets
    if named:
        matching = {sku for row in gifts if row.get("gift_sku") in named
                    for sku in row.get("applies_to") or []}
        candidates &= matching
    return next(iter(candidates)) if len(candidates) == 1 else None


def verified_gift_status(state: dict) -> str | None:
    """Render dated gift status only when the current quote identifies one gift offer."""
    from ecommerce_callcenter_agent.agent.checkout import gift_purchase_product, tool_events
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    text = current_customer_message(state)
    sku = gift_purchase_product(state, {sku for _, sku in product_mentions(text)})
    if not sku:
        return None
    event = next((record for record in reversed(tool_events(state))
                  if record["ok"] and record["name"] == "pricing_get_quote"
                  and record["data"].get("sku") == sku), None)
    if not event:
        return None
    quote = event["data"]
    catalogue = _catalogue()
    statuses = []
    for code in _codes(quote):
        row = catalogue.get(code) or {}
        if row.get("type") != "gift" or sku not in (row.get("applies_to") or []):
            continue
        end = row.get("end")
        if not isinstance(end, str) or len(end) != 10:
            continue
        day = end[8:10] + "/" + end[5:7]
        if end < state["call_date"]:
            statuses.append(f"Chương trình quà tặng đã hết hạn từ sau ngày {day} ạ.")
        elif any(isinstance(promo, dict) and promo.get("promo_code") == code
                 for promo in quote.get("applied_promos") or []):
            statuses.append(f"Chương trình quà tặng còn áp dụng đến hết ngày {day} ạ.")
    return statuses[0] if len(statuses) == 1 else None


def mentioned_promo_codes(text: str) -> list[str]:
    """Catalog promo codes named in text (including spoken digits like 'RUN mười' -> 'RUN-10')."""
    import re
    from ecommerce_callcenter_agent.evaluation.speech_rules import name_digits, normalize

    if not text:
        return []
    folded = normalize(name_digits(text))
    found: list[str] = []
    for code in _catalogue():
        parts = [re.escape(part) for part in code.lower().split("-") if part]
        if not parts:
            continue
        pattern = r"(?<![a-z0-9])" + r"[\s-]*".join(parts) + r"(?![a-z0-9])"
        if re.search(pattern, folded):
            found.append(code)
    return found

