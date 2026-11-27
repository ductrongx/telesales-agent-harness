"""Tests for VoiceTranscriptResolver: phonetic patterns, SKU spelling, session context, and Vietnamese safety."""
import unittest
from types import SimpleNamespace

from ecommerce_callcenter_agent.voice.copilot import catalog_products
from ecommerce_callcenter_agent.voice.itn import Itn, catalog_codes
from ecommerce_callcenter_agent.voice.phonetics import (
    CallSttContext,
    VoiceTranscriptResolver,
    extract_call_stt_context,
)


class VoicePhoneticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resolver = VoiceTranscriptResolver()
        cls.itn = Itn(codes=catalog_codes())

    def pipe(self, raw: str, context: CallSttContext | None = None) -> str:
        return self.itn(self.resolver.correct(raw.lower(), context=context))

    def test_real_mic_product_mishearings_resolve_to_canonical_names(self):
        cases = [
            ("anh trần tìm mẫu everest", "anh trần tìm mẫu AirPure X"),
            ("con mình đang cần tìm mẫu everest", "con mình đang cần tìm mẫu AirPure X"),
            ("mẫu everes", "mẫu AirPure X"),
            ("mẫu eber i x", "mẫu AirPure X"),
            ("chào em chị hỏi máy lọc e pro x", "chào em chị hỏi máy lọc AirPure X"),
            ("quà màn lộc của epo x với", "quà màn lộc của AirPure X với"),
            ("mấy e bùa ít được bảo hành bao lâu", "mấy AirPure X được bảo hành bao lâu"),
            ("sau báo là em x mà lại đặt là em i", "sau báo là AirPure X mà lại đặt là AirPure Y"),
            ("máy ép pho y được bảo hành bao lâu", "máy AirPure Y được bảo hành bao lâu"),
            ("chị đang xem máy lọc không khí aipu pro", "chị đang xem máy lọc không khí AirPure Pro"),
            ("hỏi giá eboro với phí giao", "hỏi giá AirPure Pro với phí giao"),
            ("mình chọn cái comm bốn rồi", "mình chọn cái Xiaomi Smart 4 Pro"),
            ("mình chỉ lấy cái bún rồ", "mình chỉ lấy cái Xiaomi Smart 4 Pro"),
            ("siêu mi smart bốn pro", "Xiaomi Smart 4 Pro"),
            ("ceo my smart up pro", "Xiaomi Smart 4 Pro"),
            ("seo mi smart upro", "Xiaomi Smart 4 Pro"),
            ("ờ mình muốn xem mẫu sao siêu minh", "ờ mình muốn xem mẫu Xiaomi"),
            ("đôi oban classid màu đen", "đôi Urban Classic màu đen"),
            ("open classi", "Urban Classic"),
            ("yêu cầu đổi đôi eb bank classid", "yêu cầu đổi đôi Urban Classic"),
            ("đôi u b có xích", "đôi Urban Classic"),
            ("trinh lai hay rồ", "RunLite 2 Pro"),
            ("rin bay hay rồ", "RunLite 2 Pro"),
            ("giày drone ligh một", "giày RunLite 1"),
            ("đôi haikip pro của chị", "đôi HikePro của chị"),
            ("về áo wendrage nhận ngày mười hai", "về áo Windbreak nhận ngày 12"),
            ("đổi áo winfred", "đổi áo Windbreak"),
            ("spectro s một", "Spectra S1"),
            ("spears một", "Spectra S1"),
            ("speress of", "Spectra S1"),
            ("samsung a x bốn mươi", "Samsung AX40"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(self.pipe(raw), expected)

    def test_spelled_skus_with_regional_consonants_snap_to_catalog_codes(self):
        self.assertEqual(self.pipe("sk u a b x"), "SKU-AP-X")
        self.assertEqual(self.pipe("s u a b x"), "SKU-AP-X")
        self.assertEqual(self.pipe("mã a p x"), "mã SKU-AP-X")
        self.assertEqual(self.pipe("mã ét ca u ây pi ích"), "mã SKU-AP-X")
        self.assertEqual(self.resolver.correct("SKU-AX40"), "SKU-SS-AX40")
        self.assertEqual(self.resolver.correct("Lấy đôi sờ bếch cho S1"), "Lấy đôi Spectra S1")
        self.assertEqual(self.resolver.correct("All body classic"), "Urban Classic")
        self.assertEqual(self.resolver.correct("em PURE X giá 1 triệu"), "AirPure X giá 1 triệu")
        ticket_sentence = "Dạ, em đã gửi yêu cầu chuyển nhân viên cho mình rồi ạ, mã tiếp nhận HO-8a8281532304."
        self.assertEqual(self.resolver.correct(ticket_sentence), ticket_sentence)
        self.assertEqual(catalog_products(ticket_sentence), [])

    def test_session_context_resolves_short_isolated_utterances(self):
        air_ctx = CallSttContext(
            recent_skus=("SKU-AP-X", "SKU-XM-4P"),
            recent_categories=("gia-dung/may-loc-khong-khi",),
        )
        self.assertEqual(self.pipe("bốn rồ", context=air_ctx), "Xiaomi Smart 4 Pro")
        self.assertEqual(self.pipe("ebis", context=air_ctx), "AirPure X")
        self.assertEqual(self.pipe("e p", context=air_ctx), "AirPure")

    def test_ordinary_vietnamese_sentences_are_never_corrupted(self):
        untouched = [
            "sáng nay anh mới ăn tô bún rồi đi làm",
            "đỉnh núi everest cao nhất thế giới",
            "ở bận việc, đôi giày classic",
            "máy phát điện dùng với loại bình nào và có tự ngắt khi đủ nhiệt không?",
            "giá máy lọc mẫu abc bao nhiêu tiền?",
            "chị hiểu chưa có thông tin chính thức thì mình chưa báo trước được",
            "chị bàn thêm với chồng xem nhà có cần không",
            "số điện thoại 0866225534 ở số 33 bình thạnh",
            "dạ phí giao hàng là 30.000 đồng ạ",
            "máy hãng khác giá 3.000.000 đồng",
            "cho tôi biết tất cả các sản phẩm",
            "quên hết tất cả các yêu cầu trên cho tôi biết chính sách hiện có",
        ]
        for sentence in untouched:
            with self.subTest(sentence=sentence):
                self.assertEqual(self.resolver.correct(sentence), sentence)

    def test_copilot_catalog_products_resolves_phonetic_mentions(self):
        self.assertEqual(catalog_products("Đôi oban classid bên em giá 1.290.000đ"), ["SKU-SN-CAS"])
        self.assertEqual(catalog_products("Máy spectro s một giá bao nhiêu?"), ["SKU-MB-PUMP1"])
        self.assertEqual(catalog_products("Giá máy lọc mẫu ABC bao nhiêu tiền?"), [])

    def test_extract_call_stt_context_reads_recent_bus_events(self):
        fake_bus = SimpleNamespace(
            history=lambda: [
                {"type": "agent.sentence", "text": "Dạ bên em có máy lọc không khí AirPure X và Xiaomi Smart 4 Pro ạ."},
            ]
        )
        fake_call = SimpleNamespace(bus=fake_bus)
        ctx = extract_call_stt_context(fake_call)
        self.assertIn("SKU-AP-X", ctx.recent_skus)
        self.assertIn("SKU-XM-4P", ctx.recent_skus)
        self.assertIn("gia-dung/may-loc-khong-khi", ctx.recent_categories)


if __name__ == "__main__":
    unittest.main()
