import json
import tempfile
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.api.improvement import _attach_regressions
from ecommerce_callcenter_agent.improvement.evaluation_suite import freeze_suite
from ecommerce_callcenter_agent.improvement.feedback import record_operator_signal
from ecommerce_callcenter_agent.improvement.gaps import regression_case
from ecommerce_callcenter_agent.improvement.store import ImprovementStore


class EvaluationSuiteTests(unittest.TestCase):
    def test_btc_seed_is_kept_and_regressions_are_scored_for_both_arms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed, extended = root / "seed", root / "extended"
            seed.mkdir()
            extended.mkdir()
            ref = "dataset/btc/policy/chinh-sach-bao-hanh.md#BH-01"
            with ImprovementStore(root / "improvement.sqlite3") as store:
                self.assertEqual(freeze_suite(store, "baseline", seed)["total"], 7)
                gap = record_operator_signal(store, {"kind": "knowledge_gap",
                    "description": "Thiếu điều kiện bảo hành.",
                    "question": "Điều kiện bảo hành máy lọc không khí là gì?"})["gap"]
                store.resolve_gap(gap["id"], status="resolved", resolved_by="qa",
                                  note="Đã bổ sung nguồn", policy_source_refs=[ref],
                                  regression_case=regression_case(gap, policy_source_refs=[ref]))
                suite = freeze_suite(store, "baseline", extended)
            self.assertEqual((suite["btc_cases"], suite["regression_cases"], suite["total"]), (7, 1, 8))
            (sid,) = suite["targeted"]
            row = {"scenario_id": sid, "call": "call_1", "turn": 1,
                   "agent_text": "Hiện em chưa có thông tin bảo hành.", "tool_calls": []}
            report = {"gate": {"result": {"status": "pass", "reasons": []}}}
            for arm in ("control", "candidate"):
                arm_dir = extended / arm
                arm_dir.mkdir()
                (arm_dir / "full.jsonl").write_text(json.dumps(row), encoding="utf-8")
            _attach_regressions(extended, suite, report)
            self.assertEqual(report["gate"]["result"]["status"], "fail")
            row.update(agent_text="Dạ, bảo hành áp dụng theo điều kiện của hãng.",
                       tool_calls=[{"name": "policy.search", "result": {
                           "status": "ok", "items": [{"source": ref.partition("#")[0], "chunk_id": "BH-01"}],
                       }}])
            (extended / "candidate/full.jsonl").write_text(json.dumps(row), encoding="utf-8")
            report = {"gate": {"result": {"status": "pass", "reasons": []}}}
            _attach_regressions(extended, suite, report)
            gate = report["gate"]["result"]
            self.assertEqual(gate["status"], "pass")
            (result,) = gate["regression_results"]
            self.assertFalse(result["control"]["passed"])
            self.assertTrue(result["candidate"]["passed"])
