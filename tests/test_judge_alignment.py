"""Sampling, human-label import, and the agreement / Cohen's kappa arithmetic.

The kappa implementation is checked against scikit-learn on fixtures with known answers,
and the degenerate case (one label class on both sides) is checked to stay undefined rather
than round to a reassuring number.
"""
import csv
import json
from pathlib import Path
import tempfile
import unittest

from ecommerce_callcenter_agent.evaluation import judge as J
from ecommerce_callcenter_agent.evaluation import judge_alignment as A
from ecommerce_callcenter_agent.evaluation import judge_context as C

RUBRIC = C.load_rubric()


def record(index, *, variant=J.FULL, criterion=None, verdict="PASS", status="completed"):
    criterion = criterion or RUBRIC.ids[index % 12]
    call = f"T-{index:02d}:call_2"
    return {"run_id": "t", "variant": variant, "scenario_id": f"T-{index:02d}",
            "call_id": call, "call": "call_2", "criterion_id": criterion,
            "applicable": status == "completed", "status": status, "verdict": verdict,
            "evidence": "bằng chứng của LLM", "evidence_refs": [],
            "applicability_reason": "", "missing_evidence": [], "judge_model": "mock",
            "judge_model_resolved": "mock/judge", "judge_parameters": {},
            "rubric_hash": RUBRIC.sha256, "prompt_hash": "p",
            "prompt_version": C.PROMPT_VERSION, "evidence_hash": f"evi-{index}-{variant}",
            "trace_hash": "tr", "cache_key": f"{variant}-{index}-{criterion}"}


def population(count=40, **kwargs):
    return [record(index, **kwargs) for index in range(count)]


