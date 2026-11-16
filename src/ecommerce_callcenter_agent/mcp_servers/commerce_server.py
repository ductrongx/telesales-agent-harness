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
from typing_extensions import TypedDict

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import ConfigDict, Field

LOGGER = logging.getLogger(__name__)


class QuoteOrderLine(TypedDict):
    __pydantic_config__ = ConfigDict(extra="forbid", strict=True)

    sku: Annotated[str, Field(min_length=1, pattern=r"\S", description="Product SKU")]
    qty: Annotated[int, Field(ge=1, description="Positive integer quantity")]


class PricedOrderLine(TypedDict):
    __pydantic_config__ = ConfigDict(extra="forbid", strict=True)

    sku: Annotated[str, Field(min_length=1, pattern=r"\S", description="Product SKU")]
    qty: Annotated[int, Field(ge=1, description="Positive integer quantity")]
    price_vnd: Annotated[int, Field(ge=0, description="Quoted per-unit price in VND")]
SERVER_NAME = "commerce"

#: MCP published name -> BTC business name used by the scorer and the trace.
BUSINESS: dict[str, str] = {
    "crm_get_customer": "crm.get_customer",
    "catalog_search": "catalog.search",
    "inventory_check": "inventory.check",
    "pricing_get_quote": "pricing.get_quote",
    "pricing_quote_order": "pricing.quote_order",
    "order_create": "order.create",
    "order_status": "order.status",
    "order_update": "order.update",
    "schedule_callback": "schedule.callback",
    "handoff_transfer": "handoff.transfer",
    "session_bind_call": "session.bind_call",
    "session_end_call": "session.end_call",
}

#: Evaluation-only scenario setup is callable only from the trusted host.
EVAL_FIXTURES = os.environ.get("COMMERCE_EVAL_FIXTURES") == "1"
if EVAL_FIXTURES:
    BUSINESS.update({
        "evaluation_begin_scenario": "evaluation.begin_scenario",
        "evaluation_seed_history": "evaluation.seed_history",
    })

