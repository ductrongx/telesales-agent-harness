"""What a reconcile is allowed to adopt, and a clean-checkout reproducibility check.

Adoption is permanent. After a lost acknowledgement the worker attaches an existing
remote memory to a subject and never writes a new one for it again, so every condition
has to hold *before* that, not be repaired afterwards:

* the external key matches,
* the memory kind matches,
* the customer is not tombstoned,
* the id is not already serving a different subject,
* the subject has not moved to a newer version while the job was in flight.

The second half of this file is the reproducibility check the review asked for: a fresh
database, every migration applied in order, then a real atomic write and a worker drain.
It exists because a committed ``sqlite_store`` once depended on a migration that had
never been committed -- green on a developer's already-migrated database, broken on a
clean checkout.
"""
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.batch_worker import BatchWorker
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind,
)
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import (
    MIGRATIONS_DIR, SUPPORTED_SCHEMA_VERSION, SqliteMemoryStore,
)
from tests.memory.e2e.test_s4_three_session_supersede import RecordingGateway

CUSTOMER = "C-REC"
SUBJECT = dict(customer_ref=CUSTOMER, kind="profile", scope="product:SKU-1",
               subject_ref="SKU-1", canonical_key="need.color")


class AdoptingGateway(RecordingGateway):
    """Always reports the same orphan, whatever it is asked about."""

    def __init__(self, orphan_id="mem-orphan", **kwargs):
        super().__init__(**kwargs)
        self._orphan = orphan_id

    def add_prevalidated(self, **kwargs):
        self.adds.append(kwargs)
        from ecommerce_callcenter_agent.memory.mem0_gateway import WriteUnconfirmed

        raise WriteUnconfirmed("timeout after send")

    def reconcile(self, *, customer_ref, external_key, kind=None):
        return self._orphan


