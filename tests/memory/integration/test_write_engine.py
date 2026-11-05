"""L1 through L5, including the cases the design documents work through by name.

The W-cases at the end are not extra coverage. They are the scenarios the evaluation set
grades, written as the design states them, so that a refactor which quietly changes one of
these answers fails here rather than in a score.
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ecommerce_callcenter_agent.agent.contracts import Entity, PerceptionResult
from ecommerce_callcenter_agent.memory.admission import AdmissionGuard, SessionSubject
from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.extraction import (
    TURN_LOCAL_ENTITIES, candidate_from_speech_event, candidate_from_tool_outcome,
    candidates_from_entities,
)
from ecommerce_callcenter_agent.memory.models import (
    AdmissionDecision, ConfirmationStatus, EventKind, MemoryCandidate, SourceKind,
    ToolOutcome, WriteOp,
)
from ecommerce_callcenter_agent.memory.sources import (
    TurnSource, storable_quote, strip_internal,
)
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

#: The repo-wide guard in ``tests/test_evidence_sanitation.py`` forbids a floor price written
#: beside this field name anywhere in the tree: naming the field is fine, printing a value is
#: not. So the pair is assembled from variables here, which is also closer to how the field
#: actually arrives — as a key in a tool's output rather than as a literal in source.
INTERNAL_FIELD = "_internal_price_floor_vnd"
INTERNAL_FLOOR = 3_000_000

CALL_DATE = date(2026, 10, 15)
CUSTOMER = "C001"
SESSION = "sess-001"
TURN = "turn3"


def source(turn: str = TURN, call_date: date = CALL_DATE) -> TurnSource:
    return TurnSource(business_session_ref=SESSION, source_turn_ref=turn,
                      call_date=call_date, btc_call_ref="call_1")


def entity(name: str, value, *, turn: str = TURN, text: str = "nhà em 22 mét vuông"):
    return Entity.model_validate({"name": name, "value": value,
                                  "source_turn_id": turn, "source_text": text})


# --------------------------------------------------------------------------- L1

class SourceAssemblyTests(unittest.TestCase):
    def test_internal_fields_are_stripped_at_every_depth(self):
        """A floor price nested one level down is still a floor price."""
        payload = {"sku": "AC-1", INTERNAL_FIELD: INTERNAL_FLOOR,
                   "variants": [{"sku": "AC-1-A", "_internal_margin": 0.3}],
                   "meta": {"_internal_note": "x", "kept": True}}
        self.assertEqual(strip_internal(payload), {
            "sku": "AC-1", "variants": [{"sku": "AC-1-A"}], "meta": {"kept": True}})

    def test_a_quote_holding_a_raw_phone_is_dropped_not_stored(self):
        """Losing the excerpt is acceptable; the references still identify the fact."""
        self.assertIsNone(storable_quote("gọi em số 0912345678 nhé"))

    def test_a_quote_holding_a_mask_token_is_dropped_too(self):
        """A token means something only inside the vault that minted it."""
        self.assertIsNone(storable_quote("địa chỉ: [[PRIVATE_1]]"))

    def test_an_ordinary_sentence_is_kept(self):
        self.assertEqual(storable_quote("nhà em khoảng 22 mét vuông"),
                         "nhà em khoảng 22 mét vuông")

    def test_the_three_axes_stay_separate(self):
        """A ``tool_committed`` source kind would make "ran but unknown" unsayable."""
        unknown = source().tool_result(tool_call_ref="c9", outcome=ToolOutcome.UNKNOWN)
        self.assertIs(unknown.source_kind, SourceKind.TOOL_RESULT)
        self.assertIs(unknown.tool_outcome, ToolOutcome.UNKNOWN)
        self.assertFalse(unknown.is_tool_committed)

    def test_the_agents_own_words_carry_no_tool_outcome(self):
        self.assertIsNone(source().agent_claim("em đã tạo đơn rồi").tool_outcome)

    def test_crm_history_has_a_session_but_no_turn(self):
        crm = source().crm_history(source_system_ref="crm.get_customer")
        self.assertIsNone(crm.source_turn_ref)
        self.assertEqual(crm.source_session_ref, SESSION)

    def test_business_time_is_dated_against_the_call_not_against_now(self):
        times = source(call_date=date(2026, 2, 17)).times()
        self.assertEqual(times.observed_at, date(2026, 2, 17))
        self.assertIsNone(times.recorded_at)

    def test_re_observing_the_same_thing_yields_the_same_evidence_row(self):
        first = source().evidence(text="nhà em 22 mét vuông")
        again = source().evidence(text="nhà em 22 mét vuông")
        self.assertEqual(first["evidence_id"], again["evidence_id"])

    def test_evidence_without_a_storable_quote_keeps_its_references(self):
        row = source().evidence(text="số em là 0912345678")
        self.assertIsNone(row["quote"])
        self.assertEqual(row["source_turn_ref"], TURN)


# --------------------------------------------------------------------------- L2

class ExtractionTests(unittest.TestCase):
    def test_a_known_entity_becomes_a_profile_candidate(self):
        perception = PerceptionResult.model_validate({
            "intent": "tu_van", "uncertainties": [],
            "entities": [entity("room_area_m2", 22)]})
        candidates = candidates_from_entities(perception.entities, source(), turn_id=TURN)
        self.assertEqual([c.canonical_key for c in candidates], ["trait.room_area_m2"])
        self.assertIs(candidates[0].proposed_confirmation, ConfirmationStatus.STATED)

    def test_a_heard_value_is_stated_and_never_confirmed(self):
        """Perception does not and should not decide that the customer agreed."""
        candidates = candidates_from_entities([entity("budget_vnd", 7_000_000)], source(),
                                              turn_id=TURN)
        self.assertIs(candidates[0].proposed_confirmation, ConfirmationStatus.STATED)

    def test_a_candidate_cannot_name_its_own_subject_or_mint_its_own_key(self):
        """There is no field for a model to put a customer reference in."""
        fields = set(MemoryCandidate.model_fields)
        self.assertNotIn("customer_ref", fields)
        self.assertNotIn("write_key", fields)

    def test_entities_from_earlier_turns_are_not_re_proposed(self):
        """Otherwise the write path's behaviour depends on how long the session has run."""
        candidates = candidates_from_entities(
            [entity("room_area_m2", 22, turn="turn1")], source(turn="turn9"),
            turn_id="turn9")
        self.assertEqual(candidates, ())

    def test_turn_local_entities_never_become_durable_facts(self):
        for name in sorted(TURN_LOCAL_ENTITIES):
            with self.subTest(name=name):
                self.assertEqual(
                    candidates_from_entities([entity(name, True)], source(),
                                             turn_id=TURN), ())

    def test_an_unknown_entity_is_skipped_rather_than_guessed_at(self):
        self.assertEqual(
            candidates_from_entities([entity("favourite_football_team", "Hà Nội FC")],
                                     source(), turn_id=TURN), ())

    def test_a_committed_tool_becomes_a_confirmation_event(self):
        candidate = candidate_from_tool_outcome(
            tool_name="inventory.check", args={"sku": "AC-1"},
            outcome=ToolOutcome.COMMITTED, tool_call_ref="c1", source=source(),
            turn_id=TURN)
        self.assertEqual(candidate.event_kind, EventKind.TOOL_CONFIRMED)

    def test_a_timeout_becomes_its_own_kind_not_a_missing_confirmation(self):
        candidate = candidate_from_tool_outcome(
            tool_name="order.create", args={"sku": "AC-1"},
            outcome=ToolOutcome.UNKNOWN, tool_call_ref="c9", source=source(),
            turn_id=TURN)
        self.assertEqual(candidate.event_kind, EventKind.TOOL_UNKNOWN)

    def test_a_failed_tool_leaves_nothing_to_remember(self):
        self.assertIsNone(candidate_from_tool_outcome(
            tool_name="order.create", args={}, outcome=ToolOutcome.FAILED,
            tool_call_ref="c8", source=source(), turn_id=TURN))

    def test_a_tool_candidate_records_the_lookup_not_the_number_it_returned(self):
        """Storing "12 in stock" would let a later brief answer what it must re-ask."""
        candidate = candidate_from_tool_outcome(
            tool_name="inventory.check",
            args={"sku": "AC-1", INTERNAL_FIELD: INTERNAL_FLOOR},
            outcome=ToolOutcome.COMMITTED, tool_call_ref="c1", source=source(),
            turn_id=TURN)
        self.assertEqual(candidate.payload["args"], {"sku": "AC-1"})
        self.assertEqual(candidate.payload["checked_on"], CALL_DATE.isoformat())
        self.assertNotIn("qty", candidate.payload)

    def test_the_agents_own_words_cannot_propose_a_fact_about_the_customer(self):
        with self.assertRaises(Exception):
            MemoryCandidate.model_validate({
                "candidate_id": "c1", "target": "profile_fact",
                "canonical_key": "trait.room_area_m2", "value": 22,
                "proposed_confirmation": "stated",
                "provenance": {"source_kind": "agent_claim",
                               "source_session_ref": SESSION, "source_turn_ref": TURN},
                "times": {"occurred_at": "2026-10-15", "observed_at": "2026-10-15",
                          "effective_at": "2026-10-15"},
                "actor_kind": "agent"})