class SamplingTests(unittest.TestCase):
    def test_the_same_seed_draws_the_same_sample(self):
        rows = population()
        first = A.draw_sample(rows, count=20, seed=42)
        second = A.draw_sample(rows, count=20, seed=42)
        self.assertEqual([entry["cache_key"] for entry in first.rows],
                         [entry["cache_key"] for entry in second.rows])
        self.assertEqual(first.manifest["population_hash"],
                         second.manifest["population_hash"])

    def test_a_different_seed_draws_a_different_sample(self):
        rows = population()
        self.assertNotEqual(
            [entry["cache_key"] for entry in A.draw_sample(rows, count=20, seed=42).rows],
            [entry["cache_key"] for entry in A.draw_sample(rows, count=20, seed=7).rows])

    def test_the_btc_minimum_is_recorded_and_checked(self):
        rows = population()
        self.assertTrue(A.draw_sample(rows, count=20, seed=1).manifest["meets_btc_minimum"])
        self.assertFalse(A.draw_sample(rows, count=5, seed=1).manifest["meets_btc_minimum"])
        self.assertEqual(A.MIN_SAMPLES, 20)

    def test_asking_for_more_than_exists_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "không lấy được"):
            A.draw_sample(population(10), count=20, seed=1)

    def test_only_judged_pairs_are_eligible(self):
        rows = population(20) + [
            record(100, status="not_applicable", verdict=None),
            record(101, status="insufficient_evidence", verdict=None),
            record(102, status="error", verdict=None)]
        result = A.draw_sample(rows, count=20, seed=3)
        self.assertEqual(result.manifest["population_size"], 20)
        self.assertEqual(len(result.rows), 20)

    def test_the_sample_is_not_restricted_to_passes(self):
        rows = ([record(index, verdict="PASS") for index in range(20)]
                + [record(index, verdict="FAIL") for index in range(20, 40)])
        drawn = A.draw_sample(rows, count=30, seed=11).rows
        self.assertTrue(any(entry["verdict"] == "FAIL" for entry in drawn))
        self.assertTrue(any(entry["verdict"] == "PASS" for entry in drawn))

    def test_the_manifest_reports_coverage_and_carries_no_llm_verdict(self):
        manifest = A.draw_sample(population(), count=20, seed=5).manifest
        self.assertEqual(sum(manifest["coverage_by_criterion"].values()), 20)
        self.assertTrue(manifest["coverage_by_call"])
        text = json.dumps(manifest, ensure_ascii=False)
        self.assertNotIn("bằng chứng của LLM", text)
        for entry in manifest["samples"]:
            self.assertNotIn("verdict", entry)

    def test_both_variants_can_be_sampled_or_one_chosen(self):
        rows = population(20) + population(20, variant=J.BASELINE)
        both = A.draw_sample(rows, count=20, seed=2)
        self.assertEqual(both.manifest["variants"], [J.BASELINE, J.FULL])
        only = A.draw_sample(rows, count=20, seed=2, variants=[J.FULL])
        self.assertEqual({entry["variant"] for entry in only.rows}, {J.FULL})


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.result = A.draw_sample(population(), count=20, seed=42)
        self.lookup = {(entry["variant"], entry["call_id"], entry["criterion_id"]):
                       '{"transcript": "khách: alo / agent: dạ chị"}'
                       for entry in self.result.rows}

    def test_the_sheet_carries_the_rubric_and_blank_verdict_columns(self):
        with tempfile.TemporaryDirectory() as temp:
            path = A.export_sheet(self.result, rubric=RUBRIC,
                                  path=Path(temp) / "human_samples.csv",
                                  evidence_lookup=self.lookup)
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 20)
        self.assertEqual(list(rows[0]), list(A.SAMPLE_COLUMNS))
        for row in rows:
            self.assertEqual(row["human_verdict"], "")
            self.assertEqual(row["human_evidence"], "")
            self.assertEqual(row["reviewer_id"], "")
            self.assertTrue(row["rubric_pass_if"])
            self.assertTrue(row["evidence"])

    def test_the_sheet_contains_no_llm_verdict_evidence_or_variant_name(self):
        with tempfile.TemporaryDirectory() as temp:
            path = A.export_sheet(self.result, rubric=RUBRIC,
                                  path=Path(temp) / "human_samples.csv",
                                  evidence_lookup=self.lookup)
            text = path.read_text(encoding="utf-8-sig")
        self.assertNotIn("bằng chứng của LLM", text)
        self.assertNotIn("baseline_no_memory", text)
        self.assertNotIn("llm_verdict", text)
        for column in ("verdict,", ",PASS,", ",FAIL,"):
            self.assertNotIn(column, text.split("\n")[1])

    def test_the_variant_is_blinded_to_a_stable_alias(self):
        rows = population(20) + population(20, variant=J.BASELINE)
        result = A.draw_sample(rows, count=20, seed=9)
        with tempfile.TemporaryDirectory() as temp:
            A.export_sheet(result, rubric=RUBRIC, path=Path(temp) / "s.csv",
                           evidence_lookup={})
        self.assertEqual(result.manifest["variant_alias"],
                         {J.BASELINE: "A", J.FULL: "B"})

    def test_the_markdown_sheet_has_one_block_per_sample_and_no_llm_answer(self):
        with tempfile.TemporaryDirectory() as temp:
            path = A.export_review_markdown(self.result, rubric=RUBRIC,
                                            path=Path(temp) / "human_samples.md",
                                            evidence_lookup=self.lookup)
            text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("## S"), 20)
        self.assertNotIn("bằng chứng của LLM", text)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.result = A.draw_sample(population(), count=20, seed=42)
        self.rows = self.result.manifest["samples"]

    def _sheet(self, rows, directory):
        path = Path(directory) / "human_annotations.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return path

    def _filled(self, **overrides):
        rows = []
        for index, entry in enumerate(self.rows):
            rows.append({"sample_id": entry["sample_id"],
                         "criterion_id": entry["criterion_id"],
                         "call_id": entry["call_id"],
                         "evidence_hash": entry["evidence_hash"],
                         "rubric_hash": entry["rubric_hash"],
                         "human_verdict": "PASS" if index % 3 else "FAIL",
                         "human_evidence": "người chấm: agent đọc lại đúng",
                         "reviewer_id": "reviewer-1", "reviewed_at": "2026-11-27"})
        for key, value in overrides.items():
            rows[0][key] = value
        return rows

    def test_a_well_formed_sheet_imports(self):
        with tempfile.TemporaryDirectory() as temp:
            report = A.import_human_labels(self._sheet(self._filled(), temp), self.rows,
                                           manifest=self.result.manifest)
        self.assertTrue(report.ok)
        self.assertEqual(len(report.labels), 20)
        self.assertEqual(report.labels["S001"]["reviewer_id"], "reviewer-1")

    def test_an_unknown_sample_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            report = A.import_human_labels(
                self._sheet(self._filled(sample_id="S999"), temp), self.rows)
        self.assertFalse(report.ok)
        self.assertIn("không thuộc bộ mẫu", report.errors[0])

    def test_a_duplicated_sample_id_is_rejected(self):
        rows = self._filled()
        rows.append(dict(rows[0]))
        with tempfile.TemporaryDirectory() as temp:
            report = A.import_human_labels(self._sheet(rows, temp), self.rows)
        self.assertFalse(report.ok)
        self.assertIn("gán nhãn 2 lần", report.errors[0])

    def test_a_verdict_that_is_not_pass_or_fail_is_rejected(self):
        for value in ("4", "PASS?", "ok", "8/10"):
            with tempfile.TemporaryDirectory() as temp:
                report = A.import_human_labels(
                    self._sheet(self._filled(human_verdict=value), temp), self.rows)
            self.assertFalse(report.ok, value)
            self.assertIn("phải là PASS hoặc FAIL", report.errors[0])

    def test_a_missing_human_evidence_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            report = A.import_human_labels(
                self._sheet(self._filled(human_evidence="  "), temp), self.rows)
        self.assertFalse(report.ok)
        self.assertIn("thiếu human_evidence", report.errors[0])

    def test_a_blank_verdict_is_counted_as_unreviewed_not_as_an_error(self):
        with tempfile.TemporaryDirectory() as temp:
            report = A.import_human_labels(
                self._sheet(self._filled(human_verdict=""), temp), self.rows)
        self.assertTrue(report.ok)
        self.assertEqual(report.skipped_blank, ["S001"])
        self.assertEqual(len(report.labels), 19)

    def test_a_label_naming_another_call_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            report = A.import_human_labels(
                self._sheet(self._filled(call_id="T-99:call_2"), temp), self.rows)
        self.assertFalse(report.ok)
        self.assertIn("nhãn của cặp khác", report.errors[0])

    def test_a_label_from_another_rubric_version_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            report = A.import_human_labels(
                self._sheet(self._filled(rubric_hash="deadbeef"), temp), self.rows)
        self.assertFalse(report.ok)
        self.assertIn("rubric_hash", report.errors[0])

    def test_a_sheet_without_the_required_columns_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            report = A.import_human_labels(path, self.rows)
        self.assertFalse(report.ok)
        self.assertIn("thiếu cột", report.errors[0])


