"""Contract tests for the memory domain records.

These assert the invariants the design review found were easy to lose, so each test names the
defect it guards rather than describing the code.
"""
import unittest
from datetime import date, datetime

from pydantic import ValidationError

from ecommerce_callcenter_agent.memory.models import (
    AdmissionDecision, AdmissionResult, BusinessTime, CommitStatus, ConfirmationStatus,
    Episode, EpisodeEvent, EventKind, LifecycleStatus, MemoryCandidate, PrivacyClass,
    ProfileFact, Provenance, QuoteHistory, RetentionPolicy, SourceKind, SummaryState,
    ToolOutcome, WriteOp, WriteReceipt,
)

CALL_DATE = date(2026, 10, 15)


def times(**overrides) -> BusinessTime:
    payload = dict(occurred_at=CALL_DATE, observed_at=CALL_DATE, effective_at=CALL_DATE)
    return BusinessTime(**(payload | overrides))


def speech(**overrides) -> Provenance:
    payload = dict(source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref="S001-1",
                   source_turn_ref="S001-1/T2", source_text="phòng chị 22m2")
    return Provenance(**(payload | overrides))


def fact(**overrides) -> ProfileFact:
    payload = dict(
        fact_id="f-1", customer_ref="C001", canonical_key="trait.room_area_m2",
        btc_export_key="room_area_m2", value=22, value_type="integer",
        confirmation_status=ConfirmationStatus.CONFIRMED,
        lifecycle_status=LifecycleStatus.ACTIVE, provenance=speech(), times=times(),
        valid_until=date(2027, 10, 15), revision=1, privacy_class=PrivacyClass.STORABLE,
        retention_policy=RetentionPolicy.TTL, write_key="wk-1", registry_version=1)
    return ProfileFact(**(payload | overrides))


class ProvenanceTests(unittest.TestCase):
    def test_crm_history_has_a_session_but_no_turn(self):
        """CRM sessions[] carry no turn; demanding one would force a fabricated value."""
        record = Provenance(source_kind=SourceKind.CRM_HISTORICAL,
                            source_session_ref="S-OLD-1")
        self.assertIsNone(record.source_turn_ref)

    def test_crm_history_may_not_claim_a_turn(self):
        with self.assertRaises(ValidationError):
            Provenance(source_kind=SourceKind.CRM_HISTORICAL,
                       source_session_ref="S-OLD-1", source_turn_ref="S-OLD-1/T1")

    def test_speech_requires_a_turn(self):
        with self.assertRaises(ValidationError):
            Provenance(source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref="S1")

    def test_tool_result_names_its_call(self):
        with self.assertRaises(ValidationError):
            Provenance(source_kind=SourceKind.TOOL_RESULT, source_session_ref="S1",
                       source_turn_ref="S1/T1")

    def test_speech_cannot_carry_a_tool_outcome(self):
        with self.assertRaises(ValidationError):
            speech(tool_outcome=ToolOutcome.COMMITTED)

    def test_only_a_committed_tool_counts_as_committed(self):
        committed = Provenance(source_kind=SourceKind.TOOL_RESULT, source_session_ref="S1",
                               source_turn_ref="S1/T1", tool_call_ref="call-1",
                               tool_outcome=ToolOutcome.COMMITTED)
        unknown = committed.model_copy(update={"tool_outcome": ToolOutcome.UNKNOWN})
        self.assertTrue(committed.is_tool_committed)
        self.assertFalse(unknown.is_tool_committed)
        self.assertFalse(speech().is_tool_committed)


