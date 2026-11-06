"""Erasure you can prove, a contract that cannot drift, and one honest gap.

Three concerns, each of which was a hole rather than a nicety:

* **Erasure was incomplete.** The first version left evidence excerpts behind — rows holding
  a quote of what the customer said — and left the ledger naming them. Both are named by the
  design and neither was removed.
* **Nothing checked the store against its own contract.** ``MemoryStore`` is a Protocol, and
  a Protocol that nobody asserts against is a comment. A method added to the contract and not
  to the store, or added with a different signature, would be found by the first caller at
  runtime instead of here.
* **``lifecycle_status`` can be ``stale`` and nothing ever sets it.** That is deliberate —
  freshness is a read-time question — but it leaves a column that looks authoritative and is
  not, so the gap is tested rather than hidden.
"""
import inspect
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ecommerce_callcenter_agent.agent.memory import (
    MemoryServices, UNREACHABLE_COPIES, erase_customer,
)
from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    CloseMode, CommitStatus, ConfirmationStatus, EpisodeOutcome, MemoryCandidate,
    QuoteHistory, WriteOp,
)
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.memory.store import MemoryStore, WriteCommand

CALL_DATE = date(2026, 10, 15)
CUSTOMER = "C001"
OTHER = "C002"
SESSION = "sess-001"
SUMMARY = "Khách hỏi điều hòa cho phòng ngủ 22m2, đã báo giá, hẹn gọi lại sau."


class ContractTests(unittest.TestCase):
    """The Protocol, asserted rather than assumed."""

    def protocol_methods(self) -> dict[str, inspect.Signature]:
        return {
            name: inspect.signature(getattr(MemoryStore, name))
            for name, member in vars(MemoryStore).items()
            if callable(member) and not name.startswith("_")
        }

    def test_the_sqlite_store_implements_every_method_the_contract_declares(self):
        missing = sorted(name for name in self.protocol_methods()
                         if not callable(getattr(SqliteMemoryStore, name, None)))
        self.assertEqual(missing, [])

    def test_every_implemented_method_matches_the_declared_signature(self):
        """A contract whose signatures drift is a contract that lies about its callers."""
        for name, declared in self.protocol_methods().items():
            with self.subTest(method=name):
                actual = inspect.signature(getattr(SqliteMemoryStore, name))
                self.assertEqual(
                    list(declared.parameters), list(actual.parameters),
                    f"{name} parameters differ from the contract")

    def test_the_store_satisfies_the_runtime_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteMemoryStore(Path(tmp) / "m.sqlite3")
            try:
                store.migrate()
                self.assertIsInstance(store, MemoryStore)
            finally:
                # Closed inside the block: the directory is removed when it exits, and
                # Windows refuses to unlink a file a connection still holds open.
                store.close()

    def test_the_contract_declares_the_methods_the_services_actually_call(self):
        """Catches the other direction: a store method used but never contracted."""
        declared = set(self.protocol_methods())
        for required in ("load_profile", "load_episodes", "load_episode_by_session",
                         "next_event_seq", "record_orphan", "load_write_projections",
                         "find_operations", "sessions_for", "erasure_report",
                         "erase_customer", "apply", "receipt_for", "migrate"):
            with self.subTest(method=required):
                self.assertIn(required, declared)


class HardeningTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.clock = FixedClock(CALL_DATE)
        self.engine = WriteEngine(self.store, self.clock)
        self.services = MemoryServices(store=self.store)
        self._turns = 0

    def source(self, session=SESSION) -> TurnSource:
        self._turns += 1
        return TurnSource(business_session_ref=session,
                          source_turn_ref=f"turn{self._turns}", call_date=CALL_DATE,
                          btc_call_ref="call_1")

    def remember(self, key="trait.room_area_m2", value=22, *, customer=CUSTOMER,
                 session=SESSION, text="nhà em 22 mét vuông"):
        source = self.source(session)
        candidate = MemoryCandidate(
            candidate_id=f"cand-{source.source_turn_ref}-{key}", target="profile_fact",
            canonical_key=key, value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.speech(text), times=source.times(), actor_kind="customer")
        return self.engine.write_turn(
            candidates=[candidate],
            subject=SessionSubject(status="resolved", customer_ref=customer),
            source=source)

    def full_history(self, *, customer=CUSTOMER, session=SESSION):
        """One customer with a fact, an episode, a quote and an evidence excerpt."""
        episode, _ = self.engine.episodes.open(
            episode_id=f"ep-{session}", customer_ref=customer,
            business_session_ref=session, channel="hotline",
            operation_id=f"open-{session}", btc_call_ref="call_1")
        self.remember(customer=customer, session=session)
        self.store.apply(WriteCommand(
            operation_id=f"q-{session}", op=WriteOp.CREATE, customer_ref=customer,
            quote=QuoteHistory.model_validate({
                "quote_id": f"quote-{session}", "customer_ref": customer,
                "episode_id": episode.episode_id, "sku": "AC-9000",
                "price_quoted_vnd": 4_890_000, "promo_conditions": {},
                "quoted_on": CALL_DATE.isoformat(),
                "source_tool_trace": {"tool": "pricing.quote"},
                "delivery_evidence": {"turn_ref": "turn4",
                                      "source_text": "Giá 4.890.000đ ạ"}})))
        self.engine.episodes.close(
            episode=episode, close_mode=CloseMode.EXPLICIT,
            operation_id=f"close-{session}", summary_text=SUMMARY,
            outcome=EpisodeOutcome.HEN_GOI_LAI)
        return episode