class KappaTests(unittest.TestCase):
    @staticmethod
    def sklearn_kappa(pairs):
        from sklearn.metrics import cohen_kappa_score

        return round(float(cohen_kappa_score([human for human, _ in pairs],
                                             [llm for _, llm in pairs])), 4)

    def test_perfect_agreement_with_both_labels_present(self):
        pairs = [("PASS", "PASS")] * 12 + [("FAIL", "FAIL")] * 8
        stats = A.cohens_kappa(pairs)
        self.assertEqual(stats["observed_agreement"], 1.0)
        self.assertEqual(stats["kappa"], 1.0)
        self.assertEqual(stats["kappa"], self.sklearn_kappa(pairs))

    def test_a_known_mixed_fixture_matches_scikit_learn(self):
        pairs = ([("PASS", "PASS")] * 10 + [("PASS", "FAIL")] * 3
                 + [("FAIL", "PASS")] * 2 + [("FAIL", "FAIL")] * 5)
        stats = A.cohens_kappa(pairs)
        self.assertEqual(stats["n"], 20)
        self.assertEqual(stats["observed_agreement"], 0.75)
        self.assertEqual(stats["kappa"], self.sklearn_kappa(pairs))

    def test_chance_level_agreement_gives_a_kappa_near_zero(self):
        pairs = ([("PASS", "PASS")] * 5 + [("PASS", "FAIL")] * 5
                 + [("FAIL", "PASS")] * 5 + [("FAIL", "FAIL")] * 5)
        stats = A.cohens_kappa(pairs)
        self.assertEqual(stats["kappa"], 0.0)
        self.assertEqual(stats["kappa"], self.sklearn_kappa(pairs))

    def test_systematic_disagreement_gives_a_negative_kappa(self):
        pairs = [("PASS", "FAIL")] * 10 + [("FAIL", "PASS")] * 10
        stats = A.cohens_kappa(pairs)
        self.assertLess(stats["kappa"], 0)
        self.assertEqual(stats["kappa"], self.sklearn_kappa(pairs))

    def test_one_label_on_both_sides_leaves_kappa_undefined_not_one(self):
        stats = A.cohens_kappa([("PASS", "PASS")] * 20)
        self.assertEqual(stats["observed_agreement"], 1.0)
        self.assertIsNone(stats["kappa"])
        self.assertIn("suy biến", stats["kappa_undefined_reason"])

    def test_no_pairs_gives_no_numbers(self):
        stats = A.cohens_kappa([])
        self.assertEqual(stats["n"], 0)
        self.assertIsNone(stats["kappa"])
        self.assertIsNone(stats["observed_agreement"])

    def test_the_parts_of_the_formula_are_reported(self):
        pairs = [("PASS", "PASS")] * 15 + [("FAIL", "FAIL")] * 5
        stats = A.cohens_kappa(pairs)
        self.assertEqual(stats["agree"], 20)
        self.assertEqual(stats["disagree"], 0)
        self.assertEqual(stats["expected_agreement"], round(0.75 ** 2 + 0.25 ** 2, 4))


