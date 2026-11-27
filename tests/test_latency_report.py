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


def _write_run(directory: Path, totals, *, workers=1, ttft=None, generated=None,
               said=None) -> Path:
    trace = directory / "full.jsonl"
    rows = [{"scenario_id": "S", "call": "call_1", "turn": index + 1,
             "customer_text": "Dạ" if said is None else said[index],
             "latency": {"total_ms": total, "ttft_ms": (ttft or totals)[index], "ttfa_ms": None}}
            for index, total in enumerate(totals)]
    trace.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    run_dir = directory / "full.run"
    run_dir.mkdir()
    (run_dir / "run.json").write_text(json.dumps({"conditions": {
        "workers": workers, "environment": {"model": "deepseek/deepseek-flash"}}}),
        encoding="utf-8")
    if generated is not None:
        lines = [json.dumps({"scenario_id": "S", "call": "call_1", "turn": index + 1,
                             "ttft_gen_ms": value})
                 for index, value in enumerate(generated) if value is not None]
        (run_dir / "full.annotations.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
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

    def test_paired_run_uses_the_annotations_for_the_requested_arm(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            trace = _write_run(base, [5000] * 105, generated=[1200] * 105)
            baseline = [{"scenario_id": "S", "call": "call_1", "turn": turn,
                         "ttft_gen_ms": 4700} for turn in range(1, 106)]
            (base / "full.run" / "baseline_no_memory.annotations.jsonl").write_text(
                "".join(json.dumps(row) + "\n" for row in baseline), encoding="utf-8")
            result = latency_report.report(trace)
        self.assertEqual(result["btc_rule_drop_first_3"]["ttft_first_token"]["p95_ms"], 1200)

    def test_the_hosts_end_of_call_rows_are_not_customer_turns(self):
        with tempfile.TemporaryDirectory() as directory:
            totals = [3000] * 3 + [4000, 900] * 60
            said = ["Dạ"] * 3 + ["Giá bao nhiêu em?", ""] * 60
            result = latency_report.report(_write_run(Path(directory), totals, said=said))
        btc = result["btc_rule_drop_first_3"]["total"]
        self.assertEqual(btc["n"], 60)
        self.assertEqual(btc["p50_ms"], 4000)        # the 0.9 s continuations are not counted
        self.assertEqual(result["continuation_rows_excluded"], 60)
        self.assertEqual(result["reference_eval_all_turns"]["total"]["n"], 123)

    def test_a_turn_with_no_streamed_token_has_ttft_equal_to_total(self):
        with tempfile.TemporaryDirectory() as directory:
            totals = [5000] * 105
            generated = [1200] * 52 + [None] * 53      # half the turns streamed nothing
            result = latency_report.report(_write_run(
                Path(directory), totals, generated=generated))
        ttft = result["btc_rule_drop_first_3"]["ttft_first_token"]
        self.assertEqual(ttft["n"], 102)               # every measured turn, none dropped
        self.assertEqual(ttft["p95_ms"], 5000)         # the unstreamed ones count at Total


if __name__ == "__main__":
    unittest.main()