class ProfileFactTests(unittest.TestCase):
    def test_two_state_axes_are_independent(self):
        """A confirmed fact can be stale; collapsing the axes would lose one of the two."""
        stale = fact(lifecycle_status=LifecycleStatus.STALE)
        self.assertIs(stale.confirmation_status, ConfirmationStatus.CONFIRMED)
        self.assertIs(stale.lifecycle_status, LifecycleStatus.STALE)

    def test_an_inferred_value_is_never_a_stored_fact(self):
        with self.assertRaises(ValidationError):
            fact(confirmation_status=ConfirmationStatus.INFERRED)

    def test_forbidden_data_cannot_become_a_fact(self):
        with self.assertRaises(ValidationError):
            fact(privacy_class=PrivacyClass.FORBIDDEN)

    def test_freshness_is_a_question_not_a_filter(self):
        """Nothing drops the row; the caller asks and then labels it."""
        subject = fact(valid_until=date(2026, 10, 16))
        self.assertTrue(subject.is_fresh_at(date(2026, 10, 15)))
        self.assertFalse(subject.is_fresh_at(date(2026, 10, 16)))
        self.assertFalse(subject.is_fresh_at(date(2026, 10, 17)))

    def test_a_blocker_resolved_early_stops_being_fresh_before_its_ttl(self):
        """§6.2 reads "đến khi được giải quyết HOẶC 30 ngày"; resolution wins."""
        blocker = fact(canonical_key="journey.blocker", btc_export_key="blocker",
                       value={"kind": "needs_spouse_approval"}, value_type="object",
                       valid_until=date(2026, 11, 14), resolved_at=date(2026, 10, 18),
                       resolution_event_ref="e-9")
        self.assertTrue(blocker.is_fresh_at(date(2026, 10, 17)))
        self.assertFalse(blocker.is_fresh_at(date(2026, 10, 18)))

    def test_a_resolution_event_needs_its_date(self):
        with self.assertRaises(ValidationError):
            fact(resolution_event_ref="e-9")

    def test_a_disputed_fact_is_retrieved_but_is_not_a_current_value(self):
        """The customer denied it without replacing it: neither usable nor hidden."""
        disputed = fact(confirmation_status=ConfirmationStatus.DISPUTED)
        self.assertFalse(disputed.is_usable_as_current)
        self.assertTrue(fact().is_usable_as_current)
        self.assertFalse(fact(lifecycle_status=LifecycleStatus.SUPERSEDED).is_usable_as_current)

    def test_json_round_trip_survives_strict_validation(self):
        subject = fact()
        self.assertEqual(ProfileFact.model_validate(subject.model_dump(mode="json")), subject)

    def test_a_quoted_price_arriving_as_text_is_refused(self):
        """4890000 and "4890000" score differently against ground truth."""
        with self.assertRaises(ValidationError):
            QuoteHistory(quote_id="q", customer_ref="C001", episode_id="ep-1", sku="SKU-AP-X",
                         price_quoted_vnd="4890000", quoted_on=CALL_DATE,
                         source_tool_trace={}, delivery_evidence={"turn_ref": "t",
                                                                  "source_text": "x"})


class QuoteTests(unittest.TestCase):
    def test_a_tool_lookup_alone_is_not_a_quote(self):
        """BTC grades price_quoted_vnd: the price the customer heard."""
        with self.assertRaises(ValidationError):
            QuoteHistory(quote_id="q", customer_ref="C001", episode_id="ep-1",
                         sku="SKU-AP-X", price_quoted_vnd=4890000, quoted_on=CALL_DATE,
                         source_tool_trace={"name": "pricing.get_quote"},
                         delivery_evidence={})

    def test_a_communicated_quote_records_how_we_know(self):
        quote = QuoteHistory(
            quote_id="q", customer_ref="C001", episode_id="ep-1", sku="SKU-AP-X",
            price_quoted_vnd=4890000, quoted_on=CALL_DATE,
            source_tool_trace={"name": "pricing.get_quote", "on": "2026-10-15"},
            delivery_evidence={"turn_ref": "S001-1/T4",
                               "source_text": "em báo giá 4.890.000đ"})
        self.assertEqual(quote.price_quoted_vnd, 4890000)


