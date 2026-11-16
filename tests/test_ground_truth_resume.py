"""Ground-truth checkpoints, scored reviews, selective retry and spoken vowels."""
from __future__ import annotations

import copy
import contextlib
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import test_load_ground_truth as fixtures
from tests.test_load_ground_truth import FakeLLM, SPOKEN, conversation, exporter, ROOT
from schemas import GroundTruthDocument


class GroundTruthResumeTests(unittest.TestCase):
    setup_data = fixtures.ExportTests.setup_data

    @staticmethod
    def saved(root):
        return GroundTruthDocument.model_validate_json(
            (root / "asr/ground_truth.json").read_text(encoding="utf-8"))

    @staticmethod
    def reviews(root):
        return [json.loads(line) for line in (root / "asr" / exporter.REVIEW_LOG).read_text(
            encoding="utf-8").splitlines()]

    @staticmethod
    def summary(root):
        return json.loads((root / "asr" / exporter.REVIEW_SUMMARY).read_text(encoding="utf-8"))

    def test_capitalized_spoken_vowel_is_valid_but_raw_model_and_acronyms_are_not(self):
        for text in ("E pia prô thì vượt ngân sách, có mẫu nào dưới sáu triệu không em?",
                     "E pia y còn hàng ạ.", "Y tế không phải lĩnh vực tư vấn của shop."):
            with self.subTest(text=text):
                turns = copy.deepcopy(SPOKEN)
                turns[0]["text"] = text
                parsed = exporter._TurnResponse.model_validate({"turns": turns})
                self.assertEqual(parsed.turns[0].text, text)
        for text in ("Mẫu X còn hàng.", "Thanh toán COD.", "Giá 123 đồng."):
            with self.subTest(text=text), self.assertRaises(ValueError):
                exporter._TurnResponse.model_validate({"turns": [{
                    "idx": 1, "speaker": "A", "text": text, "entities": {}}]})

    def test_middle_failure_keeps_checkpoints_continues_and_retry_only_replaces_failed_call(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, originals = self.setup_data(root, [conversation(), conversation("S2"), conversation("S3")])
            with self.assertRaises(exporter.ExportFailed):
                exporter.export(root, products=products, llm=FakeLLM(fail_call=3))
            before = {d.id: d.model_dump() for d in self.saved(root).dialogues}
            self.assertEqual(set(before), {"S1", "S3"})
            summary = self.summary(root)
            self.assertEqual(summary["failed_sessions"], ["S2"])
            self.assertEqual(summary["missing_sessions"], ["S2"])
            self.assertEqual(summary["passed_sessions"], 2)
            log = self.reviews(root)
            failed = next(r for r in log if r["session_id"] == "S2")
            self.assertEqual(failed["stage"], "conversion")
            self.assertIn("provider unavailable", failed["error"])
            client = FakeLLM()
            doc = exporter.export(root, products=products, llm=client, retry_failed=True, tag="fixed")
            self.assertEqual(client.calls, 2)
            self.assertEqual({d.id: d.model_dump() for d in doc.dialogues if d.id != "S2"}, before)
            new_log = self.reviews(root)
            self.assertEqual(new_log[:-1], log)
            self.assertEqual((new_log[-1]["session_id"], new_log[-1]["tag"], new_log[-1]["mode"]),
                             ("S2", "fixed", "retry_failed"))
            self.assertTrue(self.summary(root)["all_passed"])
            self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_resume_after_interrupt_uses_saved_calls_without_calling_them_again(self):
        class Interrupted(FakeLLM):
            def complete_json(self, prompt, payload, schema):
                if self.calls == 2:
                    raise KeyboardInterrupt()
                return super().complete_json(prompt, payload, schema)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation(), conversation("S2"), conversation("S3")])
            client = Interrupted()
            with self.assertRaises(KeyboardInterrupt):
                exporter.export(root, products=products, llm=client)
            self.assertTrue(client.closed)
            first = self.saved(root).dialogues[0].model_dump()
            self.assertEqual(self.summary(root)["unreviewed_sessions"], ["S2", "S3"])
            resumed = FakeLLM()
            doc = exporter.export(root, products=products, llm=resumed)
            self.assertEqual(resumed.calls, 4)
            self.assertEqual(next(d.model_dump() for d in doc.dialogues if d.id == "S1"), first)
            self.assertEqual([r["session_id"] for r in self.reviews(root)], ["S1", "S2", "S3"])

    def test_limit_is_total_selection_not_pending_work_on_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, originals = self.setup_data(
                root, [conversation(), conversation("CHAT", "zalo"), conversation("S2"), conversation("S3")])
            exporter.export(root, products=products, llm=FakeLLM(), dialogue_ids=["S1"], max_dialogues=2)
            client = FakeLLM()
            doc = exporter.export(root, products=products, llm=client, max_dialogues=2)
            self.assertEqual([d.id for d in doc.dialogues], ["S1", "S2"])
            self.assertEqual(client.calls, 2)
            self.assertEqual(self.summary(root)["total_sessions"], 2)
            self.assertTrue(self.summary(root)["all_passed"])
            files = {p: p.read_bytes() for p in (root / "asr").iterdir()}
            with patch.object(exporter, "JsonLLM", side_effect=AssertionError("Unexpected provider call")):
                exporter.export(root, products=products, max_dialogues=2)
            self.assertEqual({p: p.read_bytes() for p in files}, files)
            self.assertEqual({p: p.read_bytes() for p in originals}, originals)

    def test_limit_rejects_insufficient_input_and_stale_larger_output_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation(), conversation("S2")])
            with self.assertRaisesRegex(ValueError, "only 2"):
                exporter.export(root, products=products, max_dialogues=3)
            self.assertFalse((root / "asr").exists())
            exporter.export(root, products=products, llm=FakeLLM())
            files = {p: p.read_bytes() for p in (root / "asr").iterdir()}
            with self.assertRaisesRegex(ValueError, "remove old ASR artifacts"):
                exporter.export(root, products=products, max_dialogues=1)
            self.assertEqual({p: p.read_bytes() for p in files}, files)

    def test_successful_resume_and_retry_noop_do_not_touch_files_or_call_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation()])
            exporter.export(root, products=products, llm=FakeLLM())
            files = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            with patch.object(exporter, "JsonLLM", side_effect=AssertionError("No work called provider")), \
                    patch.object(exporter, "get_llm_config", side_effect=AssertionError("No work configured provider")):
                exporter.export(root, products=products)
                exporter.export(root, products=products, retry_failed=True)
            self.assertEqual({p: p.read_bytes() for p in root.rglob("*") if p.is_file()}, files)

    def test_source_change_invalidates_only_affected_call_and_subset_export_merges(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = [conversation(), conversation("S2")]
            products, _ = self.setup_data(root, rows)
            exporter.export(root, products=products, llm=FakeLLM())
            before = {d.id: d.model_dump() for d in self.saved(root).dialogues}
            old_hash = self.reviews(root)[0]["source_hash"]
            rows[0]["sessions"][0]["turns"][0]["text"] += " Cảm ơn em."
            self.setup_data(root, rows)
            client = FakeLLM()
            doc = exporter.export(root, products=products, llm=client, dialogue_ids=["S1"])
            self.assertEqual(client.calls, 2)
            self.assertEqual(next(d.model_dump() for d in doc.dialogues if d.id == "S2"), before["S2"])
            self.assertEqual(self.reviews(root)[-1]["session_id"], "S1")
            self.assertNotEqual(self.reviews(root)[-1]["source_hash"], old_hash)

    def test_failed_replacement_retains_old_output_and_saves_candidate_for_inspection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation(), conversation("S2")])
            exporter.export(root, products=products, llm=FakeLLM())
            destination = root / "asr/ground_truth.json"
            before = destination.read_bytes()
            with self.assertRaises(exporter.ExportFailed):
                exporter.export(root, products=products, llm=FakeLLM(
                    faithful=False, issues=["idx 1: lost negation"], score=2),
                    dialogue_ids=["S2"], overwrite=True)
            self.assertEqual(destination.read_bytes(), before)
            record = self.reviews(root)[-1]
            self.assertFalse(record["passed"])
            self.assertEqual(record["score"], 2)
            self.assertEqual(record["issues"], ["idx 1: lost negation"])
            self.assertEqual(record["candidate_turns"][0]["entities"], SPOKEN[0]["entities"])
            self.assertEqual(self.summary(root)["failed_sessions"], ["S2"])
            exporter.export(root, products=products, llm=FakeLLM(), retry_failed=True, dialogue_ids=["S2"])
            self.assertTrue(self.summary(root)["all_passed"])

    def test_low_score_and_entity_review_failure_are_logged_without_exporting_candidate(self):
        class EntityJudge(FakeLLM):
            review_payload = None

            def complete_json(self, prompt, payload, schema):
                if schema is exporter._Fidelity:
                    self.review_payload = payload
                return super().complete_json(prompt, payload, schema)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation()])
            client = EntityJudge(faithful=True, score=3, issues=["idx 2: unsupported entity quantity"])
            with self.assertRaises(exporter.ExportFailed):
                exporter.export(root, products=products, llm=client)
            self.assertFalse((root / "asr/ground_truth.json").exists())
            self.assertEqual(client.review_payload["rewritten"][1]["entities"], SPOKEN[1]["entities"])
            self.assertEqual(self.summary(root)["average_score"], 3)
            self.assertEqual(self.reviews(root)[-1]["stage"], "review")

    def test_retry_filter_and_dry_run_leave_other_failed_calls_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation(), conversation("S2")])
            with self.assertRaises(exporter.ExportFailed):
                exporter.export(root, products=products, llm=FakeLLM(faithful=False, score=2))
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            with patch.object(exporter, "JsonLLM", side_effect=AssertionError("Dry-run called provider")):
                exporter.export(root, products=products, retry_failed=True, dialogue_ids=["S2"], dry_run=True)
            self.assertEqual({p: p.read_bytes() for p in root.rglob("*") if p.is_file()}, before)
            client = FakeLLM()
            exporter.export(root, products=products, retry_failed=True, dialogue_ids=["S2"], llm=client)
            self.assertEqual(client.calls, 2)
            self.assertEqual([d.id for d in self.saved(root).dialogues], ["S2"])
            self.assertEqual(self.summary(root)["failed_sessions"], ["S1"])

    def test_cli_reports_failure_exit_status_and_rejects_unsafe_modes(self):
        cli = runpy.run_path(str(ROOT / "scripts/dataset/generate_ground_truth.py"))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli["parse_args"](["--dataset", ".", "--retry-failed", "--overwrite"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation()])
            real_export = exporter.export

            def with_failure(**kwargs):
                return real_export(**kwargs, llm=FakeLLM(fail_call=1))

            with patch.dict(cli["main"].__globals__, {"export": with_failure}), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli["main"](["--dataset", str(root), "--products", str(products)]), 1)
            self.assertEqual(self.summary(root)["failed_sessions"], ["S1"])


if __name__ == "__main__":
    unittest.main()
