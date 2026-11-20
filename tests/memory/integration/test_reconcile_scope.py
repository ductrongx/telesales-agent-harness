"""A clean-checkout reproducibility check for the memory store.

A fresh database, every migration applied in order, then a real atomic write. It exists
because a committed ``sqlite_store`` once depended on a migration that had never been
committed -- green on a developer's already-migrated database, broken on a clean checkout.
"""
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, ConfirmationStatus, MemoryCandidate, Provenance, SourceKind,
)
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import (
    MIGRATIONS_DIR, SUPPORTED_SCHEMA_VERSION, SqliteMemoryStore,
)

CUSTOMER = "C-REC"


class CleanCheckoutTests(unittest.TestCase):
    """Reproducibility: a fresh database must reach a working system on its own."""

    def test_every_migration_is_present_and_numbered_once(self):
        versions = [int(path.name.split("_", 1)[0])
                    for path in sorted(MIGRATIONS_DIR.glob("*.sql"))]
        self.assertEqual(versions, sorted(versions))
        self.assertEqual(len(versions), len(set(versions)),
                         "two migrations sharing a version collide on apply")
        self.assertEqual(max(versions), SUPPORTED_SCHEMA_VERSION)

    def test_a_fresh_database_migrates_and_writes(self):
        """The check that would have caught the uncommitted migration.

        A developer's database is already migrated, so a missing migration file is
        invisible there. This builds one from nothing and then does real work on it.
        """
        with TemporaryDirectory() as folder:
            path = Path(folder) / "fresh.sqlite3"
            with SqliteMemoryStore(path) as store:
                self.assertEqual(store.schema_version(), 0, "nothing applied yet")
                self.assertEqual(store.migrate(), SUPPORTED_SCHEMA_VERSION)

                call_date = date(2026, 10, 1)
                engine = WriteEngine(store, BusinessClock(call_date))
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


if __name__ == "__main__":
    unittest.main()
