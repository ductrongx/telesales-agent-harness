"""scripts/eval/latency_report.py: BTC's latency rules on one run's trace."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "latency_report", ROOT / "scripts" / "eval" / "latency_report.py")
latency_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(latency_report)


def _write_run(directory: Path, totals, *, workers=1, ttft=None, generated=None) -> Path:
    trace = directory / "full.jsonl"
    rows = [{"scenario_id": "S", "call": "call_1", "turn": index + 1,
             "latency": {"total_ms": total, "ttft_ms": (ttft or totals)[index], "ttfa_ms": None}}
            for index, total in enumerate(totals)]
    trace.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    run_dir = directory / "full.run"
    run_dir.mkdir()
    (run_dir / "run.json").write_text(json.dumps({"conditions": {
        "workers": workers, "environment": {"model": "deepseek/deepseek-flash"}}}),
        encoding="utf-8")
    if generated is not None:
        (run_dir / "full.annotations.jsonl").write_text(
            "\n".join(json.dumps({"ttft_gen_ms": value}) for value in generated) + "\n",
            encoding="utf-8")
    return trace


class LatencyReportTests(unittest.TestCase):
    def test_the_first_three_turns_are_dropped_as_warm_up(self):
        with tempfile.TemporaryDirectory() as directory:
            totals = [60000, 50000, 40000] + [2000] * 110
            result = latency_report.report(_write_run(Path(directory), totals))
        btc = result["btc_rule_drop_first_3"]["total"]
        everything = result["reference_eval_all_turns"]["total"]
        self.assertEqual(btc["n"], 110)
        self.assertEqual(btc["max_ms"], 2000)          # the slow warm-up turns are gone
        self.assertEqual(everything["max_ms"], 60000)  # the grader keeps them
        self.assertEqual(result["warnings"], [])
        self.assertTrue(result["meets_m1_targets"]["total_p95"])

    def test_concurrency_and_too_few_turns_are_flagged(self):
        with tempfile.TemporaryDirectory() as directory:
            result = latency_report.report(_write_run(Path(directory), [2000] * 20, workers=4))
        joined = " ".join(result["warnings"])
        self.assertIn("4 phiên đồng thời", joined)
        self.assertIn("≥ 100", joined)

    def test_streaming_reports_btc_ttft_from_the_first_generated_token(self):
        with tempfile.TemporaryDirectory() as directory:
            totals = [5000] * 105
            first_sentence = [3500] * 105
            first_token = [1200] * 105
            result = latency_report.report(_write_run(
                Path(directory), totals, ttft=first_sentence, generated=first_token))
        btc = result["btc_rule_drop_first_3"]
        self.assertTrue(result["streaming"])
        self.assertEqual(btc["ttft_first_token"]["p95_ms"], 1200)
        self.assertEqual(btc["ttft"]["p95_ms"], 3500)
        self.assertTrue(result["meets_m1_targets"]["ttft_p95"])   # judged on the token


if __name__ == "__main__":
    unittest.main()
