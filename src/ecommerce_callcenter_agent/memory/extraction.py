"""L2: propose candidates. Rules do the structured work; a model may only suggest.

The split is not stylistic. Perception entities already carry a name, a value and the text
they came from, so mapping them to registry keys is a lookup, and a lookup is testable,
reproducible and free. Tool outcomes are likewise already structured: which tool ran and what
it reported is a fact about the process, not a reading of the conversation.

What a model is for is prose — an episode summary — and that happens once per session at
close, not per turn on the write path. A candidate arriving from a model is therefore
indistinguishable here from one arriving from a rule, and that is deliberate: everything a
candidate can claim is constrained by its type, and the admission layer decides the rest.

Three things a candidate structurally cannot do, which is what makes this layer safe to feed
from a model at all:

* It cannot name its subject. ``MemoryCandidate`` has no ``customer_ref``, so an extractor
  reading customer text cannot address another customer's memory.
* It cannot mint its own write key. Content identity is derived after admission, from the
  verified subject.
* It cannot claim confirmation. ``proposed_confirmation`` admits only ``inferred`` or
  ``stated``; reaching ``confirmed`` requires evidence admission holds, not an assertion here.
"""
from __future__ import annotations

from typing import Any, Iterable

from ecommerce_callcenter_agent.memory import keys
from ecommerce_callcenter_agent.memory.models import (
    ConfirmationStatus, EventKind, MemoryCandidate, Provenance, ToolOutcome,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource, strip_internal

#: Perception entity names that are turn-local by nature and never become durable facts.
#: Listed so a reader can see the omission is a decision rather than a gap in the registry:
#: a callback time belongs to a journey's pending action, and a speaker change is a control
#: signal that must not survive the turn it was detected in.
TURN_LOCAL_ENTITIES: frozenset[str] = frozenset({
    "speaker_changed", "callback_at", "phone_ref", "fb_id_ref", "zalo_id_ref",
})

#: Which tool outcome produces which event kind. A timeout is its own kind, not a missing
#: confirmation: the next session has to reconcile a result that may already exist.
_OUTCOME_EVENTS: dict[ToolOutcome, EventKind | None] = {
    ToolOutcome.COMMITTED: EventKind.TOOL_CONFIRMED,
    ToolOutcome.UNKNOWN: EventKind.TOOL_UNKNOWN,
    # A tool that reported failure changed nothing, so there is nothing to remember about it
    # beyond the trace the harness already keeps.
    ToolOutcome.FAILED: None,
}


def candidates_from_entities(entities: Iterable[Any], source: TurnSource, *,
                             turn_id: str) -> tuple[MemoryCandidate, ...]:
    """Map this turn's perception entities to profile candidates.

    Entities from earlier turns are skipped. Perception carries the whole conversation's
    entities forward, and a value the customer mentioned three turns ago has already been
    offered to this layer once; re-proposing it every turn would make the write path's
    behaviour depend on how long the session has run.
    """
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
            # A heard value is stated, never confirmed. Promotion needs evidence that the
            # customer agreed, which perception does not and should not decide.
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.speech(getattr(entity, "source_text", None)),
            times=source.times(),
            actor_kind="customer"))
    return tuple(proposals)


def candidate_from_tool_outcome(*, tool_name: str, args: dict[str, Any],
                                outcome: ToolOutcome, tool_call_ref: str,
                                source: TurnSource, turn_id: str,
                                topic: str | None = None) -> MemoryCandidate | None:
    """Propose an event for a tool that ran, or ``None`` when there is nothing to remember.

    ``payload`` records the *context of the lookup*, never the numbers it returned as current
    truth. Storing "12 in stock" would let a later call brief answer from memory what it must
    ask the inventory tool again; storing "stock was checked for this SKU on this date" keeps
    the useful part without the stale claim.
    """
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
    """Propose an event the conversation produced, such as an objection or a commitment.

    This is the one place a model's reading is genuinely needed — whether a sentence was an
    objection is a judgement — so the caller supplies the kind. It is still only a proposal:
    admission decides, and the resulting event carries the turn it came from so a grader can
    check the claim against the transcript.
    """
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
