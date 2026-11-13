"""The invariants SyncOutbox must hold, re-derived rather than inherited.

The predecessor of this module was rewritten by someone else and those edits were lost
before they were committed. Its tests were ported with their assertions intact, but a
ported test only proves the behaviour someone already thought to check. This file states
the properties the outbox must have, from the table definition outwards, so the review
asked for has something to read rather than a diff of a file that no longer exists.

Five properties, each with a failure that is silent if it is not checked:

1. A subject has one key, whatever its value -- otherwise a change of mind adds instead
   of replacing.
2. A job is durable or absent, never half -- otherwise a crash loses work silently.
3. Only the newest version of a subject is claimable -- otherwise an old value overwrites
   a new one.
4. A terminal job is never claimed again -- otherwise a completed write repeats.
5. A constraint violation surfaces -- otherwise an invalid job is reported as a duplicate
   and disappears.
"""
import sqlite3
import unittest
from datetime import datetime, timedelta

from ecommerce_callcenter_agent.memory.outbox import (
    CANCELLED, DEAD_LETTER, DONE, MAX_ATTEMPTS, SyncOutbox, external_key, job_id,
    semantic_key,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

SUBJECT = dict(customer_ref="C1", kind="profile", scope="product:SKU-1",
               subject_ref="SKU-1", canonical_key="need.color")


class KeyTests(unittest.TestCase):
    """Property 1: the key identifies the subject, never the value."""

    def test_the_value_cannot_influence_the_subject_key(self):
        self.assertEqual(semantic_key(**SUBJECT), semantic_key(**SUBJECT))

    def test_each_component_of_the_subject_changes_the_key(self):
        base = semantic_key(**SUBJECT)
        for field, other in (("customer_ref", "C2"), ("kind", "episodic"),
                             ("scope", "product:SKU-2"), ("subject_ref", "SKU-2"),
                             ("canonical_key", "need.budget_vnd")):
            with self.subTest(field=field):
                self.assertNotEqual(base, semantic_key(**{**SUBJECT, field: other}))

    def test_the_readable_key_carries_the_subject_and_no_value(self):
        readable = external_key(**SUBJECT)
        self.assertIn("need.color", readable)
        self.assertIn("SKU-1", readable)
        for value in ("đen", "trắng", "xanh"):
            self.assertNotIn(value, readable)

    def test_a_job_id_separates_versions_of_one_subject(self):
        key = semantic_key(**SUBJECT)
        first = job_id(customer_ref="C1", kind="profile", source_event_id="op-1",
                       source_version=1, key=key)
        same = job_id(customer_ref="C1", kind="profile", source_event_id="op-1",
                      source_version=1, key=key)
        newer = job_id(customer_ref="C1", kind="profile", source_event_id="op-2",
                       source_version=2, key=key)
        self.assertEqual(first, same, "a replay is the same job")
        self.assertNotEqual(first, newer, "a new version is a new job")


class OutboxTestCase(unittest.TestCase):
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


class DurabilityTests(OutboxTestCase):
    """Property 2: a job is durable or absent."""

    def test_an_enqueue_outside_a_transaction_is_immediately_visible(self):
        self.queue()
        self.assertEqual(self.outbox.counts(), {"pending": 1})

    def test_a_rolled_back_turn_leaves_no_job(self):
        try:
            with self.store.transaction() as tx:
                self.queue(tx=tx)
                raise RuntimeError("turn failed")
        except RuntimeError:
            pass
        self.assertEqual(self.outbox.counts(), {})

    def test_a_handle_from_another_connection_is_refused(self):
        other = SqliteMemoryStore(":memory:")
        self.addCleanup(other.close)
        with self.assertRaises(ValueError):
            self.queue(tx=other.connection)

    def test_a_handle_with_no_open_transaction_is_refused(self):
        """A handle that is not inside a transaction would commit on its own, which is
        the lost-job window this design closes.
        """
        with self.assertRaises(ValueError):
            self.queue(tx=self.store.connection)


class VersionTests(OutboxTestCase):
    """Property 3: only the newest version of a subject survives to be claimed."""

    def test_a_newer_version_cancels_the_older_unstarted_job(self):
        self.queue(version=1)
        self.queue(version=2, event="op-2", text="trắng")
        counts = self.outbox.counts()
        self.assertEqual(counts.get(CANCELLED), 1)
        self.assertEqual(counts.get("pending"), 1)
        self.assertEqual([job.source_version for job in self.outbox.claim()], [2])

    def test_an_older_version_arriving_late_does_not_cancel_the_newer_one(self):
        """Out-of-order arrival must not let the past overwrite the present."""
        self.queue(version=3, event="op-3", text="xanh")
        self.queue(version=1, event="op-1", text="đen")
        versions = sorted(job.source_version for job in self.outbox.claim())
        self.assertIn(3, versions, "the newest is still claimable")

    def test_a_finished_version_is_not_cancelled_by_a_newer_one(self):
        """History of what was synced must survive, or a replay cannot be explained."""
        self.queue(version=1)
        jobs = self.outbox.claim()
        self.outbox.finish([job.job_id for job in jobs])
        self.queue(version=2, event="op-2", text="trắng")
        self.assertEqual(self.outbox.counts().get(DONE), 1)


class TerminalTests(OutboxTestCase):
    """Property 4: terminal means terminal."""

    def test_a_finished_job_is_never_claimed_again(self):
        self.queue()
        self.outbox.finish([job.job_id for job in self.outbox.claim()])
        self.assertEqual(self.outbox.claim(), [])

    def test_a_cancelled_job_is_never_claimed_again(self):
        self.queue()
        self.outbox.cancel([job.job_id for job in self.outbox.claim()], "tombstone")
        self.assertEqual(self.outbox.claim(), [])

    def test_retries_stop_at_the_bound_and_stay_as_evidence(self):
        self.queue()
        for _ in range(MAX_ATTEMPTS):
            jobs = self.outbox.claim()
            if not jobs:
                break
            self.outbox.fail([job.job_id for job in jobs], "boom")
            self.store.connection.execute(
                "UPDATE mem0_sync_outbox SET next_retry_at = NULL")
        self.assertEqual(self.outbox.counts().get(DEAD_LETTER), 1)
        self.assertEqual(self.outbox.claim(), [])
        self.assertTrue(self.outbox.stuck())

    def test_a_backoff_that_has_not_elapsed_is_not_claimable(self):
        self.queue()
        self.outbox.fail([job.job_id for job in self.outbox.claim()], "boom")
        self.assertEqual(self.outbox.claim(), [], "waiting out the backoff")
        later = datetime.now() + timedelta(hours=1)
        self.assertEqual(len(self.outbox.claim(now=later)), 1)

    def test_an_expired_lease_returns_the_job_whatever_stage_it_died_in(self):
        from ecommerce_callcenter_agent.memory.outbox import SYNCING

        self.queue()
        jobs = self.outbox.claim()
        self.outbox.advance([job.job_id for job in jobs], SYNCING)
        self.assertEqual(self.outbox.claim(), [])
        later = datetime.now() + timedelta(hours=2)
        recovered = self.outbox.claim(now=later)
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].status, SYNCING,
                         "the stage it died in is still readable")


