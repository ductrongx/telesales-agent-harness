"""Do not ask the customer for what is already known.

A question is redundant when it openly asks for a slot the call already holds: a fact
the call brief marks ``must_not_ask``, a value the customer stated in this call, the
product under discussion, or the phone of a resolved customer. Confirming a known value
once is allowed; asking for it again as if unknown is not.

Questions are found with the same extractor that writes ``questions`` into the eval trace
(``evaluation.speech_rules``), so what the agent is stopped from saying and what the
grader counts are one definition, not two that can drift apart.
"""
from __future__ import annotations

import re

from ecommerce_callcenter_agent.evaluation.speech_rules import extract_questions
from ecommerce_callcenter_agent.agent.working import normalise, room_area_matches_topic

#: Perception/profile names that are the same slot as a question slot.
_ALIASES = {"product": "product_advised", "sku": "product_advised", "variant_sku": "product_advised",
            "product_name": "product_advised", "phone_ref": "phone",
            "address": "delivery_area", "address_ref": "delivery_area"}


def known_slots(state: dict) -> dict[str, object]:
    """Slot -> known value (or True when only its presence is known)."""
    known: dict[str, object] = {}
    brief = state.get("call_brief") or {}
    stale = {_ALIASES.get(slot, slot) for slot in brief.get("stale_warnings") or []}
    for slot in brief.get("must_not_ask") or []:
        canonical = _ALIASES.get(slot, slot)
        if canonical not in stale:
            known[canonical] = True
    for slot, value in (brief.get("profile_facts") or {}).items():
        canonical = _ALIASES.get(slot, slot)
        if canonical not in stale:
            known[canonical] = value
    order_ids = set()
    for order in brief.get("orders") or []:
        if isinstance(order, dict) and order.get("order_id"):
            order_ids.add(order["order_id"])
    # Working memory as the model sees it: product-scoped values (size, colour) only for the
    # product under discussion, so a size stated for one pair is never "known" for another.
    from ecommerce_callcenter_agent.agent.working import working_projection

    projection = working_projection(state)
    for group in ("confirmed", "stated"):
        for name, value in (projection.get(group) or {}).items():
            known[_ALIASES.get(name, name)] = value
    from ecommerce_callcenter_agent.agent.checkout import checkout_view, tool_events

    for event in tool_events(state):
        if not event.get("ok"):
            continue
        data = event.get("data") or {}
        if isinstance(data, dict):
            if data.get("order_id"):
                order_ids.add(data["order_id"])
            elif isinstance(data.get("orders"), list):
                for row in data["orders"]:
                    if isinstance(row, dict) and row.get("order_id"):
                        order_ids.add(row["order_id"])
    if len(order_ids) == 1:
        known.setdefault("order_id", next(iter(order_ids)))
    elif len(order_ids) > 1 and known.get("order_id") is True:
        known.pop("order_id")
    focus = (checkout_view(state).get("focus") or {})
    if focus.get("name"):
        known["product_advised"] = focus["name"]
    if (state.get("identity") or {}).get("status") == "resolved":
        known["phone"] = True
    if not room_area_matches_topic(state):
        known.pop("room_area_m2", None)
    return known


def _prior_confirmed_slots(state: dict) -> set[str]:
    """Slots the assistant already asked to confirm earlier in THIS call (BTC rule: 2nd confirm is redundant)."""
    from langchain_core.messages import AIMessage

    confirmed: set[str] = set()
    for msg in state.get("messages") or []:
        if isinstance(msg, AIMessage) and isinstance(msg.content, str) and msg.content.strip():
            for q in extract_questions(msg.content):
                if q["type"] == "confirm":
                    confirmed.add(q["slot"])
    return confirmed


def redundant_questions(reply: str, state: dict) -> list[dict]:
    """Open questions about a known slot, or a 2nd confirmation of a slot already confirmed in this call."""
    known = known_slots(state)
    already_confirmed = _prior_confirmed_slots(state)
    found: list[dict] = []
    for question in extract_questions(reply or ""):
        slot = question["slot"]
        words = normalise(question["text"])
        if (slot == "delivery_area" and question["type"] == "open"
                and re.search(r"\b(?:dia chi|so nha|ten duong)\b", words)):
            from ecommerce_callcenter_agent.agent.checkout import checkout_view, stated_delivery_address

            address = stated_delivery_address(state) or checkout_view(state).get("address")
            if not address:
                continue
        if question["type"] == "open" and slot in known:
            found.append({**question, "known": known[slot]})
        elif question["type"] == "confirm" and slot in known and slot in already_confirmed:
            found.append({**question, "known": known[slot]})
    return found


def retry_feedback(redundant: list[dict]) -> str:
    items = "; ".join(sorted({f"{q['slot']} (đã biết: {q['known']})" if q["known"] is not True
                              else q["slot"] for q in redundant}))
    return ("Bản nháp hỏi lại thông tin đã biết: " + items + ". Không hỏi lại như chưa biết. Dùng giá trị "
            "đã biết để đi tiếp; nếu cần chắc chắn, xác nhận ngắn một lần ('vẫn là … đúng không ạ?'). "
            "Viết lại câu trả lời.")


def drop_redundant_questions(reply: str, state: dict) -> str:
    """Remove the sentences that ask again for a known slot; keep everything else."""
    from ecommerce_callcenter_agent.agent.turn_kind import sentences

    redundant = redundant_questions(reply, state)
    if not redundant:
        return reply
    texts = {q["text"].strip(" .?!") for q in redundant}
    kept = [sentence for sentence in sentences(reply) if sentence.strip(" .?!") not in texts]
    return " ".join(kept) if kept else reply
