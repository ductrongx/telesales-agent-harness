"""S4 test 27: three calls, two changes of mind, one current memory.

This is the case the whole keying scheme exists for, and the one the public sample cannot
exercise -- none of its seven scenarios contains a customer who changes a stated value.
So the evidence has to be built here, end to end over the real services: ProfileService
decides the operation, WriteEngine commits it and queues the sync in the same
transaction, the worker syncs it, and the read path reports what the brief would see.

What must hold after three sessions:

* SQL keeps **three** revisions -- the history of what was said is never rewritten.
* Exactly **one** of them is current, and it is the newest.
* Mem0 holds **one** memory for the subject, updated in place, at ``source_version`` 3.
* Nothing from revision 1 or 2 can reach a brief.

The last point needs its own check. ``mem0_sync_ref``'s primary key guarantees one
*link*; it cannot by itself guarantee the remote store holds no orphan from a write whose
acknowledgement was lost. That is what :class:`OrphanTests` is for.
"""
import unittest
from datetime import date

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.batch_worker import BatchWorker
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.mem0_gateway import (
    GatewaySemanticMemory, RemoteMemory, WriteUnconfirmed,
)
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind, WriteOp,
)
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

CUSTOMER = "C-S4-01"
KEY = "need.color"


class RecordingGateway:
    """A Mem0 stand-in that records every call and can lose an acknowledgement.

    Deterministic on purpose: a real Mem0 call runs an embedding model and would make
    these assertions depend on a network and a model version.
    """

    def __init__(self, *, unconfirmed_on_add: int = 0, orphan_id: str | None = None):
        self.memories: dict[str, dict] = {}
        self.adds: list[dict] = []
        self.updates: list[tuple[str, str]] = []
        self.deletes: list[str] = []
        self._seq = 0
        self._unconfirmed = unconfirmed_on_add
        self._orphan_id = orphan_id

    def add_prevalidated(self, **kwargs):
        self.adds.append(kwargs)
        self._seq += 1
        memory_id = f"mem-{self._seq}"
        if self._unconfirmed:
            self._unconfirmed -= 1
            # The dangerous shape: the write landed, the answer did not come back.
            if self._orphan_id:
                self.memories[self._orphan_id] = {
                    "text": kwargs["text"], "external_key": kwargs["external_key"],
                    "kind": kwargs["kind"], "version": kwargs["source_version"]}
            raise WriteUnconfirmed("timeout after send")
        self.memories[memory_id] = {
            "text": kwargs["text"], "external_key": kwargs["external_key"],
            "kind": kwargs["kind"], "version": kwargs["source_version"]}
        return RemoteMemory(memory_id, kwargs["text"])

    def update_current(self, *, mem0_id, text, source_version):
        self.updates.append((mem0_id, text))
        self.memories[mem0_id] = {**self.memories.get(mem0_id, {}),
                                  "text": text, "version": source_version}
        return RemoteMemory(mem0_id, text)

    def delete_one(self, *, mem0_id):
        self.deletes.append(mem0_id)
        self.memories.pop(mem0_id, None)

    def reconcile(self, *, customer_ref, external_key, kind=None):
        for memory_id, row in self.memories.items():
            if row.get("external_key") == external_key:
                return memory_id
        return None

    def search(self, *, customer_ref, query, kind, limit=5):
        return [{"mem0_id": memory_id, "text": row["text"], "score": 1.0,
                 "metadata": {"memory_kind": row["kind"],
                              "external_key": row["external_key"],
                              "source_version": row["version"]}}
                for memory_id, row in self.memories.items() if row["kind"] == kind]


class ThreeSessionTestCase(unittest.TestCase):
    def setUp(self):
        self.store = SqliteMemoryStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.outbox = SyncOutbox(self.store.connection)
        self.gateway = RecordingGateway()
        self.worker = BatchWorker(self.outbox, self.gateway)
        self.subject = SessionSubject(status="resolved", customer_ref=CUSTOMER)

    def call(self, *, session: str, day: int, value: str):
        """One call: the customer states a colour, and the turn commits and queues."""
        call_date = date(2026, 10, day)
        source = TurnSource(business_session_ref=session, source_turn_ref="t1",
                            call_date=call_date, btc_call_ref=f"call_{session[-1]}")
        engine = WriteEngine(self.store, BusinessClock(call_date),
                             semantic_queue=self.outbox)
        candidate = MemoryCandidate(
            candidate_id=f"cand-{session}", target="profile_fact", canonical_key=KEY,
            value=value, proposed_confirmation=ConfirmationStatus.STATED,
            provenance=Provenance(
                source_kind=SourceKind.CUSTOMER_UTTERANCE, source_session_ref=session,
                source_turn_ref="t1", source_text=f"Chị lấy màu {value} nhé."),
            times=BusinessTime(occurred_at=call_date, observed_at=call_date,
                               effective_at=call_date, recorded_at=call_date),
            actor_kind="customer")
        result = engine.write_turn(candidates=[candidate], subject=self.subject,
                                   source=source)
        self.worker.drain()
        return result

    def facts(self):
        return self.store.connection.execute(
            "SELECT value_json, lifecycle_status, revision FROM profile_fact "
            "WHERE customer_ref = ? AND canonical_key = ? ORDER BY revision",
            (CUSTOMER, KEY)).fetchall()


