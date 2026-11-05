"""The store is tested against a real file on disk, not an in-memory database.

An in-memory SQLite database dies with the process, which is exactly the property under test:
the demo for this layer is *write, close the process, read it back*. These tests therefore use
a temporary directory, and the durability tests close the store and open a second instance over
the same file rather than reusing the connection.
"""
import json
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from ecommerce_callcenter_agent.memory.models import (
    CommerceReference, CommitStatus, Episode, EpisodeEvent, Journey, LifecycleStatus,
    ProfileFact, QuoteHistory, WriteOp,
)
from ecommerce_callcenter_agent.memory.sqlite_store import (
    SUPPORTED_SCHEMA_VERSION, SqliteMemoryStore,
)
from ecommerce_callcenter_agent.memory.store import (
    EpisodeQuery, ProfileQuery, SchemaVersionError, WriteCommand,
)

CALL_DATE = date(2026, 10, 15)
CUSTOMER = "cust-001"
SESSION = "sess-001"


def speech_provenance(turn: str = "turn3") -> dict:
    return {"source_kind": "customer_utterance", "source_session_ref": SESSION,
            "source_turn_ref": turn, "source_text": "nhà em khoảng 22 mét vuông"}


def times() -> dict:
    return {"occurred_at": CALL_DATE.isoformat(), "observed_at": CALL_DATE.isoformat(),
            "effective_at": CALL_DATE.isoformat(),
            "recorded_at": datetime(2026, 10, 15, 9, 30).isoformat()}


def evidence(evidence_id: str = "ev-1") -> dict:
    return {"evidence_id": evidence_id, "source_system": "conversation",
            "source_session_ref": SESSION, "source_turn_ref": "turn3",
            "quote": "khoảng 22 mét vuông", "verification_status": "verified",
            "retention_class": "standard",
            "recorded_at": datetime(2026, 10, 15, 9, 30).isoformat()}


def fact(*, fact_id="fact-1", value=22, revision=1, key="trait.room_area_m2",
         export="room_area_m2", confirmation="stated", lifecycle="active",
         write_key="wk-1", evidence_refs=("ev-1",), supersedes=None,
         value_type="integer", valid_until="2027-10-15") -> ProfileFact:
    return ProfileFact.model_validate({
        "fact_id": fact_id, "customer_ref": CUSTOMER, "canonical_key": key,
        "btc_export_key": export, "value": value, "value_type": value_type,
        "confirmation_status": confirmation, "lifecycle_status": lifecycle,
        "provenance": speech_provenance(), "times": times(),
        "valid_until": valid_until, "revision": revision,
        "supersedes_fact_id": supersedes, "privacy_class": "storable",
        "retention_policy": "ttl", "evidence_refs": list(evidence_refs),
        "write_key": write_key, "registry_version": 1})


def episode(*, episode_id="ep-1", session=SESSION, status="open", summary_state="none",
            summary_text=None, closed_at=None, close_mode=None, outcome=None,
            journey_id=None) -> Episode:
    return Episode.model_validate({
        "episode_id": episode_id, "customer_ref": CUSTOMER,
        "business_session_ref": session, "btc_call_ref": "call_1",
        "journey_id": journey_id, "channel": "hotline",
        "call_date": CALL_DATE.isoformat(), "status": status,
        "summary_state": summary_state, "summary_text": summary_text, "outcome": outcome,
        "unresolved_items": ["chốt màu"], "opened_at": "2026-10-15T09:00:00",
        "closed_at": closed_at, "close_mode": close_mode})


