"""Read-tool calls the host issues before the model runs (design 6.4, 18.5.4).

What a turn may need to read follows from the state of the call, not from guessing what the
customer asked: the product under discussion has a record, a price and a stock level; a
cart about to be ordered has an order quote; an order the customer refers to has a status;
a customer with stated needs and no product yet has a category to search. The host reads
those before the model runs, through exactly the path a model's call takes: every guard,
the trace and the quote ledger see the result as a tool result, and the verifier accepts it
as a source.

Nothing here reads the customer's phrasing for intent ("bao nhiêu", "còn hàng"...): a list
of phrases misses every way of saying it that is not on the list, and a missed read costs a
whole model round. Each read is made once per call; a later turn finds the result in the
history.

Reads only. A prefetch can never create an order, change one, book a callback or transfer a
call, so the worst a read costs is a few hundred tokens of tool result.
"""
from __future__ import annotations

import re
from uuid import uuid4

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.advisor import BUDGET_TOLERANCE
from ecommerce_callcenter_agent.agent.checkout import checkout_view, tool_events
from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
from ecommerce_callcenter_agent.agent.working import SESSION_SCOPE, normalise, quote_status, room_area_matches_topic

MAX_ORDER_SKUS = 3
#: Stages at which the customer is choosing a product.
_CHOOSING = ("S2", "S3", "S4", "S5")


def _call(name: str, args: dict) -> dict:
    return {"id": f"call_{uuid4().hex}", "name": name, "args": args}


def _this_turn(state: dict, name: str):
    turn_id = state.get("turn_id")
    for entity in (state.get("perception") or {}).get("entities") or []:
        if isinstance(entity, dict) and entity.get("name") == name \
                and entity.get("source_turn_id") == turn_id and entity.get("value") is not None:
            return entity["value"]
    return None


def _known(state: dict, name: str):
    """A value the customer gave: said this turn, held in this session, or remembered."""
    value = _this_turn(state, name)
    if value is not None:
        return value
    if name == "room_area_m2" and not room_area_matches_topic(state):
        return None
    for slots in (state.get("working_slots") or {}, state.get("confirmed_slots") or {}):
        slot = slots.get(f"{SESSION_SCOPE}/{name}") or {}
        if slot.get("value") is not None:
            return slot["value"]
    fact = ((state.get("call_brief") or {}).get("profile_facts") or {}).get(name)
    return fact.get("value") if isinstance(fact, dict) else fact


