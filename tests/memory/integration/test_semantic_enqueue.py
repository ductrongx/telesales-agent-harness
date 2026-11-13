"""Event Capture's split: what goes to SQLite, and what is also offered to Mem0.

One rule decides every test here -- Mem0 may hold a paraphrase of a committed business
record and nothing else. Not a refused candidate, not a deferred one, not a write that
conflicted. The admission guard already decides what the system may believe; this checks
that the semantic queue cannot route around it.

The last test is the one that protects the score: a queued observation is not a write, and
BTC ``memory_writes`` must never be built from one.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, EventKind, MemoryCandidate, Provenance, SourceKind,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CALL_DATE = date(2026, 3, 2)
CUSTOMER = "cust-1"
SESSION = "sess-1"


def times():
    return BusinessTime(occurred_at=CALL_DATE, observed_at=CALL_DATE,
                        effective_at=CALL_DATE, recorded_at=CALL_DATE)


def speech(turn="t1", text="Phòng em 25 mét vuông."):
    return Provenance(source_kind=SourceKind.CUSTOMER_UTTERANCE,
                      source_session_ref=SESSION, source_turn_ref=turn,
                      source_text=text)


class EnqueueTestCase(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.queue = SyncOutbox(self.store.connection)
        self.engine = WriteEngine(self.store, BusinessClock(CALL_DATE),
                                  semantic_queue=self.queue)
        self.subject = SessionSubject(status="resolved", customer_ref=CUSTOMER)
        self.source = TurnSource(
            business_session_ref=SESSION, source_turn_ref="t1", call_date=CALL_DATE,
            btc_call_ref="call_1")

    def fact(self, key="trait.room_area_m2", value=25, cid="c1", provenance=None):
        return MemoryCandidate(
            candidate_id=cid, target="profile_fact", canonical_key=key, value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=provenance or speech(), times=times(), actor_kind="customer")

    def run_turn(self, *candidates):
        return self.engine.write_turn(candidates=list(candidates), subject=self.subject,
                                      source=self.source)


class CommitGatingTests(EnqueueTestCase):
    def test_a_committed_fact_is_offered_to_the_queue(self):
        result = self.run_turn(self.fact())
        self.assertEqual(len(result.queued_semantic), 1)
        self.assertEqual(self.queue.counts(), {"pending": 1})

    def test_a_candidate_admission_refused_is_never_queued(self):
        """Mem0 must not be able to hold a claim the guard already rejected."""
        unresolved = SessionSubject(status="unverified")
        result = self.engine.write_turn(
            candidates=[self.fact()], subject=unresolved, source=self.source)
        self.assertEqual(result.queued_semantic, ())
        self.assertEqual(self.queue.counts(), {})

    def test_a_price_commits_to_sql_and_is_still_not_queued(self):
        """The split in one test: the business record is written, the paraphrase is not."""
        result = self.run_turn(self.fact(key="quote.price_quoted_vnd", value=4890000))
        self.assertEqual(result.queued_semantic, ())
        self.assertEqual(self.queue.counts(), {})

    def test_replaying_the_same_turn_does_not_queue_it_twice(self):
        self.run_turn(self.fact())
        self.run_turn(self.fact())
        self.assertEqual(self.queue.counts(), {"pending": 1})


class IsolationTests(EnqueueTestCase):
    def test_an_engine_without_a_queue_behaves_exactly_as_before(self):
        """``baseline_no_memory`` and every test predating Mem0 depend on this."""
        plain = WriteEngine(self.store, BusinessClock(CALL_DATE))
        result = plain.write_turn(candidates=[self.fact()], subject=self.subject,
                                  source=self.source)
        self.assertEqual(result.queued_semantic, ())
        self.assertTrue(result.receipts, "the SQL write still happened")

    def test_a_queue_failure_rolls_back_the_domain_write(self):
        """S1.2: the runtime may recover, but memory must roll back atomically."""
        class Broken(SyncOutbox):
            def enqueue(self, **_kwargs):
                raise RuntimeError("disk full")

        engine = WriteEngine(self.store, BusinessClock(CALL_DATE),
                             semantic_queue=Broken(self.store.connection))
        with self.assertRaises(RuntimeError):
            engine.write_turn(candidates=[self.fact()], subject=self.subject, source=self.source)
        self.assertEqual(self.store.connection.execute('SELECT count(*) FROM profile_fact').fetchone()[0], 0)

    def test_a_queued_observation_is_not_a_memory_write(self):
        """The one that protects the score. Nothing is in Mem0 yet when a turn ends, so
        a BTC ``memory_writes`` entry built from a queue id would claim a write that has
        not happened -- and may never happen, if extraction later refuses it.
        """
        result = self.run_turn(self.fact())
        self.assertTrue(result.queued_semantic)
        receipt_ids = {receipt.operation_id for receipt in result.receipts}
        self.assertFalse(receipt_ids & set(result.queued_semantic))
        for receipt in result.receipts:
            self.assertNotIn("mem0", str(receipt.operation_id).lower())


class EpisodicTests(EnqueueTestCase):
    def test_an_objection_is_queued_against_the_open_episode(self):
        episode, _ = self.engine.episodes.open(
            episode_id="ep-1", customer_ref=CUSTOMER, business_session_ref=SESSION,
            channel="hotline", operation_id="op-open", btc_call_ref="call_1")
        candidate = MemoryCandidate(
            candidate_id="c9", target="episode_event", event_kind=EventKind.OBJECTION,
            payload={"statement": "Giá cao hơn nơi khác"},
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=speech("t2", "Giá cao quá."), times=times(),
            actor_kind="customer")
        result = self.engine.write_turn(candidates=[candidate], subject=self.subject,
                                        source=self.source, episode=episode)
        self.assertEqual(len(result.queued_semantic), 1)
        job = self.queue.claim()[0]
        self.assertEqual(job.memory_kind, "episodic")
        self.assertIn(episode.episode_id, job.external_key)
        self.assertIn("phản đối", job.text.casefold())
        self.assertEqual(job.op, "set")

    def test_an_event_with_no_open_episode_is_not_queued(self):
        """It did not persist, so there is nothing for a memory to paraphrase."""
        candidate = MemoryCandidate(
            candidate_id="c9", target="episode_event", event_kind=EventKind.OBJECTION,
            payload={"statement": "Giá cao"},
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=speech("t2"), times=times(), actor_kind="customer")
        result = self.run_turn(candidate)
        self.assertEqual(result.queued_semantic, ())


if __name__ == "__main__":
    unittest.main()
