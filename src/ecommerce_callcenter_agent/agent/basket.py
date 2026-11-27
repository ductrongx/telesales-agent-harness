"""The priced basket presented to the customer, separate from a draft cart."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.working import normalise, says_amount


_COUNT = r"\d+|mot|hai|ba|bon|tu|nam|sau|bay|tam|chin|muoi"
_UNIT = r"cai|chiec|cay|doi|bo|may|hop|mon|tui|goi"
_ITEM_START = rf"(?:(?:{_UNIT}) |(?=(?:quat|noi|giay|may|binh|xe|mang loc|loi loc|ao)\b))"
_FIRST_LINE = re.compile(
    rf"\b(?:lay|mua|dat|chot|can|tinh|gom|bao gia|len don) "
    rf"(?:(?:cho|giup|lai|ho|gium|anh|chi|em|minh|toi|thu|tong|tien) ){{0,4}}"
    rf"(?P<qty>{_COUNT}) {_ITEM_START}(?P<item>[^.!?;]+)"
)
_NEXT_LINE = re.compile(
    rf"\b(?:va|voi|cong|them|kem(?= (?:{_COUNT}) )) "
    rf"(?:(?P<qty>{_COUNT}) {_ITEM_START}|(?:{_UNIT}) )(?=\w)"
)
_CONTEXT_ITEM = re.compile(r"^(?P<item>[a-z]+(?: [a-z]+){0,3}?)(?: (?:do|nay|cu|luc truoc|thoi))?$")
_END_ITEM = re.compile(r",|\b(?:roi|thoi|nhe|nha|nua|giup|cho em|ve dia chi|thanh toan|tong)\b")


@dataclass(frozen=True)
class CountedBasket:
    """A customer's counted list, with model choices that are still open."""

    quantities: Counter[str]
    missing: tuple[tuple[str, int], ...]


def counted_basket(state: dict) -> CountedBasket | None:
    """Bind a quantity to the item in its own clause before asking for a basket price."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message, previous_agent_reply
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    text = current_customer_message(state)
    reading = reading_for_turn(state) or {}
    if reading.get("order_topic") in {"thay_doi", "tinh_trang"}:
        return None
    if basket := _parse_counted_basket(state, text):
        return basket
    if any(reading.get(key, 0) >= YES for key in ("asks", "revokes", "callback_agreed")):
        return None
    if not re.search(r"\b(?:mau nao|loai nao|xin mau|chon mau|chon loai)\b",
                     normalise(previous_agent_reply(state))):
        return None
    named = {sku for _, sku in product_mentions(text)}
    earlier = [m for m in state.get("messages") or [] if isinstance(m, HumanMessage)
               and m.additional_kwargs.get("turn_id") != state.get("turn_id") and isinstance(m.content, str)]
    if len(named) != 1 or not earlier or not (basket := _parse_counted_basket(state, earlier[-1].content)) \
            or len(basket.missing) != 1:
        return None
    sku, = named
    (item, qty), = basket.missing
    product = default_resolver().product(sku) or {}
    noun = item.split(maxsplit=1)[0]
    if not re.match(rf"{re.escape(noun)}\b", normalise(product.get("name", ""))):
        return None
    return CountedBasket(basket.quantities + Counter({sku: qty}), ())


def _parse_counted_basket(state: dict, text: str) -> CountedBasket | None:
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import _QTY_WORDS, order_quantities, tool_events
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    match = _FIRST_LINE.search(normalise(text))
    if not match or not (separators := list(_NEXT_LINE.finditer(match["item"]))):
        return None
    item_text = match["item"]
    resolver = default_resolver()
    preceding = next((order_quantities(event["args"]) for event in reversed(tool_events(state))
                      if event["name"] == "pricing_quote_order" and event["ok"]
                      and event["turn_id"] != state.get("turn_id")), None)
    if preceding is None:
        preceding = order_quantities((state.get("call_brief") or {}).get("previous_basket") or {})
    boundaries = [0, *(part.end() for part in separators)]
    ends = [*(part.start() for part in separators), len(item_text)]
    counts = [match["qty"], *(part["qty"] or "mot" for part in separators)]
    quantities: Counter[str] = Counter()
    missing = []
    for start, end, count in zip(boundaries, ends, counts):
        item = _END_ITEM.split(item_text[start:end], maxsplit=1)[0].strip()
        value = int(count) if count.isdigit() else _QTY_WORDS.get(count, 1)
        if value <= 0:
            return None
        named = {sku for _, sku in product_mentions(item)}
        if not named and (reference := _CONTEXT_ITEM.fullmatch(item)):
            noun = reference["item"]
            named = {
                sku for sku in preceding
                if (product := resolver.product(sku))
                and (normalise(product.get("name", "")).startswith(noun + " ")
                     or normalise(product.get("category", "").rsplit("/", 1)[-1].replace("-", " ")) == noun)
            }
        if len(named) != 1 or not item:
            missing.append((item or "món còn lại", value))
            continue
        sku, = named
        quantities[sku] += value
    return CountedBasket(quantities, tuple(missing))


def counted_basket_refusal(state: dict, args: dict, *, quote: bool = False) -> str | None:
    """A quote or write must respect each product's requested count."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import order_quantities

    basket = counted_basket(state)
    if basket is None:
        return None
    if basket.missing:
        return "basket_product_unresolved"
    resolver = default_resolver()

    def by_parent(lines: Counter) -> Counter:
        counts = Counter()
        for sku, qty in lines.items():
            counts[resolver.parent_of(sku) or sku] += qty
        return counts

    if by_parent(order_quantities(args)) != by_parent(basket.quantities):
        return "quote_items_changed" if quote else "basket_items_changed"
    return None


