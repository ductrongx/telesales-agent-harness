"""L2: propose candidates."""
from __future__ import annotations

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
        proposals.append(MemoryCandidate(
            candidate_id=f"cand-{turn_id}-{spec.canonical_key}",
            target="profile_fact",
            canonical_key=spec.canonical_key,
            value=getattr(entity, "value", None),
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.speech(getattr(entity, "source_text", None)),
            times=source.times(),
            actor_kind="customer"))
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
    return MemoryCandidate(
        candidate_id=f"cand-{turn_id}-{kind}",
        target="episode_event",
        event_kind=kind,
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=provenance,
        times=source.times(),
        actor_kind=actor_kind,
        payload=payload or {})
