"""L2: propose candidates."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

from ecommerce_callcenter_agent.memory import keys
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


def candidates_from_entities(entities: Iterable[Any], source: TurnSource, *,
                             turn_id: str) -> tuple[MemoryCandidate, ...]:
    """Map this turn's perception entities to profile candidates."""
    proposals: list[MemoryCandidate] = []
    for entity in entities:
        name = getattr(entity, "name", None)
        if name is None or getattr(entity, "source_turn_id", None) != turn_id:
            continue
        if name in TURN_LOCAL_ENTITIES:
            continue
        spec = keys.spec_for_entity(name)
        if spec is None:
            continue
        value = getattr(entity, "value", None)
        if spec.value_type == "object" and isinstance(value, str) and value.strip():
            # Perception emits a canonical code ("can hoi chong"); the registry stores an
            # object so a blocker can carry more than its code. Without this every stated
            # blocker was rejected as value_type_mismatch and never reached the next call.
            value = {"key": value.strip(), "label": value.strip()}
        if spec.value_type == "string" and isinstance(value, int) and not isinstance(value, bool):
            # Perception reads "size 41" as the number 41; the registry stores sizes as
            # text ("41", "XL"). Lossless, and otherwise a stated size never got stored.
            value = str(value)
        proposals.append(MemoryCandidate(
            candidate_id=f"cand-{turn_id}-{spec.canonical_key}",
            target="profile_fact",
            canonical_key=spec.canonical_key,
            value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.speech(getattr(entity, "source_text", None)),
            times=source.times(),
            actor_kind="customer"))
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
