"""The transfer reading: wordings written for the tests, each said several ways.

Every group is one meaning in the wordings a customer might use. The same group is run with
accents, without them, with chat shorthand (through the real normaliser, as production does)
and with different politeness, so a rule that only fits one spelling fails here.
"""
import unittest

from ecommerce_callcenter_agent.perception.handoff_intent import read_handoff
from ecommerce_callcenter_agent.perception.normalize import normalize
from ecommerce_callcenter_agent.perception.accents import fold


def variants(text):
    """The text as typed with accents, without them, and shouted as chat."""
    return [text, fold(text), fold(text).replace("khong", "ko").replace("nhan vien", "nv")]


def reading(text, agent=""):
    return read_handoff(normalize(text), agent, typed=text)


ASKS_FOR_A_PERSON = [
    "Cho tôi gặp nhân viên",
    "Tôi muốn nói chuyện với người thật",
    "Chuyển máy cho quản lý giúp chị",
    "Em nối máy cho anh với người phụ trách nhé",
    "Anh cần gặp nhân viên tư vấn",
    "Cho chị nói chuyện với nhân viên được không",
    "Em chuyển cho kỹ thuật viên giúp anh",
    "Nhờ em kết nối chị với bộ phận chăm sóc khách hàng",
    "Anh muốn trao đổi trực tiếp với người có thẩm quyền",
    "Để nhân viên gọi lại cho chị nhé",
    "Bạn là người hay máy vậy, cho mình gặp người thật",
    # A request under a condition is still a request: the negation belongs to the condition.
    "Nếu chưa có kết quả thì chuyển chị cho người phụ trách giúp chị",
    "Nếu em không trả lời được thì cho anh gặp quản lý",
    "Em chuyển anh qua bộ phận phụ trách kiểm tra giúp nha",
    "Cho chị gặp bộ phận chuyên môn",
    "Chuyển thẳng cuộc gọi của Mai qua nhân viên phụ trách đơn doanh nghiệp giúp chị",
    "Em nối máy sang bộ phận B2B cho chị nhé",
]

DOES_NOT_ASK = [
    "Nhân viên giao hàng gọi cho chị rồi",
    "Chị không cần gặp nhân viên đâu, em trả lời giúp chị",
    "Bên em làm việc đến mấy giờ vậy",
    "Chị chuyển khoản trước được không em",
    "Cho chị đổi sang size lớn hơn",
    "Em giao hàng cho người nhà chị nhé",
    "Máy này giá bao nhiêu vậy em",
    "Chị muốn đổi màu khác",
    # Asking a person to check a figure is a question for the shop (PB-05), not a request to be put through.
    "Nhờ nhân viên kiểm tra giúp anh tổng giá đã gồm VAT chưa",
    "Em nhờ bên kỹ thuật xem giúp chị thông số này nhé",
    "Bộ phận phụ trách đã gọi cho chị rồi",
    "Cho nhân viên gọi xác nhận thông tin trước khi giao hàng nhé",
    "Chuyển thẳng hóa đơn qua nhân viên phụ trách giúp chị",
    "Chuyển giúp chị Mai mẫu giày đang mang từ cỡ 36 sang 37 màu đen nhé",
    "Anh trao đổi với ban giám đốc công ty rồi liên hệ đặt tiếp.",
    "Tôi sẽ nói chuyện với quản lý của tôi rồi báo lại shop.",
]

HEALTH = [
    "Chị đang mang thai thì dùng có sao không",
    "Bình sữa này có BPA không em, bé nhà chị mới sinh",
    "Anh bị đau lưng, đôi giày này có chữa được không",
    "Thuốc này uống chung với thuốc huyết áp được không",
    "Ghế ô tô này đã qua kiểm định va chạm chưa, an toàn cho bé không",
]

NOT_HEALTH = [
    "Máy này giá bao nhiêu em",
    "Thanh toán an toàn không em",
    "Đổi trả trong bao lâu vậy",
    "Chị muốn hỏi về bảo hành",
    "Pin dùng được bao lâu em",
    "Đơn giá trị cao, gọi xác nhận rồi hãy giao giúp anh",
    "Shop kiểm tra nhận đủ tiền, ghi chú giá trị đơn trên chứng từ nhé",
]


class AsksForAPersonTests(unittest.TestCase):
    def test_every_wording_is_read_in_every_spelling(self):
        for text in ASKS_FOR_A_PERSON:
            for typed in variants(text):
                with self.subTest(typed=typed):
                    self.assertEqual(reading(typed).asks_person, "strong")

    def test_mentioning_staff_or_declining_is_not_asking(self):
        for text in DOES_NOT_ASK:
            for typed in variants(text):
                with self.subTest(typed=typed):
                    self.assertNotEqual(reading(typed).asks_person, "strong")