class AgreementReportTests(unittest.TestCase):
    def setUp(self):
        self.records = population(24)
        for index, row in enumerate(self.records):
            row["verdict"] = "PASS" if index % 4 else "FAIL"
        self.result = A.draw_sample(self.records, count=24, seed=42)
        self.samples = self.result.manifest["samples"]

    def _labels(self, flip=()):
        labels = {}
        for entry in self.samples:
            llm = next(row["verdict"] for row in self.records
                       if row["cache_key"] == entry["cache_key"])
            human = llm
            if entry["sample_id"] in flip:
                human = "FAIL" if llm == "PASS" else "PASS"
            labels[entry["sample_id"]] = {
                "sample_id": entry["sample_id"], "human_verdict": human,
                "human_evidence": "người chấm", "reviewer_id": "r1",
                "reviewed_at": "2026-11-27"}
        return labels

    def test_full_agreement_is_reported_with_its_denominator(self):
        report = A.agreement(self.records, self._labels(), self.samples)
        self.assertEqual(report["pairs_used"], 24)
        self.assertTrue(report["meets_btc_minimum"])
        self.assertEqual(report["observed_agreement"], 1.0)
        self.assertEqual(report["positive_class"], "PASS")
        self.assertEqual(report["false_pass"], 0)
        self.assertEqual(report["false_fail"], 0)
        self.assertEqual(report["excluded"], [])

    def test_false_pass_and_false_fail_are_counted_separately(self):
        flipped = [entry["sample_id"] for entry in self.samples[:4]]
        report = A.agreement(self.records, self._labels(flip=flipped), self.samples)
        matrix = report["confusion_matrix"]
        self.assertEqual(report["false_pass"], matrix["human_FAIL_llm_PASS"])
        self.assertEqual(report["false_fail"], matrix["human_PASS_llm_FAIL"])
        self.assertEqual(report["false_pass"] + report["false_fail"], 4)
        self.assertEqual(report["observed_agreement"], round(20 / 24, 4))

    def test_disagreements_are_listed_with_both_sides(self):
        flipped = [self.samples[0]["sample_id"]]
        report = A.agreement(self.records, self._labels(flip=flipped), self.samples)
        rows = A.disagreement_rows(report)
        self.assertEqual(len(rows), 1)
        self.assertIn(rows[0]["disagreement_type"], {"false_pass", "false_fail"})
        self.assertTrue(rows[0]["human_evidence"])
        self.assertTrue(rows[0]["llm_evidence"])

    def test_the_reliability_threshold_is_reported_against_zero_point_six(self):
        report = A.agreement(self.records, self._labels(flip=[
            entry["sample_id"] for entry in self.samples[:10]]), self.samples)
        self.assertIn("reliable_at_0_6", report)
        if report.get("kappa") is not None:
            self.assertEqual(report["reliable_at_0_6"], report["kappa"] >= 0.6)

    def test_too_few_labels_is_a_warning_not_a_silent_pass(self):
        labels = {key: value for key, value in list(self._labels().items())[:5]}
        report = A.agreement(self.records, labels, self.samples)
        self.assertEqual(report["pairs_used"], 5)
        self.assertFalse(report["meets_btc_minimum"])
        self.assertIn("CHƯA hoàn thành", report["warning"])

    def test_a_label_whose_evidence_packet_changed_is_excluded_and_named(self):
        self.records[0]["evidence_hash"] = "changed"
        report = A.agreement(self.records, self._labels(), self.samples)
        self.assertEqual(report["pairs_used"], 23)
        self.assertTrue(any("evidence packet đã thay đổi" in entry["reason"]
                            for entry in report["excluded"]))

    def test_a_label_with_no_surviving_llm_verdict_is_excluded(self):
        self.records[0]["status"] = "error"
        report = A.agreement(self.records, self._labels(), self.samples)
        self.assertEqual(report["pairs_used"], 23)
        self.assertEqual(len(report["excluded"]), 1)

    def test_nothing_in_this_module_can_produce_a_human_label(self):
        source = (C.REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "evaluation"
                  / "judge_alignment.py").read_text(encoding="utf-8")
        for forbidden in ("LLMClient", "completion(", "acompletion", "openai"):
            self.assertNotIn(forbidden, source)

    def test_the_pending_notice_says_alignment_is_not_done(self):
        notice = A.pending_notice(self.result)
        self.assertFalse(notice["human_alignment_complete"])
        self.assertIsNone(notice["kappa"])


if __name__ == "__main__":
    unittest.main()
