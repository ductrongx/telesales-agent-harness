"""Which committed writes are also worth remembering semantically, and as what sentence.

Event Capture splits one turn two ways. The structured half goes to SQLite and stays the
system of record. The semantic half is queued for Mem0, and this module is the split.

Three rules decide the split, in order, and each is a refusal rather than a filter -- a
candidate that fails one is simply not queued, and the SQL write it came from is
unaffected:

*Privacy.* Only ``PrivacyClass.STORABLE`` keys may leave for a vector store we do not
control the retention of. ``TRUSTED_ONLY`` and ``FORBIDDEN`` never go, and every sentence
is masked and re-checked afterwards, because the key's class says what the *field* holds,
not what the customer happened to say in the same breath.

*Usefulness.* A price, an order id or a variant SKU is a lookup, not a memory. Mem0 earns
its cost on the things a lookup cannot answer -- why the customer hesitated, what they
promised to do, what they turned down. Queuing the rest would pay an LLM to paraphrase a
database column.

*Evidence.* No turn, no memory. Enforced again in the worker, because a queue row can
outlive the state that produced it.
"""
from __future__ import annotations

from typing import Any

from ecommerce_callcenter_agent.guardrails.pii import (
    TOKEN, mask_sensitive_identifiers, safe_text,
)
from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.mem0_queue import Mem0Queue
from ecommerce_callcenter_agent.memory.models import (
    EventKind, MemoryCandidate, PrivacyClass, SourceKind,
)
from ecommerce_callcenter_agent.memory.semantic import Scope

#: Longest sentence handed to Mem0. A memory is a sentence, not a transcript; anything
#: past this is a quote that belongs in ``evidence_ref`` where it already is.
MAX_CONTENT_CHARS = 300

#: Events that say something a table cannot. ``QUOTE_ISSUED`` and the ``TOOL_*`` kinds are
#: absent deliberately -- they are fully described by ``quote_history`` and
#: ``operation_ledger``, and a paraphrase of a row is a second, weaker copy of it.
_SEMANTIC_EVENTS: dict[EventKind, str] = {
    EventKind.OBJECTION: "Khách phản đối",
    EventKind.COMMITMENT: "Khách cam kết",
    EventKind.FOLLOW_UP: "Cần theo dõi tiếp",
    EventKind.PREFERENCE_CONFIRMED: "Khách xác nhận mong muốn",
    EventKind.PREFERENCE_CHANGED: "Khách đổi mong muốn",
    EventKind.HANDOFF: "Chuyển tiếp",
}

#: Keys whose value is an identifier or a number to be looked up, not remembered.
_LOOKUP_KEYS = frozenset({
    "quote.price_quoted_vnd", "quote.promo_code", "commerce.order_id",
    "commerce.variant_sku",
})

#: How a profile key reads in a Vietnamese sentence. A key with no phrasing here is still
#: queued, under its export name -- a clumsy memory is better than a lost one.
_PHRASING: dict[str, str] = {
    "trait.room_area_m2": "Diện tích phòng của khách là {value} m2",
    "trait.has_small_children": "Nhà khách có trẻ nhỏ: {value}",
    "trait.size": "Khách dùng size {value}",
    "logistics.payment_preference": "Khách muốn thanh toán bằng {value}",
    "need.budget_vnd": "Ngân sách của khách khoảng {value} đồng",
    "need.product_interest": "Khách quan tâm sản phẩm {value}",
    "need.color": "Khách thích màu {value}",
    "objection.statement": "Khách băn khoăn: {value}",
    "objection.competitor_price_vnd": "Khách so sánh với giá {value} đồng của nơi khác",
    "journey.blocker": "Điều đang cản trở khách: {value}",
}


def semantic_scope(candidate: MemoryCandidate) -> Scope | None:
    """``profile``, ``episodic``, or ``None`` when this write is not a memory."""
    if candidate.target == "profile_fact":
        return None if candidate.canonical_key in _LOOKUP_KEYS else "profile"
    if candidate.target == "episode_event":
        kind = _event_kind(candidate)
        return "episodic" if kind in _SEMANTIC_EVENTS else None
    return None


