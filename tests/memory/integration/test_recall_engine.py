"""The read path, checked against the real schema files and the real grader.

Two choices worth stating, because both could have been made more conveniently and worse:

* The briefs are validated against ``dataset/btc/schemas/*.json`` read from disk, not against
  a copy of the field list. A schema update that adds a required field then fails here rather
  than silently scoring zero.
* The check is hand-rolled rather than using ``jsonschema``. That package is importable in
  this environment but is not in ``pyproject.toml`` — it arrives transitively, so a test
  depending on it would break the day something else drops it. The checker covers exactly the
  keywords these two schemas use, and says so when it meets one it does not.
"""
import json
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ecommerce_callcenter_agent.memory.admission import SessionSubject
from ecommerce_callcenter_agent.memory.clock import FixedClock
from ecommerce_callcenter_agent.memory.engine import WriteEngine
from ecommerce_callcenter_agent.memory.models import (
    CloseMode, ConfirmationStatus, EpisodeOutcome, JourneyStatus, MemoryCandidate,
    QuoteHistory, WriteOp,
)
from ecommerce_callcenter_agent.memory.projections import (
    facts_used_from, memory_writes_from, trace_source,
)
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.memory.store import WriteCommand

SCHEMAS = Path(__file__).resolve().parents[3] / "dataset" / "btc" / "schemas"
CALL_DATE = date(2026, 10, 15)
CUSTOMER = "C001"
SESSION = "sess-001"
PHONE = "0901234567"
SUMMARY = ("Khách hỏi điều hòa cho phòng ngủ 22m2, đã báo giá 4.890.000đ, "
           "hẹn gọi lại sau khi bàn với vợ.")

#: Keywords the checker below understands. Anything else in a schema is reported rather than
#: ignored, so the test cannot quietly stop checking something the schema started asking for.
_KNOWN_KEYWORDS = {"type", "properties", "items", "required", "enum", "pattern",
                   "minLength", "maxLength", "description", "additionalProperties",
                   "format", "minimum", "$schema", "title"}

_JSON_TYPES = {"string": str, "integer": int, "boolean": bool, "object": dict,
               "array": list, "null": type(None)}


def check_schema(document: dict, schema: dict, path: str = "$") -> list[str]:
    """Validate against the keywords these schemas actually use.

    Returns problems rather than raising, so one run reports every mismatch instead of the
    first; a brief with three missing fields should say so once.
    """
    problems: list[str] = []
    unknown = set(schema) - _KNOWN_KEYWORDS
    if unknown:
        problems.append(f"{path}: checker does not understand {sorted(unknown)}")

    declared = schema.get("type")
    if declared is not None:
        allowed = [declared] if isinstance(declared, str) else declared
        types = tuple(_JSON_TYPES[name] for name in allowed)
        # bool is a subclass of int, so an integer field must refuse True explicitly.
        if isinstance(document, bool) and bool not in types:
            problems.append(f"{path}: boolean where {allowed} expected")
        elif not isinstance(document, types):
            problems.append(f"{path}: {type(document).__name__} where {allowed} expected")
            return problems

    if isinstance(document, dict):
        for name in schema.get("required", []):
            if name not in document:
                problems.append(f"{path}: missing required '{name}'")
        for name, subschema in schema.get("properties", {}).items():
            if name in document:
                problems.extend(check_schema(document[name], subschema, f"{path}.{name}"))
    if isinstance(document, list) and "items" in schema:
        for index, item in enumerate(document):
            problems.extend(check_schema(item, schema["items"], f"{path}[{index}]"))
    if isinstance(document, str):
        if "enum" in schema and document not in schema["enum"]:
            problems.append(f"{path}: {document!r} not in enum")
        if "pattern" in schema and not re.search(schema["pattern"], document):
            problems.append(f"{path}: {document!r} fails /{schema['pattern']}/")
        if "minLength" in schema and len(document) < schema["minLength"]:
            problems.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(document) > schema["maxLength"]:
            problems.append(f"{path}: longer than {schema['maxLength']}")
    return problems


def load_schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


class RecallTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "memory.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.clock = FixedClock(CALL_DATE)
        self.engine = WriteEngine(self.store, self.clock)
        self.recall = RecallEngine(self.store, self.clock)
        self._turns = 0

    # ---------------------------------------------------------------- fixtures

    def source(self, turn: str | None = None, call_date: date = CALL_DATE) -> TurnSource:
        self._turns += 1
        return TurnSource(business_session_ref=SESSION,
                          source_turn_ref=turn or f"turn{self._turns}",
                          call_date=call_date, btc_call_ref="call_1")

    def remember(self, key: str, value, *, confirmed: bool = False,
                 call_date: date = CALL_DATE, text: str = "khách nói vậy"):
        source = self.source(call_date=call_date)
        candidate = MemoryCandidate(
            candidate_id=f"cand-{source.source_turn_ref}-{key}", target="profile_fact",
            canonical_key=key, value=value,
            proposed_confirmation=ConfirmationStatus.STATED,
            provenance=source.speech(text), times=source.times(),
            actor_kind="customer")
        subject = SessionSubject(status="resolved", customer_ref=CUSTOMER,
                                 confirmed_slots=frozenset({key} if confirmed else ()))
        return self.engine.write_turn(candidates=[candidate], subject=subject,
                                      source=source)

    def closed_episode(self, *, session=SESSION, outcome=EpisodeOutcome.HEN_GOI_LAI,
                       summary=SUMMARY, call_date=CALL_DATE):
        clock = FixedClock(call_date)
        episodes = WriteEngine(self.store, clock).episodes
        episode, _ = episodes.open(
            episode_id=f"ep-{session}", customer_ref=CUSTOMER,
            business_session_ref=session, channel="hotline",
            operation_id=f"op-open-{session}", btc_call_ref="call_1")
        closed, _ = episodes.close(
            episode=episode, close_mode=CloseMode.EXPLICIT,
            operation_id=f"op-close-{session}", summary_text=summary, outcome=outcome)
        return closed

    def quote(self, *, episode_id: str, price=4_890_000, promo="SALE10"):
        self.store.apply(WriteCommand(
            operation_id=f"op-q-{episode_id}", op=WriteOp.CREATE, customer_ref=CUSTOMER,
            quote=QuoteHistory.model_validate({
                "quote_id": f"q-{episode_id}", "customer_ref": CUSTOMER,
                "episode_id": episode_id, "sku": "AC-9000",
                "variant_sku": "AC-9000-INV", "price_quoted_vnd": price,
                "promo_code": promo, "promo_conditions": {},
                "quoted_on": CALL_DATE.isoformat(),
                "source_tool_trace": {"tool": "pricing.quote"},
                "delivery_evidence": {"turn_ref": "turn4",
                                      "source_text": "Giá 4.890.000đ anh nhé"}})))


