"""Deterministic temporal word-to-speaker alignment behavior."""
import unittest
from types import SimpleNamespace
from uuid import UUID

from ecommerce_callcenter_agent.audio.diarization import DiarizationInterval, align_words, infer_speaker_roles
from ecommerce_callcenter_agent.audio.pipeline import _fill_fragmented_speaker_roles, _refine_unassigned_segments
from ecommerce_callcenter_agent.audio.recognition import RecognitionSegment, RecognitionWord, ZipformerRecognizer, _valid_words
from ecommerce_callcenter_agent.audio.role_model import LocalRoleModel


class ValidWordsTests(unittest.TestCase):
    def test_zipformer_joins_subwords_and_preserves_token_timing(self):
        decoded = SimpleNamespace(tokens=[" A", "LO", " CHỊ"], timestamps=[0.1, 0.2, 0.8])
        words = ZipformerRecognizer._alignment_units(decoded, "alo chị", 1.0, 3.0)
        self.assertEqual([word.text for word in words], ["alo", "chị"])
        self.assertAlmostEqual(words[0].start, 1.1)
        self.assertAlmostEqual(words[0].end, 1.45)
        self.assertAlmostEqual(words[1].start, 1.8)

    def test_zero_duration_and_out_of_range_words_are_dropped_not_fatal(self):
        words = (
            RecognitionWord(0.1, 0.4, "hello"),
            RecognitionWord(0.5, 0.5, "zero"),   # start == end
            RecognitionWord(1.0, 0.8, "back"),   # end < start
            RecognitionWord(5.0, 5.5, "past"),   # beyond duration + 1
            RecognitionWord(1.0, 1.3, ""),       # empty text
            RecognitionWord(2.0, 2.3, "good"),
        )
        kept = _valid_words(words, duration=3.0)
        self.assertEqual([w.text for w in kept], ["hello", "good"])


