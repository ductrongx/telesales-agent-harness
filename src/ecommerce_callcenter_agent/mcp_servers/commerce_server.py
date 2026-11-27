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
from datetime import date, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any
from uuid import uuid4
from typing_extensions import TypedDict

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import ConfigDict, Field

from ecommerce_callcenter_agent.mcp_servers.crm_overlay import CrmOverlay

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
    "crm_register_customer": "crm.register_customer",
    "catalog_search": "catalog.search",
    "inventory_check": "inventory.check",
    "pricing_get_quote": "pricing.get_quote",
    "pricing_quote_order": "pricing.quote_order",
    "order_create": "order.create",
    "order_status": "order.status",
    "order_update": "order.update",
    "callback_preview": "callback.preview",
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
    {"crm_get_customer", "crm_register_customer", "callback_preview",
     "evaluation_begin_scenario", "evaluation_seed_history"}
    if EVAL_FIXTURES else {"crm_get_customer", "crm_register_customer", "callback_preview"}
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

#: Callers whose phone is not in the CRM seed. RAM only; the seed always wins a lookup.
OVERLAY = CrmOverlay()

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
        customer: Annotated[
            dict[str, Any] | None,
            Field(description="Optional isolated synthetic customer identity for this scenario"),
        ] = None,
    ) -> dict[str, Any]:
        # Each scenario starts with no self-registered callers, like every other state.
        OVERLAY.reset()
        return FIXTURES.begin_scenario(scenario_id, customer)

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
    result = BTC.crm_get_customer(phone=phone, zalo_id=zalo_id, fb_id=fb_id)
    if result.get("found") is False:
        return _overlay_lookup(phone, zalo_id, fb_id)   # the seed always wins
    return result


def _overlay_lookup(phone: str | None, zalo_id: str | None, fb_id: str | None) -> dict[str, Any]:
    """The overlay's answer, in exactly the shape ``BTC.crm_get_customer`` returns."""
    records = OVERLAY.find(phone=phone, zalo_id=zalo_id, fb_id=fb_id)
    if not records:
        return {"found": False}
    record = records[0]   # register() refuses a shared identifier, so there is never a second
    return {"found": True, "ambiguous": False, "customer_id": record["customer_id"],
            "name": record["name"], "honorific": record["honorific"], "phone": record["phone"],
            "identities": {"zalo_id": record["zalo_id"], "fb_id": record["fb_id"]},
            "orders": [o for o in BTC._ORDERS.values() if o["customer_phone"] == record["phone"]],
            "sessions": []}