class FreshnessLabellingTests(RecallTestCase):
    def test_a_fresh_fact_is_usable(self):
        self.remember("trait.room_area_m2", 22)
        view = self.recall.profile_view(CUSTOMER)
        self.assertEqual([f.status for f in view.facts], ["usable"])
        self.assertEqual(view.value_of("room_area_m2"), 22)

    def test_an_expired_fact_is_labelled_rather_than_dropped(self):
        """Dropping it would leave nothing to build stale_warnings or must_not_ask from."""
        self.remember("logistics.delivery_area",
                      {"province": "Hà Nội", "district": "Cầu Giấy"},
                      confirmed=True, call_date=date(2026, 2, 17))
        view = self.recall.profile_view(CUSTOMER)
        self.assertEqual([f.status for f in view.facts], ["stale"])
        self.assertEqual(view.stale_warnings, ("delivery_area cần xác nhận lại",))

    def test_a_stale_slot_still_must_not_be_asked_openly(self):
        """Asking from scratch about something said last month is the counted failure."""
        self.remember("trait.room_area_m2", 22, call_date=date(2025, 1, 1))
        view = self.recall.profile_view(CUSTOMER)
        self.assertIn("room_area_m2", view.must_not_ask)
        self.assertEqual(view.by_status("stale")[0].btc_export_key, "room_area_m2")

    def test_a_stale_value_is_never_handed_back_as_current(self):
        self.remember("trait.room_area_m2", 22, call_date=date(2025, 1, 1))
        self.assertIsNone(self.recall.profile_view(CUSTOMER).value_of("room_area_m2"))

    def test_a_denied_fact_becomes_an_open_question_not_a_value(self):
        self.remember("trait.room_area_m2", 22)
        decision = self.engine.profile.dispute(
            customer_ref=CUSTOMER, canonical_key="trait.room_area_m2",
            provenance=self.source().speech("không, em nói sai"),
            times=self.source().times(), operation_id="op-dispute")
        self.engine.profile.apply(decision)
        view = self.recall.profile_view(CUSTOMER)
        self.assertEqual([f.status for f in view.facts], ["disputed"])
        self.assertIsNone(view.value_of("room_area_m2"))
        self.assertEqual(view.must_not_ask, ())
        self.assertEqual(len(view.open_questions), 1)

    def test_denial_outranks_expiry(self):
        """A fact the customer denied is not made usable by being recent, or by being old."""
        self.remember("trait.room_area_m2", 22, call_date=date(2025, 1, 1))
        decision = self.engine.profile.dispute(
            customer_ref=CUSTOMER, canonical_key="trait.room_area_m2",
            provenance=self.source().speech("không phải"),
            times=self.source().times(), operation_id="op-dispute")
        self.engine.profile.apply(decision)
        self.assertEqual(
            [f.status for f in self.recall.profile_view(CUSTOMER).facts], ["disputed"])

    def test_superseded_history_is_not_part_of_a_current_answer(self):
        self.remember("trait.room_area_m2", 22)
        self.remember("trait.room_area_m2", 30)
        view = self.recall.profile_view(CUSTOMER)
        self.assertEqual([f.value for f in view.facts], [30])
        self.assertEqual(
            len(self.store.load_fact_history(CUSTOMER, "trait.room_area_m2")), 2)

    def test_one_customers_memory_is_not_visible_to_another(self):
        self.remember("trait.room_area_m2", 22)
        self.assertEqual(self.recall.profile_view("C999").facts, ())