def semantic_content(candidate: MemoryCandidate) -> str | None:
    """The sentence Mem0 is asked to remember, masked, or ``None`` if unsafe.

    Built from the structured value rather than the raw utterance. The utterance is the
    evidence and stays in SQLite; sending it would hand a vector store whatever else the
    customer said in the same sentence.
    """
    if candidate.target == "profile_fact":
        raw = _profile_sentence(candidate)
    else:
        raw = _event_sentence(candidate)
    return _safe(raw)


def _profile_sentence(candidate: MemoryCandidate) -> str | None:
    key = candidate.canonical_key or ""
    spec = keys.spec_for_canonical(key)
    if spec is None or spec.privacy_class is not PrivacyClass.STORABLE:
        return None
    value = _render(candidate.value)
    if not value:
        return None
    template = _PHRASING.get(key)
    return (template.format(value=value) if template
            else f"{spec.btc_export_key}: {value}")


def _event_sentence(candidate: MemoryCandidate) -> str | None:
    kind = _event_kind(candidate)
    lead = _SEMANTIC_EVENTS.get(kind) if kind else None
    if lead is None:
        return None
    payload = candidate.payload or {}
    detail = next((_render(payload[field]) for field in
                   ("statement", "summary", "note", "text", "value", "reason")
                   if payload.get(field) is not None), "")
    if not detail:
        detail = _render({key: value for key, value in payload.items()
                          if key not in ("tool", "args")})
    return f"{lead}: {detail}" if detail else None


def _event_kind(candidate: MemoryCandidate) -> EventKind | None:
    try:
        return EventKind(candidate.event_kind)
    except ValueError:
        return None


def _render(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "có" if value else "không"
    if isinstance(value, dict):
        return "; ".join(f"{key} {_render(item)}" for key, item in sorted(value.items())
                         if item is not None)
    if isinstance(value, (list, tuple)):
        return ", ".join(_render(item) for item in value if item is not None)
    return str(value).strip()


def _safe(text: str | None) -> str | None:
    """Mask what masking catches, then refuse anything that still looks identifying.

    Both halves are needed. Masking turns a phone number into stars; the re-check is what
    stops a value masking does not recognise, and a mask token that has already been
    substituted, from reaching a store outside our retention control.
    """
    if not text or not text.strip():
        return None
    masked = mask_sensitive_identifiers(text.strip())[:MAX_CONTENT_CHARS]
    if TOKEN.search(masked):
        return None
    try:
        safe_text(masked)
    except ValueError:
        return None
    return masked


def enqueue_candidate(queue: Mem0Queue, *, candidate: MemoryCandidate,
                      customer_ref: str, episode_id: str | None = None,
                      btc_call_ref: str | None = None) -> str | None:
    """Queue one committed candidate for extraction, or decline with no side effect.

    Called only after the SQL write committed. Queuing something that was refused would
    let Mem0 hold a claim the admission guard had already rejected.
    """
    scope = semantic_scope(candidate)
    if scope is None or not customer_ref:
        return None
    content = semantic_content(candidate)
    if content is None:
        return None
    provenance = candidate.provenance
    if provenance.source_kind is SourceKind.AGENT_CLAIM:
        return None
    return queue.enqueue(
        customer_ref=customer_ref, scope=scope, content=content,
        metadata={"canonical_key": candidate.canonical_key,
                  "event_kind": str(candidate.event_kind) if candidate.event_kind else None,
                  "btc_call_ref": btc_call_ref,
                  "source_kind": str(provenance.source_kind)},
        source_kind=str(provenance.source_kind),
        source_session_ref=provenance.source_session_ref,
        source_turn_ref=provenance.source_turn_ref,
        source_text=_safe(provenance.source_text),
        episode_id=episode_id if scope == "episodic" else None)