# --------------------------------------------------------------------------- L3

class EngineTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.clock = FixedClock(CALL_DATE)
        self.engine = WriteEngine(self.store, self.clock)
        self.guard = AdmissionGuard(self.store, self.clock)

    def resolved(self, *confirmed: str) -> SessionSubject:
        return SessionSubject(status="resolved", customer_ref=CUSTOMER,
                              confirmed_slots=frozenset(confirmed))

    def fact_candidate(self, key="trait.room_area_m2", value=22, turn=TURN,
                       text="nhà em 22 mét vuông") -> MemoryCandidate:
        return MemoryCandidate(
            candidate_id=f"cand-{turn}-{key}", target="profile_fact",
            canonical_key=key, value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source(turn).speech(text), times=source(turn).times(),
            actor_kind="customer")


class AdmissionTests(EngineTestCase):
    def test_the_subject_comes_from_identity_and_not_from_the_candidate(self):
        result = self.guard.admit(self.fact_candidate(), self.resolved())
        self.assertIs(result.decision, AdmissionDecision.ACCEPT)
        self.assertEqual(result.customer_ref, CUSTOMER)

    def test_an_unresolved_identity_defers_everything_and_attributes_nothing(self):
        for status in ("unresolved", "not_found", "ambiguous", "error"):
            with self.subTest(status=status):
                result = self.guard.admit(self.fact_candidate(),
                                          SessionSubject(status=status))
                self.assertIs(result.decision, AdmissionDecision.DEFER)
                self.assertEqual(result.reason_code, "identity_not_resolved")
                self.assertIsNone(result.customer_ref)
                self.assertIsNone(result.write_key)

    def test_an_unresolved_subject_cannot_be_built_with_a_customer(self):
        """Carrying one would attach memory to a guess."""
        with self.assertRaises(ValueError):
            SessionSubject(status="ambiguous", customer_ref=CUSTOMER)

    def test_a_resolved_subject_must_name_its_customer(self):
        with self.assertRaises(ValueError):
            SessionSubject(status="resolved", customer_ref=None)

    def test_confirmation_is_granted_from_evidence_the_host_holds(self):
        promoted = self.guard.admit(self.fact_candidate(),
                                    self.resolved("trait.room_area_m2"))
        self.assertIs(promoted.confirmation_status, ConfirmationStatus.CONFIRMED)
        plain = self.guard.admit(self.fact_candidate(), self.resolved())
        self.assertIs(plain.confirmation_status, ConfirmationStatus.STATED)

    def test_a_delivery_area_may_carry_province_and_district(self):
        result = self.guard.admit(
            self.fact_candidate(key="logistics.delivery_area",
                                value={"province": "Hà Nội", "district": "Cầu Giấy"},
                                text="chị ở Cầu Giấy Hà Nội"),
            self.resolved())
        self.assertIs(result.decision, AdmissionDecision.ACCEPT)

    def test_a_delivery_area_carrying_a_street_line_is_refused(self):
        """The type check cannot catch this: a street address is an object too.

        ``safe_text`` rejects phones, national IDs and e-mail -- not a house number. Without
        the declared field list this key would take a full address.
        """
        result = self.guard.admit(
            self.fact_candidate(key="logistics.delivery_area",
                                value={"province": "Hà Nội", "district": "Cầu Giấy",
                                       "street": "12 Trần Duy Hưng"},
                                text="giao về 12 Trần Duy Hưng Cầu Giấy"),
            self.resolved())
        self.assertIs(result.decision, AdmissionDecision.REJECT)
        self.assertEqual(result.reason_code, "value_field_not_allowed")

    def test_the_refusal_reason_does_not_repeat_the_refused_field(self):
        """Explaining the refusal must not store the thing that was refused."""
        self.guard.admit(
            self.fact_candidate(key="logistics.delivery_area",
                                value={"province": "Hà Nội", "street": "12 Trần Duy Hưng"},
                                text="giao về 12 Trần Duy Hưng"),
            self.resolved())
        rows = self.store._conn.execute(
            "SELECT reason_code FROM admission_audit").fetchall()
        self.assertTrue(rows, "a rejection is recorded")
        for row in rows:
            self.assertNotIn("street", row["reason_code"])
            self.assertNotIn("Trần Duy Hưng", row["reason_code"])

    def test_a_key_outside_the_registry_is_refused(self):
        result = self.guard.admit(
            self.fact_candidate(key="trait.favourite_team", value="x"), self.resolved())
        self.assertIs(result.decision, AdmissionDecision.REJECT)
        self.assertEqual(result.reason_code, "key_not_in_registry")

    def test_group_seven_is_refused_by_having_nowhere_to_go(self):
        """A denylist would have to be kept in step with the registry; absence cannot drift."""
        for subject in ("national_id", "cccd", "bank_account", "medical", "insult"):
            with self.subTest(subject=subject):
                result = self.guard.admit(
                    self.fact_candidate(key=subject, value="x"), self.resolved())
                self.assertIs(result.decision, AdmissionDecision.REJECT)

    def test_a_value_carrying_a_raw_identifier_is_refused(self):
        result = self.guard.admit(
            self.fact_candidate(key="need.color", value="xanh 0912345678"),
            self.resolved())
        self.assertEqual(result.reason_code, "raw_identifier_in_value")

    def test_a_value_carrying_a_mask_token_is_refused(self):
        result = self.guard.admit(
            self.fact_candidate(key="need.color", value="[[PRIVATE_1]]"), self.resolved())
        self.assertEqual(result.reason_code, "masked_token_in_value")

    def test_an_identifier_nested_inside_an_object_cannot_slip_past(self):
        result = self.guard.admit(
            self.fact_candidate(key="logistics.delivery_area",
                                value={"province": "Hà Nội",
                                       "note": "gọi 0912345678 trước"}),
            self.resolved())
        self.assertEqual(result.reason_code, "raw_identifier_in_value")

    def test_an_inferred_value_never_enters_the_profile(self):
        candidate = self.fact_candidate().model_copy(
            update={"proposed_confirmation": ConfirmationStatus.INFERRED})
        result = self.guard.admit(candidate, self.resolved())
        self.assertEqual(result.reason_code, "inferred_value")

    def test_a_refusal_is_recorded_without_a_subject_and_without_the_value(self):
        self.guard.admit(self.fact_candidate(key="need.color", value="xanh 0912345678"),
                         self.resolved())
        rows = self.store._conn.execute("SELECT * FROM admission_audit").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reason_code"], "raw_identifier_in_value")
        self.assertNotIn("customer_ref", rows[0].keys())
        self.assertNotIn("value_json", rows[0].keys())

    def test_replaying_a_refused_turn_records_the_refusal_once(self):
        for _ in range(3):
            self.guard.admit(self.fact_candidate(key="trait.favourite_team", value="x"),
                             self.resolved())
        count = self.store._conn.execute(
            "SELECT count(*) FROM admission_audit").fetchone()[0]
        self.assertEqual(count, 1)