class StoreTestCase(unittest.TestCase):
    """Each test gets its own database file and its own migrated store."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "memory.sqlite3"
        self.store = self.open_store()
        self.store.migrate()

    def open_store(self) -> SqliteMemoryStore:
        store = SqliteMemoryStore(self.path)
        self.addCleanup(store.close)
        return store

    def create_fact(self, store=None, **kwargs) -> object:
        store = store or self.store
        record = fact(**kwargs)
        return store.apply(WriteCommand(
            operation_id=kwargs.pop("operation_id", f"op-{record.fact_id}"),
            op=WriteOp.CREATE, customer_ref=CUSTOMER, write_key=record.write_key,
            profile_fact=record, evidence=(evidence(record.evidence_refs[0]),)
            if record.evidence_refs else ()))


class MigrationTests(StoreTestCase):
    def test_an_empty_file_reaches_the_supported_version(self):
        self.assertEqual(self.store.schema_version(), SUPPORTED_SCHEMA_VERSION)

    def test_migrating_again_is_a_no_op(self):
        self.assertEqual(self.store.migrate(), SUPPORTED_SCHEMA_VERSION)

    def test_a_database_from_the_future_is_refused_rather_than_guessed(self):
        """A newer writer may have added a constraint this build cannot satisfy."""
        raw = sqlite3.connect(self.path)
        raw.execute("INSERT INTO schema_migrations VALUES (99, '2027-01-01')")
        raw.commit()
        raw.close()
        with self.assertRaises(SchemaVersionError):
            self.open_store().migrate()

    def test_every_table_is_strict_so_a_quoted_number_is_refused(self):
        """A price stored as text scores as a wrong claim, so the type is enforced below."""
        with self.assertRaises(sqlite3.IntegrityError):
            self.store._conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES ('two', 'x')")

    def test_foreign_keys_are_enforced_on_this_connection(self):
        """The pragma is per connection: a connection that forgets it voids the schema."""
        row = self.store._conn.execute("PRAGMA foreign_keys").fetchone()
        self.assertEqual(row[0], 1)


class DurabilityTests(StoreTestCase):
    def test_a_fact_written_by_one_process_is_read_by_the_next(self):
        receipt = self.create_fact()
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
        self.store.close()

        reopened = self.open_store()
        facts = reopened.load_profile(ProfileQuery(customer_ref=CUSTOMER,
                                                   call_date=CALL_DATE))
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0].value, 22)
        self.assertEqual(facts[0].canonical_key, "trait.room_area_m2")
        self.assertEqual(facts[0].evidence_refs, ("ev-1",))

    def test_a_value_survives_as_its_own_type_and_not_as_text(self):
        """A boolean read back as the string "true" would score as a different claim."""
        self.create_fact(fact_id="fact-kids", key="trait.has_small_children",
                         export="has_children", value=True, value_type="boolean",
                         write_key="wk-kids", evidence_refs=())
        self.store.close()
        facts = self.open_store().load_fact_history(CUSTOMER, "trait.has_small_children")
        self.assertIs(facts[0].value, True)

    def test_the_receipt_outlives_the_process_that_wrote_it(self):
        self.create_fact()
        self.store.close()
        receipt = self.open_store().receipt_for("op-fact-1")
        self.assertIsNotNone(receipt)
        self.assertIs(receipt.commit_status, CommitStatus.COMMITTED)
        self.assertEqual(receipt.record_id, "fact-1")


class IdempotencyTests(StoreTestCase):
    def test_the_same_operation_id_returns_the_first_receipt_verbatim(self):
        """This is how a caller that timed out finds out what actually happened."""
        first = self.create_fact()
        again = self.store.apply(WriteCommand(
            operation_id="op-fact-1", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            write_key="wk-1", profile_fact=fact(), evidence=(evidence(),)))
        self.assertEqual(again.model_dump(), first.model_dump())
        self.assertEqual(self.count("operation_ledger"), 1)
        self.assertEqual(self.count("profile_fact"), 1)

    def test_replaying_a_turn_under_a_new_operation_writes_nothing_twice(self):
        """The same content yields the same write_key, whatever the retry calls itself."""
        self.create_fact()
        replay = self.store.apply(WriteCommand(
            operation_id="op-retry", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            write_key="wk-1", profile_fact=fact(fact_id="fact-dup"),
            evidence=(evidence(),)))
        self.assertIs(replay.commit_status, CommitStatus.REJECTED)
        self.assertEqual(replay.reason_code, "duplicate_write_key")
        self.assertEqual(self.count("profile_fact"), 1)

    def test_a_refusal_is_recorded_so_a_second_retry_gets_the_same_answer(self):
        self.create_fact()
        self.store.apply(WriteCommand(
            operation_id="op-retry", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            write_key="wk-1", profile_fact=fact(fact_id="fact-dup")))
        stored = self.store.receipt_for("op-retry")
        self.assertEqual(stored.reason_code, "duplicate_write_key")

    def test_two_current_values_for_one_key_cannot_coexist(self):
        """The partial unique index is the invariant; this is the proof it is live."""
        self.create_fact()
        clash = self.store.apply(WriteCommand(
            operation_id="op-clash", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            write_key="wk-other", profile_fact=fact(fact_id="fact-2", write_key="wk-other",
                                                    revision=2, evidence_refs=()),
        ))
        self.assertIs(clash.commit_status, CommitStatus.REJECTED)
        self.assertEqual(clash.reason_code, "another_current_fact_exists")

    def test_the_same_event_cannot_be_appended_twice(self):
        self.store.apply(WriteCommand(operation_id="op-ep", op=WriteOp.CREATE,
                                      customer_ref=CUSTOMER, episode=episode()))
        for seq, operation_id in enumerate(("op-ev-1", "op-ev-2"), start=1):
            receipt = self.store.apply(WriteCommand(
                operation_id=operation_id, op=WriteOp.CREATE, customer_ref=CUSTOMER,
                event=self.commitment_event(event_id=f"evt-{operation_id}", seq=seq)))
        self.assertIs(receipt.commit_status, CommitStatus.REJECTED)
        self.assertEqual(receipt.reason_code, "duplicate_event")
        self.assertEqual(self.count("episode_event"), 1)

    def commitment_event(self, *, event_id="evt-1", seq=1) -> EpisodeEvent:
        return EpisodeEvent.model_validate({
            "event_id": event_id, "episode_id": "ep-1", "customer_ref": CUSTOMER,
            "seq": seq, "kind": "commitment", "actor_kind": "agent",
            "payload": {"text": "sẽ gọi lại"}, "provenance": {
                "source_kind": "agent_claim", "source_session_ref": SESSION,
                "source_turn_ref": "turn5"},
            "times": times(), "btc_turn_ordinal": 5,
            "dedup_key": f"{SESSION}|commitment|goi_lai"})

    def count(self, table: str) -> int:
        return self.store._conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


class ConcurrencyTests(StoreTestCase):
    def test_two_writers_racing_on_one_key_produce_one_winner(self):
        """Both read revision 1. Only one may supersede it; the loser must learn why."""
        self.create_fact()
        writer_a, writer_b = self.open_store(), self.open_store()

        won = writer_a.apply(self.supersede("op-a", "fact-a", "wk-a", 30))
        lost = writer_b.apply(self.supersede("op-b", "fact-b", "wk-b", 35))

        self.assertIs(won.commit_status, CommitStatus.COMMITTED)
        self.assertIs(lost.commit_status, CommitStatus.CONFLICT)
        self.assertEqual(lost.reason_code, "revision_moved")

        current = [f for f in writer_a.load_profile(
            ProfileQuery(customer_ref=CUSTOMER, call_date=CALL_DATE))]
        self.assertEqual([f.value for f in current], [30])

    def test_the_superseded_row_points_at_its_replacement(self):
        self.create_fact()
        self.store.apply(self.supersede("op-a", "fact-a", "wk-a", 30))
        history = self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")
        self.assertEqual([f.revision for f in history], [1, 2])
        self.assertIs(history[0].lifecycle_status, LifecycleStatus.SUPERSEDED)
        self.assertEqual(history[0].superseded_by_fact_id, "fact-a")
        self.assertEqual(history[1].supersedes_fact_id, "fact-1")

    def supersede(self, operation_id, fact_id, write_key, value) -> WriteCommand:
        return WriteCommand(
            operation_id=operation_id, op=WriteOp.SUPERSEDE, customer_ref=CUSTOMER,
            write_key=write_key, expected_revision=1, supersedes_fact_id="fact-1",
            profile_fact=fact(fact_id=fact_id, value=value, revision=2,
                              write_key=write_key, supersedes="fact-1", evidence_refs=()))


class AtomicityTests(StoreTestCase):
    def test_a_failed_fact_takes_its_evidence_down_with_it(self):
        """A fact and its evidence land together or not at all."""
        broken = self.store.apply(WriteCommand(
            operation_id="op-broken", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            write_key="wk-broken", evidence=(evidence("ev-orphan"),),
            profile_fact=fact(write_key="wk-broken", evidence_refs=(),
                              supersedes="fact-that-never-existed")))
        self.assertIs(broken.commit_status, CommitStatus.REJECTED)
        self.assertEqual(broken.reason_code, "missing_reference")
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM evidence_ref").fetchone()[0], 0)
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM profile_fact").fetchone()[0], 0)

    def test_an_event_without_its_episode_is_refused(self):
        receipt = self.store.apply(WriteCommand(
            operation_id="op-orphan", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            event=EpisodeEvent.model_validate({
                "event_id": "evt-x", "episode_id": "ep-missing", "customer_ref": CUSTOMER,
                "seq": 1, "kind": "objection", "actor_kind": "customer",
                "payload": {}, "provenance": speech_provenance(), "times": times(),
                "dedup_key": "d1"})))
        self.assertEqual(receipt.reason_code, "missing_reference")


class ReadPathTests(StoreTestCase):
    def test_stale_rows_are_returned_rather_than_filtered_away(self):
        """Filtering them here would leave nothing to build must_not_ask from."""
        self.create_fact(fact_id="fact-old", key="purchase.budget_vnd",
                         export="budget_vnd", value=5_000_000, write_key="wk-old",
                         lifecycle="stale", valid_until="2026-09-01", evidence_refs=())
        facts = self.store.load_profile(ProfileQuery(customer_ref=CUSTOMER,
                                                     call_date=CALL_DATE))
        self.assertEqual([f.canonical_key for f in facts], ["purchase.budget_vnd"])
        self.assertIs(facts[0].lifecycle_status, LifecycleStatus.STALE)

    def test_a_key_filter_narrows_the_read_without_changing_its_shape(self):
        self.create_fact()
        self.create_fact(fact_id="fact-kids", key="trait.has_small_children",
                         export="has_children", value=True, value_type="boolean",
                         write_key="wk-kids", evidence_refs=())
        narrowed = self.store.load_profile(ProfileQuery(
            customer_ref=CUSTOMER, call_date=CALL_DATE,
            canonical_keys=frozenset({"trait.has_small_children"})))
        self.assertEqual([f.btc_export_key for f in narrowed], ["has_children"])

    def test_a_deleted_fact_is_absent_from_the_default_read(self):
        self.create_fact()
        self.store.apply(WriteCommand(
            operation_id="op-del", op=WriteOp.DELETE, customer_ref=CUSTOMER,
            profile_fact=fact()))
        self.assertEqual(self.store.load_profile(
            ProfileQuery(customer_ref=CUSTOMER, call_date=CALL_DATE)), ())

    def test_a_deletion_leaves_no_value_behind_in_the_row(self):
        self.create_fact()
        self.store.apply(WriteCommand(
            operation_id="op-del", op=WriteOp.DELETE, customer_ref=CUSTOMER,
            profile_fact=fact()))
        row = self.store._conn.execute(
            "SELECT value_json, source_text FROM profile_fact WHERE fact_id = 'fact-1'"
        ).fetchone()
        self.assertEqual(json.loads(row["value_json"]), None)
        self.assertIsNone(row["source_text"])

    def test_sessions_are_counted_not_events_and_not_call_locators(self):
        for index in (1, 2, 3):
            self.store.apply(WriteCommand(
                operation_id=f"op-ep-{index}", op=WriteOp.CREATE, customer_ref=CUSTOMER,
                episode=episode(episode_id=f"ep-{index}", session=f"sess-{index}")))
        self.assertEqual(self.store.count_prior_sessions(CUSTOMER), 3)
        self.assertEqual(self.store.count_prior_sessions("nobody"), 0)

    def test_reopening_a_session_updates_the_episode_instead_of_duplicating_it(self):
        """One session is one episode: closing it is an update, not a second row."""
        self.store.apply(WriteCommand(operation_id="op-open", op=WriteOp.CREATE,
                                      customer_ref=CUSTOMER, episode=episode()))
        self.store.apply(WriteCommand(
            operation_id="op-close", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            episode=episode(status="closed", summary_state="final",
                            summary_text="Khách hỏi điều hòa cho phòng 22m2, hẹn gọi lại.",
                            closed_at="2026-10-15T09:20:00", close_mode="explicit",
                            outcome="hen_goi_lai")))
        episodes = self.store.load_episodes(EpisodeQuery(customer_ref=CUSTOMER))
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0].outcome, "hen_goi_lai")

    def test_the_database_refuses_a_summary_the_brief_could_not_use(self):
        """The model already refuses this; the check is here so a direct writer cannot.

        A migration, a repair script or a second implementation does not go through Pydantic,
        and a 4-character summary reaching a handoff brief is a graded failure, so the rule
        lives in both places on purpose.
        """
        with self.assertRaises(sqlite3.IntegrityError):
            self.store._conn.execute(
                "INSERT INTO episode (episode_id, customer_ref, business_session_ref, "
                "channel, call_date, status, summary_state, summary_text, opened_at, "
                "closed_at, close_mode) VALUES ('ep-raw', ?, 'sess-raw', 'hotline', "
                "'2026-10-15', 'closed', 'final', 'ngắn', '2026-10-15T09:00:00', "
                "'2026-10-15T09:20:00', 'explicit')", (CUSTOMER,))


class CommerceTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.store.apply(WriteCommand(operation_id="op-ep", op=WriteOp.CREATE,
                                      customer_ref=CUSTOMER, episode=episode()))

    def test_a_quote_keeps_the_price_the_customer_was_told(self):
        self.store.apply(WriteCommand(
            operation_id="op-q", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            quote=QuoteHistory.model_validate({
                "quote_id": "q-1", "customer_ref": CUSTOMER, "episode_id": "ep-1",
                "sku": "AC-9000", "variant_sku": "AC-9000-INV", "price_quoted_vnd": 4_890_000,
                "promo_code": "SALE10", "promo_conditions": {"min_qty": 1},
                "quoted_on": CALL_DATE.isoformat(),
                "source_tool_trace": {"tool": "get_price", "call_id": "c1"},
                "delivery_evidence": {
                    "turn_ref": "turn7",
                    "source_text": "Giá 4.890.000đ anh nhé"}})))
        quotes = self.store.load_quotes(CUSTOMER)
        self.assertEqual(quotes[0].price_quoted_vnd, 4_890_000)
        self.assertEqual(quotes[0].promo_conditions, {"min_qty": 1})

    def test_an_unknown_tool_outcome_is_stored_as_unknown(self):
        """A timeout leaves the outcome undecided; collapsing it would invent a fact."""
        self.store.apply(WriteCommand(
            operation_id="op-ref", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            commerce_ref=CommerceReference.model_validate({
                "ref_id": "r-1", "customer_ref": CUSTOMER, "ref_kind": "order",
                "external_id": "ORD-77", "result_state": "unknown",
                "source_episode_id": "ep-1",
                "provenance": {"source_kind": "tool_result",
                               "source_session_ref": SESSION,
                               "source_turn_ref": "turn9",
                               "tool_call_ref": "c9", "tool_outcome": "unknown"},
                "observed_at": CALL_DATE.isoformat()})))
        refs = self.store.load_commerce_refs(CUSTOMER)
        self.assertEqual(refs[0].result_state, "unknown")

    def test_the_same_order_seen_twice_resolves_rather_than_duplicates(self):
        """An order confirmed after a timeout updates the state it left undecided."""
        for operation_id, state in (("op-1", "unknown"), ("op-2", "committed")):
            self.store.apply(WriteCommand(
                operation_id=operation_id, op=WriteOp.CREATE, customer_ref=CUSTOMER,
                commerce_ref=CommerceReference.model_validate({
                    "ref_id": f"r-{operation_id}", "customer_ref": CUSTOMER,
                    "ref_kind": "order", "external_id": "ORD-77", "result_state": state,
                    "source_episode_id": "ep-1",
                    "provenance": {"source_kind": "tool_result",
                                   "source_session_ref": SESSION,
                                   "source_turn_ref": "turn9",
                                   "tool_call_ref": "c9", "tool_outcome": state},
                    "observed_at": CALL_DATE.isoformat()})))
        refs = self.store.load_commerce_refs(CUSTOMER)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].result_state, "committed")

    def test_a_journey_collects_the_episodes_it_spans(self):
        self.store.apply(WriteCommand(
            operation_id="op-j", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            journey=Journey.model_validate({
                "journey_id": "j-1", "customer_ref": CUSTOMER,
                "need_scope": "dieu_hoa_phong_ngu", "status": "waiting_decision",
                "episode_ids": ["ep-1"], "blocker": {"kind": "out_of_stock"},
                "pending_action": "gọi lại khi có hàng",
                "opened_at": CALL_DATE.isoformat(),
                "last_activity_at": CALL_DATE.isoformat()})))
        journeys = self.store.load_journeys(CUSTOMER)
        self.assertEqual(journeys[0].episode_ids, ("ep-1",))
        self.assertEqual(journeys[0].blocker, {"kind": "out_of_stock"})


class AdmissionAuditTests(StoreTestCase):
    def test_a_refusal_is_recorded_without_a_subject_or_a_value(self):
        """A candidate refused before identity is resolved has no customer to file under."""
        self.store.record_admission(
            "aud-1", "cand-1", "reject", "forbidden_subject",
            business_session_ref=SESSION, source_turn_ref="turn2")
        row = self.store._conn.execute(
            "SELECT * FROM admission_audit WHERE audit_id = 'aud-1'").fetchone()
        self.assertEqual(row["reason_code"], "forbidden_subject")
        self.assertNotIn("customer_ref", row.keys())
        self.assertNotIn("value_json", row.keys())


class ErasureTests(StoreTestCase):
    def test_erasure_removes_the_rows_this_store_owns(self):
        self.store.apply(WriteCommand(
            operation_id="op-j", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            journey=Journey.model_validate({
                "journey_id": "j-1", "customer_ref": CUSTOMER, "need_scope": "dieu_hoa",
                "status": "consulting", "opened_at": CALL_DATE.isoformat(),
                "last_activity_at": CALL_DATE.isoformat()})))
        self.store.apply(WriteCommand(operation_id="op-ep", op=WriteOp.CREATE,
                                      customer_ref=CUSTOMER,
                                      episode=episode(journey_id="j-1")))
        self.create_fact()
        self.store.apply(self.supersede())

        self.store.erase_customer(CUSTOMER, "customer request")
        self.store.close()

        reopened = self.open_store()
        self.assertEqual(reopened.load_profile(
            ProfileQuery(customer_ref=CUSTOMER, call_date=CALL_DATE)), ())
        self.assertEqual(reopened.load_episodes(EpisodeQuery(customer_ref=CUSTOMER)), ())
        self.assertEqual(reopened.load_journeys(CUSTOMER, open_only=False), ())

    def test_erasure_claims_only_what_it_can_demonstrate(self):
        """WAL, backups and the CRM seed are outside this store, so it says rows_removed."""
        self.create_fact()
        self.store.erase_customer(CUSTOMER, "customer request")
        row = self.store._conn.execute(
            "SELECT verification_status, scope FROM deletion_marker").fetchone()
        self.assertEqual(row["verification_status"], "rows_removed")
        self.assertEqual(row["scope"], "all")

    def supersede(self) -> WriteCommand:
        return WriteCommand(
            operation_id="op-sup", op=WriteOp.SUPERSEDE, customer_ref=CUSTOMER,
            write_key="wk-2", expected_revision=1, supersedes_fact_id="fact-1",
            profile_fact=fact(fact_id="fact-2", value=30, revision=2, write_key="wk-2",
                              supersedes="fact-1", evidence_refs=()))


if __name__ == "__main__":
    unittest.main()
