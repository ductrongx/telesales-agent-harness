"""One reply format; delivery area and earlier actions remembered; question detection
not fooled by accents.
"""
import unittest

from ecommerce_callcenter_agent.agent.memory import delivery_area_of
from ecommerce_callcenter_agent.agent.nodes.respond import normalize_style
from ecommerce_callcenter_agent.evaluation.speech_rules import extract_questions


class StyleTests(unittest.TestCase):
    def test_amounts_have_one_written_form(self):
        for text, expected in (("Giá là 1.250.000 đồng ạ.", "Giá là 1.250.000đ ạ."),
                               ("Phí thu hộ 0 đồng.", "Phí thu hộ 0đ."),
                               ("Tổng 3.400.000 VNĐ.", "Tổng 3.400.000đ."),
                               ("Còn 990.000 đ thôi.", "Còn 990.000đ thôi.")):
            with self.subTest(text=text):
                self.assertEqual(normalize_style(text), expected)

    def test_markup_and_lists_become_plain_sentences(self):
        self.assertEqual(normalize_style("**Có ạ**:\n- Giao 2 ngày\n- Bảo hành 12 tháng"),
                         "Có ạ: Giao 2 ngày. Bảo hành 12 tháng")

    def test_other_numbers_are_untouched(self):
        for text in ("Đổi trong 7 ngày, bảo hành 24 tháng.", "Giảm 10% đến 25/10.",
                     "Mã 2026 vẫn hiệu lực."):
            with self.subTest(text=text):
                self.assertEqual(normalize_style(text), text)


class DeliveryAreaTests(unittest.TestCase):
    def test_province_and_district_only(self):
        self.assertEqual(delivery_area_of("14 Lê Duẩn, Hải Châu, Đà Nẵng"),
                         {"province": "Đà Nẵng", "district": "Hải Châu"})
        self.assertEqual(delivery_area_of("3 Pasteur, Quận 3, TP.HCM"),
                         {"province": "Hồ Chí Minh", "district": "Quận 3"})
        self.assertIsNone(delivery_area_of("Cầu Giấy"))
        area = delivery_area_of("7 Kim Mã, Ba Đình, Hà Nội")
        self.assertNotIn("7 Kim Mã", str(area), "the street never leaves the CRM")


class QuestionAccentTests(unittest.TestCase):
    def test_agent_reports_are_not_questions(self):
        for text in ("Em chưa kiểm tra được đơn đổi địa chỉ đã xong chưa.",
                     "Dạ em không xác nhận được yêu cầu cũ đã được duyệt chưa."):
            with self.subTest(text=text):
                self.assertEqual(extract_questions(text), [])

    def test_folded_collisions_do_not_invent_slots(self):
        slots = [q["slot"] for q in extract_questions("Chị còn nhớ mã đơn không ạ")]
        self.assertNotIn("has_children", slots)
        slots = [q["slot"] for q in extract_questions("Nhà anh có con nhỏ không ạ?")]
        self.assertIn("has_children", slots)


class IndirectQuestionTests(unittest.TestCase):
    def test_statements_with_an_embedded_question_word(self):
        for text in ("Hiện chưa thể khẳng định máy êm đến mức nào ạ.",
                     "Số điện thoại anh đọc là ****, em đã ghi nhận."):
            with self.subTest(text=text):
                self.assertEqual(extract_questions(text), [])

    def test_the_order_is_what_is_asked_when_changing_its_address(self):
        slots = [q["slot"] for q in extract_questions("Anh muốn sửa địa chỉ cho đơn nào ạ?")]
        self.assertEqual(slots, ["order_id"])
        slots = [q["slot"] for q in extract_questions("Anh cho em xin địa chỉ nhận hàng nhé?")]
        self.assertEqual(slots, ["delivery_area"])


if __name__ == "__main__":
    unittest.main()