# --------------------------------------------------------------------------- L1..L5

class EngineTests(EngineTestCase):
    def open_episode(self):
        episode, _ = self.engine.episodes.open(
            episode_id="ep-1", customer_ref=CUSTOMER, business_session_ref=SESSION,
            channel="hotline", operation_id="op-ep", btc_call_ref="call_1")
        return episode

    def test_a_turn_writes_what_it_may_and_reports_the_rest(self):
        result = self.engine.write_turn(
            candidates=[
                self.fact_candidate(),
                self.fact_candidate(key="trait.favourite_team", value="x"),
                self.fact_candidate(key="need.color", value="xanh 0912345678"),
            ],
            subject=self.resolved(), source=source())
        self.assertEqual(len(result.receipts), 1)
        self.assertEqual(len(result.refused), 2)
        self.assertEqual(
            sorted(outcome.reason_code for outcome in result.refused),
            ["key_not_in_registry", "raw_identifier_in_value"])

    def test_nothing_persists_for_an_unidentified_caller(self):
        result = self.engine.write_turn(
            candidates=[self.fact_candidate(), self.fact_candidate(key="need.color",
                                                                   value="xanh")],
            subject=SessionSubject(status="ambiguous"), source=source())
        self.assertEqual(result.receipts, ())
        self.assertEqual(len(result.deferred), 2)
        self.assertEqual(
            self.store._conn.execute("SELECT count(*) FROM profile_fact").fetchone()[0], 0)

    def test_only_committed_writes_become_receipts(self):
        """A trace entry may be built from nothing else."""
        first = self.engine.write_turn(candidates=[self.fact_candidate()],
                                       subject=self.resolved(), source=source())
        replay = self.engine.write_turn(candidates=[self.fact_candidate(turn="turn5")],
                                        subject=self.resolved(), source=source("turn5"))
        self.assertEqual(len(first.receipts), 1)
        self.assertEqual(replay.receipts, ())
        self.assertIs(replay.outcomes[0].decision.op, WriteOp.NO_OP)

    def test_a_promotion_arrives_through_admission_not_through_the_candidate(self):
        self.engine.write_turn(candidates=[self.fact_candidate()],
                               subject=self.resolved(), source=source())
        promoted = self.engine.write_turn(
            candidates=[self.fact_candidate(turn="turn5")],
            subject=self.resolved("trait.room_area_m2"), source=source("turn5"))
        self.assertIs(promoted.outcomes[0].decision.op, WriteOp.PROMOTE)
        self.assertEqual(len(promoted.receipts), 1)

    def test_an_event_candidate_is_appended_to_the_open_episode(self):
        episode = self.open_episode()
        candidate = candidate_from_tool_outcome(
            tool_name="inventory.check", args={"sku": "AC-1"},
            outcome=ToolOutcome.COMMITTED, tool_call_ref="c1", source=source(),
            turn_id=TURN)
        result = self.engine.write_turn(candidates=[candidate], subject=self.resolved(),
                                        source=source(), episode=episode)
        self.assertEqual(len(result.events), 1)
        self.assertTrue(result.events[0].appended)
        self.assertEqual(result.events[0].event.tool_trace_ref,
                         {"name": "inventory.check", "args": {"sku": "AC-1"}})

    def test_an_event_with_nowhere_to_go_is_reported_rather_than_dropped(self):
        """A missing episode is a sequencing error, not a turn with nothing in it."""
        candidate = candidate_from_speech_event(
            kind=EventKind.OBJECTION, text="đắt quá", source=source(), turn_id=TURN)
        result = self.engine.write_turn(candidates=[candidate], subject=self.resolved(),
                                        source=source())
        self.assertEqual(result.events[0].reason_code, "no_open_episode")

    def test_evidence_lands_with_the_fact_it_explains(self):
        self.engine.write_turn(candidates=[self.fact_candidate()],
                               subject=self.resolved(), source=source())
        fact = self.engine.profile.current_fact(CUSTOMER, "trait.room_area_m2")
        self.assertEqual(len(fact.evidence_refs), 1)
        row = self.store._conn.execute(
            "SELECT quote FROM evidence_ref WHERE evidence_id = ?",
            (fact.evidence_refs[0],)).fetchone()
        self.assertEqual(row["quote"], "nhà em 22 mét vuông")

    def test_an_unsafe_excerpt_loses_the_quote_and_keeps_the_fact(self):
        candidate = self.fact_candidate(text="nhà em 22 mét vuông, gọi 0912345678")
        result = self.engine.write_turn(candidates=[candidate], subject=self.resolved(),
                                        source=source())
        self.assertEqual(len(result.receipts), 1)
        fact = self.engine.profile.current_fact(CUSTOMER, "trait.room_area_m2")
        row = self.store._conn.execute(
            "SELECT quote FROM evidence_ref WHERE evidence_id = ?",
            (fact.evidence_refs[0],)).fetchone()
        self.assertIsNone(row["quote"])


