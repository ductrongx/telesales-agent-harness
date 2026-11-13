"""S2 acceptance: the worker's four refusals, and the one update that must happen.

Each test here maps to a way the previous design was wrong, and the two that matter most
are the pair at the top of :class:`SupersedeTests` and :class:`UnconfirmedTests`.

A supersede must *update* the memory the subject already points at. Keying a job by its
value, as the first version did, produced a second memory and left two that both read as
current -- a customer who changed their mind had both answers in the store.

An ``add`` that timed out may have landed. Retrying it is how one subject ends up with
two memories; failing it is how a real memory becomes an orphan nothing points at. The
only honest answer is to look the subject up by its external key.

The gateway here is a fake. A real Mem0 call would make these non-reproducible, which is
the same reason ``baseline_no_memory`` does not use one.
"""
import unittest
from datetime import datetime, timedelta

from ecommerce_callcenter_agent.memory.batch_worker import BatchWorker, backoff_seconds
from ecommerce_callcenter_agent.memory.mem0_gateway import (
    RemoteMemory, WriteUnconfirmed,
)
from ecommerce_callcenter_agent.memory.outbox import (
    DEAD_LETTER, MAX_ATTEMPTS, NEEDS_RECONCILE, SyncOutbox,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

SUBJECT = dict(customer_ref="C1", kind="profile", scope="product:SKU-1",
               subject_ref="SKU-1", canonical_key="need.color")


class FakeGateway:
    """Records what it was asked to do, and can be told to fail in specific ways."""

    def __init__(self, *, fail_add=0, unconfirmed=0, found_on_reconcile=None):
        self.memories: dict[str, str] = {}
        self.adds: list[dict] = []
        self.updates: list[tuple[str, str]] = []
        self.deletes: list[str] = []
        self.reconciles: list[str] = []
        self.infer_flags: list[bool] = []
        self._seq = 0
        self._fail_add = fail_add
        self._unconfirmed = unconfirmed
        self._found = found_on_reconcile

    def add_prevalidated(self, **kwargs):
        self.adds.append(kwargs)
        self.infer_flags.append(False)
        if self._unconfirmed:
            self._unconfirmed -= 1
            raise WriteUnconfirmed("timeout after send")
        if self._fail_add:
            self._fail_add -= 1
            raise ConnectionError("mem0 unreachable")
        self._seq += 1
        memory_id = f"m{self._seq}"
        self.memories[memory_id] = kwargs["text"]
        return RemoteMemory(memory_id, kwargs["text"])

    def update_current(self, *, mem0_id, text, source_version):
        self.updates.append((mem0_id, text))
        self.memories[mem0_id] = text
        return RemoteMemory(mem0_id, text)

    def delete_one(self, *, mem0_id):
        self.deletes.append(mem0_id)
        self.memories.pop(mem0_id, None)

    def reconcile(self, *, customer_ref, external_key, kind=None):
        self.reconciles.append(external_key)
        return self._found

    def search(self, **kwargs):
        return []


class WorkerTestCase(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.outbox = SyncOutbox(self.store.connection)
        self.gateway = FakeGateway()
        self.worker = BatchWorker(self.outbox, self.gateway)

    def queue(self, *, version=1, op="set", text="Khách thích màu đen",
              refs=("call_1#turn2",), event="op-1", **overrides):
        payload = {"op": op, "text": text, "source_refs": list(refs)}
        return self.outbox.enqueue(source_event_id=event, source_version=version,
                                   payload=payload, **{**SUBJECT, **overrides})


class SupersedeTests(WorkerTestCase):
    def test_a_change_of_mind_updates_the_memory_it_replaces(self):
        """The decisive one. Two memories that both read as current is the failure this
        whole keying scheme exists to prevent.
        """
        self.queue(version=1, text="Khách thích màu đen")
        self.worker.drain_once()
        self.queue(version=2, op="supersede", text="Khách đổi sang màu trắng",
                   event="op-2")
        result = self.worker.drain_once()

        self.assertEqual(result.updated, 1)
        self.assertEqual(result.added, 0)
        self.assertEqual(len(self.gateway.memories), 1, "one memory for one subject")
        self.assertEqual(list(self.gateway.memories.values()), ["Khách đổi sang màu trắng"])
        refs = self.outbox.refs_for("C1")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].source_version, 2)
        self.assertEqual(refs[0].sync_status, "current")

    def test_the_same_subject_keeps_one_key_whatever_the_value(self):
        self.queue(version=1, text="đen")
        self.queue(version=2, text="trắng", event="op-2")
        rows = self.store.connection.execute(
            "SELECT DISTINCT semantic_key FROM mem0_sync_outbox").fetchall()
        self.assertEqual(len(rows), 1)

    def test_a_delete_removes_the_memory_and_keeps_the_ref_as_evidence(self):
        self.queue(version=1)
        self.worker.drain_once()
        memory_id = self.outbox.refs_for("C1")[0].mem0_id
        self.queue(version=2, op="delete", text="", event="op-2")
        result = self.worker.drain_once()
        self.assertEqual(result.deleted, 1)
        self.assertEqual(self.gateway.deletes, [memory_id])
        self.assertEqual(self.outbox.refs_for("C1")[0].sync_status, "deleted")