def _focus_sku(state: dict) -> str | None:
    """The product under discussion, by the one definition checkout uses, or None.

    Several products named this turn: the model picks, not the host. Outside the stages
    where a product is being chosen, only a product the customer names now is read.
    A product the customer explicitly dropped/retracted is never prefetched as the focus.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import (
        gift_purchase_product, retracted_skus, unmatched_returning_quote,
    )
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    retracted = retracted_skus(state, resolver)
    named_mentions = [(pos, sku) for pos, sku in product_mentions(current_customer_message(state))
                      if resolver.parent_of(sku) not in retracted]
    named = {resolver.parent_of(sku) or sku for _, sku in named_mentions}
    if gift_focus := gift_purchase_product(state, named):
        return gift_focus if gift_focus not in retracted else None
    if len(named) > 1:
        return None
    if not named:
        from ecommerce_callcenter_agent.agent.checkout import _disambiguate_from_turn_clues

        if unmatched_returning_quote(state):
            return None
        if disambiguated := _disambiguate_from_turn_clues(state, resolver, retracted):
            if resolver.parent_of(disambiguated) not in retracted:
                return disambiguated
    said = _this_turn(state, "sku")
    if len(named) == 1:
        # Match checkout._focus_product precedence: an unambiguous catalog product mention
        # (including combos like "combo AirPure Y kèm 2 màng lọc" -> the bundle SKU) takes
        # priority over a narrower perception SKU (keep ``said`` only if it is a variant of
        # that exact same parent product).
        named_sku = named_mentions[-1][1]
        if said and resolver.same_product(str(said), named_sku) and resolver.is_variant(str(said)):
            return str(said)
        return named_sku
    if said and resolver.parent_of(str(said)) not in retracted:
        # The customer's own words this turn, whatever is remembered or was quoted before.
        return str(said)
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    reading = reading_for_turn(state) or {}
    if state.get("stage") not in _CHOOSING or (
        reading.get("returning", 0) < YES and re.search(
            r"\b(?:hoi chung|neu mua|chua dat|chua mua)\b", normalise(current_customer_message(state)))
    ):
        return None
    focused = (checkout_view(state).get("focus") or {}).get("parent_sku") or None
    if focused and resolver.parent_of(focused) in retracted:
        return None
    return focused


def _read_pair(sku: str, call_date: str, state: dict | None = None) -> list[dict]:
    """The quote and stock of a product, priced for the variant the customer described.

    A size can carry a surcharge and be left out of a promotion ("size 43 không áp mã"), so
    the parent's price is not that customer's price. Stock stays the parent's until the
    variant is fully chosen: a colour picked by the host is no answer to "còn không".
    """
    priced = _priced_sku(state, sku) if state is not None else sku
    stocked = priced if priced and _fully_chosen(state, sku, priced) else sku
    quote_args: dict[str, Any] = {"sku": priced, "on": call_date}
    if state is not None:
        from ecommerce_callcenter_agent.agent.checkout import quote_address
        addr = quote_address(state)
        if addr:
            quote_args["address"] = addr
    if state is not None:
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

        resolver = default_resolver()
        parent = resolver.parent_of(sku)
        size = _stated(state, "size", parent, resolver)
        words = normalise(current_customer_message(state))
        compared = [v["variant_sku"] for v in resolver.variants(parent)
                    if size is not None and str(v.get("size")).upper() == str(size).upper()
                    and v.get("color") and re.search(rf"\b{re.escape(normalise(str(v['color'])))}\b", words)]
        if 1 < len(compared) <= MAX_ORDER_SKUS:
            return [call for choice in compared for call in (
                _call("pricing_get_quote", {**quote_args, "sku": choice}),
                _call("inventory_check", {"sku": choice, "on": call_date}),
            )]
    return [_call("pricing_get_quote", quote_args),
            _call("inventory_check", {"sku": stocked, "on": call_date})]


def _stated(state: dict, name: str, parent: str, resolver):
    from ecommerce_callcenter_agent.agent.checkout import (
        _latest_entity, _remembered_variant_attr, _slot_value, current_variant_attribute,
    )

    value = current_variant_attribute(state, name)
    if value is not None:
        return value
    slot = _slot_value(state, name, parent, resolver)
    if slot is not None:
        return slot
    # Customer body/shoe size is a customer trait, not bound to one model: when comparing
    # two shoes in the same call, reuse the stated size if it is a valid variant of ``parent``.
    if name == "size" and resolver.has_variants(parent):
        latest = _latest_entity(state, "size")
        if latest is not None and any(
            str(v.get("size")).upper() == str(latest).upper()
            for v in resolver.variants(parent) if v.get("size") is not None
        ):
            return latest
    return _remembered_variant_attr(state, name, parent, resolver)


def _priced_sku(state: dict, sku: str) -> str:
    """The SKU whose price is this customer's: the variant matching their size and colour.

    With a size but no colour, any variant of that size prices it when all of them carry
    the same surcharge; otherwise the parent, as before.
    """
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    parent = resolver.parent_of(sku)
    if not parent or not resolver.has_variants(parent):
        return sku
    size, color = _stated(state, "size", parent, resolver), _stated(state, "color", parent, resolver)
    if size is None and color is None:
        return sku
    exact = resolver.resolve_variant(parent, size=size, color=color)
    if exact:
        return exact
    if resolver.is_variant(sku):
        return sku
    def matches(variant: dict) -> bool:
        return ((size is None or str(variant.get("size")).upper() == str(size).upper())
                and (color is None or normalise(str(variant.get("color"))) == normalise(str(color))))
    candidates = [v for v in resolver.variants(parent) if matches(v)]
    if candidates and len({v.get("price_delta_vnd", 0) for v in candidates}) == 1:
        in_stock = [v for v in candidates if v.get("stock", 1)]
        return (in_stock or candidates)[0]["variant_sku"]
    return sku


def _fully_chosen(state: dict, sku: str, priced: str) -> bool:
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    parent = resolver.parent_of(sku)
    return bool(parent) and resolver.resolve_variant(
        parent, size=_stated(state, "size", parent, resolver),
        color=_stated(state, "color", parent, resolver)) == priced


def _already_read(state: dict, call: dict) -> bool:
    """Reuse a read while its freshness is appropriate for this tool."""
    def key(args: dict) -> dict:
        return {k: v for k, v in (args or {}).items() if k != "on"}
    return any(event.get("name") == call["name"] and event.get("ok")
               and (call["name"] != "order_status" or event.get("turn_id") == state.get("turn_id"))
               and key(event.get("args")) == key(call["args"]) for event in tool_events(state))


def _int(value) -> int | None:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _alternatives_search(state: dict, sku: str | None) -> dict | None:
    """A catalog search for other models, within the customer's own constraints."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    category = None
    if sku:
        product = resolver.product(resolver.parent_of(sku) or sku) or {}
        category = product.get("category")
    category = category or _known(state, "category")
    if not category:
        return None   # nothing says what kind of product: the model decides what to search
    args: dict = {"category": str(category)}
    budget = _int(_known(state, "budget_vnd"))
    if budget:
        # A little over what the customer said is still a candidate (the advisor's tolerance):
        # a strict cap dropped the machine that met every other need.
        args["max_price_vnd"] = int(budget * BUDGET_TOLERANCE)
    area = _int(_known(state, "room_area_m2"))
    if area and str(category).startswith("gia-dung"):
        args["min_room_area_m2"] = area
    return _call("catalog_search", args)