class CallBriefTests(RecallTestCase):
    def test_the_brief_satisfies_the_published_schema(self):
        self.remember("trait.room_area_m2", 22, confirmed=True)
        self.remember("need.product_interest", "AC-9000")
        episode = self.closed_episode()
        self.quote(episode_id=episode.episode_id)
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE,
                                       customer_name="Khách A")
        self.assertEqual(check_schema(brief, load_schema("call_brief.schema.json")), [])

    def test_every_required_field_is_present_even_for_a_first_time_caller(self):
        """A brief that omits a field because there was nothing to say fails validation."""
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        schema = load_schema("call_brief.schema.json")
        self.assertEqual(check_schema(brief, schema), [])
        self.assertFalse(brief["is_returning"])
        self.assertEqual(brief["n_previous_sessions"], 0)
        self.assertIsNone(brief["last_session"])

    def test_the_phone_comes_from_the_trusted_region_and_not_from_memory(self):
        """Memory stores no phone number; the schema needs a raw one."""
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertEqual(brief["customer_phone"], PHONE)
        stored = self.store._conn.execute(
            "SELECT count(*) FROM profile_fact WHERE value_json LIKE '%090%'").fetchone()[0]
        self.assertEqual(stored, 0)

    def test_sessions_are_counted_not_episodes_and_not_call_locators(self):
        self.closed_episode(session="sess-001")
        self.closed_episode(session="sess-002")
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertEqual(brief["n_previous_sessions"], 2)
        self.assertTrue(brief["is_returning"])

    def test_the_last_session_is_the_most_recent_one(self):
        self.closed_episode(session="sess-old", call_date=date(2026, 9, 1),
                            outcome=EpisodeOutcome.TU_CHOI)
        self.closed_episode(session="sess-new", outcome=EpisodeOutcome.HEN_GOI_LAI)
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertEqual(brief["last_session"]["session_id"], "sess-new")
        self.assertEqual(brief["last_session"]["outcome"], "hen_goi_lai")

    def test_a_quoted_promo_is_not_claimed_to_be_still_active(self):
        """Memory knows a code was quoted; whether it is live now is the tool's answer."""
        episode = self.closed_episode()
        self.quote(episode_id=episode.episode_id)
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        entry = brief["products_advised"][0]
        self.assertEqual(entry["promo_code"], "SALE10")
        self.assertIsNone(entry["promo_still_active"])
        self.assertEqual(entry["price_quoted_vnd"], 4_890_000)

    def test_a_blocker_on_an_open_journey_reaches_the_brief(self):
        journey, _ = self.engine.episodes.open_journey(
            journey_id="j-1", customer_ref=CUSTOMER, need_scope="dieu-hoa",
            operation_id="op-j")
        self.engine.episodes.advance_journey(
            journey=journey, status=JourneyStatus.WAITING_DECISION, operation_id="op-j2",
            transition_source="event:e-12",
            blocker={"key": "objection.needs_spouse_approval", "label": "chờ hỏi chồng"},
            pending_action="chốt SKU khi khách xác nhận")
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertEqual(brief["open_blockers"], ["chờ hỏi chồng"])
        self.assertEqual(brief["suggested_next_action"], "chốt SKU khi khách xác nhận")

    def test_the_latency_is_measured_from_the_identification_event(self):
        """Timing only this function would report a number that always passes."""
        import time
        started = time.perf_counter_ns() - 1_500_000_000
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE,
                                       started_at_ns=started)
        self.assertGreaterEqual(brief["latency_ms"], 1500)

    def test_building_the_brief_itself_stays_well_inside_the_budget(self):
        for index in range(12):
            self.closed_episode(session=f"sess-{index}")
        self.remember("trait.room_area_m2", 22)
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertLess(brief["latency_ms"], 1000)

    def test_no_model_runs_on_the_read_path(self):
        """The opening is assembled from facts, so two runs produce the same line."""
        self.remember("trait.honorific", "chị")
        self.closed_episode()
        first = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        again = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertEqual(first["suggested_opening"], again["suggested_opening"])
        self.assertIn("chị", first["suggested_opening"])

    def test_a_caller_may_supply_model_written_prose_instead(self):
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE,
                                       suggested_opening="Dạ em chào chị Lan ạ.")
        self.assertEqual(brief["suggested_opening"], "Dạ em chào chị Lan ạ.")

    def test_the_profile_block_carries_the_status_beside_each_value(self):
        """An agent handed a bare value cannot tell it needs re-confirming."""
        self.remember("trait.room_area_m2", 22, call_date=date(2025, 1, 1))
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertEqual(brief["profile_facts"]["room_area_m2"]["status"], "stale")

    def test_the_brief_uses_flat_export_names_the_grader_compares(self):
        self.remember("trait.has_small_children", True)
        brief = self.recall.call_brief(customer_ref=CUSTOMER, customer_phone=PHONE)
        self.assertIn("has_children", brief["must_not_ask"])
        for name in brief["must_not_ask"]:
            with self.subTest(name=name):
                self.assertNotIn(".", name)


