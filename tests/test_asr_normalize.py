"""Behavioral boundaries for deterministic ASR text normalization."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text


class AsrNormalizeTests(unittest.TestCase):
    def test_integer_numbers_match_spelled_references(self):
        self.assertEqual(normalize_asr_text("25"), "hai mươi lăm")
        self.assertEqual(normalize_asr_text("4,890,000"), "bốn triệu tám trăm chín mươi nghìn")
        self.assertEqual(normalize_asr_text("4890000"), "bốn triệu tám trăm chín mươi nghìn")

    def test_leading_zero_phone_sequences_preserve_every_digit(self):
        self.assertEqual(normalize_asr_text("091234"), "không chín một hai ba bốn")
        self.assertEqual(normalize_asr_text("0.91234"), "không phẩy chín một hai ba bốn")

    def test_decimal_comma_and_dot(self):
        expected = "mười hai phẩy ba bốn"
        self.assertEqual(normalize_asr_text("12,34"), expected)
        self.assertEqual(normalize_asr_text("12.34"), expected)

    def test_punctuation_unicode_and_idempotence(self):
        normalized = normalize_asr_text("  GIÁ!!! 25—đồng 😊 ")
        self.assertEqual(normalized, "giá hai mươi lăm đồng")
        self.assertEqual(normalize_asr_text(normalized), normalized)

    def test_lexical_content_and_identifiers_are_preserved(self):
        self.assertEqual(normalize_asr_text("SKU AP-X 25 màu đỏ"),
                         "sku ap x hai mươi lăm màu đỏ")
        self.assertEqual(normalize_asr_text("abcd 123xyz"), "abcd 123xyz")


if __name__ == "__main__":
    unittest.main()
