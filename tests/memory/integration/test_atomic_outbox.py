"""S1.2 acceptance tests: real on-disk SQLite, separate reader and reopened writer."""
import tempfile
import sqlite3
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from tests.memory.integration.test_semantic_enqueue import EnqueueTestCase, CALL_DATE
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.extraction import candidate_from_speech_event
from ecommerce_callcenter_agent.memory.outbox import SyncOutbox
from ecommerce_callcenter_agent.memory.models import EventKind
from ecommerce_callcenter_agent.memory.projections import memory_writes_from
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import (
    SqliteMemoryStore, CommitOutcomeUnknown, IdempotencyConflict, ReconciliationRequired,
)


class AtomicOutboxTests(EnqueueTestCase):
    def setUp(self):
        self.subject = SessionSubject(status='resolved', customer_ref='cust-1')
        self.source = TurnSource(business_session_ref='sess-1', source_turn_ref='t1',
                                 call_date=CALL_DATE, btc_call_ref='call_1')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'memory.sqlite3'
        self.reopen()
        self.episode, _ = self.engine.episodes.open(
            episode_id='ep', customer_ref=self.subject.customer_ref,
            business_session_ref=self.source.business_session_ref,
            channel='hotline', operation_id='open')
        self.event = candidate_from_speech_event(kind=EventKind.OBJECTION,
            text='Giá cao', payload={'statement': 'Giá cao'},
            source=self.source, turn_id='t1')

    def reopen(self):
        self.store = SqliteMemoryStore(self.path)
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.queue = SyncOutbox(self.store.connection)
        self.engine = WriteEngine(self.store, BusinessClock(CALL_DATE), semantic_queue=self.queue)

    def write(self, candidates=None, subject=None):
        return self.engine.write_turn(candidates=candidates or [self.event],
            subject=subject or self.subject, source=self.source, episode=self.episode)

    def counts(self):
        return tuple(self.store.connection.execute('SELECT count(*) FROM ' + table).fetchone()[0]
                     for table in ('episode_event', 'mem0_sync_outbox'))

    def test_commit_replay_and_restart(self):
        first = self.write()
        self.store.close()
        self.reopen()
        replay = self.write()
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(first.receipts[0], replay.outcomes[0].receipt)
        self.assertEqual(replay.receipts, ())  # no duplicate BTC mutation
        self.assertEqual(len(self.queue.claim()), 1)

    def test_btc_projection_uses_committed_receipts_without_duplicate_mutations(self):
        first = self.write([self.fact()])
        writes = memory_writes_from(self.store, first.receipts)
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0]['customer_id'], self.subject.customer_ref)
        self.assertEqual(writes[0]['value'], 25)
        replay = self.write([self.fact()])
        self.assertEqual(memory_writes_from(self.store, replay.receipts), [])

    def test_same_id_different_payload_conflicts(self):
        self.write()
        with self.assertRaises(IdempotencyConflict):
            self.write([self.event.model_copy(update={'payload': {'statement': 'Giá thấp'}})])
        self.assertEqual(self.counts(), (1, 1))

    def test_fingerprint_ignores_audit_time_but_preserves_nested_business_payload(self):
        candidate = self.event.model_copy(update={
            'payload': {'statement': 'Giá cao', 'recorded_at': 'business-value'}})
        self.write([candidate])
        retry = candidate.model_copy(update={'times': candidate.times.model_copy(
            update={'recorded_at': datetime(2026, 11, 13)})})
        self.assertTrue(self.write([retry]).outcomes[0].replayed)
        with self.assertRaises(IdempotencyConflict):
            self.write([candidate.model_copy(update={
                'payload': {'statement': 'Giá cao', 'recorded_at': 'changed'}})])
        self.assertEqual(self.counts(), (1, 1))

    def test_invalid_replacement_payload_still_conflicts_with_committed_key(self):
        self.write([self.fact()])
        with self.assertRaises(IdempotencyConflict):
            self.write([self.fact(key='unknown.key')])
        self.assertEqual(self.store.connection.execute(
            'SELECT count(*) FROM admission_audit').fetchone()[0], 0)

    def test_queue_failure_rolls_back_fact_event_evidence_audit_and_ledger(self):
        rejected = self.fact(key='unknown.key')
        original = self.queue.enqueue
        def fail_second(**kwargs):
            if kwargs['kind'] == 'episodic':
                raise OSError('disk full')
            return original(**kwargs)
        with patch.object(self.queue, 'enqueue', side_effect=fail_second):
            with self.assertRaises(OSError):
                self.write([rejected, self.fact(), self.event])
        self.assertEqual(self.counts(), (0, 0))
        for table in ('profile_fact', 'evidence_ref', 'admission_audit'):
            self.assertEqual(self.store.connection.execute('SELECT count(*) FROM ' + table).fetchone()[0], 0)
        self.assertEqual(self.store.find_operations('sess-1|t1'), ())
        self.assertEqual(self.store.load_write_projections(('sess-1|t1|1',)), ())

    def test_domain_failure_rolls_back_prior_candidate(self):
        with patch.object(self.store, '_apply_event', side_effect=OSError('domain failure')):
            with self.assertRaises(OSError):
                self.write([self.fact(), self.event])
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.store.find_operations('sess-1|t1'), ())

    def test_ledger_or_audit_failure_rolls_back_prior_candidate(self):
        original = self.store._insert_ledger
        def fail_second(receipt, command):
            if command.event is not None:
                raise OSError('ledger failed')
            return original(receipt, command)
        with patch.object(self.store, '_insert_ledger', side_effect=fail_second):
            with self.assertRaises(OSError):
                self.write([self.fact(), self.event])
        with patch.object(self.store, 'record_admission', side_effect=OSError('audit failed')):
            with self.assertRaises(OSError):
                self.write([self.fact(), self.fact(key='unknown.key')])
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.store.find_operations('sess-1|t1'), ())
        for table in ('profile_fact', 'evidence_ref', 'admission_audit'):
            self.assertEqual(self.store.connection.execute(
                'SELECT count(*) FROM ' + table).fetchone()[0], 0)

    def test_queue_constraint_error_is_not_treated_as_duplicate(self):
        original = self.queue.enqueue
        def invalid(**kwargs):
            return original(**{**kwargs, 'kind': 'invalid'})
        with patch.object(self.queue, 'enqueue', side_effect=invalid):
            with self.assertRaises(sqlite3.IntegrityError):
                self.write()
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.store.find_operations('sess-1|t1'), ())

    def test_uncommitted_job_invisible_to_other_connection_and_worker(self):
        reader = SqliteMemoryStore(self.path)
        self.addCleanup(reader.close)
        original = self.queue.enqueue
        def observe(**kwargs):
            result = original(**kwargs)
            self.assertEqual(reader.connection.execute(
                'SELECT count(*) FROM mem0_sync_outbox').fetchone()[0], 0)
            with self.assertRaises(RuntimeError):
                self.queue.claim()
            return result
        with patch.object(self.queue, 'enqueue', side_effect=observe):
            self.write()
        self.assertEqual(len(SyncOutbox(reader.connection).claim()), 1)

    def test_crash_before_commit_reopens_empty(self):
        def disconnect():
            self.store.connection.close()
            raise ConnectionError('lost before COMMIT')
        with patch.object(self.store, '_commit_transaction', side_effect=disconnect):
            with self.assertRaises(CommitOutcomeUnknown):
                self.write()
        self.reopen()
        self.assertEqual(self.counts(), (0, 0))
        self.assertIsNone(self.store.receipt_for('sess-1|t1|0'))
        self.write()
        self.assertEqual(self.counts(), (1, 1))

    def test_commit_succeeded_but_ack_lost_reconciles_on_restart(self):
        def lost_ack():
            self.store.connection.execute('COMMIT')
            raise ConnectionError('lost ack')
        with patch.object(self.store, '_commit_transaction', side_effect=lost_ack):
            with self.assertRaises(CommitOutcomeUnknown):
                self.write()
        with self.assertRaises(CommitOutcomeUnknown):
            self.write()
        self.reopen()
        replay = self.write()
        self.assertEqual(self.counts(), (1, 1))
        self.assertTrue(replay.outcomes[0].committed)
        self.assertEqual(len(self.store.find_operations('sess-1|t1')), 1)

    def test_unreadable_receipt_keeps_outcome_unknown_and_does_not_retry_write(self):
        self.write()
        self.store.close()
        self.reopen()
        with patch.object(self.store, 'receipt_for',
                          side_effect=sqlite3.OperationalError('disk unavailable')):
            with self.assertRaises(CommitOutcomeUnknown):
                self.write()
        self.assertEqual(self.counts(), (1, 1))
        self.assertTrue(self.write().outcomes[0].replayed)

    def test_replay_preserves_ledger_status_instead_of_inventing_success(self):
        self.write()
        # Matched by prefix rather than by a literal "...|0": the trailing part is now
        # the candidate's content-addressed id, not its position in the turn, because a
        # positional id pointed at a different payload whenever entity order changed.
        self.store.connection.execute(
            "UPDATE operation_ledger SET commit_status='unknown' "
            "WHERE operation_id LIKE 'sess-1|t1|%'")
        result = self.write()
        self.assertFalse(result.outcomes[0].committed)
        self.assertEqual(result.outcomes[0].receipt.commit_status, 'unknown')
        self.assertEqual(result.receipts, ())
        self.assertEqual(self.counts(), (1, 1))

    def test_legacy_null_fingerprint_requires_reconciliation(self):
        self.write()
        self.store.connection.execute("UPDATE operation_ledger SET payload_fingerprint=NULL")
        with self.assertRaises(ReconciliationRequired):
            self.write()
        self.assertEqual(self.counts(), (1, 1))

    def test_unverified_and_ambiguous_have_no_private_writes(self):
        for status in ('unresolved', 'ambiguous'):
            result = self.write(subject=SessionSubject(status=status))
            self.assertEqual(result.receipts, ())
            self.assertEqual(self.counts(), (0, 0))

    def test_separate_queue_connection_is_rejected(self):
        other = SqliteMemoryStore(self.path)
        self.addCleanup(other.close)
        self.engine._queue = SyncOutbox(other.connection)
        with self.assertRaises(ValueError):
            self.write()
        self.assertEqual(self.counts(), (0, 0))

    def test_episode_of_another_customer_cannot_feed_subjects_queue(self):
        with self.assertRaises(ValueError):
            self.write(subject=SessionSubject(status='resolved', customer_ref='cust-2'))
        self.assertEqual(self.counts(), (0, 0))

    def test_tx_enqueue_requires_active_matching_connection(self):
        kwargs = dict(customer_ref='cust-1', kind='profile', source_event_id='op-x',
                      source_version=1, payload={'op': 'set', 'text': 'test'},
                      canonical_key='trait.size')
        with self.assertRaises(ValueError):
            self.queue.enqueue(tx=self.store.connection, **kwargs)
        with self.assertRaises(OSError):
            with self.store.transaction() as tx:
                self.queue.enqueue(tx=tx, **kwargs)
                raise OSError('rollback')
        self.assertEqual(self.counts(), (0, 0))
