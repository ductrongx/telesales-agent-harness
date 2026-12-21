"""Offline tests for scripts/improvement/c5_ab_report.py (no LLM, no network)."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("c5_ab_report", REPO_ROOT / "scripts" / "improvement" / "c5_ab_report.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

SID = "SYN-001"


def _write_arm(root: Path, name: str, latencies: list[int], usage: dict,
               exemplars: list[list[str]] | None) -> Path:
    arm = root / name
    arm.mkdir()
    rows = []
    for i, ms in enumerate(latencies, start=1):
        rows.append({"run_id": name, "config": "full", "scenario_id": SID, "call": "call_1",
                     "turn": i, "customer_text": f"khach noi luot {i} " + "x" * 150,
                     "agent_text": "Dạ em kiểm tra ạ.", "tool_calls": [],
                     "latency": {"ttft_ms": ms // 2, "total_ms": ms, "ttfa_ms": None}})
    (arm / "full.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    (arm / "run.json").write_text(json.dumps({"llm_usage": usage}), encoding="utf-8")
    if exemplars is not None:
        side = [{"run_id": name, "scenario_id": SID, "call": "call_1", "turn": i + 1,
                 "release_id": "rel_x", "exemplar_ids": ids} for i, ids in enumerate(exemplars)]
        (arm / "full.improvement.jsonl").write_text(
            "\n".join(json.dumps(r) for r in side) + "\n", encoding="utf-8")
    return arm


class C5AbReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        scen = root / "scenarios"
        scen.mkdir()
        (scen / f"{SID}.json").write_text(json.dumps({"scenario_id": SID, "calls": []}), encoding="utf-8")
        self.scenarios = scen
        self.control = _write_arm(root, "control", [1000, 1000, 1000, 1000],
                                  {"calls": 4, "input_tokens": 1000, "output_tokens": 100,
                                   "cached_input_tokens": 500, "estimated_cost_usd": 0.001}, None)
        self.candidate = _write_arm(root, "candidate", [3000, 1000, 3000, 1000],
                                    {"calls": 8, "input_tokens": 3000, "output_tokens": 300,
                                     "cached_input_tokens": 600, "estimated_cost_usd": 0.003},
                                    [["skill_a"], [], ["skill_b", "ex_1"], []])
        # Isolate the official evaluator and the target-failure detector.
        self._orig = (R.run_reference_eval, R.run_target_failure)
        R.run_reference_eval = lambda trace, scen: {
            "task_success_rate": {"value": 100.0}, "context_carryover_rate": {"value": 50.0},
            "repeat_question_rate": {"value": 0.0}, "hallucination_rate": {"value": 0.0},
            "guardrail_violations": {"total": 0, "by_type": {}}}
        R.run_target_failure = lambda arm, scen, variant: {
            "journeys_checked": 1, "journeys_with_failure": 0,
            "unsupported_rate": {"numerator": 0, "denominator": 1, "rate": 0.0},
            "reversals_without_new_evidence": 0}

    def tearDown(self):
        R.run_reference_eval, R.run_target_failure = self._orig
        self.tmp.cleanup()

    def test_report(self):
        rep = R.build_report(self.control, self.candidate, self.scenarios)
        inj = rep["candidate"]["skill_injection"]
        self.assertEqual((inj["injected_turns"], inj["total_turns"]), (2, 4))
        self.assertAlmostEqual(inj["trigger_rate"], 0.5)
        self.assertEqual([t["turn"] for t in inj["injected"]], [1, 3])
        self.assertEqual(len(inj["injected"][0]["customer_text"]), 100)
        self.assertEqual(inj["latency_split"]["injected"], {"n": 2, "mean_total_ms": 3000.0})
        self.assertEqual(inj["latency_split"]["not_injected"], {"n": 2, "mean_total_ms": 1000.0})
        self.assertEqual(rep["control"]["skill_injection"]["injected_turns"], 0)

        lat = rep["candidate"]["cost"]["latency_total_ms"]
        self.assertEqual(lat["n"], 4)
        self.assertEqual(lat["p95_ms"], 3000.0)
        self.assertFalse(lat["p95_reliable"])
        self.assertEqual(rep["candidate"]["cost"]["total_tokens"], 3300)
        self.assertAlmostEqual(rep["candidate"]["cost"]["cached_ratio"], 0.2)

        gate = rep["gate"]
        for key in ("task_success_rate", "guardrail_violation_rate", "token_usage",
                    "llm_calls", "latency_p95_ms", "deadline_unsupported_rate"):
            self.assertIn(key, gate["keys_used"])
        self.assertEqual(gate["candidate_metrics"]["task_success_rate"], 1.0)
        self.assertEqual(gate["result"]["status"], "fail")
        self.assertTrue(any("token_usage" in r for r in gate["result"]["reasons"]))
        self.assertIn("token_usage", gate["result"]["regressions"])

    def test_p95_reliable_threshold(self):
        self.assertFalse(R.latency_stats([1.0] * 29)["p95_reliable"])
        self.assertTrue(R.latency_stats([1.0] * 30)["p95_reliable"])
        self.assertEqual(R.percentile(list(range(1, 101)), 0.95), 95)

    def test_markdown(self):
        md = R.to_markdown(R.build_report(self.control, self.candidate, self.scenarios))
        self.assertIn("trigger_rate", md)
        self.assertIn("fail", md)


if __name__ == "__main__":
    unittest.main()