class ConstraintTests(OutboxTestCase):
    """Property 5: an invalid job surfaces instead of looking like a duplicate."""

    def test_an_invalid_kind_raises_rather_than_being_ignored(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.queue(kind="not_a_kind")

    def test_a_duplicate_returns_none_without_raising(self):
        self.assertTrue(self.queue())
        self.assertIsNone(self.queue())

    def test_one_subject_can_hold_only_one_current_ref(self):
        self.queue()
        job = self.outbox.claim()[0]
        self.outbox.record_ref(job=job, mem0_id="m1", sync_status="current")
        self.outbox.record_ref(job=job, mem0_id="m2", sync_status="current")
        refs = self.outbox.refs_for("C1")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].mem0_id, "m2", "the ref moved rather than multiplied")

    def test_one_remote_memory_cannot_serve_two_subjects(self):
        self.queue()
        first = self.outbox.claim()[0]
        self.outbox.record_ref(job=first, mem0_id="m1", sync_status="current")
        self.queue(canonical_key="need.budget_vnd", event="op-b")
        second = self.outbox.claim()[0]
        with self.assertRaises(sqlite3.IntegrityError):
            self.outbox.record_ref(job=second, mem0_id="m1", sync_status="current")


class ClaimScopeTests(OutboxTestCase):
    def test_a_claim_never_mixes_customers(self):
        self.queue()
        self.queue(customer_ref="C2", event="op-2")
        self.assertEqual(len({job.customer_ref for job in self.outbox.claim()}), 1)

    def test_a_claim_inside_an_open_transaction_is_refused(self):
        """A worker claiming inside the writer's transaction would lease jobs that are
        not durable yet and hold the write lock across a network call.
        """
        self.queue()
        with self.store.transaction():
            with self.assertRaises(RuntimeError):
                self.outbox.claim()


if __name__ == "__main__":
    unittest.main()
