"""Prepare a commerce-backed offer, render it once, and bind the customer's reply to it."""
from __future__ import annotations

from collections import Counter
from datetime import date
import re

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.basket import priced_lines
from ecommerce_callcenter_agent.agent.working import normalise


_ACKNOWLEDGEMENT = r"(?:da|vang|ok|oke|uh|u|dung roi|phai roi)"
_OFFER_REFERENCE = r"(?: (?:dung )?nhu (?:vay|(?:em |anh |chi |ban )?(?:(?:vua|da) )?doc(?: lai)?))?"
_AGREEMENT = re.compile(
    rf"(?:(?:{_ACKNOWLEDGEMENT}|em|anh|chi|minh|toi) )*"
    rf"(?:dong y|xac nhan|chinh xac|duoc|{_ACKNOWLEDGEMENT})"
    rf"{_OFFER_REFERENCE}(?: (?:luon|roi|em|anh|chi|a|nhe|nha))*"
)


def accepted_readback(state: dict) -> dict | None:
    """Read only the last offer actually sent, with a fresh decision about this order."""
    from ecommerce_callcenter_agent.perception.intent import NO, reading_for_turn

    reading = reading_for_turn(state) or {}
    if (reading.get("deferral") or reading.get("revokes", 0) >= NO):
        return None
    messages = state.get("messages") or []
    last_customer = max((i for i, msg in enumerate(messages) if isinstance(msg, HumanMessage)), default=0)
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

    words = current_customer_message(state)
    if not words or "?" in words or reading.get("asks", 0) >= 0.7:
        return None
    flat = re.sub(r"[^\w\s]", " ", normalise(words))
    flat = " ".join(flat.split())
    agreed = _AGREEMENT.fullmatch(flat)
    for message in reversed(messages[:last_customer]):
        if isinstance(message, HumanMessage):
            return None
        if isinstance(message, AIMessage) and not message.tool_calls and message.content:
            offer = message.additional_kwargs.get("checkout_readback")
            if not offer or offer.get("on") != state.get("call_date") or message.additional_kwargs.get("copilot") == "pending":
                return None
            offer = {**offer, "issued_turn_id": message.additional_kwargs.get("turn_id")}
            if offer.get("name") == "order_update":
                return offer if agreed else None
            whole_offer = agreed or re.fullmatch(
                r"(?:(?:da|vang|ok|vay|thi|anh|chi|minh|toi) )*"
                r"(?:chot|dat|len don)(?: (?:don|don nay|nhu vay|nhu da doc|luon|nhe|nha|a|em|giup minh))*",
                flat,
            )
            return offer if whole_offer else None
    return None


def matches_readback(offer: dict, args: dict, vault) -> bool:
    quoted = offer["args"]
    if offer.get("name") == "order_update":
        reason = quoted.get("reason")
        reason = vault.restore(reason) if vault is not None and isinstance(reason, str) else reason
        return (all(quoted.get(key) == args.get(key) for key in ("order_id", "action", "new_variant_sku"))
                and reason == args.get("reason"))
    address = quoted.get("address")
    address = vault.restore(address) if vault is not None and isinstance(address, str) else address
    return (
        priced_lines(quoted) == priced_lines(args)
        and quoted["payment"] == args.get("payment", "COD")
        and normalise(address) == normalise(args.get("address"))
        and quoted.get("promo_code") == args.get("promo_code")
        and (quoted.get("basket_skus") or []) == (args.get("basket_skus") or [])
    )


def prepare_readback(terms: dict, args: dict, vault, on: str) -> dict | None:
    """Use the provider's exact unit prices and ETA, and keep only a scoped address token."""
    try:
        delivery = date.fromisoformat(terms.get("estimated_delivery") or "")
        units = terms["units"]
        expected = priced_lines(args)
        actual = Counter((unit["sku"], unit["final_price_vnd"]) for unit in units)
        if (not vault or not expected or expected != actual or not terms.get("offer_version")
                or sum(price * qty for (_, price), qty in actual.items()) != terms["total_vnd"]):
            return None
    except (TypeError, ValueError, KeyError):
        return None
    resolver = default_resolver()
    descriptions = []
    for (sku, price), qty in actual.items():
        product = resolver.product(resolver.parent_of(sku) or sku) or {}
        variant = resolver.variant(sku) or {}
        name = product.get("name") or sku
        if variant.get("size"):
            name += f" size {variant['size']}"
        if variant.get("color"):
            name += f" màu {variant['color']}"
        unit_price = f"{price:,}".replace(",", ".")
        descriptions.append(f"{qty} {name}, đơn giá {unit_price}đ")
    address = vault.token(args["address"], "ADDR")
    payment = args.get("payment", "COD")
    methods = {"COD": "thanh toán khi nhận hàng", "bank": "chuyển khoản trước",
               "momo": "thanh toán qua MoMo", "zalopay": "thanh toán qua ZaloPay"}
    if payment not in methods:
        return None
    clean_args = {key: args[key] for key in ("sku", "qty", "price_vnd", "lines", "basket_skus", "promo_code") if key in args}
    clean_args.update(address=address, payment=payment)
    total = f"{terms['total_vnd']:,}".replace(",", ".")
    shipping = ("Đơn được miễn cước vận chuyển tiêu chuẩn. "
                if terms.get("freeship") is True else "")
    if payment != "COD":
        shipping += "Đơn giao sau khi shop nhận thanh toán. "
    reply = (f"Dạ, em đọc lại đơn. {'. '.join(descriptions)}. Tổng tiền hàng sau ưu đãi là {total}đ, "
             f"giao tới {address}, {methods[payment]}, dự kiến giao ngày {delivery:%d/%m/%Y}. "
             f"{shipping}Mình đồng ý để em lên đơn này nhé?")
    return {"name": "order_create", "args": clean_args, "on": on, "version": terms["offer_version"], "reply": reply}


def prepare_update_readback(terms: dict, args: dict, vault, on: str) -> dict | None:
    if terms.get("order_id") != args.get("order_id") or terms.get("action") != args.get("action") \
            or terms.get("status") != "quoted" or not terms.get("offer_version"):
        return None
    clean_args = {key: args[key] for key in ("order_id", "action", "new_variant_sku", "reason") if args.get(key)}
    if vault is not None and clean_args.get("reason"):
        clean_args["reason"] = vault.redact(clean_args["reason"])
    if args["action"] == "return":
        text = f"Dạ, em sẽ gửi yêu cầu trả hàng cho đơn {args['order_id']}."
    else:
        sku = terms.get("new_variant_sku")
        if sku != args.get("new_variant_sku"):
            return None
        resolver = default_resolver()
        product = resolver.product(resolver.parent_of(sku) or sku) or {}
        variant = resolver.variant(sku) or {}
        target = product.get("name") or sku
        if variant.get("size"):
            target += f" size {variant['size']}"
        if variant.get("color"):
            target += f" màu {variant['color']}"
        text = f"Dạ, em sẽ gửi yêu cầu đổi đơn {args['order_id']} sang {target}."
    for key, label in (("fee_vnd", "Phí đổi"), ("extra_payment_vnd", "Chênh lệch cần thanh toán"),
                       ("refund_vnd", "Khoản dự kiến hoàn sau kiểm tra")):
        value = terms.get(key)
        if type(value) is int and (value > 0 or key == "fee_vnd"):
            money = f"{value:,}".replace(",", ".")
            text += f" {label} là {money}đ."
    return {"name": "order_update", "args": clean_args, "on": on, "version": terms["offer_version"],
            "reply": f"{text} Mình đồng ý để em gửi yêu cầu này nhé?"}
