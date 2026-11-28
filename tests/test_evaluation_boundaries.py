"""Prevent same-call learning and reused artifacts from inflating BTC metrics."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ecommerce_callcenter_agent.evaluation import runner as evaluation_runner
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

    async def test_trace_uses_first_token_for_streaming_and_total_otherwise(self):
        original_stream = evaluation_runner.AgentRuntime.run_stream
        clock_ms = 0

        async def stream(runtime, request):
            nonlocal clock_ms
            started = clock_ms
            if request.turn_id == "call_1-t1":
                clock_ms = started + 1200
                yield {"type": "first_token"}
                clock_ms = started + 2800
                yield {"type": "sentence"}
            async for event in original_stream(runtime, request):
                clock_ms = started + 5000
                yield event

        with patch.object(evaluation_runner, "time") as clock, \
                patch.object(evaluation_runner.AgentRuntime, "run_stream", stream):
            clock.perf_counter_ns.side_effect = lambda: clock_ms * 1_000_000
            await self.runner().run(self.scenarios, self.trace)

        rows = [json.loads(line) for line in self.trace.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[0]["latency"]["ttft_ms"], 1200)
        self.assertEqual(rows[0]["latency"]["total_ms"], 5000)
        self.assertEqual(rows[1]["latency"]["ttft_ms"], 5000)
        self.assertEqual(rows[1]["latency"]["total_ms"], 5000)
        audit = self.trace.with_suffix(".annotations.jsonl").read_text(encoding="utf-8")
        self.assertEqual(json.loads(audit.splitlines()[0])["first_sentence_ms"], 2800)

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
        self.assertEqual(report.turns_failed, 3)
        # The three customer turns need the model. Both continuation turns complete locally.
        self.assertEqual([(event.completed, event.turns_failed) for event in written],
                         [(1, 1), (2, 2), (3, 2), (4, 3), (5, 3)])

    async def test_seed_history_is_not_silently_dropped(self):
        path = self.scenarios / "scenario.json"
        scenario = json.loads(path.read_text(encoding="utf-8"))
        scenario["calls"]["call_1"]["seed_history"] = [
            {"session_id": "older", "date": "2026-10-01", "summary": "old call"}]
        path.write_text(json.dumps(scenario), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "seed_history"):
            await self.runner().run(self.scenarios, self.trace)
        self.assertFalse(self.trace.exists())

