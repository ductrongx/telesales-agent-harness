import json
import shutil
import tempfile
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.improvement.feedback import ingest_feedback
from ecommerce_callcenter_agent.improvement.store import ImprovementStore


class FeedbackIngestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.trace = self.root / "full.jsonl"
        self.scenarios = self.root / "scenarios"
        self.scenarios.mkdir()
        self.report = self.root / "report.json"
        scenario = {"scenario_id": "S1", "customer_phone": "0900000000", "calls": {"call_1": {
            "channel": "hotline", "customer_turns": ["I want to order"],
            "success_if": {"tool_called": "order.create", "args_match": {"sku": "SKU"}}
        }}}
        (self.scenarios / "S1.json").write_text(json.dumps(scenario))
        self.store = ImprovementStore(self.root / "improvement.sqlite3")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def write_trace(self, result):
        rows = []
        for turn, text, tools in ((1, "I want to order", [{"name": "order.create",
                "args": {"sku": "SKU", "customer_phone": "0900000000"}, "result": result}]),
                (2, "", [])):
            rows.append({"run_id": "dev-1", "config": "full", "scenario_id": "S1", "call": "call_1",
                         "turn": turn, "customer_text": text, "customer_input_mode": "clean",
                         "agent_text": "Order placed", "tool_calls": tools, "claims": [],
                         "questions": [], "memory_writes": [],
                         "latency": {"ttft_ms": 1, "total_ms": 1}})
        self.trace.write_text("".join(json.dumps(row) + "\n" for row in rows))
        from evals.reference_eval import evaluate, load_scenarios, load_trace
        self.report.write_text(json.dumps({"n_scenarios": 1,
            "system": evaluate(load_scenarios(str(self.scenarios)), load_trace(str(self.trace)))},
            ensure_ascii=False))

    def test_outcome_requires_successful_order_id(self):
        self.write_trace({"order_id": "OD1"})
        result = ingest_feedback(self.store, self.trace, self.scenarios, self.report)
        self.assertEqual(result["call_outcome"], 1)
        event = next(item for item in self.store.feedback() if item["source_type"] == "call_outcome")
        self.assertEqual(event["signal_value"], "confirmed")
        self.assertNotIn("OD1", json.dumps(event))
        self.assertNotIn("0900000000", json.dumps(event))

    def test_failed_order_not_success(self):
        self.write_trace({"error": "price_mismatch"})
        ingest_feedback(self.store, self.trace, self.scenarios, self.report)
        event = next(item for item in self.store.feedback() if item["source_type"] == "call_outcome")
        self.assertEqual(event["signal_value"], "failed")

    def test_missing_tool_result_is_unconfirmed_not_failure(self):
        self.write_trace(None)
        with self.trace.open("r", encoding="utf-8") as stream:
            row = json.loads(stream.readline())
        row["tool_calls"][0].pop("result")
        rows = [row, json.loads(self.trace.read_text(encoding="utf-8").splitlines()[1])]
        self.trace.write_text("".join(json.dumps(item) + "\n" for item in rows), encoding="utf-8")
        from evals.reference_eval import evaluate, load_scenarios, load_trace
        self.report.write_text(json.dumps({"n_scenarios": 1,
            "system": evaluate(load_scenarios(str(self.scenarios)), load_trace(str(self.trace)))},
            ensure_ascii=False))
        ingest_feedback(self.store, self.trace, self.scenarios, self.report)
        event = next(item for item in self.store.feedback() if item["source_type"] == "call_outcome")
        self.assertEqual(event["signal_value"], "unknown")

    def test_feedback_sources_are_distinct_and_idempotent(self):
        self.write_trace({"order_id": "OD1"})
        first = ingest_feedback(self.store, self.trace, self.scenarios, self.report)
        second = ingest_feedback(self.store, self.trace, self.scenarios, self.report)
        self.assertEqual(first["call_outcome"], 1)
        self.assertEqual(first["auto_eval"], 1)
        self.assertEqual(second["feedback_total"], 0)
        self.assertEqual(second["duplicates"], 2)
        self.assertEqual({row["source_type"] for row in self.store.feedback()}, {"call_outcome", "auto_eval"})

    def test_feedback_requires_evidence_files(self):
        self.write_trace({"order_id": "OD1"})
        with self.assertRaises(ValueError):
            ingest_feedback(self.store, self.trace, self.scenarios, self.root / "missing.json")

    def test_copied_frozen_sample_is_rejected_even_outside_test_set_directory(self):
        frozen_copy = self.root / "copied-scenarios"
        frozen_copy.mkdir()
        shutil.copyfile(Path("dataset/btc/test_set/public_sample/SAMPLE-01.json"),
                        frozen_copy / "SAMPLE-01.json")
        with self.assertRaisesRegex(ValueError, "Frozen BTC sample"):
            from ecommerce_callcenter_agent.improvement.corpus import validate_development_scenarios
            validate_development_scenarios(frozen_copy)


if __name__ == "__main__":
    unittest.main()