def pending_counted_quote(state: dict) -> CountedBasket | None:
    """A requested list that does not yet have a verified complete quote this turn."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    basket = counted_basket(state)
    if basket is None:
        return None
    if not basket.missing and any(
        event["ok"] and event["name"] == "pricing_quote_order"
        and event["turn_id"] == state.get("turn_id")
        and not counted_basket_refusal(state, event["args"], quote=True)
        for event in tool_events(state)
    ):
        return None
    return basket


def payment_in(text: str) -> str | None:
    flat = normalise(text)
    methods = {
        method for method, pattern in (
            ("COD", r"\b(?:(?:chon|thanh toan|tra|bang) cod|(?:tra(?: tien)?|thanh toan) (?:khi|luc) nhan(?: hang)?"
                    r"|nhan hang (?:roi|moi) (?:tra(?: tien)?|thanh toan))\b"),
            ("bank", r"\b(?:(?:tra|thanh toan|chon|bang) chuyen khoan|(?:anh|chi|em|toi) chuyen khoan)\b"),
            ("momo", r"\b(?:qua|chon|bang|thanh toan) momo\b"),
            ("zalopay", r"\b(?:qua|chon|bang|thanh toan) zalopay\b"),
        ) if re.search(pattern, flat)
    }
    return next(iter(methods)) if len(methods) == 1 else None


def cod_fallback(state: dict) -> str | None:
    """A fallback is conditional and survives a later acknowledgement with no payment choice."""
    for message in reversed(state.get("messages") or []):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        text = normalise(message.content)
        parts = re.split(r"\bneu (?:khong|hong|ko) (?:duoc|ho tro|the)\b", text, maxsplit=1)
        if len(parts) == 2 and payment_in(parts[0]) == "COD":
            alternate = payment_in(parts[1])
            if alternate and alternate != "COD":
                return alternate
        if payment_in(text):
            return None
    return None


def priced_lines(args: dict) -> Counter:
    """Canonical multiset, retaining distinct prices for discounted units of the same SKU."""
    counts = Counter()
    for line in args.get("lines") or [args]:
        if not isinstance(line, dict):
            continue
        sku, price, qty = line.get("sku"), line.get("price_vnd"), line.get("qty", 1)
        if (isinstance(sku, str) and type(price) is int and price >= 0
                and type(qty) is int and qty > 0):
            counts[sku, price] += qty
    return counts


def disclosed_basket(state: dict, *, before: int | None = None) -> dict | None:
    """Latest agent reply with a total backed by a quote from that turn."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    messages = state.get("messages") or []
    end = len(messages) if before is None else before
    event_list = tool_events(state)
    resolver = default_resolver()
    for index in range(end - 1, -1, -1):
        reply = messages[index]
        if (not isinstance(reply, AIMessage) or reply.tool_calls or not isinstance(reply.content, str)
                or not reply.content.strip()):
            continue
        turn_id = reply.additional_kwargs.get("turn_id")
        if not turn_id:
            continue
        for event in reversed(event_list):
            if event["index"] >= index or event["turn_id"] != turn_id or not event["ok"]:
                continue
            if event["name"] not in {"pricing_quote_order", "pricing_get_quote"}:
                continue
            data = event["data"]
            if event["name"] == "pricing_quote_order":
                total = data.get("total_vnd")
                units = data.get("units") or []
            else:
                if event["args"].get("qty", 1) != 1:
                    continue
                total = data.get("final_price_vnd")
                units = [data]
            if type(total) is not int or not (sentence := says_amount(reply.content, total)):
                continue
            if not isinstance(units, list) or not units:
                continue
            lines = [{"sku": unit.get("sku"), "price_vnd": unit.get("final_price_vnd")}
                     for unit in units if isinstance(unit, dict)]
            counts = priced_lines({"lines": lines})
            if counts.total() != len(units) or sum(price * qty for (_, price), qty in counts.items()) != total:
                continue
            names = {sku for _, sku in product_mentions(sentence)}
            if names and any(not any(resolver.same_product(name, sku) for sku, _ in counts)
                             for name in names):
                continue
            if len(units) > 1 and not names and not re.search(
                    r"\b(?:tong|gio|[2-9]|hai|ba|bon|nam|ca)\b", normalise(sentence)):
                continue
            return {
                "lines": [{"sku": sku, "qty": qty, "price_vnd": price}
                          for (sku, price), qty in counts.items()],
                "total_vnd": total, "payment": payment_in(reply.content),
                "quoted_on": state.get("call_date"), "turn_ref": turn_id,
            }
        # A later reply can contain a different proposal. Only its own backed quote
        # can authorize an answer to it.
        return None
    return None


