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

