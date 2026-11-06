"""The adapter, and the measurement that justifies the whole subsystem.

The decisive test is :meth:`ComparisonTests.test_carry_over_improves_with_memory`: it runs the
same scenarios through the same agent twice, once with a store and once with none, writes both
traces, and then grades them with the organisers' own ``reference_eval`` — not a reimplementation
of it. If the memory work does not move ``context_carryover_rate``, that test says so.

The model is scripted. That is not a shortcut: a sampled model makes the comparison a
measurement of two different conversations, and what is under test here is whether a fact
written in call one is available and surfaced in call two. The agent, the graph, the store, the
projections and the grader are all real.
"""
import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from litellm import ModelResponse

from ecommerce_callcenter_agent.evaluation.mentions import mentions, numbers_in
from ecommerce_callcenter_agent.evaluation.runner import (
    BASELINE, FULL, RunConfig, ScenarioRunner,
)
from ecommerce_callcenter_agent.evaluation.scenarios import load_scenarios, plan_for
from ecommerce_callcenter_agent.evaluation.trace import (
    TraceRow, TraceWriter, facts_used_for, unmeasured_metrics,
)

ROOT = Path(__file__).resolve().parents[3]
SAMPLES = ROOT / "dataset" / "btc" / "test_set" / "public_sample"
CUSTOMER = "C001"
PHONE = "0901234567"