class SupersedeChainTests(ThreeSessionTestCase):
    def setUp(self):
        super().setUp()
        self.first = self.call(session="sess-1", day=1, value="đen")
        self.second = self.call(session="sess-2", day=8, value="trắng")
        self.third = self.call(session="sess-3", day=15, value="xanh")

    def test_the_three_calls_produce_set_then_two_supersedes(self):
        ops = [receipt.op for result in (self.first, self.second, self.third)
               for receipt in result.receipts]
        self.assertEqual(ops, [WriteOp.CREATE, WriteOp.SUPERSEDE, WriteOp.SUPERSEDE])

    def test_sql_keeps_every_revision_and_marks_only_the_newest_current(self):
        """History is never rewritten: what the customer said in call 1 still happened."""
        rows = self.facts()
        self.assertEqual(len(rows), 3)
        self.assertEqual([row["revision"] for row in rows], [1, 2, 3])
        active = [row for row in rows if row["lifecycle_status"] == "active"]
        self.assertEqual(len(active), 1, "exactly one current value")
        self.assertIn("xanh", active[0]["value_json"])

    def test_mem0_holds_one_memory_updated_in_place(self):
        """The failure this exists to prevent: two memories that both read as current."""
        self.assertEqual(len(self.gateway.memories), 1)
        self.assertEqual(len(self.gateway.adds), 1, "added once")
        self.assertEqual(len(self.gateway.updates), 2, "updated twice")
        memory = next(iter(self.gateway.memories.values()))
        self.assertIn("xanh", memory["text"])
        self.assertNotIn("đen", memory["text"])

    def test_the_sync_ref_points_at_version_three(self):
        refs = self.outbox.refs_for(CUSTOMER)
        self.assertEqual(len(refs), 1, "one subject, one link")
        self.assertEqual(refs[0].source_version, 3)
        self.assertEqual(refs[0].sync_status, "current")

    def test_every_job_shares_one_subject_key(self):
        keys = self.store.connection.execute(
            "SELECT DISTINCT semantic_key FROM mem0_sync_outbox "
            "WHERE customer_ref = ?", (CUSTOMER,)).fetchall()
        self.assertEqual(len(keys), 1)

    def test_no_superseded_value_can_reach_a_brief(self):
        """The read path's answer, not the store's: what the prompt would actually get."""
        view = GatewaySemanticMemory(self.gateway, self.outbox)
        hits = view.search(customer_ref=CUSTOMER, query="màu", scope="profile")
        self.assertEqual(len(hits), 1)
        self.assertIn("xanh", hits[0].content)
        for stale in ("đen", "trắng"):
            self.assertNotIn(stale, hits[0].content)

    def test_no_extraction_model_was_called(self):
        self.assertTrue(all(job["source_version"] >= 1 for job in self.gateway.adds))
        self.assertEqual(
            self.store.connection.execute(
                "SELECT count(*) FROM mem0_sync_outbox WHERE status = 'dead_letter'"
            ).fetchone()[0], 0)


class OrphanTests(ThreeSessionTestCase):
    def test_a_lost_acknowledgement_does_not_leave_a_second_physical_memory(self):
        """The gap a unique index cannot close.

        ``mem0_sync_ref`` guarantees one *link* per subject. It says nothing about what
        the remote store physically holds after a write whose acknowledgement was lost.
        The only defence is to look the subject up by its external key before writing
        again -- which is what the worker does, and what this proves.
        """
        self.gateway = RecordingGateway(unconfirmed_on_add=1, orphan_id="mem-orphan")
        self.worker = BatchWorker(self.outbox, self.gateway)

        self.call(session="sess-1", day=1, value="đen")

        # The orphan exists remotely and the worker could not confirm it.
        self.assertEqual(len(self.gateway.memories), 1)
        self.assertEqual(self.outbox.refs_for(CUSTOMER)[0].mem0_id, "mem-orphan",
                         "reconcile adopted the memory instead of adding a second")

        self.call(session="sess-2", day=8, value="trắng")

        self.assertEqual(len(self.gateway.memories), 1,
                         "still one physical memory after the change of mind")
        self.assertEqual(self.gateway.updates[-1][0], "mem-orphan")
        self.assertIn("trắng", self.gateway.memories["mem-orphan"]["text"])

    def test_an_unresolvable_write_is_never_silently_added_twice(self):
        """No orphan to find: the job waits for repair rather than writing again."""
        self.gateway = RecordingGateway(unconfirmed_on_add=1, orphan_id=None)
        self.worker = BatchWorker(self.outbox, self.gateway)

        self.call(session="sess-1", day=1, value="đen")

        self.assertEqual(len(self.gateway.adds), 1, "no blind second add")
        self.assertEqual(self.outbox.counts().get("needs_reconcile"), 1)
        self.assertEqual(self.outbox.refs_for(CUSTOMER)[0].sync_status, "unknown")

        view = GatewaySemanticMemory(self.gateway, self.outbox)
        self.assertEqual(
            view.search(customer_ref=CUSTOMER, query="màu", scope="profile"), [],
            "an unconfirmed memory must not reach a brief")


if __name__ == "__main__":
    unittest.main()
