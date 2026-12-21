"""The calibration pack: blinded sampling, quoted evidence, and the agreement maths.

The labels used here are fixtures written by the test, not measurements. They exist to check
that the arithmetic is right and that the pack refuses to invent a number when nobody has
labelled anything; the real figures only exist once a person fills the CSV.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ecommerce_callcenter_agent.evaluation.semantic_judge import evidence as E
from ecommerce_callcenter_agent.evaluation.semantic_judge import report as RP
from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA
from tests.test_semantic_judge_adapter import write_simulator_run

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "judge_label_pack", REPO_ROOT / "scripts" / "judge" / "judge_label_pack.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["judge_label_pack"] = module
    spec.loader.exec_module(module)
    return module


PACK = _load_script()


def finding(**overrides) -> dict:
    base = {
        "finding_id": "sjf_one", "criterion_id": "J04", "score": 2, "status": "evaluated",
        "cause": "knowledge_gap", "confirmation": "suspected", "severity": "medium",
        "run_id": "sim-test", "variant": "full", "seed": 1, "scenario_id": "DEV-01",
        "journey_id": "DEV-01@full#seed1", "call": "call_1", "turn": 2,
        "observed": "Agent không trả lời được điều kiện bảo hành",
        "expected": "Trả lời theo chính sách bảo hành",
        "evidence_refs": ["DEV-01#call_1#turn2"], "suspected_cause": "knowledge_gap",
        "recommended_action": "Bổ sung mục bảo hành", "review_required": True,
        "routing": "knowledge_gap_loop", "attribution_notes": [],
    }
    base.update(overrides)
    return base


class SamplingTests(unittest.TestCase):
    def _findings(self, count: int) -> list[dict]:
        causes = ["agent_reasoning"] * count
        causes[0] = "knowledge_gap"
        causes[1] = "simulator_defect"
        return [finding(finding_id=f"sjf_{index}", cause=cause,
                        criterion_id="J04" if index % 2 else "J01",
                        confirmation="verified" if cause == "simulator_defect" else "suspected")
                for index, cause in enumerate(causes)]

    def test_rare_strata_are_not_crowded_out_by_the_common_one(self):
        sample = PACK.stratified_sample(self._findings(30), count=6, seed=42)
        causes = {item["cause"] for item in sample}
        self.assertIn("knowledge_gap", causes)
        self.assertIn("simulator_defect", causes)

    def test_sampling_is_deterministic_for_a_seed(self):
        findings = self._findings(30)
        first = [item["finding_id"] for item in PACK.stratified_sample(findings, count=8, seed=7)]
        second = [item["finding_id"] for item in PACK.stratified_sample(findings, count=8, seed=7)]
        self.assertEqual(first, second)
        other = [item["finding_id"] for item in PACK.stratified_sample(findings, count=8, seed=8)]
        self.assertNotEqual(first, other)

    def test_asking_for_more_than_exists_returns_what_exists(self):
        sample = PACK.stratified_sample(self._findings(5), count=50, seed=1)
        self.assertEqual(len(sample), 5)


class PackFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.run_dir = write_simulator_run(Path(self._tmp.name) / "sim")
        journey = TA.load_journeys(self.run_dir, variant="full")[0]
        self.packet = E.build_packet(journey)
        result = {
            "journey_id": journey.journey_id, "run_id": journey.run_id, "variant": "full",
            "seed": 1, "scenario_id": journey.scenario_id, "source": "simulator",
            "calls": [unit.call for unit in journey.calls],
            "criteria": [{"criterion_id": "J04", "status": "evaluated", "score": 2,
                          "rationale": "r", "findings": [], "rejected": []},
                         {"criterion_id": "J02", "status": "evaluated", "score": 3,
                          "rationale": "r", "findings": [], "rejected": []}],
            "findings": [finding(),
                         finding(finding_id="sjf_two", criterion_id="J02",
                                 cause="memory_retrieval", severity="high",
                                 observed="Agent hỏi lại size khách đã xác nhận",
                                 evidence_refs=["DEV-01#call_2#turn1"])],
            "rejected": [], "errors": [], "usage": {},
        }
        RP.write_results(self.run_dir, [result])
        self.pack = Path(self._tmp.name) / "pack"
        PACK.main(["build", "--run-dir", str(self.run_dir), "--count", "2",
                   "--out", str(self.pack)])

    def tearDown(self):
        self._tmp.cleanup()


class EvidenceQuotingTests(PackFixture):
    def test_only_the_cited_lines_are_quoted(self):
        lines = PACK.quoted_evidence(self.packet, ["DEV-01#call_1#turn2"])
        self.assertTrue(lines)
        self.assertTrue(all("call_1#turn2" in line for line in lines))
        self.assertFalse(any("call_2#turn1" in line for line in lines))

    def test_a_ref_that_does_not_exist_quotes_nothing(self):
        self.assertEqual(PACK.quoted_evidence(self.packet, ["DEV-01#call_9#turn9"]), [])


class BlindingTests(PackFixture):
    def test_the_labeller_never_sees_the_judge_conclusion(self):
        for item in (self.pack / "items").glob("*.md"):
            text = item.read_text(encoding="utf-8")
            self.assertNotIn("judge_cause", text)
            self.assertNotIn("knowledge_gap]", text)
            # The cause list is offered as choices, so the judge's own pick must not be
            # marked out in any way; and no score may appear.
            self.assertNotIn("Điểm judge", text)
            self.assertNotIn("judge_score", text)

    def test_the_key_is_kept_apart_and_holds_what_the_scorer_needs(self):
        key = json.loads((self.pack / "_key" / "key.json").read_text(encoding="utf-8"))
        finding_items = [item for item in key["items"].values()
                         if item.get("kind") != "criterion_score"]
        self.assertEqual(len(finding_items), 2)
        for item in finding_items:
            for field in ("judge_cause", "judge_confirmation", "judge_severity",
                          "evidence_refs"):
                self.assertIn(field, item)

    def test_the_pack_tells_the_labeller_not_to_open_the_key(self):
        readme = (self.pack / "README.md").read_text(encoding="utf-8")
        self.assertIn("_key/", readme)
        self.assertIn("Không mở trước khi chấm xong", readme)

    def test_the_pack_contains_no_model_call(self):
        source = (REPO_ROOT / "scripts" / "judge" / "judge_label_pack.py").read_text(encoding="utf-8")
        for forbidden in ("default_client", "LLMClient", ".completion(", "judge_journey"):
            self.assertNotIn(forbidden, source)


class ScoringTests(PackFixture):
    def _write_labels(self, rows: list[dict], scores: list[dict] | None = None) -> None:
        with (self.pack / "labels_findings.csv").open("w", encoding="utf-8",
                                                      newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=PACK.FINDING_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        if scores is not None:
            with (self.pack / "labels_scores.csv").open("w", encoding="utf-8",
                                                        newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=PACK.SCORE_FIELDS)
                writer.writeheader()
                writer.writerows(scores)

    def _ids(self) -> tuple[list[str], list[str]]:
        key = json.loads((self.pack / "_key" / "key.json").read_text(encoding="utf-8"))
        findings = [item for item, data in key["items"].items()
                    if data.get("kind") != "criterion_score"]
        scores = [item for item, data in key["items"].items()
                  if data.get("kind") == "criterion_score"]
        return sorted(findings), sorted(scores)

    def _score(self) -> dict:
        out = self.pack / "scored.json"
        PACK.main(["score", "--pack", str(self.pack), "--out", str(out)])
        return json.loads(out.read_text(encoding="utf-8"))

    def test_no_labels_means_blocked_and_no_number(self):
        code = PACK.main(["score", "--pack", str(self.pack)])
        self.assertEqual(code, 5)

    def test_precision_counts_only_decided_labels(self):
        items, _ = self._ids()
        self._write_labels([
            {"item_id": items[0], "real_defect": "yes", "cause": "knowledge_gap",
             "severity": "medium", "reviewer_id": "r1", "note": ""},
            {"item_id": items[1], "real_defect": "unclear", "cause": "",
             "severity": "", "reviewer_id": "r1", "note": "thiếu dữ kiện"},
        ])
        report = self._score()
        precision = report["finding_precision"]
        self.assertEqual(precision["yes"], 1)
        self.assertEqual(precision["unclear"], 1)
        self.assertEqual(precision["decided"], 1)
        self.assertEqual(precision["precision"], 1.0)
        self.assertFalse(precision["meets_minimum_sample"])
        self.assertEqual(report["status"], "PARTIAL")

    def test_attribution_accuracy_only_uses_confirmed_real_defects(self):
        items, _ = self._ids()
        key = json.loads((self.pack / "_key" / "key.json").read_text(encoding="utf-8"))
        rows = []
        for item in items:
            judge_cause = key["items"][item]["judge_cause"]
            # One agreement, one disagreement, whichever order the sample came out in.
            cause = judge_cause if not rows else "agent_reasoning"
            rows.append({"item_id": item, "real_defect": "yes", "cause": cause,
                         "severity": "medium", "reviewer_id": "r1", "note": ""})
        self._write_labels(rows)
        report = self._score()
        attribution = report["attribution_accuracy"]
        self.assertEqual(attribution["pairs"], 2)
        self.assertIn(attribution["accuracy"], (0.5, 1.0))
        self.assertIn("scope", attribution)

    def test_a_label_for_an_unknown_item_is_reported_not_counted(self):
        items, _ = self._ids()
        self._write_labels([
            {"item_id": items[0], "real_defect": "no", "cause": "", "severity": "",
             "reviewer_id": "r1", "note": ""},
            {"item_id": "it_doesnotexist", "real_defect": "yes", "cause": "skill_gap",
             "severity": "low", "reviewer_id": "r1", "note": ""},
        ])
        report = self._score()
        self.assertIn("it_doesnotexist", report["unusable_rows"])
        self.assertEqual(report["finding_precision"]["decided"], 1)
        self.assertEqual(report["finding_precision"]["precision"], 0.0)

    def test_criterion_scores_are_compared_with_a_weighted_kappa(self):
        items, scores = self._ids()
        key = json.loads((self.pack / "_key" / "key.json").read_text(encoding="utf-8"))
        rows = [{"item_id": items[0], "real_defect": "yes",
                 "cause": key["items"][items[0]]["judge_cause"], "severity": "medium",
                 "reviewer_id": "r1", "note": ""}]
        score_rows = [{"item_id": item, "score": str(key["items"][item]["judge_score"]),
                       "reviewer_id": "r1", "note": ""} for item in scores]
        self._write_labels(rows, score_rows)
        report = self._score()
        agreement = report["criterion_score_agreement"]
        self.assertEqual(agreement["n"], len(scores))
        self.assertEqual(agreement["exact_agreement"], 1.0)
        self.assertEqual(agreement["mean_abs_error"], 0.0)


class WeightedKappaTests(unittest.TestCase):
    def test_perfect_agreement_on_a_spread_distribution(self):
        pairs = [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4)]
        result = PACK.weighted_kappa(pairs)
        self.assertEqual(result["exact_agreement"], 1.0)
        self.assertEqual(result["kappa_quadratic"], 1.0)

    def test_one_point_apart_is_not_the_same_mistake_as_four(self):
        near = PACK.weighted_kappa([(0, 1), (1, 2), (2, 3), (3, 4), (4, 3)])
        far = PACK.weighted_kappa([(0, 4), (1, 4), (2, 0), (3, 0), (4, 0)])
        self.assertGreater(near["kappa_quadratic"], far["kappa_quadratic"])
        self.assertEqual(near["within_one_point"], 1.0)

    def test_a_degenerate_distribution_reports_undefined_not_one(self):
        result = PACK.weighted_kappa([(2, 2), (2, 2), (2, 2)])
        self.assertIsNone(result["kappa_quadratic"])
        self.assertIn("undefined_reason", result)

    def test_no_pairs_reports_nothing_rather_than_zero(self):
        result = PACK.weighted_kappa([])
        self.assertEqual(result["n"], 0)
        self.assertIsNone(result["kappa_quadratic"])


if __name__ == "__main__":
    unittest.main()