class RefusalTests(WorkerTestCase):
    def test_a_job_with_no_evidence_is_cancelled_not_written(self):
        self.queue(refs=())
        result = self.worker.drain_once()
        self.assertEqual(result.cancelled, {"no_evidence": 1})
        self.assertEqual(self.gateway.adds, [])

    def test_a_stale_version_is_cancelled_rather_than_written(self):
        """Between queueing and syncing the customer may change their mind. Writing the
        older text would leave Mem0 disagreeing with SQL and nothing would notice.
        """
        self.queue(version=1)
        self.queue(version=5, event="op-5")
        # Force the older job back into contention, as a crashed worker's lease would.
        self.store.connection.execute(
            "UPDATE mem0_sync_outbox SET status = 'pending', leased_until = NULL")
        results = self.worker.drain(max_batches=3)
        cancelled = sum(r.cancelled.get("stale_source_version", 0) for r in results)
        self.assertEqual(cancelled, 1)
        self.assertEqual(len(self.gateway.memories), 1)

    def test_a_tombstoned_customer_is_never_written_even_mid_flight(self):
        self.queue()
        self.store.connection.execute(
            "INSERT INTO deletion_marker (marker_id, customer_ref, scope, requested_at, "
            "verification_status) VALUES ('d1', 'C1', 'all', '2026-11-13', 'requested')")
        result = self.worker.drain_once()
        self.assertEqual(result.cancelled, {"customer_tombstoned": 1})
        self.assertEqual(self.gateway.adds, [])

    def test_a_batch_never_mixes_two_customers(self):
        self.queue()
        self.outbox.enqueue(source_event_id="op-9", source_version=1,
                            payload={"op": "set", "text": "khách khác",
                                     "source_refs": ["call_1#turn1"]},
                            **{**SUBJECT, "customer_ref": "C2"})
        claimed = self.outbox.claim()
        self.assertEqual(len({job.customer_ref for job in claimed}), 1)


class StructuredWriteTests(WorkerTestCase):
    def test_structured_input_costs_no_llm_call_and_never_infers(self):
        """The spec's cost target, asserted rather than assumed: text built from a
        committed row needs no model, and letting Mem0 re-interpret it would store a
        paraphrase of a paraphrase.
        """
        self.queue()
        result = self.worker.drain_once()
        self.assertEqual(result.llm_calls, 0)
        self.assertEqual(self.gateway.infer_flags, [False])

    def test_the_write_carries_its_subject_key_and_provenance(self):
        self.queue(refs=("call_1#turn2",))
        self.worker.drain_once()
        sent = self.gateway.adds[0]
        self.assertEqual(sent["customer_ref"], "C1")
        self.assertEqual(sent["kind"], "profile")
        self.assertEqual(sent["source_refs"], ["call_1#turn2"])
        self.assertIn("need.color", sent["external_key"])
        self.assertNotIn("đen", sent["external_key"], "a key never carries the value")