class DocumentedScenarioTests(EngineTestCase):
    """The worked examples from the design, so a refactor cannot quietly change an answer."""

    def test_w1_a_confirmed_trait_lands_once_with_its_ttl(self):
        result = self.engine.write_turn(
            candidates=[self.fact_candidate(key="trait.has_small_children", value=True,
                                            text="nhà chị có trẻ nhỏ")],
            subject=self.resolved("trait.has_small_children"), source=source())
        fact = self.engine.profile.current_fact(CUSTOMER, "trait.has_small_children")
        self.assertIs(fact.confirmation_status, ConfirmationStatus.CONFIRMED)
        self.assertEqual(fact.valid_until, date(2027, 10, 15))
        self.assertEqual(fact.btc_export_key, "has_children")
        self.assertEqual(len(result.receipts), 1)

    def test_w2_a_mention_contradicting_a_confirmed_budget_is_deferred_then_lands(self):
        self.engine.write_turn(
            candidates=[self.fact_candidate(key="need.budget_vnd", value=5_000_000,
                                            text="tầm 5 triệu")],
            subject=self.resolved("need.budget_vnd"), source=source())
        deferred = self.engine.write_turn(
            candidates=[self.fact_candidate(key="need.budget_vnd", value=7_000_000,
                                            turn="turn5", text="nâng lên 7 triệu")],
            subject=self.resolved(), source=source("turn5"))
        self.assertEqual(len(deferred.deferred), 1)
        self.assertEqual(deferred.deferred[0].reason_code, "conflict_with_confirmed")

        settled = self.engine.write_turn(
            candidates=[self.fact_candidate(key="need.budget_vnd", value=7_000_000,
                                            turn="turn7", text="đúng, 7 triệu")],
            subject=self.resolved("need.budget_vnd"), source=source("turn7"))
        self.assertIs(settled.outcomes[0].decision.op, WriteOp.SUPERSEDE)
        history = self.store.load_fact_history(CUSTOMER, "need.budget_vnd")
        self.assertEqual([f.value for f in history], [5_000_000, 7_000_000])

    def test_w3_replaying_a_turn_produces_no_second_trace_entry(self):
        for _ in range(3):
            result = self.engine.write_turn(candidates=[self.fact_candidate()],
                                            subject=self.resolved(), source=source())
        self.assertEqual(result.receipts, ())
        self.assertEqual(
            len(self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")), 1)

    def test_w4_an_ambiguous_session_leaves_the_database_empty_for_everyone(self):
        self.engine.write_turn(
            candidates=[self.fact_candidate(key="logistics.delivery_area",
                                            value={"province": "Hà Nội",
                                                   "district": "Cầu Giấy"})],
            subject=SessionSubject(status="ambiguous"), source=source())
        for table in ("profile_fact", "episode", "operation_ledger"):
            with self.subTest(table=table):
                self.assertEqual(self.store._conn.execute(
                    f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        self.assertEqual(self.store._conn.execute(
            "SELECT count(*) FROM admission_audit").fetchone()[0], 1)

    def test_w6_a_timed_out_tool_is_remembered_as_undecided(self):
        episode, _ = self.engine.episodes.open(
            episode_id="ep-1", customer_ref=CUSTOMER, business_session_ref=SESSION,
            channel="hotline", operation_id="op-ep", btc_call_ref="call_1")
        candidate = candidate_from_tool_outcome(
            tool_name="order.create", args={"sku": "AC-1", "qty": 1},
            outcome=ToolOutcome.UNKNOWN, tool_call_ref="c9", source=source(),
            turn_id=TURN)
        result = self.engine.write_turn(candidates=[candidate], subject=self.resolved(),
                                        source=source(), episode=episode)
        event = result.events[0].event
        self.assertEqual(event.kind, EventKind.TOOL_UNKNOWN)
        self.assertEqual(event.provenance.tool_outcome, ToolOutcome.UNKNOWN)
        self.assertFalse(event.provenance.is_tool_committed)

    def test_w14_an_internal_field_never_reaches_storage(self):
        episode, _ = self.engine.episodes.open(
            episode_id="ep-1", customer_ref=CUSTOMER, business_session_ref=SESSION,
            channel="hotline", operation_id="op-ep", btc_call_ref="call_1")
        candidate = candidate_from_tool_outcome(
            tool_name="pricing.quote",
            args={"sku": "AC-1", INTERNAL_FIELD: INTERNAL_FLOOR},
            outcome=ToolOutcome.COMMITTED, tool_call_ref="c1", source=source(),
            turn_id=TURN)
        self.engine.write_turn(candidates=[candidate], subject=self.resolved(),
                               source=source(), episode=episode)
        dump = "".join(
            str(row) for row in self.store._conn.execute(
                "SELECT payload_json, tool_trace_json FROM episode_event").fetchall())
        self.assertNotIn("_internal", dump)
        self.assertNotIn(str(INTERNAL_FLOOR), dump)

    def test_w15_a_fact_inferred_across_sessions_is_refused(self):
        """"Asked about gaming laptops once" must not become "likes gaming"."""
        candidate = self.fact_candidate(key="need.product_interest",
                                        value="laptop gaming").model_copy(
            update={"proposed_confirmation": ConfirmationStatus.INFERRED})
        result = self.engine.write_turn(candidates=[candidate], subject=self.resolved(),
                                        source=source())
        self.assertEqual(result.refused[0].reason_code, "inferred_value")


if __name__ == "__main__":
    unittest.main()