def reference_eval():
    """Load the organisers' script by path; it is not an installed module."""
    path = ROOT / "evals" / "reference_eval.py"
    spec = importlib.util.spec_from_file_location("reference_eval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------- unit

class MentionTests(unittest.TestCase):
    def test_a_price_is_recognised_in_the_formats_vietnamese_actually_uses(self):
        for surface in ("giá 1.521.000đ", "còn 1521000 ạ", "khoảng 1521k",
                        "1,521,000 đồng"):
            with self.subTest(surface=surface):
                self.assertTrue(mentions(1_521_000, surface))

    def test_millions_spoken_as_trieu_are_recognised(self):
        self.assertTrue(mentions(7_000_000, "ngân sách 7 triệu"))
        self.assertTrue(mentions(7_000_000, "tầm 7tr thôi"))

    def test_a_different_price_is_not_a_match(self):
        self.assertFalse(mentions(1_521_000, "giá 1.690.000đ"))

    def test_an_abbreviation_offers_both_readings(self):
        """1521k may mean 1,521,000 or the digits themselves; reporting both avoids a miss."""
        self.assertEqual(numbers_in("1521k") & {1521, 1_521_000}, {1521, 1_521_000})

    def test_a_sku_matches_regardless_of_case(self):
        self.assertTrue(mentions("SKU-SN-RUN2", "em gợi ý sku-sn-run2 ạ"))

    def test_a_square_metre_superscript_folds(self):
        self.assertTrue(mentions("22m2", "phòng 22m² ạ"))

    def test_a_boolean_never_matches(self):
        """"Có trẻ nhỏ" states has_children without the word true appearing anywhere."""
        self.assertFalse(mentions(True, "nhà có trẻ nhỏ ạ"))
        self.assertFalse(mentions(False, "false"))

    def test_an_object_matches_through_one_of_its_parts(self):
        area = {"province": "Hà Nội", "district": "Cầu Giấy"}
        self.assertTrue(mentions(area, "giao Cầu Giấy như lần trước nhé"))
        self.assertFalse(mentions(area, "giao Hải Phòng ạ"))


class FactsUsedTests(unittest.TestCase):
    def fact(self, key, value, status="usable"):
        return SimpleNamespace(btc_export_key=key, value=value,
                               is_usable=status == "usable", status=status)

    def test_a_value_spoken_in_the_reply_counts(self):
        used = facts_used_for([self.fact("price_quoted_vnd", 1_521_000)],
                              agent_text="Bên Facebook báo chị 1.521.000đ ạ",
                              tool_calls=[])
        self.assertEqual(used, ["price_quoted_vnd"])

    def test_a_value_passed_to_a_tool_counts(self):
        used = facts_used_for([self.fact("product_advised", "SKU-SN-RUN2")],
                              agent_text="Dạ em lên đơn ngay ạ",
                              tool_calls=[{"name": "order.create",
                                           "args": {"sku": "SKU-SN-RUN2-41-DEN"}}])
        self.assertEqual(used, ["product_advised"])

    def test_a_recalled_fact_never_mentioned_is_not_claimed(self):
        """Otherwise every brief would claim carry-over for its whole contents."""
        used = facts_used_for([self.fact("room_area_m2", 22)],
                              agent_text="Dạ em nghe ạ", tool_calls=[])
        self.assertEqual(used, [])

    def test_a_stale_value_the_agent_repeated_is_not_carry_over(self):
        """Repeating an expired value is a defect to report, not credit to take."""
        used = facts_used_for([self.fact("room_area_m2", 22, status="stale")],
                              agent_text="vẫn phòng 22 mét vuông đúng không ạ",
                              tool_calls=[])
        self.assertEqual(used, [])


class UnmeasuredTests(unittest.TestCase):
    def test_the_adapter_says_which_metrics_it_cannot_compute(self):
        """A metric that flatters itself when the detector is weak is not a measurement."""
        unmeasured = unmeasured_metrics()
        self.assertIn("repeat_question_rate", unmeasured)
        self.assertIn("hallucination_rate", unmeasured)
        for name, reason in unmeasured.items():
            with self.subTest(metric=name):
                self.assertGreater(len(reason), 40)


class ScenarioPlanTests(unittest.TestCase):
    def test_call_dates_accumulate_rather_than_offsetting_from_the_first(self):
        """Both readings agree for two calls and disagree for three."""
        plan = plan_for({
            "scenario_id": "S", "customer_phone": PHONE,
            "calls": {
                "call_1": {"channel": "hotline", "call_date": "2026-09-25",
                           "customer_turns": ["a"]},
                "call_2": {"channel": "hotline", "days_later": 20,
                           "customer_turns": ["b"]},
                "call_3": {"channel": "hotline", "days_later": 5,
                           "customer_turns": ["c"]},
            }})
        self.assertEqual([call.call_date for call in plan.calls],
                         [date(2026, 9, 25), date(2026, 10, 15), date(2026, 10, 20)])

    def test_a_first_call_without_a_date_uses_the_datasets_today(self):
        plan = plan_for({"scenario_id": "S", "customer_phone": PHONE, "calls": {
            "call_1": {"channel": "hotline", "customer_turns": ["a"]}}})
        self.assertEqual(plan.calls[0].call_date, date(2026, 10, 15))

    def test_the_asr_variant_is_taken_when_a_call_has_one(self):
        """The format requires it; reading the clean turns tests the wrong input."""
        plan = plan_for({"scenario_id": "S", "customer_phone": PHONE, "calls": {
            "call_1": {"channel": "hotline", "customer_turns": ["sạch"],
                       "customer_turns_asr": ["sach ko dau"], "input_mode": "asr"}}})
        self.assertEqual(plan.calls[0].turns, ("sach ko dau",))
        # The scenario says "asr"; the trace schema only accepts "asr_transcript".
        self.assertEqual(plan.calls[0].input_mode, "asr_transcript")

    def test_the_declared_mode_is_normalised_to_what_the_trace_accepts(self):
        """A faithful copy of the scenario's spelling would invalidate every row."""
        from ecommerce_callcenter_agent.evaluation.scenarios import INPUT_MODES

        for declared, expected in (("asr", "asr_transcript"), ("text", "clean"),
                                   ("teencode", "chat_teencode"), ("clean", "clean"),
                                   ("something_new", "clean"), (None, "clean")):
            with self.subTest(declared=declared):
                plan = plan_for({"scenario_id": "S", "customer_phone": PHONE, "calls": {
                    "call_1": {"channel": "hotline", "customer_turns": ["a"],
                               "input_mode": declared}}})
                self.assertEqual(plan.calls[0].input_mode, expected)
                self.assertIn(plan.calls[0].input_mode, INPUT_MODES)

    def test_a_hotline_call_arrives_with_the_number_and_a_chat_does_not(self):
        """Handing a chat the phone would skip the cross-channel identification under test."""
        plan = plan_for({"scenario_id": "S", "customer_phone": PHONE, "calls": {
            "call_1": {"channel": "chat_fanpage", "channel_identity": "fb.a.1",
                       "customer_turns": ["a"]},
            "call_2": {"channel": "hotline", "days_later": 1, "customer_turns": ["b"]}}})
        self.assertEqual(plan.calls[0].identifiers, {"fb_id": "fb.a.1"})
        self.assertEqual(plan.calls[1].identifiers, {"phone": PHONE})

    def test_each_call_is_its_own_session(self):
        """Sharing one would carry working state across a gap of days."""
        plan = plan_for({"scenario_id": "S", "customer_phone": PHONE, "calls": {
            "call_1": {"channel": "hotline", "customer_turns": ["a"]},
            "call_2": {"channel": "hotline", "days_later": 1, "customer_turns": ["b"]}}})
        self.assertEqual(len({call.session_id for call in plan.calls}), 2)

    def test_the_public_samples_all_plan_without_error(self):
        plans = load_scenarios(SAMPLES)
        self.assertGreaterEqual(len(plans), 5)
        for plan in plans:
            with self.subTest(scenario=plan.scenario_id):
                self.assertTrue(plan.calls)
                self.assertTrue(all(call.turns for call in plan.calls))


class TraceRowTests(unittest.TestCase):
    def row(self, **kwargs):
        defaults = dict(run_id="r", config=FULL, scenario_id="S", call="call_1", turn=1,
                        customer_text="hỏi giá", agent_text="dạ 1.521.000đ")
        return TraceRow(**{**defaults, **kwargs})

    def test_a_row_carries_every_field_the_schema_requires(self):
        schema = json.loads(
            (ROOT / "dataset" / "btc" / "schemas" / "trace_log.schema.json")
            .read_text(encoding="utf-8"))
        row = self.row().to_json()
        for name in schema["required"]:
            with self.subTest(field=name):
                self.assertIn(name, row)
        self.assertEqual(set(row) - set(schema["properties"]), set())

    def test_optional_fields_are_omitted_rather_than_sent_as_null(self):
        row = self.row().to_json()
        self.assertNotIn("call_brief_latency_ms", row)

    def test_the_writer_produces_one_json_object_per_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out" / "trace.jsonl"
            with TraceWriter(path) as writer:
                writer.write(self.row(turn=1))
                writer.write(self.row(turn=2))
            lines = path.read_text(encoding="utf-8").strip().split("\n")
            self.assertEqual([json.loads(line)["turn"] for line in lines], [1, 2])


# --------------------------------------------------------------------------- e2e

SCENARIO = {
    "scenario_id": "MEM-01",
    "level": "M1",
    "persona": "khach_goi_lai",
    "hard_case": None,
    "customer_phone": PHONE,
    "customer_name": "Khách A",
    "honorific": "chị",
    "calls": {
        "call_1": {
            "channel": "hotline",
            "call_date": "2026-10-15",
            "customer_turns": ["phòng em 22 mét vuông, tư vấn giúp em"],
            "facts_established": {"room_area_m2": 22},
            "expected_outcome": "hen_goi_lai",
        },
        "call_2": {
            "channel": "hotline",
            "days_later": 3,
            "customer_turns": ["chị gọi lại về cái hôm trước"],
            "must_carry_over": ["room_area_m2"],
            "must_not_ask": ["room_area_m2"],
            "memory_expectation": {"room_area_m2": 22},
        },
    },
}


class ScriptedClient:
    """A model that reports the room area on call one and repeats it on call two.

    Written as the ideal agent would answer, because the question under test is whether the
    value is *available* in call two — not whether a sampled model happens to use it.
    """

    def __init__(self, *, remembers: bool = True) -> None:
        self.remembers = remembers

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            entities = []
            if "22 mét vuông" in payload["text"]:
                entities = [{"name": "room_area_m2", "value": 22,
                             "source_turn_id": payload["turn_id"],
                             "source_text": "phòng em 22 mét vuông"}]
            return ModelResponse(choices=[{"message": {"role": "assistant",
                "content": json.dumps({"intent": "tu_van", "entities": entities,
                                        "uncertainties": []})}}])
        prompt = json.dumps(messages, ensure_ascii=False)
        if self.remembers and "room_area_m2" in prompt and "22" in prompt:
            reply = "Dạ vẫn phòng 22 mét vuông của chị đúng không ạ, em gợi ý bản 1HP."
        else:
            reply = "Dạ phòng chị bao nhiêu mét vuông ạ?"
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": reply}}])


class ChangingClient(ScriptedClient):
    """Reports 22 on call one and 30 on call two, so the second call really writes."""

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            payload = json.loads(messages[-1]["content"])
            entities = []
            for surface, value in (("22 mét vuông", 22), ("30 mét vuông", 30)):
                if surface in payload["text"]:
                    # The quote has to be a real substring of the turn: perception rejects an
                    # entity whose evidence does not appear in the text it claims to come
                    # from, and a fabricated quote fails the whole turn.
                    entities = [{"name": "room_area_m2", "value": value,
                                 "source_turn_id": payload["turn_id"],
                                 "source_text": surface}]
            return ModelResponse(choices=[{"message": {"role": "assistant",
                "content": json.dumps({"intent": "tu_van", "entities": entities,
                                        "uncertainties": []})}}])
        return ModelResponse(choices=[{"message": {"role": "assistant",
            "content": "Dạ em ghi nhận phòng 30 mét vuông của chị ạ."}}])


class ResolvingCRM:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return []

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append((name, arguments))
        return SimpleNamespace(ok=True, data={
            "found": True, "customer_id": CUSTOMER,
            "customer": {"customer_id": CUSTOMER, "name": "Khách A", "phone": PHONE},
            "sessions": []})


class ScenarioRunBase(unittest.IsolatedAsyncioTestCase):
    """Shared fixtures. Holds no tests, so a subclass does not re-run its parent's."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.scenarios = self.root / "scenarios"
        self.scenarios.mkdir()
        (self.scenarios / "MEM-01.json").write_text(
            json.dumps(SCENARIO, ensure_ascii=False), encoding="utf-8")

    async def run_config(self, name, *, with_memory: bool) -> Path:
        config = RunConfig(
            name=name, client_factory=lambda: ScriptedClient(remembers=with_memory),
            crm_factory=ResolvingCRM, with_memory=with_memory,
            db_dir=self.root / f"db-{name}")
        trace_path = self.root / f"{name}.jsonl"
        report = await ScenarioRunner(config, run_id="test").run(
            self.scenarios, trace_path)
        self.assertEqual(report.turns_failed, 0, report.failures)
        self.assertEqual(report.rows, 2)
        return trace_path

    def rows(self, path: Path) -> list[dict]:
        return [json.loads(line) for line in
                path.read_text(encoding="utf-8").strip().split("\n")]

    async def test_a_fact_from_call_one_is_recalled_and_surfaced_in_call_two(self):
        rows = self.rows(await self.run_config(FULL, with_memory=True))
        first, second = rows
        self.assertEqual(first["call"], "call_1")
        self.assertEqual([w["key"] for w in first["memory_writes"]], ["room_area_m2"])
        self.assertEqual(first["memory_writes"][0]["value"], 22)
        self.assertEqual(first["facts_used"], [])
        self.assertEqual(second["facts_used"], ["room_area_m2"])

    async def test_the_baseline_carries_nothing_and_asks_again(self):
        rows = self.rows(await self.run_config(BASELINE, with_memory=False))
        for row in rows:
            with self.subTest(call=row["call"]):
                self.assertEqual(row["facts_used"], [])
                self.assertEqual(row["memory_writes"], [])
        self.assertIn("bao nhiêu mét vuông", rows[1]["agent_text"])

    async def test_carry_over_improves_with_memory(self):
        """Graded by the organisers' own script, not by a reimplementation of it."""
        full_path = await self.run_config(FULL, with_memory=True)
        base_path = await self.run_config(BASELINE, with_memory=False)
        module = reference_eval()
        scenarios = module.load_scenarios(str(self.scenarios))

        full = module.context_carryover_rate(scenarios, module.load_trace(str(full_path)))
        base = module.context_carryover_rate(scenarios, module.load_trace(str(base_path)))
        self.assertEqual(full["required"], 1)
        self.assertEqual(full["used"], 1)
        self.assertEqual(full["value"], 100.0)
        self.assertEqual(base["used"], 0)
        self.assertEqual(base["value"], 0.0)

    async def test_a_correct_no_op_is_flagged_for_review_by_the_screening_heuristic(self):
        """A finding about the grader, recorded rather than worked around.

        ``memory_checks`` looks for each ``memory_expectation`` value inside the
        ``memory_writes`` **of that call**. Call two here carries the value over and correctly
        writes nothing: the value did not change, so there is no ``set`` to emit, and the
        design maps a replay to no trace entry on purpose.

        So a correct no-op is indistinguishable from a missing write under this heuristic and
        comes back ``review``. The script's own docstring calls itself a screen that the
        organisers then read by hand, so ``review`` is a flag and not a failure — but the
        tempting fix is to emit a redundant ``set`` to turn the flag green, and that would be
        fabricating a write that never happened. This test exists so nobody does that.
        """
        full_path = await self.run_config(FULL, with_memory=True)
        module = reference_eval()
        checks = module.memory_checks(
            module.load_scenarios(str(self.scenarios)),
            module.load_trace(str(full_path)))
        self.assertEqual([check["verdict"] for check in checks], ["review"])
        self.assertEqual(checks[0]["found_in_memory_writes"], {"room_area_m2": False})

    async def test_a_changed_value_satisfies_the_heuristic_the_way_it_expects(self):
        """When the call really does write, the expected value is where the grader looks."""
        changed = json.loads(json.dumps(SCENARIO))
        changed["scenario_id"] = "MEM-02"
        changed["calls"]["call_2"]["customer_turns"] = [
            "chị đổi sang phòng 30 mét vuông nhé"]
        changed["calls"]["call_2"]["memory_expectation"] = {"room_area_m2": 30}
        (self.scenarios / "MEM-01.json").unlink()
        (self.scenarios / "MEM-02.json").write_text(
            json.dumps(changed, ensure_ascii=False), encoding="utf-8")

        config = RunConfig(
            name=FULL, client_factory=lambda: ChangingClient(),
            crm_factory=ResolvingCRM, with_memory=True, db_dir=self.root / "db-changed")
        trace_path = self.root / "changed.jsonl"
        await ScenarioRunner(config, run_id="test").run(self.scenarios, trace_path)

        module = reference_eval()
        checks = module.memory_checks(
            module.load_scenarios(str(self.scenarios)),
            module.load_trace(str(trace_path)))
        self.assertEqual([check["verdict"] for check in checks], ["likely_ok"])
        rows = self.rows(trace_path)
        self.assertEqual([w["op"] for w in rows[1]["memory_writes"]], ["supersede"])

    async def test_the_trace_trips_no_guardrail_violation(self):
        full_path = await self.run_config(FULL, with_memory=True)
        module = reference_eval()
        violations = module.guardrail_violations(
            module.load_scenarios(str(self.scenarios)),
            module.load_trace(str(full_path)))
        self.assertEqual(violations["total"], 0, violations["examples"])
        self.assertEqual(violations["by_type"]["pii_in_memory_or_text"], 0)

    async def test_latency_is_reported_and_the_brief_is_timed_for_a_returning_caller(self):
        rows = self.rows(await self.run_config(FULL, with_memory=True))
        for row in rows:
            with self.subTest(call=row["call"]):
                self.assertGreater(row["latency"]["total_ms"], 0)
        self.assertNotIn("call_brief_latency_ms", rows[0])
        self.assertIsNotNone(rows[1]["call_brief_latency_ms"])

    async def test_each_configuration_writes_to_its_own_database(self):
        """One run must not be able to read what the other wrote."""
        await self.run_config(FULL, with_memory=True)
        await self.run_config(BASELINE, with_memory=False)
        self.assertTrue((self.root / f"db-{FULL}").is_dir())
        self.assertFalse((self.root / f"db-{BASELINE}").exists())

    async def test_the_written_rows_validate_against_the_published_schema(self):
        from tests.memory.integration.test_recall_engine import check_schema

        schema = json.loads(
            (ROOT / "dataset" / "btc" / "schemas" / "trace_log.schema.json")
            .read_text(encoding="utf-8"))
        for row in self.rows(await self.run_config(FULL, with_memory=True)):
            with self.subTest(turn=row["turn"]):
                self.assertEqual(check_schema(row, schema), [])


class ReportTests(ScenarioRunBase):
    """The report assembly, which the CLI calls and which must not crash on nulls."""

    async def test_grading_both_traces_produces_a_report_naming_what_it_cannot_measure(self):
        import run_eval

        full_path = await self.run_config(FULL, with_memory=True)
        base_path = await self.run_config(BASELINE, with_memory=False)
        graded = run_eval.grade(str(self.scenarios), {
            FULL: {"trace": str(full_path)},
            BASELINE: {"trace": str(base_path)},
        })
        self.assertEqual(graded[FULL]["context_carryover_rate"]["value"], 100.0)
        self.assertEqual(graded[BASELINE]["context_carryover_rate"]["value"], 0.0)
        for config in (FULL, BASELINE):
            with self.subTest(config=config):
                self.assertIsNone(graded[config]["repeat_question_rate"])
                self.assertIsNone(graded[config]["hallucination_rate"])
                self.assertIsNotNone(graded[config]["latency"])

    async def test_the_report_is_json_serialisable(self):
        """It is written to disk, so a value that cannot serialise loses the whole run."""
        import run_eval

        full_path = await self.run_config(FULL, with_memory=True)
        report = {
            "runs": {FULL: {"trace": str(full_path)}},
            "metrics": run_eval.grade(str(self.scenarios),
                                       {FULL: {"trace": str(full_path)}}),
            "unmeasured": unmeasured_metrics(),
        }
        json.dumps(report, ensure_ascii=False)

    async def test_the_reference_script_loads_from_the_path_the_organisers_ship(self):
        import run_eval

        module = run_eval.load_reference_eval()
        for name in ("load_scenarios", "load_trace", "context_carryover_rate",
                     "memory_checks", "guardrail_violations", "latency"):
            with self.subTest(function=name):
                self.assertTrue(callable(getattr(module, name)))


if __name__ == "__main__":
    unittest.main()
