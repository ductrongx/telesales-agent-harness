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

from ecommerce_callcenter_agent.agent.turn_kind import sentences

_OFFER = re.compile(
    r"(?:có muốn|muốn|cần|để) em (?:tạo|lên|đặt|chốt|tiến hành tạo|hỗ trợ (?:tạo|lên|đặt))(?: \w+){0,6}? (?:đơn|hàng)"
    r"|có muốn (?:đặt|mua|chốt|lên đơn)(?: \w+){0,4}"
    r"|em (?:tạo|lên) đơn (?:ngay |luôn )?(?:cho|giúp)(?: \w+){0,3} (?:nhé|nha|không)",
    re.IGNORECASE)


def is_offer(sentence: str) -> bool:
    return bool(_OFFER.search(sentence)) and ("?" in sentence or re.search(r"\b(?:nhé|nha)\s*[.!]?$", sentence))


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


def drop_repeated_offer(text: str, state: dict) -> tuple[str, int]:
    """The reply without an invitation to order that the previous reply already made."""
    parts = sentences(text)
    if not any(is_offer(part) for part in parts):
        return text, 0
    repeated = any(is_offer(part) for part in sentences(_previous_reply(state))) or _ordered_this_call(state)
    if not repeated:
        return text, 0
    kept = [part for part in parts if not is_offer(part)]
    if not kept:
        # The whole reply was the invitation: keep it rather than say nothing.
        return text, 0
    return " ".join(kept), len(parts) - len(kept)
