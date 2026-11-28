"""An invitation to order is made once, not at the end of every reply.

The playbook says to invite the customer to order when they show a buying signal, and once. The
model ends nearly every reply with "anh có muốn em tạo đơn ngay không ạ?", in after-sales calls
and right after the customer said they were still deciding; repeated, it reads as pressure and
pushes the actual answer out of the customer's attention. The prompt already says it; the host
enforces it: a reply does not repeat the invitation its previous reply made, and none is made
once an order of this call has been placed.
"""
from __future__ import annotations

import re

from langchain_core.messages import AIMessage

from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message, sentences
from ecommerce_callcenter_agent.agent.working import normalise

_OFFER = re.compile(
    r"(?:có muốn|muốn|cần|để) em (?:tạo|lên|đặt|chốt|tiến hành tạo|hỗ trợ (?:tạo|lên|đặt))(?: \w+){0,6}? (?:đơn|hàng)"
    r"|có muốn (?:đặt|mua|chốt|lên đơn)(?: \w+){0,4}"
    r"|em (?:tạo|lên) đơn (?:ngay |luôn )?(?:cho|giúp)(?: \w+){0,3} (?:nhé|nha|không)",
    re.IGNORECASE)


def is_offer(sentence: str) -> bool:
    return bool(_OFFER.search(sentence)) and ("?" in sentence or re.search(r"\b(?:nhé|nha)\s*[.!]?$", sentence))


_INFORMATION_ONLY = re.compile(
    r"\b(?:(?:hoi|xem|coi) (?:thong tin )?(?:truoc|thoi)|(?:hoi|bao) [^.,;!?]{0,70}?\brieng|"
    r"chua (?:mua|lay|chot|dat)|chua muon (?:mua|lay|chot|dat)|"
    r"(?:dung|khoi) (?:tao|len|dat|chot) (?:don|gi))\b"
)
_ONLY_INFORMATION = re.compile(r"\bchỉ (?:hỏi|xem|coi|cần biết|cần báo giá)\b", re.I)
_BUNDLE_INVITATION = re.compile(r"\b(?:lay|mua|dat|bao) (?:them|kem|chung|ca)\b")
_PURCHASE_INVITATION = re.compile(
    r"\b(?:anh|chi|minh) (?:lay|mua|chot|dat)\b.*\b(?:luon|khong|hay|nhe)\b"
)
_CALLBACK_INVITATION = re.compile(
    r"\b(?:muon|co can|hen|de em)\b[^.?!]{0,42}\b(?:goi lai|lien he lai)\b")
_AFTER_SALE_INVITATION = re.compile(
    r"\b(?:co muon|muon|co can|can)\b[^.?!]{0,34}\b"
    r"(?:doi tra|doi(?: hang| mau| size| co| sang| hay)|tra hang|huy don|hoan tien)\b")
_INVITATION_END = re.compile(r"\b(?:nha|nhe)(?: a)?[.!]?$")


def asks_for_unsolicited_sale(sentence: str, state: dict) -> bool:
    """Respect an explicit request for information only, including a separate item quote."""
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    customer = current_customer_message(state)
    reading = reading_for_turn(state) or {}
    if reading.get("acts_now", 0) >= YES:
        return False
    folded = normalise(customer)
    info_only = bool(_ONLY_INFORMATION.search(customer) or _INFORMATION_ONLY.search(folded))
    if not (info_only or reading.get("deferral") or reading.get("revokes", 0) >= YES):
        return False
    words = normalise(sentence)
    return is_offer(sentence) or (("?" in sentence or _INVITATION_END.search(words)) and bool(
        _PURCHASE_INVITATION.search(words) or _BUNDLE_INVITATION.search(words)
        or (info_only and reading.get("callback_agreed", 0) < YES
            and _CALLBACK_INVITATION.search(words))
    ))


def _previous_reply(state: dict) -> str:
    turn_id = state.get("turn_id")
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage) and not message.tool_calls and isinstance(message.content, str) \
                and message.content.strip() and message.additional_kwargs.get("turn_id") != turn_id:
            return message.content
    return ""


def _ordered_this_call(state: dict) -> bool:
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    return any(event["name"] == "order_create" and event.get("ok") for event in tool_events(state))


def _unsuitable_purchase_offer(sentence: str, state: dict) -> bool:
    """An invitation must not present an incompatible product as the default choice."""
    from ecommerce_callcenter_agent.agent.checkout import _chosen_despite_unmet_need, checkout_view
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    products = {sku for _, sku in product_mentions(sentence)}
    if len(products) > 1:
        return False  # A choice between named models is a clarification.
    sku = next(iter(products), None)
    if not sku:
        sku = (checkout_view(state).get("focus") or {}).get("parent_sku")
    return bool(sku and not _chosen_despite_unmet_need(state, sku))


def offer_block_reason(sentence: str, state: dict) -> str | None:
    """Use the same turn scope for a complete reply and for speech before it is played."""
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    if asks_for_unsolicited_sale(sentence, state):
        return "unsolicited_sale"
    words = normalise(sentence)
    purchase_offer = is_offer(sentence)
    if purchase_offer or ("?" in sentence and re.match(
            r"^(?:da )?(?:anh|chi|minh) chot (?:luon|mau|don)\b", words)):
        from ecommerce_callcenter_agent.agent.basket import historical_basket_unverified, pending_counted_quote

        if pending_counted_quote(state) or historical_basket_unverified(state):
            return "unquoted_basket_offer"
    after_sale_offer = "?" in sentence and _AFTER_SALE_INVITATION.search(words)
    if not (purchase_offer or after_sale_offer):
        return None
    if purchase_offer and _unsuitable_purchase_offer(sentence, state):
        return "unsuitable_purchase_offer"
    reading = reading_for_turn(state) or {}
    if purchase_offer and reading.get("order_topic") == "dat_moi" and reading.get("acts_now", 0) >= YES:
        return None
    if after_sale_offer and reading.get("order_topic") == "thay_doi":
        return None
    if reading.get("order_topic") == "tinh_trang" or _ordered_this_call(state):
        return "unneeded_order_offer"
    if purchase_offer and any(is_offer(part) for part in sentences(_previous_reply(state))):
        return "repeated_order_offer"
    return None


def drop_repeated_offer(text: str, state: dict) -> tuple[str, int]:
    """Drop prompts to act that do not follow from the customer's current turn."""
    parts = sentences(text)
    reasons = [offer_block_reason(part, state) for part in parts]
    kept = [part for part, reason in zip(parts, reasons) if reason is None]
    if not kept:
        kept = [part for part, reason in zip(parts, reasons) if reason == "repeated_order_offer"]
    if len(kept) == len(parts):
        return text, 0
    return " ".join(kept), len(parts) - len(kept)
