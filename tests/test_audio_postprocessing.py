"""System ASR ITN: semantic values, privacy, ambiguity and repeatability."""
import unittest

from ecommerce_callcenter_agent.audio.postprocess import postprocess_transcript
from ecommerce_callcenter_agent.guardrails.pii import PIIVault, safe_text
from ecommerce_callcenter_agent.perception.audio_text import (
    postprocess_audio_text, prepare_audio_text, protect_audio_text,
)


class AudioPostprocessingTests(unittest.TestCase):
    def test_catalog_correction_preserves_speech_before_system_itn(self):
        corrected = postprocess_transcript(
            "Xiao Mi giá 4,89 triệu; chiều mai gọi lại; giao trong 1-2 ngày")
        self.assertEqual(
            corrected, "Xiaomi giá 4,89 triệu; chiều mai gọi lại; giao trong 1-2 ngày")
        system_text = postprocess_audio_text(corrected, "2026-10-15")
        self.assertIn("Xiaomi giá 4890000 đồng", system_text)
        self.assertIn("chiều 2026-10-16", system_text)

    def test_explicit_mixed_and_decimal_prices_share_canonical_amount(self):
        for text in ("4,89 triệu", "4 triệu 890.000 đồng", "4 triệu 890.000",
                     "bốn triệu tám trăm chín mươi nghìn đồng", "4,890.000 đồng"):
            with self.subTest(text=text):
                self.assertEqual(postprocess_audio_text(text), "4890000 đồng")
        for suffix in (",", ";", ".", "!"):
            with self.subTest(suffix=suffix):
                self.assertEqual(
                    postprocess_audio_text("4 triệu 890.000 đồng" + suffix),
                    "4890000 đồng" + suffix)

    def test_incomplete_amounts_and_nonmonetary_counts_are_not_invented(self):
        for text in ("cao hơn 310", "4 triệu 890", "hai triệu năm trăm", "hai sản phẩm"):
            with self.subTest(text=text):
                self.assertEqual(postprocess_audio_text(text), text)

    def test_grouped_spoken_and_international_phones_retain_all_digits(self):
        for text in ("0912 345 678", "không chín một hai ba bốn năm sáu bảy tám",
                     "+84 912 345 678", "0084 912 345 678"):
            with self.subTest(text=text):
                self.assertEqual(postprocess_audio_text("SĐT " + text), "SĐT 0912345678")

    def test_an_amount_followed_by_a_date_is_not_read_as_a_phone(self):
        # "…cao hơn X 310.000. Hôm nay…": the ITN date lands right after the amount's
        # last thousands group, and "000. 2026-10-15" is a 0 plus ten digits.
        vault = PIIVault()
        _, canonical = prepare_audio_text(
            "cao hơn 310.000. Hôm nay mua X hoặc Y đều được", vault, "2026-10-15")
        self.assertIn("310.000. 2026-10-15", canonical)
        with self.assertRaises(ValueError):  # a real phone after an amount is still caught
            safe_text("giá 4.890.000, gọi 0912 345 678")

    def test_a_code_read_out_letter_by_letter_becomes_the_code(self):
        for said, canonical in (
                ("kiểm tra đơn O D ba không một một bảy bảy nhé", "kiểm tra đơn OD301177 nhé"),
                ("mã đơn ô đê một tám tám hai một ba", "mã đơn OD188213"),
                ("mã vận đơn G H N bảy bảy tám một hai ba bốn.", "mã vận đơn GHN7781234.")):
            with self.subTest(said=said):
                self.assertEqual(postprocess_audio_text(said), canonical)
        # Letter names that are words stay words unless four digits follow them.
        for said in ("cho a hai cái nhé", "ca này ba người"):
            with self.subTest(said=said):
                self.assertEqual(postprocess_audio_text(said), said)

    def test_a_spoken_size_after_its_label_becomes_digits(self):
        for said, canonical in (("còn size bốn mươi ba không ạ?", "còn size 43 không ạ?"),
                                ("đổi cỡ ba mươi chín nhé", "đổi size 39 nhé"),
                                ("size bốn mươi mốt màu đen", "size 41 màu đen")):
            with self.subTest(said=said):
                self.assertEqual(postprocess_audio_text(said), canonical)
        # Only right after the label, and only a whole number: nothing else is guessed.
        for said in ("size năm tuổi", "size M nhé", "lấy bốn mươi cái"):
            with self.subTest(said=said):
                self.assertEqual(postprocess_audio_text(said), said)

    def test_a_time_followed_by_a_date_is_not_read_as_a_phone(self):
        # "9 giờ sáng thứ Hai tuần sau" becomes "09:00 2026-10-26"; "00 2026-10-26" is a 0
        # plus nine digits.
        vault = PIIVault()
        _, canonical = prepare_audio_text(
            "9 giờ sáng thứ Hai tuần sau em nghe máy giúp chị.", vault, "2026-10-23")
        self.assertIn("09:00 2026-10-26", canonical)
        with self.assertRaises(ValueError):  # a real phone after a time is still caught
            safe_text("9 giờ gọi 0912 345 678")

    def test_adjacent_dates_are_not_read_as_a_phone(self):
        vault = PIIVault()
        _, canonical = prepare_audio_text(
            "giao miễn phí đến hết ngày năm tháng mười một hôm nay đặt vẫn được",
            vault, "2026-10-15")
        self.assertIn("2026-11-05 2026-10-15", canonical)

    def test_incomplete_phone_is_private_not_padded_into_an_entity(self):
        vault = PIIVault()
        source, canonical = prepare_audio_text("SĐT không chín tám", vault, "2026-10-15")
        self.assertNotIn("không chín tám", source)
        self.assertNotIn("không chín tám", canonical)
        self.assertIsNone(vault.resolve(source.split()[-1], "PHONE"))

    def test_callback_dates_use_supplied_business_date_not_machine_clock(self):
        cases = {
            "gọi chiều mai": "gọi chiều 2026-10-16",
            "gọi ngày kia": "gọi 2026-10-17",
            "hẹn ngày hai mươi hai tháng mười": "hẹn 2026-10-22",
            "hẹn ngày 22/10": "hẹn 2026-10-22",
            "hẹn thứ hai tuần sau": "hẹn 2026-10-19",
            "chiều mai gọi lúc năm giờ": "chiều 2026-10-16 gọi lúc 17:00",
            "gọi lúc mười bảy giờ ba mươi": "gọi lúc 17:30",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(postprocess_audio_text(text, "2026-10-15"), expected)

    def test_names_invalid_dates_and_durations_do_not_become_appointments(self):
        for text in ("chị Mai muốn mua máy", "hẹn ngày 31/02", "chờ hai giờ nữa",
                     "gọi lúc hai giờ", "hẹn mười hai giờ tối",
                     "giao trong 1-2 ngày", "chờ khoảng 2-3 ngày làm việc"):
            with self.subTest(text=text):
                self.assertEqual(postprocess_audio_text(text, "2026-10-15"), text)
        self.assertEqual(postprocess_audio_text("gọi ngày mai"), "gọi ngày mai")

    def test_system_itn_is_idempotent_and_raw_projection_remains_pii_safe(self):
        raw = "Xiao Mi giá 4,89 triệu; SĐT không chín một hai ba bốn năm sáu bảy tám; chiều mai gọi lúc năm giờ"
        processed = postprocess_audio_text(postprocess_transcript(raw), "2026-10-15")
        self.assertEqual(postprocess_audio_text(processed, "2026-10-15"), processed)
        vault = PIIVault()
        protected = protect_audio_text(raw, vault)
        source, canonical = prepare_audio_text(processed, vault, "2026-10-15")
        for view in (protected, source, canonical):
            self.assertNotIn("0912345678", view)
            self.assertNotIn("không chín một hai ba bốn năm sáu bảy tám", view)
