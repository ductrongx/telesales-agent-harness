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
from ecommerce_callcenter_agent.agent.turn_kind import consents_to_order, previous_agent_reply, revokes_order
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


def _slot_value(state: dict, name: str, parent: str, resolver: ProductResolver) -> Any:
    found = None
    for ref, slot in (state.get("working_slots") or {}).items():
        scope = slot.get("scope") or ""
        if slot.get("name") == name and scope.startswith("product:") \
                and resolver.same_product(scope.split(":", 1)[1], parent):
            found = slot.get("value")
    return found


def _focus_product(state: dict, events: list[dict], resolver: ProductResolver) -> str | None:
    """The product under discussion, most recent evidence first.

    The customer's own words this turn come first: "nhà anh chọn AirPure Y" names the
    product, whatever was quoted earlier or is remembered from the last call. Ordering
    the remembered product because the customer used a name perception did not turn into
    a SKU entity is the one failure this function must never have.
    """
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    named = product_mentions(current_customer_message(state))
    if named and len({resolver.parent_of(sku) for _, sku in named}) == 1:
        return named[-1][1]
    turn_id = state.get("turn_id")
    for entity in reversed((state.get("perception") or {}).get("entities", [])):
        if entity.get("name") == "sku" and entity.get("source_turn_id") == turn_id \
                and resolver.parent_of(entity.get("value")):
            return str(entity["value"])
    cart = state.get("cart") or []
    if len(cart) == 1 and resolver.parent_of(cart[0].get("sku")):
        return cart[0]["sku"]

    def looked_up(this_turn: bool) -> str | None:
        for event in reversed(events):
            if (event.get("turn_id") == turn_id) != this_turn:
                continue
            if event["name"] in {"pricing_get_quote", "inventory_check"} and event["ok"]:
                sku = (event.get("data") or {}).get("sku") or event["args"].get("sku")
                if resolver.parent_of(sku):
                    return str(sku)
        return None

    # A product priced or checked this turn is the one this turn is about.
    current = looked_up(this_turn=True)
    if current:
        return current
    # Before any earlier lookup: the product the last reply advised or the customer chose
    # (agent.advice). "The last product priced" was the alternative the agent had compared
    # as often as the machine it recommended.
    from ecommerce_callcenter_agent.agent.advice import focus_sku

    focused = focus_sku(state)
    if focused and resolver.parent_of(focused):
        return focused
    earlier = looked_up(this_turn=False)
    if earlier:
        return earlier
    slot = (state.get("working_slots") or {}).get(PRODUCT_SLOT) or {}
    if resolver.parent_of(slot.get("value")):
        return str(slot["value"])
    brief = state.get("call_brief") or {}
    advised = (brief.get("profile_facts") or {}).get("product_advised")
    advised = advised.get("value") if isinstance(advised, dict) else advised
    if isinstance(advised, str) and resolver.parent_of(advised):
        # The product advised to this customer or chosen by them; what they only asked
        # about comes after it.
        return advised
    interest = (brief.get("profile_facts") or {}).get("product_interest")
    interest = interest.get("value") if isinstance(interest, dict) else interest
    if isinstance(interest, str) and resolver.parent_of(interest):
        return interest
    for sku in brief.get("current_interest") or []:
        if resolver.parent_of(sku):
            return str(sku)
    for quote in brief.get("products_advised") or []:
        if isinstance(quote, dict):
            sku = quote.get("variant_sku") or quote.get("sku")
            if resolver.parent_of(sku):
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
    """The latest customer order request in this call that was not taken back."""
    messages = list(state.get("messages") or [])
    consent = None
    for index, message in enumerate(messages):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        previous = previous_agent_reply(state, index)
        if consents_to_order(message.content, previous):
            consent = {"index": index, "turn_id": message.additional_kwargs.get("turn_id"),
                       "text": message.content}
        elif consent is not None and revokes_order(message.content):
            consent = None
    return consent


def _payment(state: dict) -> str:
    value = _latest_entity(state, "payment")
    return value if value in PAYMENTS else "COD"