_REFERENCE = re.compile(
    r"\b(?:(?:hom|bua) (?:truoc|qua)|lan (?:truoc|cuoi)|nhu cu|nhu da (?:bao|chot)|gio cu|"
    r"(?:(?:cac|may|[2-9]|hai|ba|bon|tu|nam|sau) (?:mon|san pham)|gio) (?:do|nay|kia|ay|con lai))\b")
_RESUME = re.compile(r"\b(?:chot|len don|dat|mua|lay|tinh tong|gio|cac mon|"
                     r"(?:\d+|hai|ba|bon|nam|sau|bay|tam|chin|muoi) (?:cai|chiec|mon|bo|hop|doi))\b")
_CHANGE = re.compile(
    r"\b(?:bo bot|bo mon|doi sang|doi thanh|thay bang|mua them|lay them|dat them|"
    r"don moi|tang so luong|giam so luong|doi so luong)\b")
_ONLY = re.compile(r"\bchỉ (?:lấy|mua)\b", re.I)


_SAME_BASKET = re.compile(
    r"\b(?:nhu cu|(?:nhu|gio) (?:lan|hom|bua) (?:truoc|cuoi|qua)|nhu da (?:bao|chot)|gio cu)\b")
_GROUP_BASKET = re.compile(
    r"\b(?:gio (?:hang|cu|lan|hom|bua)|cac mon|ca (?:hai|ba)|"
    r"(?:[2-9]|[1-9]\d|hai|ba|bon|nam|sau|bay|tam|chin|muoi) (?:cai|chiec|cay|mon|bo|doi|may|quat))\b")
_GROUP_REFERENCE = re.compile(
    r"\b(?P<count>[2-9]|[1-9]\d|hai|ba|bon|tu|nam|sau|bay|tam|chin|muoi) "
    r"(?:mon|san pham) (?:do|nay|kia|ay|con lai|luc nay|hom truoc|lan truoc)\b")
_GROUP_COUNTS = {"hai": 2, "ba": 3, "bon": 4, "tu": 4, "nam": 5, "sau": 6,
                 "bay": 7, "tam": 8, "chin": 9, "muoi": 10}