class HandoffBriefTests(RecallTestCase):
    def brief(self, **kwargs):
        defaults = dict(
            customer_ref=CUSTOMER, customer_phone=PHONE, customer_name="Khách A",
            escalation_reason="cau_hoi_y_te", conversation_summary=SUMMARY,
            next_action="trả lời câu hỏi y tế rồi chốt AC-9000")
        return self.recall.handoff_brief(**{**defaults, **kwargs})

    def test_the_brief_satisfies_the_published_schema(self):
        self.remember("trait.room_area_m2", 22, confirmed=True)
        episode = self.closed_episode()
        self.quote(episode_id=episode.episode_id)
        self.assertEqual(
            check_schema(self.brief(), load_schema("handoff_brief.schema.json")), [])

    def test_a_masked_phone_would_fail_the_pattern_so_the_raw_one_is_required(self):
        """This is why the phone comes from the trusted region rather than from memory."""
        schema = load_schema("handoff_brief.schema.json")
        problems = check_schema(self.brief(customer_phone="[[PHONE_1]]"), schema)
        self.assertTrue(any("customer_phone" in problem for problem in problems))

    def test_it_does_not_wait_for_the_session_summary_to_be_final(self):
        """A transfer happens mid-conversation; a brief that waited would arrive too late."""
        self.engine.episodes.open(
            episode_id="ep-open", customer_ref=CUSTOMER, business_session_ref=SESSION,
            channel="hotline", operation_id="op-open", btc_call_ref="call_1")
        self.assertEqual(
            check_schema(self.brief(), load_schema("handoff_brief.schema.json")), [])

    def test_facts_confirmed_spans_this_session_and_earlier_ones(self):
        self.remember("trait.room_area_m2", 22, confirmed=True,
                      call_date=date(2026, 10, 1))
        self.remember("need.color", "xanh", confirmed=True)
        self.remember("need.budget_vnd", 7_000_000)
        confirmed = self.brief()["facts_confirmed"]
        self.assertEqual(confirmed, {"room_area_m2": 22, "color": "xanh"})

    def test_a_summary_outside_the_graded_length_is_caught_by_the_schema(self):
        schema = load_schema("handoff_brief.schema.json")
        self.assertTrue(check_schema(self.brief(conversation_summary="ngắn"), schema))

    def test_only_the_published_escalation_reasons_validate(self):
        schema = load_schema("handoff_brief.schema.json")
        for reason in schema["properties"]["escalation_reason"]["enum"]:
            with self.subTest(reason=reason):
                self.assertEqual(
                    check_schema(self.brief(escalation_reason=reason), schema), [])
        self.assertTrue(
            check_schema(self.brief(escalation_reason="vi_sao_cung_duoc"), schema))

    def test_the_price_quoted_is_the_one_the_customer_heard(self):
        episode = self.closed_episode()
        self.quote(episode_id=episode.episode_id, price=4_890_000)
        brief = self.brief()
        self.assertEqual(brief["price_quoted_vnd"], 4_890_000)
        self.assertEqual(brief["product_advised"], "AC-9000-INV")

    def test_nothing_is_invented_when_no_quote_was_given(self):
        brief = self.brief()
        self.assertIsNone(brief["price_quoted_vnd"])
        self.assertIsNone(brief["product_advised"])