def _orders(state: dict) -> list[dict]:
    """The customer's orders as this session knows them: the brief built from their CRM
    record, and what retrieval loaded. The action guard still checks ownership."""
    records = [*((state.get("call_brief") or {}).get("orders") or []),
               *(((state.get("retrieval_context") or {}).get("commerce") or {}).get("orders") or [])]
    return [order for order in records if isinstance(order, dict) and order.get("order_id")]


#: An order id as the shop writes them: "OD600001", "SRC-OD-X001-01" (a code with OD and a digit in it).
_ORDER_ID = re.compile(r"(?<![\w-])(?:[A-Za-z]{2,5}-)*OD-?[A-Za-z0-9]*\d[A-Za-z0-9-]*(?![\w-])", re.IGNORECASE)


#: The word for an order, not "đơn giản" / "đơn vị" / "đơn lẻ".
_AN_ORDER = re.compile(r"(?<!\w)đơn(?!\w)(?! (?:giản|vị|lẻ|thuần|điệu|sắc))")


def _fold(value: str) -> str:
    return re.sub(r"[^0-9a-z]", "", normalise(value))


def _owned_order(state: dict, text: str, *, post_sale: bool = False) -> str | None:
    """The customer's own order this turn refers to, or None.

    By its id in the customer's words (however it was typed or read out: "OD123456",
    "SRC-OD-X001-01"), then the id perception extracted, then -- when the turn is about an
    order and the customer has exactly one -- that one. Matching the ids on record needs
    no phrase list: an order id is what it is.
    """
    orders = _orders(state)
    owned = {_fold(str(order["order_id"])): str(order["order_id"]) for order in orders}
    said = _fold(text)
    for key, order_id in owned.items():
        if len(key) >= 4 and key in said:
            return order_id
    named = _this_turn(state, "order_id")
    if named and _fold(str(named)) in owned:
        return owned[_fold(str(named))]
    # An id the customer reads out that this session's memory does not list (an order from the
    # CRM record, not one placed through the agent): look it up and let the tool guard decide
    # whether it is theirs. Not looking would leave the model to answer about an order unread.
    quoted = _ORDER_ID.search(text)
    if quoted and (state.get("identity") or {}).get("status") == "resolved":
        return quoted.group().upper()
    from ecommerce_callcenter_agent.perception.intent import reading_for_turn

    reading = reading_for_turn(state)
    # The customer talks about an order they have: read as the meaning of the turn (status or
    # a change), not as the word "đơn" appearing in it.
    about_an_order = post_sale or (reading is not None
                                   and reading["order_topic"] in ("tinh_trang", "thay_doi"))
    # Or the customer points back at an order without its id ("đơn hai cái máy em tư vấn hôm
    # trước"): an order mentioned together with an earlier contact. Reading it is a read, so
    # looking when the customer has exactly one costs nothing even when it was not needed.
    refers_back = reading is not None and reading["returning"] >= 0.7 and bool(_AN_ORDER.search(text))
    about_an_order = about_an_order or refers_back
    if named or not about_an_order:
        return None
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    products = {resolver.parent_of(sku) for _, sku in product_mentions(text)} - {None}
    if not products and len(owned) == 1:
        return next(iter(owned.values()))
    if len(products) == 1:
        candidates = {
            order["order_id"] for order in orders
            if any(resolver.parent_of(item.get("variant_sku") or item.get("sku")) in products
                   for item in [order, *(order.get("lines") or [])] if isinstance(item, dict))
        }
        if len(candidates) == 1:
            return candidates.pop()
    return None


