"""Regression boundaries for opt-in PhoWhisper and conservative ASR repairs."""
import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.audio.postprocess import postprocess_transcript
from ecommerce_callcenter_agent.audio.rules_v2 import format_normalized_money_v2
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer, RecognitionError, resolve_asr_model
from ecommerce_callcenter_agent.perception.audio_text import postprocess_audio_text


class PhoWhisperRulesTests(unittest.TestCase):
    def test_legacy_profile_remains_unchanged(self):
        phrase = "phone number zero nine one two three four five six seven eight"
        self.assertEqual(postprocess_transcript(phrase), phrase)

    def test_explicit_code_switched_phone_is_repaired_and_canonicalized(self):
        phrase = "phone number zero nine one two three four five six seven eight"
        repaired = postprocess_transcript(phrase, profile="v2")
        self.assertEqual(repaired, "số điện thoại không chín một hai ba bốn năm sáu bảy tám")
        self.assertEqual(postprocess_audio_text(repaired), "số điện thoại 0912345678")

    def test_linh_le_require_full_phone_and_a_cue(self):
        self.assertEqual(postprocess_transcript(
            "SĐT không chín một hai linh bốn năm sáu bảy tám", profile="v2"),
            "SĐT không chín một hai không bốn năm sáu bảy tám")
        self.assertEqual(postprocess_audio_text(postprocess_transcript(
            "SĐT không chín một hai lẻ bốn năm sáu bảy tám", profile="v2")),
            "SĐT 0912045678")
        self.assertEqual(postprocess_transcript("hai linh năm", profile="v2"), "hai linh năm")
        self.assertEqual(postprocess_transcript("SĐT không chín tám linh", profile="v2"),
                         "SĐT không chín tám linh")

    def test_calendar_requires_explicit_context_and_uses_call_date(self):
        repaired = postprocess_transcript("hẹn ngày 15 October", profile="v2")
        self.assertEqual(postprocess_audio_text(repaired, "2026-10-01"), "hẹn 2026-10-15")
        self.assertEqual(postprocess_transcript("October 15", profile="v2"), "October 15")
        self.assertEqual(postprocess_audio_text(
            postprocess_transcript("hẹn 15 October", profile="v2"), "2026-10-01"),
            "hẹn 2026-10-15")
        self.assertEqual(postprocess_audio_text("hẹn ngày mười lăm tháng mười", "2026-10-01"),
                         "hẹn 2026-10-15")
        self.assertEqual(postprocess_audio_text("hẹn ngày 31 tháng 2", "2026-10-01"),
                         "hẹn ngày 31 tháng 2")

    def test_explicit_money_and_order_code_preserve_ambiguous_speech(self):
        self.assertEqual(postprocess_audio_text("giá hai trăm năm mươi nghìn"),
                         "giá 250000 đồng")
        self.assertEqual(format_normalized_money_v2("giá 250000 đồng"), "giá 250.000đ")
        self.assertEqual(postprocess_transcript("order ID OD 123456", profile="v2"),
                         "mã đơn hàng OD123456")
        self.assertEqual(postprocess_transcript("SKU AP X", profile="v2"), "SKU-AP-X")
        self.assertEqual(postprocess_transcript("Xiao Mi", profile="v2"), "Xiaomi")
        self.assertEqual(postprocess_transcript("tôi cần 250", profile="v2"), "tôi cần 250")

    def test_phowhisper_alias_requires_prepared_model(self):
        with patch("ecommerce_callcenter_agent.audio.recognition.PHOWHISPER_SMALL") as location:
            location.__truediv__.return_value.is_file.return_value = False
            with self.assertRaises(RecognitionError) as error:
                resolve_asr_model("phowhisper-small")
        self.assertEqual(error.exception.code, "asr_unavailable")
        self.assertEqual(resolve_asr_model("small"), "small")

    def test_fixed_temperature_must_be_nonnegative_and_finite(self):
        self.assertEqual(LocalRecognizer(temperature=0).temperature, 0)
        for value in (-0.1, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                LocalRecognizer(temperature=value)


if __name__ == "__main__":
    unittest.main()
