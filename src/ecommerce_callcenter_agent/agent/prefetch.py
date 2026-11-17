"""Look up the products the customer named before the model is asked anything.

The model otherwise spends a round finding the SKU and another pricing it, about 2-3 s each,
before it writes a word. The host already knows which products the customer's words point to;
it looks them up the way the model would, through the same tools and the same guards, so the
model's first call already has the data and can answer in one round.

This is the one place the host issues tool calls of its own, and it is held to what cannot
contradict the customer: read-only tools (catalog, price, stock), for products the customer
named. Nothing is created or changed, and nothing is looked up for a product the words do not
point to. The lookup is the same call the model would make; only the order of events changes.

Which products: those the perception found in this turn (a SKU, or a product name that
resolves to one), else a product named in the customer's words exactly ("AirPure Y", "Joie
Pact": the brand-and-model alias must resolve to one catalog product). A sentence about a kind
of product ("a purifier for 25 m2") or a brand alone ("AirPure") names no one product, so
nothing is prefetched and the model searches as before. The catalog's fuzzy ranking is not used:
it scored a plain mention of "AirPure Y" the same as its accessories.
"""
from __future__ import annotations

import re
from uuid import uuid4

from langchain_core.messages import AIMessage

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.flags import prefetch_enabled
from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

MAX_PREFETCH_PRODUCTS = 3
#: Turns that name nothing to look up.
_SKIP_KINDS = {"acknowledgement", "closing", "continuation"}
_STOCK_CUE = re.compile(r"(?:còn hàng|hết hàng|tồn kho|có sẵn|có hàng|còn không)", re.IGNORECASE)


def prefetched_this_turn(state: dict) -> bool:
    return any(isinstance(message, AIMessage)
               and message.additional_kwargs.get("host_prefetch")
               and message.additional_kwargs.get("turn_id") == state.get("turn_id")
               for message in state.get("messages") or [])


def named_in_text(text: str) -> list[str]:
    """Catalog products whose brand-and-model name appears in ``text``, in order of appearance.

    The alias must resolve to exactly that product, so "RunLite" (two models) and "AirPure"
    (four) match nothing, and "RunLite 1" matches one. Combos are left out: their names repeat
    the products inside them.
    """
    from ecommerce_callcenter_agent.catalog.search import default_search
    from ecommerce_callcenter_agent.perception.entity_schema import resolve_product_name_to_sku

    hits: list[tuple[int, int, str]] = []
    for product in default_search().products:
        if product["name"].casefold().startswith("combo"):
            continue
        aliases = {product["name"]}
        brand = re.search(re.escape(product["brand"]), product["name"], re.IGNORECASE)
        if brand and product["name"][brand.end():].strip():
            aliases.add(product["name"][brand.start():])
        for alias in aliases:
            match = re.search(r"(?<![\w-])" + re.escape(alias) + r"(?![\w-])", text, re.IGNORECASE)
            if match and resolve_product_name_to_sku(alias) == product["sku"]:
                hits.append((match.start(), match.end(), product["sku"]))
                break
    # "Xiaomi Smart 4" (a filter) sits inside "Xiaomi Smart 4 Lite": the longer name wins.
    kept = [hit for hit in hits if not any(
        other is not hit and other[0] <= hit[0] and hit[1] <= other[1]
        and (other[1] - other[0]) > (hit[1] - hit[0]) for other in hits)]
    return [sku for _, _, sku in sorted(kept)]


def select_products(state: dict) -> list[str]:
    """Parent SKUs the customer's words in this turn point to, best first, at most three."""
    from ecommerce_callcenter_agent.perception.entity_schema import resolve_product_name_to_sku

    resolver = default_resolver()
    found: list[str] = []

    def add(sku: object) -> None:
        parent = resolver.parent_of(sku)
        if parent and parent not in found:
            found.append(parent)

    for entity in (state.get("perception") or {}).get("entities", []):
        if entity.get("source_turn_id") != state.get("turn_id"):
            continue
        if entity.get("name") == "sku":
            add(entity.get("value"))
        elif entity.get("name") == "product_name" and isinstance(entity.get("value"), str):
            add(resolve_product_name_to_sku(entity["value"]))
    if not found:
        for sku in named_in_text(current_customer_message(state)):
            add(sku)
    return found[:MAX_PREFETCH_PRODUCTS]


def _done(state: dict) -> set[tuple[str, str]]:
    """Successful lookups already in this call, as (tool, sku)."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    return {(event.get("name"), (event.get("args") or {}).get("sku"))
            for event in tool_events(state)
            if event.get("ok") and event.get("name") in {
                "catalog_search", "pricing_get_quote", "inventory_check"}}


def build_calls(state: dict, skus: list[str]) -> list[dict]:
    resolver = default_resolver()
    done = _done(state)
    on = state["call_date"]
    wants_stock = bool(_STOCK_CUE.search(current_customer_message(state) or ""))
    calls: list[dict] = []

    def call(name: str, args: dict) -> None:
        calls.append({"id": f"call_{uuid4().hex}", "name": name, "args": args})

    for sku in skus:
        if ("catalog_search", sku) not in done:
            call("catalog_search", {"sku": sku})
        # A product with sizes or colours is priced per variant, once the customer chose.
        if resolver.has_variants(sku):
            continue
        if ("pricing_get_quote", sku) not in done:
            call("pricing_get_quote", {"sku": sku, "on": on})
        if wants_stock and ("inventory_check", sku) not in done:
            call("inventory_check", {"sku": sku, "on": on})
    return calls


def prefetch_update(state: dict, context) -> dict | None:
    """The state update that issues the lookups, or None when there is nothing to look up.

    Shaped like the update the orchestrator returns when the model calls tools, so the same
    dispatch, tool, quote and observe nodes handle it.
    """
    if (not prefetch_enabled() or context.crm_client is None or context.final_continuation
            or prefetched_this_turn(state)
            or (state.get("turn") or {}).get("kind") in _SKIP_KINDS):
        return None
    calls = build_calls(state, select_products(state))
    if not calls:
        return None
    context.turn_stats["prefetch"] = [{"name": c["name"], "args": c["args"]} for c in calls]
    orchestration = dict(state["orchestration"])
    orchestration.update(step_count=orchestration["step_count"] + 1, next_action="tools", task=None)
    visibility = "private" if state["identity"]["status"] == "resolved" else "conversation"
    return {"orchestration": orchestration, "messages": [AIMessage(
        content="", tool_calls=calls,
        additional_kwargs={"turn_id": state["turn_id"], "host_prefetch": True,
                           "visibility": visibility})]}
