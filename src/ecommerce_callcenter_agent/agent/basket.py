"""The priced basket presented to the customer, separate from a draft cart."""
from __future__ import annotations

import re
from collections import Counter

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.working import normalise, says_amount


def payment_in(text: str) -> str | None:
    flat = normalise(text)
    methods = {
        method for method, pattern in (
            ("COD", r"\b(?:(?:chon|thanh toan|tra|bang) cod|(?:tra(?: tien)?|thanh toan) (?:khi|luc) nhan(?: hang)?)\b"),
            ("bank", r"\b(?:(?:tra|thanh toan|chon|bang) chuyen khoan|(?:anh|chi|em|toi) chuyen khoan)\b"),
            ("momo", r"\b(?:qua|chon|bang|thanh toan) momo\b"),
            ("zalopay", r"\b(?:qua|chon|bang|thanh toan) zalopay\b"),
        ) if re.search(pattern, flat)
    }
    return next(iter(methods)) if len(methods) == 1 else None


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
    r"\b(?:(?:hom|bua) (?:truoc|qua)|lan (?:truoc|cuoi)|nhu cu|nhu da (?:bao|chot)|gio cu)\b")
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


def historical_basket_unverified(state: dict) -> bool:
    """A multi-item reference cannot be reconstructed from one remembered SKU."""
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    text = normalise(current_customer_message(state))
    if re.search(r"\b(?:don moi|don khac|gio moi)\b", text):
        return False
    customer_turns = [(i, normalise(message.additional_kwargs.get("canonical") or message.content))
                      for i, message in enumerate(state.get("messages") or [])
                      if isinstance(message, HumanMessage) and isinstance(message.content, str)]
    if not any(_SAME_BASKET.search(words) and _GROUP_BASKET.search(words)
               for _, words in customer_turns) or resumed_basket(state):
        return False
    offer = disclosed_basket(state, before=customer_turns[-1][0])
    return offer is None or priced_lines(offer).total() < 2


def _changes_basket(text: str) -> bool:
    # Folding “chị lấy” and “chỉ lấy” makes an ordinary purchase sound like a cart edit.
    return bool(_CHANGE.search(normalise(text)) or _ONLY.search(text))


def resumed_basket(state: dict) -> dict | None:
    """A saved basket is relevant only after the customer refers back to that purchase."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.checkout import retracted_skus
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    previous = (state.get("call_brief") or {}).get("previous_basket")
    if not isinstance(previous, dict) or not (lines := priced_lines(previous)):
        return None
    resolver = default_resolver()
    retracted = retracted_skus(state, resolver)
    if any(resolver.parent_of(sku) in retracted for sku, _ in lines):
        return None
    active = False
    for message in state.get("messages") or []:
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        text = message.additional_kwargs.get("canonical") or message.content
        flat = normalise(text)
        named = {sku for _, sku in product_mentions(text)}
        incompatible = any(not any(resolver.same_product(value, sku) for sku, _ in lines)
                           for value in named)
        if _changes_basket(text) or (_RESUME.search(flat) and incompatible):
            active = False
        elif _REFERENCE.search(flat) and _RESUME.search(flat) and not incompatible:
            active = True
    return previous if active else None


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
