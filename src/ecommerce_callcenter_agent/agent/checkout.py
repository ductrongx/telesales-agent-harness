"""CheckoutState: the one answer to "may an order be placed, and with what arguments".

Before this module the decision was spread over three places reading three different
things -- the cart and quote snapshot in ``working``, the cart/quote comparison in the
action guard, and a consent check in the tool node that depended on *where* in the message
list a price appeared. None of them knew that a size/colour variant belongs to its parent,
so the same correct order could be refused by any of them.

Here the state is *derived*, every time, from evidence that cannot drift:

* the tool results this call actually received (paired AIMessage/ToolMessage history),
* what the agent said to the customer (price disclosed this call),
* the dated quote memory of earlier calls (price disclosed before),
* the customer's own words (consent, revocation, size/colour, payment).

The model decides whether and what to order. This view only (a) guards that decision --
an order needs an explicit, unrevoked request for a price the customer heard -- and (b)
repairs the model's arguments within the product it chose: the variant of the stated
size/colour, the quoted unit price of that SKU, the applied promotion, a default payment.
The host never places an order, or picks a product, on its own.
"""
from __future__ import annotations

from collections import Counter
import json
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.catalog_resolver import ProductResolver, default_resolver
from ecommerce_callcenter_agent.agent.working import PRODUCT_SLOT, says_amount

QUOTE_TOOLS = {"pricing_get_quote", "pricing_quote_order"}
PAYMENTS = {"COD", "bank", "momo", "zalopay"}

#: Required inputs per transactional action. Declared, not inferred by the model: an
#: address is not needed to create an order (the host uses the CRM address).
REQUIRED_FIELDS = {
    "order_create": ("identity", "product", "variant", "quote", "price_disclosed", "consent"),
    "order_update": ("identity", "order_id", "action"),
    "schedule_callback": ("identity",),
}


