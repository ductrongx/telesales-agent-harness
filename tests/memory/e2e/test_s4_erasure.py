"""S4 test 29: right-to-delete, end to end, with nothing able to bring it back.

Erasure is the one operation where a partial success is worse than a failure, because the
system would report "forgotten" while a copy survives. So the tests are arranged around
the three ways a copy survives:

* a job that was queued before the request and runs after it,
* a worker that was already holding a job when the request arrived,
* a remote delete that failed while the local rows were cleared anyway.

The order the implementation uses is what makes the first two impossible: the tombstone
is written first, so it blocks capture and is re-checked by the worker at claim and again
immediately before the remote call. The third is handled by reporting rather than hiding
-- refs are kept, marked ``deleted``, until every remote delete is acknowledged.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.agent.memory import MemoryServices, erase_customer
from ecommerce_callcenter_agent.memory.batch_worker import BatchWorker
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.mem0_gateway import GatewaySemanticMemory
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind,
)
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_s4_three_session_supersede import RecordingGateway

CUSTOMER = "C-S4-29"
OTHER = "C-S4-OTHER"


class ErasureTestCase(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.outbox = SyncOutbox(self.store.connection)
        self.gateway = RecordingGateway()
        self.worker = BatchWorker(self.outbox, self.gateway)

    def call(self, *, customer=CUSTOMER, session="sess-1", value="đen",
             key="need.color", drain=True):
        call_date = date(2026, 10, 1)
        source = TurnSource(business_session_ref=session, source_turn_ref="t1",
                            call_date=call_date, btc_call_ref="call_1")
        engine = WriteEngine(self.store, BusinessClock(call_date),
                             semantic_queue=self.outbox)
        candidate = MemoryCandidate(
            candidate_id=f"c-{customer}-{session}-{key}", target="profile_fact",
            canonical_key=key, value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=Provenance(
                source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref=session,
                source_turn_ref="t1", source_text=f"Chị lấy {value} nhé."),
            times=BusinessTime(occurred_at=call_date, observed_at=call_date,
                               effective_at=call_date, recorded_at=call_date),
            actor_kind="customer")
        result = engine.write_turn(
            candidates=[candidate],
            subject=SessionSubject(status="resolved", customer_ref=customer),
            source=source)
        if drain:
            self.worker.drain()
        return result

    def tombstone(self, customer=CUSTOMER):
        """What an authenticated erasure request writes, before anything else happens."""
        self.store.connection.execute(
            "INSERT INTO deletion_marker (marker_id, customer_ref, scope, requested_at, "
            "verification_status) VALUES (?, ?, 'all', '2026-10-20', 'requested')",
            (f"del-{customer}", customer))


class ErasureTests(ErasureTestCase):
    def test_erasing_removes_the_memory_the_links_and_the_queue(self):
        self.call()
        memory_id = self.outbox.refs_for(CUSTOMER)[0].mem0_id
        self.assertIn(memory_id, self.gateway.memories)

        self.tombstone()
        report = self.worker.erase_customer(CUSTOMER)

        self.assertTrue(report["complete"])
        self.assertEqual(report["memories_removed"], 1)
        self.assertEqual(self.gateway.memories, {}, "gone from the remote store")
        self.assertEqual(self.outbox.refs_for(CUSTOMER), [], "no link left")

    def test_nothing_the_customer_said_can_still_reach_a_brief(self):
        self.call(value="đen")
        self.tombstone()
        self.worker.erase_customer(CUSTOMER)

        view = GatewaySemanticMemory(self.gateway, self.outbox)
        self.assertEqual(
            view.search(customer_ref=CUSTOMER, query="màu", scope="profile"), [])

    def test_another_customer_is_untouched(self):
        """Scope is the difference between an erasure and an outage."""
        self.call(customer=CUSTOMER, session="sess-1")
        self.call(customer=OTHER, session="sess-2", value="trắng")
        self.tombstone(CUSTOMER)

        self.worker.erase_customer(CUSTOMER)

        self.assertEqual(len(self.outbox.refs_for(OTHER)), 1)
        self.assertEqual(len(self.gateway.memories), 1)
        self.assertIn("trắng", next(iter(self.gateway.memories.values()))["text"])


class ResurrectionTests(ErasureTestCase):
    def test_a_job_queued_before_the_request_never_runs_after_it(self):
        """The commonest way a forgotten customer comes back."""
        self.call(drain=False)
        self.assertEqual(self.outbox.counts().get("pending"), 1)

        self.tombstone()
        self.worker.erase_customer(CUSTOMER)
        result = self.worker.drain_once()

        self.assertEqual(self.gateway.adds, [], "nothing was written")
        self.assertEqual(result.claimed, 0, "the job is not even claimable")

    def test_a_worker_already_holding_a_job_drops_it(self):
        """The tombstone has to beat work in flight, not only work not yet started."""
        self.call(drain=False)
        self.tombstone()

        result = self.worker.drain_once()

        self.assertEqual(result.cancelled, {"customer_tombstoned": 1})
        self.assertEqual(self.gateway.adds, [])

    def test_capture_refuses_to_queue_for_a_tombstoned_customer(self):
        """Fail-closed at the entrance as well, so a later turn cannot re-create it."""
        self.tombstone()
        result = self.call(session="sess-9", drain=False)
        self.assertEqual(result.queued_semantic, ())

    def test_a_late_retry_cannot_recreate_what_was_erased(self):
        self.call()
        self.tombstone()
        self.worker.erase_customer(CUSTOMER)

        # Everything a stuck job would do on recovery: become claimable again, be drained.
        self.store.connection.execute(
            "UPDATE mem0_sync_outbox SET status = 'pending', attempts = 0, "
            "leased_until = NULL, next_retry_at = NULL")
        self.worker.drain()

        self.assertEqual(self.gateway.memories, {})
        self.assertEqual(
            [ref for ref in self.outbox.refs_for(CUSTOMER)
             if ref.sync_status == "current"], [])


class PartialFailureTests(ErasureTestCase):
    def test_a_failed_remote_delete_is_reported_not_hidden(self):
        """Reporting success while a copy survives is the one unacceptable outcome."""
        class Stubborn(RecordingGateway):
            def delete_one(self, *, mem0_id):
                raise ConnectionError("mem0 unreachable")

        self.gateway = Stubborn()
        self.worker = BatchWorker(self.outbox, self.gateway)
        self.call()
        self.tombstone()

        report = self.worker.erase_customer(CUSTOMER)

        self.assertFalse(report["complete"])
        self.assertEqual(report["memories_removed"], 0)
        self.assertTrue(report["failed"])
        refs = self.outbox.refs_for(CUSTOMER)
        self.assertEqual(len(refs), 1, "the link is kept so the failure stays visible")
        self.assertEqual(refs[0].sync_status, "deleted")

    def test_a_memory_pending_deletion_is_already_invisible_to_a_brief(self):
        """Even while the remote copy survives, nothing may serve it to a prompt."""
        class Stubborn(RecordingGateway):
            def delete_one(self, *, mem0_id):
                raise ConnectionError("mem0 unreachable")

        self.gateway = Stubborn()
        self.worker = BatchWorker(self.outbox, self.gateway)
        self.call()
        self.tombstone()
        self.worker.erase_customer(CUSTOMER)

        view = GatewaySemanticMemory(self.gateway, self.outbox)
        self.assertEqual(
            view.search(customer_ref=CUSTOMER, query="màu", scope="profile"), [])

    def test_a_retried_erasure_finishes_the_job_once_the_remote_recovers(self):
        self.call()
        self.tombstone()

        class Flaky(RecordingGateway):
            def __init__(self, inner):
                super().__init__()
                self.memories = inner.memories
                self.broken = True

            def delete_one(self, *, mem0_id):
                if self.broken:
                    raise ConnectionError("mem0 unreachable")
                super().delete_one(mem0_id=mem0_id)

        gateway = Flaky(self.gateway)
        worker = BatchWorker(self.outbox, gateway)
        self.assertFalse(worker.erase_customer(CUSTOMER)["complete"])

        gateway.broken = False
        report = worker.erase_customer(CUSTOMER)

        self.assertTrue(report["complete"])
        self.assertEqual(gateway.memories, {})
        self.assertEqual(self.outbox.refs_for(CUSTOMER), [])


class ApplicationErasureTests(ErasureTestCase):
    def test_application_erases_sql_queue_and_remote_semantic_memory(self):
        self.call()
        services = MemoryServices(
            store=self.store, semantic=GatewaySemanticMemory(self.gateway, self.outbox))

        result = erase_customer({}, services, customer_ref=CUSTOMER, reason="verified request")

        self.assertTrue(result.store_is_clear)
        self.assertTrue(result.semantic["complete"])
        self.assertEqual(result.semantic["memories_removed"], 1)
        self.assertEqual(self.gateway.memories, {})
        self.assertEqual(self.outbox.refs_for(CUSTOMER), [])
        payloads = self.store.connection.execute(
            "SELECT safe_payload_json FROM mem0_sync_outbox WHERE customer_ref = ?",
            (CUSTOMER,)).fetchall()
        self.assertEqual([row["safe_payload_json"] for row in payloads], ["{}"])

    def test_application_reports_remote_failure_and_blocks_recall_until_retry(self):
        class Offline(RecordingGateway):
            def delete_one(self, *, mem0_id):
                raise ConnectionError("offline")

        self.gateway = Offline()
        self.worker = BatchWorker(self.outbox, self.gateway)
        self.call()
        view = GatewaySemanticMemory(self.gateway, self.outbox)
        services = MemoryServices(store=self.store, semantic=view)

        result = erase_customer({}, services, customer_ref=CUSTOMER, reason="verified request")

        self.assertTrue(result.store_is_clear)
        self.assertFalse(result.semantic["complete"])
        self.assertTrue(result.semantic["failed"])
        self.assertTrue(any("Mem0" in copy for copy in result.unreachable))
        self.assertTrue(self.gateway.memories)
        self.assertEqual(view.search(customer_ref=CUSTOMER, query="", scope="profile"), [])
        self.assertEqual(self.outbox.refs_for(CUSTOMER)[0].sync_status, "deleted")

    def test_store_erasure_alone_blocks_old_semantic_refs(self):
        self.call()
        self.store.erase_customer(CUSTOMER, "verified request")
        view = GatewaySemanticMemory(self.gateway, self.outbox)
        self.assertEqual(view.search(customer_ref=CUSTOMER, query="", scope="profile"), [])
        self.assertTrue(self.outbox.tombstoned(CUSTOMER))

    def test_erasure_cli_blocks_recall_even_when_the_remote_backend_cannot_start(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from ecommerce_callcenter_agent.memory.batch_worker import main

        self.call()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "memory.sqlite3"
            with SqliteMemoryStore(path) as disk:
                self.store.connection.backup(disk.connection)
            with patch("ecommerce_callcenter_agent.memory.batch_worker._open_gateway",
                       return_value=None):
                self.assertEqual(main(["--db", str(path), "--erase", CUSTOMER]), 3)
            with SqliteMemoryStore(path) as disk:
                outbox = SyncOutbox(disk.connection)
                self.assertTrue(outbox.tombstoned(CUSTOMER))
                self.assertTrue(all(count == 0 for count in disk.erasure_report(CUSTOMER).values()))
                self.assertEqual(outbox.refs_for(CUSTOMER)[0].sync_status, "deleted")


if __name__ == "__main__":
    unittest.main()