def _post_sale(state: dict) -> bool:
    """The stage read this turn as being about an existing order (rule R02_post_sale)."""
    from ecommerce_callcenter_agent.agent.promotions import existing_order_promotion

    if existing_order_promotion(current_customer_message(state)):
        return True
    history = state.get("stage_history") or []
    entry = history[-1] if history else {}
    return entry.get("turn_id") == state.get("turn_id") and entry.get("rule") == "R02_post_sale"


def _exchange_stock(state: dict, order_id: str, call_date: str) -> list[dict]:
    """The stock of the variant an exchange would ship, when the customer named a new size
    or colour: the replacement is resolved from the ordered item, as the update will be."""
    from ecommerce_callcenter_agent.agent.checkout import assemble_order_update

    if not any(_this_turn(state, name) for name in ("size_new", "size", "color")):
        return []
    variant = assemble_order_update(
        state, {"order_id": order_id, "action": "exchange_size"}).get("new_variant_sku")
    return [_call("inventory_check", {"sku": variant, "on": call_date})] if variant else []


def _product_reads(state: dict, sku: str, call_date: str) -> list[dict]:
    """The record, the price (for the variant described) and the stock of one product."""
    return [_call("catalog_search", {"sku": sku}), *_read_pair(sku, call_date, state)]


def _reconsider_focus(state: dict, sku: str) -> list[dict] | None:
    """Refresh a provisional recommendation when it conflicts with the customer's needs."""
    from ecommerce_callcenter_agent.agent.advisor import advice_check, suggestion
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import retracted_skus
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    text = current_customer_message(state)
    reading = reading_for_turn(state) or {}
    if (state.get("stage") not in _CHOOSING or state.get("cart")
            or (state.get("product_focus") or {}).get("customer_chose")
            or reading.get("acts_now", 0) >= YES
            or product_mentions(text) or _this_turn(state, "sku")
            or re.search(r"\b(?:may|mau|mon|san pham|cai) (?:nay|do|kia|hom truoc|vua bao)\b",
                         normalise(text))
            or not advice_check(state, sku)):
        return None
    resolver = default_resolver()
    category = (resolver.product(resolver.parent_of(sku)) or {}).get("category")
    if not category:
        return None
    best = ((suggestion(state, category=category) or {}).get("best") or {}).get("sku")
    if best and resolver.parent_of(best) not in retracted_skus(state, resolver):
        return _read_pair(best, state["call_date"], state)
    search = _alternatives_search(state, sku)
    return [search] if search else []


