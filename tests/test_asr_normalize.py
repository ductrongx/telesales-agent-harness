"""Behavioral boundaries for representation-only ASR scoring normalization."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text


class AsrNormalizeTests(unittest.TestCase):
    def test_number_and_money_representations_without_invented_units(self):
        self.assertEqual(normalize_asr_text("25"), "hai mươi lăm")
        self.assertEqual(normalize_asr_text("5.200.000"), "năm triệu hai trăm nghìn")
        self.assertEqual(normalize_asr_text("6,490.000"),
                         "sáu triệu bốn trăm chín mươi nghìn")
        self.assertEqual(normalize_asr_text("4 triệu 890.000"),
                         "bốn triệu tám trăm chín mươi nghìn")
        self.assertEqual(normalize_asr_text("4,89"), "bốn phẩy tám chín")
        self.assertNotIn("đồng", normalize_asr_text("5200000"))

    def test_dates_and_times_are_representation_only(self):
        expected = "ngày hai mươi hai tháng mười"
        for text in ("22/10", "ngày 22/10", "ngày 22-10", "ngày 22 tháng 10"):
            with self.subTest(text=text):
                self.assertEqual(normalize_asr_text(text), expected)
        self.assertEqual(normalize_asr_text("2025-10-22"),
                         "ngày hai mươi hai tháng mười năm hai nghìn không trăm hai mươi lăm")
        self.assertEqual(normalize_asr_text("ngày mai"), "ngày mai")
        self.assertEqual(normalize_asr_text("08:00"), "tám giờ")
        self.assertEqual(normalize_asr_text("8h30"), "tám giờ ba mươi")
        self.assertEqual(
            normalize_asr_text("ngày 2025-10-22"),
            "ngày hai mươi hai tháng mười năm hai nghìn không trăm hai mươi lăm")

    def test_ranges_and_duration_are_not_dates(self):
        self.assertEqual(normalize_asr_text("1-2 ngày"), "một đến hai ngày")
        self.assertEqual(normalize_asr_text("22-24/10"),
                         "ngày hai mươi hai đến hai mươi bốn tháng mười")
        self.assertEqual(normalize_asr_text("từ 22/10 đến 24/10"),
                         "từ ngày hai mươi hai tháng mười đến ngày hai mươi bốn tháng mười")
        self.assertEqual(
            normalize_asr_text("22/10/2026–24/10/2026"),
            "ngày hai mươi hai tháng mười năm hai nghìn không trăm hai mươi sáu "
            "đến ngày hai mươi bốn tháng mười năm hai nghìn không trăm hai mươi sáu")
        self.assertEqual(normalize_asr_text("ngày 22-24/10"),
                         "ngày hai mươi hai đến hai mươi bốn tháng mười")
        self.assertEqual(normalize_asr_text("1-2m; 2–3 kg; -5kg"),
                         "một đến hai mét hai đến ba ki lô gam âm năm ki lô gam")

    def test_units_phones_codes_and_boundaries(self):
        self.assertEqual(normalize_asr_text("0912 345 678"),
                         "không chín một hai ba bốn năm sáu bảy tám")
        self.assertEqual(normalize_asr_text("30m vuông 25m² 300m³ 20%"),
                         "ba mươi mét vuông hai mươi lăm mét vuông ba trăm mét khối hai mươi phần trăm")

    def test_code_letters_match_spoken_readings_for_unseen_codes(self):
        for encoded, spoken in (
            ("AX40", "a ích bốn mươi"),
            ("ax bốn mươi", "a ích bốn mươi"),
            ("A X 40", "a ích bốn mươi"),
            ("QZX7", "quy zét ích bảy"),
            ("H13", "hát mười ba"),
            ("Panasonic F-409", "Panasonic ép bốn trăm lẻ chín"),
            ("SKU-AB-Z9", "ét ca u a bê zét chín"),
            ("SKU-AP-X", "ét ca u a pê ích"),
            ("SKU-ABCDEF-Z9", "ét ca u a bê xê dê e ép zét chín"),
            ("mã abcdef9", "mã a bê xê dê e ép chín"),
            ("mã A B C", "mã a bê xê"),
            ("mã AB-CD", "mã a bê xê dê"),
            ("mã ABX40", "mã ây bi ích  xì bốn mươi"),
            ("size L", "size eo"),
        ):
            with self.subTest(encoded=encoded):
                result = normalize_asr_text(encoded)
                self.assertEqual(result, normalize_asr_text(spoken))
                self.assertEqual(normalize_asr_text(result), result)
        self.assertNotEqual(normalize_asr_text("G7"), normalize_asr_text("J7"))
        self.assertNotEqual(normalize_asr_text("AX40"), normalize_asr_text("AY40"))

    def test_ordinary_words_brands_and_pronouns_are_not_spelled_as_codes(self):
        for text in ("mẫu Nova hai", "MUA HAI SẢN PHẨM", "mã em bị lỗi",
                     "muốn đổi size, em tra giúp đơn"):
            with self.subTest(text=text):
                expected = text.lower().replace(",", "")
                result = normalize_asr_text(text)
                self.assertEqual(result, expected)
                self.assertEqual(normalize_asr_text(result), result)

    def test_english_brand_spellings_phoneticize_to_spoken_form(self):
        for text, expected in (
            ("mẫu Xiaomi", "mẫu xi ao mi"),
            ("Xiaomi AirPure y tế a lô", "xi ao mi e pia y tế a lô"),
            ("senco", "sen cô"),
            ("runlite 2 pro", "run lai hai prô"),
        ):
            with self.subTest(text=text):
                result = normalize_asr_text(text)
                self.assertEqual(result, expected)
                self.assertEqual(normalize_asr_text(result), result)

    def test_punctuation_idempotence_and_catalog_identity(self):
        text = normalize_asr_text("  GIÁ!!! 25—đồng 😊 ")
        self.assertEqual(text, "giá hai mươi lăm đồng")
        self.assertEqual(normalize_asr_text(text), text)
        self.assertNotEqual(normalize_asr_text("Xiao Mi"), normalize_asr_text("Xiaomi"))

if __name__ == "__main__":
    unittest.main()
