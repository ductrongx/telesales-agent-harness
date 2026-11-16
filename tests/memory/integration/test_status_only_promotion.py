"""Promoting a value's confirmation must not create a second memory.

Asked as its own test at the review's insistence, and the reason is precise: in the
three-colour scenario every revision changed the value, so that run could never have
caught this. A promotion is the other kind of revision -- the value stays, only its
confirmation status moves from stated to confirmed -- and it is the one where a system
keyed on content rather than on subject would quietly add a row.

``semantic_key`` excludes the value for exactly this reason, so the subject's identity
does not move when the value does, nor when only its status does. What this test pins
down is the consequence: one logical fact, one physical memory, whatever the write was.

The gateway records calls instead of reaching a service. The question here is which
operations the sync chose -- add versus update, and how many -- which is a property of
this code, not of Mem0. The live run proves Mem0 honours an update; this proves we ask
for one.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.batch_worker import BatchWorker
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind, WriteOp,
)
from ecommerce_callcenter_agent.memory.identity import candidate_identity
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_s4_three_session_supersede import RecordingGateway

CUSTOMER = "C012"
GREY = "xám"


class StatusOnlyPromotionTests(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.queue = SyncOutbox(self.store.connection)
        self.gateway = RecordingGateway()

    def _candidate(self, turn, session):
        day = date(2026, 10, 1)
        return MemoryCandidate(
            candidate_id=candidate_identity(
                session_ref=session, turn_ref=turn, target="profile_fact",
                canonical_key="need.color", value=GREY),
            target="profile_fact", canonical_key="need.color", value=GREY,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=Provenance(
                source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref=session,
                source_turn_ref=turn, source_text=f"màu {GREY}"),
            times=BusinessTime(occurred_at=day, observed_at=day, effective_at=day,
                               recorded_at=day),
            actor_kind="customer")

    def _write(self, turn, *, confirmed=(), day=1):
        session = f"s-{turn}"
        call_date = date(2026, 10, day)
        engine = WriteEngine(self.store, BusinessClock(call_date),
                             semantic_queue=self.queue)
        episode, _ = engine.episodes.open(
            episode_id=f"ep-{turn}", customer_ref=CUSTOMER,
            business_session_ref=session, channel="hotline",
            operation_id=f"open-{turn}")
        result = engine.write_turn(
            candidates=[self._candidate(turn, session)],
            subject=SessionSubject(status="resolved", customer_ref=CUSTOMER,
                                   confirmed_slots=frozenset(confirmed)),
            source=TurnSource(business_session_ref=session, source_turn_ref=turn,
                              call_date=call_date, btc_call_ref="call"),
            episode=episode)
        BatchWorker(self.queue, self.gateway).drain()
        return result

    def _refs(self):
        return [dict(row) for row in self.store.connection.execute(
            "SELECT semantic_key, mem0_id, source_version FROM mem0_sync_ref")]

    def test_a_promotion_is_a_promotion_and_not_a_new_value(self):
        self._write("t1")

        promoted = self._write("t2", confirmed={"need.color"}, day=2)

        self.assertEqual(promoted.outcomes[0].decision.op, WriteOp.PROMOTE)

    def test_the_promotion_keeps_one_semantic_subject(self):
        """The value did not move, and neither may the subject's identity."""
        self._write("t1")
        before = self._refs()

        self._write("t2", confirmed={"need.color"}, day=2)

        after = self._refs()
        self.assertEqual(len(after), 1)
        self.assertEqual(after[0]["semantic_key"], before[0]["semantic_key"])

    def test_the_promotion_reuses_the_same_memory_id(self):
        self._write("t1")
        before = self._refs()[0]["mem0_id"]

        self._write("t2", confirmed={"need.color"}, day=2)

        self.assertEqual(self._refs()[0]["mem0_id"], before)
        self.assertIsNotNone(before)

    def test_no_second_physical_memory_is_created(self):
        """The regression this test exists for: one logical fact, one memory."""
        self._write("t1")

        self._write("t2", confirmed={"need.color"}, day=2)

        self.assertEqual(len(self.gateway.memories), 1)

    def test_a_promotion_sends_nothing_at_all(self):
        """Stronger than "no new memory": no call, because nothing changed.

        The semantic text is built from the value, and a promotion leaves the value
        alone, so there is nothing to say to Mem0. Writing an identical text back would
        cost an embedding and advance a version to record that nothing happened.
        """
        self._write("t1")
        adds, updates = len(self.gateway.adds), len(self.gateway.updates)

        self._write("t2", confirmed={"need.color"}, day=2)

        self.assertEqual(len(self.gateway.adds), adds)
        self.assertEqual(len(self.gateway.updates), updates)

    def test_the_promotion_queues_no_job(self):
        """It is skipped at capture, not synced and then discarded."""
        self._write("t1")

        self._write("t2", confirmed={"need.color"}, day=2)

        self.assertEqual(self.queue.counts(), {"done": 1})

    def test_the_semantic_version_stays_at_the_last_content_change(self):
        """So it tracks the content, not the SQL row.

        This leaves the semantic version behind the SQL revision -- 1 against 2 -- and
        that is the intended reading: the number guards against a stale write
        overwriting a newer one, so what it has to be is monotonic in content changes,
        not equal to a revision counter that also advances on status.
        """
        self._write("t1")

        self._write("t2", confirmed={"need.color"}, day=2)

        self.assertEqual(self._refs()[0]["source_version"], 1)

    def test_a_later_value_change_still_wins_over_the_skipped_promotion(self):
        """The property the version is actually for, checked across the gap.

        A promotion that advanced nothing must not leave the next real change unable to
        land: SQL is at revision 3 by then while Mem0 holds 1, and the compare-and-set
        has to accept it.
        """
        self._write("t1")
        self._write("t2", confirmed={"need.color"}, day=2)
        memory_id = self._refs()[0]["mem0_id"]

        white = self._candidate("t3", "s-t3").model_copy(
            update={"value": "trắng", "payload": {"retracts": [GREY]}})
        engine = WriteEngine(self.store, BusinessClock(date(2026, 10, 3)),
                             semantic_queue=self.queue)
        episode, _ = engine.episodes.open(
            episode_id="ep-t3", customer_ref=CUSTOMER, business_session_ref="s-t3",
            channel="hotline", operation_id="open-t3")
        engine.write_turn(
            candidates=[white],
            subject=SessionSubject(status="resolved", customer_ref=CUSTOMER),
            source=TurnSource(business_session_ref="s-t3", source_turn_ref="t3",
                              call_date=date(2026, 10, 3), btc_call_ref="call"),
            episode=episode)
        BatchWorker(self.queue, self.gateway).drain()

        refs = self._refs()
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["mem0_id"], memory_id)
        self.assertEqual(refs[0]["source_version"], 3)
        self.assertEqual(len(self.gateway.memories), 1)


if __name__ == "__main__":
    unittest.main()
