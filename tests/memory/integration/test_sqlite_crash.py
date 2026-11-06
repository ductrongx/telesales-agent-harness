"""Durability and crash-safety across a real process boundary.

The tests in ``test_sqlite_store`` close and reopen a store, which proves the data reached the
file. They cannot prove what a *killed* process leaves behind: a context manager that rolls
back on exception never runs when the process is shot. So these tests spawn children.

They are slower than the rest of the suite by an order of magnitude, which is why they live in
their own module: the properties are worth the seconds, and nothing else here needs them.
"""
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SRC = PROJECT_ROOT / "src"

WRITER = '''
import sys
from datetime import date, datetime
sys.path.insert(0, {src!r})
from ecommerce_callcenter_agent.memory.models import ProfileFact, WriteOp
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.memory.store import WriteCommand

store = SqliteMemoryStore({path!r})
store.migrate()
fact = ProfileFact.model_validate({{
    "fact_id": "fact-child", "customer_ref": "cust-001",
    "canonical_key": "trait.room_area_m2", "btc_export_key": "room_area_m2",
    "value": 22, "value_type": "integer", "confirmation_status": "confirmed",
    "lifecycle_status": "active",
    "provenance": {{"source_kind": "customer_utterance",
                   "source_session_ref": "sess-001", "source_turn_ref": "turn3"}},
    "times": {{"occurred_at": "2026-10-15", "observed_at": "2026-10-15",
              "effective_at": "2026-10-15"}},
    "valid_until": "2027-10-15", "revision": 1, "privacy_class": "storable",
    "retention_policy": "ttl", "write_key": "wk-child", "registry_version": 1}})
receipt = store.apply(WriteCommand(
    operation_id="op-child", op=WriteOp.CREATE, customer_ref="cust-001",
    write_key="wk-child", profile_fact=fact))
print(receipt.commit_status)
store.close()
'''

# Opens a write transaction, announces it, and then waits to be killed. The write is real and
# uncommitted, which is the state a crash has to be safe against.
CRASHER = '''
import sys, time
sys.path.insert(0, {src!r})
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

store = SqliteMemoryStore({path!r})
store._conn.execute("BEGIN IMMEDIATE")
store._conn.execute(
    "INSERT INTO evidence_ref (evidence_id, source_system, source_session_ref, "
    "verification_status, retention_class, recorded_at) "
    "VALUES ('ev-doomed', 'conversation', 'sess-001', 'verified', 'standard', '2026-10-15')")
print("in_transaction", flush=True)
time.sleep(60)
'''


class CrashSafetyTests(unittest.TestCase):
    def setUp(self):
        # ignore_cleanup_errors because these tests kill a process that holds the database
        # file on purpose. Windows releases the handle a moment after the process dies, so
        # the directory removal can lose a race it has no reason to win: the assertions have
        # already run, and a lingering handle from a process we shot is not a leak worth
        # failing a suite over. Our own connections are still closed explicitly below.
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "memory.sqlite3"

    def run_script(self, template: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-c", template.format(src=str(SRC), path=str(self.path))],
            capture_output=True, text=True, timeout=120)

    def test_what_one_process_writes_another_process_reads(self):
        """The milestone for this layer, demonstrated rather than asserted in-process."""
        written = self.run_script(WRITER)
        self.assertEqual(written.returncode, 0, written.stderr)
        self.assertIn("committed", written.stdout)

        from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
        from ecommerce_callcenter_agent.memory.store import ProfileQuery
        from datetime import date

        store = SqliteMemoryStore(self.path)
        self.addCleanup(store.close)
        facts = store.load_profile(ProfileQuery(customer_ref="cust-001",
                                                 call_date=date(2026, 10, 15)))
        self.assertEqual([f.value for f in facts], [22])
        self.assertEqual(store.receipt_for("op-child").record_id, "fact-child")

    def test_a_process_killed_mid_transaction_leaves_nothing_behind(self):
        """No partial write, and the file is still usable by the next process."""
        from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

        bootstrap = SqliteMemoryStore(self.path)
        bootstrap.migrate()
        bootstrap.close()

        child = subprocess.Popen(
            [sys.executable, "-c", CRASHER.format(src=str(SRC), path=str(self.path))],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "in_transaction")
            child.kill()
        finally:
            child.wait(timeout=30)
            child.stdout.close()

        survivor = SqliteMemoryStore(self.path)
        self.addCleanup(survivor.close)
        self.assertEqual(
            survivor._conn.execute("SELECT count(*) FROM evidence_ref").fetchone()[0], 0)
        self.assertEqual(
            survivor._conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_a_second_writer_waits_rather_than_failing_immediately(self):
        """``busy_timeout`` is what turns a contended write into a wait instead of an error."""
        from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

        bootstrap = SqliteMemoryStore(self.path)
        bootstrap.migrate()
        bootstrap.close()

        holder = subprocess.Popen(
            [sys.executable, "-c", CRASHER.format(src=str(SRC), path=str(self.path))],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "in_transaction")
            waiting = SqliteMemoryStore(self.path, busy_timeout_ms=400)
            self.addCleanup(waiting.close)
            started = time.monotonic()
            with self.assertRaises(Exception):
                waiting._conn.execute("BEGIN IMMEDIATE")
            # It waited for roughly the timeout rather than giving up at once.
            self.assertGreaterEqual(time.monotonic() - started, 0.3)
        finally:
            holder.kill()
            holder.wait(timeout=30)
            holder.stdout.close()

    def test_a_reader_is_not_blocked_by_an_open_writer(self):
        """This is the reason for WAL: recall must not stall behind a consolidation write."""
        from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

        bootstrap = SqliteMemoryStore(self.path)
        bootstrap.migrate()
        bootstrap.close()

        holder = subprocess.Popen(
            [sys.executable, "-c", CRASHER.format(src=str(SRC), path=str(self.path))],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "in_transaction")
            reader = SqliteMemoryStore(self.path, busy_timeout_ms=200)
            self.addCleanup(reader.close)
            count = reader._conn.execute(
                "SELECT count(*) FROM evidence_ref").fetchone()[0]
            self.assertEqual(count, 0)  # the writer's row is not visible, and did not block
        finally:
            holder.kill()
            holder.wait(timeout=30)
            holder.stdout.close()


if __name__ == "__main__":
    unittest.main()