class EpisodeTests(unittest.TestCase):
    def episode(self, **overrides) -> Episode:
        payload = dict(episode_id="ep-1", customer_ref="C001",
                       business_session_ref="S001-1", channel="hotline",
                       call_date=CALL_DATE, status="open", summary_state=SummaryState.NONE,
                       opened_at=datetime(2026, 10, 15, 9, 0))
        return Episode(**(payload | overrides))

    def test_an_open_episode_is_not_closed(self):
        with self.assertRaises(ValidationError):
            self.episode(close_mode="timeout")

    def test_a_closed_episode_says_when_and_how(self):
        with self.assertRaises(ValidationError):
            self.episode(status="closed")

    def test_a_summary_must_be_reusable_in_a_handoff_brief(self):
        """HandoffBrief.conversation_summary is bounded at 20..800 characters."""
        with self.assertRaises(ValidationError):
            self.episode(summary_state=SummaryState.FINAL, summary_text="quá ngắn",
                         status="closed", close_mode="explicit",
                         closed_at=datetime(2026, 10, 15, 9, 30))

    def test_summary_state_and_text_agree(self):
        with self.assertRaises(ValidationError):
            self.episode(summary_state=SummaryState.PROVISIONAL)

    def test_an_unassigned_episode_is_allowed_while_identity_is_unresolved(self):
        """Ambiguous identity must not attach the session to a guessed customer."""
        orphan = self.episode(customer_ref=None)
        self.assertIsNone(orphan.customer_ref)


class EventTests(unittest.TestCase):
    def event(self, **overrides) -> EpisodeEvent:
        payload = dict(event_id="e-1", episode_id="ep-1", customer_ref="C001", seq=1,
                       kind=EventKind.COMMITMENT, actor_kind="customer", payload={},
                       provenance=speech(), times=times(), dedup_key="dk-1")
        return EpisodeEvent(**(payload | overrides))

    def test_tool_confirmed_requires_a_tool_that_actually_committed(self):
        with self.assertRaises(ValidationError):
            self.event(kind=EventKind.TOOL_CONFIRMED, actor_kind="tool")

    def test_tool_unknown_requires_an_unknown_outcome(self):
        """A timeout proves nothing; it must not be recorded as a confirmed outcome."""
        unknown = Provenance(source_kind=SourceKind.TOOL_RESULT, source_session_ref="S001-1",
                             source_turn_ref="S001-1/T3", tool_call_ref="call-9",
                             tool_outcome=ToolOutcome.UNKNOWN)
        self.event(kind=EventKind.TOOL_UNKNOWN, actor_kind="tool", provenance=unknown)
        with self.assertRaises(ValidationError):
            self.event(kind=EventKind.TOOL_UNKNOWN, actor_kind="tool",
                       provenance=unknown.model_copy(
                           update={"tool_outcome": ToolOutcome.COMMITTED}))


class CandidateTests(unittest.TestCase):
    def candidate(self, **overrides) -> MemoryCandidate:
        payload = dict(candidate_id="cand-1", target="profile_fact",
                       canonical_key="trait.room_area_m2", value=22,
                       proposed_confirmation=ConfirmationStatus.STATED,
                       provenance=speech(), times=times(), actor_kind="customer")
        return MemoryCandidate(**(payload | overrides))

    def test_a_candidate_cannot_name_its_own_subject(self):
        """An extractor reading customer text must not be able to address any customer."""
        with self.assertRaises(ValidationError):
            self.candidate(customer_ref="C999")

    def test_a_candidate_cannot_mint_a_write_key(self):
        with self.assertRaises(ValidationError):
            self.candidate(write_key="wk-forged")

    def test_a_candidate_cannot_propose_itself_as_confirmed(self):
        with self.assertRaises(ValidationError):
            self.candidate(proposed_confirmation=ConfirmationStatus.CONFIRMED)

    def test_the_agents_own_words_do_not_establish_a_customer_fact(self):
        agent = Provenance(source_kind=SourceKind.AGENT_CLAIM, source_session_ref="S001-1",
                           source_turn_ref="S001-1/T3")
        with self.assertRaises(ValidationError):
            self.candidate(provenance=agent)

    def test_json_round_trip(self):
        subject = self.candidate()
        self.assertEqual(MemoryCandidate.model_validate(subject.model_dump(mode="json")),
                         subject)


