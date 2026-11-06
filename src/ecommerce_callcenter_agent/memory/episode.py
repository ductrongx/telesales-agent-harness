"""Episodes, their event log, and the journeys that outlive them."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Literal

from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, CloseMode, CommitStatus, Episode, EpisodeEvent, EpisodeOutcome,
    EpisodeStatus, EventKind, Journey, JourneyStatus, Provenance, SummaryState, WriteOp,
    WriteReceipt, turn_ordinal,
)
from ecommerce_callcenter_agent.memory.profile import canonical_value
from ecommerce_callcenter_agent.memory.store import (
    EpisodeQuery, MemoryStore, WriteCommand,
)

_SEQ_ATTEMPTS = 3
JOURNEY_STALE_DAYS = 91

BRIEF_EVENT_KINDS: frozenset[EventKind] = frozenset({
    EventKind.TOOL_CONFIRMED, EventKind.TOOL_UNKNOWN, EventKind.COMMITMENT,
    EventKind.FOLLOW_UP, EventKind.HANDOFF, EventKind.OBJECTION,
})

IdentityStatus = Literal["unresolved", "not_found", "ambiguous", "error"]


class EpisodeError(RuntimeError):
    """A caller asked for something the episode model does not allow."""


def event_dedup_key(business_session_ref: str, kind: EventKind, *,
                    tool_call_ref: str | None = None,
                    source_turn_ref: str | None = None,
                    payload: dict[str, Any] | None = None) -> str:
    """Content identity for one event, so a replayed turn appends once."""
    if tool_call_ref:
        material = f"{business_session_ref}|{kind}|{tool_call_ref}"
    else:
        material = "|".join([
            business_session_ref, str(kind), source_turn_ref or "",
            canonical_value(payload or {}),
        ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]


@dataclass(frozen=True)
class AppendResult:
    """What an append did. ``receipt`` is ``None`` when the event was already recorded."""

    event: EpisodeEvent | None
    receipt: WriteReceipt | None
    reason_code: str | None = None

    @property
    def appended(self) -> bool:
        return self.receipt is not None and \
            self.receipt.commit_status is CommitStatus.COMMITTED


class EpisodeService:
    """Opens, appends to and closes episodes; links them to journeys."""

    def __init__(self, store: MemoryStore, clock: BusinessClock) -> None:
        self._store = store
        self._clock = clock


    def open(self, *, episode_id: str, customer_ref: str, business_session_ref: str,
             channel: str, operation_id: str, btc_call_ref: str | None = None,
             journey_id: str | None = None) -> tuple[Episode, WriteReceipt]:
        """Open an episode for a verified customer."""
        if not customer_ref.strip():
            raise EpisodeError(
                "an episode needs a verified customer; use record_orphan when identity "
                "never resolved")
        existing = self.current_episode(business_session_ref)
        if existing is not None:
            return existing, self._receipt_for_existing(existing, operation_id)
        episode = Episode(
            episode_id=episode_id, customer_ref=customer_ref,
            business_session_ref=business_session_ref, btc_call_ref=btc_call_ref,
            journey_id=journey_id, channel=channel, call_date=self._clock.call_date,
            status=EpisodeStatus.OPEN, summary_state=SummaryState.NONE,
            opened_at=self._clock.recorded_at())
        receipt = self._store.apply(WriteCommand(
            operation_id=operation_id, op=WriteOp.CREATE, customer_ref=customer_ref,
            episode=episode, btc_call_ref=btc_call_ref))
        return episode, receipt

    def close(self, *, episode: Episode, close_mode: CloseMode, operation_id: str,
              summary_text: str | None = None,
              outcome: EpisodeOutcome | None = None,
              unresolved_items: tuple[str, ...] = (),
              summary_model: str | None = None,
              prompt_version: str | None = None) -> tuple[Episode, WriteReceipt]:
        """Close an episode, with the summary state the close mode actually earned."""
        if episode.status is EpisodeStatus.CLOSED:
            raise EpisodeError(f"episode {episode.episode_id} is already closed")
        if summary_text is None:
            summary_state = SummaryState.NONE
        elif close_mode is CloseMode.TIMEOUT:
            summary_state = SummaryState.PROVISIONAL
        else:
            summary_state = SummaryState.FINAL
        closed = Episode.model_validate(episode.model_dump(mode="json") | {
            "status": EpisodeStatus.CLOSED,
            "close_mode": close_mode,
            "closed_at": self._clock.recorded_at().isoformat(),
            "summary_state": summary_state,
            "summary_text": summary_text,
            "outcome": outcome,
            "unresolved_items": list(unresolved_items),
            "summary_model": summary_model,
            "prompt_version": prompt_version,
        })
        receipt = self._store.apply(WriteCommand(
            operation_id=operation_id, op=WriteOp.CLOSE,
            customer_ref=episode.customer_ref, episode=closed,
            btc_call_ref=episode.btc_call_ref))
        return closed, receipt

    def record_orphan(self, *, business_session_ref: str, channel: str,
                      identity_status_final: IdentityStatus, candidate_count: int,
                      turn_count: int) -> None:
        """Record a session that never got an identified caller, and nothing about them."""
        self._store.record_orphan(
            business_session_ref, channel=channel,
            call_date=self._clock.call_date.isoformat(),
            identity_status_final=identity_status_final,
            candidate_count=candidate_count, turn_count=turn_count)

    def current_episode(self, business_session_ref: str) -> Episode | None:
        """The episode for this session, open or closed. One session is one episode."""
        return self._store.load_episode_by_session(business_session_ref)

    def recent_episodes(self, customer_ref: str, limit: int = 3) -> tuple[Episode, ...]:
        """The three most recent episodes, which is the window the call brief reads."""
        return self._store.load_episodes(EpisodeQuery(
            customer_ref=customer_ref, limit=limit))


    def append(self, *, episode: Episode, kind: EventKind, actor_kind: str,
               payload: dict[str, Any], provenance: Provenance, times: BusinessTime,
               operation_id: str, event_id: str | None = None,
               tool_trace_ref: dict[str, Any] | None = None) -> AppendResult:
        """Append one event, assigning its ordinal and refusing a repeat of itself."""
        self._require_consistent_tool_event(kind, provenance)
        dedup_key = event_dedup_key(
            episode.business_session_ref, kind,
            tool_call_ref=provenance.tool_call_ref,
            source_turn_ref=provenance.source_turn_ref, payload=payload)
        last: WriteReceipt | None = None
        for attempt in range(_SEQ_ATTEMPTS):
            event = EpisodeEvent(
                event_id=event_id or f"ev-{dedup_key[:16]}",
                episode_id=episode.episode_id, customer_ref=episode.customer_ref,
                seq=self._store.next_event_seq(episode.episode_id), kind=kind,
                actor_kind=actor_kind, payload=payload, provenance=provenance, times=times,
                btc_turn_ordinal=turn_ordinal(provenance.source_turn_ref),
                tool_trace_ref=tool_trace_ref, dedup_key=dedup_key)
            last = self._store.apply(WriteCommand(
                operation_id=f"{operation_id}#{attempt}" if attempt else operation_id,
                op=WriteOp.CREATE, customer_ref=episode.customer_ref, event=event,
                btc_call_ref=episode.btc_call_ref))
            if last.commit_status is CommitStatus.COMMITTED:
                return AppendResult(event, last)
            if last.reason_code == "duplicate_event":
                return AppendResult(None, None, "already_recorded")
            if last.reason_code != "duplicate_event_seq":
                return AppendResult(None, last, last.reason_code)
        return AppendResult(None, last, "seq_contention")

    def events_for_brief(self, episode_ids: tuple[str, ...]) -> tuple[EpisodeEvent, ...]:
        """The event kinds the brief reads, in order."""
        return tuple(event for event in self._store.load_events(episode_ids)
                     if event.kind in BRIEF_EVENT_KINDS)

    @staticmethod
    def _require_consistent_tool_event(kind: EventKind, provenance: Provenance) -> None:
        """A timeout proves nothing, so it cannot be filed as a confirmation."""
        if kind is EventKind.TOOL_CONFIRMED and not provenance.is_tool_committed:
            raise EpisodeError(
                "tool_confirmed requires a tool result that reported success")
        if kind is EventKind.TOOL_UNKNOWN and provenance.tool_outcome is None:
            raise EpisodeError("tool_unknown describes a tool call with an unknown outcome")


    def open_journey(self, *, journey_id: str, customer_ref: str, need_scope: str,
                     operation_id: str, status: JourneyStatus = JourneyStatus.CONSULTING,
                     episode_ids: tuple[str, ...] = ()) -> tuple[Journey, WriteReceipt]:
        journey = Journey(
            journey_id=journey_id, customer_ref=customer_ref, need_scope=need_scope,
            status=status, episode_ids=episode_ids, opened_at=self._clock.call_date,
            last_activity_at=self._clock.call_date)
        receipt = self._store.apply(WriteCommand(
            operation_id=operation_id, op=WriteOp.CREATE, customer_ref=customer_ref,
            journey=journey))
        return journey, receipt

    def advance_journey(self, *, journey: Journey, status: JourneyStatus,
                        operation_id: str, transition_source: str,
                        blocker: dict[str, Any] | None = None,
                        pending_action: str | None = None,
                        episode_ids: tuple[str, ...] | None = None,
                        close: bool = False) -> tuple[Journey, WriteReceipt]:
        """Move a journey to a new status, naming the event that moved it."""
        if not transition_source.strip():
            raise EpisodeError("a journey transition names the event that caused it")
        updated = Journey.model_validate(journey.model_dump(mode="json") | {
            "status": status,
            "blocker": blocker if blocker is not None else journey.blocker,
            "pending_action": (pending_action if pending_action is not None
                               else journey.pending_action),
            "episode_ids": list(episode_ids if episode_ids is not None
                                else journey.episode_ids),
            "last_activity_at": self._clock.call_date.isoformat(),
            "closed_at": (self._clock.call_date.isoformat() if close
                          else _iso_or_none(journey.closed_at)),
            "transition_source": transition_source,
        })
        receipt = self._store.apply(WriteCommand(
            operation_id=operation_id, op=WriteOp.CREATE,
            customer_ref=journey.customer_ref, journey=updated))
        return updated, receipt

    def attach_episode(self, *, journey: Journey, episode: Episode,
                       operation_id: str) -> tuple[Journey, WriteReceipt | None]:
        """Link an episode to the journey it continues, without changing its status."""
        if episode.episode_id in journey.episode_ids:
            return journey, None
        return self.advance_journey(
            journey=journey, status=journey.status, operation_id=operation_id,
            transition_source=f"episode:{episode.episode_id}",
            episode_ids=journey.episode_ids + (episode.episode_id,))

    def open_journeys(self, customer_ref: str, limit: int = 2) -> tuple[Journey, ...]:
        """The two most recent open journeys, the window §6.4 gives the call brief."""
        return self._store.load_journeys(customer_ref, open_only=True)[:limit]

    def is_cold(self, journey: Journey) -> bool:
        """Whether a journey has gone quiet long enough to need the need re-confirmed."""
        return self._clock.days_since(journey.last_activity_at) > JOURNEY_STALE_DAYS


    def _receipt_for_existing(self, episode: Episode, operation_id: str) -> WriteReceipt:
        """One session is one episode, so a second open reports the first one."""
        return WriteReceipt(
            operation_id=operation_id, write_key=None, customer_ref=episode.customer_ref,
            op=WriteOp.CREATE, commit_status=CommitStatus.REJECTED,
            reason_code="session_already_open")


def _iso_or_none(value) -> str | None:
    return None if value is None else value.isoformat()
