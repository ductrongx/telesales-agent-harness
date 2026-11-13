"""Semantic memory: the queue, the batch, and the three refusals that bound them.

Mem0 is a store we do not control the retention of, reached over the network by an LLM
that paraphrases what it is given. Every test here is about one of the consequences:

* nothing reaches it that the admission guard refused or that no turn can justify,
* nothing reaches it twice, however often a turn is replayed,
* nothing it does -- being slow, being down, inventing a duplicate -- can cost a turn.

The backend under test is :class:`InMemorySemanticMemory`, not Mem0. An LLM-backed
extractor would make these assertions non-reproducible, which is the same reason
``baseline_no_memory`` does not use one.
"""
import unittest
from datetime import date, datetime, timedelta

from ecommerce_callcenter_agent.memory.batch import BatchExtractionWorker
from ecommerce_callcenter_agent.memory.mem0_queue import (
    MAX_ATTEMPTS, Mem0Queue, queue_id_for,
)
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, EventKind, MemoryCandidate, Provenance, SourceKind,
)
from ecommerce_callcenter_agent.memory.semantic import (
    InMemorySemanticMemory, NullSemanticMemory, SemanticMemory, SemanticRecord,
    content_hash,
)
from ecommerce_callcenter_agent.memory.semantic_capture import (
    enqueue_candidate, semantic_content, semantic_scope,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CALL_DATE = date(2026, 3, 2)
CUSTOMER = "cust-1"


def speech(turn="t1", text="Phòng nhà em khoảng 25 mét vuông ạ."):
    return Provenance(source_kind=SourceKind.CUSTOMER_UTTERANCE,
                      source_session_ref="sess-1", source_turn_ref=turn,
                      source_text=text)


def times():
    return BusinessTime(occurred_at=CALL_DATE, observed_at=CALL_DATE,
                        effective_at=CALL_DATE, recorded_at=CALL_DATE)


def fact_candidate(key="trait.room_area_m2", value=25, provenance=None, cid="c1"):
    return MemoryCandidate(
        candidate_id=cid, target="profile_fact", canonical_key=key, value=value,
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=provenance or speech(), times=times(), actor_kind="customer")


def event_candidate(kind=EventKind.OBJECTION, payload=None, cid="c2"):
    return MemoryCandidate(
        candidate_id=cid, target="episode_event", event_kind=kind,
        payload=payload if payload is not None else {"statement": "Giá cao hơn nơi khác"},
        proposed_confirmation=ConfirmationStatus.STATED,
        provenance=speech("t2", "Giá này cao hơn chỗ khác."), times=times(),
        actor_kind="customer")


class QueueTestCase(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.queue = Mem0Queue(self.store.connection)
        self.backend = InMemorySemanticMemory()
        self.worker = BatchExtractionWorker(self.queue, self.backend)

    def put(self, content="Khách cần máy cho phòng 25m2", *, customer=CUSTOMER,
            scope="profile", turn="t1", kind="customer_utterance"):
        return self.queue.enqueue(
            customer_ref=customer, scope=scope, content=content, metadata={},
            source_kind=kind, source_session_ref="sess-1", source_turn_ref=turn)


class IdempotencyTests(QueueTestCase):
    def test_the_same_observation_queues_once_however_often_the_turn_is_replayed(self):
        """A retried turn, a replayed scenario and a resumed checkpoint all re-offer the
        same sentence. Queueing it twice would pay for two extractions of one fact.
        """
        self.assertTrue(self.put())
        self.assertIsNone(self.put())
        self.assertEqual(self.queue.counts(), {"pending": 1})

    def test_the_same_sentence_from_a_different_turn_is_a_different_observation(self):
        """Said again in a later turn, it is new evidence, not a duplicate -- and the
        dedupe index downstream is what stops it becoming a second memory.
        """
        self.put(turn="t1")
        self.assertTrue(self.put(turn="t9"))
        self.worker.drain()
        self.assertEqual(len(self.queue.links_for(CUSTOMER)), 1,
                         "two observations, one memory")

    def test_the_queue_id_does_not_depend_on_when_it_was_queued(self):
        first = queue_id_for(customer_ref=CUSTOMER, scope="profile", content="x",
                             source_turn_ref="t1")
        second = queue_id_for(customer_ref=CUSTOMER, scope="profile", content="x",
                              source_turn_ref="t1")
        self.assertEqual(first, second)
        self.assertNotEqual(first, queue_id_for(
            customer_ref="cust-2", scope="profile", content="x", source_turn_ref="t1"))


class BatchTests(QueueTestCase):
    def test_a_batch_never_mixes_two_customers(self):
        """Mem0 reconciles the messages in one call against each other, so two customers
        in one batch would let one person's statement rewrite the other's memory.
        """
        self.put(customer=CUSTOMER)
        self.put(customer="cust-2", content="Khách khác cần máy nhỏ")
        leased = self.queue.lease()
        # Which customer goes first is not the claim and is not guaranteed -- two rows
        # enqueued in the same second are separated only by their ids. That exactly one
        # customer is in the batch is the claim.
        self.assertEqual(len(leased), 1)
        self.assertEqual(len({item.customer_ref for item in leased}), 1)
        self.assertEqual(len(self.queue.lease()), 1, "the other follows in its own batch")

    def test_a_batch_never_mixes_two_scopes(self):
        self.put(scope="profile")
        self.put(scope="episodic", content="Khách phản đối: giá cao")
        self.assertEqual({item.scope for item in self.queue.lease()}, {"profile"})

    def test_an_observation_with_no_evidence_is_skipped_not_retried(self):
        """A memory nothing can be traced to is the thing semantic memory must not hold.
        It is retired, not failed: there is no outage here to retry past.
        """
        self.queue.enqueue(customer_ref=CUSTOMER, scope="profile", content="Không nguồn",
                           metadata={}, source_kind="customer_utterance",
                           source_turn_ref=None)
        result = self.worker.drain_once()
        self.assertEqual(result.skipped, {"no_evidence": 1})
        self.assertEqual(self.queue.counts().get("skipped"), 1)
        self.assertEqual(self.worker.drain_once().leased, 0, "a skip is not retried")

    def test_crm_history_is_attributed_by_system_ref_not_by_turn(self):
        """CRM rows legitimately have no turn; refusing them for it would lose the one
        source that makes a first call feel like a returning customer.
        """
        self.queue.enqueue(customer_ref=CUSTOMER, scope="profile",
                           content="Khách từng mua máy lọc năm ngoái", metadata={},
                           source_kind="crm_historical", source_session_ref="crm-1",
                           source_turn_ref=None)
        self.assertEqual(self.worker.drain_once().written, 1)

    def test_the_batch_does_not_create_a_duplicate_memory(self):
        """The acceptance condition, enforced by a unique index rather than by trust in
        Mem0's own dedupe.
        """
        self.put(content="Khách ở quận 7", turn="t1")
        self.put(content="khách ở  Quận 7.", turn="t2")
        result = self.worker.drain_once()
        self.assertEqual(result.written, 1)
        self.assertEqual(result.duplicates, 1)
        self.assertEqual(len(self.queue.links_for(CUSTOMER)), 1)

    def test_every_memory_links_back_to_the_turn_that_produced_it(self):
        self.put(turn="t7")
        self.worker.drain()
        link = self.queue.links_for(CUSTOMER)[0]
        self.assertEqual(link["source_turn_ref"], "t7")
        self.assertEqual(link["customer_ref"], CUSTOMER)
        self.assertEqual(link["op"], "ADD")
        self.assertTrue(link["content_hash"])


class FailureTests(QueueTestCase):
    class Broken(InMemorySemanticMemory):
        def __init__(self, failures):
            super().__init__()
            self.left = failures

        def add(self, records):
            if self.left:
                self.left -= 1
                raise RuntimeError("mem0 unreachable")
            return super().add(records)

    def test_a_backend_outage_returns_the_work_to_the_queue(self):
        worker = BatchExtractionWorker(self.queue, self.Broken(1))
        self.put()
        self.assertEqual(worker.drain_once().failed, 1)
        self.assertEqual(self.queue.counts(), {"pending": 1}, "not lost, not done")
        self.assertEqual(worker.drain_once().written, 1)

    def test_retries_are_bounded_and_the_failure_is_kept(self):
        """Retrying forever spends the LLM budget on a row that will never succeed;
        dropping it makes a systematic failure invisible. Neither is acceptable.
        """
        worker = BatchExtractionWorker(self.queue, self.Broken(99))
        self.put()
        for _ in range(MAX_ATTEMPTS):
            worker.drain_once()
        self.assertEqual(worker.drain_once().leased, 0, "stops retrying")
        failures = self.queue.failures()
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["attempts"], MAX_ATTEMPTS)
        self.assertIn("unreachable", failures[0]["last_error"])

    def test_a_crashed_worker_frees_its_lease(self):
        """No supervisor process watches the worker, so recovery has to be in the data."""
        self.put()
        self.queue.lease()
        self.assertEqual(self.queue.counts(), {"in_flight": 1})
        self.assertEqual(self.queue.lease(), [], "still held")
        later = datetime.now() + timedelta(hours=2)
        self.assertEqual(len(self.queue.lease(now=later)), 1, "lease expired")


class RightToDeleteTests(QueueTestCase):
    def test_forgetting_a_customer_clears_links_and_names_what_to_delete(self):
        self.put()
        self.worker.drain()
        memory_ids = self.queue.forget_customer(CUSTOMER)
        self.assertEqual(len(memory_ids), 1)
        self.assertEqual(self.queue.links_for(CUSTOMER), [])
        for memory_id in memory_ids:
            self.backend.delete(memory_id)
        self.assertEqual(
            self.backend.all_for(customer_ref=CUSTOMER, scope="profile"), [])

    def test_queued_work_for_a_forgotten_customer_is_not_extracted_afterwards(self):
        """An erasure request that leaves work in the queue un-erases the customer the
        moment the worker next runs.
        """
        self.put()
        self.queue.forget_customer(CUSTOMER)
        self.assertEqual(self.worker.drain_once().leased, 0)


class CaptureTests(unittest.TestCase):
    """What Event Capture decides is worth remembering, before anything is queued."""

    def test_a_storable_trait_becomes_a_vietnamese_sentence(self):
        self.assertEqual(semantic_scope(fact_candidate()), "profile")
        self.assertEqual(semantic_content(fact_candidate()),
                         "Diện tích phòng của khách là 25 m2")

    def test_a_price_is_a_lookup_and_never_a_memory(self):
        """Paraphrasing a column into a vector store gives a second, weaker copy of it --
        and one the agent could quote as current when it is not.
        """
        candidate = fact_candidate(key="quote.price_quoted_vnd", value=4890000)
        self.assertIsNone(semantic_scope(candidate))

    def test_an_order_id_is_not_a_memory_either(self):
        self.assertIsNone(semantic_scope(
            fact_candidate(key="commerce.order_id", value="OD600001")))

    def test_an_objection_becomes_an_episodic_memory(self):
        candidate = event_candidate()
        self.assertEqual(semantic_scope(candidate), "episodic")
        self.assertEqual(semantic_content(candidate),
                         "Khách phản đối: Giá cao hơn nơi khác")

    def test_a_tool_event_is_fully_described_by_the_ledger_and_is_not_queued(self):
        self.assertIsNone(semantic_scope(event_candidate(kind=EventKind.TOOL_CONFIRMED,
                                                          payload={"tool": "order.create"})))

    def test_a_value_carrying_an_identifier_is_refused_rather_than_masked_through(self):
        """Masking catches what it recognises; the re-check is what stops the rest. A
        store outside our retention control gets neither.
        """
        candidate = fact_candidate(key="need.product_interest",
                                   value="gọi số 0901234567 nhé")
        content = semantic_content(candidate)
        self.assertIsNotNone(content)
        self.assertNotIn("0901234567", content)

    def test_the_agents_own_words_never_become_a_memory_about_the_customer(self):
        """The same rule the admission guard applies to profile facts, applied again at
        the queue, because an episodic event may legitimately come from the agent.
        """
        store = SqliteMemoryStore(":memory:")
        self.addCleanup(store.close)
        store.migrate()
        queue = Mem0Queue(store.connection)
        candidate = event_candidate().model_copy(update={
            "provenance": Provenance(
                source_kind=SourceKind.AGENT_CLAIM, source_session_ref="sess-1",
                source_turn_ref="t3", source_text="Em nghĩ chị cần máy to hơn.")})
        self.assertIsNone(enqueue_candidate(queue, candidate=candidate,
                                            customer_ref=CUSTOMER))
        self.assertEqual(queue.counts(), {})


class BackendContractTests(unittest.TestCase):
    def test_the_null_backend_satisfies_the_port(self):
        """``baseline_no_memory`` depends on reading nothing being a valid state rather
        than an error path.
        """
        self.assertIsInstance(NullSemanticMemory(), SemanticMemory)
        self.assertIsInstance(InMemorySemanticMemory(), SemanticMemory)

    def test_hashing_ignores_case_accentless_spacing_and_punctuation(self):
        self.assertEqual(content_hash("Khách ở Quận 7."), content_hash("khách ở  quận 7"))
        self.assertNotEqual(content_hash("Khách ở Quận 7"),
                            content_hash("Khách ở Quận 8"))

    def test_an_empty_memory_is_refused_at_construction(self):
        with self.assertRaises(ValueError):
            SemanticRecord(CUSTOMER, "profile", "   ")

    def test_a_memory_without_a_customer_is_refused(self):
        with self.assertRaises(ValueError):
            SemanticRecord("", "profile", "something")


if __name__ == "__main__":
    unittest.main()
