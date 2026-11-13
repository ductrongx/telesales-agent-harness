"""Which committed writes become semantic memories, keyed by subject and not by value.

Event Capture splits a turn two ways. The structured half is the system of record and
stays in SQLite. The semantic half is queued here, and this module is that split.

Four rules decide it, in order, each a refusal rather than a filter -- a candidate that
fails one is simply not queued, and the SQL write it came from is untouched:

*Privacy.* Only ``PrivacyClass.STORABLE`` keys may leave for a store whose retention we
do not control. Every sentence is masked and re-checked afterwards, because a key's class
says what the *field* holds, not what the customer said in the same breath.

*Usefulness.* A price, an order id or a variant SKU is a lookup, not a memory. Mem0 earns
its cost on what a lookup cannot answer: why the customer hesitated, what they promised,
what they turned down.

*Evidence.* No turn, no memory. Checked again in the worker, because a queued job can
outlive the state that produced it.

*Commitment.* Only a receipt whose ``commit_status`` is ``COMMITTED`` may be queued. The
receipt also supplies the two things the outbox key needs and this module must not invent:
``operation_id`` as the source event, and ``revision`` as the source version.
"""
from __future__ import annotations

from typing import Any

from ecommerce_callcenter_agent.guardrails.pii import (
    TOKEN, mask_sensitive_identifiers, safe_text,
)
from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.models import (
    CommitStatus, EventKind, MemoryCandidate, PrivacyClass, SourceKind, WriteOp,
)
from ecommerce_callcenter_agent.memory.outbox import Kind, SyncOutbox

#: Longest sentence handed to Mem0. A memory is a sentence, not a transcript; past this
#: it is a quote, and quotes already live in ``evidence_ref``.
MAX_CONTENT_CHARS = 300

#: Events that say something a table cannot. ``QUOTE_ISSUED`` and the ``TOOL_*`` kinds are
#: absent deliberately: they are fully described by ``quote_history`` and
#: ``operation_ledger``, and a paraphrase of a row is a weaker second copy of it.
_SEMANTIC_EVENTS: dict[EventKind, str] = {
    EventKind.OBJECTION: "Khách phản đối",
    EventKind.COMMITMENT: "Khách cam kết",
    EventKind.FOLLOW_UP: "Cần theo dõi tiếp",
    EventKind.PREFERENCE_CONFIRMED: "Khách xác nhận mong muốn",
    EventKind.PREFERENCE_CHANGED: "Khách đổi mong muốn",
    EventKind.HANDOFF: "Chuyển tiếp",
}

#: Keys whose value is an identifier or a figure to be looked up, not remembered.
_LOOKUP_KEYS = frozenset({
    "quote.price_quoted_vnd", "quote.promo_code", "commerce.order_id",
    "commerce.variant_sku",
})

#: How a profile key reads as a Vietnamese sentence. A key missing here is still queued
#: under its export name: a clumsy memory beats a lost one.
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

#: Committed operations that change what Mem0 should hold. ``PROMOTE`` is a confirmation
#: of a value already there, so the memory text is unchanged and no job is needed.
_SYNCED_OPS = {WriteOp.CREATE: "set", WriteOp.SUPERSEDE: "supersede",
               WriteOp.DELETE: "delete"}


def semantic_kind(candidate: MemoryCandidate) -> Kind | None:
    """``profile``, ``episodic``, or ``None`` when this write is not a memory."""
    if candidate.target == "profile_fact":
        return None if candidate.canonical_key in _LOOKUP_KEYS else "profile"
    if candidate.target == "episode_event":
        kind = _event_kind(candidate)
        return "episodic" if kind in _SEMANTIC_EVENTS else None
    return None


def semantic_content(candidate: MemoryCandidate) -> str | None:
    """The sentence Mem0 is asked to hold, masked, or ``None`` if unsafe.

    Built from the structured value, never the raw utterance. The utterance is evidence
    and stays in SQLite; sending it would hand a vector store whatever else was said in
    the same sentence.
    """
    raw = (_profile_sentence(candidate) if candidate.target == "profile_fact"
           else _event_sentence(candidate))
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
    return template.format(value=value) if template else f"{spec.btc_export_key}: {value}"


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

    Both halves are needed. Masking turns a phone number into stars; the re-check stops a
    value masking does not recognise, and an already-substituted mask token, from reaching
    a store outside our retention control.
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


def _subject_of(candidate: MemoryCandidate, episode_id: str | None) -> tuple[str, str]:
    """``(scope, subject_ref)`` for the outbox key.

    The scope is what makes "25m2 of the bedroom" and "25m2 of the living room" two
    subjects rather than one, and what keeps an episodic memory from colliding with a
    standing profile fact of the same name.
    """
    if candidate.target == "episode_event":
        return f"episode:{episode_id}" if episode_id else "episode", episode_id or ""
    payload = candidate.payload or {}
    for field in ("subject_ref", "sku", "variant_sku", "product_ref"):
        value = payload.get(field)
        if value:
            return f"product:{value}", str(value)
    return "session", ""


def enqueue_committed(outbox: SyncOutbox, *, candidate: MemoryCandidate, receipt: Any,
                      customer_ref: str, episode_id: str | None = None,
                      btc_call_ref: str | None = None, session_ref: str | None = None,
                      tx: Any = None) -> str | None:
    """Queue one *committed* write for semantic sync, or decline with no side effect.

    Must be called inside the turn's transaction: the job and the write it describes
    commit together or not at all. Queuing after the commit would lose the job whenever
    the process died in between, and queuing before it would describe a write that never
    happened.
    """
    if outbox is None or not customer_ref or receipt is None:
        return None
    if getattr(receipt, "commit_status", None) is not CommitStatus.COMMITTED:
        return None
    op = _SYNCED_OPS.get(getattr(receipt, "op", None))
    if op is None:
        return None
    kind = semantic_kind(candidate)
    if kind is None:
        return None
    provenance = candidate.provenance
    if provenance.source_kind is SourceKind.AGENT_CLAIM:
        return None
    content = semantic_content(candidate)
    if content is None and op != "delete":
        return None
    # The tombstone check belongs here as well as in the worker: a job queued after an
    # erasure request would resurrect the customer the moment the worker next ran.
    if outbox.tombstoned(customer_ref):
        return None

    scope, subject_ref = _subject_of(candidate, episode_id)
    payload = {
        "op": op,
        "text": content or "",
        "source_refs": [ref for ref in (btc_call_ref, provenance.source_turn_ref) if ref],
        "canonical_key": candidate.canonical_key,
        "event_kind": str(candidate.event_kind) if candidate.event_kind else None,
        "source_kind": str(provenance.source_kind),
    }
    return outbox.enqueue(
        customer_ref=customer_ref, kind=kind,
        source_event_id=str(receipt.operation_id),
        # The committed revision. A worker compares this against SQL immediately before
        # the remote call and refuses a result computed from a value since superseded.
        source_version=int(getattr(receipt, "revision", None) or 0),
        payload=payload, scope=scope, subject_ref=subject_ref,
        canonical_key=candidate.canonical_key, session_ref=session_ref, tx=tx)