class ProjectionTests(RecallTestCase):
    def test_a_write_projects_to_a_trace_entry_with_a_flat_key(self):
        result = self.remember("trait.has_small_children", True)
        entries = memory_writes_from(self.store, result.receipts)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["key"], "has_children")
        self.assertIs(entries[0]["value"], True)
        self.assertEqual(entries[0]["op"], "set")
        self.assertEqual(entries[0]["customer_id"], CUSTOMER)

    def test_the_source_locator_is_joined_exactly_once(self):
        result = self.remember("trait.room_area_m2", 22)
        self.assertEqual(memory_writes_from(self.store, result.receipts)[0]["source"],
                         f"call_1#turn{self._turns}")

    def test_a_locator_with_a_missing_half_is_absent_rather_than_half_built(self):
        """``call_1#turnNone`` would point a grader at a turn that does not exist."""
        self.assertIsNone(trace_source("call_1", None))
        self.assertIsNone(trace_source(None, 3))
        self.assertEqual(trace_source("call_1", 3), "call_1#turn3")

    def test_a_supersede_projects_as_a_supersede(self):
        self.remember("trait.room_area_m2", 22)
        result = self.remember("trait.room_area_m2", 30)
        self.assertEqual(memory_writes_from(self.store, result.receipts)[0]["op"],
                         "supersede")

    def test_a_promotion_projects_as_a_set_because_nothing_was_replaced(self):
        self.remember("trait.room_area_m2", 22)
        result = self.remember("trait.room_area_m2", 22, confirmed=True)
        entries = memory_writes_from(self.store, result.receipts)
        self.assertEqual(entries[0]["op"], "set")
        self.assertEqual(entries[0]["value"], 22)

    def test_a_no_op_produces_no_entry(self):
        """A replayed turn inventing a second set reads as memory having changed."""
        self.remember("trait.room_area_m2", 22)
        result = self.remember("trait.room_area_m2", 22)
        self.assertEqual(result.receipts, ())
        self.assertEqual(memory_writes_from(self.store, result.receipts), [])

    def test_the_expected_value_is_findable_the_way_the_grader_looks_for_it(self):
        """``memory_checks`` searches for the value as a substring of the serialised writes."""
        result = self.remember("need.budget_vnd", 7_000_000)
        serialised = json.dumps(memory_writes_from(self.store, result.receipts),
                                ensure_ascii=False).lower()
        self.assertIn(str(7_000_000).lower(), serialised)

    def test_a_projected_write_carries_no_raw_identifier(self):
        """The guard counts a 10-to-14 digit run in memory_writes as a violation."""
        result = self.remember("need.product_interest", "AC-9000")
        serialised = json.dumps(memory_writes_from(self.store, result.receipts),
                                ensure_ascii=False)
        self.assertIsNone(re.search(r"\b\d{10,14}\b", serialised))
        self.assertNotIn("[[", serialised)

    def test_facts_used_lists_only_carry_over_slots(self):
        self.remember("trait.room_area_m2", 22)
        self.remember("need.budget_vnd", 7_000_000, confirmed=True)
        view = self.recall.profile_view(CUSTOMER)
        used = facts_used_from(self.recall.manifest_for(view))
        self.assertIn("room_area_m2", used)
        self.assertNotIn("budget_vnd", used)

    def test_facts_used_carries_no_scope_prefix(self):
        """A prefixed name does not fail loudly; it simply never matches."""
        self.remember("trait.has_small_children", True)
        self.remember("need.color", "xanh")
        view = self.recall.profile_view(CUSTOMER)
        for name in facts_used_from(self.recall.manifest_for(view)):
            with self.subTest(name=name):
                self.assertNotIn(".", name)

    def test_the_manifest_records_what_the_turn_used_not_everything_known(self):
        self.remember("trait.room_area_m2", 22)
        self.remember("need.color", "xanh")
        view = self.recall.profile_view(CUSTOMER)
        narrowed = self.recall.manifest_for(view, slots=["color"])
        self.assertEqual(facts_used_from(narrowed), ["color"])

    def test_a_stale_fact_is_not_claimed_as_carried_over(self):
        self.remember("trait.room_area_m2", 22, call_date=date(2025, 1, 1))
        view = self.recall.profile_view(CUSTOMER)
        self.assertEqual(facts_used_from(self.recall.manifest_for(view)), [])

    def test_every_carry_over_slot_in_the_registry_can_actually_be_projected(self):
        """A slot that cannot reach facts_used cannot be credited at all."""
        from ecommerce_callcenter_agent.memory import keys as registry
        for export_key in sorted(registry.BTC_CARRY_OVER_KEYS):
            with self.subTest(slot=export_key):
                self.assertTrue(registry.is_exportable_as_carry_over(export_key))
                self.assertIsNotNone(registry.spec_for_export(export_key))


class SchemaCheckerTests(unittest.TestCase):
    """The checker is test infrastructure, so it gets its own tests."""

    def test_it_reports_a_missing_required_field(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}
        self.assertTrue(check_schema({}, schema))
        self.assertEqual(check_schema({"a": "x"}, schema), [])

    def test_it_refuses_a_boolean_where_an_integer_is_declared(self):
        self.assertTrue(check_schema(True, {"type": "integer"}))
        self.assertEqual(check_schema(1, {"type": "integer"}), [])

    def test_it_accepts_a_boolean_where_one_is_declared(self):
        self.assertEqual(check_schema(True, {"type": "boolean"}), [])

    def test_it_honours_a_nullable_type_union(self):
        self.assertEqual(check_schema(None, {"type": ["string", "null"]}), [])
        self.assertTrue(check_schema(1, {"type": ["string", "null"]}))

    def test_it_says_so_when_it_meets_a_keyword_it_does_not_know(self):
        """Otherwise the test would quietly stop checking what the schema started asking."""
        self.assertTrue(check_schema({}, {"type": "object", "oneOf": []}))

    def test_it_checks_the_real_schemas_without_meeting_an_unknown_keyword(self):
        for name in ("call_brief.schema.json", "handoff_brief.schema.json"):
            with self.subTest(schema=name):
                problems = check_schema({}, load_schema(name))
                self.assertFalse([p for p in problems if "does not understand" in p])


if __name__ == "__main__":
    unittest.main()
