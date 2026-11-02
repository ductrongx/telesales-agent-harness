"""Episodes, their event log, and the journeys that outlive them.

Three distinctions this module exists to keep straight, each of which the design documents
state and each of which is easy to collapse in code:

* **A session is not a call.** ``business_session_ref`` identifies the logical interaction and
  is what makes one session one episode. ``btc_call_ref`` is a locator into an evaluation
  trace. In the public samples each call falls on its own day so the two coincide, which is
  exactly why conflating them would pass the samples and fail a chat session spanning days.
* **A session is not a journey.** "Ending a session does not end the journey": a need runs
  across days and channels, so closing an episode never closes its journey.
* **An unidentified caller gets no episode at all.** An episode row with its events attached
  but no verified subject is still conversation content about an unidentified person, so the
  unresolved case produces one ``orphan_episode`` row holding counts and nothing else.

Summaries are the one place a model is allowed near this layer, and only as an input: the
caller passes ``summary_text`` in, already masked, and the service stores it. The length bound
of 20..800 is not a style rule — it is the ``conversation_summary`` constraint from the handoff
brief schema, and a summary outside it makes the brief fail validation, which costs the
graded handoff outright.
"""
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

#: How many times an append re-reads the sequence after losing the race for one.
#: Three, because the loser only loses to writers that committed in the window between its
#: read and its insert, and an episode with three concurrent writers is a different bug.
_SEQ_ATTEMPTS = 3

#: Days of inactivity after which a journey is cold. §6.4 reads "nguội quá 3 tháng"; the
#: project's other three-month window is 91 days, and the two must agree or a journey would
#: go stale on a different day than the purchase intent it is about.
JOURNEY_STALE_DAYS = 91

#: Event kinds the call brief reads. The rest are already represented in Profile or
#: QuoteHistory, so surfacing them again would show the same thing twice.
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
    """Content identity for one event, so a replayed turn appends once.

    A tool event is identified by the call it came from: the same ``inventory.check`` observed
    twice is one observation, whatever the payload text ends up saying. Everything else is
    identified by its turn and its canonical payload, because a turn can legitimately produce
    two events of the same kind — an objection and a commitment in one breath — and keying on
    the turn alone would silently drop the second.
    """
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

    # ------------------------------------------------------------------ episodes

    def open(self, *, episode_id: str, customer_ref: str, business_session_ref: str,
             channel: str, operation_id: str, btc_call_ref: str | None = None,
             journey_id: str | None = None) -> tuple[Episode, WriteReceipt]:
        """Open an episode for a verified customer.

        ``customer_ref`` is required rather than optional. An episode is where turn content
        accumulates, so opening one before identity is resolved is how conversation content
        ends up attached to a guessed person; the unresolved path is :meth:`record_orphan`.
        """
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
        """Close an episode, with the summary state the close mode actually earned.

        A summary is ``final`` only when one was produced. A sweeper closing an abandoned chat
        has no summary to produce from a conversation that stopped mid-sentence, so it gets
        ``provisional`` and the brief treats it accordingly rather than presenting a stub as a
        finished account of the call.
        """
        if episode.status is EpisodeStatus.CLOSED:
            raise EpisodeError(f"episode {episode.episode_id} is already closed")
        if summary_text is None:
            summary_state = SummaryState.NONE
        elif close_mode is CloseMode.TIMEOUT:
            summary_state = SummaryState.PROVISIONAL
        else:
            summary_state = SummaryState.FINAL
        # Rebuilt through the validator rather than copied: ``model_copy`` does not
        # revalidate, and the summary length bound is the handoff brief's own constraint.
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
        # CLOSE, not CREATE. The store upserts either way; ``op`` is the ledger's account of
        # what happened, and calling a close a create left one episode with two "created"
        # lines and none saying it ended. An episode has no ``btc_export_key``, so the trace
        # projection skips it under any op.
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

    # ------------------------------------------------------------------ events

    def append(self, *, episode: Episode, kind: EventKind, actor_kind: str,
               payload: dict[str, Any], provenance: Provenance, times: BusinessTime,
               operation_id: str, event_id: str | None = None,
               tool_trace_ref: dict[str, Any] | None = None) -> AppendResult:
        """Append one event, assigning its ordinal and refusing a repeat of itself.

        The ordinal is read outside the write transaction, so two writers appending to one
        episode can pick the same number; the unique index refuses the second and this method
        re-reads and retries. Holding a sequence under the write lock would serialise every
        append in the system behind the slowest one, for an ordering nobody reads that closely.
        """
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
                # Already recorded under a different ordinal: the turn was replayed.
                return AppendResult(None, None, "already_recorded")
            if last.reason_code != "duplicate_event_seq":
                return AppendResult(None, last, last.reason_code)
        return AppendResult(None, last, "seq_contention")

    def events_for_brief(self, episode_ids: tuple[str, ...]) -> tuple[EpisodeEvent, ...]:
        """The event kinds the brief reads, in order.

        Filtering here rather than in SQL keeps the set in one place next to the table that
        explains it, and the row counts at this scale make the difference unmeasurable.
        """
        return tuple(event for event in self._store.load_events(episode_ids)
                     if event.kind in BRIEF_EVENT_KINDS)

    @staticmethod
    def _require_consistent_tool_event(kind: EventKind, provenance: Provenance) -> None:
        """A timeout proves nothing, so it cannot be filed as a confirmation.

        The database enforces this too. It is checked here as well because the caller gets a
        named error instead of an integrity code, and because getting it wrong means claiming
        an order was placed when the tool never answered.
        """
        if kind is EventKind.TOOL_CONFIRMED and not provenance.is_tool_committed:
            raise EpisodeError(
                "tool_confirmed requires a tool result that reported success")
        if kind is EventKind.TOOL_UNKNOWN and provenance.tool_outcome is None:
            raise EpisodeError("tool_unknown describes a tool call with an unknown outcome")

    # ------------------------------------------------------------------ journeys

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
        """Move a journey to a new status, naming the event that moved it.

        ``transition_source`` is required. A status that changed with nothing pointing at the
        reason cannot be explained to the customer on the next call, which is the entire
        reason the journey is stored across sessions.
        """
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
        """Link an episode to the journey it continues, without changing its status.

        Closing a session does not advance a need, so the link is recorded and the status is
        left to whatever the conversation actually decided.
        """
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
        """Whether a journey has gone quiet long enough to need the need re-confirmed.

        A predicate, not a sweep: deciding this at read time means a replayed scenario
        answers the same way whatever today's date is, and nothing rewrites rows in the
        background to make a brief come out differently.
        """
        return self._clock.days_since(journey.last_activity_at) > JOURNEY_STALE_DAYS

    # ------------------------------------------------------------------ internals

    def _receipt_for_existing(self, episode: Episode, operation_id: str) -> WriteReceipt:
        """One session is one episode, so a second open reports the first one."""
        return WriteReceipt(
            operation_id=operation_id, write_key=None, customer_ref=episode.customer_ref,
            op=WriteOp.CREATE, commit_status=CommitStatus.REJECTED,
            reason_code="session_already_open")


def _iso_or_none(value) -> str | None:
    return None if value is None else value.isoformat()
