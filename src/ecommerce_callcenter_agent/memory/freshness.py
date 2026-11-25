"""Live freshness checks for Call Brief (DIEU-CHINH-DE.md §6, huong-dan-do-latency.md rule 5).

When a returning customer is identified, episodic summaries and profile facts may be
precomputed from the prior session, but promo validity and inventory must be re-checked
at identification time and counted inside Call Brief latency.
"""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from typing import Any, Callable

LOGGER = logging.getLogger(__name__)
_REPO_ROOT = Path(__file__).resolve().parents[3]
_MOCK_TOOLS_PATH = _REPO_ROOT / "dataset" / "btc" / "eval" / "mock_tools.py"
_MOCK_MODULE: Any = None
_LOAD_ATTEMPTED = False


def _load_btc_tools() -> Any | None:
    """Lazily load the BTC reference commerce module (read-only lookup for Call Brief freshness)."""
    global _MOCK_MODULE, _LOAD_ATTEMPTED
    if _LOAD_ATTEMPTED:
        return _MOCK_MODULE
    _LOAD_ATTEMPTED = True
    if not _MOCK_TOOLS_PATH.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("_btc_brief_freshness_tools", _MOCK_TOOLS_PATH)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _MOCK_MODULE = module
    except Exception as exc:  # noqa: BLE001 - degrade gracefully if catalog unavailable
        LOGGER.warning("Could not load BTC tools for Call Brief freshness check: %s", exc)
        _MOCK_MODULE = None
    return _MOCK_MODULE


def _promo_is_active(promo_code: str, quote: dict[str, Any]) -> bool | None:
    if not isinstance(quote, dict) or quote.get("error"):
        return None
    code = promo_code.strip()
    if not code:
        return None
    if code in (quote.get("expired_promos") or []):
        return False
    applied = {item.get("promo_code") for item in (quote.get("applied_promos") or []) if isinstance(item, dict)}
    if code in applied or code in (quote.get("not_applied_exclusive") or []):
        return True
    ineligible = {item.get("promo_code") for item in (quote.get("ineligible_promos") or []) if isinstance(item, dict)}
    if code in ineligible:
        return False
    return False


def check_products_freshness(
    products_advised: list[dict[str, Any]],
    *,
    call_date: str,
    customer_phone: str | None = None,
    inventory_fn: Callable[..., dict[str, Any]] | None = None,
    quote_fn: Callable[..., dict[str, Any]] | None = None,
    max_skus: int = 5,
) -> list[str]:
    """Mutate ``products_advised`` in place with ``promo_still_active`` and return stale warnings."""
    if not products_advised:
        return []
    if inventory_fn is None or quote_fn is None:
        module = _load_btc_tools()
        if module is None:
            return []
        inventory_fn = inventory_fn or getattr(module, "inventory_check", None)
        quote_fn = quote_fn or getattr(module, "pricing_get_quote", None)
        if inventory_fn is None or quote_fn is None:
            return []

    inv_cache: dict[str, dict[str, Any]] = {}
    quote_cache: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    seen_warnings: set[str] = set()

    def add_warning(text: str) -> None:
        if text not in seen_warnings:
            seen_warnings.add(text)
            warnings.append(text)

    checked_skus: list[str] = []
    for entry in products_advised:
        sku = str(entry.get("sku") or "").strip()
        if not sku:
            continue
        if sku not in inv_cache:
            if len(checked_skus) >= max_skus:
                continue
            checked_skus.append(sku)
            try:
                inv_cache[sku] = inventory_fn(sku, on=call_date) or {}
            except Exception as exc:  # noqa: BLE001
                LOGGER.debug("Inventory freshness check failed for %s: %s", sku, exc)
                inv_cache[sku] = {}

        inv = inv_cache[sku]
        if inv.get("discontinued"):
            succ = inv.get("successor_sku")
            note = f" (thay thế: {succ})" if succ else ""
            add_warning(f"SKU {sku} đã ngừng bán{note}")
        elif inv.get("in_stock") is False and not inv.get("error"):
            restock = inv.get("restock_expected")
            note = f" (dự kiến về {restock})" if restock else ""
            add_warning(f"SKU {sku} hiện tạm hết hàng{note}")

        promo_code = entry.get("promo_code")
        if promo_code:
            if sku not in quote_cache:
                try:
                    quote_cache[sku] = quote_fn(sku, on=call_date, customer_phone=customer_phone) or {}
                except Exception as exc:  # noqa: BLE001
                    LOGGER.debug("Promo freshness check failed for %s: %s", sku, exc)
                    quote_cache[sku] = {}
            active = _promo_is_active(str(promo_code), quote_cache[sku])
            entry["promo_still_active"] = active
            if active is False:
                add_warning(f"Mã khuyến mãi {promo_code} cho {sku} đã hết hạn hoặc không còn áp dụng")

    return warnings