class ErasureCompletenessTests(HardeningTestCase):
    def test_the_report_counts_what_is_attributable_before_and_after(self):
        self.full_history()
        before = self.store.erasure_report(CUSTOMER)
        for table in ("profile_fact", "episode", "quote_history", "evidence_ref",
                      "operation_ledger"):
            with self.subTest(table=table):
                self.assertGreater(before[table], 0, f"{table} should have rows to erase")

        self.store.erase_customer(CUSTOMER, "customer request")
        after = self.store.erasure_report(CUSTOMER)
        self.assertEqual(after, {name: 0 for name in after})

    def test_the_evidence_excerpt_is_removed_and_not_merely_orphaned(self):
        """An evidence row holds a quote of what the customer said."""
        self.full_history()
        quoted = self.store._conn.execute(
            "SELECT count(*) AS n FROM evidence_ref WHERE quote IS NOT NULL"
        ).fetchone()["n"]
        self.assertGreater(quoted, 0)

        self.store.erase_customer(CUSTOMER, "customer request")
        remaining = self.store._conn.execute(
            "SELECT count(*) AS n FROM evidence_ref").fetchone()["n"]
        self.assertEqual(remaining, 0)

    def test_the_ledger_is_redacted_rather_than_deleted(self):
        """Deleting it would let a replayed write resurrect the erased fact."""
        self.full_history()
        self.store.erase_customer(CUSTOMER, "customer request")
        rows = self.store._conn.execute(
            "SELECT customer_ref, write_key, record_id, reason_code "
            "FROM operation_ledger").fetchall()
        self.assertGreater(len(rows), 0, "the operations must still be on record")
        for row in rows:
            with self.subTest(operation=row["reason_code"]):
                self.assertIsNone(row["customer_ref"])
                self.assertIsNone(row["write_key"])
                self.assertIsNone(row["record_id"])

    def test_a_replayed_write_after_erasure_finds_its_receipt_and_writes_nothing(self):
        """The property redaction exists to keep."""
        result = self.remember()
        operation_id = result.receipts[0].operation_id
        self.store.erase_customer(CUSTOMER, "customer request")

        receipt = self.store.receipt_for(operation_id)
        self.assertIsNotNone(receipt, "a replay must still find its receipt")
        # Not committed any more: the record it named is gone, and for a replay asking
        # whether its write landed, the honest answer after an erasure is that it will not
        # be honoured.
        self.assertIs(receipt.commit_status, CommitStatus.REJECTED)
        self.assertEqual(receipt.reason_code, "erased")
        self.assertIsNone(receipt.record_id)
        self.assertEqual(
            self.store._conn.execute(
                "SELECT count(*) AS n FROM profile_fact").fetchone()["n"], 0)

    def test_another_customers_memory_is_untouched(self):
        self.full_history(customer=CUSTOMER, session="sess-a")
        self.full_history(customer=OTHER, session="sess-b")
        self.store.erase_customer(CUSTOMER, "customer request")

        self.assertEqual(self.store.erasure_report(CUSTOMER),
                         {name: 0 for name in self.store.erasure_report(CUSTOMER)})
        other = self.store.erasure_report(OTHER)
        self.assertGreater(other["profile_fact"], 0)
        self.assertGreater(other["evidence_ref"], 0)
        self.assertGreater(other["episode"], 0)

    def test_the_deletion_marker_claims_only_what_it_proved(self):
        self.full_history()
        self.store.erase_customer(CUSTOMER, "customer request")
        row = self.store._conn.execute(
            "SELECT verification_status, scope, reason FROM deletion_marker").fetchone()
        self.assertEqual(row["verification_status"], "rows_removed")
        self.assertEqual(row["scope"], "all")
        self.assertEqual(row["reason"], "customer request")

    def test_erasing_a_customer_with_no_memory_is_not_an_error(self):
        self.store.erase_customer("nobody", "customer request")
        self.assertEqual(self.store.erasure_report("nobody"),
                         {name: 0 for name in self.store.erasure_report("nobody")})

    def test_repeated_erasure_records_every_request(self):
        # No pause, so the ids cannot be told apart by a clock. Deriving them from the time
        # collided on the primary key whenever two requests shared a tick.
        self.full_history()
        for attempt in range(5):
            self.store.erase_customer(CUSTOMER, f"request {attempt}")
        rows = self.store._conn.execute(
            "SELECT marker_id, reason FROM deletion_marker").fetchall()
        self.assertEqual(len(rows), 5, "each request is its own record")
        self.assertEqual(len({row["marker_id"] for row in rows}), 5, "ids must be distinct")
        self.assertEqual(sorted(row["reason"] for row in rows),
                         [f"request {n}" for n in range(5)])

    def test_the_erasure_survives_a_restart(self):
        self.full_history()
        self.store.erase_customer(CUSTOMER, "customer request")
        self.store.close()
        reopened = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.erasure_report(CUSTOMER),
                         {name: 0 for name in reopened.erasure_report(CUSTOMER)})