def _qty(state: dict, parent: str, resolver: ProductResolver) -> int:
    for line in state.get("cart") or []:
        if resolver.same_product(line.get("sku"), parent):
            qty = line.get("qty", 1)
            return qty if isinstance(qty, int) and not isinstance(qty, bool) and qty > 0 else 1
    return 1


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


#: "giao về 14 Lê Duẩn, Hải Châu", "địa chỉ giao là ...": the address follows the verb.
_ADDRESS_CUE = re.compile(
    r"\b(?:giao|gửi|ship)\s+(?:hàng\s+|máy\s+|đơn\s+|giúp\s+\w+\s+)?(?:về|tới|đến)\s+(?:địa chỉ\s+)?"
    r"|\bđịa chỉ(?:\s+giao(?:\s+hàng)?)?(?:\s+hiện tại)?(?:\s+của\s+\w+)?"
    r"(?:\s+(?:vẫn là|hiện là|đang là|vẫn|là|mới là|mới))?\s*:?\s+", re.IGNORECASE)
#: "địa chỉ này", "địa chỉ đó", "địa chỉ trong hồ sơ": a reference, not an address.
_POINTER = re.compile(r"^(?:này|đó|kia|ấy|trên|cũ|trong hồ sơ|của\s+\w+|mình|chị|anh|em)\b",
                      re.IGNORECASE)
_ADDRESS_TAIL = re.compile(
    r"(?:\s*,?\s*(?:nhé|nha|nhá|nhe|ạ|em|giúp\s+\w+|cho\s+\w+|luôn|với|đi|được không|"
    r"thì sao|có được không|chứ|à|hả|nhỉ|đấy|đó|thôi)\s*)+$", re.IGNORECASE)
_OLD_ADDRESS = re.compile(r"\b(?:địa chỉ cũ|chỗ cũ|như cũ|như lần trước|nhà cũ)\b", re.IGNORECASE)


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


