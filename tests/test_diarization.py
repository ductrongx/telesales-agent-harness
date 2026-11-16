"""Deterministic temporal word-to-speaker alignment behavior."""
import unittest
from uuid import UUID

from ecommerce_callcenter_agent.audio.diarization import DiarizationInterval, align_words
from ecommerce_callcenter_agent.audio.recognition import RecognitionWord, _valid_words


class ValidWordsTests(unittest.TestCase):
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

    def test_mixed_word_is_not_assigned_to_dominant_speaker(self):
        word = RecognitionWord(0.0, 1.0, "mixed")
        intervals = (DiarizationInterval(0.0, 0.6, "speaker_0"),
                     DiarizationInterval(0.4, 1.0, "speaker_1"))
        result = align_words((word,), intervals, recording_id="call-c")
        self.assertEqual(result[0].speaker_id, "unknown")

    def test_empty_speech_has_no_invented_words_or_turns(self):
        self.assertEqual(align_words((), (), recording_id="call-d"), ())


if __name__ == "__main__":
    unittest.main()