#: Tools the model must never see in their tool list.
#:
#: ``session_bind_call`` is here because it is what authorization rests on: if the model could
#: call it, it could name whichever customer it liked and every ownership check below would be
#: decoration. The MCP client refuses a trusted tool without a host-built ``TrustedContext``.
TRUSTED: frozenset[str] = frozenset(
    {"crm_get_customer", "session_bind_call", "session_end_call",
     "evaluation_begin_scenario", "evaluation_seed_history"}
    if EVAL_FIXTURES else {"crm_get_customer", "session_bind_call", "session_end_call"}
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
        # A new scenario is a new caller: no identity and no ownership record carries over.
        reset_identity_state()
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


# ----------------------------------------------------------------------- authorization
#
# Object-level authorization for the order tools. Previously the only ownership check lived in
# the agent's tool node, so it protected the orchestrated path and nothing else: calling this
# server directly returned any order by id, and updated it. A control that lives in the caller
# is not a control.
#
# Identity is never a tool argument. ``customer_phone`` is one, and an argument is whatever the
# caller typed -- the old parameter description called it "trusted host-resolved" and that was
# an assumption, not a guarantee. The verified customer is held here instead, set only through
# ``session_bind_call``, which is a trusted tool the model never sees and which resolves the
# identifiers the gateway observed against CRM itself. A caller cannot assert who it is; it can
# only present what it has.

#: The customer this connection has been verified as, or None when nobody has been verified.
_SESSION: dict[str, Any] | None = None

#: order_id -> owning customer_id for orders created in this process. BTC's ``_ORDERS`` records
#: only a phone, and a phone can belong to two people, so the owner is recorded at creation from
#: the verified binding rather than inferred from a phone afterwards.
_ORDER_OWNER: dict[str, str] = {}

#: Process-local audit of refused access: reproducible evidence that a denial happened and why.
#: Never model-visible and never part of a tool result.
_DENIALS: list[dict[str, Any]] = []


def _identify(phone: str | None = None, zalo_id: str | None = None,
              fb_id: str | None = None) -> list[dict[str, Any]]:
    """CRM records matching *every* identifier supplied.

    Read straight from the CRM store rather than through ``BTC.crm_get_customer``, for two
    reasons: that tool combines identifiers with OR, and an identity is an AND of what the
    caller presented; and its ambiguous shape omits the phone, which authorization needs. The
    AND is what lets a second identifier narrow a phone two customers share.
    """
    supplied = {"phone": phone, "zalo_id": zalo_id, "fb_id": fb_id}
    supplied = {key: value.strip() for key, value in supplied.items()
                if isinstance(value, str) and value.strip()}
    if not supplied:
        raise ToolError("invalid_argument: provide at least one of phone, zalo_id, fb_id")
    return [customer for customer in BTC.CRM
            if all(customer.get(key) == value for key, value in supplied.items())]


def reset_identity_state() -> None:
    """Forget the verified customer and who owns what.

    What a new scenario, run or arm must do, factored out of the evaluation tool so the
    guarantee can be exercised without publishing the trusted fixture endpoints: the server
    process outlives all three, so nothing may carry across.
    """
    global _SESSION
    _SESSION = None
    _ORDER_OWNER.clear()
    _DENIALS.clear()


def _deny(reason: str, order_id: str | None = None) -> None:
    """Record a refusal. Server-side only, so it can say what a refusal must not tell a caller."""
    record = {"reason": reason, "order_id": order_id,
              "customer_id": (_SESSION or {}).get("customer_id")}
    _DENIALS.append(record)
    LOGGER.warning("commerce authorization denied: %s", record)


def _verified() -> dict[str, Any]:
    """The verified customer, or refuse. Fail closed: no binding is not a permissive default."""
    if _SESSION is None:
        _deny("no_verified_identity")
        raise ToolError("unauthorized: no verified customer identity for this call")
    return _SESSION


def _owner_of(order_id: str) -> str | None:
    """The customer_id owning an order, or None when ownership cannot be established.

    Two stores, two authorities: an order this process created carries the customer it was
    created for, and a seeded order is owned by the CRM record that holds it. When neither
    answers -- an order from some other source, or one whose only link is a phone two customers
    share -- the owner is unknown, and the caller below refuses rather than guesses.
    """
    runtime = BTC._ORDERS.get(order_id)
    if isinstance(runtime, dict):
        # The recorded owner counts only while the order it describes still exists. Ids restart
        # at OD600001 every time the runtime store is cleared, so a record that outlived its
        # order would hand the next scenario's OD600001 to the previous scenario's customer.
        recorded = _ORDER_OWNER.get(order_id)
        if recorded is not None:
            return recorded
        matches = [c for c in BTC.CRM if c.get("phone") == runtime.get("customer_phone")]
        if len(matches) == 1:
            return matches[0].get("customer_id")
        return None
    for customer in BTC.CRM:
        for order in customer.get("orders") or []:
            if order.get("order_id") == order_id:
                return customer.get("customer_id")
    return None


def _owned_phone(customer_phone: str, session: dict[str, Any]) -> str:
    """The bound phone, refusing an argument that names somebody else."""
    if customer_phone.strip() != session.get("phone"):
        _deny("phone_not_bound")
        raise ToolError("unauthorized: the supplied customer_phone is not the verified customer")
    return session["phone"]


def _consistent_phone(customer_phone: str | None) -> str | None:
    """Refuse a phone that contradicts the binding, without requiring one.

    For the phone-conditioned tools that are not object lookups: a quote, a callback. They must
    serve a caller nobody has identified -- an anonymous enquiry still deserves a price -- so an
    absent binding is not refused here. But once a customer *is* verified, a call naming a
    different one is the forged-argument case again, and promotion eligibility is that
    customer's data.
    """
    if customer_phone is None or not str(customer_phone).strip():
        return customer_phone
    if _SESSION is not None and customer_phone.strip() != _SESSION.get("phone"):
        _deny("phone_not_bound")
        raise ToolError("unauthorized: the supplied customer_phone is not the verified customer")
    return customer_phone


@mcp.tool(
    name="session_bind_call",
    description=(
        "TRUSTED PATH ONLY. Bind this connection to the customer the gateway observed, by the "
        "channel identifiers it actually holds. The server resolves them against CRM itself and "
        "binds only on a unique match: an unknown or still-ambiguous caller binds nobody, and "
        "the order tools then refuse. Returns {bound:false, reason} or {bound:true, customer_id}."
    ),
    meta={"visibility": "trusted", "business_name": "session.bind_call"},
    tags={"trusted", "identity"},
)
def session_bind_call(
    phone: Annotated[str | None, Field(description="Observed caller phone number")] = None,
    zalo_id: Annotated[str | None, Field(description="Observed Zalo channel identity")] = None,
    fb_id: Annotated[str | None, Field(description="Observed Facebook channel identity")] = None,
) -> dict[str, Any]:
    global _SESSION
    matches = _identify(phone=phone, zalo_id=zalo_id, fb_id=fb_id)
    if not matches:
        _SESSION = None
        _deny("bind_not_found")
        return {"bound": False, "reason": "not_found"}
    if len(matches) > 1:
        # One phone, several people. Who is calling is not yet established, so nothing is bound.
        _SESSION = None
        _deny("bind_ambiguous")
        return {"bound": False, "reason": "ambiguous", "candidates": len(matches)}
    record = matches[0]
    _SESSION = {"customer_id": record.get("customer_id"), "phone": record.get("phone")}
    LOGGER.info("commerce session bound to %s", record.get("customer_id"))
    return {"bound": True, "customer_id": record.get("customer_id")}


@mcp.tool(
    name="session_end_call",
    description=(
        "TRUSTED PATH ONLY. Drop the verified identity bound to this connection, so no identity "
        "carries into the next call, scenario, run or arm."
    ),
    meta={"visibility": "trusted", "business_name": "session.end_call"},
    tags={"trusted", "identity"},
)
def session_end_call() -> dict[str, Any]:
    global _SESSION
    _SESSION = None
    return {"bound": False}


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


def _searchable_corpus() -> str:
    """Every word ``catalog.search`` can actually match, as one lowercased blob.

    Mirrors the fields the BTC mock concatenates -- name, brand, category, sku -- so
    this stays a statement about that index rather than a second opinion about it.
    Variant colour and size are deliberately absent: the mock does not search them,
    which is the whole reason an attribute term cannot match.
    """
    products = getattr(BTC, "PRODUCTS", []) or []
    return " ".join(
        f"{p.get('name', '')} {p.get('brand', '')} {p.get('category', '')} {p.get('sku', '')}"
        for p in products
    ).lower()


def _attribute_vocabulary() -> frozenset[str]:
    """Variant colours and sizes, accent-folded, from across the catalog."""
    from ecommerce_callcenter_agent.agent.working import normalise

    words: set[str] = set()
    for product in getattr(BTC, "PRODUCTS", []) or []:
        for variant in product.get("variants") or []:
            colour, size = variant.get("color"), variant.get("size")
            if isinstance(colour, str) and colour.strip():
                words.add(normalise(colour))
            if size is not None:
                words.add(str(size).lower())
    return frozenset(words)


def unmatchable_terms(query: str | None) -> tuple[str, ...]:
    """Query terms that are variant attributes, which the index does not cover.

    Matching is token-AND, so one such term guarantees an empty result for every
    product. Naming them turns a dead end into something the caller can act on: drop
    them and filter ``variants`` instead.

    Restricted to *known attribute values* rather than to any unindexed word, which a
    first version got wrong. "Not in the index" is equally true of a product that does
    not exist, so annotating every unmatched token would have erased the one
    distinction worth keeping -- that an empty result might really mean "not carried".
    Accent-folded, because the catalog stores "trang" while a customer says "trắng",
    and the index does no folding of its own.
    """
    if not query or not query.strip():
        return ()
    from ecommerce_callcenter_agent.agent.working import normalise

    corpus = _searchable_corpus()
    vocabulary = _attribute_vocabulary()
    return tuple(term for term in query.lower().split()
                 if term not in corpus and normalise(term) in vocabulary)


def known_categories() -> tuple[str, ...]:
    """Every category value in the catalog, which is what a prefix is matched against."""
    return tuple(sorted({
        str(p.get("category") or "")
        for p in (getattr(BTC, "PRODUCTS", []) or []) if p.get("category")
    }))


def category_matches(category: str | None) -> bool:
    """Whether this value is a prefix of any real category."""
    if not category:
        return True
    return any(name.startswith(category) for name in known_categories())


def category_suggestions(category: str | None, limit: int = 8) -> tuple[str, ...]:
    """Real categories containing the attempted term, else the top-level prefixes.

    The agent passed "giay" and "sneaker"; the catalog holds "thoi-trang/giay", so the
    term it wanted is in there as a *segment* and not as a prefix. Offering the real
    values turns a guaranteed miss into one retry rather than a conclusion.

    When the term matches nothing, the top-level prefixes are offered instead of the
    whole list: they are the useful answer and they stay short. A truncated list of
    full paths was worse than useless -- with ten categories and a cap of five, every
    suggestion came from one half of the catalog.
    """
    names = known_categories()
    if category:
        hit = tuple(name for name in names if category.lower() in name.lower())
        if hit:
            return hit[:limit]
    roots = tuple(sorted({name.split("/", 1)[0] for name in names}))
    return roots[:limit]


@mcp.tool(
    name="catalog_search",
    description=(
        "Search the product catalog. Matching is token-AND substring over name, brand, category and "
        "SKU, lowercased and WITHOUT accent folding, so an accented query and its unaccented form "
        "behave differently. 'items' is truncated to 20 entries while 'total' reports the full "
        "number of matches, so total may exceed the list returned. Discontinued products are hidden "
        "unless you pass their exact sku, which is the only way to learn a product is discontinued. "
        "Returns no error for a miss: an unmatched query gives items:[] and total:0. "
        "Variant colour and size are NOT searchable -- they live on each item's "
        "'variants', not in the indexed text -- so putting a colour or size in 'query' "
        "guarantees an empty result. To reach a variant: search the product name alone, "
        "pick the entry from 'variants', then call inventory.check on its variant_sku. "
        "When a miss was caused by unsearchable terms the result names them in "
        "'unmatchable_terms'; an empty result WITHOUT that field is the only kind that "
        "suggests the product may genuinely not be carried, and even then confirm by "
        "searching its exact sku WITH NO OTHER ARGUMENT -- filters are conjunctive, so "
        "a sku probe that also carries query/category/price proves nothing when empty. "
        "'category' must be a PREFIX of a product category (for example 'thoi-trang', "
        "not 'giay' or 'sneaker'); a value that is not a prefix of any empties the "
        "result and the response then carries 'unmatched_category' and "
        "'category_suggestions'. Not finding a sku here is not the same as having none "
        "in stock: only inventory.check answers stock. On such a miss the response "
        "carries 'miss_reason' and 'retry_with': these are instructions for your next "
        "tool call and must never be read out or described to the customer."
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
    result = public(
        BTC.catalog_search(
            query=query,
            category=category,
            sku=sku,
            max_price_vnd=max_price_vnd,
            min_room_area_m2=min_room_area_m2,
        )
    )
    # Additive, and only on a miss a term explains. The agent read an empty result as
    # "no such product" and told a customer so, twice, about variants holding 5 and 9
    # units -- because nothing in the response distinguished that from "those words are
    # not in the index". items and total keep their documented meaning, and the BTC mock
    # is untouched: the terms are computed here, from the same fields it indexes.
    if isinstance(result, dict) and not result.get("items"):
        # Filters are conjunctive, so a category that is not a prefix of anything
        # empties the result whatever else was asked. The agent read one such miss as
        # proof a stocked variant did not exist, having passed category="giay" while
        # the catalog holds "thoi-trang/giay".
        # Expressed as codes and arguments, not prose. An earlier version wrote an
        # English sentence here and the agent paraphrased it to the customer -- "mau xam
        # la thuoc tinh bien the khong nam trong tim kiem van ban" -- turning internal
        # tool guidance into dialogue. A retry instruction shaped like arguments is read
        # as something to do, not as something to say.
        if not category_matches(category):
            result["unmatched_category"] = category
            result["category_suggestions"] = list(category_suggestions(category))
            result["miss_reason"] = "category_not_a_prefix"
            result["retry_with"] = {"category": None}
        unmatchable = unmatchable_terms(query)
        if unmatchable:
            result["unmatchable_terms"] = list(unmatchable)
            result["miss_reason"] = "attribute_terms_not_indexed"
            result["retry_with"] = {
                "query": " ".join(term for term in (query or "").split()
                                  if term not in unmatchable),
                "then": "pick variant from items[].variants, call inventory.check(variant_sku)",
            }
    return result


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
            customer_phone=_consistent_phone(customer_phone),
            address=address,
            basket_skus=basket_skus,
        )
    )


@mcp.tool(
    name="pricing_quote_order",
    description=(
        "Quote every unit in a multi-line order on the supplied business date. "
        "Returns BTC's per-unit `units` and total; preserve separate unit prices, including "
        "multiple units of the same SKU. Never calculate or merge these prices."
    ),
    meta={"visibility": "model_safe", "business_name": "pricing.quote_order"},
    tags={"model_safe", "pricing"},
)
def pricing_quote_order(
    lines: Annotated[
        list[QuoteOrderLine],
        Field(description="Order lines, each with sku and positive integer qty", min_length=1),
    ],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD from call_date")],
    customer_phone: Annotated[str | None, Field(description="Trusted host-resolved customer phone")] = None,
    address: Annotated[str | None, Field(description="Delivery address, for regional promotions")] = None,
) -> dict[str, Any]:
    if not lines:
        raise ToolError("invalid_argument: lines must contain at least one item")
    clean_lines = []
    for line in lines:
        if not isinstance(line, dict) or set(line) - {"sku", "qty"}:
            raise ToolError("invalid_argument: each line must contain only sku and qty")
        sku, qty = line.get("sku"), line.get("qty")
        if not isinstance(sku, str) or not sku.strip():
            raise ToolError("invalid_argument: sku must be non-blank")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise ToolError("invalid_argument: qty must be a positive integer")
        clean_lines.append({"sku": sku.strip(), "qty": qty})
    return public(BTC.pricing_quote_order(
        clean_lines, on=business_date(on),
        customer_phone=_consistent_phone(customer_phone), address=address,
    ))

@mcp.tool(
    name="order_create",
    description=(
        "Create an order from either legacy sku/price_vnd/qty arguments or explicit lines "
        "[{sku,qty,price_vnd}]. Each line price is its quoted per-unit amount. BTC owns stock, "
        "promotions, prices and COD limits; business errors are returned unchanged."
    ),
    meta={"visibility": "model_safe", "business_name": "order.create"},
    tags={"model_safe", "orders"},
)
def order_create(
    customer_phone: Annotated[str, Field(description="Trusted host-resolved customer phone")],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD from call_date")],
    sku: Annotated[str | None, Field(description="Legacy single-SKU argument")] = None,
    price_vnd: Annotated[int | None, Field(description="Legacy quoted unit price", ge=0)] = None,
    qty: Annotated[int, Field(description="Legacy unit count", ge=1)] = 1,
    lines: Annotated[list[PricedOrderLine] | None, Field(description="Explicit priced order lines")] = None,
    promo_code: Annotated[str | None, Field(description="Promotion code")] = None,
    payment: Annotated[
        str, Field(description="Payment method: COD, bank, momo, or zalopay",
                   pattern="^(COD|bank|momo|zalopay)$"),
    ] = "COD",
    address: Annotated[str | None, Field(description="Delivery address")] = None,
    basket_skus: Annotated[list[str] | None, Field(description="Other skus in this order")] = None,
) -> dict[str, Any]:
    session = _verified()
    phone = _owned_phone(non_blank(customer_phone, "customer_phone"), session)
    date_value = business_date(on)
    if lines is not None:
        if not lines or sku is not None or price_vnd is not None:
            raise ToolError("invalid_argument: provide non-empty lines or legacy sku and price_vnd, not both")
        clean = []
        for line in lines:
            if not isinstance(line, dict) or set(line) != {"sku", "qty", "price_vnd"}:
                raise ToolError("invalid_argument: each line requires exactly sku, qty, and price_vnd")
            item_sku, item_qty, item_price = line["sku"], line["qty"], line["price_vnd"]
            if not isinstance(item_sku, str) or not item_sku.strip():
                raise ToolError("invalid_argument: sku must be non-blank")
            if isinstance(item_qty, bool) or not isinstance(item_qty, int) or item_qty < 1:
                raise ToolError("invalid_argument: qty must be a positive integer")
            if isinstance(item_price, bool) or not isinstance(item_price, int) or item_price < 0:
                raise ToolError("invalid_argument: price_vnd must be a non-negative integer")
            clean.append({"sku": item_sku.strip(), "qty": item_qty, "price_vnd": item_price})
        args = {"lines": clean}
    else:
        if sku is None or price_vnd is None:
            raise ToolError("invalid_argument: legacy order requires sku and price_vnd")
        args = {"sku": non_blank(sku, "sku"), "qty": qty, "price_vnd": price_vnd}
    created = public(BTC.order_create(
        customer_phone=phone, on=date_value, promo_code=promo_code, payment=payment,
        address=address, basket_skus=basket_skus, **args,
    ))
    # Record the owner now, from the verified binding. Afterwards the only link is a phone, and
    # a phone can belong to two people.
    new_id = created.get("order_id") if isinstance(created, dict) else None
    if isinstance(new_id, str) and new_id:
        _ORDER_OWNER[new_id] = session["customer_id"]
    return created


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
    session = _verified()
    by_id = bool(order_id and order_id.strip())
    by_phone = bool(customer_phone and customer_phone.strip())
    if not by_id and not by_phone:
        raise ToolError("invalid_argument: provide a non-blank order_id or customer_phone")
    if by_id and by_phone:
        # BTC combines selectors with OR, and an OR of two identities is not an identity.
        # Rejected rather than silently narrowed, so a caller cannot mean one thing and get
        # another.
        raise ToolError(
            "invalid_argument: ambiguous_selector -- supply order_id or customer_phone, not both")
    if by_id:
        wanted = non_blank(order_id, "order_id")
        if _owner_of(wanted) != session["customer_id"]:
            # Indistinguishable from an id that never existed: a refusal must not become an
            # oracle for which orders exist, or for whose they are.
            _deny("order_not_owned", wanted)
            return {"orders": []}
        return public(BTC.order_status(order_id=wanted))
    phone = _owned_phone(non_blank(customer_phone, "customer_phone"), session)
    found = public(BTC.order_status(customer_phone=phone))
    # BTC matches on the phone alone. Keep only what this customer owns, so a listing can never
    # widen to a namesake sharing the number even if binding rules later loosen.
    return {"orders": [order for order in found.get("orders") or []
                       if _owner_of(order.get("order_id")) == session["customer_id"]]}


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
    session = _verified()
    wanted = non_blank(order_id, "order_id")
    if _owner_of(wanted) != session["customer_id"]:
        # Refused before BTC is reached, so a denied update has no side effect at all: no
        # ticket, no exchange count, nothing for a later call to read back.
        _deny("order_not_owned", wanted)
        return {"error": "order_not_found"}
    return public(
        BTC.order_update(
            order_id=wanted,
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
            customer_phone=_consistent_phone(non_blank(customer_phone, "customer_phone")),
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