def _quote_edited_basket(state: dict) -> list[dict] | None:
    """Requote a one-unit substitution when the customer also names what stays."""
    from ecommerce_callcenter_agent.agent.checkout import order_quantities, tool_events
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    text = current_customer_message(state)
    if not re.search(r"\b(?:mot|1) (?:cai|cay|chiec|mon|doi|bo|may) doi sang\b", normalise(text)):
        return None
    if not re.search(r"\b(?:con lai|giu nguyen|van lay)\b", normalise(text)):
        return None
    named = {sku for _, sku in product_mentions(text)}
    if len(named) != 2:
        return None
    previous = next((event for event in reversed(tool_events(state))
                     if event["ok"] and event["name"] == "pricing_quote_order"), None)
    if not previous:
        return None
    quantities = order_quantities(previous["args"])
    if len(quantities) != 1:
        return None
    old, = quantities
    if old not in named or quantities[old] < 2:
        return None
    replacement, = named - {old}
    return [{"sku": old, "qty": quantities[old] - 1}, {"sku": replacement, "qty": 1}]


def _quote_quantity_revision(state: dict) -> list[dict] | None:
    """Requote a change to the count of a single, already-quoted product."""
    from ecommerce_callcenter_agent.agent.basket import disclosed_basket
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import order_quantities, stated_quantity_revision
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    text = current_customer_message(state)
    if (qty := stated_quantity_revision(text)) is None:
        return None
    basket = disclosed_basket(state)
    quantities = order_quantities(basket or {})
    if len(quantities) != 1:
        return None
    sku, = quantities
    resolver = default_resolver()
    if qty == quantities[sku] or any(not resolver.same_product(sku, named) for _, named in product_mentions(text)):
        return None
    return [{"sku": sku, "qty": qty}]


