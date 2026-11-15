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