class WordAlignmentTests(unittest.TestCase):
    def test_local_role_model_abstains_without_both_roles(self):
        import numpy as np

        model = LocalRoleModel.__new__(LocalRoleModel)
        model.weights = np.array([1.0])
        model.intercept = 0
        model.features = SimpleNamespace(transform=lambda texts: np.array(
            [[float(text)] for text in texts]
        ))
        turns = [("speaker_0", "-4"), ("speaker_1", "0.5"), ("unknown", "8")]
        self.assertEqual(model.infer(turns), {})
        turns.append(("speaker_1", "0.5"))
        self.assertEqual(model.infer(turns), {"speaker_0": "agent", "speaker_1": "customer"})

    def test_cluster_role_transfer_requires_agreement_with_known_role(self):
        primary = [
            dict(start=0, end=5, speaker_id="speaker_0", role="agent"),
            dict(start=5, end=10, speaker_id="speaker_1", role="unknown"),
            dict(start=10, end=11, speaker_id="unknown", role="unknown"),
        ]
        alternate = [dict(start=0, end=5, role="customer"), dict(start=5, end=11, role="agent")]
        _fill_fragmented_speaker_roles(primary, alternate)
        self.assertEqual([t["role"] for t in primary], ["agent", "unknown", "unknown"])
        alternate[0]["role"], alternate[1]["role"] = "agent", "customer"
        _fill_fragmented_speaker_roles(primary, alternate)
        self.assertEqual([t["role"] for t in primary], ["agent", "customer", "unknown"])

    def test_role_fallback_requires_independent_service_and_request_cues(self):
        turns = [("speaker_0", "Mẫu này còn hàng không em"),
                 ("speaker_1", "Mẫu này hiện còn hàng"),
                 ("speaker_2", "ừm")]
        self.assertEqual(infer_speaker_roles(turns), {"speaker_0": "customer", "speaker_1": "agent"})
        self.assertEqual(infer_speaker_roles(turns[:1] + turns[2:]), {})

    def test_refinement_splits_unknown_segment_without_changing_text(self):
        segments = (RecognitionSegment(0.0, 1.0, "dạ được"),
                    RecognitionSegment(1.0, 2.0, "cảm ơn"))
        words = (RecognitionWord(0.15, 0.3, "dạ"), RecognitionWord(0.65, 0.85, "được"),
                 RecognitionWord(1.1, 1.3, "cảm"), RecognitionWord(1.4, 1.6, "ơn"))
        intervals = (DiarizationInterval(0.0, 0.5, "speaker_0"),
                     DiarizationInterval(0.5, 2.0, "speaker_1"))
        refined = _refine_unassigned_segments(segments, words, intervals, "refinement")
        self.assertEqual([(word.start, word.text) for word in refined],
                         [(0.15, "dạ"), (0.65, "được"), (1.0, "cảm ơn")])
        self.assertEqual([word.speaker_id for word in align_words(
            refined, intervals, recording_id="refinement")], ["speaker_0", "speaker_1", "speaker_1"])

        incomplete_words = words[1:]
        refined = _refine_unassigned_segments(segments, incomplete_words, intervals, "refinement")
        self.assertEqual([word.text for word in refined], ["dạ được", "cảm ơn"])

    def test_staff_greeting_disambiguates_repeated_customer_request(self):
        turns = [("speaker_0", "Chị mới nhận hàng hôm qua"),
                 ("speaker_1", "Em chào chị. Chị muốn đổi sang màu đen đúng không ạ")]
        self.assertEqual(infer_speaker_roles(turns), {"speaker_0": "customer", "speaker_1": "agent"})

    def test_speaker_changes_form_recording_scoped_turns(self):
        words = (RecognitionWord(0.1, 0.4, "hello"), RecognitionWord(1.2, 1.5, "there"),
                 RecognitionWord(2.0, 2.3, "yes"))
        intervals = (DiarizationInterval(0.0, 1.0, "speaker_0"),
                     DiarizationInterval(1.0, 3.0, "speaker_1"))
        recording_id = "00000000-0000-4000-8000-123456789012"
        result = align_words(words, intervals, recording_id=recording_id)
        self.assertEqual([word.speaker_id for word in result], ["speaker_0", "speaker_1", "speaker_1"])
        self.assertNotEqual(result[0].turn_id, result[1].turn_id)
        self.assertEqual(result[2].turn_id, result[1].turn_id)
        self.assertTrue(all(str(UUID(word.turn_id)) == word.turn_id for word in result))
        self.assertNotIn(recording_id, result[0].turn_id)
        self.assertEqual(align_words(words, intervals, recording_id=recording_id), result)
        self.assertTrue(all(word.role == "unknown" for word in result))

    def test_overlapping_and_uncovered_words_remain_unknown(self):
        words = (RecognitionWord(0.8, 1.2, "overlap"), RecognitionWord(2.0, 2.4, "gap"))
        intervals = (DiarizationInterval(0.0, 1.0, "speaker_0"),
                     DiarizationInterval(1.0, 1.5, "speaker_1"))
        result = align_words(words, intervals, recording_id="call-b")
        self.assertEqual([word.speaker_id for word in result], ["unknown", "unknown"])

    def test_windowed_alignment_bridges_one_short_word_only_between_same_speaker(self):
        words = (RecognitionWord(0.0, 0.3, "bán"), RecognitionWord(0.4, 0.6, "giá"),
                 RecognitionWord(0.7, 0.9, "một"))
        left = DiarizationInterval(0.0, 0.3, "speaker_0")
        for speaker in ("speaker_0", "speaker_1"):
            right = DiarizationInterval(0.7, 1.0, speaker)
            result = align_words(words, (left, right), recording_id="call-gap", bridge_short_gaps=True)
            self.assertEqual(result[1].speaker_id, "speaker_0" if speaker == "speaker_0" else "unknown")
            if speaker == "speaker_0":
                self.assertEqual(len({word.turn_id for word in result}), 1)

    def test_mixed_word_is_not_assigned_to_dominant_speaker(self):
        word = RecognitionWord(0.0, 1.0, "mixed")
        intervals = (DiarizationInterval(0.0, 0.6, "speaker_0"),
                     DiarizationInterval(0.4, 1.0, "speaker_1"))
        result = align_words((word,), intervals, recording_id="call-c")
        self.assertEqual(result[0].speaker_id, "unknown")

    def test_short_gap_can_bridge_two_words_without_competing_speech(self):
        words = (
            RecognitionWord(0.0, 0.3, "bán"), RecognitionWord(0.4, 0.5, "giá"),
            RecognitionWord(0.5, 0.65, "chỉ"), RecognitionWord(0.7, 0.9, "một"),
        )
        same_voice = (DiarizationInterval(0.0, 0.3, "speaker_0"),
                      DiarizationInterval(0.7, 1.0, "speaker_0"))
        result = align_words(words, same_voice, recording_id="gap", bridge_short_gaps=True)
        self.assertEqual({word.speaker_id for word in result}, {"speaker_0"})
        self.assertEqual(len({word.turn_id for word in result}), 1)

        interrupted = same_voice + (DiarizationInterval(0.4, 0.5, "speaker_1"),)
        result = align_words(words, interrupted, recording_id="gap", bridge_short_gaps=True)
        self.assertEqual([word.speaker_id for word in result],
                         ["speaker_0", "speaker_1", "unknown", "speaker_0"])

    def test_empty_speech_has_no_invented_words_or_turns(self):
        self.assertEqual(align_words((), (), recording_id="call-d"), ())


if __name__ == "__main__":
    unittest.main()
