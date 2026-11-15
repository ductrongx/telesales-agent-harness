"""A candidate the reconciler refuses to write must leave a durable record.

Admission refusals are audited; reconciler decisions were not. So when a stated
change of mind met a stored confirmed value, ``decide`` returned
``conflict_with_confirmed``, the engine wrote nothing, and the only trace was a
``pending_items`` entry in graph state -- which is per-session and gone once the
call ends.

The consequence was not a lost row but a lost diagnosis. EXT-SUPERSEDE-01 came back
with one revision of ``need.color`` instead of three, and the stores held no reason
for the two that were missing. The deferral and a value that was never heard look
identical from the outside, and the investigation went to perception first because
of it.

``admission_audit`` already means "this candidate did not become a fact, and why",
so a reconciler deferral belongs in it. The engine does not get a second table.

The question text is the other half. ``_patch_from`` put ``reason_code`` straight
into ``pending_items[].question``, so the agent was handed ``conflict_with_confirmed``
to ask the customer. The deferral exists so the agent can re-ask and let the answer
confirm the new value; a machine string cannot do that, which is why a change of
mind stayed deferred across three calls instead of being resolved in one.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind, WriteOp,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CUSTOMER = "C012"


class DeferralRecordTests(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()

    def _candidate(self, value, turn):
        day = date(2026, 10, 1)
        return MemoryCandidate(
            candidate_id=f"cand-{turn}", target="profile_fact",
            canonical_key="need.color", value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=Provenance(
                source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref=f"s-{turn}",
                source_turn_ref=turn, source_text=f"màu {value}"),
            times=BusinessTime(occurred_at=day, observed_at=day, effective_at=day,
                               recorded_at=day),
            actor_kind="customer")

    def _write(self, value, turn, *, confirmed=(), day=1):
        call_date = date(2026, 10, day)
        engine = WriteEngine(self.store, BusinessClock(call_date))
        episode, _ = engine.episodes.open(
            episode_id=f"ep-{turn}", customer_ref=CUSTOMER,
            business_session_ref=f"s-{turn}", channel="hotline",
            operation_id=f"open-{turn}")
        return engine.write_turn(
            candidates=[self._candidate(value, turn)],
            subject=SessionSubject(status="resolved", customer_ref=CUSTOMER,
                                   confirmed_slots=frozenset(confirmed)),
            source=TurnSource(business_session_ref=f"s-{turn}", source_turn_ref=turn,
                              call_date=call_date, btc_call_ref="call"),
            episode=episode)

    def _audit(self):
        return [dict(row) for row in self.store.connection.execute(
            "SELECT candidate_id, canonical_key, decision, reason_code FROM admission_audit")]

    def test_a_conflicting_change_of_mind_is_audited_instead_of_vanishing(self):
        """The regression: before the fix this table was empty."""
        self._write("đen", "t1", confirmed={"need.color"})

        result = self._write("trắng", "t2", day=4)

        self.assertEqual(result.outcomes[0].decision.op, WriteOp.DEFER)
        audit = self._audit()
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["canonical_key"], "need.color")
        self.assertEqual(audit[0]["reason_code"], "conflict_with_confirmed")
        self.assertIn("defer", audit[0]["decision"])

    def test_the_audit_never_carries_the_value_that_caused_it(self):
        """Same rule as an admission refusal: the reason is recorded, not the content."""
        self._write("đen", "t1", confirmed={"need.color"})

        self._write("trắng", "t2", day=4)

        self.assertNotIn("trắng", str(self._audit()))

    def test_a_write_that_succeeds_is_not_audited(self):
        """The table stays a record of refusals, not a second ledger."""
        self._write("đen", "t1", confirmed={"need.color"})

        self.assertEqual(self._audit(), [])

    def test_a_restatement_of_a_known_value_is_not_audited(self):
        """A no-op loses nothing, so it is not a refusal worth a row."""
        self._write("đen", "t1", confirmed={"need.color"})

        result = self._write("đen", "t2", day=4)

        self.assertEqual(result.outcomes[0].decision.op, WriteOp.NO_OP)
        self.assertEqual(self._audit(), [])

    def test_repeating_the_same_deferral_does_not_grow_the_table(self):
        """A customer who repeats themselves across calls is one open question."""
        self._write("đen", "t1", confirmed={"need.color"})

        self._write("trắng", "t2", day=4)
        self._write("trắng", "t2", day=4)

        self.assertEqual(len(self._audit()), 1)


class ExplicitChangeOfMindTests(DeferralRecordTests):
    """A confirmed value may be replaced when the customer names and refuses it.

    The guard against a stated value overwriting a confirmed one is right for a passing
    mention. It is wrong for "khong lay mau den nua, cho anh mau trang": the customer
    named the stored value and rejected it, which is not passing. Without this the turn
    deferred, so the change of mind never landed and the old colour stayed current
    through every later call -- which is what EXT-SUPERSEDE-01 recorded.
    """

    def _write_with_retraction(self, value, turn, retracts, day):
        call_date = date(2026, 10, day)
        candidate = self._candidate(value, turn).model_copy(
            update={"payload": {"retracts": list(retracts)}})
        engine = WriteEngine(self.store, BusinessClock(call_date))
        episode, _ = engine.episodes.open(
            episode_id=f"ep-{turn}", customer_ref=CUSTOMER,
            business_session_ref=f"s-{turn}", channel="hotline",
            operation_id=f"open-{turn}")
        return engine.write_turn(
            candidates=[candidate],
            subject=SessionSubject(status="resolved", customer_ref=CUSTOMER),
            source=TurnSource(business_session_ref=f"s-{turn}", source_turn_ref=turn,
                              call_date=call_date, btc_call_ref="call"),
            episode=episode)

    def test_refusing_the_confirmed_value_lets_the_new_one_supersede(self):
        """The regression: this deferred with conflict_with_confirmed."""
        self._write("đen", "t1", confirmed={"need.color"})

        result = self._write_with_retraction("trắng", "t2", ["đen"], day=4)

        self.assertEqual(result.outcomes[0].decision.op, WriteOp.SUPERSEDE)
        self.assertTrue(result.outcomes[0].committed)

    def test_the_refusal_must_name_the_stored_value(self):
        """Refusing some other colour says nothing about the one on file."""
        self._write("đen", "t1", confirmed={"need.color"})

        result = self._write_with_retraction("trắng", "t2", ["xám"], day=4)

        self.assertEqual(result.outcomes[0].decision.op, WriteOp.DEFER)

    def test_case_does_not_defeat_the_match(self):
        self._write("đen", "t1", confirmed={"need.color"})

        result = self._write_with_retraction("trắng", "t2", ["ĐEN"], day=4)

        self.assertEqual(result.outcomes[0].decision.op, WriteOp.SUPERSEDE)

    def test_without_any_retraction_the_guard_still_holds(self):
        """A passing mention must not rewrite a settled choice."""
        self._write("đen", "t1", confirmed={"need.color"})

        result = self._write("trắng", "t2", day=4)

        self.assertEqual(result.outcomes[0].decision.op, WriteOp.DEFER)


class DeferredQuestionTests(unittest.TestCase):
    """What the agent is told to ask, which is how a deferral gets resolved."""

    def test_a_reason_code_is_turned_into_something_a_customer_can_answer(self):
        from ecommerce_callcenter_agent.agent.memory import _question_for

        question = _question_for("conflict_with_confirmed")

        self.assertNotIn("conflict_with_confirmed", question)
        self.assertTrue(question.endswith("?"))

    def test_an_unknown_reason_still_yields_a_usable_question(self):
        from ecommerce_callcenter_agent.agent.memory import _question_for

        question = _question_for("something_new_and_unmapped")

        self.assertNotIn("something_new_and_unmapped", question)
        self.assertTrue(question.strip())


if __name__ == "__main__":
    unittest.main()
