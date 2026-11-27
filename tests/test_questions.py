"""Every part of what the customer asked is accounted for: answered, or said to be unknown."""
import unittest

from ecommerce_callcenter_agent.agent.questions import asked_parts, unanswered


class AskedPartsTests(unittest.TestCase):
    def test_each_asked_part_is_found_with_its_subject(self):
        parts = asked_parts("Máy này giá bao nhiêu em? Còn hàng không, bảo hành bao lâu vậy?")
        subjects = [set(p["subjects"]) for p in parts]
        self.assertTrue(any("gia" in s for s in subjects))
        self.assertTrue(any("bao_hanh" in s for s in subjects))

    def test_unaccented_and_request_forms_are_asked_too(self):
        self.assertTrue(asked_parts("may nay bao hanh bao lau em"))
        self.assertTrue(asked_parts("Em kiểm tra giúp anh phí ship về Đà Lạt nhé."))

    def test_statements_and_thanks_ask_nothing(self):
        self.assertEqual(asked_parts("Ok em, anh cảm ơn nhé."), [])
        self.assertEqual(asked_parts("Anh ở quận ba, nhà có hai người."), [])


class UnansweredTests(unittest.TestCase):
    ASKED = asked_parts("Giá bao nhiêu em? Giao về Huế mấy ngày thì nhận được? Bảo hành bao lâu?")

    def test_a_reply_that_answers_every_part_leaves_nothing(self):
        reply = ("Dạ máy giá 4.890.000đ, giao về Huế khoảng 3 đến 5 ngày làm việc, "
                 "bảo hành 24 tháng ạ.")
        self.assertEqual(unanswered(self.ASKED, reply), [])

    def test_the_part_left_out_is_reported(self):
        reply = "Dạ máy giá 4.890.000đ, chị có muốn đặt luôn không ạ?"
        left = unanswered(self.ASKED, reply)
        subjects = {s for part in left for s in part["subjects"]}
        self.assertIn("bao_hanh", subjects)
        self.assertIn("giao_hang", subjects)
        self.assertNotIn("gia", subjects)

    def test_a_price_reply_does_not_answer_stock_in_the_same_clause(self):
        asked = asked_parts("Máy này giá bao nhiêu và còn hàng không em?")
        missing = unanswered(asked, "Máy này giá 4.890.000đ ạ.")
        self.assertEqual(missing[0]["pending_topics"], ["còn hàng hay hết hàng"])
        self.assertFalse(unanswered(asked, "Máy giá 4.890.000đ và còn hàng ạ."))

    def test_saying_it_is_unknown_answers_a_single_question(self):
        asked = asked_parts("Bảo hành tính từ ngày nào vậy em?")
        self.assertEqual(unanswered(asked, "Dạ hiện em chưa có thông tin về mốc bắt đầu ạ."), [])

    def test_an_empty_reply_answers_nothing(self):
        self.assertEqual(len(unanswered(self.ASKED, "")), len(self.ASKED))


if __name__ == "__main__":
    unittest.main()
