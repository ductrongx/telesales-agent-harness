"""The write engine: one turn in, receipts out, five layers in between."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from typing import Iterable

from ecommerce_callcenter_agent.memory.admission import AdmissionGuard, SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.episode import AppendResult, EpisodeService
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.semantic_capture import enqueue_committed
from ecommerce_callcenter_agent.memory.models import (
    AdmissionDecision, AdmissionResult, CommitStatus, Episode, EventKind, MemoryCandidate,
    QuoteHistory, WriteOp, WriteReceipt,
)
from ecommerce_callcenter_agent.memory.profile import ProfileDecision, ProfileService
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.store import MemoryStore, WriteCommand

@dataclass(frozen=True)
class CandidateOutcome:
    """What happened to one candidate, all the way down or as far as it got."""

    candidate_id: str
    admission: AdmissionResult
    decision: ProfileDecision | None = None
    receipt: WriteReceipt | None = None
    replayed: bool = False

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
                           if outcome.committed and outcome.receipt is not None
                           and not outcome.replayed)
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


#: Reconciler outcomes that lose information and so are worth a row. NO_OP is not
#: among them: a restatement of a value already stored loses nothing, and auditing it
#: would turn the refusal table into a second ledger of every turn.
def _operation_id(source: TurnSource, candidate: MemoryCandidate) -> str:
    """The durable name of one write, derived from the candidate rather than its slot.

    This used to be the candidate's position in the turn's list. Position is not an
    identity: re-running a turn whose entities came back in a different order pointed an
    operation id at a different payload, which the ledger refuses as an
    ``IdempotencyConflict`` -- so a legitimate retry failed rather than replayed. The
    candidate id is content-addressed, so the same proposal keeps the same operation
    however the turn was ordered.
    """
    return f"{source.business_session_ref}|{source.source_turn_ref}|{candidate.candidate_id}"


_AUDITED_REFUSALS = frozenset({WriteOp.DEFER, WriteOp.REJECT})


def _refusal_audit_id(candidate: MemoryCandidate, reason: str) -> str:
    """Stable per candidate and reason, so a customer who repeats themselves across
    calls stays one open question rather than a row per attempt."""
    import hashlib

    material = f"{candidate.candidate_id}|{reason}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


class WriteEngine:
    """Runs L1..L5 for a turn's candidates."""

    def __init__(self, store: MemoryStore, clock: BusinessClock, *,
                 semantic_queue: SyncOutbox | None = None) -> None:
        self._store = store
        self._clock = clock
        # Optional: SQL-only deployments still commit the turn atomically.
        self._queue = semantic_queue
        self.admission = AdmissionGuard(store, clock)
        self.profile = ProfileService(store, clock)
        self.episodes = EpisodeService(store, clock)

    def write_turn(self, *, candidates: Iterable[MemoryCandidate],
                   subject: SessionSubject, source: TurnSource,
                   episode: Episode | None = None) -> TurnWriteResult:
        candidates = tuple(candidates)
        if (subject.is_resolved and episode is not None
                and episode.customer_ref != subject.customer_ref):
            raise ValueError('Episode and verified subject must belong to the same customer')
        transaction = getattr(self._store, 'transaction', None)
        if transaction is None:
            raise ValueError('WriteEngine requires a transactional store')
        if self._queue is not None:
            self._queue.require_connection(self._store.connection)
        with ExitStack() as stack:
            stack.enter_context(transaction())
            fingerprints = {}
            from ecommerce_callcenter_agent.memory.sqlite_store import payload_fingerprint
            for candidate in candidates:
                operation_id = _operation_id(source, candidate)
                fingerprint = payload_fingerprint({
                    'candidate': candidate.model_dump(
                        mode='json', exclude={'times': {'recorded_at'}}),
                    'customer_ref': subject.customer_ref,
                    'session': source.business_session_ref,
                    'turn': source.source_turn_ref,
                    'call_date': source.call_date,
                    'btc_call_ref': source.btc_call_ref,
                    'btc_turn_ordinal': source.btc_turn_ordinal,
                    'episode_id': episode.episode_id if episode else None,
                    'confirmed_slots': sorted(subject.confirmed_slots),
                })
                fingerprints[operation_id] = fingerprint
                stack.enter_context(self._store.operation_payload(operation_id, fingerprint))
            result = self._write_turn(candidates=candidates, subject=subject,
                                      source=source, episode=episode,
                                      fingerprints=fingerprints)
        return result

    def _write_turn(self, *, candidates: tuple[MemoryCandidate, ...],
                    subject: SessionSubject, source: TurnSource, episode: Episode | None,
                    fingerprints: dict[str, str]) -> TurnWriteResult:
        """Admit, decide and persist every candidate this turn produced."""
        outcomes: list[CandidateOutcome] = []
        events: list[AppendResult] = []
        queued: list[str] = []
        for candidate in candidates:
            operation_id = _operation_id(source, candidate)
            prior = None
            # Identity is checked before reading any private receipt. Check the key before
            # admission so even an invalid replacement payload cannot reuse a committed ID.
            if subject.is_resolved and operation_id in fingerprints:
                prior = self._store.reconcile_operation(operation_id, fingerprints[operation_id])
            admitted = self.admission.admit(candidate, subject)
            if admitted.decision is not AdmissionDecision.ACCEPT:
                outcomes.append(CandidateOutcome(candidate.candidate_id, admitted))
                continue
            if prior is not None:
                outcomes.append(CandidateOutcome(candidate.candidate_id, admitted,
                                                 receipt=prior, replayed=True))
                continue
            # The receipt of the write just made, or None when nothing was written.
            # It is what the outbox key is derived from, so it is tracked per branch
            # rather than guessed afterwards from the outcome list.
            receipt = None
            if candidate.target == "profile_fact":
                outcome = self._write_fact(candidate, admitted, source, operation_id)
                outcomes.append(outcome)
                receipt = outcome.receipt if outcome.committed else None
            elif candidate.target == "episode_event":
                outcomes.append(CandidateOutcome(candidate.candidate_id, admitted))
                appended = self._append_event(candidate, episode, operation_id)
                events.append(appended)
                receipt = appended.receipt if appended.appended else None
            elif candidate.target == "quote":
                outcomes.append(self._write_quote(candidate, admitted, episode, source,
                                                  operation_id))
                # A price is a lookup, never a semantic memory, so it is written to SQL
                # and deliberately not queued.
            else:
                outcomes.append(CandidateOutcome(
                    candidate.candidate_id,
                    admitted.model_copy(update={"reason_code": "target_not_supported"})))
            # Both writes are provisional until the outer write_turn COMMIT succeeds.
            if receipt is not None:
                queued.extend(self._enqueue_semantic(
                    candidate, receipt, admitted, source, episode))
            receipts = [outcome.receipt for outcome in outcomes if outcome.receipt]
            receipts.extend(event.receipt for event in events if event.receipt)
            if any(r.commit_status is not CommitStatus.COMMITTED for r in receipts):
                raise RuntimeError('Domain write failed; rolling back turn')
        return TurnWriteResult(tuple(outcomes), tuple(events), tuple(queued))

    def _enqueue_semantic(self, candidate: MemoryCandidate, receipt: WriteReceipt,
                          admitted: AdmissionResult, source: TurnSource,
                          episode: Episode | None) -> list[str]:
        """Enqueue in the domain transaction; failures must roll back the whole turn.

        The receipt, not the candidate, supplies the outbox key's source event and
        version. A job keyed from a proposal would describe a write that may not have
        happened and could not be compared against SQL later.
        """
        if self._queue is None or not admitted.customer_ref:
            return []
        job = enqueue_committed(
            self._queue, candidate=candidate, receipt=receipt,
            customer_ref=admitted.customer_ref,
            episode_id=episode.episode_id if episode else None,
            btc_call_ref=source.btc_call_ref,
            session_ref=source.business_session_ref,
            tx=self._store.connection)
        return [job] if job else []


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
            btc_call_ref=source.btc_call_ref,
            # What the same turn rejected. Lets the reconciler tell a change of mind
            # from a passing mention, which is the difference between a stated value
            # that may overwrite a confirmed one and a stated value that may not.
            retracts=tuple((candidate.payload or {}).get("retracts") or ()))
        # A reconciler refusal is as much a "this did not become a fact" as an
        # admission one, and admission_audit is where that is recorded. Without this
        # the only trace was a per-session pending_items entry, so once the call ended
        # a dropped value and a value never heard were indistinguishable -- which is
        # how a missing supersede sent an investigation to perception first.
        if decision.op in _AUDITED_REFUSALS:
            self._audit_refusal(candidate, decision)
        return CandidateOutcome(candidate.candidate_id, admitted, decision,
                                self.profile.apply(decision))

    def _audit_refusal(self, candidate: MemoryCandidate,
                       decision: ProfileDecision) -> None:
        """Record that this candidate was not written, and why. Never the value.

        Same rule as an admission refusal: the reason is auditable, the content that
        caused it is not, because this table is read by people diagnosing runs.
        """
        self._store.record_admission(
            _refusal_audit_id(candidate, decision.reason_code or str(decision.op)),
            candidate.candidate_id, str(decision.op), decision.reason_code,
            business_session_ref=candidate.provenance.source_session_ref,
            source_turn_ref=candidate.provenance.source_turn_ref,
            canonical_key=candidate.canonical_key)

    def _write_quote(self, candidate: MemoryCandidate, admitted: AdmissionResult,
                     episode: Episode | None, source: TurnSource,
                     operation_id: str) -> CandidateOutcome:
        """Persist a price the customer was actually told."""
        if episode is None:
            return CandidateOutcome(candidate.candidate_id, admitted.model_copy(
                update={"reason_code": "no_open_episode"}))
        payload = candidate.payload
        # The turn the price was told in, not the turn the write happens in: quotes held
        # back until the caller was identified are written together later, and two equal
        # quotes from two earlier turns must not collide on one id and roll the turn back.
        told_in = (payload.get("delivery_evidence") or {}).get("turn_ref") \
            or source.source_turn_ref
        try:
            quote = QuoteHistory(
                quote_id=f"q-{source.business_session_ref}-{told_in}"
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
