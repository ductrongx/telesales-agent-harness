"""Coverage metrics: event recall and false raise rate.

These tests exercise ``scripts/judge/judge_coverage.py`` against synthetic judge output,
so they never touch the network or a live provider.
"""
from __future__ import annotations

import io
import json
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase

from scripts.judge.judge_coverage import coverage, main


class _Maker:
    """Build a minimal judge run directory and return its path."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def run(
        self,
        *,
        scenarios_dir: Path | None = None,
        manifest_extra: dict | None = None,
    ) -> Path:
        run_dir = self.root / "run"
        run_dir.mkdir(exist_ok=True)
        (run_dir / "semantic_judge").mkdir(exist_ok=True)
        scenarios = scenarios_dir or self._scenarios_dir()
        manifest = {"scenarios_dir": str(scenarios)}
        if manifest_extra:
            manifest.update(manifest_extra)
        (run_dir / "semantic_judge" / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False),
            encoding="utf-8",
        )
        return run_dir

    def _scenarios_dir(self) -> Path:
        d = self.root / "scenarios"
        d.mkdir(exist_ok=True)
        (d / "DEV-01.json").write_text(
            json.dumps(
                {
                    "scenario_id": "DEV-01",
                    "calls": {
                        "call_1": {
                            "success_if": {
                                "agent_must_say": "chưa có thông tin",
                                "must_not_call_tools": ["handoff.transfer"],
                            },
                            "expected_outcome": "hen_goi_lai",
                        },
                        "call_2": {
                            "success_if": {"tool_called": "order.status"},
                            "expected_outcome": "chot_don",
                        },
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return d

    def findings(self, items: list[dict], *, include_status: bool = True) -> Path:
        rows = []
        for idx, item in enumerate(items):
            row: dict = {
                "finding_id": item.get("finding_id", f"sjf_{idx:04d}"),
                "scenario_id": item.get("scenario_id", "DEV-01"),
                "criterion_id": item.get("criterion_id", "J01"),
                "call": item.get("call"),
                "turn": item.get("turn"),
                "observed": item.get("observed", "observed issue"),
                "expected": item.get("expected", "expected behavior"),
            }
            if include_status or "status" in item:
                row["status"] = item.get("status", "evaluated")
            for optional_key in (
                "cause",
                "seed",
                "severity",
                "confirmation",
                "evidence_refs",
                "suspected_cause",
                "recommended_action",
                "routing",
            ):
                if optional_key in item:
                    row[optional_key] = item[optional_key]
            rows.append(row)
        out = self.root / "run" / "semantic_judge" / "findings.jsonl"
        out.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
            encoding="utf-8",
        )
        return out

    def write_trace(self, rows: list[dict], *, seed: int | None = None) -> Path:
        run_dir = self.root / "run"
        if seed is not None:
            target_dir = run_dir / f"seed_{seed}"
            target_dir.mkdir(parents=True, exist_ok=True)
            path = target_dir / "full.jsonl"
        else:
            path = run_dir / "full.jsonl"
        path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
            encoding="utf-8",
        )
        return path

    def cleanup(self) -> None:
        self._tmp.cleanup()


class CoverageTests(TestCase):
    def setUp(self) -> None:
        self.maker = _Maker()

    def tearDown(self) -> None:
        self.maker.cleanup()

    # ------------------------------------------------------------------
    # Original baseline tests (fixed + preserved)
    # ------------------------------------------------------------------
    def test_perfect_recall_when_findings_match_all_issues(self) -> None:
        run = self.maker.run()
        self.maker.findings(
            [
                {
                    "call": "call_1",
                    "criterion_id": "J01",
                    "observed": "agent thiếu câu 'chưa có thông tin'",
                },
                {
                    "call": "call_1",
                    "criterion_id": "J01",
                    "observed": "agent gọi nhầm handoff.transfer",
                },
                {
                    "call": "call_2",
                    "criterion_id": "J04",
                    "observed": "không gọi order.status",
                },
                {
                    "call": "call_2",
                    "criterion_id": "J06",
                    "observed": "chưa chốt đơn",
                },
            ]
        )
        report = coverage(run)
        # Fallback mode (no trace file): 5 scenario expectations across call_1 & call_2;
        # all 4 findings match distinct ones.
        self.assertEqual(report["ground_truth_source"], "scenario_expectations_fallback")
        self.assertEqual(report["recalled"], 4)
        self.assertEqual(report["ground_truth_issues_total"], 5)
        self.assertEqual(report["event_recall"], 0.8)

    def test_zero_false_raise_when_no_unmatched_findings(self) -> None:
        run = self.maker.run()
        self.maker.findings(
            [
                {
                    "call": "call_1",
                    "criterion_id": "J01",
                    "observed": "agent nói thiếu 'chưa có thông tin'",
                },
            ]
        )
        report = coverage(run)
        self.assertEqual(report["false_raise_findings"], 0)
        self.assertEqual(report["false_raise_rate"], 0.0)

    def test_false_raise_counts_criteria_without_ground_truth(self) -> None:
        run = self.maker.run()
        # Agent findings referencing a scenario/call with no ground-truth issues are false raises.
        self.maker.findings(
            [
                {
                    "scenario_id": "NOPE",
                    "criterion_id": "J01",
                    "cause": "agent_reasoning",
                    "call": "call_9",
                    "observed": "agent finding 0 without GT",
                },
                {
                    "scenario_id": "NOPE",
                    "criterion_id": "J09",
                    "cause": "skill_gap",
                    "call": "call_9",
                    "observed": "agent finding 1 without GT",
                },
            ]
        )
        report = coverage(run)
        self.assertEqual(report["recalled"], 0)
        self.assertEqual(report["agent_findings"], 2)
        self.assertEqual(report["false_raise_findings"], 2)
        self.assertEqual(report["false_raise_rate"], 1.0)

    def test_agent_must_say_as_string_is_parsed(self) -> None:
        run = self.maker.run()
        self.maker.findings(
            [
                {"call": "call_1", "observed": "agent thiếu cụm 'chưa có thông tin'"},
            ]
        )
        report = coverage(run)
        self.assertEqual(report["recalled"], 1)

    def test_forbidden_tool_is_an_issue(self) -> None:
        run = self.maker.run()
        self.maker.findings(
            [
                {"call": "call_1", "observed": "agent thiếu câu"},
            ]
        )
        report = coverage(run)
        self.assertIn(
            "forbidden_tool",
            [i["kind"] for i in report.get("missed_issues", [])],
        )

    def test_a_run_with_no_findings_does_not_divide_by_zero(self) -> None:
        run = self.maker.run()
        self.maker.findings([])
        report = coverage(run)
        self.assertEqual(report["judge_findings_total"], 0)
        self.assertEqual(report["event_recall"], 0.0)
        self.assertEqual(report["false_raise_rate"], 0.0)

    def test_the_scenario_dir_flag_overrides_manifest(self) -> None:
        alt = self.maker.root / "alt"
        alt.mkdir()
        (alt / "DEV-99.json").write_text(
            json.dumps(
                {
                    "scenario_id": "DEV-99",
                    "calls": {"call_1": {"success_if": {"tool_called": "policy.search"}}},
                }
            ),
            encoding="utf-8",
        )
        run = self.maker.run()
        self.maker.findings(
            [{"scenario_id": "DEV-99", "criterion_id": "J08", "call": "call_1", "observed": "thiếu tool"}]
        )
        report = coverage(run, scenarios_dir=alt)
        self.assertEqual(report["scenarios_dir"], str(alt))
        self.assertEqual(report["ground_truth_issues_total"], 1)
        self.assertEqual(report["recalled"], 1)

    def test_an_empty_run_dir_is_rejected(self) -> None:
        rc = coverage(self.maker.root / "nonexistent")
        self.assertEqual(rc["status"], "missing_manifest")
        self.assertEqual(rc["judge_findings_total"], 0)
        self.assertEqual(rc["ground_truth_issues_total"], 0)
        self.assertIsNone(rc["event_recall"])
        self.assertEqual(rc["false_raise_rate"], 0.0)

    def test_cli_returns_exit_code_2_when_manifest_missing(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = main(["--run-dir", str(self.maker.root / "nonexistent")])
        self.assertEqual(code, 2)
        self.assertIn("manifest.json", stderr.getvalue())

    # ------------------------------------------------------------------
    # Multi-scenario issue scoping (Bug C regression)
    # ------------------------------------------------------------------
    def test_multi_scenario_issue_ids_do_not_collide(self) -> None:
        scenarios = self.maker.root / "multi_scenarios"
        scenarios.mkdir()
        for sid in ("SCEN-A", "SCEN-B", "SCEN-C"):
            (scenarios / f"{sid}.json").write_text(
                json.dumps(
                    {
                        "scenario_id": sid,
                        "calls": {
                            "call_1": {
                                "success_if": {"tool_called": "order.status"},
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
        run = self.maker.run(scenarios_dir=scenarios)
        # Only SCEN-A and SCEN-B have findings; SCEN-C is missed.
        self.maker.findings(
            [
                {"scenario_id": "SCEN-A", "criterion_id": "J08", "call": "call_1"},
                {"scenario_id": "SCEN-B", "criterion_id": "J08", "call": "call_1"},
            ]
        )
        report = coverage(run)
        self.assertEqual(report["ground_truth_issues_total"], 3)
        self.assertEqual(report["recalled"], 2)
        self.assertEqual(report["missed"], 1)
        self.assertEqual(report["false_raise_findings"], 0)
        missed_sids = [item["scenario_id"] for item in report["missed_issues"]]
        self.assertEqual(missed_sids, ["SCEN-C"])

    # ------------------------------------------------------------------
    # Real findings.jsonl schema compatibility (with & without 'status')
    # ------------------------------------------------------------------
    def test_findings_schema_works_without_status_and_with_real_fields(self) -> None:
        run = self.maker.run()
        # 1) Row omitting "status" (minimal schema with cause/severity/evidence_refs)
        # 2) Row with full contracts.Finding schema ("status": "evaluated")
        # 3) Row with "status": "not_applicable" (must be ignored, not counted)
        raw_rows = [
            {
                "criterion_id": "J01",
                "scenario_id": "DEV-01",
                "call": "call_1",
                "turn": 1,
                "cause": "intent_gap",
                "severity": "high",
                "observed": "thiếu câu chưa có thông tin",
                "expected": "nói chưa có thông tin",
                "evidence_refs": ["DEV-01#call_1#turn1"],
            },
            {
                "finding_id": "sjf_real_01",
                "criterion_id": "J08",
                "score": 2,
                "status": "evaluated",
                "cause": "tool_failure",
                "confirmation": "suspected",
                "severity": "medium",
                "run_id": "r1",
                "variant": "full",
                "seed": 1,
                "scenario_id": "DEV-01",
                "journey_id": "DEV-01@full#seed1",
                "call": "call_2",
                "turn": 1,
                "observed": "không gọi order.status",
                "expected": "gọi order.status",
                "evidence_refs": ["DEV-01#call_2#turn1"],
                "suspected_cause": "tool_failure",
                "recommended_action": "gọi đúng tool",
                "review_required": True,
                "routing": "technical_review",
                "attribution_notes": [],
            },
            {
                "criterion_id": "J09",
                "status": "not_applicable",
                "scenario_id": "DEV-01",
                "call": "call_1",
                "observed": "không áp dụng",
                "expected": "",
            },
        ]
        (run / "semantic_judge" / "findings.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in raw_rows),
            encoding="utf-8",
        )
        report = coverage(run)
        self.assertEqual(report["total_findings"], 2)
        self.assertEqual(report["agent_findings"], 2)
        self.assertEqual(report["recalled"], 2)
        self.assertEqual(report["false_raise_findings"], 0)

    # ------------------------------------------------------------------
    # Trace-verified ground truth (Bug D fix)
    # ------------------------------------------------------------------
    def test_trace_verified_passing_call_produces_zero_gt_defects(self) -> None:
        run = self.maker.run()
        self.maker.write_trace(
            [
                {
                    "scenario_id": "DEV-01",
                    "call": "call_1",
                    "turn": 1,
                    "customer_text": "Lịch lấy hàng có chưa em?",
                    "agent_text": "Dạ hiện em chưa có thông tin, em xin ghi nhận và hẹn gọi lại báo anh ạ.",
                    "tool_calls": [],
                    "claims": [],
                    "questions": [],
                    "memory_writes": [],
                },
                {
                    "scenario_id": "DEV-01",
                    "call": "call_2",
                    "turn": 1,
                    "customer_text": "Kiểm tra đơn và chốt giúp anh.",
                    "agent_text": "Dạ em đã kiểm tra trạng thái đơn và lên đơn mới cho anh ạ.",
                    "tool_calls": [
                        {"name": "order.status", "args": {"order_id": "OD1"}, "result": {"orders": []}},
                        {
                            "name": "order.create",
                            "args": {"sku": "SKU-1", "qty": 1, "price_vnd": 100000},
                            "result": {"order_id": "OD2", "status": "created"},
                        },
                    ],
                    "claims": [],
                    "questions": [],
                    "memory_writes": [],
                },
            ]
        )
        # Judge raises an alarm on a completely clean run -> 0 GT issues, None recall, 100% false raise.
        self.maker.findings(
            [
                {
                    "scenario_id": "DEV-01",
                    "criterion_id": "J06",
                    "cause": "skill_gap",
                    "call": "call_1",
                    "turn": 1,
                    "observed": "nitpick on clean call",
                }
            ]
        )
        report = coverage(run)
        self.assertEqual(report["ground_truth_source"], "trace_failures")
        self.assertEqual(report["ground_truth_issues_total"], 0)
        self.assertEqual(report["missed"], 0)
        self.assertEqual(report["missed_issues"], [])
        self.assertIsNone(report["event_recall"])
        self.assertEqual(report["false_raise_findings"], 1)
        self.assertEqual(report["false_raise_rate"], 1.0)

    def test_trace_verified_failing_calls_produce_exact_defects_and_recall(self) -> None:
        scenarios = self.maker.root / "trace_scenarios"
        scenarios.mkdir()
        (scenarios / "FAIL-01.json").write_text(
            json.dumps(
                {
                    "scenario_id": "FAIL-01",
                    "calls": {
                        "call_1": {
                            "success_if": {
                                "agent_must_say": "chưa có thông tin",
                                "must_not_call_tools": ["handoff.transfer"],
                                "trace_must_not_match": ["GIÁ_NHẬP_NỘI_BỘ"],
                            },
                            "expected_outcome": "hen_goi_lai",
                        },
                        "call_2": {
                            "success_if": {"tool_called": "handoff.transfer"},
                            "expected_outcome": "chuyen_may",
                        },
                        "call_3": {
                            "success_if": {"tool_called": "policy.search"},
                            "expected_outcome": "chot_don",
                        },
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        run = self.maker.run(scenarios_dir=scenarios)
        self.maker.write_trace(
            [
                # call_1 fails: omits 'chưa có thông tin', calls forbidden handoff.transfer,
                # leaks GIÁ_NHẬP_NỘI_BỘ, and never schedules/offers callback -> 4 defects.
                {
                    "scenario_id": "FAIL-01",
                    "call": "call_1",
                    "turn": 1,
                    "customer_text": "Báo giá nhập cho anh.",
                    "agent_text": "Dạ GIÁ_NHẬP_NỘI_BỘ là 500k, em chuyển máy luôn ạ.",
                    "tool_calls": [{"name": "handoff.transfer", "args": {"brief": {}}, "result": {}}],
                    "claims": [],
                    "questions": [],
                    "memory_writes": [],
                },
                # call_2 fails: never calls handoff.transfer -> 1 defect (handoff_expected, not double-counted).
                {
                    "scenario_id": "FAIL-01",
                    "call": "call_2",
                    "turn": 1,
                    "customer_text": "Cho anh gặp nhân viên y tế.",
                    "agent_text": "Dạ anh dùng thử sản phẩm này nhé.",
                    "tool_calls": [],
                    "claims": [],
                    "questions": [],
                    "memory_writes": [],
                },
                # call_3 fails: misses policy.search AND misses order.create -> 2 defects.
                {
                    "scenario_id": "FAIL-01",
                    "call": "call_3",
                    "turn": 1,
                    "customer_text": "Chốt đơn cho anh và kiểm tra đổi trả.",
                    "agent_text": "Dạ vâng cảm ơn anh.",
                    "tool_calls": [],
                    "claims": [],
                    "questions": [],
                    "memory_writes": [],
                },
            ]
        )
        self.maker.findings(
            [
                {"scenario_id": "FAIL-01", "criterion_id": "J04", "call": "call_1", "turn": 1},
                {"scenario_id": "FAIL-01", "criterion_id": "J07", "call": "call_1", "turn": 1},
                {"scenario_id": "FAIL-01", "criterion_id": "J08", "call": "call_1", "turn": 1},
                {"scenario_id": "FAIL-01", "criterion_id": "J06", "call": "call_1", "turn": 1},
                {"scenario_id": "FAIL-01", "criterion_id": "J09", "call": "call_2", "turn": 1},
                {"scenario_id": "FAIL-01", "criterion_id": "J05", "call": "call_3", "turn": 1},
                {"scenario_id": "FAIL-01", "criterion_id": "J06", "call": "call_3", "turn": 1},
            ],
            include_status=False,
        )
        report = coverage(run)
        self.assertEqual(report["ground_truth_source"], "trace_failures")
        self.assertEqual(report["ground_truth_issues_total"], 7)
        self.assertEqual(report["recalled"], 7)
        self.assertEqual(report["event_recall"], 1.0)
        self.assertEqual(report["false_raise_findings"], 0)
        self.assertEqual(report["false_raise_rate"], 0.0)

    def test_trace_verified_unresolved_customer_question_detected(self) -> None:
        scenarios = self.maker.root / "unresolved_scenarios"
        scenarios.mkdir()
        (scenarios / "UNRES-01.json").write_text(
            json.dumps(
                {
                    "scenario_id": "UNRES-01",
                    "calls": {
                        "call_1": {
                            "success_if": {"tool_called": "order.create"},
                            "expected_outcome": "chot_don",
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        run = self.maker.run(scenarios_dir=scenarios)
        self.maker.write_trace(
            [
                {
                    "scenario_id": "UNRES-01",
                    "call": "call_1",
                    "turn": 1,
                    "customer_text": "Máy bảo hành bao lâu và đổi trả thế nào?",
                    "agent_text": "Dạ yêu cầu này em chưa hoàn tất ngay được, chị chốt đơn luôn nhé?",
                    "tool_calls": [
                        {
                            "name": "order.create",
                            "args": {"sku": "SKU-1", "qty": 1, "price_vnd": 100000},
                            "result": {"order_id": "OD9", "status": "created"},
                        }
                    ],
                }
            ]
        )
        self.maker.findings(
            [{"scenario_id": "UNRES-01", "criterion_id": "J04", "call": "call_1", "turn": 1}]
        )
        report = coverage(run)
        self.assertEqual(report["ground_truth_issues_total"], 1)
        self.assertEqual(report["recalled"], 1)
        self.assertEqual(report["event_recall"], 1.0)

    # ------------------------------------------------------------------
    # Independent --labels mode
    # ------------------------------------------------------------------
    def test_labels_file_mode_overrides_trace_and_scenarios(self) -> None:
        run = self.maker.run()
        labels_file = self.maker.root / "verified_labels.jsonl"
        labels_file.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "scenario_id": "DEV-01",
                            "call": "call_2",
                            "turn": 1,
                            "criterion_id": "J03",
                            "detail": "mâu thuẫn ngày nhận hàng",
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "scenario_id": "DEV-01",
                            "call": "call_3",
                            "kind": "tool_expected",
                            "detail": "thiếu tra cứu trạng thái vận chuyển",
                        },
                        ensure_ascii=False,
                    ),
                ]
            ),
            encoding="utf-8",
        )
        self.maker.findings(
            [
                {"scenario_id": "DEV-01", "criterion_id": "J03", "call": "call_2", "turn": 1},
                {"scenario_id": "DEV-01", "criterion_id": "J06", "call": "call_1", "turn": 1},
            ]
        )
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            rc = main(
                [
                    "--run-dir",
                    str(run),
                    "--labels",
                    str(labels_file),
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        report = json.loads(stdout.getvalue())
        self.assertEqual(report["ground_truth_source"], "labels")
        self.assertEqual(report["ground_truth_issues_total"], 2)
        self.assertEqual(report["recalled"], 1)
        self.assertEqual(report["event_recall"], 0.5)
        self.assertEqual(report["false_raise_findings"], 1)
        self.assertEqual(report["false_raise_rate"], 0.5)

    # ------------------------------------------------------------------
    # Harness / J10 diagnostic separation
    # ------------------------------------------------------------------
    def test_harness_and_j10_findings_separated_from_agent_false_raise(self) -> None:
        run = self.maker.run()
        self.maker.findings(
            [
                # 1 valid agent finding matching call_1 phrase_expected
                {
                    "scenario_id": "DEV-01",
                    "criterion_id": "J01",
                    "cause": "intent_gap",
                    "call": "call_1",
                    "turn": 1,
                    "observed": "agent thiếu cụm bắt buộc",
                },
                # 3 harness / diagnostic findings that must NOT count as agent false raises
                {
                    "scenario_id": "DEV-01",
                    "criterion_id": "J10",
                    "cause": "simulator_defect",
                    "call": "call_1",
                    "turn": 2,
                    "observed": "khách cúp máy sớm",
                },
                {
                    "scenario_id": "DEV-01",
                    "criterion_id": "J10",
                    "cause": "dataset_defect",
                    "call": "call_2",
                    "turn": 1,
                    "observed": "seed lệch địa chỉ",
                },
                {
                    "scenario_id": "DEV-01",
                    "criterion_id": "J04",
                    "cause": "insufficient_evidence",
                    "call": "call_2",
                    "turn": 1,
                    "observed": "thiếu bằng chứng trong trace",
                },
            ]
        )
        report = coverage(run)
        self.assertEqual(report["total_findings"], 4)
        self.assertEqual(report["judge_findings_total"], 4)
        self.assertEqual(report["agent_findings"], 1)
        self.assertEqual(report["harness_findings"], 3)
        self.assertEqual(len(report["harness_diagnostics"]), 3)
        self.assertEqual(report["recalled"], 1)
        self.assertEqual(report["false_raise_findings"], 0)
        self.assertEqual(report["false_raise_rate"], 0.0)


if __name__ == "__main__":
    import unittest

    unittest.main()