@mcp.tool(
    name="crm_register_customer",
    description=("TRUSTED PATH ONLY. Register a caller whose phone is not in the CRM. "
                 "Idempotent by phone."),
    meta={"visibility": "trusted", "business_name": "crm.register_customer"},
    tags={"trusted", "crm"},
)
def crm_register_customer(
    phone: Annotated[str, Field(description="Caller phone number")],
    channel: Annotated[str, Field(description="Channel the caller came through")],
    zalo_id: Annotated[str | None, Field(description="Zalo channel identity")] = None,
    fb_id: Annotated[str | None, Field(description="Facebook channel identity")] = None,
) -> dict[str, Any]:
    phone = non_blank(phone, "phone")
    if BTC.crm_get_customer(phone=phone).get("found"):
        raise ToolError("invalid_argument: phone_in_crm")
    try:
        OVERLAY.register(phone=phone, channel=channel, zalo_id=zalo_id, fb_id=fb_id)
    except ValueError as exc:
        raise ToolError(f"invalid_argument: {exc}") from exc
    return _overlay_lookup(phone, None, None)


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
        "Tìm sản phẩm trong catalog theo tên, hãng hoặc sku; lọc theo category (tiền tố như "
        "'gia-dung'), giá tối đa, diện tích phòng. Size và màu không tìm được bằng query: chúng nằm "
        "trong 'variants' của từng sản phẩm. Kết quả có attributes (thông số) và list_price_vnd "
        "(giá niêm yết, không phải giá bán hôm nay). Không thấy kết quả không có nghĩa là hết "
        "hàng; các trường miss_reason, retry_with là gợi ý cho lần tra tiếp, không đọc cho khách."
    ),
    meta={"visibility": "model_safe", "business_name": "catalog.search"},
    tags={"model_safe", "catalog"},
)
def catalog_search(
    query: Annotated[str | None, Field(description="Tên, hãng hoặc từ khoá sản phẩm (không ghi size, màu)")] = None,
    category: Annotated[str | None, Field(description="Tiền tố danh mục, ví dụ 'gia-dung'")] = None,
    sku: Annotated[str | None, Field(description="sku hoặc variant_sku chính xác")] = None,
    max_price_vnd: Annotated[int | None, Field(description="Giá niêm yết tối đa (VND)", ge=0)] = None,
    min_room_area_m2: Annotated[int | None, Field(description="Diện tích phòng tối thiểu (m²)", ge=0)] = None,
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
        "Tồn kho của một sku hoặc variant_sku vào ngày 'on' (= call_date). Trả in_stock, qty; "
        "restock_expected khi đang hết và có lịch về hàng; discontinued kèm successor_sku khi "
        "ngừng bán; error unknown_sku khi không có sku đó."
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
        "Giá bán cuối của MỘT đơn vị sku vào ngày 'on' (= call_date), sau khuyến mãi đang hiệu "
        "lực. final_price_vnd là giá một cái, không nhân qty (qty chỉ để xét khuyến mãi theo số "
        "lượng). applied_promos: đang áp dụng; expired_promos: đã hết hạn; ineligible_promos: "
        "không đủ điều kiện, có reason; not_applied_exclusive: đủ điều kiện nhưng không được "
        "chọn. promo_validity: hạn của từng mã. Khuyến mãi chưa bắt đầu không có trong kết quả "
        "và không được nhắc. Không tự tính lại giá."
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
    name="pricing_quote_order",
    description=(
        "Báo giá từng đơn vị của một đơn nhiều sản phẩm hoặc nhiều cái vào ngày 'on'. Trả units "
        "(giá từng cái, có thể khác nhau dù cùng sku) và total. Tạo đơn bằng đúng các đơn giá "
        "này; không tự cộng hay gộp."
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
        clean_lines, on=business_date(on), customer_phone=customer_phone, address=address,
    ))

@mcp.tool(
    name="order_create",
    description=(
        "Tạo đơn hàng. Một sản phẩm: sku, qty, price_vnd (đơn giá từ báo giá). Nhiều sản phẩm: "
        "lines [{sku, qty, price_vnd}] theo pricing_quote_order. Lỗi nghiệp vụ (hết hàng, quá "
        "hạn mức COD...) được trả nguyên văn."
    ),
    meta={"visibility": "model_safe", "business_name": "order.create"},
    tags={"model_safe", "orders"},
)
def order_create(
    customer_phone: Annotated[str, Field(description="Trusted host-resolved customer phone")],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD from call_date")],
    sku: Annotated[str | None, Field(description="sku của đơn một sản phẩm")] = None,
    price_vnd: Annotated[int | None, Field(description="Đơn giá từ báo giá", ge=0)] = None,
    qty: Annotated[int, Field(description="Số lượng", ge=1)] = 1,
    lines: Annotated[list[PricedOrderLine] | None, Field(description="Các dòng đơn khi có nhiều sản phẩm")] = None,
    promo_code: Annotated[str | None, Field(description="Promotion code")] = None,
    payment: Annotated[
        str, Field(description="Payment method: COD, bank, momo, or zalopay",
                   pattern="^(COD|bank|momo|zalopay)$"),
    ] = "COD",
    address: Annotated[str | None, Field(description="Delivery address")] = None,
    basket_skus: Annotated[list[str] | None, Field(description="Other skus in this order")] = None,
) -> dict[str, Any]:
    phone = non_blank(customer_phone, "customer_phone")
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
    return public(BTC.order_create(
        customer_phone=phone, on=date_value, promo_code=promo_code, payment=payment,
        address=address, basket_skus=basket_skus, **args,
    ))


