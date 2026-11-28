import json
import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from ecommerce_callcenter_agent.evaluation.validation import validate_evaluation


class TraceValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.scenarios = root / "scenarios"
        self.scenarios.mkdir()
        self.trace = root / "full.jsonl"
        (self.scenarios / "S.json").write_text(json.dumps({
            "scenario_id": "S", "customer_phone": "0901234567", "calls": {
                "call_1": {"customer_turns": ["Câu đầu", "Câu sau"]}}}), encoding="utf-8")

    def row(self, turn):
        return {"run_id": "test", "config": "full", "scenario_id": "S", "call": "call_1",
                "turn": turn, "customer_text": "" if turn == 3 else ("Câu đầu" if turn == 1 else "Câu sau"),
                "agent_text": "Em hỗ trợ ạ.", "questions": [], "claims": [],
                "tool_calls": [], "facts_used": [], "memory_writes": [],
                "customer_input_mode": "clean", "latency": {"ttft_ms": 10, "total_ms": 10}}

    def check(self, rows):
        self.trace.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        return validate_evaluation(self.scenarios, self.trace)

    def test_complete_trace_matches_schema_and_exact_input(self):
        self.assertEqual(self.check([self.row(1), self.row(2), self.row(3)]), [])

    def test_contiguous_prefix_is_not_complete_coverage(self):
        self.assertTrue(any("Missing trace coverage" in e for e in self.check([self.row(1)])))

    def test_duplicate_turn_cannot_mask_missing_turn(self):
        errors = self.check([self.row(1), self.row(1)])
        self.assertTrue(any("Duplicate turn" in e for e in errors))
        self.assertTrue(any("Missing trace coverage" in e for e in errors))

    def test_schema_types_reject_boolean_as_turn_integer(self):
        row = self.row(1)
        row["turn"] = True
        self.assertTrue(any("integer" in e for e in self.check([row, self.row(2)])))

    def test_baseline_must_not_claim_memory(self):
        rows = [self.row(1), self.row(2), self.row(3)]
        for row in rows:
            row["config"] = "baseline_no_memory"
        rows[0]["facts_used"] = ["room_area_m2"]
        self.assertTrue(any("baseline cannot" in e for e in self.check(rows)))

    def test_different_customer_input_is_not_same_scenario_run(self):
        row = self.row(1)
        row["customer_text"] = "Lời khách khác"
        self.assertTrue(any("customer_text differs" in e for e in self.check([row, self.row(2)])))

    def test_nonverbatim_claim_evidence_is_rejected(self):
        row = self.row(1)
        row["claims"] = [{"field": "price_vnd", "value": 100000, "text": "Giá 100000đ"}]
        self.assertTrue(any("evidence" in e for e in self.check([row, self.row(2)])))

    def test_unknown_extra_turn_is_rejected(self):
        errors = self.check([self.row(1), self.row(2), self.row(3), self.row(4)])
        self.assertTrue(any("unknown scenario/call/turn" in e for e in errors))

    def test_empty_agent_turn_is_not_scored_as_clean_silence(self):
        row = self.row(1)
        row["agent_text"] = ""
        self.assertTrue(any("empty agent response" in e for e in self.check([row, self.row(2), self.row(3)])))


class EvaluationCommandStatusTests(unittest.TestCase):
    def test_evaluation_tracing_requires_an_explicit_opt_in(self):
        import run_eval
        from langsmith.utils import tracing_is_enabled

        async def check_tracing(args):
            self.assertEqual(tracing_is_enabled(), args.langsmith)
            return {}

        with tempfile.TemporaryDirectory() as directory, \
                patch.dict("os.environ", {"LANGSMITH_TRACING": "true",
                                          "LANGCHAIN_TRACING_V2": "true",
                                          "LANGSMITH_API_KEY": "local-test-key"}), \
                patch.object(run_eval, "_conditions", return_value={}), \
                patch.object(run_eval, "run_both", side_effect=check_tracing), \
                redirect_stdout(io.StringIO()):
            for name, flags in (("default", []), ("opt-in", ["--langsmith"])):
                with self.subTest(name=name):
                    self.assertEqual(run_eval.main([
                        "--out", str(Path(directory) / name), "--config", "full", *flags]), 0)

    def test_a_failed_run_returns_a_failure_manifest_without_secondary_crash(self):
        import run_eval

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(run_eval, "_conditions", return_value={}), \
                patch.object(run_eval, "run_both",
                             new=AsyncMock(side_effect=RuntimeError("boom"))), \
                redirect_stdout(io.StringIO()):
            result = run_eval.main(["--out", directory, "--configs", "full"])
            manifest = json.loads((Path(directory) / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(result, 1)
        self.assertEqual(manifest["status"], "failed")
        self.assertIn("boom", manifest["error"])

    def test_btc_form_writes_the_trace_to_the_named_file(self):
        """`--config <arm> --out trace.jsonl` is the command BTC runs on the hidden set."""
        import run_eval

        async def produce_trace(args):
            arm, = args.configs
            trace = Path(args.out) / f"{arm}.jsonl"
            trace.write_text('{"row": 1}\n', encoding="utf-8")
            trace.with_suffix(".annotations.jsonl").write_text("{}\n", encoding="utf-8")
            return {arm: {"trace": str(trace), "rows": 1, "scenarios": 1,
                          "turns_failed": 0, "failures": [], "usage": {}}}

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(run_eval, "_conditions", return_value={}), \
                patch.object(run_eval, "run_both", new=AsyncMock(side_effect=produce_trace)), \
                patch.object(run_eval, "validate_evaluation", return_value=[]), \
                redirect_stdout(io.StringIO()):
            output = Path(directory) / "out"
            for arm, filename in ((run_eval.FULL, "full.jsonl"),
                                  (run_eval.BASELINE, "baseline.jsonl")):
                with self.subTest(arm=arm):
                    target = output / filename
                    result = run_eval.main(["--config", arm, "--out", str(target)])
                    self.assertEqual(result, 0)
                    self.assertEqual(target.read_text(encoding="utf-8"), '{"row": 1}\n')
            self.assertEqual(sorted(path.name for path in output.iterdir()),
                             ["baseline.jsonl", "full.jsonl"])

            target = output / "debug.jsonl"
            result = run_eval.main(["--config", run_eval.FULL, "--out", str(target),
                                    "--keep-run-artifacts"])
            self.assertEqual(result, 0)
            self.assertTrue(target.is_file())
            diagnostics = target.with_suffix(".run")
            self.assertTrue((diagnostics / "run.json").is_file())
            self.assertTrue((diagnostics / "full.annotations.jsonl").is_file())

    def test_failed_btc_run_leaves_no_trace_or_diagnostics(self):
        import run_eval

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(run_eval, "_conditions", return_value={}), \
                patch.object(run_eval, "run_both",
                             new=AsyncMock(side_effect=RuntimeError("boom"))), \
                redirect_stdout(io.StringIO()) as stdout:
            target = Path(directory) / "full.jsonl"
            result = run_eval.main(["--config", run_eval.FULL, "--out", str(target)])
            self.assertEqual(result, 1)
            self.assertIn("boom", stdout.getvalue())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_a_trace_file_with_both_arms_is_refused(self):
        import run_eval

        with tempfile.TemporaryDirectory() as directory, \
                redirect_stdout(io.StringIO()), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                run_eval.main(["--out", str(Path(directory) / "trace.jsonl")])
