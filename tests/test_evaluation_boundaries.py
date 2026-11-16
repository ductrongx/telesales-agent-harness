"""Prevent same-call learning and reused artifacts from inflating BTC metrics."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ecommerce_callcenter_agent.evaluation.runner import FULL, RunConfig, ScenarioRunner
from tests.memory.e2e.test_evaluation_adapter import (
    SCENARIO, ScriptedClient, ResolvingCRM,
)


class EvaluationBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scenarios = self.root / "scenarios"
        self.scenarios.mkdir()
        scenario = json.loads(json.dumps(SCENARIO))
        scenario["calls"]["call_1"]["customer_turns"].append("Vâng, tư vấn tiếp giúp em")
        (self.scenarios / "scenario.json").write_text(
            json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
        self.trace = self.root / "full.jsonl"

    def runner(self, annotator=None, on_progress=None):
        return ScenarioRunner(RunConfig(
            name=FULL, client_factory=ScriptedClient, crm_factory=ResolvingCRM,
            db_dir=self.root / "memory", annotator=annotator, on_progress=on_progress))

    async def test_same_call_learning_never_becomes_prior_call_credit(self):
        await self.runner().run(self.scenarios, self.trace)
        self.assertFalse(self.trace.with_suffix(".improvement.jsonl").exists())
        rows = [json.loads(line) for line in self.trace.read_text(encoding="utf-8").splitlines()]
        rows_by_turn = {(row["call"], row["turn"]): row for row in rows}
        self.assertEqual(rows_by_turn[("call_1", 1)]["memory_writes"][0]["source"],
                         "call_1#turn1")
        self.assertEqual(rows_by_turn[("call_1", 2)]["facts_used"], [])
        self.assertEqual(rows_by_turn[("call_2", 1)]["facts_used"], ["room_area_m2"])
        audit = [json.loads(line) for line in self.trace.with_suffix(
            ".annotations.jsonl").read_text(encoding="utf-8").splitlines()]
        audit_by_turn = {(row["call"], row["turn"]): row for row in audit}
        self.assertEqual(audit_by_turn[("call_1", 2)]["prior_facts"], [])
        self.assertEqual(audit_by_turn[("call_2", 1)]["prior_facts"][0]["value"], 22)

    async def test_existing_store_is_rejected_before_trace_is_created(self):
        await self.runner().run(self.scenarios, self.trace)
        other_trace = self.root / "again.jsonl"
        with self.assertRaisesRegex(FileExistsError, "reused evaluation memory"):
            await self.runner().run(self.scenarios, other_trace)
        self.assertFalse(other_trace.exists())

    async def test_annotation_failure_preserves_raw_turn_but_never_fabricates_scored_row(self):
        class BrokenAnnotator:
            async def annotate(self, **kwargs):
                raise ValueError("invalid evidence")
        events = []
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            await self.runner(BrokenAnnotator(), on_progress=events.append).run(
                self.scenarios, self.trace)
        raw = [json.loads(line) for line in self.trace.with_suffix(
            ".raw.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(raw[0]["status"], "completed")
        self.assertIn("22 mét vuông", raw[0]["row"]["agent_text"])
        self.assertEqual(self.trace.read_text(encoding="utf-8"), "")
        self.assertEqual([(event.status, event.completed) for event in events],
                         [("running", 0)])

    async def test_progress_counts_persisted_turns_across_call_boundaries(self):
        events = []

        def capture(event):
            persisted = self.trace.read_text(encoding="utf-8").splitlines()
            self.assertEqual(event.completed, len(persisted))
            events.append(event)

        await self.runner(on_progress=capture).run(self.scenarios, self.trace)
        self.assertEqual([(event.status, event.completed) for event in events],
                         [("running", 0), ("written", 1), ("running", 1),
                          ("written", 2), ("running", 2), ("written", 3),
                          ("running", 3), ("written", 4), ("running", 4),
                          ("written", 5)])
        self.assertEqual(events[-1].call, "call_2")

    async def test_failed_agent_turns_are_processed_but_not_reported_as_successful(self):
        class FailedClient:
            async def acompletion(self, **kwargs):
                raise RuntimeError("model unavailable")

        events = []
        runner = self.runner(on_progress=events.append)
        runner.config.client_factory = FailedClient
        report = await runner.run(self.scenarios, self.trace)
        written = [event for event in events if event.status == "written"]
        self.assertEqual(report.turns_failed, 5)
        self.assertEqual([(event.completed, event.turns_failed) for event in written],
                         [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5)])

    async def test_seed_history_is_not_silently_dropped(self):
        path = self.scenarios / "scenario.json"
        scenario = json.loads(path.read_text(encoding="utf-8"))
        scenario["calls"]["call_1"]["seed_history"] = [
            {"session_id": "older", "date": "2026-10-01", "summary": "old call"}]
        path.write_text(json.dumps(scenario), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "seed_history"):
            await self.runner().run(self.scenarios, self.trace)
        self.assertFalse(self.trace.exists())

    async def test_continuity_records_unsynced_memory_at_the_call_boundary(self):
        runner = self.runner()
        with patch("ecommerce_callcenter_agent.evaluation.runner.semantic_required", return_value=True), \
                patch.object(ScenarioRunner, "_drain_semantic"):
            await runner.run(self.scenarios, self.trace)
        self.assertTrue(any(item["call"] == "call_2" and item["outstanding"].get("pending", 0) > 0
                            for item in runner.semantic_freshness))


class NamespaceIsolationTests(unittest.TestCase):
    def test_long_names_and_sanitized_aliases_do_not_share_a_collection(self):
        from ecommerce_callcenter_agent.evaluation.runner import _collection_name
        cases = [
            ("run" * 50, "full", "scenario-a", "nonce"),
            ("run" * 50, "full", "scenario-b", "nonce"),
            ("run" * 50, "full", "scenario-a", "other-nonce"),
            ("run" * 50, "baseline_no_memory", "scenario-a", "nonce"),
            ("run" * 50, "full", "scenario/a", "nonce"),
            ("run" * 50, "full", "scenario_a", "nonce"),
        ]
        collections = [_collection_name(*case) for case in cases]
        self.assertEqual(len(set(collections)), len(cases))
        self.assertTrue(all(len(name) <= 64 for name in collections))