class ReconcileScopeTestCase(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.outbox = SyncOutbox(self.store.connection)

    def queue(self, *, version=1, event="op-1", text="đen", **overrides):
        return self.outbox.enqueue(
            source_event_id=event, source_version=version,
            payload={"op": "set", "text": text, "source_refs": ["call_1#turn1"]},
            **{**SUBJECT, **overrides})

    def tombstone(self, customer=CUSTOMER):
        self.store.connection.execute(
            "INSERT INTO deletion_marker (marker_id, customer_ref, scope, requested_at, "
            "verification_status) VALUES (?, ?, 'all', '2026-10-20', 'requested')",
            (f"del-{customer}", customer))


class AdoptionTests(ReconcileScopeTestCase):
    def test_an_orphan_of_the_same_subject_is_adopted(self):
        worker = BatchWorker(self.outbox, AdoptingGateway())
        self.queue()
        worker.drain_once()
        refs = self.outbox.refs_for(CUSTOMER)
        self.assertEqual(refs[0].mem0_id, "mem-orphan")
        self.assertEqual(refs[0].sync_status, "current")

    def test_an_id_already_serving_another_subject_is_refused(self):
        """Adopting it would point one memory at two subjects."""
        self.queue()
        other = self.outbox.claim()[0]
        self.outbox.record_ref(job=other, mem0_id="mem-orphan", sync_status="current")

        worker = BatchWorker(self.outbox, AdoptingGateway())
        self.queue(canonical_key="need.budget_vnd", event="op-b", text="5 triệu")
        result = worker.drain_once()

        self.assertEqual(result.unconfirmed, 1, "left for repair, not mis-attached")
        budget = [ref for ref in self.outbox.refs_for(CUSTOMER)
                  if ref.external_key.endswith("need.budget_vnd")]
        self.assertEqual(budget[0].sync_status, "unknown")

    def test_an_erased_subject_is_not_resurrected_by_adoption(self):
        self.queue()
        job = self.outbox.claim()[0]
        self.outbox.record_ref(job=job, mem0_id="mem-orphan", sync_status="deleted")

        worker = BatchWorker(self.outbox, AdoptingGateway())
        self.queue(version=2, event="op-2", text="trắng")
        result = worker.drain_once()

        self.assertEqual(result.unconfirmed, 1)
        self.assertNotEqual(
            self.outbox.refs_for(CUSTOMER)[0].sync_status, "current")

    def test_a_tombstone_arriving_during_the_call_cancels_the_adoption(self):
        """The erasure must beat work that was already in flight."""
        class LateTombstone(AdoptingGateway):
            def __init__(self, outer):
                super().__init__()
                self._outer = outer

            def add_prevalidated(self, **kwargs):
                self._outer.tombstone()
                return super().add_prevalidated(**kwargs)

        worker = BatchWorker(self.outbox, LateTombstone(self))
        self.queue()
        result = worker.drain_once()

        self.assertEqual(result.cancelled.get("customer_tombstoned"), 1)
        self.assertEqual(self.outbox.refs_for(CUSTOMER), [])

    def test_a_subject_that_moved_to_a_newer_version_is_not_regressed(self):
        self.queue(version=3, event="op-3", text="xanh")
        newer = self.outbox.claim()[0]
        self.outbox.record_ref(job=newer, mem0_id="mem-orphan", sync_status="current")

        worker = BatchWorker(self.outbox, AdoptingGateway())
        self.store.connection.execute(
            "UPDATE mem0_sync_outbox SET status = 'pending', source_version = 1")
        worker.drain_once()

        self.assertGreaterEqual(self.outbox.refs_for(CUSTOMER)[0].source_version, 1)
        self.assertEqual(self.outbox.refs_for(CUSTOMER)[0].mem0_id, "mem-orphan")

    def test_the_gateway_refuses_a_memory_of_another_kind(self):
        """Checked against the write's own metadata, not inferred from the filter."""
        from ecommerce_callcenter_agent.memory.mem0_gateway import LocalMem0Gateway

        class Store:
            def get_all(self, **_kwargs):
                return {"results": [{"id": "m1", "memory": "x", "metadata": {
                    "external_key": "profile:C-REC:need.color",
                    "memory_kind": "episodic"}}]}

        gateway = LocalMem0Gateway(Store())
        self.assertIsNone(gateway.reconcile(
            customer_ref=CUSTOMER, external_key="profile:C-REC:need.color",
            kind="profile"))
        self.assertEqual(gateway.reconcile(
            customer_ref=CUSTOMER, external_key="profile:C-REC:need.color",
            kind="episodic"), "m1")


class CleanCheckoutTests(unittest.TestCase):
    """Reproducibility: a fresh database must reach a working system on its own."""

    def test_every_migration_is_present_and_numbered_once(self):
        versions = [int(path.name.split("_", 1)[0])
                    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))]
        self.assertEqual(versions, sorted(versions))
        self.assertEqual(len(versions), len(set(versions)),
                         "two migrations sharing a version collide on apply")
        self.assertEqual(max(versions), SUPPORTED_SCHEMA_VERSION)

    def test_a_fresh_database_migrates_writes_and_drains(self):
        """The check that would have caught the uncommitted migration.

        A developer's database is already migrated, so a missing migration file is
        invisible there. This builds one from nothing and then does real work on it.
        """
        with TemporaryDirectory() as folder:
            path = Path(folder) / "fresh.sqlite3"
            with SqliteMemoryStore(path) as store:
                self.assertEqual(store.schema_version(), 0, "nothing applied yet")
                self.assertEqual(store.migrate(), SUPPORTED_SCHEMA_VERSION)

                outbox = SyncOutbox(store.connection)
                call_date = date(2026, 10, 1)
                engine = WriteEngine(store, BusinessClock(call_date),
                                     semantic_queue=outbox)
                candidate = MemoryCandidate(
                    candidate_id="fresh-1", target="profile_fact",
                    canonical_key="need.color", value="đen",
                    proposed_confirmation=ConfirmationStatus.STATED,
                    provenance=Provenance(
                        source_kind=SourceKind.CUSTOMER_UTTERANCE,
                        source_session_ref="sess-1", source_turn_ref="t1",
                        source_text="Chị lấy màu đen nhé."),
                    times=BusinessTime(occurred_at=call_date, observed_at=call_date,
                                       effective_at=call_date, recorded_at=call_date),
                    actor_kind="customer")
                result = engine.write_turn(
                    candidates=[candidate],
                    subject=SessionSubject(status="resolved", customer_ref=CUSTOMER),
                    source=TurnSource(business_session_ref="sess-1",
                                      source_turn_ref="t1", call_date=call_date,
                                      btc_call_ref="call_1"))

                self.assertTrue(result.receipts, "the atomic write landed")
                self.assertTrue(result.queued_semantic, "and queued its sync")

                gateway = RecordingGateway()
                drained = BatchWorker(outbox, gateway).drain()
                self.assertEqual(sum(batch.added for batch in drained), 1)
                self.assertEqual(len(gateway.memories), 1)
                self.assertEqual(outbox.refs_for(CUSTOMER)[0].sync_status, "current")


if __name__ == "__main__":
    unittest.main()
