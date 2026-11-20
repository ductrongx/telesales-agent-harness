"""L2: propose candidates."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.identity import candidate_identity
from ecommerce_callcenter_agent.memory.polarity import (
    ASSERT, INQUIRE, RETRACT, is_choice, polarity_for,
)
from ecommerce_callcenter_agent.memory.models import (
    ConfirmationStatus, EventKind, MemoryCandidate, Provenance, ToolOutcome,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource, strip_internal

TURN_LOCAL_ENTITIES: frozenset[str] = frozenset({
    "speaker_changed", "callback_at", "phone_ref", "fb_id_ref", "zalo_id_ref",
})

_OUTCOME_EVENTS: dict[ToolOutcome, EventKind | None] = {
    ToolOutcome.COMMITTED: EventKind.TOOL_CONFIRMED,
    ToolOutcome.UNKNOWN: EventKind.TOOL_UNKNOWN,
    ToolOutcome.FAILED: None,
}

# These names are produced by the Perception contract.  Only events with a sourced
# customer utterance are captured here; this is deliberately not a keyword scan over raw
# conversation history.
_SPEECH_EVENTS: dict[str, EventKind] = {
    "objection": EventKind.OBJECTION,
    "callback_at": EventKind.FOLLOW_UP,
}


def entity_polarity(entity: Any) -> str:
    """How this entity's value was meant, preferring what perception decided.

    Perception sees the sentence and can tell which phrase a negation governs, so its
    own judgement wins where it made one. The text fallback reads the entity's evidence
    slice -- the span quoted for *this* value -- and exists because the field is
    optional: an older or terser perception result must not silently make every
    rejection a choice again.
    """
    stated = getattr(entity, "polarity", None)
    if stated in (ASSERT, RETRACT, INQUIRE):
        return stated
    return polarity_for(getattr(entity, "source_text", None))


def candidates_from_entities(entities: Iterable[Any], source: TurnSource, *,
                             turn_id: str) -> tuple[MemoryCandidate, ...]:
    """Map this turn's asserted perception entities to profile candidates.

    A rejected or questioned value is skipped here rather than filtered later, because
    a profile candidate *is* an assertion that this is the customer's choice. The
    rejection is not discarded: :func:`retraction_candidates` keeps it as episode
    history, where "khong lay mau den nua" is useful and harmless.
    """
    proposals: list[MemoryCandidate] = []
    # Identical proposals are one proposal. A customer who says the same colour twice in
    # a turn has made one choice, and emitting it twice would inflate the turn's
    # operation count with a write the engine then has to recognise as a replay.
    seen: set[str] = set()
    # What this turn rejected, per key. Carried onto the asserting candidate so the
    # reconciler can tell an explicit change of mind from a passing mention: the first
    # may overwrite a confirmed value, the second may not.
    retracted = _retracted_by_key(entities, turn_id=turn_id)
    for entity in entities:
        name = getattr(entity, "name", None)
        if name is None or getattr(entity, "source_turn_id", None) != turn_id:
            continue
        if name in TURN_LOCAL_ENTITIES:
            continue
        spec = keys.spec_for_entity(name)
        if spec is None:
            continue
        # Only a rejection is blocked here. A questioned value is still an observation
        # of what the customer wants -- in this domain they routinely state a
        # requirement as a question ("phong 35m2 thi dung may nao?", "con size 39 mau
        # den khong?") -- and dropping those discarded 13 of 31 entities on the official
        # scenarios, which showed up as carry-over collapsing and the agent re-asking
        # what it had thrown away. It is admitted as `stated`, so it still cannot
        # confirm anything or overwrite a confirmed value; that gate is elsewhere.
        if entity_polarity(entity) == RETRACT:
            continue
        value = getattr(entity, "value", None)
        if spec.value_type == "object" and isinstance(value, str) and value.strip():
            # Perception emits a canonical code ("can hoi chong"); the registry stores an
            # object so a blocker can carry more than its code. Without this every stated
            # blocker was rejected as value_type_mismatch and never reached the next call.
            from ecommerce_callcenter_agent.perception.entity_schema import BLOCKER_LABELS

            code = value.strip()
            # The label is how the next call reads it back (PB-01): "cần hỏi chồng", the
            # code's own words with their diacritics, not the folded code.
            value = {"key": code, "label": BLOCKER_LABELS.get(code, code)}
        if spec.value_type == "string" and isinstance(value, int) and not isinstance(value, bool):
            # Perception reads "size 41" as the number 41; the registry stores sizes as
            # text ("41", "XL"). Lossless, and otherwise a stated size never got stored.
            value = str(value)
        # Identity over the normalised value, so "41" and 41 are one proposal.
        identity = candidate_identity(
            session_ref=source.business_session_ref, turn_ref=turn_id,
            target="profile_fact", canonical_key=spec.canonical_key, value=value)
        if identity in seen:
            continue
        seen.add(identity)
        proposals.append(MemoryCandidate(
            # Includes the value, because a turn can offer two values for one key --
            # "khong lay mau den nua, cho anh mau trang" -- and keying on the canonical
            # key alone gave both the same id, so the second silently overwrote the
            # first and the rejected colour became current.
            candidate_id=identity,
            target="profile_fact",
            canonical_key=spec.canonical_key,
            value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.speech(getattr(entity, "source_text", None)),
            times=source.times(),
            actor_kind="customer",
            payload={"retracts": retracted.get(spec.canonical_key, [])}))
    return tuple(proposals)


def _retracted_by_key(entities: Iterable[Any], *, turn_id: str) -> dict[str, list[Any]]:
    """Values this turn refused, grouped by the key they belong to."""
    rejected: dict[str, list[Any]] = {}
    for entity in entities:
        name = getattr(entity, "name", None)
        if name is None or getattr(entity, "source_turn_id", None) != turn_id:
            continue
        if entity_polarity(entity) != RETRACT:
            continue
        spec = keys.spec_for_entity(name)
        if spec is None:
            continue
        rejected.setdefault(spec.canonical_key, []).append(getattr(entity, "value", None))
    return rejected


def retraction_candidates(entities: Iterable[Any], source: TurnSource, *,
                          turn_id: str) -> tuple[MemoryCandidate, ...]:
    """Keep what the customer ruled out, as history rather than as a fact.

    "Khong lay mau den nua" is worth remembering -- it is why the choice changed, and
    an agent that offers black again on the next call has forgotten something the
    customer said. What it must never become is ``need.color = den``, which is what
    happened when every mentioned value was treated as a choice.

    An episode event, so it is sourced, ordered and bounded by the call, and carries no
    claim about what the customer currently wants.
    """
    proposals: list[MemoryCandidate] = []
    for entity in entities:
        name = getattr(entity, "name", None)
        if name is None or getattr(entity, "source_turn_id", None) != turn_id:
            continue
        if entity_polarity(entity) != RETRACT:
            continue
        spec = keys.spec_for_entity(name)
        if spec is None:
            continue
        value = getattr(entity, "value", None)
        text = getattr(entity, "source_text", None)
        proposals.append(candidate_from_speech_event(
            # An existing kind, not a new one: the schema constrains this column, and
            # "the customer moved off this value" is what preference_changed means.
            kind=EventKind.PREFERENCE_CHANGED, text=text, source=source,
            turn_id=turn_id,
            payload={"canonical_key": spec.canonical_key, "rejected_value": value}))
    return tuple(proposals)


def speech_event_candidates(entities: Iterable[Any], source: TurnSource, *,
                            turn_id: str) -> tuple[MemoryCandidate, ...]:
    """Capture sourced customer events without putting an LLM on the write path.

    Profile facts and episodic events intentionally remain separate candidates: an
    objection can be useful history even where its structured fact is later deferred.
    """
    proposals: list[MemoryCandidate] = []
    for entity in entities:
        name = getattr(entity, "name", None)
        if (name not in _SPEECH_EVENTS
                or getattr(entity, "source_turn_id", None) != turn_id):
            continue
        value = getattr(entity, "value", None)
        text = getattr(entity, "source_text", None) or (str(value) if value is not None else None)
        payload = ({"statement": str(value)} if name == "objection" and value is not None
                   else {"callback_at": value} if name == "callback_at" else {})
        proposals.append(candidate_from_speech_event(
            kind=_SPEECH_EVENTS[name], text=text, source=source, turn_id=turn_id,
            payload=payload))
    return tuple(proposals)


def speech_event_candidates(entities: Iterable[Any], source: TurnSource, *,
                            turn_id: str) -> tuple[MemoryCandidate, ...]:
    """Capture sourced customer events without putting an LLM on the write path.

    Profile facts and episodic events intentionally remain separate candidates: an
    objection can be useful history even where its structured fact is later deferred.
    """
    proposals: list[MemoryCandidate] = []
    for entity in entities:
        name = getattr(entity, "name", None)
        if (name not in _SPEECH_EVENTS
                or getattr(entity, "source_turn_id", None) != turn_id):
            continue
        value = getattr(entity, "value", None)
        text = getattr(entity, "source_text", None) or (str(value) if value is not None else None)
        payload = ({"statement": str(value)} if name == "objection" and value is not None
                   else {"callback_at": value} if name == "callback_at" else {})
        proposals.append(candidate_from_speech_event(
            kind=_SPEECH_EVENTS[name], text=text, source=source, turn_id=turn_id,
            payload=payload))
    return tuple(proposals)


def candidate_from_tool_outcome(*, tool_name: str, args: dict[str, Any],
                                outcome: ToolOutcome, tool_call_ref: str,
                                source: TurnSource, turn_id: str,
                                topic: str | None = None) -> MemoryCandidate | None:
    """Propose an event for a tool that ran, or None when there is nothing to remember."""
    kind = _OUTCOME_EVENTS.get(outcome)
    if kind is None:
        return None
    safe_args = strip_internal(args)
    return MemoryCandidate(
        candidate_id=f"cand-{turn_id}-{tool_call_ref}",
        target="episode_event",
        event_kind=kind,
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=source.tool_result(tool_call_ref=tool_call_ref, outcome=outcome),
        times=source.times(),
        actor_kind="tool",
        payload={
            "topic": topic or tool_name,
            "tool": tool_name,
            "args": safe_args,
            "checked_on": source.call_date.isoformat(),
        })


def candidate_from_speech_event(*, kind: EventKind, text: str | None,
                                source: TurnSource, turn_id: str,
                                payload: dict[str, Any] | None = None,
                                actor_kind: str = "customer") -> MemoryCandidate:
    """Propose an event the conversation produced, such as an objection or a commitment."""
    provenance: Provenance = (source.agent_claim(text) if actor_kind == "agent"
                              else source.speech(text))
    fingerprint = hashlib.sha256(json.dumps(
        {"turn": turn_id, "kind": str(kind), "payload": payload or {}, "text": text or ""},
        ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:20]
    return MemoryCandidate(
        # Stable across a retry, distinct for two events of the same kind in one turn.
        candidate_id=f"cand-{turn_id}-{kind}-{fingerprint}",
        target="episode_event",
        event_kind=kind,
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=provenance,
        times=source.times(),
        actor_kind=actor_kind,
        payload=payload or {})
