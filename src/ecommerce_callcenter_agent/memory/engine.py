"""The write engine: one turn in, receipts out, five layers in between."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable

from ecommerce_callcenter_agent.memory.admission import AdmissionGuard, SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.episode import AppendResult, EpisodeService
from ecommerce_callcenter_agent.memory.mem0_queue import Mem0Queue
from ecommerce_callcenter_agent.memory.semantic_capture import enqueue_candidate
from ecommerce_callcenter_agent.memory.models import (
    AdmissionDecision, AdmissionResult, CommitStatus, Episode, EventKind, MemoryCandidate,
    QuoteHistory, WriteOp, WriteReceipt,
)
from ecommerce_callcenter_agent.memory.profile import ProfileDecision, ProfileService
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.store import MemoryStore, WriteCommand

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CandidateOutcome:
    """What happened to one candidate, all the way down or as far as it got."""

    candidate_id: str
    admission: AdmissionResult
    decision: ProfileDecision | None = None
    receipt: WriteReceipt | None = None

    @property
    def committed(self) -> bool:
        return (self.receipt is not None
                and self.receipt.commit_status is CommitStatus.COMMITTED)

    @property
    def reason_code(self) -> str | None:
        if self.admission.decision is not AdmissionDecision.ACCEPT:
            return self.admission.reason_code
        if self.receipt is not None and self.receipt.reason_code:
            return self.receipt.reason_code
        return self.decision.reason_code if self.decision else None

    @property
    def deferred(self) -> bool:
        """Whether this candidate is worth offering again later."""
        return (self.admission.decision is AdmissionDecision.DEFER
                or (self.decision is not None and self.decision.op is WriteOp.DEFER))


@dataclass(frozen=True)
class TurnWriteResult:
    """Everything one turn wrote, refused or put off."""

    outcomes: tuple[CandidateOutcome, ...]
    events: tuple[AppendResult, ...] = ()
    #: Queue ids handed to batch extraction. Not writes: nothing is in Mem0 yet, and a
    #: BTC ``memory_writes`` entry must never be built from one.
    queued_semantic: tuple[str, ...] = ()

    @property
    def receipts(self) -> tuple[WriteReceipt, ...]:
        """Committed receipts only, which is all a trace entry may be built from."""
        from_facts = tuple(outcome.receipt for outcome in self.outcomes
                           if outcome.committed and outcome.receipt is not None)
        from_events = tuple(event.receipt for event in self.events
                            if event.appended and event.receipt is not None)
        return from_facts + from_events

    @property
    def deferred(self) -> tuple[CandidateOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.deferred)

    @property
    def refused(self) -> tuple[CandidateOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes
                     if not outcome.committed and not outcome.deferred)


class WriteEngine:
    """Runs L1..L5 for a turn's candidates."""

    def __init__(self, store: MemoryStore, clock: BusinessClock, *,
                 semantic_queue: Mem0Queue | None = None) -> None:
        self._store = store
        self._clock = clock
        # Optional on purpose. Without a queue the engine behaves exactly as before, which
        # is what ``baseline_no_memory`` and every test that predates Mem0 depend on.
        self._queue = semantic_queue
        self.admission = AdmissionGuard(store, clock)
        self.profile = ProfileService(store, clock)
        self.episodes = EpisodeService(store, clock)

    def write_turn(self, *, candidates: Iterable[MemoryCandidate],
                   subject: SessionSubject, source: TurnSource,
                   episode: Episode | None = None) -> TurnWriteResult:
        """Admit, decide and persist every candidate this turn produced."""
        outcomes: list[CandidateOutcome] = []
        events: list[AppendResult] = []
        queued: list[str] = []
        for index, candidate in enumerate(candidates):
            admitted = self.admission.admit(candidate, subject)
            if admitted.decision is not AdmissionDecision.ACCEPT:
                outcomes.append(CandidateOutcome(candidate.candidate_id, admitted))
                continue
            operation_id = f"{source.business_session_ref}|{source.source_turn_ref}|{index}"
            persisted = True
            if candidate.target == "profile_fact":
                outcome = self._write_fact(candidate, admitted, source, operation_id)
                outcomes.append(outcome)
                persisted = outcome.committed
            elif candidate.target == "episode_event":
                outcomes.append(CandidateOutcome(candidate.candidate_id, admitted))
                appended = self._append_event(candidate, episode, operation_id)
                events.append(appended)
                persisted = appended.appended
            elif candidate.target == "quote":
                outcomes.append(self._write_quote(candidate, admitted, episode, source,
                                                  operation_id))
                persisted = False  # a price is a lookup, never a semantic memory
            else:
                outcomes.append(CandidateOutcome(
                    candidate.candidate_id,
                    admitted.model_copy(update={"reason_code": "target_not_supported"})))
                persisted = False
            # Only after the business write landed: Mem0 must never hold a claim that
            # admission refused, or one whose SQL row never committed.
            if persisted:
                queued.extend(self._enqueue_semantic(candidate, admitted, source, episode))
        return TurnWriteResult(tuple(outcomes), tuple(events), tuple(queued))

    def _enqueue_semantic(self, candidate: MemoryCandidate, admitted: AdmissionResult,
                          source: TurnSource, episode: Episode | None) -> list[str]:
        """Offer one committed candidate to the Mem0 queue. Never raises into the turn.

        Semantic memory is an enhancement; the structured write has already succeeded by
        the time this runs. A queue that is unavailable, full or broken must cost the
        customer nothing, so the failure is logged and the turn continues.
        """
        if self._queue is None or not admitted.customer_ref:
            return []
        try:
            queue_id = enqueue_candidate(
                self._queue, candidate=candidate, customer_ref=admitted.customer_ref,
                episode_id=episode.episode_id if episode else None,
                btc_call_ref=source.btc_call_ref)
        except Exception:
            _log.warning("could not queue %s for semantic extraction",
                         candidate.candidate_id, exc_info=True)
            return []
        return [queue_id] if queue_id else []


    def _write_fact(self, candidate: MemoryCandidate, admitted: AdmissionResult,
                    source: TurnSource, operation_id: str) -> CandidateOutcome:
        """Reconcile and persist one profile candidate."""
        decision = self.profile.decide(
            customer_ref=admitted.customer_ref,
            canonical_key=candidate.canonical_key,
            value=candidate.value,
            confirmation_status=admitted.confirmation_status,
            provenance=candidate.provenance,
            times=candidate.times,
            operation_id=operation_id,
            evidence=self._evidence_for(candidate, source),
            btc_call_ref=source.btc_call_ref)
        return CandidateOutcome(candidate.candidate_id, admitted, decision,
                                self.profile.apply(decision))

    def _write_quote(self, candidate: MemoryCandidate, admitted: AdmissionResult,
                     episode: Episode | None, source: TurnSource,
                     operation_id: str) -> CandidateOutcome:
        """Persist a price the customer was actually told."""
        if episode is None:
            return CandidateOutcome(candidate.candidate_id, admitted.model_copy(
                update={"reason_code": "no_open_episode"}))
        payload = candidate.payload
        try:
            quote = QuoteHistory(
                quote_id=f"q-{source.business_session_ref}-{source.source_turn_ref}"
                         f"-{payload['sku']}-{payload['price_quoted_vnd']}",
                customer_ref=admitted.customer_ref,
                episode_id=episode.episode_id,
                sku=payload["sku"],
                variant_sku=payload.get("variant_sku"),
                price_quoted_vnd=payload["price_quoted_vnd"],
                promo_code=payload.get("promo_code"),
                promo_conditions=payload.get("promo_conditions") or {},
                quoted_on=source.call_date,
                source_tool_trace=payload.get("source_tool_trace") or {},
                delivery_evidence=payload.get("delivery_evidence") or {})
        except (KeyError, ValueError) as error:
            return CandidateOutcome(candidate.candidate_id, admitted.model_copy(
                update={"reason_code": f"quote_rejected:{type(error).__name__}"}))
        receipt = self._store.apply(WriteCommand(
            operation_id=operation_id, op=WriteOp.CREATE,
            customer_ref=admitted.customer_ref, quote=quote,
            evidence=self._evidence_for(candidate, source),
            btc_call_ref=source.btc_call_ref))
        return CandidateOutcome(candidate.candidate_id, admitted, None, receipt)

    def _append_event(self, candidate: MemoryCandidate, episode: Episode | None,
                      operation_id: str) -> AppendResult:
        if episode is None:
            return AppendResult(None, None, "no_open_episode")
        return self.episodes.append(
            episode=episode, kind=EventKind(candidate.event_kind),
            actor_kind=candidate.actor_kind, payload=candidate.payload,
            provenance=candidate.provenance, times=candidate.times,
            operation_id=operation_id,
            tool_trace_ref=_tool_trace(candidate))

    @staticmethod
    def _evidence_for(candidate: MemoryCandidate,
                      source: TurnSource) -> tuple[dict, ...]:
        """One evidence row per fact, carrying the excerpt only if it passed L1's gate."""
        return (source.evidence(text=candidate.provenance.source_text,
                                tool_call_ref=candidate.provenance.tool_call_ref),)


def _tool_trace(candidate: MemoryCandidate) -> dict | None:
    """The tool call behind an event, if there was one."""
    tool = candidate.payload.get("tool")
    if not tool:
        return None
    return {"name": tool, "args": candidate.payload.get("args") or {}}
