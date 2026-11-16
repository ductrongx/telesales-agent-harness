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

from ecommerce_callcenter_agent.evaluation.speech_rules import extract_questions

#: Perception/profile names that are the same slot as a question slot.
_ALIASES = {"product": "product_advised", "sku": "product_advised", "variant_sku": "product_advised",
            "product_name": "product_advised", "phone_ref": "phone"}


def known_slots(state: dict) -> dict[str, object]:
    """Slot -> known value (or True when only its presence is known)."""
    known: dict[str, object] = {}
    brief = state.get("call_brief") or {}
    for slot in brief.get("must_not_ask") or []:
        known[_ALIASES.get(slot, slot)] = True
    for slot, value in (brief.get("profile_facts") or {}).items():
        if slot not in (brief.get("stale_warnings") or []):
            known.setdefault(_ALIASES.get(slot, slot), value)
    # Working memory as the model sees it: product-scoped values (size, colour) only for the
    # product under discussion, so a size stated for one pair is never "known" for another.
    from ecommerce_callcenter_agent.agent.working import working_projection

    projection = working_projection(state)
    for group in ("confirmed", "stated"):
        for name, value in (projection.get(group) or {}).items():
            known[_ALIASES.get(name, name)] = value
    from ecommerce_callcenter_agent.agent.checkout import checkout_view

    focus = (checkout_view(state).get("focus") or {})
    if focus.get("name"):
        known["product_advised"] = focus["name"]
    if (state.get("identity") or {}).get("status") == "resolved":
        known["phone"] = True
    return known


def redundant_questions(reply: str, state: dict) -> list[dict]:
    """Open questions in ``reply`` about a slot the call already knows."""
    known = known_slots(state)
    return [{**question, "known": known[question["slot"]]}
            for question in extract_questions(reply or "")
            if question["type"] == "open" and question["slot"] in known]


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
    texts = [q["text"] for q in redundant]
    kept = [s for s in sentences(reply) if not any(text in s or s in text for text in texts)]
    return " ".join(kept)
