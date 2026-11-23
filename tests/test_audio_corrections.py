"""Behavioral boundaries for canonical-name pronunciation regexes."""
from pathlib import Path
import json
import tempfile
import unicodedata
import unittest

from ecommerce_callcenter_agent.audio.corrections import DEFAULT_CORRECTIONS_PATH, ProductNameCorrector


class AudioCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.corrector = ProductNameCorrector({
            "Lumora": r"l[uù]\s*m[oô]\s*ra",
            "Lumora S1": r"l[uù]\s*m[oô]\s*ra\s+s[1]",
            "Aqua Pure": r"akwa\s+pyur",
            "Purity": r"pure",
        })

    def test_regex_composes_spacing_and_phonetic_variants_not_complete_aliases(self):
        for text in ("lu mora", "lù   mô ra", "LÙ MÔ RA"):
            with self.subTest(text=text):
                self.assertEqual(self.corrector.correct(text), "Lumora")

    def test_longest_match_wins_and_model_is_matched_as_one_span(self):
        self.assertEqual(self.corrector.correct("lu mora s1 và lu mora"), "Lumora S1 và Lumora")

    def test_canonical_product_span_is_protected_from_shorter_rule(self):
        self.assertEqual(self.corrector.correct("Aqua Pure và pure"), "Aqua Pure và Purity")
        self.assertEqual(self.corrector.correct("akwa pyur"), "Aqua Pure")

    def test_boundaries_and_unmatched_models_are_preserved(self):
        for text in ("xlu mora", "lu moraé", "Lumora S2", "Lumora S10", "Apple Pro"):
            with self.subTest(text=text):
                self.assertEqual(self.corrector.correct(text), text)

    def test_unicode_spacing_does_not_change_pii_money_or_dates(self):
        source = unicodedata.normalize("NFD", "!!! LÙ   MÔ RA S1; 0912345678; giá 4.890.000; 22/10!")
        self.assertEqual(self.corrector.correct(source),
                         "!!! Lumora S1; 0912345678; giá 4.890.000; 22/10!")
        self.assertEqual(self.corrector.correct("lu, mora"), "lu, mora")

    def test_explicit_model_mismatch_is_not_rewritten(self):
        corrector = ProductNameCorrector({"Lumora ZX70": r"l[uù]\s*m[oô]\s*ra\s+ZX70"})
        self.assertEqual(corrector.correct("lu mora ZX70"), "Lumora ZX70")
        self.assertEqual(corrector.correct("lu mora ZX71"), "lu mora ZX71")
        broad = ProductNameCorrector({"Lumora ZX70": r"lu\s*mora\s+ZX\d+"})
        self.assertEqual(broad.correct("lu mora ZX71"), "lu mora ZX71")

    def test_injected_json_patterns_work_without_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "patterns.json"
            path.write_text(json.dumps(
                {"Lumora ZX70": r"l[uù]\s*m[oô]\s*ra\s+ZX70"}, ensure_ascii=False
            ), encoding="utf-8")
            corrector = ProductNameCorrector.from_json(path)
        self.assertEqual(corrector.correct("mẫu lù mô ra ZX70"), "mẫu Lumora ZX70")
        self.assertEqual(corrector.correct("mẫu lu mora ZX71"), "mẫu lu mora ZX71")

    def test_malformed_regex_fails_explicitly(self):
        with self.assertRaises(ValueError):
            ProductNameCorrector({"Lumora": r"l[uù"})

    def test_correction_is_idempotent(self):
        corrected = self.corrector.correct("lu mora s1 và lù mô ra")
        self.assertEqual(self.corrector.correct(corrected), corrected)


class ConfiguredPhoneticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corrector = ProductNameCorrector.from_json(DEFAULT_CORRECTIONS_PATH)

    def test_ro_and_filter_count_do_not_invent_brand_or_change_other_models(self):
        for spoken in ("chín", "chính", "9"):
            with self.subTest(spoken=spoken):
                self.assertEqual(
                    self.corrector.correct(f"máy arrow Ka rô phi {spoken} lõi"),
                    "máy RO Karofi 9 lõi")
        self.assertEqual(self.corrector.correct("máy a rô tám lõi"), "máy RO tám lõi")
        self.assertEqual(self.corrector.correct("máy arrow chính lõi"), "máy RO chính lõi")
        for text in ("arrow", "arrow hướng dẫn", "Karofi 10 lõi", "Karofi 19 lõi"):
            self.assertEqual(self.corrector.correct(text), text)

    def test_urban_classic_handles_vowels_hyphens_and_spacing(self):
        for urban in ("ở bận", "Ơ-bần", "ưr ban"):
            for classic in ("Claasic", "Cla-sích", "classic"):
                with self.subTest(urban=urban, classic=classic):
                    self.assertEqual(
                        self.corrector.correct(f"đôi {urban} {classic} màu đen"),
                        "đôi Urban Classic màu đen")
        self.assertEqual(self.corrector.correct("ở bận việc, đôi giày classic"),
                         "ở bận việc, đôi giày classic")

    def test_windbreak_handles_common_vowel_and_final_consonant_asr_variants(self):
        for spoken in ("winbrick", "win brik"):
            with self.subTest(spoken=spoken):
                self.assertEqual(self.corrector.correct(f"áo {spoken} màu đen"),
                                 "áo Windbreak màu đen")
        self.assertEqual(self.corrector.correct("áo windbreak màu đen"),
                         "áo windbreak màu đen")
        self.assertEqual(self.corrector.correct("áo windbreaker màu đen"),
                         "áo windbreaker màu đen")

    def test_fatz_requires_bottle_and_temperature_context_in_same_clause(self):
        for brand in ("phát", "fát", "Fatz"):
            text = f"máy {brand} dùng với loại bình nào và có tự ngắt khi đủ nhiệt không?"
            expected = "máy hâm sữa Fatz dùng với loại bình nào và có tự ngắt khi đủ nhiệt không?"
            with self.subTest(brand=brand):
                corrected = self.corrector.correct(text)
                self.assertEqual(corrected, expected)
                self.assertEqual(self.corrector.correct(corrected), corrected)
        for text in (
            "máy phát điện dùng với loại bình nào và có tự ngắt khi đủ nhiệt không?",
            "máy phát điện", "máy phát có tự ngắt khi đủ nhiệt không?",
            "máy phát dùng với loại bình nào?",
            "máy phát. Bình sữa nóng thì tự ngắt.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.corrector.correct(text), text)


if __name__ == "__main__":
    unittest.main()
