"""Consumer-visible evaluation boundaries: coverage, exact ITN and input identity."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from scripts.run_asr_eval import load_inputs, score, write_json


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


if __name__ == "__main__":
    unittest.main()
