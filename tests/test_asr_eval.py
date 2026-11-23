"""Consumer-visible evaluation boundaries: coverage, exact ITN and input identity."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from ecommerce_callcenter_agent.api.settings import Settings
from scripts.run_asr_eval import load_inputs, run, score, write_json


class ASREvaluationTests(unittest.TestCase):
    def test_score_counts_failed_predictions_and_matches_any_itn_occurrence(self):
        reference = {"dialogues": [
            {"id": "D01", "full_text": "xin chào", "entities": {
                "price_vnd": [4890000, 5200000], "phone": "0912345678"}},
            {"id": "D02", "full_text": "gọi lại", "entities": {"qty": 2}},
        ]}
        hypotheses = {
            "D01": {"text": "xin chào", "entities": {
                "price_vnd": [999000, 5200000], "phone": "[[PHONE_1]]"}, "turns": []},
            "D02": {"text": "", "entities": {}, "turns": []},
        }
        original = deepcopy(hypotheses)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            write_json(out / "ground_truth.json", reference)
            write_json(out / "hypotheses.json", hypotheses)
            result = score(out, reference, hypotheses)
        self.assertEqual(result["WER"], 50.0)
        self.assertEqual(result["n_dialogues"], 2)
        self.assertEqual(result["entity_accuracy"], 33.3)
        self.assertIsNone(result["entity_accuracy_per_turn"])
        self.assertIsNone(result["diarization_turn_accuracy"])
        self.assertEqual(hypotheses, original)

    def test_predicted_turn_numbers_do_not_claim_reference_turn_accuracy(self):
        reference = {"dialogues": [{
            "id": "D01", "full_text": "một máy", "entities": {"qty": 1},
            "turns": [{"idx": 1, "text": "một máy", "entities": {"qty": 1}}],
        }]}
        hypotheses = {"D01": {
            "text": "một máy", "entities": {"qty": 1},
            "turns": [{"idx": 1, "speaker_id": "SPEAKER_00", "text": "một máy",
                       "entities": {"qty": 1}}],
        }}
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary)
            write_json(out / "ground_truth.json", reference)
            write_json(out / "hypotheses.json", hypotheses)
            result = score(out, reference, hypotheses)
        self.assertEqual(result["entity_accuracy"], 100.0)
        self.assertIsNone(result["entity_accuracy_per_turn"])
        self.assertEqual(result["n_entities_per_turn"], 0)

    def test_explicit_subset_preserves_source_and_requires_unambiguous_audio(self):
        source = {"reference_date": "2026-10-15", "dialogues": [
            {"id": "D01", "full_text": "một"}, {"id": "D02", "full_text": "hai"}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "reference.json"
            write_json(path, source)
            (root / "D01.wav").write_bytes(b"audio")
            args = argparse.Namespace(ground_truth=path, audio_dir=root, ids=["D01"], call_date=None)
            selected, files, day = load_inputs(args)
            self.assertEqual([row["id"] for row in selected["dialogues"]], ["D01"])
            self.assertEqual(files, {"D01": root / "D01.wav"})
            self.assertEqual(day, "2026-10-15")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), source)
            (root / "D01.mp3").write_bytes(b"other audio")
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                load_inputs(args)

    def test_call_date_precedence_and_btc_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "reference.json"
            for metadata, override, expected in (
                ({}, None, "2026-10-15"),
                ({"reference_date": "2026-10-20"}, None, "2026-10-20"),
                ({"reference_date": "2026-10-20"}, "2026-10-25", "2026-10-25"),
                ({}, "2026-10-25", "2026-10-25"),
            ):
                with self.subTest(metadata=metadata, override=override):
                    source = {**metadata, "dialogues": [{"id": "D01", "full_text": "xin chào"}]}
                    write_json(path, source)
                    args = argparse.Namespace(ground_truth=path, audio_dir=root,
                                              ids=None, call_date=override)
                    _, _, day = load_inputs(args)
                    self.assertEqual(day, expected)
                    self.assertEqual(json.loads(path.read_text(encoding="utf-8")), source)

    def test_missing_audio_remains_in_evaluation_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "reference.json"
            write_json(path, {"reference_date": "2026-10-15", "dialogues": [
                {"id": "D01", "full_text": "xin chào"}]})
            args = argparse.Namespace(ground_truth=path, audio_dir=root, ids=None, call_date=None)
            reference, files, _ = load_inputs(args)
            self.assertEqual(reference["dialogues"][0]["id"], "D01")
            self.assertEqual(files, {})
            args.ids = ["UNKNOWN"]
            with self.assertRaisesRegex(ValueError, "--ids"):
                load_inputs(args)
    def test_random_sample_uses_available_audio_and_matching_reference_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "reference.json"
            source = {"reference_date": "2026-10-15", "dialogues": [
                {"id": name, "full_text": name} for name in ("A", "B", "C", "MISSING")]}
            write_json(path, source)
            for name in ("A", "B", "C", "UNREFERENCED"):
                (root / f"{name}.wav").write_bytes(b"audio")
            args = argparse.Namespace(ground_truth=path, audio_dir=root, ids=None,
                                      call_date=None, sample_size=2)
            reference, files, _ = load_inputs(args)
            self.assertEqual(len(files), 2)
            self.assertTrue(set(files) <= {"A", "B", "C"})
            self.assertEqual({row["id"] for row in reference["dialogues"]}, set(files))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), source)
            for count in (0, -1, 4):
                args.sample_size = count
                with self.subTest(count=count), self.assertRaisesRegex(ValueError, "--sample-size"):
                    load_inputs(args)
            args.sample_size = None
            reference, files, _ = load_inputs(args)
            self.assertEqual(len(reference["dialogues"]), 4)
            self.assertEqual(set(files), {"A", "B", "C"})


class ASRStageFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_asr_only_does_not_construct_llm_or_diarizer(self):
        from ecommerce_callcenter_agent.audio.recognition import (
            LocalRecognizer, RecognitionResult, RecognitionSegment,
        )

        class Recognizer(LocalRecognizer):
            def transcribe(self, file):
                text = "xin chào"
                return RecognitionResult(text, (RecognitionSegment(0, 1, text),),
                                         1, 16000, "fixture", "vi", 0.01, 0.02)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reference = root / "reference.json"
            write_json(reference, {"dialogues": [{"id": "D01", "full_text": "xin chào",
                                                   "entities": {"sku": "SKU-X"}}]})
            (root / "D01.wav").write_bytes(b"fixture")
            corrections = root / "patterns.json"
            write_json(corrections, {"hello": "hello"})
            args = argparse.Namespace(ground_truth=reference, audio_dir=root, ids=None,
                                      call_date=None, out=root / "out", asr_model=None,
                                      device=None, compute_type=None, model=None,
                                      model_config=None, mode="asr-only")
            with patch("scripts.run_asr_eval.LocalRecognizer", Recognizer), patch(
                    "scripts.run_asr_eval.LLMClient", side_effect=AssertionError("LLM constructed")), patch(
                    "ecommerce_callcenter_agent.audio.pipeline.LocalDiarizer",
                    side_effect=AssertionError("diarizer constructed")), patch(
                    "scripts.run_asr_eval.Settings.from_env",
                    return_value=Settings(asr_corrections_path=corrections)):
                manifest = await run(args)
            report = json.loads((args.out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "completed")
            self.assertEqual(report["WER"], 0)
            self.assertIsNone(report["entity_accuracy"])
            self.assertEqual(report["entity_extended"]["status"], "not_measured")
            self.assertEqual(report["coverage"]["by_stage"]["diarization"], {"skipped": 1})

    async def test_perception_failure_does_not_turn_recognized_speech_into_asr_deletions(self):
        from ecommerce_callcenter_agent.audio.recognition import (
            LocalRecognizer, RecognitionResult, RecognitionSegment,
        )

        class Recognizer(LocalRecognizer):
            def transcribe(self, file):
                text = "Lu mora ZX70 giá 249000 đồng, giao trong 1-2 ngày; chiều mai gọi lại."
                return RecognitionResult(
                    text, (RecognitionSegment(0, 3, text),), 3, 16000,
                    "fixture", "vi", 0.01, 0.02)


        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reference = root / "reference.json"
            write_json(reference, {"reference_date": "2026-10-15", "dialogues": [{
                "id": "D01",
                "full_text": ("Lumora ZX70 giá hai trăm bốn mươi chín nghìn đồng, "
                              "giao trong một đến hai ngày; chiều mai gọi lại."),
                "entities": {}}]})
            (root / "D01.wav").write_bytes(b"fixture")
            corrections = root / "patterns.json"
            write_json(corrections, {
                "Lumora ZX70": r"l[uù]\s*m[oô]\s*ra\s+ZX70",
            })
            args = argparse.Namespace(
                ground_truth=reference, audio_dir=root, ids=None, call_date=None,
                out=root / "out", asr_model=None, device=None, compute_type=None,
                model=None, model_config=None)
            with patch("scripts.run_asr_eval.LocalRecognizer", Recognizer), patch(
                    "scripts.run_asr_eval.LLMClient"), patch(
                    "scripts.run_asr_eval.AudioPipeline.perceive",
                    new=AsyncMock(side_effect=RuntimeError("model unavailable"))), patch(
                    "scripts.run_asr_eval.Settings.from_env",
                    return_value=Settings(asr_corrections_path=corrections)):
                manifest = await run(args)
            report = json.loads((args.out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["WER"], 0)
            self.assertEqual(report["CER"], 0)
            self.assertEqual(manifest["asr_completed"], 1)
            self.assertEqual(manifest["failed"], 1)
            self.assertEqual(manifest["errors"][0]["stage"], "perception")


if __name__ == "__main__":
    unittest.main()
