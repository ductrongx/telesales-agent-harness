"""Commerce MCP server: publish the four BTC read tools over stdio.

Thin adapters only. The BTC reference module owns every business rule (price after promotions,
promotion conditions, stock by date); this module passes arguments, validates them, and strips
internal fields. It never recomputes a price and never writes to ``dataset/btc``.

Names: MCP publishes provider-safe identifiers because an OpenAI-compatible provider rejects a
dotted ``function.name``, while the BTC scorer matches dotted business names exactly. ``BUSINESS``
maps one to the other and is the single source of truth; the MCP client translates back when it
records a trace. See ``docs/COMMERCE_MCP_A1_A2_A3.md`` section 4.

stdout belongs to the JSON-RPC transport. Nothing here prints; logging goes to stderr.

"""
from __future__ import annotations

import importlib.util
import logging
import os
import sys
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

LOGGER = logging.getLogger(__name__)

SERVER_NAME = "commerce"

#: MCP published name -> BTC business name used by the scorer and the trace.
BUSINESS: dict[str, str] = {
    "crm_get_customer": "crm.get_customer",
    "catalog_search": "catalog.search",
    "inventory_check": "inventory.check",
    "pricing_get_quote": "pricing.get_quote",
}

#: Tools the model must never see in its tool list; callable only on the trusted identity path.
TRUSTED: frozenset[str] = frozenset({"crm_get_customer"})

#: Arguments the model must not supply itself; trusted callers inject them.
TRUSTED_ARGS: frozenset[str] = frozenset({"customer_phone"})

#: Environment variable that overrides where the BTC reference module is loaded from.
BTC_PATH_ENV = "BTC_MOCK_TOOLS_PATH"

_DEFAULT_BTC_PATH = (
    Path(__file__).resolve().parents[3] / "dataset" / "btc" / "eval" / "mock_tools.py"
)


def configure_logging() -> None:
    """Send every log record to stderr, so stdout carries only protocol frames."""
    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(os.environ.get("COMMERCE_MCP_LOG_LEVEL", "INFO"))


def btc_path() -> Path:
    override = os.environ.get(BTC_PATH_ENV)
    return Path(override).resolve() if override else _DEFAULT_BTC_PATH


def load_btc(path: Path | None = None) -> ModuleType:
    """Import the BTC reference module from an absolute path, exactly once per process.

    The module resolves its catalog directory from its own ``__file__``, so it is independent of
    the working directory but must be loaded by path rather than by package name.
    """
    target = (path or btc_path()).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"BTC reference module not found at {target}")
    spec = importlib.util.spec_from_file_location("ecca_btc_mock_tools", target)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load BTC reference module from {target}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    LOGGER.info("loaded BTC reference module from %s", target)
    return module


# Configure logging before anything else runs, so an import-time failure reports on stderr and
# never interleaves with a JSON-RPC frame on stdout.
configure_logging()

#: One runtime for the whole server lifetime. Module state (``_ORDERS`` and friends) stays live,
#: and ``crm_get_customer`` reads it, so the module is never reloaded per call.
BTC: ModuleType = load_btc()

mcp = FastMCP(SERVER_NAME)


def business_date(value: str, field: str = "on") -> str:
    """Accept only an exact ``YYYY-MM-DD`` calendar date, matching ``contracts.BusinessDate``."""
    text = value.strip()
    try:
        if date.fromisoformat(text).isoformat() != text:
            raise ValueError
    except ValueError:
        raise ToolError(
            f"invalid_argument: {field} must be a calendar date in YYYY-MM-DD form, got {value!r}"
        ) from None
    return text


