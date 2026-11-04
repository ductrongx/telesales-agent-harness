"""Catch silent metric/coverage/review regressions without regenerating answers."""
import json
from pathlib import Path
import shutil
import sys
import unittest
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit_rag_metrics
from tests.test_rag import workspace_directory

EVIDENCE = ROOT / "src/ecommerce_callcenter_agent/rag/evaluation"


def audit(root):
    # The immutable BTC scorer uses json.load(open(...)); do not edit its I/O.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ResourceWarning)
        return audit_rag_metrics.audit(root)


def fixture(root, name="baseline", review=False):
    for filename in ("report.json", "rag_results.json", "diagnostics.json"):
        shutil.copyfile(EVIDENCE / name / filename, root / filename)
    if review:
        for filename in ("version_review.json", "version_summary.json"):
            shutil.copyfile(EVIDENCE / name / filename, root / filename)


class MetricsAuditTests(unittest.TestCase):
    def test_all_saved_reports_match_original_scorer_and_exact_denominators(self):
        verified = audit(EVIDENCE)
        self.assertEqual(verified["reports_verified"], 7)
        self.assertEqual(verified["excluded_from_recall_only"], ["Q51"])
        for run in verified["runs"].values():
            metrics = run["audit_metrics"]
            for key, denominator in (("recall@3", 59), ("recall@5", 59),
                                     ("multi_hop_full_recall@3", 12), ("multi_hop_full_recall@5", 12),
                                     ("by_type_recall@5/single", 25), ("by_type_recall@5/multi_hop", 12),
                                     ("by_type_recall@5/version_conflict", 6), ("by_type_recall@5/numeric", 4),
                                     ("abstain_rate_restricted", 5), ("abstain_rate_unanswerable", 8),
                                     ("false_abstain_rate", 47)):
                self.assertEqual(metrics[key]["denominator"], denominator)
        reviewed = verified["runs"]["selected_llm"]["version_review"]
        self.assertEqual((reviewed["correct"], reviewed["total"], reviewed["accuracy"]), (6, 6, 100.0))
        for method in ("linked", "e5", "hybrid"):
            self.assertIsNone(verified["runs"]["retrieval_experiment/"+method]["version_review"]["accuracy"])

    def test_missing_question_cannot_shrink_official_recall_denominator(self):
        with workspace_directory() as root:
            fixture(root)
            path = root / "rag_results.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data.pop("Q01")
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Missing/extra qids"):
                audit(root)

    def test_changed_metric_is_detected_instead_of_overwriting_evidence(self):
        with workspace_directory() as root:
            fixture(root)
            path = root / "report.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["multi_hop_full_recall@5"] = -1
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Stored official metric disagrees"):
                audit(root)

    def test_version_summary_cannot_claim_more_than_reviewed_verdicts(self):
        with workspace_directory() as root:
            fixture(root, "selected_llm", review=True)
            path = root / "version_summary.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["correct"] = 5
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Version summary disagrees"):
                audit(root)


if __name__ == "__main__":
    unittest.main()