class BridgeErasureTests(HardeningTestCase):
    def test_the_bridge_reports_before_and_after_counts(self):
        self.full_history()
        result = erase_customer({}, self.services, customer_ref=CUSTOMER,
                                 reason="customer request")
        self.assertGreater(result.before["profile_fact"], 0)
        self.assertTrue(result.store_is_clear)
        self.assertEqual(result.sessions, (SESSION,))

    def test_it_names_the_copies_it_cannot_reach(self):
        """An erasure report that claimed completeness would be claiming too much."""
        self.full_history()
        result = erase_customer({}, self.services, customer_ref=CUSTOMER,
                                 reason="customer request")
        self.assertEqual(result.unreachable, UNREACHABLE_COPIES)
        self.assertGreaterEqual(len(result.unreachable), 4)
        joined = " ".join(result.unreachable).lower()
        for copy in ("wal", "backup", "crm seed"):
            with self.subTest(copy=copy):
                self.assertIn(copy, joined)

    def test_it_drops_the_sessions_pii_vault(self):
        """The raw identifiers a mask token resolves to live there, not in the store."""
        from ecommerce_callcenter_agent.agent.context import SessionTrust

        self.full_history()
        trust = {SESSION: SessionTrust(), "sess-other": SessionTrust()}
        trust[SESSION].vault.token("0901234567", "PHONE")
        erase_customer({}, self.services, customer_ref=CUSTOMER,
                       reason="customer request", trust_by_session=trust)
        self.assertNotIn(SESSION, trust)
        self.assertIn("sess-other", trust, "another session must not be dropped")

    def test_a_disabled_service_erases_nothing_and_still_reports_honestly(self):
        off = MemoryServices(store=self.store, enabled=False)
        result = erase_customer({}, off, customer_ref=CUSTOMER, reason="x")
        self.assertEqual(result.before, {})
        self.assertEqual(result.unreachable, UNREACHABLE_COPIES)


class FreshnessAuditTests(HardeningTestCase):
    def recall(self, call_date=CALL_DATE) -> RecallEngine:
        return RecallEngine(self.store, FixedClock(call_date))

    def test_nothing_in_this_system_writes_the_stale_lifecycle(self):
        """Recorded as a fact about the code, not as an aspiration.

        Freshness is decided at read time so a replayed scenario is reproducible, which makes
        the stored flag redundant for reading. The column exists for the consolidation
        pipeline, which is off during evaluation.
        """
        self.remember()
        self.remember(key="need.color", value="xanh", text="em thích màu xanh")
        stored = {row["lifecycle_status"] for row in self.store._conn.execute(
            "SELECT DISTINCT lifecycle_status FROM profile_fact").fetchall()}
        self.assertEqual(stored, {"active"})

    def test_the_audit_names_rows_a_consolidation_pass_would_mark(self):
        self.remember()
        findings = self.recall(date(2028, 1, 1)).freshness_audit(CUSTOMER)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["stored_lifecycle"], "active")
        self.assertEqual(findings[0]["implied_by_call_date"], "stale")
        self.assertEqual(findings[0]["canonical_key"], "trait.room_area_m2")

    def test_the_audit_is_quiet_while_everything_is_fresh(self):
        self.remember()
        self.assertEqual(self.recall().freshness_audit(CUSTOMER), ())

    def test_the_audit_changes_nothing_it_reports(self):
        """A brief must not answer differently depending on whether an audit ran."""
        self.remember()
        stored = "SELECT lifecycle_status FROM profile_fact ORDER BY fact_id"
        before = [row[0] for row in self.store._conn.execute(stored).fetchall()]
        self.recall(date(2028, 1, 1)).freshness_audit(CUSTOMER)
        after = [row[0] for row in self.store._conn.execute(stored).fetchall()]
        self.assertEqual(before, after)
        self.assertEqual(
            [f.status for f in self.recall().profile_view(CUSTOMER).facts], ["usable"])

    def test_a_fact_without_an_expiry_is_never_reported(self):
        self.remember(key="quote.price_quoted_vnd", value=4_890_000,
                      text="giá 4.890.000đ")
        self.assertEqual(self.recall(date(2030, 1, 1)).freshness_audit(CUSTOMER), ())


if __name__ == "__main__":
    unittest.main()