class FailureTests(WorkerTestCase):
    def test_an_outage_retries_with_backoff_and_is_bounded(self):
        worker = BatchWorker(self.outbox, FakeGateway(fail_add=99))
        self.queue()
        for _ in range(MAX_ATTEMPTS):
            self.store.connection.execute(
                "UPDATE mem0_sync_outbox SET next_retry_at = NULL")
            worker.drain_once()
        self.assertEqual(self.outbox.counts().get(DEAD_LETTER), 1)
        self.assertTrue(self.outbox.stuck())

    def test_backoff_grows_and_is_capped_and_jittered(self):
        self.assertLess(backoff_seconds(1), backoff_seconds(6) + 1)
        self.assertLessEqual(backoff_seconds(30, cap=300), 300)
        self.assertNotEqual(backoff_seconds(8), backoff_seconds(8))

    def test_a_crashed_worker_frees_its_lease(self):
        self.queue()
        self.outbox.claim()
        self.assertEqual(self.outbox.claim(), [], "still held")
        later = datetime.now() + timedelta(hours=2)
        self.assertEqual(len(self.outbox.claim(now=later)), 1)


class UnconfirmedTests(WorkerTestCase):
    def test_a_lost_acknowledgement_reconciles_instead_of_retrying(self):
        """An add that timed out may have landed. Retrying is how one subject ends up
        with two memories.
        """
        gateway = FakeGateway(unconfirmed=1, found_on_reconcile="m-existing")
        worker = BatchWorker(self.outbox, gateway)
        self.queue()
        result = worker.drain_once()
        self.assertEqual(gateway.reconciles and len(gateway.reconciles), 1)
        self.assertEqual(self.outbox.refs_for("C1")[0].mem0_id, "m-existing")
        self.assertEqual(result.unconfirmed, 0, "resolved, not left unknown")

    def test_an_unresolvable_write_waits_for_repair_rather_than_duplicating(self):
        gateway = FakeGateway(unconfirmed=1, found_on_reconcile=None)
        worker = BatchWorker(self.outbox, gateway)
        self.queue()
        result = worker.drain_once()
        self.assertEqual(result.unconfirmed, 1)
        self.assertEqual(self.outbox.counts().get(NEEDS_RECONCILE), 1)
        self.assertEqual(self.outbox.refs_for("C1")[0].sync_status, "unknown")
        self.assertEqual(len(gateway.adds), 1, "no blind second add")


class ErasureTests(WorkerTestCase):
    def test_erasing_a_customer_cancels_jobs_and_removes_memories(self):
        self.queue()
        self.worker.drain_once()
        memory_id = self.outbox.refs_for("C1")[0].mem0_id
        self.queue(version=2, event="op-2", text="chưa chạy")

        report = self.worker.erase_customer("C1")

        self.assertTrue(report["complete"])
        self.assertEqual(self.gateway.deletes, [memory_id])
        self.assertEqual(self.outbox.refs_for("C1"), [])
        self.assertEqual(self.outbox.counts().get("cancelled"), 1)

    def test_a_failed_remote_delete_is_reported_and_the_ref_is_kept(self):
        """A row saying "this should be gone" is how a failed erasure stays visible."""
        class Stubborn(FakeGateway):
            def delete_one(self, *, mem0_id):
                raise ConnectionError("mem0 unreachable")

        gateway = Stubborn()
        worker = BatchWorker(self.outbox, gateway)
        self.queue()
        worker.drain_once()
        report = worker.erase_customer("C1")
        self.assertFalse(report["complete"])
        self.assertTrue(report["failed"])
        self.assertEqual(self.outbox.refs_for("C1")[0].sync_status, "deleted")


class TelemetryTests(WorkerTestCase):
    def test_the_queue_reports_its_lag_and_what_is_stuck(self):
        self.queue()
        self.assertGreaterEqual(self.outbox.lag_seconds(), 0.0)
        self.assertEqual(self.outbox.stuck(), [])
        self.worker.drain_once()
        self.assertEqual(self.outbox.lag_seconds(), 0.0, "finished work is not lag")


if __name__ == "__main__":
    unittest.main()