@mcp.tool(
    name="order_status",
    description=(
        "Tra trạng thái đơn theo order_id của chính khách."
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
        "Thực hiện thay đổi trên một đơn đã có, ngày 'on' = call_date. update_address chỉ tạo "
        "yêu cầu đổi địa chỉ, chưa phải đã đổi."
    ),
    meta={"visibility": "model_safe", "business_name": "order.update"},
    tags={"model_safe", "orders"},
)
def order_update(
    order_id: Annotated[str, Field(description="Order identifier")],
    action: Annotated[str, Field(
        description="Exactly one of: exchange_size (same product, other size/colour variant), "
                    "exchange_product, return, update_address",
        pattern="^(exchange_size|exchange_product|return|update_address)$")],
    on: Annotated[str, Field(description="Business date YYYY-MM-DD from call_date")],
    new_variant_sku: Annotated[str | None, Field(description="Replacement variant sku for exchange")] = None,
    reason: Annotated[str | None, Field(description="Return reason")] = None,
) -> dict[str, Any]:
    result = BTC.order_update(
        order_id=non_blank(order_id, "order_id"),
        action=action,
        on=business_date(on),
        new_variant_sku=new_variant_sku,
        reason=reason,
    )
    if action == "update_address" and reason and not result.get("error"):
        # The mock returns the ticket it recorded. Keep the supplied address on that
        # ticket without representing the shipping address on the order as changed.
        result.update({"address": reason, "status": "requested"})
    return public(result)


@mcp.tool(
    name="callback_preview",
    description="Trusted read of the callback time the commerce backend would schedule.",
    meta={"visibility": "trusted", "business_name": "callback.preview"},
    tags={"trusted", "callbacks"},
)
def callback_preview(callback_at: str) -> dict[str, str | None]:
    """Mirror the BTC scheduling calendar without creating a callback."""
    if not EVAL_FIXTURES:
        from ecommerce_callcenter_agent.callback_rules import check_callback_time

        try:
            decision = check_callback_time(callback_at)
        except ValueError:
            raise ToolError("invalid_argument: callback_at must be a local YYYY-MM-DDTHH:MM moment") from None
        return {"callback_at": decision.callback_at, "reason_code": decision.reason_code, "reason": decision.reason}
    scheduled = datetime.fromisoformat(callback_at)
    while scheduled.date().isoformat() in BTC.HOLIDAYS or (
            scheduled.weekday() == 6 and not 9 <= scheduled.hour < 18):
        scheduled = (scheduled + timedelta(days=1)).replace(hour=max(scheduled.hour, 8))
    if not 8 <= scheduled.hour < 21:
        scheduled = scheduled.replace(hour=8, minute=0)
    return {"callback_at": scheduled.isoformat(timespec="minutes")}


@mcp.tool(
    name="schedule_callback",
    description=(
        "Hẹn gọi lại khách. callback_at là ngày giờ khách muốn, dạng YYYY-MM-DDTHH:MM, ngày lấy "
        "từ calendar. Shop có thể dời giờ theo quy định; kết quả trả callback_at thật (và "
        "moved_from nếu đã dời): báo khách đúng giờ đó."
    ),
    meta={"visibility": "model_safe", "business_name": "schedule.callback"},
    tags={"model_safe", "callbacks"},
)
def schedule_callback(
    customer_phone: Annotated[str, Field(description="Trusted host-resolved customer phone")],
    callback_at: Annotated[str, Field(description="Ngày giờ hẹn YYYY-MM-DDTHH:MM")],
    note: Annotated[str | None, Field(description="Callback note")] = None,
    exact_time: Annotated[bool, Field(description="Reject instead of moving an unavailable time")] = False,
) -> dict[str, Any]:
    try:
        if EVAL_FIXTURES:
            requested = datetime.fromisoformat(callback_at).isoformat(timespec="minutes")
        else:
            from ecommerce_callcenter_agent.callback_rules import parse, stamp

            requested = stamp(parse(callback_at))
    except (TypeError, ValueError):
        raise ToolError("invalid_argument: callback_at must be an ISO datetime") from None
    if exact_time and (preview := callback_preview(requested))["callback_at"] != requested:
        return {"error": "callback_time_requires_confirmation", "proposed_callback_at": preview["callback_at"],
                **{key: preview[key] for key in ("reason_code", "reason") if key in preview}}
    phone = non_blank(customer_phone, "customer_phone")
    if EVAL_FIXTURES:
        return public(BTC.schedule_callback(
            customer_phone=phone, callback_at=callback_at, note=note))
    return public(callback_live(customer_phone=phone, callback_at=callback_at, note=note))