def tool_events(state: dict) -> list[dict]:
    """Every tool call this call made, paired with its observation, in order."""
    calls: dict[str, dict] = {}
    events: list[dict] = []
    for index, message in enumerate(state.get("messages") or []):
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                calls[call.get("id")] = {"name": call.get("name"),
                                         "args": call.get("args") or {},
                                         "turn_id": message.additional_kwargs.get("turn_id")}
        elif isinstance(message, ToolMessage):
            call = calls.get(message.tool_call_id)
            if call is None:
                continue
            try:
                payload = json.loads(message.content)
            except (TypeError, ValueError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            data = payload.get("data")
            ok = bool(payload.get("ok")) and isinstance(data, dict) and not data.get("error")
            events.append({**call, "index": index, "ok": ok, "data": data,
                           "error": payload.get("error")})
    # Outcomes of the round still being processed have not become ToolMessages yet.
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes") or []:
        payload = outcome.get("payload") or {}
        data = payload.get("data")
        args = ((outcome.get("trace") or {}).get("args")) or {}
        events.append({"name": outcome.get("name"), "args": args, "host": False,
                       "turn_id": state.get("turn_id"), "index": 10 ** 9,
                       "ok": bool(payload.get("ok")) and isinstance(data, dict)
                       and not data.get("error"), "data": data, "error": payload.get("error")})
    return events


def _norm(value: object) -> str:
    from ecommerce_callcenter_agent.agent.working import normalise

    return normalise(str(value or ""))


def _latest_entity(state: dict, name: str) -> Any:
    """The most recent value the customer gave for ``name`` in this call."""
    value = None
    for entity in (state.get("perception") or {}).get("entities", []):
        if entity.get("name") == name and entity.get("value") is not None:
            value = entity["value"]
    return value


def current_variant_attribute(state: dict, name: str) -> Any:
    """Prefer an unambiguous size or colour from this turn over earlier selections."""
    turn = state.get("turn_id")
    values = {entity["value"] for entity in (state.get("perception") or {}).get("entities", [])
              if entity.get("name") == name and isinstance(entity.get("value"), (str, int))
              and entity.get("source_turn_id") == turn and entity.get("polarity") != "retract"}
    return next(iter(values)) if len(values) == 1 else None


def _slot_value(state: dict, name: str, parent: str, resolver: ProductResolver) -> Any:
    found = None
    for ref, slot in (state.get("working_slots") or {}).items():
        scope = slot.get("scope") or ""
        if slot.get("name") == name and scope.startswith("product:") \
                and resolver.same_product(scope.split(":", 1)[1], parent):
            found = slot.get("value")
    return found


def _disambiguate_from_turn_clues(
    state: dict, resolver: ProductResolver, retracted: set[str],
) -> str | None:
    """Resolve an unnamed returning-call product from a promo code or recalled price clue.

    When a returning customer says "đôi hôm trước, mã RUN-10 còn áp dụng không?" or
    "tổng COD 1.365.000đ hôm qua em báo", and ``call_brief.products_advised`` holds more
    than one prior quote (e.g. a main product plus a rejected cheaper alternative), the
    promo's target list or the recalled quote amount uniquely identifies which product the
    customer means without overriding an explicit product mention.
    """
    from ecommerce_callcenter_agent.agent.promotions import mentioned_promo_codes, promo_applies_to
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import canonical
    from ecommerce_callcenter_agent.perception.numbers import money_values

    text = current_customer_message(state)
    if not text:
        return None
    brief = state.get("call_brief") or {}
    quotes = [q for q in (brief.get("products_advised") or []) if isinstance(q, dict)]
    if not quotes:
        return None

    # Build ordered unique candidate quotes (latest first, skipping retracted/accessories).
    by_parent: dict[str, list[dict]] = {}
    for q in quotes:
        sku = q.get("variant_sku") or q.get("sku")
        parent = resolver.parent_of(sku) if sku else None
        if not parent or parent in retracted:
            continue
        cat = str((resolver.product(parent) or {}).get("category") or "")
        if cat.endswith("phu-kien"):
            continue
        by_parent.setdefault(parent, []).append(q)
    if not by_parent:
        return None

    # 1) Product-specific promo code clue ("mã RUN-10", "mã GIFT-FILTER").
    codes = mentioned_promo_codes(text)
    promo_hits: set[str] = set()
    for code in codes:
        for parent in by_parent:
            cat = str((resolver.product(parent) or {}).get("category") or "")
            if promo_applies_to(code, parent, cat, include_wildcard=False):
                promo_hits.add(parent)
    if len(promo_hits) == 1:
        hit = next(iter(promo_hits))
        q = by_parent[hit][0]
        return str(q.get("variant_sku") or q.get("sku") or hit)

    # 2) Recalled price clue ("tổng COD 1.365.000", "giá 5.490.000đ") against products_advised.
    # Ignore competitor-price sentences so "bên kia bán 1.500.000đ" never switches product.
    flat = _norm(text)
    if not re.search(r"\b(?:ben kia|cho khac|noi khac|shop khac|doi thu)\b", flat):
        amounts = [v for v in money_values(canonical(text)) if v >= 100_000]
        if amounts:
            is_total_with_ship = bool(re.search(r"\b(?:tong|cod|ship|phi giao|van chuyen)\b", flat))
            pool = promo_hits if promo_hits else set(by_parent)
            exact_hits: set[str] = set()
            ship_hits: set[str] = set()
            for parent in pool:
                for q in by_parent[parent]:
                    quoted = q.get("price_quoted_vnd")
                    if not isinstance(quoted, int) or isinstance(quoted, bool):
                        continue
                    for amt in amounts:
                        if amt == quoted:
                            exact_hits.add(parent)
                        elif is_total_with_ship and 15_000 <= (amt - quoted) <= 65_000:
                            ship_hits.add(parent)
            chosen_hits = exact_hits or ship_hits
            if len(chosen_hits) == 1:
                hit = next(iter(chosen_hits))
                q = by_parent[hit][0]
                return str(q.get("variant_sku") or q.get("sku") or hit)
    return None


def unmatched_returning_quote(state: dict) -> bool:
    """An unnamed historical quote conflicts with the product the brief would supply."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import canonical, product_mentions
    from ecommerce_callcenter_agent.perception.numbers import money_values

    brief = state.get("call_brief") or {}
    if not brief.get("is_returning") or not brief.get("products_advised"):
        return False
    text = current_customer_message(state)
    flat = _norm(text)
    if not re.search(r"\b(?:hom truoc|lan truoc|hom qua)\b", flat) \
            or not re.search(r"\b(?:em bao|bao gia|tu van|gia)\b", flat) \
            or re.search(r"\b(?:ben kia|noi khac|shop khac|doi thu|ngan sach)\b", flat) \
            or product_mentions(text) or not any(value >= 100_000 for value in money_values(canonical(text))):
        return False
    resolver = default_resolver()
    return not _disambiguate_from_turn_clues(state, resolver, retracted_skus(state, resolver))


def _last_customer_named_product(
    state: dict, resolver: ProductResolver, retracted: set[str],
) -> tuple[int, str] | None:
    """Most recent earlier human turn in this call that unambiguously named a non-retracted product."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    turn_id = state.get("turn_id")
    messages = list(state.get("messages") or [])
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if not isinstance(msg, HumanMessage) or not isinstance(msg.content, str):
            continue
        if msg.additional_kwargs.get("turn_id") == turn_id:
            continue
        mentions = [(pos, sku) for pos, sku in product_mentions(msg.content)
                    if resolver.parent_of(sku) and resolver.parent_of(sku) not in retracted]
        parents = {resolver.parent_of(sku) for _, sku in mentions}
        if len(parents) == 1:
            return idx, mentions[-1][1]
    return None


def _turn_message_index(state: dict, target_turn_id: object) -> int:
    if not isinstance(target_turn_id, str) or not target_turn_id:
        return -1
    for idx, msg in enumerate(state.get("messages") or []):
        if isinstance(msg, HumanMessage) and msg.additional_kwargs.get("turn_id") == target_turn_id:
            return idx
    return -1


def gift_purchase_product(state: dict, named: set[str]) -> str | None:
    from ecommerce_callcenter_agent.agent.promotions import gift_quote_focus
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    brief = state.get("call_brief") or {}
    remembered = [str(q.get("sku")) for q in brief.get("products_advised") or [] if isinstance(q, dict)]
    remembered.extend(str(sku) for sku in brief.get("current_interest") or [])
    remembered.extend(str(event["data"].get("sku")) for event in tool_events(state)
                      if event["ok"] and event["name"] == "pricing_get_quote")
    return gift_quote_focus(current_customer_message(state), named, remembered)


def _focus_product(state: dict, events: list[dict], resolver: ProductResolver) -> str | None:
    """The product under discussion, most recent evidence first.

    The customer's own words this turn come first: "nhà anh chọn AirPure Y" names the
    product, whatever was quoted earlier or is remembered from the last call. Ordering
    the remembered product because the customer used a name perception did not turn into
    a SKU entity is the one failure this function must never have.
    """
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    retracted = retracted_skus(state, resolver)
    text = current_customer_message(state)
    named = [(pos, sku) for pos, sku in product_mentions(text)
             if resolver.parent_of(sku) not in retracted]
    gift_focus = gift_purchase_product(state, {sku for _, sku in named})
    if gift_focus and gift_focus not in retracted:
        return gift_focus
    if named and len({resolver.parent_of(sku) for _, sku in named}) == 1:
        return named[-1][1]
    turn_id = state.get("turn_id")
    for entity in reversed((state.get("perception") or {}).get("entities", [])):
        if entity.get("name") == "sku" and entity.get("source_turn_id") == turn_id \
                and entity.get("polarity") != "retract" \
                and resolver.parent_of(entity.get("value")) \
                and resolver.parent_of(entity.get("value")) not in retracted:
            return str(entity["value"])
    # On an unnamed returning turn, a promo code ("mã RUN-10") or recalled quote total
    # ("tổng COD 1.365.000đ") disambiguates which prior advised product the customer means.
    disambiguated = _disambiguate_from_turn_clues(state, resolver, retracted)
    if disambiguated and resolver.parent_of(disambiguated) not in retracted:
        return disambiguated
    cart = [line for line in (state.get("cart") or [])
            if isinstance(line, dict) and resolver.parent_of(line.get("sku")) not in retracted]
    # Explicit customer product choice recorded by advice reader supersedes a stale 1-item cart.
    focus_state = state.get("product_focus") or {}
    chose = focus_state.get("customer_chose") if isinstance(focus_state, dict) else None
    if isinstance(chose, str) and resolver.parent_of(chose) \
            and resolver.parent_of(chose) not in retracted and (
            not cart or (len(cart) == 1 and not resolver.same_product(cart[0].get("sku"), chose))):
        return chose
    if len(cart) == 1 and resolver.parent_of(cart[0].get("sku")):
        return cart[0]["sku"]

    def looked_up(this_turn: bool) -> str | None:
        for event in reversed(events):
            if (event.get("turn_id") == turn_id) != this_turn:
                continue
            if event["name"] in {"pricing_get_quote", "inventory_check"} and event["ok"]:
                sku = (event.get("data") or {}).get("sku") or event["args"].get("sku")
                parent = resolver.parent_of(sku)
                if parent and parent not in retracted:
                    return str(sku)
        return None

    # A product priced or checked this turn is the one this turn is about.
    current = looked_up(this_turn=True)
    if current:
        return current
    # If the customer pivoted back to a specific product in a recent turn of this call AFTER
    # an older agent recommendation (e.g. rejecting a cheaper alternative and asking about the
    # original model again), respect the customer's more recent mention over the stale focus.
    recent_named = _last_customer_named_product(state, resolver, retracted)
    focus_turn_idx = _turn_message_index(
        state, focus_state.get("turn_id") if isinstance(focus_state, dict) else None)
    if recent_named is not None and focus_turn_idx >= 0 and recent_named[0] > focus_turn_idx:
        return recent_named[1]
    # Before any earlier lookup: the product the last reply advised or the customer chose
    # (agent.advice). "The last product priced" was the alternative the agent had compared
    # as often as the machine it recommended.
    from ecommerce_callcenter_agent.agent.advice import focus_sku

    focused = focus_sku(state)
    if focused and resolver.parent_of(focused) and resolver.parent_of(focused) not in retracted:
        return focused
    earlier = looked_up(this_turn=False)
    if earlier:
        return earlier
    slot = (state.get("working_slots") or {}).get(PRODUCT_SLOT) or {}
    if resolver.parent_of(slot.get("value")) and resolver.parent_of(slot.get("value")) not in retracted:
        return str(slot["value"])
    if re.search(r"\b(?:mang loc|loi loc|bo loi|phu kien)\b",
                 _norm(current_customer_message(state))):
        # The prior machine can identify compatibility, but its price is not the part's.
        return None
    brief = state.get("call_brief") or {}
    advised = (brief.get("profile_facts") or {}).get("product_advised")
    advised = advised.get("value") if isinstance(advised, dict) else advised
    if isinstance(advised, str) and resolver.parent_of(advised) and resolver.parent_of(advised) not in retracted:
        # The product advised to this customer or chosen by them; what they only asked
        # about comes after it.
        return advised
    interest = (brief.get("profile_facts") or {}).get("product_interest")
    interest = interest.get("value") if isinstance(interest, dict) else interest
    if isinstance(interest, str) and resolver.parent_of(interest) and resolver.parent_of(interest) not in retracted:
        return interest
    for sku in brief.get("current_interest") or []:
        if resolver.parent_of(sku) and resolver.parent_of(sku) not in retracted:
            return str(sku)
    for quote in brief.get("products_advised") or []:
        if isinstance(quote, dict):
            sku = quote.get("variant_sku") or quote.get("sku")
            if resolver.parent_of(sku) and resolver.parent_of(sku) not in retracted:
                return str(sku)
    return None


def _price_promo(applied: object) -> str | None:
    """The promotion that changed the unit price: the largest positive discount.

    A quote lists every promotion in force, including ones worth 0đ on the price (free COD,
    free shipping) that the backend applies by itself. The code an order names is the one
    the agreed price depends on.
    """
    best, amount = None, 0
    for promo in applied if isinstance(applied, list) else []:
        if not isinstance(promo, dict) or not promo.get("promo_code"):
            continue
        discount = promo.get("discount_vnd")
        if isinstance(discount, int) and not isinstance(discount, bool) and discount > amount:
            best, amount = promo["promo_code"], discount
    return best


def _quote_for(sku: str, events: list[dict]) -> dict | None:
    """The latest successful single-unit quote this call for exactly this SKU."""
    for event in reversed(events):
        if event["name"] == "pricing_get_quote" and event["ok"]:
            data = event["data"]
            if data.get("sku") == sku and isinstance(data.get("final_price_vnd"), int):
                return {"sku": sku, "final_price_vnd": data["final_price_vnd"],
                        "applied_promos": [p.get("promo_code") for p in data.get("applied_promos") or []
                                           if isinstance(p, dict)],
                        "price_promo": _price_promo(data.get("applied_promos")),
                        "index": event["index"]}
    return None


def _disclosure_index(state: dict, price: int) -> int | None:
    """The first agent reply in this call that told the customer this exact amount."""
    from ecommerce_callcenter_agent.perception.numbers import money_values

    for index, message in enumerate(state.get("messages") or []):
        if not isinstance(message, AIMessage) or message.tool_calls \
                or not isinstance(message.content, str):
            continue
        # Digits as written ("4.890.000đ") or spoken units ("4,89 triệu").
        if says_amount(message.content, price) or price in money_values(message.content):
            return index
    return None


def _disclosures(state: dict, parent: str, price: int, resolver: ProductResolver) -> list[str]:
    """Where the customer heard this exact unit price for this product."""
    sources = []
    if _disclosure_index(state, price) is not None:
        sources.append("this_call")
    brief = state.get("call_brief") or {}
    for quote in brief.get("products_advised") or []:
        if not isinstance(quote, dict):
            continue
        sku = quote.get("variant_sku") or quote.get("sku")
        if resolver.same_product(sku, parent) and quote.get("price_quoted_vnd") == price:
            sources.append("previous_call")
            break
    return sources


def _previous_call_price(state: dict, parent: str, resolver: ProductResolver) -> int | None:
    for quote in (state.get("call_brief") or {}).get("products_advised") or []:
        if isinstance(quote, dict) and resolver.same_product(
                quote.get("variant_sku") or quote.get("sku"), parent) \
                and isinstance(quote.get("price_quoted_vnd"), int):
            return quote["price_quoted_vnd"]
    return None


def _consent(state: dict) -> dict | None:
    """The latest customer go-ahead in this call that was not taken back.

    Read from what each customer turn meant (``perception.intent``): told the shop to act
    now, or agreed to the agent's offer to. A turn with no reading gives no consent.
    """
    from ecommerce_callcenter_agent.perception.intent import YES, reading_at

    messages = list(state.get("messages") or [])
    consent = None
    for index, message in enumerate(messages):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        reading = reading_at(state, index)
        if reading is None:
            continue
        if reading["acts_now"] >= YES and not reading.get("deferral"):
            consent = {"index": index, "turn_id": message.additional_kwargs.get("turn_id"),
                       "text": message.content}
        elif consent is not None and (reading["revokes"] >= YES or reading.get("deferral")):
            consent = None
    return consent


def _payment(state: dict) -> str:
    value = _latest_entity(state, "payment")
    return value if value in PAYMENTS else "COD"


_QTY_WORDS = {
    "hai": 2, "ba": 3, "bốn": 4, "bon": 4, "tư": 4, "tu": 4, "năm": 5, "nam": 5,
    "sáu": 6, "sau": 6, "bảy": 7, "bay": 7, "tám": 8, "tam": 8, "chín": 9, "chin": 9,
    "mười": 10, "muoi": 10,
}
_STATED_MULTI_QTY = re.compile(
    r"\b(?P<verb>chốt|chot|lấy|lay|mua|đặt|dat|lên đơn|len don|tạo đơn|tao don|thêm|them|cả|ca|tạm tính|tam tinh|tính thử|tinh thu|tính trước|tinh truoc|cần|can)"
    r"(?:\s+(?:cho|giúp|giup|lại|lai|hộ|ho|giùm|gium|anh|chị|chi|em|mình|minh|tôi|toi)){0,3}\s+"
    r"([2-9]|[1-9]\d|hai|ba|bốn|bon|tư|tu|năm|nam|sáu|sau|bảy|bay|tám|tam|chín|chin|mười|muoi)\s*"
    r"(?:cái|cai|chiếc|chiec|đôi|doi|bộ|bo|máy|may|hộp|hop|túi|tui|gói|goi|món|mon|sản phẩm|san pham)\b",
    re.IGNORECASE,
)


def stated_multi_qty(text: str, *, estimate: bool = False) -> int | None:
    """Read a requested quantity, including tentative quantities for read-only quotes."""
    match = _STATED_MULTI_QTY.search(text or "")
    if not match or (not estimate and _norm(match["verb"]) in {"tam tinh", "tinh thu", "tinh truoc", "can"}):
        return None
    raw = match.group(2).lower()
    val = int(raw) if raw.isdigit() else _QTY_WORDS.get(raw)
    return val if isinstance(val, int) and val >= 2 else None


def _qty(state: dict, parent: str, resolver: ProductResolver) -> int:
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    for line in state.get("cart") or []:
        if resolver.same_product(line.get("sku"), parent):
            qty = line.get("qty", 1)
            if isinstance(qty, int) and not isinstance(qty, bool) and qty > 1:
                return qty
    slot_qty = _slot_value(state, "qty", parent, resolver)
    if isinstance(slot_qty, int) and not isinstance(slot_qty, bool) and slot_qty > 1:
        return slot_qty
    turn_id = state.get("turn_id")
    for entity in reversed((state.get("perception") or {}).get("entities", [])):
        if entity.get("name") == "qty" and entity.get("source_turn_id") == turn_id \
                and entity.get("polarity") != "retract":
            val = entity.get("value")
            if isinstance(val, int) and not isinstance(val, bool) and val > 1:
                return val
    spoken = stated_multi_qty(current_customer_message(state))
    if spoken is not None and spoken > 1:
        return spoken
    for line in state.get("cart") or []:
        if resolver.same_product(line.get("sku"), parent):
            qty = line.get("qty", 1)
            return qty if isinstance(qty, int) and not isinstance(qty, bool) and qty > 0 else 1
    return 1


def _stock_for(sku: str, events: list[dict], resolver: ProductResolver) -> dict | None:
    """Latest successful ``inventory_check`` observation applicable to ``sku`` in this call.

    An exact-SKU observation always wins. A parent-level observation applies to a variant
    only when the parent itself is completely out of stock (``in_stock is False``) and no
    exact variant check exists.
    """
    parent = resolver.parent_of(sku)
    exact: dict | None = None
    parent_obs: dict | None = None
    for event in reversed(events):
        if event.get("name") != "inventory_check" or not event.get("ok"):
            continue
        data = event.get("data")
        if not isinstance(data, dict):
            continue
        checked = data.get("sku") or (event.get("args") or {}).get("sku")
        if not isinstance(checked, str):
            continue
        if checked == sku and exact is None:
            exact = data
            break
        if parent and checked == parent and parent_obs is None:
            parent_obs = data
    if exact is not None:
        return {"scope": "exact", **exact}
    if parent_obs is not None and (sku == parent or parent_obs.get("in_stock") is False):
        return {"scope": "exact" if sku == parent else "parent", **parent_obs}
    return None


def _is_stock_insufficient(obs: dict | None, qty: int) -> bool:
    if obs is None:
        return False
    if obs.get("in_stock") is False:
        return True
    avail = obs.get("qty")
    return (obs.get("scope") == "exact"
            and isinstance(avail, int) and not isinstance(avail, bool)
            and avail < qty)


def _stock_refusal(state: dict, submitted_lines: list[dict], resolver: ProductResolver) -> str | None:
    """Block ``order_create`` when ``inventory_check`` in this call proved an item out of stock."""
    events = tool_events(state)
    needed: Counter = Counter()
    for ln in submitted_lines:
        if not isinstance(ln, dict):
            continue
        sku = ln.get("sku")
        qty = ln.get("qty", 1)
        if isinstance(sku, str) and sku and isinstance(qty, int) and not isinstance(qty, bool) and qty > 0:
            needed[sku] += qty
    for sku, qty in needed.items():
        if _is_stock_insufficient(_stock_for(sku, events, resolver), qty):
            return "out_of_stock"
    return None


def _order_total_vnd(state: dict, submitted_lines: list[dict]) -> int | None:
    """Compute total VND of submitted lines, falling back to single-item live quote."""
    if not submitted_lines:
        return None
    total = 0
    for ln in submitted_lines:
        if not isinstance(ln, dict):
            return None
        price = ln.get("price_vnd")
        qty = ln.get("qty", 1)
        if (not isinstance(price, int) or isinstance(price, bool) or price < 0
                or not isinstance(qty, int) or isinstance(qty, bool) or qty < 1):
            if len(submitted_lines) == 1 and isinstance(ln.get("sku"), str) \
                    and isinstance(qty, int) and not isinstance(qty, bool) and qty >= 1:
                quote = (checkout_view(state, focus=ln["sku"]).get("quote") or {})
                q_price = quote.get("final_price_vnd")
                if isinstance(q_price, int) and not isinstance(q_price, bool) and q_price >= 0:
                    return q_price * qty
            return None
        total += price * qty
    return total


def _order_for(parent: str, events: list[dict], resolver: ProductResolver) -> dict | None:
    for event in reversed(events):
        if event["name"] == "order_create" and event["ok"]:
            data = event["data"]
            args = event["args"]
            skus = [args.get("sku")] + [line.get("sku") for line in args.get("lines") or []
                                       if isinstance(line, dict)]
            if any(resolver.same_product(sku, parent) for sku in skus if sku) \
                    and data.get("order_id"):
                return {"order_id": data["order_id"], "turn_id": event.get("turn_id")}
    return None


_ADDRESS_ENTITIES = ("address", "shipping_address", "delivery_address", "address_ref",
                     "shipping_address_ref", "delivery_address_ref")


#: "giao về 14 Lê Duẩn, Hải Châu", "giao ve 25 Nguyen Hue", "địa chỉ giao là ...": the address follows the verb.
_ADDRESS_CUE = re.compile(
    r"\b(?:giao|gửi|gui|ship)\s+(?:hàng\s+|hang\s+|máy\s+|may\s+|đơn\s+|don\s+)?"
    r"(?:(?:giúp|giup|cho)\s+(?:anh|chị|chi|em|tôi|toi|mình|minh|cô|co|chú|chu)\s+"
    r"(?:(?:về|ve|tới|toi|đến|den|qua)\s+|(?=\d|\[\[))|(?:về|ve|tới|toi|đến|den|qua)\s+)"
    r"(?:địa chỉ\s+|dia chi\s+)?"
    r"|\b(?:địa chỉ|dia chi)(?:\s+(?:giao|nhận|nhan)(?:\s+(?:hàng|hang))?)?(?:\s+(?:hiện tại|hien tai))?(?:\s+(?:của|cua)\s+\w+)?"
    r"(?:\s+(?:vẫn là|van la|hiện là|hien la|đang là|dang la|vẫn|van|là|la|mới là|moi la|mới|moi))?\s*:?\s+"
    # "giao 66 Nguyễn Văn Linh" or masked "giao [[ADDR_1]]": no "về", address starts right after the verb.
    r"|\b(?:giao|gửi|gui|ship)\s+(?:hàng\s+|hang\s+|máy\s+|may\s+|đơn\s+|don\s+)?"
    r"(?=\[\[(?:ADDR|ADDRESS)_\d+\]\]|\d+[A-Za-z]?(?:/\d+)*\s+"
    r"(?!(?:cái|cai|chiếc|chiec|đôi|doi|bộ|bo|máy|may|món|mon|sản\s+phẩm|san\s+pham)\b)"
    r"(?:(?:ngõ|ngo|hẻm|hem|đường|duong|phố|pho)\b|(?-i:[A-ZĐÀ-Ỹ])))",
    re.IGNORECASE)
#: "địa chỉ này", "địa chỉ đó", "địa chỉ trong hồ sơ", "gửi địa chỉ sau": a reference or deferral, not an address.
_POINTER = re.compile(
    r"^(?:này|nay|đó|do|kia|ấy|ay|trên|tren|cũ|cu|trong hồ sơ|trong ho so|của\s+\w+|cua\s+\w+|mình|minh|chị|chi|anh|em|"
    r"sau\b|lát\b|lat\b|chút\b|chut\b|khi nào|khi nao|mai\b|tối\b|toi\b|nhắn sau|nhan sau|gửi sau|gui sau|báo sau|bao sau)\b",
    re.IGNORECASE)
_ADDRESS_TAIL = re.compile(
    r"(?:\s*,?\s*(?:nhé|nha|nhá|nhe|ạ|a|em|giúp\s+\w+|giup\s+\w+|cho\s+\w+|luôn|luon|với|voi|đi|di|được không|duoc khong|"
    r"thì sao|thi sao|có được không|co duoc khong|chứ|chu|à|hả|ha|nhỉ|nhi|đấy|day|đó|thôi|thoi)\s*)+$", re.IGNORECASE)
_OLD_ADDRESS = re.compile(
    r"\b(?:địa chỉ cũ|dia chi cu|chỗ cũ|cho cu|như cũ|nhu cu|như lần trước|nhu lan truoc|nhà cũ|nha cu)\b",
    re.IGNORECASE)
_ADDR_TOKEN = re.compile(r"\[\[(?:ADDR|ADDRESS)_\d+\]\]")
_PHONE_TAIL = re.compile(
    r"(?:\s*[,;-]?\s*(?:sđt|sdt|số\s+điện\s+thoại|so\s+dien\s+thoai|điện\s+thoại|dien\s+thoai|"
    r"liên\s+hệ|lien\s+he|gọi\s+số|goi\s+so)\b.*$"
    r"|\s*[,;-]\s*(?:\[\[(?:PHONE|ID|BANK)_\d+\]\]|[*＊•●]+\d{0,4}).*$)",
    re.IGNORECASE)


_DIGIT_WORDS = {"không": "0", "một": "1", "mốt": "1", "hai": "2", "ba": "3", "bốn": "4",
                "tư": "4", "năm": "5", "lăm": "5", "sáu": "6", "bảy": "7", "tám": "8", "chín": "9"}


def _digit_by_digit(address: str) -> str:
    """"hai sáu Trần Duy Hưng" -> "26 Trần Duy Hưng": a house number read digit by digit.

    Only two or three digit words straight before a capitalised street name; "hai mươi sáu"
    has "mươi" and is left to the spoken-number rules.
    """
    words = address.split()
    digits = []
    for word in words[:3]:
        if word.lower() not in _DIGIT_WORDS:
            break
        digits.append(_DIGIT_WORDS[word.lower()])
    rest = words[len(digits):]
    if 2 <= len(digits) <= 3 and rest and rest[0][:1].isupper():
        return " ".join(["".join(digits), *rest])
    return address


_ADDRESS_QUERY_OR_PAYMENT_TAIL = re.compile(
    r"\s+(?:có\s+(?:mất|tính)\s+phí|co\s+(?:mat|tinh)\s+phi|(?:mất|tính)\s+phí|(?:mat|tinh)\s+phi|"
    r"phí\s+(?:giao|ship|vận\s+chuyển)|phi\s+(?:giao|ship|van\s+chuyen)|miễn\s+phí|mien\s+phi|freeship|"
    r"mất\s+bao\s+nhiêu|mat\s+bao\s+nhieu|mất\s+mấy\s+ngày|mat\s+may\s+ngay|"
    r"là\s+bao\s+nhiêu|la\s+bao\s+nhieu|bao\s+nhiêu|bao\s+nhieu|bao\s+lâu|bao\s+lau|"
    r"khoảng\s+\d|khoang\s+\d|trả\s+khi\s+nhận|tra\s+khi\s+nhan|thanh\s+toán|thanh\s+toan|"
    r"nhận\s+hàng|nhan\s+hang|chuyển\s+khoản|chuyen\s+khoan|cod|"
    r"thì\s+|thi\s+|được\s+chứ|duoc\s+chu|không\s+em|khong\s+em|không\s+ạ|khong\s+a)\b.*$",
    re.IGNORECASE,
)
#: Delivery dates/times ("giao tới ngày 23/10", "giao tới 2026-10-23", "giao đến thứ Hai") are NOT addresses.
_ADDRESS_DATE_OR_NONPLACE = re.compile(
    r"^(?:ngày|ngay|hôm|hom|thứ|thu|tuần|tuan|tháng|thang|mai|mốt|mot|sáng|sang|chiều|chieu|tối|toi|"
    r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b"
    r"|\b(?:được\s+tặng|duoc\s+tang|màng\s+lọc|mang\s+loc|khuyến\s+mãi|khuyen\s+mai|áp\s+dụng|ap\s+dung)\b",
    re.IGNORECASE,
)


_BARE_STREET = re.compile(
    r"^\s*(?=(?:số\s+)?\d{1,5}[a-z]?(?:/\d+)*\s+[^.!?;\n]{3,100}"
    r"(?:,|\b(?:quận|phường|huyện|xã|tỉnh|đường|phố|ngõ|hẻm)\b))",
    re.IGNORECASE,
)


def _address_candidates(state: dict, *, allow_bare: bool = False, for_quote: bool = False):
    """Every address the customer said in this call, latest first."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

    for message in reversed(state.get("messages") or []):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        text = message.content
        cues = list(_ADDRESS_CUE.finditer(text))
        if allow_bare and not cues and (bare := _BARE_STREET.match(text)):
            cues.append(bare)
        for cue in reversed(cues):
            # A sentence/clause ends at punctuation followed by space/EOL (including ";"); "TP.HCM" stays intact.
            segments = re.split(r"([.?!;](?=\s|$)|\n)", text[cue.end():cue.end() + 140], maxsplit=1)
            address = segments[0].strip(" ,;:")
            shipping_question = len(segments) > 1 and segments[1] == "?"
            # Stop before a dash-separated payment/trailing clause ("44 Lê Lợi, Đà Nẵng - anh trả COD"),
            # while keeping hyphenated place names ("Bà Rịa - Vũng Tàu").
            address = re.split(
                r"\s+[—–-]\s+(?=(?:anh|chị|chi|em|mình|minh|tôi|toi|trả|tra|"
                r"thanh\s+toán|thanh\s+toan|chuyển\s+khoản|chuyen\s+khoan|cod|sđt|sdt|gọi|goi|nhé|nhe|nha|ạ)\b)",
                address,
            )[0].strip(" ,;:")
            token_match = _ADDR_TOKEN.match(address)
            if token_match:
                yield token_match.group()
                continue
            if _POINTER.match(address) or _ADDRESS_DATE_OR_NONPLACE.search(address):
                continue
            address = _PHONE_TAIL.sub("", address).strip(" ,;:")
            # Stop at the next clause that is about something else.
            address = re.split(
                r"\s+(?:và|va|còn|con|rồi|roi|thế|the|vậy|vay|mà|with|với địa chỉ này|voi dia chi nay)\s+",
                address)[0]
            # A comma before a new clause ("…giao về Quận 3 nha, để anh tính tiền", "…12 Ngô Quyền, trả khi nhận hàng")
            # ends the address: an address part never starts with a pronoun, payment verb, or conjunction.
            # Case-sensitive: a place is written capitalised ("Giá Rai", "Phường Có…"), a new
            # clause is not.
            address = re.split(
                r",\s*(?=(?:để|de|nếu|neu|vì|vi|nhưng|nhung|thì|thi|mà|ma|còn|con|rồi|roi|"
                r"chị|chi|anh|em|mình|minh|bên|ben|shop|giá|gia|phí|phi|"
                r"tổng|tong|cho|có|co|không|khong|được|duoc|sđt|sdt|"
                r"trả|tra|thanh\s+toán|thanh\s+toan|nhận\s+hàng|nhan\s+hang|cod|chuyển\s+khoản|chuyen\s+khoan|"
                r"mất|mat|là\s+bao\s+nhiêu|la\s+bao\s+nhieu)\b)", address)[0]
            tail = _ADDRESS_QUERY_OR_PAYMENT_TAIL.search(address)
            if tail and not for_quote and shipping_question and not re.search(r"\d", address[:tail.start()]):
                continue
            address = _ADDRESS_QUERY_OR_PAYMENT_TAIL.sub("", address)
            address = _PHONE_TAIL.sub("", address)
            address = _ADDRESS_TAIL.sub("", address).strip(" ,;:")
            if _OLD_ADDRESS.search(address) or len(address) < 6:
                continue
            from ecommerce_callcenter_agent.perception.accents import _places, fold as _fold_addr

            addr_tokens = tuple(re.findall(r"[a-z0-9]+", _fold_addr(address)))
            places = _places()
            has_known_place = any(
                addr_tokens[i:i + size] in places
                for size in (4, 3, 2)
                for i in range(len(addr_tokens) - size + 1)
            )
            if not (has_known_place or re.search(
                    r"\d|quận|quan|phường|phuong|huyện|huyen|xã\b|xa\b|tỉnh|tinh|thành phố|thanh pho|\btp\.?|"
                    r"đường|duong|phố|pho|ngõ|ngo|hẻm|hem|chung cư|chung cu|tòa|toa|khu đô thị|khu do thi",
                    address, re.IGNORECASE)
                    or re.match(r"(?:số\s+|so\s+)?(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)", address,
                                re.IGNORECASE)):
                continue
            address = _digit_by_digit(re.sub(r"^(?:số|so)\s+", "", address, flags=re.IGNORECASE))
            # Spoken house numbers as digits: "bốn mươi hai Lý Thường Kiệt" -> "42 Lý Thường Kiệt".
            written = canonical("số " + address)
            yield re.sub(r"^số\s+", "", written)
        for token_match in reversed(list(_ADDR_TOKEN.finditer(text))):
            yield token_match.group()


def stated_delivery_address(state: dict) -> str | None:
    """The delivery address the customer last said in this call, house number in digits.

    Read from the customer's own words ("gửi về bốn mươi hai Lý Thường Kiệt, Quận 10"),
    because a free-form address carries no vault label and no perception slot. The model
    often quotes without it, and a quote with no address is priced for the default region,
    which turns a regional promotion into "not eligible". "Địa chỉ cũ" names no address.
    A later short form of an address said in full earlier ("giao về 26 Trần Duy Hưng" after
    "26 Trần Duy Hưng, Cầu Giấy, Hà Nội") means that full address.
    """
    candidates = list(_address_candidates(state))
    if not candidates:
        return None
    latest = candidates[0]
    for earlier in candidates[1:]:
        if len(earlier) > len(latest) and earlier.lower().startswith(latest.lower()):
            return earlier
    # Also check remembered full address in Call Brief when the customer gives the street/district
    # prefix without repeating the city ("44 Nguyễn Văn Cừ, Ninh Kiều" vs "..., Cần Thơ").
    remembered = _remembered_fact(state, "address")
    if isinstance(remembered, str) and len(remembered) > len(latest) \
            and remembered.strip().lower().startswith(latest.lower()):
        return remembered.strip()
    # If an earlier candidate in the same call is a city/province name (e.g. "Cần Thơ") and
    # the latest candidate is a street/district without that city, combine them for regional pricing.
    if not _ADDR_TOKEN.match(latest):
        for earlier in candidates[1:]:
            if _ADDR_TOKEN.match(earlier) or re.search(r"\d", earlier):
                continue
            if 1 <= len(earlier.split()) <= 3 and earlier.lower() not in latest.lower():
                return f"{latest}, {earlier}"
    return latest


def pending_address_update(state: dict) -> dict | None:
    """A unique pending order and a delivery address volunteered after its creation."""
    events = tool_events(state)
    handled = {(event.get("data") or {}).get("order_id") or event["args"].get("order_id")
               for event in events if event["ok"] and event["name"] == "order_update"
               and ((event.get("data") or {}).get("action") or event["args"].get("action"))
               == "update_address"}
    pending = [event for event in events if event["ok"] and event["name"] == "order_create"
               and (event.get("data") or {}).get("address_pending")
               and (event.get("data") or {}).get("order_id") not in handled]
    if len(pending) != 1:
        return None
    messages = state.get("messages") or []
    current = next((message for message in reversed(messages) if isinstance(message, HumanMessage)), None)
    if current is None or current.additional_kwargs.get("turn_id") != state.get("turn_id") \
            or current not in messages[pending[0]["index"] + 1:]:
        return None
    from ecommerce_callcenter_agent.agent.turn_kind import sentences
    from ecommerce_callcenter_agent.perception.intent import NO, reading_for_turn

    text = current.content
    if not isinstance(text, str) or (reading_for_turn(state) or {}).get("revokes", 0) >= NO:
        return None
    address = next((candidate for sentence in reversed(sentences(text))
                    if not sentence.endswith("?") and not re.search(
                        r"\b(?:nếu|neu|đừng|dung|không|khong|có thể|co the)\s+(?:\w+\s+){0,2}"
                        r"(?:giao|gửi|gui|ship|đổi|doi|cập nhật|cap nhat)\b", sentence, re.I)
                    for candidate in _address_candidates(
                        {"messages": [HumanMessage(content=sentence)]}, allow_bare=True)), None)
    order_id = (pending[0]["data"] or {}).get("order_id")
    if not order_id or not address:
        return None
    return {"order_id": order_id, "action": "update_address", "reason": address}


def _delivery_address(state: dict) -> str | None:
    """A delivery address the customer gave in this call (vault token or stated words) or memory."""
    value = None
    for entity in (state.get("perception") or {}).get("entities", []):
        if entity.get("name") in _ADDRESS_ENTITIES and isinstance(entity.get("value"), str):
            value = entity["value"]
    if value:
        return value
    stated = stated_delivery_address(state)
    if stated:
        return stated
    # If the customer did not explicitly state a new address in this call, fall back to a
    # valid remembered address in Call Brief (unless CRM orders already hold an "old address"
    # and the caller asked for "địa chỉ cũ", which tool_node resolves against CRM).
    facts = ((state.get("call_brief") or {}).get("profile_facts") or {})
    remembered = facts.get("address")
    if isinstance(remembered, dict):
        if remembered.get("status") == "disputed":
            remembered = None
        else:
            remembered = remembered.get("value")
    if isinstance(remembered, str) and remembered.strip():
        asked_old = any(
            isinstance(m, HumanMessage) and isinstance(m.content, str) and _OLD_ADDRESS.search(m.content)
            for m in state.get("messages") or []
        )
        crm_orders = (state.get("call_brief") or {}).get("orders") or []
        has_crm_addr = any(isinstance(o, dict) and o.get("address") for o in crm_orders)
        if not (asked_old and has_crm_addr):
            return remembered.strip()
    return None


def delivery_area_text(state: dict) -> str | None:
    """Remembered province/district for regional pricing & shipping quotes (never a street)."""
    facts = ((state.get("call_brief") or {}).get("profile_facts") or {})
    raw = facts.get("delivery_area")
    if isinstance(raw, dict):
        if raw.get("status") == "disputed":
            return None
        val = raw.get("value", raw)
    else:
        val = raw
    if isinstance(val, dict):
        parts = [str(val.get(k)).strip() for k in ("district", "province") if val.get(k)]
        return ", ".join(parts) if parts else None
    if isinstance(val, str) and val.strip():
        return val.strip()
    return None


def quote_address(state: dict) -> str | None:
    """Best known address or delivery area for ``pricing_get_quote`` (regional promos/shipping)."""
    area = next(_address_candidates(state, for_quote=True), None)
    address = _delivery_address(state)
    if area and address and address.casefold().startswith(area.casefold()):
        return address
    return area or address or delivery_area_text(state)


_WITHDRAWN_FACT_STATUSES = frozenset({"deleted", "rejected", "superseded", "revoked", "disputed"})


def _remembered_fact(state: dict, name: str, *, customer_only: bool = False) -> Any:
    """Read a remembered customer fact from Call Brief or the full retrieved profile.

    Checking ``retrieval_context.profile.data`` as a fallback ensures MAX_PROFILE_FACTS
    truncation in the prompt brief never causes checkout/prefetch guards to forget a
    customer-stated variant attribute (e.g. size/color) on returning calls.
    """
    sources = (
        (state.get("call_brief") or {}).get("profile_facts") or {},
        ((state.get("retrieval_context") or {}).get("profile") or {}).get("data") or {},
    )
    for facts in sources:
        if not isinstance(facts, dict) or name not in facts:
            continue
        raw = facts.get(name)
        if not isinstance(raw, dict):
            return raw
        if str(raw.get("status") or "").casefold() in _WITHDRAWN_FACT_STATUSES:
            continue
        if customer_only and raw.get("source_kind") not in (None, "customer_utterance"):
            continue
        val = raw.get("value")
        if val is not None:
            return val
    return None


def _remembered_variant_attr(state: dict, name: str, parent: str, resolver: ProductResolver) -> Any:
    """Remembered customer-stated size/color when ``parent`` matches a remembered product."""
    val = _remembered_fact(state, name, customer_only=True)
    if val is None or not resolver.has_variants(parent):
        return None
    # Verify the remembered attribute belongs to a variant of this product AND this product
    # was previously discussed/advised (never apply a shoe size to an unrelated product).
    brief = state.get("call_brief") or {}
    prior_skus = [
        _remembered_fact(state, "variant_sku"),
        _remembered_fact(state, "product_advised"),
        _remembered_fact(state, "product_interest"),
        *(brief.get("current_interest") or []),
        *((q.get("variant_sku") or q.get("sku")) for q in (brief.get("products_advised") or []) if isinstance(q, dict)),
    ]
    if not any(isinstance(s, str) and resolver.same_product(s, parent) for s in prior_skus if s):
        return None
    norm_val = _norm(val)
    if any(_norm(v.get(name)) == norm_val for v in resolver.variants(parent) if v.get(name) is not None):
        return val
    return None


def checkout_view(state: dict, resolver: ProductResolver | None = None, *,
                  focus: str | None = None) -> dict:
    """Derive the transaction state of this call. Pure; never writes.

    ``focus`` evaluates one named product instead of the one under discussion, for an
    order that names a second product (split orders, an added item).
    """
    resolver = resolver or default_resolver()
    events = tool_events(state)
    focus = focus if resolver.parent_of(focus) else _focus_product(state, events, resolver)
    view: dict[str, Any] = {"status": "no_product", "focus": None}
    identity_ok = (state.get("identity") or {}).get("status") == "resolved"
    consent = _consent(state)
    view["consent"] = consent
    view["identity_resolved"] = identity_ok
    if focus is None:
        return view
    parent = resolver.parent_of(focus)
    size = (current_variant_attribute(state, "size") or _slot_value(state, "size", parent, resolver)
            or _latest_entity(state, "size") or _remembered_variant_attr(state, "size", parent, resolver))
    color = (current_variant_attribute(state, "color") or _slot_value(state, "color", parent, resolver)
             or _latest_entity(state, "color") or _remembered_variant_attr(state, "color", parent, resolver))
    chosen = resolver.variant(focus)
    if chosen is not None and (
            (size is not None and str(size).upper() != str(chosen.get("size")).upper())
            or (color is not None and _norm(color) != _norm(chosen.get("color")))):
        # The variant quoted earlier is not the size/colour the customer has now asked
        # for: choose again from the product, never keep the stale variant.
        focus = parent
    variant = resolver.resolve_variant(focus, size=size, color=color)
    needs_variant = resolver.has_variants(parent) and variant is None
    target = variant or (None if needs_variant else parent)
    qty = _qty(state, parent, resolver)
    quote = _quote_for(target, events) if target else None
    stock = _stock_for(target, events, resolver) if target else None
    order = _order_for(parent, events, resolver)
    view.update({
        "focus": {"parent_sku": parent, "variant_sku": variant,
                  "name": (resolver.product(parent) or {}).get("name")},
        "target_sku": target, "qty": qty, "payment": _payment(state),
        "address": _delivery_address(state),
        "missing": resolver.missing_attributes(parent, size=size, color=color)
        if needs_variant else [],
        "quote": quote, "stock": stock, "order": order,
    })
    if quote:
        view["price_disclosed"] = _disclosures(state, parent, quote["final_price_vnd"], resolver)
        view["disclosed_at"] = _disclosure_index(state, quote["final_price_vnd"])
        previous = _previous_call_price(state, parent, resolver)
        # A price heard on an earlier call that differs from today's is a new price, and
        # the customer has to hear it before agreeing to it.
        view["price_changed_since_previous_call"] = (
            previous is not None and previous != quote["final_price_vnd"])
        # Any price the customer has heard for this product -- an earlier call, or a quote
        # of another variant read out in this call. If today's unit price is none of them,
        # the customer has not heard the price they would be charged.
        heard = {previous} if previous is not None else set()
        for event in events:
            data = event.get("data") or {}
            if event["name"] == "pricing_get_quote" and event["ok"] \
                    and resolver.same_product(data.get("sku"), parent) \
                    and isinstance(data.get("final_price_vnd"), int) \
                    and _disclosure_index(state, data["final_price_vnd"]) is not None:
                heard.add(data["final_price_vnd"])
        view["price_changed_since_heard"] = bool(heard) and quote["final_price_vnd"] not in heard
    if order:
        view["status"] = "committed"
    elif needs_variant:
        view["status"] = "needs_variant"
    elif _is_stock_insufficient(stock, qty):
        view["status"] = "out_of_stock"
    elif qty >= 2:
        view["status"] = "multi_unit"
    elif quote is None:
        view["status"] = "needs_quote"
    elif not _price_heard(view):
        view["status"] = "needs_disclosure"
    elif consent is None or not _consent_after_price(view):
        view["status"] = "awaiting_consent"
    elif not identity_ok:
        view["status"] = "needs_identity"
    else:
        view["status"] = "ready"
    return view


def _price_heard(view: dict) -> bool:
    sources = view.get("price_disclosed") or []
    if "this_call" in sources:
        return True
    return "previous_call" in sources and not view.get("price_changed_since_previous_call")


def _consent_after_price(view: dict) -> bool:
    """Consent counts only for a price the customer had already heard.

    A price stored from an earlier call (and unchanged today) was heard before this call
    began. A price heard only in this call must precede the request: "lên đơn" said before
    a different variant price was read out is not agreement to that price.
    """
    consent = view.get("consent")
    if consent is None:
        return False
    sources = view.get("price_disclosed") or []
    if "previous_call" in sources and not view.get("price_changed_since_previous_call"):
        return True
    disclosed = view.get("disclosed_at")
    return disclosed is not None and disclosed < consent["index"]


def order_args_from_view(view: dict) -> dict | None:
    """The single-line ``order_create`` arguments a ready checkout describes, or None."""
    quote = view.get("quote") or {}
    if view.get("status") != "ready" or view.get("qty") != 1 or not view.get("target_sku") \
            or not isinstance(quote.get("final_price_vnd"), int):
        return None
    args = {"sku": view["target_sku"], "qty": 1, "price_vnd": quote["final_price_vnd"],
            "payment": view.get("payment") or "COD"}
    if view.get("address"):
        args["address"] = view["address"]
    return args


def assemble_order_create(state: dict, args: dict) -> dict:
    """Repair a model-issued single-line order; never change the product.

    The product is the one the model ordered. Within it: a parent SKU becomes the variant
    of the size/colour the customer asked for, the price is the quoted unit price of that
    exact SKU (with the promotion the quote applied), and a missing payment defaults to
    COD. Without a quote for that SKU the call is passed through for the backend to check.
    Multi-line orders are returned unchanged.
    """
    lines = args.get("lines")
    single_sku, single_qty = args.get("sku"), args.get("qty")
    if not lines and single_sku and type(single_qty) is int and single_qty > 1:
        # The backend requires exact quoted lines, including separate discounted units.
        for event in reversed(tool_events(state)):
            if not event["ok"] or event["name"] != "pricing_quote_order":
                continue
            units = event["data"].get("units") or []
            if len(units) == single_qty and all(
                u.get("sku") == single_sku and type(u.get("final_price_vnd")) is int for u in units
            ):
                quoted = Counter(u["final_price_vnd"] for u in units)
                lines = [{"sku": single_sku, "qty": qty, "price_vnd": price}
                         for price, qty in quoted.items()]
                args = {k: v for k, v in args.items() if k not in {"sku", "qty", "price_vnd"}}
                args["lines"] = lines
                break
    grouped_qty = (lines[0].get("qty", 1) if isinstance(lines, list) and len(lines) == 1
                   and isinstance(lines[0], dict) else 1)
    multi_unit = isinstance(lines, list) and (
        len(lines) != 1 or (isinstance(grouped_qty, int) and not isinstance(grouped_qty, bool)
                            and grouped_qty > 1))
    if multi_unit:
        assembled = dict(args)
        if "payment" not in assembled:
            assembled["payment"] = "COD"
        submitted = Counter()
        valid_lines = True
        for order_line in args["lines"]:
            if (not isinstance(order_line, dict)
                    or not isinstance(order_line.get("sku"), str)
                    or not order_line.get("sku")
                    or not isinstance(order_line.get("qty", 1), int)
                    or isinstance(order_line.get("qty", 1), bool)
                    or order_line.get("qty", 1) < 1):
                valid_lines = False
                break
            submitted[order_line["sku"]] += order_line.get("qty", 1)
        if valid_lines and submitted:
            for event in reversed(tool_events(state)):
                if not event.get("ok") or event.get("name") != "pricing_quote_order":
                    continue
                units = (event.get("data") or {}).get("units")
                quoted = Counter(
                    unit["sku"] for unit in units
                    if isinstance(unit, dict) and isinstance(unit.get("sku"), str)
                ) if isinstance(units, list) else Counter()
                if quoted != submitted:
                    continue
                codes = {code for unit in units if isinstance(unit, dict)
                         for code in [_price_promo(unit.get("applied_promos"))] if code}
                if len(codes) == 1:
                    assembled["promo_code"] = next(iter(codes))
                break
        return assembled
    line = args["lines"][0] if isinstance(args.get("lines"), list) else args
    if not isinstance(line, dict):
        return args
    view = checkout_view(state, focus=line.get("sku"))
    qty = line.get("qty", 1)
    if qty != 1 or not view.get("target_sku") or not view.get("quote"):
        return args
    resolver = default_resolver()
    if not resolver.same_product(line.get("sku"), view["target_sku"]):
        return args
    payment = args.get("payment") if args.get("payment") in PAYMENTS else view["payment"]
    assembled = {"sku": view["target_sku"], "qty": 1,
                 "price_vnd": view["quote"]["final_price_vnd"], "payment": payment}
    for key in ("address", "promo_code", "basket_skus"):
        if args.get(key):
            assembled[key] = args[key]
    if "address" not in assembled and view.get("address"):
        assembled["address"] = view["address"]
    if view["quote"].get("price_promo"):
        # The price is the quote's, so the promotion that produced it travels with it, even
        # over a 0đ code (free COD) the model named.
        assembled["promo_code"] = view["quote"]["price_promo"]
    return assembled


def _order_sku(state: dict, order_id: object) -> str | None:
    """The SKU of an order the customer owns, from the brief or an order lookup this call."""
    if not isinstance(order_id, str):
        return None
    orders = list((state.get("call_brief") or {}).get("orders") or [])
    for event in tool_events(state):
        if event["name"] == "order_status" and event["ok"]:
            orders.extend((event["data"] or {}).get("orders") or [])
    for order in orders:
        if isinstance(order, dict) and order.get("order_id") == order_id:
            return order.get("variant_sku") or order.get("sku")
    return None


def assemble_order_update(state: dict, args: dict) -> dict:
    """Resolve an exchange's replacement variant through the catalog.

    The model used to compose variant SKUs from their pattern and could invent one that does
    not exist. The replacement is the variant of the ordered product with the size (and
    colour) the customer asked for; an unspecified colour stays the ordered one.
    """
    if args.get("action") != "exchange_size":
        return args
    resolver = default_resolver()
    requested = args.get("new_variant_sku")
    if resolver.is_variant(requested):
        return args
    ordered = _order_sku(state, args.get("order_id"))
    parent = resolver.parent_of(ordered) or resolver.parent_of(requested)
    if parent is None:
        return args
    size = _latest_entity(state, "size_new") or _latest_entity(state, "size")
    color = _latest_entity(state, "color") or (resolver.variant(ordered) or {}).get("color")
    variant = resolver.resolve_variant(parent, size=size, color=color)
    return {**args, "new_variant_sku": variant} if variant else args


#: A sentence that asks the customer to decide, as the agent words it ("chị xác nhận giúp em
#: nhé", "chị có muốn em đổi sang size 42 không"): a decision verb plus the shape of a request.
_ASKS_DECISION = re.compile(
    r"(?:xác nhận|đồng ý|có muốn|nếu (?:\w+ ){0,2}muốn|muốn em (?:thực hiện|lên|đổi|tạo|đặt|chốt))")
_ASKS_SHAPE = re.compile(r"(?:\?|(?<!\w)nhé(?!\w)|(?<!\w)giúp(?!\w)|(?<!\w)không(?!\w))")


def asked_after_customer(state: dict) -> bool:
    """The agent's last words are a question to the customer that the customer has not answered.

    "Chị muốn đổi lên một size" is a wish, and the agent then asked "chị xác nhận giúp em
    nhé". At the end of the call (no new customer words) that wish is still the latest thing
    the customer said, so the cited words match, but the customer never answered the question
    that followed: acting then is acting without the decision.
    """
    messages = state.get("messages") or []
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)),
                     default=-1)
    reply = None
    for message in messages[last_human + 1:]:
        if isinstance(message, AIMessage) and not message.tool_calls \
                and isinstance(message.content, str) and message.content.strip():
            reply = message.content
    if not reply:
        return False
    return any(_ASKS_DECISION.search(sentence) and _ASKS_SHAPE.search(sentence)
               for sentence in re.split(r"(?<=[.!?])\s+", reply.lower()))


def consent_refusal(state: dict, *, changing: bool = False) -> str | None:
    """Why the customer's latest words are not yet a decision to act, or None.

    The go-ahead has to be for this kind of act: telling the shop to change an address is not
    telling it to place an order, and the reverse (``changing`` says which is being asked).

    The decision is read once per turn (``perception.intent``): the customer told the shop
    to act now, or agreed to the agent's offer to. Uncertain is not yes, and neither is a
    turn that could not be read: the host refuses and the model asks the customer.
    """
    from ecommerce_callcenter_agent.perception.intent import YES, reading_at

    messages = list(state.get("messages") or [])
    # The customer's latest words decide: a go-ahead followed by a new question is not one.
    latest = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=None)
    reading = reading_at(state, latest) if latest is not None else None
    wrong_kind = "dat_moi" if changing else "thay_doi"
    if reading is not None and reading["acts_now"] >= YES and not reading.get("deferral") \
            and reading.get("order_topic") != wrong_kind:
        return None
    return "customer_confirmation_required"


def unstated_attributes(state: dict, sku: object) -> list[str]:
    """Size/colour of a variant order that the customer never chose.

    A choice counts when the customer said it (this call, as an entity or a working slot)
    or it is remembered for them (profile facts), or when the product offers only one
    value in stock. Otherwise the model picked it for them: "xám" when the customer never
    said a colour is a guess on someone else's purchase.
    """
    resolver = default_resolver()
    variant = resolver.variant(sku)
    if variant is None:
        return []
    parent = resolver.parent_of(sku)
    def remembered(name: str):
        return _remembered_fact(state, name, customer_only=True)

    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

    said = " ".join(normalise(canonical(m.content)) for m in state.get("messages") or []
                    if isinstance(m, HumanMessage) and isinstance(m.content, str))

    def in_words(value) -> bool:
        # Perception can miss a value the customer did say; their own words still count.
        word = normalise(str(value)) if value is not None else ""
        return bool(word) and re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", said) is not None

    missing = []
    for name in ("size", "color"):
        stated = _slot_value(state, name, parent, resolver) or _latest_entity(state, name) \
            or remembered(name) or (variant.get(name) if in_words(variant.get(name)) else None)
        options = {str(v.get(name)).upper() for v in resolver.variants(parent)
                   if v.get("stock", 1) and v.get(name) is not None}
        if stated is None and len(options) > 1:
            missing.append(name)
    return missing


COD_MAX_VND = 10_000_000


def _chosen_despite_unmet_need(state: dict, sku: object) -> bool:
    """False when the product misses a stated need and the customer never chose it.

    A bare go-ahead, after the agent itself said the product misses something the
    customer needs and offered to look for another model, does not choose that product.
    However:
    * once ``product_misses_stated_need`` has already warned/blocked once in an earlier turn
      of this session and the customer confirms ordering again, do not block a second time;
    * if the product was already remembered as ``product_advised`` (or ``product_focus``)
      from an earlier session/turn and the agent did not just ask to switch to another model,
      the customer's confirmation closes the deal on that advised product;
    * naming the product (or uniquely naming its brand among products discussed) chooses it.
    """
    from ecommerce_callcenter_agent.agent.advisor import advice_check
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    parent = resolver.parent_of(sku) if isinstance(sku, str) else None
    if parent is None or advice_check(state, parent) is None:
        return True

    turn_id = state.get("turn_id")
    if any(isinstance(item, dict) and item.get("reason_code") == "product_misses_stated_need"
           and item.get("turn_id") != turn_id
           for item in (state.get("rejected_calls") or [])):
        return True

    def names(text: object) -> bool:
        return isinstance(text, str) and any(
            resolver.parent_of(found) == parent for _, found in product_mentions(text))

    product_info = resolver.product(parent) or {}
    brand = _norm(product_info.get("brand") or "")

    def names_unique_brand(text: object) -> bool:
        if not brand or not isinstance(text, str):
            return False
        norm_text = _norm(text)
        if not re.search(rf"(?<!\w){re.escape(brand)}(?!\w)", norm_text):
            return False
        events = tool_events(state)
        discussed = {resolver.parent_of(e.get("args", {}).get("sku") or (e.get("data") or {}).get("sku"))
                     for e in events if e.get("name") in {"pricing_get_quote", "inventory_check"}}
        for q in ((state.get("call_brief") or {}).get("products_advised") or []):
            if isinstance(q, dict):
                discussed.add(resolver.parent_of(q.get("variant_sku") or q.get("sku")))
        same_brand = {p for p in discussed if p and _norm((resolver.product(p) or {}).get("brand")) == brand}
        return same_brand <= {parent}

    messages = state.get("messages") or []
    if any(isinstance(m, HumanMessage) and (names(m.content) or names_unique_brand(m.content))
           for m in messages):
        return True
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)),
                     default=None)
    prev_reply = ""
    if last_human is not None:
        for message in reversed(messages[:last_human]):
            if isinstance(message, AIMessage) and isinstance(message.content, str) \
                    and message.content.strip():
                prev_reply = message.content
                break

    # Check if this product was already the remembered product_advised / recommended focus.
    brief_facts = ((state.get("call_brief") or {}).get("profile_facts") or {})
    advised = brief_facts.get("product_advised")
    advised = advised.get("value") if isinstance(advised, dict) else advised
    focus = state.get("product_focus") or {}
    prior_focus = (focus.get("customer_chose") or focus.get("recommended")
                   if isinstance(focus, dict) and focus.get("turn_id") != turn_id else None)
    already_advised = any(
        isinstance(candidate, str) and resolver.same_product(candidate, parent)
        for candidate in (advised, prior_focus)
    )
    if already_advised:
        steered_away = bool(
            prev_reply
            and re.search(r"(?:tìm|xem|đổi\s+sang)\s+mẫu\s+khác", prev_reply, re.I)
            and not re.search(r"lên\s+đơn|chốt|giữ\s+mẫu", prev_reply, re.I)
        )
        if not steered_away:
            return True

    if not prev_reply:
        return False
    questions = re.findall(r"[^.!?]*\?", prev_reply)
    if questions and (names(questions[-1]) or names_unique_brand(questions[-1])):
        # Do not treat an "A hay B?" alternative question as choosing A on a bare "ok" unless A was already advised.
        if not re.search(r"\bhay\b", questions[-1], re.I) or already_advised:
            return True
    return False


#: Unambiguous drop/retraction verbs on folded text. Bare "bo", "tru", and "loai" are
#: intentionally excluded because accent-folding collides them with "chạy bộ" / "bộ lõi" /
#: "bố mẹ", "túi trữ sữa", and "loại nào" (type/kind). Accented "bỏ" is matched separately.
_RETRACT_CLAUSE = re.compile(
    r"\b(?:bo di|bo bot|bo ra|bo lai|bo qua|bo truoc|"
    r"loai bo|loai ra|"
    r"khong lay|khong mua|khong dat|khong can|huy)\b"
)
_RETRACT_ACCENTED = re.compile(r"(?<!\w)bỏ(?!\w)", re.IGNORECASE)
_RE_SELECT_CLAUSE = re.compile(
    r"\b(?:lay lai|them lai|giu lai|dat lai|chot them|lay them|mua them|van lay|van mua)\b"
)


def _session_product_pool(state: dict, resolver: ProductResolver) -> set[str]:
    """Every parent SKU discussed or advised in this session / Call Brief."""
    pool: set[str] = set()
    brief = state.get("call_brief") or {}
    for q in brief.get("products_advised") or []:
        if isinstance(q, dict):
            p = resolver.parent_of(q.get("variant_sku") or q.get("sku"))
            if p:
                pool.add(p)
    for sku in brief.get("current_interest") or []:
        p = resolver.parent_of(sku)
        if p:
            pool.add(p)
    for line in state.get("cart") or []:
        if isinstance(line, dict):
            p = resolver.parent_of(line.get("sku"))
            if p:
                pool.add(p)
    for event in tool_events(state):
        data = event.get("data") if event.get("ok") else None
        if not isinstance(data, dict):
            continue
        for sku in [data.get("sku"), *(u.get("sku") for u in data.get("units") or [] if isinstance(u, dict))]:
            p = resolver.parent_of(sku)
            if p:
                pool.add(p)
    return pool


def _clause_products(clause: str, pool: set[str], resolver: ProductResolver) -> set[str]:
    """Parent SKUs identified in ``clause`` by explicit mention or unique 2-word noun in ``pool``."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    found = {resolver.parent_of(sku) for _, sku in product_mentions(clause)} - {None}
    if found or not pool:
        return found
    flat_clause = _norm(clause)
    # Match a distinctive 2-word category head ("xe day", "may ham", "noi chien") uniquely
    # identifying one product in the session's active product pool.
    head_map: dict[str, set[str]] = {}
    for parent in pool:
        words = re.findall(r"[a-z0-9]+", _norm((resolver.product(parent) or {}).get("name") or ""))
        if len(words) >= 2:
            head_map.setdefault(" ".join(words[:2]), set()).add(parent)
    for head, skus in head_map.items():
        if len(skus) == 1 and re.search(rf"(?<!\w){re.escape(head)}(?!\w)", flat_clause):
            found.update(skus)
    return found


def retracted_skus(state: dict, resolver: ProductResolver | None = None) -> set[str]:
    """Parent SKUs the customer explicitly dropped/rejected in this call and did not re-select."""
    resolver = resolver or default_resolver()
    pool = _session_product_pool(state, resolver)
    retracted: set[str] = set()
    # 1) Structured perception retractions (in chronological turn order).
    for entity in (state.get("perception") or {}).get("entities", []):
        if entity.get("name") not in {"sku", "product_name"}:
            continue
        parent = resolver.parent_of(entity.get("value"))
        if not parent:
            continue
        if entity.get("polarity") == "retract":
            retracted.add(parent)
        elif entity.get("polarity") == "assert":
            retracted.discard(parent)
    # 2) Explicit drop clauses in customer turns ("còn xe đẩy thì bỏ đi", "bỏ mẫu X").
    for message in state.get("messages") or []:
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        for clause in re.split(r"[,.;!?\n]+", message.content):
            flat = _norm(clause)
            if not flat:
                continue
            if (_RETRACT_CLAUSE.search(flat) or _RETRACT_ACCENTED.search(clause)) \
                    and not re.search(r"\b(?:khong|dung) bo\b", flat):
                retracted.update(_clause_products(clause, pool, resolver))
            elif _RE_SELECT_CLAUSE.search(flat):
                retracted.difference_update(_clause_products(clause, pool, resolver))
    return retracted


def order_quantities(args: dict) -> Counter:
    lines = args["lines"] if isinstance(args.get("lines"), list) else [args]
    quantities = Counter()
    for line in lines:
        if isinstance(line, dict):
            sku, qty = line.get("sku"), line.get("qty", 1)
            if isinstance(sku, str) and isinstance(qty, int) and not isinstance(qty, bool):
                quantities[sku] += qty
    return quantities


def _repeats_committed_lines(state: dict, args: dict) -> bool:
    """An ambiguous continuation cannot put committed items into a changed basket."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    submitted = order_quantities(args)
    repeated = set()
    for event in tool_events(state):
        if event["name"] != "order_create" or not event["ok"] or not event["data"].get("order_id"):
            continue
        prior = order_quantities(event["args"])
        if prior != submitted:
            repeated.update(prior.keys() & submitted.keys())
    if not repeated:
        return False
    text = current_customer_message(state)
    extra = re.match(r"^(?:\w+ ){0,5}(?:mua|lay|dat|chot) them\b", _norm(text))
    named = {sku for _, sku in product_mentions(text or "")}
    return not (extra and repeated <= named)


def _duplicates_exchange(state: dict, args: dict) -> bool:
    """A repeat of an exchange cannot create a new sale for its replacement item."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    words = _norm(current_customer_message(state))
    if re.search(r"\b(?:(?:mua|lay|dat) (?:them|rieng)|don (?:moi|khac|rieng))\b", words):
        return False
    products = order_quantities(args)
    resolver = default_resolver()
    return any(
        event["ok"] and event["name"] == "order_update"
        and event["args"].get("action") in {"exchange_product", "exchange_size"}
        and any(resolver.same_product(event["args"].get("new_variant_sku"), item) for item in products)
        for event in tool_events(state)
    )


def order_refusal(state: dict, args: dict) -> str | None:
    """Why the host refuses this order, or None. Structural checks only.

    * the customer's latest words must decide, not only ask (``consent_refusal``);
    * no line may contain a product the customer explicitly dropped/retracted;
    * a single-unit order must not charge a price the customer has not heard when they did
      hear another one (a promotion ended, a variant costs more). Multi-unit orders are
      checked against their order-level quote by the action guard instead.
    """
    refusal = consent_refusal(state)
    if refusal:
        return refusal
    if _repeats_committed_lines(state, args):
        return "order_includes_committed_items"
    if _duplicates_exchange(state, args):
        return "exchange_is_not_new_purchase"
    from ecommerce_callcenter_agent.agent.basket import (
        basket_refusal, historical_basket_unverified, resumed_basket,
    )

    if historical_basket_unverified(state):
        return "historical_basket_needs_confirmation"
    if unmatched_returning_quote(state) and not resumed_basket(state):
        return "historical_product_needs_confirmation"
    resolver = default_resolver()
    submitted_lines = args["lines"] if isinstance(args.get("lines"), list) and args["lines"] else [args]
    retracted = retracted_skus(state, resolver)
    if retracted and any(
        isinstance(ln, dict) and resolver.parent_of(ln.get("sku")) in retracted
        for ln in submitted_lines
    ):
        return "product_retracted"
    stock_err = _stock_refusal(state, submitted_lines, resolver)
    if stock_err:
        return stock_err
    payment = args.get("payment") if args.get("payment") in PAYMENTS else _payment(state)
    if payment == "COD":
        total = _order_total_vnd(state, submitted_lines)
        if total is not None and total > COD_MAX_VND:
            return "cod_over_limit"
    multi = (isinstance(args.get("lines"), list) and (
        len(args["lines"]) > 1 or any(isinstance(line, dict) and line.get("qty", 1) != 1
                                      for line in args["lines"]))) \
        or (isinstance(args.get("qty"), int) and args["qty"] > 1)
    if multi:
        return basket_refusal(state, args)
    line = args["lines"][0] if isinstance(args.get("lines"), list) and args["lines"] else args
    if isinstance(line, dict) and unstated_attributes(state, line.get("sku")):
        return "variant_not_chosen"
    if isinstance(line, dict) and not _chosen_despite_unmet_need(state, line.get("sku")):
        return "product_misses_stated_need"
    view = checkout_view(state, focus=line.get("sku") if isinstance(line, dict) else None)
    if view.get("quote") and view.get("price_changed_since_heard"):
        return "price_not_disclosed"
    return basket_refusal(state, assemble_order_create(state, args))


def _basket_total_vnd(state: dict, view: dict) -> int | None:
    """Latest quoted basket total in VND, for checking payment policy thresholds."""
    for event in reversed(tool_events(state)):
        if event.get("name") == "pricing_quote_order" and event.get("ok"):
            data = event.get("data") or {}
            for key in ("final_total_vnd", "total_vnd"):
                val = data.get(key)
                if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                    return val
    quote = view.get("quote") or {}
    unit_price = quote.get("final_price_vnd")
    qty = view.get("qty") or 1
    if isinstance(unit_price, int) and isinstance(qty, int) and qty >= 1:
        return unit_price * qty
    return None


def checkout_projection(state: dict) -> dict:
    """What the model is shown: status and what is still missing, never a decision to make."""
    view = checkout_view(state)
    focus = view.get("focus") or {}
    projection = {"status": view["status"], "product": focus.get("name"),
                  "sku": view.get("target_sku") or focus.get("parent_sku")}
    if view.get("missing"):
        projection["missing"] = view["missing"]
    if view.get("quote"):
        projection["unit_price_vnd_today"] = view["quote"]["final_price_vnd"]
        projection["price_disclosed"] = view.get("price_disclosed") or []
        if view.get("price_changed_since_previous_call") and "this_call" not in projection["price_disclosed"]:
            projection["price_changed_before_disclosure"] = True
    total_vnd = _basket_total_vnd(state, view)
    if total_vnd is not None and total_vnd > COD_MAX_VND:
        projection["total_vnd_today"] = total_vnd
        projection["cod_allowed"] = False
        projection["payment_policy"] = (
            "Đơn trên 10.000.000đ KHÔNG nhận COD; phải báo rõ ngay cho khách cần chuyển khoản "
            "trước (hoặc đặt số lượng ≤ 10.000.000đ nếu muốn COD), không hẹn giao COD."
        )
    if view.get("order"):
        projection["order_id"] = view["order"]["order_id"]
    if view.get("status") == "out_of_stock":
        stock = view.get("stock") or {}
        projection["in_stock"] = False
        for key in ("qty", "restock_expected", "discontinued", "successor_sku"):
            if stock.get(key) is not None:
                projection[key] = stock[key]
    if projection["status"] in {"awaiting_consent", "ready", "needs_identity"}:
        # Whether the customer has agreed is the model's reading, not a status to obey.
        projection["status"] = "quoted"
    return projection
