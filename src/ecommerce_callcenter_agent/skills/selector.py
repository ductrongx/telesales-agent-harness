"""Which procedure this turn is about, decided by rules and nothing else.

Position 1 of the harness: between what the customer said and the prompt the
orchestrator builds. No model is asked, because a procedure chosen by a second model
would be one more thing to explain when a benchmark moves, and because the signals that
matter here are already explicit in state.

Recognition, not authorisation. Reading a request as an order change says nothing about
whether this caller may change that order: identity, ownership and the order guard
decide that, afterwards and independently. A selection therefore carries the identity
status rather than gating on it -- the agent's first step under the modify procedure is
to verify the customer, and it cannot take that step if the procedure was withheld for
want of verification.

The rules are ordered and the first match wins. Order is part of the contract, not an
implementation detail: "đổi size đơn hôm trước" contains an ordering word and a change
word, and which one is read first decides the answer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from ecommerce_callcenter_agent.memory.polarity import normalise

SKILL_ID = "order-completion"
CREATE = "create"
MODIFY = "modify"
#: The workflow of every skill that is not an order procedure: the whole Steps / Do not /
#: Stop when document, with nothing to choose between inside it.
DOMAIN = "domain"

#: When several skills apply, the first of these wins (design 18.5.7). Safety before sales,
#: wrong prices before closing, an action with a write tool before advice.
STAGE_SKILL_ORDER = (
    "handoff", "price-change", "order-completion", "after-sales-support", "callback-scheduling",
    "objection-handling", "returning-opening", "needs-discovery", "product-advice",
)


@dataclass(frozen=True)
class Selection:
    """What was chosen and why -- the whole record of a decision."""

    skill_id: str | None
    workflow: str | None
    selection_reason: str
    should_inject: bool = False
    matched_signals: tuple[str, ...] = ()
    identity_status: str | None = None
    skill_version: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"skill_id": self.skill_id, "workflow": self.workflow,
                "selection_reason": self.selection_reason,
                "should_inject": self.should_inject,
                "matched_signals": list(self.matched_signals),
                "identity_status": self.identity_status,
                "skill_version": self.skill_version}


def _current_message(state: dict) -> str:
    """What the customer said this turn, and only this turn."""
    turn_id = state.get("turn_id")
    for message in reversed(state.get("messages") or []):
        kwargs = getattr(message, "additional_kwargs", {}) or {}
        if kwargs.get("turn_id") != turn_id:
            continue
        if getattr(message, "type", None) == "human" and isinstance(message.content, str):
            return message.content
    return ""


def _entity_names(state: dict) -> set[str]:
    perception = state.get("perception") or {}
    return {item.get("name") for item in perception.get("entities") or []
            if isinstance(item, dict)}


def select(state: dict, *, skill_version: str | None = None) -> Selection:
    """The procedure this turn calls for, or none, from state alone.

    Deterministic by construction: the same state yields the same answer, and the
    answer does not depend on how the registry happened to be ordered.
    """
    identity_status = (state.get("identity") or {}).get("status")
    said = _current_message(state)
    signals: list[str] = []

    def decide(workflow: str | None, reason: str) -> Selection:
        return Selection(
            skill_id=SKILL_ID if workflow else None, workflow=workflow,
            selection_reason=reason,
            # The runtime sets this once the text is rendered and fits its budget, so a
            # trace never records a selection as guidance the prompt did not carry.
            should_inject=False,
            matched_signals=tuple(signals), identity_status=identity_status,
            skill_version=skill_version)

    if not said.strip():
        return decide(None, "no_customer_utterance")

    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    reading = reading_for_turn(state)
    if reading is not None:
        # What the customer meant, as read once for the turn (perception.intent). The order of
        # the cases is the contract: walking away and asking about an order's progress are
        # not a sale, a change to an existing order is not a second sale.
        topic = reading["order_topic"]
        if reading["revokes"] >= YES:
            signals.append("withdrawal")
            return decide(None, "customer_withdrew_intent")
        if topic == "tinh_trang":
            signals.append("status_query")
            return decide(None, "order_status_question")
        if topic == "thay_doi":
            signals.append("change_request")
            return decide(MODIFY, "explicit_order_change_request")
        if topic == "dat_moi" and reading["acts_now"] >= YES:
            signals.append("order_request")
            return decide(CREATE, "explicit_order_request")
        if "sku" in _entity_names(state) or "product_name" in _entity_names(state):
            signals.append("product_mentioned")
            return decide(None, "product_mentioned_without_a_decision")
        return decide(None, "no_order_intent")

    # Not read: no order is started or changed on a meaning nobody read.
    if "sku" in _entity_names(state) or "product_name" in _entity_names(state):
        signals.append("product_mentioned")
        return decide(None, "product_mentioned_without_a_decision")
    return decide(None, "no_order_intent")


def select_for_stage(state: dict, *, versions: dict[str, str] | None = None) -> Selection:
    """At most one skill for this turn, from the stage, its flags and the customer's words.

    Deterministic and first-match: the order of ``STAGE_SKILL_ORDER`` is the contract, so
    the same state always names the same skill. The order procedures keep their own
    selector (create or modify); every other skill is a ``domain`` document.
    """
    from ecommerce_callcenter_agent.agent.turn_kind import classify_turn

    versions = versions or {}
    stage = state.get("stage") or "S1"
    flags = set(state.get("stage_flags") or [])
    turn = classify_turn(state)
    verdict = (turn.get("handoff") or {}).get("verdict")
    base = select(state, skill_version=versions.get(SKILL_ID))
    wanted = {
        "handoff": verdict == "required" or (verdict == "allowed" and stage == "H1"),
        "price-change": "gia_km_doi" in flags,
        "order-completion": base.workflow is not None,
        "after-sales-support": stage == "H1",
        "callback-scheduling": (stage == "S4" and bool(flags & {"hoi_nguoi_nha", "can_nhac"}))
        or bool(turn.get("callback_intent")),
        "objection-handling": bool(flags & {"phan_doi_gia", "doi_thu"}),
        "returning-opening": stage == "S1" and "khach_quay_lai" in flags,
        "needs-discovery": stage == "S2",
        "product-advice": stage == "S3",
    }
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    reading = reading_for_turn(state)
    if reading is not None:
        # What the customer means *this turn* decides these three; a flag raised turns ago
        # (an objection already answered) no longer pulls its procedure into the prompt. The
        # stage keeps the long-running ones: the opening of a returning call, discovery, advice.
        wanted["after-sales-support"] = stage == "H1" or reading["order_topic"] in {
            "tinh_trang", "thay_doi"}
        wanted["callback-scheduling"] = (reading["deferral"] is not None
                                         or reading.get("callback_agreed", 0.0) >= YES)
        wanted["objection-handling"] = reading["objection"] is not None
    identity_status = (state.get("identity") or {}).get("status")
    for skill_id in STAGE_SKILL_ORDER:
        if not wanted[skill_id]:
            continue
        reason = f"stage:{stage}:{skill_id}"
        if skill_id == SKILL_ID:
            return replace(base, selection_reason=reason)
        return Selection(
            skill_id=skill_id, workflow=DOMAIN, selection_reason=reason,
            should_inject=False, matched_signals=tuple(sorted(flags)),
            identity_status=identity_status, skill_version=versions.get(skill_id))
    return Selection(skill_id=None, workflow=None, selection_reason=f"stage:{stage}:none",
                     matched_signals=tuple(sorted(flags)),
                     identity_status=identity_status)
