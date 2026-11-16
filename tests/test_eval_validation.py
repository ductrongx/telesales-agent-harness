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
    def test_unfinished_semantic_sync_returns_failure_manifest_without_secondary_crash(self):
        import run_eval
        from ecommerce_callcenter_agent.evaluation.semantic_invariant import INCOMPLETE, SemanticReport

        semantic = SemanticReport(required=True, gateway_type="test",
                                  auth_verified=True, jobs_pending=1)
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(run_eval, "_conditions", return_value={"semantic_memory": {}}), \
                patch.object(run_eval, "provenance", return_value={}), \
                patch.object(run_eval, "semantic_required", return_value=True), \
                patch.object(run_eval, "preflight", return_value=semantic), \
                patch.object(run_eval, "postflight", return_value=semantic), \
                patch.object(run_eval, "run_both", new=AsyncMock(return_value={})), \
                patch.object(run_eval, "_FRESHNESS", []), \
                patch.object(run_eval, "_RUNNER_STORES", []), redirect_stdout(io.StringIO()):
            result = run_eval.main(["--out", directory, "--configs", "full"])
            manifest = json.loads((Path(directory) / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(result, 1)
        self.assertEqual(manifest["status"], INCOMPLETE)
        self.assertEqual(manifest["conditions"]["semantic_memory"]["jobs_pending"], 1)
        self.assertIsInstance(manifest["error"], str)

    def test_btc_form_writes_the_trace_to_the_named_file(self):
        """`--config <arm> --out trace.jsonl` is the command BTC runs on the hidden set."""
        import run_eval
        from ecommerce_callcenter_agent.evaluation.semantic_invariant import SemanticReport

        semantic = SemanticReport(required=False)
        with tempfile.TemporaryDirectory() as directory:
            produced = Path(directory) / "produced.jsonl"
            produced.write_text('{"row": 1}\n', encoding="utf-8")
            target = Path(directory) / "out" / "baseline.jsonl"
            arm = run_eval.BASELINE
            runs = {arm: {"trace": str(produced), "rows": 1, "scenarios": 1,
                          "turns_failed": 0, "failures": [], "usage": {}}}
            with patch.object(run_eval, "_conditions", return_value={"semantic_memory": {}}), \
                    patch.object(run_eval, "provenance", return_value={}), \
                    patch.object(run_eval, "semantic_required", return_value=False), \
                    patch.object(run_eval, "preflight", return_value=semantic), \
                    patch.object(run_eval, "postflight", return_value=semantic), \
                    patch.object(run_eval, "run_both", new=AsyncMock(return_value=runs)) as run, \
                    patch.object(run_eval, "validate_evaluation", return_value=[]), \
                    patch.object(run_eval, "_FRESHNESS", []), \
                    patch.object(run_eval, "_RUNNER_STORES", []), redirect_stdout(io.StringIO()):
                result = run_eval.main(["--config", arm, "--out", str(target)])
            self.assertEqual(result, 0)
            self.assertEqual(target.read_text(encoding="utf-8"), '{"row": 1}\n')
            self.assertEqual(run.call_args.args[0].configs, [arm])
            self.assertTrue((target.with_suffix(".run") / "run.json").exists())

    def test_a_trace_file_with_both_arms_is_refused(self):
        import run_eval

        with tempfile.TemporaryDirectory() as directory, \
                redirect_stdout(io.StringIO()), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                run_eval.main(["--out", str(Path(directory) / "trace.jsonl")])


class SemanticVerificationTests(unittest.TestCase):
    def test_unreadable_or_unmigrated_memory_cannot_report_completed(self):
        from ecommerce_callcenter_agent.evaluation.semantic_invariant import (
            INCOMPLETE, SemanticReport, postflight, verdict,
        )
        with tempfile.TemporaryDirectory() as directory:
            empty = Path(directory) / "unmigrated.sqlite3"
            empty.touch()
            report = SemanticReport(required=True, gateway_type="local", auth_verified=True)
            postflight([Path(directory) / "missing.sqlite3", empty], report)
        self.assertEqual(len(report.errors), 2)
        self.assertEqual(verdict(report, "completed"), INCOMPLETE)

    def test_baseline_only_cannot_claim_a_semantic_memory_experiment(self):
        from ecommerce_callcenter_agent.evaluation.semantic_invariant import (
            SemanticPreconditionError, preflight,
        )
        with patch("ecommerce_callcenter_agent.evaluation.semantic_invariant.semantic_required",
                   return_value=True), self.assertRaises(SemanticPreconditionError):
            preflight(lambda: None, arms=["baseline_no_memory"])