def non_blank(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        raise ToolError(f"invalid_argument: {field} must not be blank")
    return text


def public(payload: Any) -> Any:
    """Drop internal fields before a result can become model-visible.

    Deny by default on a leading underscore rather than by naming one field, so a future BTC
    internal field is excluded without a code change. ``pricing.get_quote`` currently returns
    ``_internal_price_floor_vnd``, which must never reach the model or the trace.
    """
    if isinstance(payload, dict):
        return {k: public(v) for k, v in payload.items() if not str(k).startswith("_")}
    if isinstance(payload, list):
        return [public(item) for item in payload]
    return payload


@mcp.tool(
    name="crm_get_customer",
    description=(
        "TRUSTED PATH ONLY. Look up a customer by phone or channel identity and return the raw CRM "
        "record. Returns one of three shapes: {found:false}; or {found:true, ambiguous:true, "
        "candidates:[...]} when one phone belongs to several people, which carries the personal "
        "data of every candidate; or the full record with name, phone, identities, orders and "
        "sessions. The result is personal data and must not be placed in model context."
    ),
    meta={"visibility": "trusted", "business_name": "crm.get_customer"},
    tags={"trusted", "crm"},
)
def crm_get_customer(
    phone: Annotated[str | None, Field(description="Customer phone number")] = None,
    zalo_id: Annotated[str | None, Field(description="Zalo channel identity")] = None,
    fb_id: Annotated[str | None, Field(description="Facebook channel identity")] = None,
) -> dict[str, Any]:
    if phone is None and zalo_id is None and fb_id is None:
        raise ToolError("invalid_argument: provide at least one of phone, zalo_id, fb_id")
    # Raw, unsanitised: the trusted identity path genuinely needs the full record.
    return BTC.crm_get_customer(phone=phone, zalo_id=zalo_id, fb_id=fb_id)


@mcp.tool(
    name="catalog_search",
    description=(
        "Search the product catalog. Matching is token-AND substring over name, brand, category and "
        "SKU, lowercased and WITHOUT accent folding, so an accented query and its unaccented form "
        "behave differently. 'items' is truncated to 20 entries while 'total' reports the full "
        "number of matches, so total may exceed the list returned. Discontinued products are hidden "
        "unless you pass their exact sku, which is the only way to learn a product is discontinued. "
        "Returns no error for a miss: an unmatched query gives items:[] and total:0."
    ),
    meta={"visibility": "model_safe", "business_name": "catalog.search"},
    tags={"model_safe", "catalog"},
)
def catalog_search(
    query: Annotated[str | None, Field(description="Free-text terms, all must match")] = None,
    category: Annotated[str | None, Field(description="Category prefix, e.g. 'gia-dung'")] = None,
    sku: Annotated[str | None, Field(description="Exact sku or variant_sku")] = None,
    max_price_vnd: Annotated[int | None, Field(description="Maximum list price in VND", ge=0)] = None,
    min_room_area_m2: Annotated[int | None, Field(description="Minimum room area in m2", ge=0)] = None,
) -> dict[str, Any]:
    return public(
        BTC.catalog_search(
            query=query,
            category=category,
            sku=sku,
            max_price_vnd=max_price_vnd,
            min_room_area_m2=min_room_area_m2,
        )
    )


@mcp.tool(
    name="inventory_check",
    description=(
        "Check stock for a sku or variant_sku on a given business date. 'on' is required and must be "
        "the call date of the conversation, never today's machine date. Returns in_stock and qty; "
        "adds restock_expected when qty is 0 and a later delivery is scheduled; returns "
        "discontinued:true with successor_sku for a retired product; returns "
        "{'error':'unknown_sku'} for an unrecognised sku, which is a business answer rather than a "
        "failure. A date earlier than the first stock event yields the static catalog figure, not a "
        "historical level."
    ),
    meta={"visibility": "model_safe", "business_name": "inventory.check"},
    tags={"model_safe", "inventory"},
)
def inventory_check(
    sku: Annotated[str, Field(description="Product sku or variant_sku")],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD, taken from call_date")],
) -> dict[str, Any]:
    # `on` is required here on purpose: the BTC default would silently answer for 2026-10-15.
    return public(BTC.inventory_check(non_blank(sku, "sku"), on=business_date(on)))


@mcp.tool(
    name="pricing_get_quote",
    description=(
        "Final price for ONE unit of a sku on a business date, after the promotions in force. "
        "'on' is required and must be the call date. final_price_vnd is per unit and is NOT "
        "multiplied by qty; qty only decides whether a minimum-quantity promotion applies. Promotion "
        "outcomes are reported in four separate lists: applied_promos are in force; expired_promos "
        "ended before 'on'; ineligible_promos matched the product but failed a condition and carry a "
        "reason; not_applied_exclusive were eligible but less favourable than the one chosen. A "
        "promotion that has not started yet is omitted entirely and must not be mentioned. Returns "
        "{'error':'unknown_sku'} for an unrecognised sku. Prices are integer VND; never recompute "
        "them."
    ),
    meta={"visibility": "model_safe", "business_name": "pricing.get_quote"},
    tags={"model_safe", "pricing"},
)
def pricing_get_quote(
    sku: Annotated[str, Field(description="Product sku or variant_sku")],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD, taken from call_date")],
    qty: Annotated[int, Field(description="Units ordered; gates minimum-quantity promotions", ge=1)] = 1,
    customer_phone: Annotated[
        str | None,
        Field(
            description=(
                "Trusted callers only. Needed for promotions conditioned on a previous purchase or "
                "on one use per customer. The model must not supply this value."
            )
        ),
    ] = None,
    address: Annotated[
        str | None, Field(description="Delivery address, used to resolve a region promotion")
    ] = None,
    basket_skus: Annotated[
        list[str] | None, Field(description="Other skus in the same order, for second-item promotions")
    ] = None,
) -> dict[str, Any]:
    return public(
        BTC.pricing_get_quote(
            non_blank(sku, "sku"),
            on=business_date(on),
            qty=qty,
            customer_phone=customer_phone,
            address=address,
            basket_skus=basket_skus,
        )
    )


def main() -> None:
    LOGGER.info("serving %d read tools over stdio: %s", len(BUSINESS), ", ".join(sorted(BUSINESS)))
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