def prefetch_plan(state: dict) -> list[dict]:
    """The read calls to issue before the model's first pass of this turn, or ``[]``."""
    if (state.get("orchestration") or {}).get("prefetched"):
        return []
    call_date = state["call_date"]
    plan: list[dict] = []
    post_sale = _post_sale(state)
    order_id = _owned_order(state, current_customer_message(state).lower(), post_sale=post_sale)
    if order_id:
        plan.append(_call("order_status", {"order_id": order_id}))
    if post_sale:
        # About an order the customer has: its status, and the stock an exchange needs.
        # The product's catalog record, list price and stock answer nothing asked here, and
        # read out they become a sales pitch in the middle of an after-sales answer.
        if order_id:
            plan += _exchange_stock(state, order_id, call_date)
        return [call for call in plan if not _already_read(state, call)]
    from ecommerce_callcenter_agent.agent.basket import (
        continuing_basket, counted_basket, historical_basket_unverified, resumed_basket,
    )
    from ecommerce_callcenter_agent.agent.checkout import order_quantities, quote_address, tool_events

    if counted := counted_basket(state):
        if not counted.missing and len(counted.quantities) <= MAX_ORDER_SKUS:
            lines = [{"sku": _priced_sku(state, sku), "qty": qty}
                     for sku, qty in counted.quantities.items()]
            args = {"lines": lines, "on": call_date}
            if address := quote_address(state):
                args["address"] = address
            plan.append(_call("pricing_quote_order", args))
            plan.extend(_call("inventory_check", {"sku": line["sku"], "on": call_date}) for line in lines)
        return [call for call in plan if call["name"] == "pricing_quote_order" or not _already_read(state, call)]
    basket = resumed_basket(state)
    if basket is not None:
        quantities = order_quantities(basket)
        if not any(event["ok"] and event["name"] == "order_create"
                   and order_quantities(event["args"]) == quantities for event in tool_events(state)):
            args = {"lines": [{"sku": sku, "qty": qty} for sku, qty in quantities.items()], "on": call_date}
            if address := quote_address(state):
                args["address"] = address
            plan.append(_call("pricing_quote_order", args))
        return [call for call in plan if not _already_read(state, call)]
    if historical_basket_unverified(state):
        return [call for call in plan if not _already_read(state, call)]
    if edited := _quote_edited_basket(state) or _quote_quantity_revision(state):
        quote_args = {"lines": edited, "on": call_date}
        if address := quote_address(state):
            quote_args["address"] = address
        plan.append(_call("pricing_quote_order", quote_args))
        plan.extend(_call("inventory_check", {"sku": line["sku"], "on": call_date}) for line in edited)
        return [call for call in plan if call["name"] == "pricing_quote_order" or not _already_read(state, call)]
    if disclosed := continuing_basket(state):
        quote_args = {"lines": [{"sku": sku, "qty": qty} for sku, qty in order_quantities(disclosed).items()],
                      "on": call_date}
        if address := quote_address(state):
            quote_args["address"] = address
        plan.append(_call("pricing_quote_order", quote_args))
        return [call for call in plan if call["name"] == "pricing_quote_order" or not _already_read(state, call)]
    if checkout_view(state).get("order") is not None:
        # An order for the current product is already created in this call: do not re-quote it
        # as a brand-new order (which would trigger once-per-customer promo exhaustion).
        return [call for call in plan if not _already_read(state, call)]
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import retracted_skus

    resolver = default_resolver()
    retracted = retracted_skus(state, resolver)
    cart = [
        line for line in state.get("cart") or []
        if line.get("sku") and resolver.parent_of(line.get("sku")) not in retracted
    ]
    if state.get("stage") == "S5" and cart and quote_status(state)[0] != "valid":
        lines = [{"sku": _priced_sku(state, line["sku"]) if len(cart) == 1 else line["sku"],
                  "qty": int(line.get("qty") or 1)} for line in cart][:MAX_ORDER_SKUS]
        quote_args: dict = {"lines": lines, "on": call_date}
        addr = quote_address(state)
        if addr:
            quote_args["address"] = addr
        plan.append(_call("pricing_quote_order", quote_args))
        plan += [_call("inventory_check", {"sku": line["sku"], "on": call_date})
                 for line in lines]
    else:
        sku = _focus_sku(state)
        if sku:
            alternatives = _reconsider_focus(state, sku)
            if alternatives is not None:
                return [call for call in [*plan, *alternatives] if not _already_read(state, call)]
            plan += _product_reads(state, sku, call_date)
            from ecommerce_callcenter_agent.agent.checkout import stated_multi_qty, stated_purchase_qty
            from ecommerce_callcenter_agent.perception.intent import reading_for_turn

            text = current_customer_message(state)
            qty = stated_purchase_qty(text) or stated_multi_qty(text, estimate=True)
            if qty is not None and qty > 1:
                quote_args = {"lines": [{"sku": _priced_sku(state, sku), "qty": qty}],
                              "on": call_date}
                if addr := quote_address(state):
                    quote_args["address"] = addr
                plan.append(_call("pricing_quote_order", quote_args))

            reading = reading_for_turn(state)
            if reading is not None and reading["objection"]:
                # A price objection about a product: what else fits the customer's own
                # constraints is read now, so the reply can offer a real alternative.
                search = _alternatives_search(state, sku)
                if search:
                    plan.append(search)
        elif state.get("stage") in _CHOOSING:
            # Needs stated, no product yet: the products that meet them.
            search = _alternatives_search(state, None)
            if search:
                plan.append(search)
    return [call for call in plan if not _already_read(state, call)]
