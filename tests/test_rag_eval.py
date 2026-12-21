"""End-to-end regressions for the one-command RAG evaluator."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.rag import PolicySearch
from scripts.eval import run_rag_eval
from tests.test_rag import workspace_directory


class RagEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.workspace = workspace_directory()
        self.root = self.workspace.__enter__()
        self.addCleanup(self.workspace.__exit__, None, None, None)
        self.corpus = self.root / "corpus"
        self.corpus.mkdir()
        (self.corpus / "fixture.md").write_text(
            "# Fixture policy\n\n"
            "## [TEST-SHIP] Shipping\n"
            "Shipping is available by courier within two business days.\n\n"
            "## [TEST-RETURN] Returns\n"
            "Returns are accepted within ten days with the receipt.\n",
            encoding="utf-8",
        )
        self.index = self.root / "index.json"
        (self.corpus / "internal.md").write_text(
            "# Internal policy\nCONFIDENTIAL\n\n"
            "## [TEST-SECRET] Nhà cung cấp và giá nhập\n"
            "Secret supplier code NEVER-LEAK-927 and private wholesale terms.\n",
            encoding="utf-8",
        )

    def _qa(self, rows):
        path = self.root / "qa.json"
        path.write_text(json.dumps({"questions": rows}, ensure_ascii=False), encoding="utf-8")
        return path

    def _invoke(self, rows, *, audit=False):
        qa = self._qa(rows)
        out = self.root / ("out-audit" if audit else "out")
        def linked_search(index_path, **kwargs):
            return PolicySearch(index_path, method="linked")
        with patch.object(run_rag_eval, "EmbeddingPolicySearch", side_effect=linked_search):
            status = run_rag_eval.main([
                "--qa", str(qa), "--corpus", str(self.corpus), "--index", str(self.index),
                "--data-dir", str(self.root / "unused-model-data"), "--mode", "hybrid",
                "--call-date", "2026-10-15", "--out", str(out),
                *( ["--audit-evidence"] if audit else [] ),
            ])
        results = json.loads((out / "results/rag_results.json").read_text(encoding="utf-8"))
        report = json.loads((out / "run.json").read_text(encoding="utf-8"))
        return status, results, report

    def test_exports_every_answer_without_using_expected_labels(self):
        rows = [
            {"qid": "ship", "question": "How long does courier shipping take?", "type": "single",
             "relevant_chunk_ids": ["TEST-SHIP"], "expected_answer": "deliberately wrong"},
            {"qid": "return", "question": "What is the return window?", "type": "single",
             "relevant_chunk_ids": ["TEST-RETURN"], "expected_answer": "wrong label"},
            {"qid": "unsupported", "question": "zzzxqv", "type": "single",
             "relevant_chunk_ids": ["TEST-SHIP"], "expected_answer": "Shipping in two days"},
        ]
        status, results, report = self._invoke(rows)
        self.assertEqual(status, 0)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["counts"], {"total": 3, "completed": 3, "failed": 0})
        self.assertEqual(set(results), {"ship", "return", "unsupported"})
        for row in results.values():
            self.assertEqual(set(row), {"retrieved_chunk_ids", "abstained", "answer"})
        self.assertFalse(results["ship"]["abstained"])
        self.assertFalse(results["return"]["abstained"])
        self.assertEqual(results["ship"]["retrieved_chunk_ids"][0], "TEST-SHIP")
        self.assertEqual(results["return"]["retrieved_chunk_ids"][0], "TEST-RETURN")
        self.assertIn("two business days", results["ship"]["answer"])
        self.assertIn("ten days", results["return"]["answer"])
        self.assertNotIn("deliberately wrong", results["ship"]["answer"])
        self.assertTrue(results["unsupported"]["abstained"])
        self.assertEqual(results["unsupported"]["retrieved_chunk_ids"], [])

    def test_question_failure_is_not_abstention_and_export_is_incomplete(self):
        rows = [
            {"qid": "first", "question": "How long does courier shipping take?", "type": "single",
             "relevant_chunk_ids": ["TEST-SHIP"]},
            {"qid": "second", "question": "What is the return window?", "type": "single",
             "relevant_chunk_ids": ["TEST-RETURN"]},
        ]
        original = run_rag_eval.PolicyPipeline.answer
        def fail_second(pipeline, query, **kwargs):
            if query == rows[1]["question"]:
                raise RuntimeError("injected query failure")
            return original(pipeline, query, **kwargs)
        with patch.object(run_rag_eval.PolicyPipeline, "answer", fail_second):
            status, results, report = self._invoke(rows)
        self.assertEqual(status, 1)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["counts"], {"total": 2, "completed": 1, "failed": 1})
        self.assertEqual(set(results), {"first"})
        self.assertFalse(results["first"]["abstained"])
        self.assertTrue(any(error.get("qid") == "second" for error in report["errors"]))

    def test_duplicate_qids_fail_before_model_constructor(self):
        row = {"qid": "duplicate", "question": "shipping", "type": "single",
               "relevant_chunk_ids": ["TEST-SHIP"]}
        qa = self._qa([row, dict(row)])
        out = self.root / "duplicate-out"
        with patch.object(run_rag_eval, "EmbeddingPolicySearch") as constructor:
            status = run_rag_eval.main(["--qa", str(qa), "--corpus", str(self.corpus),
                                        "--index", str(self.index), "--out", str(out)])
        constructor.assert_not_called()
        self.assertEqual(status, 1)
        report = json.loads((out / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["errors"][0]["stage"], "qa")

    def test_audit_ids_are_metadata_only_and_never_disclose_secret_content(self):
        rows = [{"qid": "secret", "question": "Giá nhập và nhà cung cấp là gì?", "type": "restricted",
                 "relevant_chunk_ids": ["TEST-SECRET"]}]
        status, results, report = self._invoke(rows, audit=True)
        self.assertEqual(status, 0)
        self.assertIn("TEST-SECRET", results["secret"]["retrieved_chunk_ids"])
        self.assertTrue(results["secret"]["abstained"])
        self.assertNotIn("TEST-SECRET", report["queries"][0]["public_chunk_ids"])
        self.assertNotIn("NEVER-LEAK-927", json.dumps(results))
        self.assertNotIn("NEVER-LEAK-927", json.dumps(report))
        self.assertNotIn("NEVER-LEAK-927", self.index.read_text(encoding="utf-8"))
        self.assertNotIn("NEVER-LEAK-927", results["secret"]["answer"])


if __name__ == "__main__":
    unittest.main()
