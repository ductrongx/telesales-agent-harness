"""The write engine: one turn in, receipts out, five layers in between.

This module is the seam, not the policy. L1 assembled the evidence, L2 proposed, L3 admitted,
L4 decided and L5 persisted; each of those lives in its own module with its own tests, and
what is left here is the order they run in and what happens when one of them says no.

Three properties of that order are load-bearing:

* **No model call and no network call inside an open transaction.** SQLite allows one writer
  at a time, so a slow call while the write lock is held blocks every other write in the
  process. Candidates arrive already extracted for exactly this reason.
* **Nothing persists for an unidentified caller.** Admission defers every candidate before
  any decision layer is reached, so there is no half-written state to clean up and no row
  attributed to a guess.
* **A refusal is reported, not raised.** Every candidate produces an outcome, so a turn that
  proposed five things and stored two can say which three did not land and why. That listing
  is what the evaluation trace is projected from.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from ecommerce_callcenter_agent.memory.admission import AdmissionGuard, SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.episode import AppendResult, EpisodeService
from ecommerce_callcenter_agent.memory.models import (
    AdmissionDecision, AdmissionResult, CommitStatus, Episode, EventKind, MemoryCandidate,
    QuoteHistory, WriteOp, WriteReceipt,
)
from ecommerce_callcenter_agent.memory.profile import ProfileDecision, ProfileService
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.store import MemoryStore, WriteCommand


@dataclass(frozen=True)
class CandidateOutcome:
    """What happened to one candidate, all the way down or as far as it got.

    Both ``admission`` and the decision are kept rather than collapsed into a status, because
    "refused at the door" and "accepted but the store already said this" are different facts
    about the turn and the second one is not a failure.
    """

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
        """Whether this candidate is worth offering again later.

        Admission defers a candidate whose subject is not yet known; reconciliation defers one
        that contradicts a confirmed value. Both mean "ask again", which is why they are one
        property: the caller that keeps pending items does not care which layer said it.
        """
        return (self.admission.decision is AdmissionDecision.DEFER
                or (self.decision is not None and self.decision.op is WriteOp.DEFER))


@dataclass(frozen=True)
class TurnWriteResult:
    """Everything one turn wrote, refused or put off."""

    outcomes: tuple[CandidateOutcome, ...]
    events: tuple[AppendResult, ...] = ()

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

    def __init__(self, store: MemoryStore, clock: BusinessClock) -> None:
        self._store = store
        self._clock = clock
        self.admission = AdmissionGuard(store, clock)
        self.profile = ProfileService(store, clock)
        self.episodes = EpisodeService(store, clock)

    def write_turn(self, *, candidates: Iterable[MemoryCandidate],
                   subject: SessionSubject, source: TurnSource,
                   episode: Episode | None = None) -> TurnWriteResult:
        """Admit, decide and persist every candidate this turn produced.

        ``episode`` may be ``None``, and then event candidates are refused rather than
        silently dropped: an event with nowhere to be appended is a caller sequencing error,
        and swallowing it would make a missing episode look like a turn with nothing in it.
        """
        outcomes: list[CandidateOutcome] = []
        events: list[AppendResult] = []
        for index, candidate in enumerate(candidates):
            admitted = self.admission.admit(candidate, subject)
            if admitted.decision is not AdmissionDecision.ACCEPT:
                outcomes.append(CandidateOutcome(candidate.candidate_id, admitted))
                continue
            operation_id = f"{source.business_session_ref}|{source.source_turn_ref}|{index}"
            if candidate.target == "profile_fact":
                outcomes.append(self._write_fact(candidate, admitted, source, operation_id))
            elif candidate.target == "episode_event":
                outcomes.append(CandidateOutcome(candidate.candidate_id, admitted))
                events.append(self._append_event(candidate, episode, operation_id))
            elif candidate.target == "quote":
                outcomes.append(self._write_quote(candidate, admitted, episode, source,
                                                  operation_id))
            else:
                outcomes.append(CandidateOutcome(
                    candidate.candidate_id,
                    admitted.model_copy(update={"reason_code": "target_not_supported"})))
        return TurnWriteResult(tuple(outcomes), tuple(events))

    # ------------------------------------------------------------------ L4/L5

    def _write_fact(self, candidate: MemoryCandidate, admitted: AdmissionResult,
                    source: TurnSource, operation_id: str) -> CandidateOutcome:
        """Reconcile and persist one profile candidate.

        The confirmation status comes from admission, not from the candidate: only the host
        holds the evidence that the customer agreed, and reconciliation needs that answer to
        tell a promotion from a repeat.
        """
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
        """Persist a price the customer was actually told.

        Not a profile fact, and the models refuse to let it become one: a price is true of a
        moment, not of a person, and ``MemoryCandidate`` already rejects an agent claim
        aimed at ``profile_fact``. It lands in ``quote_history`` instead, where ``quoted_on``
        and ``delivery_evidence`` travel with it -- so a later call can say "hôm 22/10 bên em
        báo chị X" without that number being available as today's price.

        ``QuoteHistory`` requires ``delivery_evidence``, so a lookup the agent never voiced
        cannot reach this table however the candidate was built. An episode is required for
        the same reason an event needs one: the row references it, and inventing one would
        file the quote under a call that never happened.
        """
        if episode is None:
            return CandidateOutcome(candidate.candidate_id, admitted.model_copy(
                update={"reason_code": "no_open_episode"}))
        payload = candidate.payload
        try:
            quote = QuoteHistory(
                quote_id=f"q-{source.business_session_ref}-{source.source_turn_ref}"
                         f"-{payload['sku']}",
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
            # A malformed quote is a refusal with a reason, not an exception: the turn's
            # other candidates still have to be written.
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
        """One evidence row per fact, carrying the excerpt only if it passed L1's gate.

        Built from the candidate's own provenance rather than re-derived, so the row points at
        the text the extractor actually read.
        """
        return (source.evidence(text=candidate.provenance.source_text,
                                tool_call_ref=candidate.provenance.tool_call_ref),)


def _tool_trace(candidate: MemoryCandidate) -> dict | None:
    """The tool call behind an event, if there was one.

    Names the call that ran; it never copies the prices or stock levels it returned, because
    the next call brief has to ask the tool again rather than answer from a remembered number.
    """
    tool = candidate.payload.get("tool")
    if not tool:
        return None
    return {"name": tool, "args": candidate.payload.get("args") or {}}
