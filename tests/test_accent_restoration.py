import unittest

from ecommerce_callcenter_agent.perception.accents import fold, restore
from ecommerce_callcenter_agent.perception.normalize import normalize


class AccentRestorationTests(unittest.TestCase):
    def test_unaccented_chat_gets_its_accents_from_context(self):
        self.assertEqual(restore("cho minh hoi gia bao nhieu tien vay em"),
                         "cho mình hỏi giá bao nhiêu tiền vậy em")
        self.assertEqual(restore("de anh hoi vo roi bao lai cho em nhe"),
                         "để anh hỏi vợ rồi báo lại cho em nhé")

    def test_the_same_syllable_resolves_by_its_neighbours(self):
        self.assertIn("máy", restore("may nay bao hanh may thang").split())
        self.assertIn("tôi", restore("toi muon gap nhan vien").split())
        self.assertIn("chị", restore("chieu mai goi lai cho chi duoc khong").split())

    def test_marked_words_names_and_codes_are_left_alone(self):
        self.assertEqual(restore("giá AirPure X ok 20m2"), "giá AirPure X ok 20m2")
        self.assertEqual(restore("đã mua"), "đã mua")
        self.assertEqual(restore("xin chào Bảo"), "xin chào Bảo")

    def test_a_syllable_the_model_has_never_seen_stays_as_typed(self):
        self.assertEqual(restore("zzxq"), "zzxq")

    def test_fold_removes_every_mark(self):
        self.assertEqual(fold("Đặt hàng ĐƯỢC"), "dat hang duoc")


class ChatNormalizeTests(unittest.TestCase):
    def test_person_shorthands_are_expanded(self):
        self.assertEqual(normalize("e muon gap nv"), "em muốn gặp nhân viên")
        self.assertIn("chăm sóc khách hàng", normalize("lien he cskh"))

    def test_stretched_letters_collapse(self):
        self.assertEqual(normalize("khôngggg"), "không")
        self.assertIn("được", normalize("đượcccc không"))

    def test_an_order_label_before_an_ordinary_word_is_not_a_code(self):
        self.assertEqual(normalize("ma chua thay"), "mà chưa thấy")
        self.assertIn("DH-1042", normalize("ma DH-1042 cua minh"))


if __name__ == "__main__":
    unittest.main()