class HealthTests(unittest.TestCase):
    def test_health_and_child_safety_are_read_in_every_spelling(self):
        for text in HEALTH:
            for typed in variants(text):
                with self.subTest(typed=typed):
                    self.assertEqual(reading(typed).health, "strong")

    def test_ordinary_questions_are_not_health(self):
        for text in NOT_HEALTH:
            for typed in variants(text):
                with self.subTest(typed=typed):
                    self.assertIsNone(reading(typed).health)

    def test_air_filtration_questions_follow_product_policy(self):
        for text in (
            "Máy này dùng cho người bị hen suyễn được không em",
            "Máy này có lọc được mùi với viêm mũi dị ứng không em",
            "Máy lọc không khí có chữa được bệnh viêm mũi dị ứng không",
            "Máy lọc không khí có lọc phấn hoa cho người hay dị ứng không",
        ):
            for typed in variants(text):
                with self.subTest(typed=typed):
                    self.assertEqual(reading(typed).health, "weak")

    def test_a_mixed_question_keeps_the_medical_transfer(self):
        text = ("Máy lọc không khí có lọc phấn hoa cho người dị ứng không, "
                "và chị đang dùng thuốc thì có cần đổi liều không?")
        self.assertEqual(reading(text).health, "strong")

    def test_a_substance_is_a_child_safety_question_only_with_a_child(self):
        # What a filter removes or a pan contains is a specification (PB-05): possible, not clear.
        for text in ("Máy lọc này có loại bỏ được vi nhựa không em",
                     "Đã có giấy chứng nhận lọc kim loại nặng của máy chưa em",
                     "Chảo này có chất độc hại gì không"):
            with self.subTest(text=text):
                self.assertEqual(reading(text).health, "weak")
        self.assertEqual(reading("Cốc này có BPA không, cho bé 2 tuổi uống").health, "strong")
        self.assertEqual(read_handoff("Cái này có BPA không em", child_goods_in_context=True).health, "strong")

    def test_a_safety_word_needs_a_child_or_a_child_product(self):
        self.assertIsNone(reading("Hệ thống an toàn điện của máy thế nào").health)
        self.assertEqual(read_handoff("Có an toàn không em", child_goods_in_context=True).health, "strong")

    def test_a_child_product_category_noun_is_not_a_safety_inquiry(self):
        for text in (
            "Anh đang tìm hiểu Ghế ngồi ô tô cho bé dùng lắp ghế an toàn trên ô tô gia đình cho bé đi xa.",
            "Xe đẩy có khóa an toàn và dây đai an toàn cho bé ngồi êm không?",
        ):
            for typed in variants(text):
                with self.subTest(typed=typed):
                    self.assertIsNone(reading(typed).health)
        for typed in variants("Ghế ngồi ô tô này lắp ghế an toàn trên xe có an toàn cho bé không em?"):
            with self.subTest(typed=typed):
                self.assertEqual(reading(typed).health, "strong")


class AcceptingAnOfferTests(unittest.TestCase):
    OFFER = "Em có thể chuyển anh sang nhân viên phụ trách nhé?"

    def test_a_plain_yes_to_the_offer_is_a_request(self):
        for yes in ("Ừ", "Dạ được", "Ok em", "vâng chuyển giúp chị", "Được, chuyển đi"):
            with self.subTest(yes=yes):
                self.assertTrue(reading(yes, self.OFFER).accepts_offer)

    def test_a_yes_that_brings_its_own_request_is_not(self):
        self.assertFalse(reading("Ok, chốt đơn cho chị size 41 nhé", self.OFFER).accepts_offer)
        self.assertFalse(reading("Ừ, giá bao nhiêu em?", self.OFFER).accepts_offer)

    def test_a_yes_without_an_offer_is_nothing(self):
        self.assertFalse(reading("Ừ", "Chị cần size nào ạ?").accepts_offer)

    def test_a_report_or_unrelated_question_is_not_an_offer(self):
        for reply in (
            "Em chưa có thông tin yêu cầu đã được chuyển cho nhân viên, em có thể hẹn gọi lại ạ.",
            "Em đã chuyển yêu cầu cho nhân viên nhé.",
            "Em không thể chuyển cho nhân viên, chị muốn hẹn lại không?",
            "Em có thể đặt lịch, yêu cầu này đã chuyển qua nhân viên chưa ạ?",
        ):
            with self.subTest(reply=reply):
                self.assertFalse(reading("Ok em", reply).accepts_offer)

    def test_greeting_or_declining_after_a_real_offer(self):
        for text in ("Ok em, thế thôi nhé.", "Vâng cảm ơn em", "Dạ thôi, khỏi chuyển nhé",
                     "Ok nhưng đừng chuyển", "Vâng, chuyển khoản trước nha"):
            for typed in variants(text):
                with self.subTest(typed=typed):
                    self.assertFalse(reading(typed, self.OFFER).accepts_offer)
        self.assertTrue(reading("Ok, chuyển giúp chị, cảm ơn em", self.OFFER).accepts_offer)


if __name__ == "__main__":
    unittest.main()
