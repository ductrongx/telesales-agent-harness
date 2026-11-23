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

#: Asking where an order has got to. Checked first: it mentions an order and nothing
#: else about it, and reading it as a change request would start a procedure the
#: customer did not ask for.
_STATUS_QUERY = re.compile(
    r"\b(?:toi dau|den dau|giao chua|nhan chua|bao lau|khi nao"
    r"|tinh trang|trang thai|kiem tra don|tra cuu don)\b")

#: Walking away. Not a creation however much it looks like a decision, and not a change
#: either until the customer says what they want done with the order they have.
_WITHDRAWAL = re.compile(
    r"\bdoi y\b|\bkhong mua\b|\bkhong lay\b|\bthoi khong\b|\bhuy bo y dinh\b")

#: Something that already exists to be changed.
_EXISTING_ORDER = re.compile(
    r"\bdon (?:hom truoc|cu|truoc|hang hom truoc)\b|\bda dat\b|\bda nhan\b"
    r"\b|\bdon hang cua (?:anh|chi|toi|em)\b|\bma don\b|\bdon so\b|\bod\d+\b"
    r"|\bmoi nhan\b|\bnhan hang hom qua\b|\bdon nay\b")

#: Doing something to an order that exists. "doi y" is excluded by the withdrawal rule
#: above, which is why that rule has to come first.
_CHANGE_REQUEST = re.compile(
    r"\bdoi (?:size|mau|san pham|hang|sang)\b|\bdoi len\b|\btra hang\b|\btra lai\b"
    r"|\bhoan tra\b|\bhuy don\b|\bsua don\b|\bcap nhat don\b|\bdoi dia chi\b"
    r"|\blam thu tuc doi\b|\bthu tuc doi\b")

#: Asking to be sold something now.
_ORDER_REQUEST = re.compile(
    r"\b(?:len|lam|chot|tao)\s+don\b|\bdat hang\b|\bdat mua\b|\blay cai nay\b"
    r"|\blay cai do\b|\bchot don\b|\bmua luon\b")

#: Questions that must not start an ordering procedure.
_PRICE_QUERY = re.compile(r"\bbao gia\b|\bgia bao nhieu\b|\bgia the nao\b")
_STOCK_QUERY = re.compile(r"\bcon\b.*\bkhong\b|\bco\b.*\bkhong\b|\bcon hang\b")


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
    flat = normalise(_current_message(state))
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

    if not flat:
        return decide(None, "no_customer_utterance")

    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    reading = reading_for_turn(state)
    if reading is not None:
        # What the customer meant, as read once for the turn (perception.intent).
        topic = reading["order_topic"]
        if reading["revokes"] >= YES:
            signals.append("withdrawal")
            return decide(None, "customer_withdrew_intent")
        if topic == "tinh_trang":
            signals.append("status_query")
            return decide(None, "order_status_question")
        if topic == "thay_doi":
            signals.append("change_request")
            return decide(MODIFY, "order_change_request")
        if topic == "dat_moi" and reading["acts_now"] >= YES:
            signals.append("order_request")
            return decide(CREATE, "explicit_order_request")
        return decide(None, "no_order_intent")

    # Ordered, and the order is the contract. "Doi size don hom truoc" matches both a
    # change word and an existing-order reference; "chi doi y, khong mua nua" matches a
    # change word too, and only the sequence below tells them apart.
    if _STATUS_QUERY.search(flat):
        signals.append("status_query")
        return decide(None, "order_status_question")
    if _WITHDRAWAL.search(flat):
        signals.append("withdrawal")
        return decide(None, "customer_withdrew_intent")
    if _CHANGE_REQUEST.search(flat):
        signals.append("change_request")
        if _EXISTING_ORDER.search(flat):
            signals.append("existing_order_reference")
        return decide(MODIFY, "explicit_order_change_request")
    if _EXISTING_ORDER.search(flat) and _ORDER_REQUEST.search(flat):
        signals.extend(("existing_order_reference", "order_request"))
        return decide(MODIFY, "order_request_about_an_existing_order")
    if _ORDER_REQUEST.search(flat):
        signals.append("order_request")
        return decide(CREATE, "explicit_order_request")
    if _PRICE_QUERY.search(flat):
        signals.append("price_query")
        return decide(None, "price_question")
    if _STOCK_QUERY.search(flat):
        signals.append("stock_query")
        return decide(None, "stock_question")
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