class AdmissionResultTests(unittest.TestCase):
    def test_acceptance_carries_subject_key_and_confirmation(self):
        with self.assertRaises(ValidationError):
            AdmissionResult(candidate_id="cand-1", decision=AdmissionDecision.ACCEPT)

    def test_a_refusal_must_say_why(self):
        with self.assertRaises(ValidationError):
            AdmissionResult(candidate_id="cand-1", decision=AdmissionDecision.REJECT)

    def test_a_refusal_is_not_attributed_to_a_customer(self):
        """Rejection often precedes identification; there is no per-customer row to write."""
        with self.assertRaises(ValidationError):
            AdmissionResult(candidate_id="cand-1", decision=AdmissionDecision.DEFER,
                            reason_code="identity_not_resolved", customer_ref="C001")

    def test_a_deferred_candidate_records_the_reason_only(self):
        result = AdmissionResult(candidate_id="cand-1", decision=AdmissionDecision.DEFER,
                                 reason_code="identity_not_resolved")
        self.assertIsNone(result.customer_ref)
        self.assertIsNone(result.write_key)


class WriteOpProjectionTests(unittest.TestCase):
    def test_promotion_projects_to_set_not_supersede(self):
        """Nothing was replaced, so memory_expectation.superseded must not see it."""
        self.assertEqual(WriteOp.PROMOTE.btc_trace_op(), "set")
        self.assertEqual(WriteOp.CREATE.btc_trace_op(), "set")
        self.assertEqual(WriteOp.SUPERSEDE.btc_trace_op(), "supersede")
        self.assertEqual(WriteOp.DELETE.btc_trace_op(), "delete")

    def test_decisions_not_to_write_produce_no_trace_entry(self):
        for op in (WriteOp.NO_OP, WriteOp.DEFER, WriteOp.REJECT):
            with self.subTest(op=op):
                self.assertIsNone(op.btc_trace_op())

    def test_only_a_committed_write_emits_a_trace_entry(self):
        committed = WriteReceipt(operation_id="op-1", write_key="wk-1", customer_ref="C001",
                                 op=WriteOp.CREATE, commit_status=CommitStatus.COMMITTED,
                                 record_id="f-1", revision=1)
        self.assertTrue(committed.emits_trace_entry)
        for status in (CommitStatus.CONFLICT, CommitStatus.REJECTED, CommitStatus.DEFERRED,
                       CommitStatus.FAILED, CommitStatus.UNKNOWN):
            with self.subTest(status=status):
                receipt = WriteReceipt(operation_id="op-1", write_key="wk-1",
                                       customer_ref="C001", op=WriteOp.CREATE,
                                       commit_status=status, reason_code="r")
                self.assertFalse(receipt.emits_trace_entry)

    def test_a_no_op_cannot_report_a_commit(self):
        with self.assertRaises(ValidationError):
            WriteReceipt(operation_id="op-1", write_key="wk-1", customer_ref="C001",
                         op=WriteOp.NO_OP, commit_status=CommitStatus.COMMITTED,
                         record_id="f-1", revision=1)

    def test_a_committed_supersede_names_what_it_replaced(self):
        with self.assertRaises(ValidationError):
            WriteReceipt(operation_id="op-1", write_key="wk-1", customer_ref="C001",
                         op=WriteOp.SUPERSEDE, commit_status=CommitStatus.COMMITTED,
                         record_id="f-2", revision=2)


if __name__ == "__main__":
    unittest.main()
