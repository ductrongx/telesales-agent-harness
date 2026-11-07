"""Commerce MCP server: publish the four BTC read tools over stdio.

Thin adapters only. The BTC reference module owns every business rule (price after promotions,
promotion conditions, stock by date); this module passes arguments, validates them, and strips
internal fields. It never recomputes a price and never writes to ``dataset/btc``.
Evaluation mode additionally exposes two trusted host-only fixture setup tools. They mutate
only this process's CRM/runtime copies, not the dataset or agent memory.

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
from datetime import date, datetime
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
    "order_create": "order.create",
    "order_status": "order.status",
    "order_update": "order.update",
    "schedule_callback": "schedule.callback",
    "handoff_transfer": "handoff.transfer",
}

#: Evaluation-only scenario setup is callable only from the trusted host.
EVAL_FIXTURES = os.environ.get("COMMERCE_EVAL_FIXTURES") == "1"
if EVAL_FIXTURES:
    BUSINESS.update({
        "evaluation_begin_scenario": "evaluation.begin_scenario",
        "evaluation_seed_history": "evaluation.seed_history",
    })

#: Tools the model must never see in their tool list.
TRUSTED: frozenset[str] = frozenset(
    {"crm_get_customer", "evaluation_begin_scenario", "evaluation_seed_history"}
    if EVAL_FIXTURES else {"crm_get_customer"}
)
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
if EVAL_FIXTURES:
    from ecommerce_callcenter_agent.mcp_servers.crm_fixtures import FixtureManager

    FIXTURES = FixtureManager(BTC)

    @mcp.tool(
        name="evaluation_begin_scenario",
        description="Trusted evaluation setup: reset commerce runtime state for a scenario.",
        meta={"visibility": "trusted", "business_name": "evaluation.begin_scenario"},
        tags={"trusted", "evaluation"},
    )
    def evaluation_begin_scenario(
        scenario_id: Annotated[str, Field(description="Evaluation scenario identifier")],
    ) -> dict[str, Any]:
        return FIXTURES.begin_scenario(scenario_id)

    @mcp.tool(
        name="evaluation_seed_history",
        description="Trusted evaluation setup: seed CRM history; returns counts only.",
        meta={"visibility": "trusted", "business_name": "evaluation.seed_history"},
        tags={"trusted", "evaluation"},
    )
    def evaluation_seed_history(
        scenario_id: Annotated[str, Field(description="Active evaluation scenario identifier")],
        call_ref: Annotated[str, Field(description="Call identifier")],
        call_date: Annotated[str, Field(description="Call date YYYY-MM-DD")],
        customer: Annotated[dict[str, Any], Field(description="Existing CRM customer selector")],
        entries: Annotated[list[dict[str, Any]], Field(description="Raw CRM history entries")],
    ) -> dict[str, Any]:
        return FIXTURES.seed_history(
            scenario_id=scenario_id, call_ref=call_ref, call_date=call_date,
            customer=customer, entries=entries,
        )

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


@mcp.tool(
    name="order_create",
    description=(
        "Create an order using the conversation call_date as 'on'. price_vnd is the quoted unit "
        "price; qty multiplies it for the total. Business-result errors are not success. BTC owns "
        "stock, promotions, price and COD limits; order state is process-local."
    ),
    meta={"visibility": "model_safe", "business_name": "order.create"},
    tags={"model_safe", "orders"},
)
def order_create(
    customer_phone: Annotated[str, Field(description="Trusted host-resolved customer phone")],
    sku: Annotated[str, Field(description="Product sku or variant_sku")],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD from call_date")],
    price_vnd: Annotated[int, Field(description="Quoted unit price in VND", ge=0)],
    qty: Annotated[int, Field(description="Units ordered", ge=1)] = 1,
    promo_code: Annotated[str | None, Field(description="Promotion code")] = None,
    payment: Annotated[
        str, Field(description="Payment method: COD, bank, momo, or zalopay",
                   pattern="^(COD|bank|momo|zalopay)$"),
    ] = "COD",
    address: Annotated[str | None, Field(description="Delivery address")] = None,
    basket_skus: Annotated[list[str] | None, Field(description="Other skus in this order")] = None,
) -> dict[str, Any]:
    return public(
        BTC.order_create(
            customer_phone=non_blank(customer_phone, "customer_phone"),
            sku=non_blank(sku, "sku"),
            on=business_date(on),
            price_vnd=price_vnd,
            qty=qty,
            promo_code=promo_code,
            payment=payment,
            address=address,
            basket_skus=basket_skus,
        )
    )


@mcp.tool(
    name="order_status",
    description=(
        "Look up orders by order_id, customer_phone, or both. BTC combines supplied selectors with "
        "OR, so the host should use an owned exact order_id when resolving one order."
    ),
    meta={"visibility": "model_safe", "business_name": "order.status"},
    tags={"model_safe", "orders"},
)
def order_status(
    order_id: Annotated[str | None, Field(description="Order identifier")] = None,
    customer_phone: Annotated[str | None, Field(description="Trusted host-resolved customer phone")] = None,
) -> dict[str, Any]:
    if not (order_id and order_id.strip()) and not (customer_phone and customer_phone.strip()):
        raise ToolError("invalid_argument: provide a non-blank order_id or customer_phone")
    return public(
        BTC.order_status(
            order_id=non_blank(order_id, "order_id") if order_id else None,
            customer_phone=non_blank(customer_phone, "customer_phone") if customer_phone else None,
        )
    )


@mcp.tool(
    name="order_update",
    description=(
        "Request a BTC-supported order action using call_date as 'on'. BTC owns business errors; "
        "update_address only creates a ticket and does not actually change an address. Tickets and "
        "exchange history are process-local."
    ),
    meta={"visibility": "model_safe", "business_name": "order.update"},
    tags={"model_safe", "orders"},
)
def order_update(
    order_id: Annotated[str, Field(description="Order identifier")],
    action: Annotated[str, Field(description="exchange_size, exchange_product, return, or update_address")],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD from call_date")],
    new_variant_sku: Annotated[str | None, Field(description="Replacement variant sku for exchange")] = None,
    reason: Annotated[str | None, Field(description="Return reason")] = None,
) -> dict[str, Any]:
    return public(
        BTC.order_update(
            order_id=non_blank(order_id, "order_id"),
            action=action,
            on=business_date(on),
            new_variant_sku=new_variant_sku,
            reason=reason,
        )
    )


@mcp.tool(
    name="schedule_callback",
    description=(
        "Schedule a callback; BTC applies scheduling rules and returns the actual callback_at and "
        "moved_from when it adjusts the requested time. Tell the customer the returned callback_at. "
        "Callback state is process-local."
    ),
    meta={"visibility": "model_safe", "business_name": "schedule.callback"},
    tags={"model_safe", "callbacks"},
)
def schedule_callback(
    customer_phone: Annotated[str, Field(description="Trusted host-resolved customer phone")],
    callback_at: Annotated[str, Field(description="Requested ISO datetime")],
    note: Annotated[str | None, Field(description="Callback note")] = None,
) -> dict[str, Any]:
    try:
        datetime.fromisoformat(callback_at)
    except (TypeError, ValueError):
        raise ToolError("invalid_argument: callback_at must be an ISO datetime") from None
    return public(
        BTC.schedule_callback(
            customer_phone=non_blank(customer_phone, "customer_phone"),
            callback_at=callback_at,
            note=note,
        )
    )


@mcp.tool(
    name="handoff_transfer",
    description=(
        "Transfer a handoff brief. Required fields: customer_phone, customer_name, "
        "escalation_reason, conversation_summary, product_advised, price_quoted_vnd, open_questions, "
        "next_action, generated_at. The host supplies customer identity; provide other values from "
        "actual conversation data, never fabricate them. BTC reports missing fields. Tickets are "
        "process-local."
    ),
    meta={"visibility": "model_safe", "business_name": "handoff.transfer"},
    tags={"model_safe", "handoff"},
)
def handoff_transfer(
    brief: Annotated[dict[str, Any], Field(description="Handoff brief; BTC validates required fields")],
) -> dict[str, Any]:
    return public(BTC.handoff_transfer(brief))


def main() -> None:
    LOGGER.info("serving %d tools over stdio: %s", len(BUSINESS), ", ".join(sorted(BUSINESS)))
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
