"""Checks for text-aligned turn scoring where audio timestamps are unavailable."""
import unittest

from scripts.audio.score_turns import build_reference, score


class TurnEvaluationTests(unittest.TestCase):
    def setUp(self):
        source = {"dialogues": [{"id": "D1", "turns": [
            {"idx": 1, "speaker": "C", "text": "xin chào em"},
            {"idx": 2, "speaker": "A", "text": "dạ em nghe"},
            {"idx": 3, "speaker": "C", "text": "cho hỏi giá"},
        ]}]}
        self.reference = build_reference(source)

    def test_perfect_turns_with_swapped_anonymous_speaker_ids(self):
        prediction = {"D1": {"turns": [
            {"speaker_id": "s1", "text": "xin chào em"},
            {"speaker_id": "s0", "text": "dạ em nghe"},
            {"speaker_id": "s1", "text": "cho hỏi giá"},
        ]}}
        result = score(self.reference, prediction)
        self.assertEqual(result["lexical_boundary_f1"], 1.0)
        self.assertEqual(result["matched_word_speaker_accuracy"], 1.0)
        self.assertEqual(result["exact_turn_count_dialogues"], 1)

    def test_collapsed_turns_score_zero_boundaries_and_one_speaker(self):
        prediction = {"D1": {"turns": [
            {"speaker_id": "s0", "text": "xin chào em dạ em nghe cho hỏi giá"},
        ]}}
        result = score(self.reference, prediction)
        self.assertEqual(result["collapsed_dialogues"], 1)
        self.assertEqual(result["boundary_hits"], 0)
        self.assertEqual(result["matched_word_speaker_accuracy"], 0.6667)

    def test_extra_split_reduces_precision(self):
        prediction = {"D1": {"turns": [
            {"speaker_id": "s1", "text": "xin"},
            {"speaker_id": "s1", "text": "chào em"},
            {"speaker_id": "s0", "text": "dạ em nghe"},
            {"speaker_id": "s1", "text": "cho hỏi giá"},
        ]}}
        result = score(self.reference, prediction, tolerance_words=0)
        self.assertEqual(result["boundary_hits"], 2)
        self.assertEqual(result["predicted_boundaries"], 3)
        self.assertEqual(result["lexical_boundary_precision"], 0.6667)

    def test_real_timestamps_enable_time_boundary_score(self):
        for turn, start, end in zip(self.reference["dialogues"][0]["turns"],
                                    (0.0, 1.5, 3.0), (1.0, 2.5, 4.0)):
            turn["start"], turn["end"] = start, end
        prediction = {"D1": {"turns": [
            {"speaker_id": "s1", "text": "xin chào em", "end": 1.2},
            {"speaker_id": "s0", "text": "dạ em nghe", "end": 2.6},
            {"speaker_id": "s1", "text": "cho hỏi giá", "end": 4.0},
        ]}}
        result = score(self.reference, prediction)
        self.assertEqual(result["timed_dialogues"], 1)
        self.assertEqual(result["time_boundary_f1"], 1.0)


if __name__ == "__main__":
    unittest.main()