def callback_live(*, customer_phone: str, callback_at: str, note: str | None) -> dict[str, Any]:
    """Lịch hẹn ngoài môi trường đánh giá: cùng đầu vào và đầu ra với bản của BTC.

    Sổ lịch là của chat host, hệt như hàng đợi nhân viên: host đọc kết quả này từ state của
    Agent rồi lưu vào database của chính nó, nên ở đây không cần biết tới host. Việc duy
    nhất phải làm cho đúng là giờ hẹn: luật giờ gọi (LN-01/LN-02) nằm ở một chỗ dùng chung,
    không chép lại, và ``moved_from`` phải nói đúng giờ khách đã hẹn để Agent báo lại.
    """
    from ecommerce_callcenter_agent.callback_rules import shift_into_hours

    try:
        at, moved_from, reasons = shift_into_hours(callback_at)
    except ValueError as error:
        raise ToolError(f"invalid_argument: callback_at {error}") from None
    return {
        # Duy nhất qua các lần khởi động lại: host từ chối hai mã cho cùng một cuộc hẹn.
        "callback_id": f"CB-{uuid4().hex[:12]}",
        "customer_phone": customer_phone,
        "callback_at": at,
        "moved_from": moved_from,
        "move_reason": "; ".join(reasons) or None,
        "note": note,
    }


@mcp.tool(
    name="handoff_transfer",
    description=(
        "Gửi yêu cầu chuyển nhân viên kèm brief: escalation_reason, conversation_summary, "
        "product_advised, price_quoted_vnd, open_questions, next_action, generated_at. Viết từ "
        "chính cuộc gọi, không bịa; trường thiếu sẽ được báo lại. Thành công nghĩa là yêu cầu đã "
        "vào hàng chờ, chưa phải nhân viên đã nhận."
    ),
    meta={"visibility": "model_safe", "business_name": "handoff.transfer"},
    tags={"model_safe", "handoff"},
)
def handoff_transfer(
    brief: Annotated[dict[str, Any], Field(description="Brief chuyển nhân viên")],
) -> dict[str, Any]:
    if EVAL_FIXTURES:
        return public(BTC.handoff_transfer(brief))
    return public(handoff_live(brief))


def handoff_live(brief: dict[str, Any]) -> dict[str, Any]:
    """The ticket outside evaluation: same input and output as BTC's reference.

    The staff queue itself is the chat host's: it reads this ticket from the agent's state
    and stores the case in its own database, so nothing here needs the host. A real
    helpdesk call, when there is one, belongs here and keeps this result shape.
    """
    missing = [key for key in BTC.REQUIRED_BRIEF if key not in brief]
    if missing:
        return {"error": "brief_invalid", "missing": missing}
    # Unique across restarts: the host refuses a second ticket id for the same case.
    return {"ticket_id": f"HO-{uuid4().hex[:12]}", "status": "queued", "brief_ok": True}


def main() -> None:
    LOGGER.info("serving %d tools over stdio: %s", len(BUSINESS), ", ".join(sorted(BUSINESS)))
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