def _group_request(state: dict) -> tuple[int, int | None] | None:
    """Anchor a group reference at the customer's request, before the agent can guess its contents."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    pending = None
    for index, message in enumerate(state.get("messages") or []):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        text = message.additional_kwargs.get("canonical") or message.content
        flat = normalise(text)
        if match := _GROUP_REFERENCE.search(flat):
            count = match["count"]
            pending = (pending[0] if pending else index,
                       int(count) if count.isdigit() else _GROUP_COUNTS[count])
        elif _SAME_BASKET.search(flat) and _GROUP_BASKET.search(flat):
            if pending is None:
                pending = index, None
        elif re.search(r"\b(?:don moi|don khac|gio moi)\b", flat) or (
            pending is not None and product_mentions(text) and _RESUME.search(flat)
            and not _REFERENCE.search(flat)
        ):
            pending = None
    return pending


def historical_basket_unverified(state: dict) -> bool:
    """A multi-item reference cannot be reconstructed from one remembered SKU."""
    return _group_request(state) is not None and resumed_basket(state) is None


def quote_basket_refusal(state: dict, args: dict) -> str | None:
    """Both host and model quotes must retain the group the customer referred to."""
    from ecommerce_callcenter_agent.agent.checkout import order_quantities

    if refusal := counted_basket_refusal(state, args, quote=True):
        return refusal
    if _group_request(state) is None:
        return None
    basket = resumed_basket(state)
    if basket is None:
        return "historical_basket_needs_confirmation"
    if order_quantities(basket) != order_quantities(args):
        return "basket_items_changed"
    return None


def _changes_basket(text: str) -> bool:
    # Folding “chị lấy” and “chỉ lấy” makes an ordinary purchase sound like a cart edit.
    return bool(_CHANGE.search(normalise(text)) or _ONLY.search(text))


def resumed_basket(state: dict) -> dict | None:
    """A saved basket is relevant only after the customer refers back to that purchase."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import retracted_skus, stated_multi_qty
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    previous = (state.get("call_brief") or {}).get("previous_basket")
    group = _group_request(state)
    if group is not None:
        # A later quote is useful for price confirmation but cannot supply the original items.
        previous = disclosed_basket(state, before=group[0]) or previous
    if not isinstance(previous, dict) or not (lines := priced_lines(previous)):
        return None
    resolver = default_resolver()
    retracted = retracted_skus(state, resolver)
    kept_lines = [
        line for line in (previous.get("lines") or [])
        if isinstance(line, dict) and resolver.parent_of(line.get("sku")) not in retracted
    ]
    if not kept_lines:
        return None
    effective = previous
    if len(kept_lines) != len(previous.get("lines") or []):
        # Dropping an item from a 2-item basket leaves a single item (not a resumed multi-item basket),
        # while dropping 1 from a 4-item basket still keeps the remaining >=2-item basket active.
        if len(kept_lines) < 2:
            return None
        effective = {k: v for k, v in previous.items() if k not in {"total_vnd", "payment"}}
        effective["lines"] = kept_lines
        lines = priced_lines(effective)
        if not lines:
            return None
        effective["total_vnd"] = sum(price * qty for (_, price), qty in lines.items())
    if group is not None:
        distinct = len({sku for sku, _ in lines})
        count = group[1]
        if (count is not None and count not in {distinct, lines.total()}) \
                or (count is None and lines.total() < 2):
            return None
    active = False
    for message in state.get("messages") or []:
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        text = message.additional_kwargs.get("canonical") or message.content
        flat = normalise(text)
        named = {sku for _, sku in product_mentions(text) if resolver.parent_of(sku) not in retracted}
        incompatible = any(not any(resolver.same_product(value, sku) for sku, _ in lines)
                           for value in named)
        if not incompatible and len({resolver.parent_of(sku) for sku, _ in lines}) == 1:
            stated_qty = stated_multi_qty(text, estimate=True)
            if stated_qty is not None and stated_qty != lines.total():
                incompatible = True
        if _changes_basket(text) or (_RESUME.search(flat) and incompatible):
            active = False
        elif (_REFERENCE.search(flat) or _GROUP_REFERENCE.search(flat)) and _RESUME.search(flat) and not incompatible:
            active = True
    return effective if active else None