def _address_candidates(state: dict):
    """Every address the customer said in this call, latest first."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import canonical

    for message in reversed(state.get("messages") or []):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        text = message.content
        for cue in reversed(list(_ADDRESS_CUE.finditer(text))):
            # A sentence ends at punctuation followed by a space; "TP.HCM" is one word.
            address = re.split(r"[.?!](?=\s|$)|\n", text[cue.end():cue.end() + 140])[0] \
                .strip(" ,;:")
            if _POINTER.match(address):
                continue
            # Stop at the next clause that is about something else.
            address = re.split(r"\s+(?:và|còn|rồi|thế|vậy|mà|với địa chỉ này)\s+", address)[0]
            # A comma before a new clause ("…giao về Quận 3 nha, để anh tính tiền")
            # ends the address: an address part never starts with a pronoun or a conjunction.
            # Case-sensitive: a place is written capitalised ("Giá Rai", "Phường Có…"), a new
            # clause is not.
            address = re.split(
                r",\s*(?=(?:để|nếu|vì|nhưng|thì|mà|còn|rồi|chị|anh|em|mình|bên|shop|giá|phí|"
                r"tổng|cho|có|không|được)\b)", address)[0]
            address = _ADDRESS_TAIL.sub("", address).strip(" ,;:")
            if _OLD_ADDRESS.search(address) or len(address) < 6:
                continue
            if not ("," in address or re.search(r"\d|quận|phường|huyện|tỉnh|thành phố|tp", address,
                                                 re.IGNORECASE)
                    or re.match(r"(?:số\s+)?(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)", address,
                                re.IGNORECASE)):
                continue
            address = _digit_by_digit(re.sub(r"^số\s+", "", address, flags=re.IGNORECASE))
            # Spoken house numbers as digits: "bốn mươi hai Lý Thường Kiệt" -> "42 Lý Thường Kiệt".
            written = canonical("số " + address)
            yield re.sub(r"^số\s+", "", written)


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
    return latest


def _delivery_address(state: dict) -> str | None:
    """A delivery address the customer gave in this call (a vault token), if any."""
    value = None
    for entity in (state.get("perception") or {}).get("entities", []):
        if entity.get("name") in _ADDRESS_ENTITIES and isinstance(entity.get("value"), str):
            value = entity["value"]
    return value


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
    size = _slot_value(state, "size", parent, resolver) or _latest_entity(state, "size")
    color = _slot_value(state, "color", parent, resolver) or _latest_entity(state, "color")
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
    order = _order_for(parent, events, resolver)
    view.update({
        "focus": {"parent_sku": parent, "variant_sku": variant,
                  "name": (resolver.product(parent) or {}).get("name")},
        "target_sku": target, "qty": qty, "payment": _payment(state),
        "address": _delivery_address(state),
        "missing": resolver.missing_attributes(parent, size=size, color=color)
        if needs_variant else [],
        "quote": quote, "order": order,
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


def assemble_order_create(state: dict, args: dict) -> dict:
    """Repair a model-issued single-line order; never change the product.

    The product is the one the model ordered. Within it: a parent SKU becomes the variant
    of the size/colour the customer asked for, the price is the quoted unit price of that
    exact SKU (with the promotion the quote applied), and a missing payment defaults to
    COD. Without a quote for that SKU the call is passed through for the backend to check.
    Multi-line orders are returned unchanged.
    """
    lines = args.get("lines")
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


def _words(text: str) -> list[str]:
    from ecommerce_callcenter_agent.agent.working import normalise

    return re.sub(r"[^\w\s]", " ", normalise(text or "")).split()


def latest_customer_words(state: dict) -> str:
    """What the customer said last: the words an order or a change is decided on.

    The model decides *that* the customer agreed by calling the tool; the host reads the
    agreement from the transcript itself, so no model has to copy the customer's words.
    """
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            return message.content
    return ""


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?])\s+", (text or "").strip().lower())
            if _words(part)]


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


#: A question asked to be sure of something ("... phải không em?"): it is not a request.
_CONFIRM_QUESTION = re.compile(r"phải không|đúng không|đúng chứ|hay không|(?:à|hả|nhỉ)\s*\?")
#: Words that make a question a request: "đổi giúp chị được không?", "chốt đơn cho chị nhé?".
_DIRECTIVE = re.compile(
    r"(?<!\w)(?:giúp|hộ|dùm|giùm|đồng ý|tiến hành|lên đơn|chốt|đặt hàng|đặt đơn|tạo đơn|luôn|ok|ừ|vâng)(?!\w)")


#: A question that conditions the order: "nếu tạo đơn trước 5/11 chứ em?", "được không?".
_CONDITION_QUESTION = re.compile(
    r"\bnếu\b|\bchứ\s*(?:em|ạ|anh|chị)?\s*\?|được không|phải không|đúng không|hay không")
#: The customer says to place it, whatever else they ask.
_EXPLICIT_ORDER = re.compile(
    r"\b(?:lên đơn|chốt đơn|chốt luôn|đặt luôn|đặt hàng|đặt đơn|tạo đơn luôn|lấy luôn|mua luôn)"
    r"(?!\s*(?:trước|thì|được|không|chưa))")


def only_asks(text: str) -> bool:
    """The customer's message ends by asking rather than deciding.

    The decision is read where a customer puts it, at the end: "Đôi giày còn nguyên hộp.
    Giữ nguyên hộp thì có được gia hạn để đổi không em?" states a fact and then asks
    whether it is possible, so it asks. "Có quà gì không em? Ừ thôi cũng được." ends by
    deciding. A question phrased as a request ("đổi giúp chị được không em?") decides, and
    so does an explicit "lên đơn / chốt đơn" anywhere ("Ok em lên đơn nha, khi nào giao em?").
    """
    parts = [part.rstrip() for part in _sentences(text)]
    if not parts:
        return True

    def checks(sentence: str) -> bool:  # "... để chốt đơn phải không em?" checks, not orders
        return sentence.endswith("?") and bool(_CONFIRM_QUESTION.search(sentence))

    last = parts[-1]
    asking = last.endswith("?") and (checks(last) or not _DIRECTIVE.search(last))
    ordered = any(_EXPLICIT_ORDER.search(part) and not checks(part) for part in parts)
    return asking and not ordered


def waits_on_answer(text: str) -> bool:
    """A yes that still asks a condition of the order: the decision waits on the answer.

    "Ừ, giao về chỗ làm của anh nhé. Mua hôm nay thì có được tặng quà không em?" answers the
    address and asks a condition. "Ok em lên đơn nha, khi nào giao em?" still orders: an
    explicit "lên đơn / chốt đơn / đặt luôn" decides whatever else is asked.
    """
    lowered = (text or "").lower()
    questions = [part for part in _sentences(lowered) if "?" in part]
    return any(_CONDITION_QUESTION.search(part) for part in questions) \
        and not _EXPLICIT_ORDER.search(lowered)


def consent_refusal(state: dict) -> str | None:
    """Why the customer's latest words are not yet a decision to act, or None.

    Whether the customer agreed is the model's reading (it calls the tool); the host only
    refuses when those latest words cannot be a decision: they only ask, or they wait on a
    condition of the order.
    """
    words = latest_customer_words(state)
    if only_asks(words) or waits_on_answer(words):
        return "customer_confirmation_required"
    return None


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
    facts = (state.get("call_brief") or {}).get("profile_facts") or {}

    def remembered(name: str):
        value = facts.get(name)
        if not isinstance(value, dict):
            return value
        # Only what the customer said. A variant the agent quoted is stored too, with
        # source_kind tool_result; taking it as the choice let "xám" be ordered for a
        # customer who never named a colour.
        if value.get("source_kind") not in (None, "customer_utterance"):
            return None
        return value.get("value")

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


def _chosen_despite_unmet_need(state: dict, sku: object) -> bool:
    """False when the product misses a stated need and the customer never chose it.

    A bare go-ahead, after the agent itself said the product misses something the
    customer needs, does not choose that product: it was the product in focus, not the
    customer's pick. The customer chooses it by naming it, or by agreeing to a question
    that names it. A product that meets every stated need
    needs no such choice.
    """
    from ecommerce_callcenter_agent.agent.advisor import advice_check
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    parent = resolver.parent_of(sku) if isinstance(sku, str) else None
    if parent is None or advice_check(state, parent) is None:
        return True

    def names(text: object) -> bool:
        return isinstance(text, str) and any(
            resolver.parent_of(found) == parent for _, found in product_mentions(text))

    messages = state.get("messages") or []
    if any(isinstance(m, HumanMessage) and names(m.content) for m in messages):
        return True
    # The question the customer's latest words answer: the last agent message before them.
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)),
                     default=None)
    if last_human is None:
        return False
    for message in reversed(messages[:last_human]):
        if isinstance(message, AIMessage) and isinstance(message.content, str) \
                and message.content.strip():
            questions = re.findall(r"[^.!?]*\?", message.content)
            return bool(questions) and names(questions[-1])
    return False


def order_refusal(state: dict, args: dict) -> str | None:
    """Why the host refuses this order, or None. Structural checks only.

    * the customer's latest words must decide, not only ask (``consent_refusal``);
    * a single-unit order must not charge a price the customer has not heard when they did
      hear another one (a promotion ended, a variant costs more). Multi-unit orders are
      checked against their order-level quote by the action guard instead.
    """
    refusal = consent_refusal(state)
    if refusal:
        return refusal
    multi =(isinstance(args.get("lines"), list) and (
        len(args["lines"]) > 1 or any(isinstance(line, dict) and line.get("qty", 1) != 1
                                      for line in args["lines"]))) \
        or (isinstance(args.get("qty"), int) and args["qty"] > 1)
    if multi:
        return None
    line = args["lines"][0] if isinstance(args.get("lines"), list) and args["lines"] else args
    if isinstance(line, dict) and unstated_attributes(state, line.get("sku")):
        return "variant_not_chosen"
    if isinstance(line, dict) and not _chosen_despite_unmet_need(state, line.get("sku")):
        return "product_misses_stated_need"
    view = checkout_view(state, focus=line.get("sku") if isinstance(line, dict) else None)
    if view.get("quote") and view.get("price_changed_since_heard"):
        return "price_not_disclosed"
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
    if view.get("order"):
        projection["order_id"] = view["order"]["order_id"]
    if projection["status"] in {"awaiting_consent", "ready", "needs_identity"}:
        # Whether the customer has agreed is the model's reading, not a status to obey.
        projection["status"] = "quoted"
    return projection
