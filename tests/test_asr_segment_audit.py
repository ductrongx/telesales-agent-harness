import unittest

from scripts.audio.audit_asr_segments import impossible_timing_tail, similar_segment_starts


class SegmentAuditTests(unittest.TestCase):
    def test_repeated_tail_is_flagged_without_changing_text(self):
        segments = [
            {"start": 0.0, "text": "Em kiểm tra đơn hàng cho chị nhé."},
            {"start": 5.0, "text": "Em kiểm tra đơn hàng cho chị nhé."},
        ]
        self.assertEqual(similar_segment_starts(segments), [[0.0, 5.0]])
        self.assertEqual(segments[0]["text"], segments[1]["text"])

    def test_short_acknowledgments_are_not_flagged(self):
        segments = [{"start": 1.0, "text": "Dạ."}, {"start": 2.0, "text": "Dạ."}]
        self.assertEqual(similar_segment_starts(segments), [])

    def test_impossible_final_word_rate_is_flagged_but_not_removed(self):
        segments = [{"start": 0.0, "end": 10.0, "text": "Lời nói thật ở đây."},
                    {"start": 10.0, "end": 10.08,
                     "text": "Hãy subscribe cho kênh để không bỏ lỡ những video hấp dẫn"}]
        self.assertEqual(impossible_timing_tail(segments, 10.1)["words"], 12)
        self.assertEqual(len(segments), 2)
        segments[1]["end"] = 13.0
        self.assertIsNone(impossible_timing_tail(segments, 13.1))


if __name__ == "__main__":
    unittest.main()