def _selected_offered_variant(state: dict, sku: str, price: int, before: int,
                              offer: dict, text: str) -> bool:
    """Accept selection from variants already quoted together at the same price."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import checkout_view, tool_events
    from ecommerce_callcenter_agent.agent.turn_kind import previous_agent_reply
    from ecommerce_callcenter_agent.perception.intent import YES, read

    variant = default_resolver().variant(sku)
    if not variant or read("", text)["acts_now"] < YES:
        return False
    color = normalise(str(variant.get("color") or ""))
    flat = normalise(text)
    reply = previous_agent_reply(state, before)
    price_sentence = normalise(says_amount(reply, price) or "")
    if not color or not all(re.search(rf"\b{re.escape(color)}\b", value)
                            for value in (flat, price_sentence)):
        return False
    if checkout_view(state, focus=sku).get("target_sku") != sku:
        return False
    return any(
        event["index"] < before and event["ok"] and event["name"] == "pricing_get_quote"
        and event["turn_id"] == offer["turn_ref"] and event["data"].get("sku") == sku
        and event["data"].get("final_price_vnd") == price
        for event in tool_events(state)
    )


def basket_refusal(state: dict, args: dict) -> str | None:
    """An approval binds the last disclosed offer, never a quote created after consent."""
    from ecommerce_callcenter_agent.agent.checkout import order_quantities
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    if refusal := counted_basket_refusal(state, args):
        return refusal
    messages = state.get("messages") or []
    index = max((i for i, message in enumerate(messages) if isinstance(message, HumanMessage)), default=0)
    text = current_customer_message(state)
    previous = resumed_basket(state)
    local = disclosed_basket(state, before=index)
    if _changes_basket(text) and local is not None:
        return "basket_confirmation_required"
    if previous is not None and (local is None or order_quantities(local) != order_quantities(previous)):
        local = previous
    if local is None:
        return None
    submitted = priced_lines(args)
    expected = priced_lines(local)
    if order_quantities(args) != order_quantities(local):
        if previous is None and _selected_after_estimate(state, submitted, expected, index, local, text):
            expected = submitted
        elif submitted.total() == expected.total() == 1:
            from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

            resolver = default_resolver()
            (sku, _), = submitted
            (original, price), = expected
            if not resolver.same_product(original, sku):
                return "basket_items_changed"
            if resolver.is_variant(original) and (
                previous is local or not _selected_offered_variant(state, sku, price, index, local, text)
            ):
                return "basket_items_changed"
            expected = Counter({(sku, price): 1})
        else:
            return "basket_items_changed"
    if submitted != expected:
        return "basket_confirmation_required"
    payment = payment_in(text) or local.get("payment")
    if payment and (args.get("payment") or "COD") != payment:
        return "basket_confirmation_required"
    return None


def _selected_after_estimate(state: dict, submitted: Counter, expected: Counter, before: int,
                             offer: dict, text: str) -> bool:
    """A tentative, undiscounted quantity estimate need not bind a later one-unit choice."""
    from ecommerce_callcenter_agent.agent.checkout import stated_multi_qty, tool_events
    from ecommerce_callcenter_agent.agent.turn_kind import previous_agent_reply
    from ecommerce_callcenter_agent.perception.intent import YES, read

    if submitted.total() != 1 or expected.total() <= 1 or set(submitted) != set(expected):
        return False
    if read("", text)["acts_now"] < YES or not re.search(
            r"\b(?:mot|1) (?:cai|cay|chiec|may|mon|bo|doi|hop)\b", normalise(text)):
        return False
    messages = state.get("messages") or []
    estimates = (m.content for m in messages[:before] if isinstance(m, HumanMessage)
                 and isinstance(m.content, str) and m.additional_kwargs.get("turn_id") == offer["turn_ref"])
    if not any(stated_multi_qty(words, estimate=True) and not stated_multi_qty(words)
               for words in estimates):
        return False
    (sku, price), = submitted
    if not says_amount(previous_agent_reply(state, before), price):
        return False
    return any(
        event["ok"] and event["name"] == "pricing_get_quote"
        and event["turn_id"] == offer["turn_ref"] and event["index"] < before
        and event["data"].get("sku") == sku and event["data"].get("final_price_vnd") == price
        for event in tool_events(state)
    )
