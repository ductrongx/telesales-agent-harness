"""Spoken numbers, dates, amounts and codes → digits, and the many ways it must leave the words alone."""
import unittest

from ecommerce_callcenter_agent.voice.itn import Itn, catalog_codes

ITN = Itn(frozenset({"SKU-AP-X", "SKU-SS-AX40"}))

CASES = [
 # whole numbers
 ("hai lăm mét vuông", "25 mét vuông"), ("hai mươi lăm mét vuông", "25 mét vuông"), ("ba mươi mét vuông", "30 mét vuông"),
 ("mười lăm", "15"), ("mười hai", "12"), ("hai mươi mốt", "21"), ("ba mươi tư", "34"), ("chín mươi chín", "99"),
 ("một trăm", "100"), ("hai trăm lẻ năm", "205"), ("hai trăm năm mươi", "250"), ("ba trăm hai mươi", "320"),
 ("một nghìn hai trăm", "1200"), ("hai nghìn không trăm hai mươi sáu", "2026"),
 # money
 ("sáu triệu ba trăm chín mươi nghìn đồng", "6.390.000 đồng"), ("năm triệu hai", "5.200.000"), ("một triệu rưỡi", "1.500.000"),
 ("ba nghìn rưỡi", "3500"), ("hai trăm nghìn", "200.000"), ("bốn triệu tám trăm chín mươi nghìn", "4.890.000"),
 ("ba mươi nghìn", "30.000"), ("một tỷ hai", "1.200.000.000"), ("hai chục nghìn", "20.000"),
 ("ngân sách khoảng hai triệu bốn trăm năm mươi hai nghìn tám trăm đồng", "ngân sách khoảng 2.452.800 đồng"),
 # phone / digit strings
 ("không chín bảy bảy tám bảy chín bốn ba một", "0977879431"), ("số điện thoại không tám sáu sáu hai hai năm năm ba bốn", "số điện thoại 0866225534"),
 ("không ba chín chín không không không không không hai", "0399000002"), ("hai hai", "22"), ("năm năm ba bốn", "5534"),
 ("số hai ba", "số 23"),
 # dates / times
 ("ngày hai mươi lăm tháng mười", "ngày 25 tháng 10"), ("mùng ba tháng tư", "mùng 3 tháng 4"), ("tháng mười hai", "tháng 12"),
 ("ngày năm tháng mười một", "ngày 5 tháng 11"), ("ngày hai hai tháng mười", "ngày 22 tháng 10"),
 ("tháng mười năm hai nghìn không trăm hai mươi sáu", "tháng 10 năm 2026"), ("sinh năm hai không không năm", "sinh năm 2005"),
 ("tám giờ rưỡi", "8 giờ rưỡi"), ("chín giờ mười lăm", "9 giờ 15"), ("mười giờ kém mười lăm", "10 giờ kém 15"),
 ("hẹn ba giờ chiều", "hẹn 3 giờ chiều"), ("mười giờ ba mươi phút", "10 giờ 30 phút"),
 # decimal, percent
 ("hai phẩy năm mét", "2,5 mét"), ("giảm mười phần trăm", "giảm 10%"), ("ba chấm hai lít", "3,2 lít"), ("năm phần trăm", "5%"),
 # units / quantities
 ("lấy hai cái", "lấy 2 cái"), ("bảo hành hai năm", "bảo hành hai năm"), ("mười năm", "10 năm"), ("ba tháng", "3 tháng"),
 ("phòng hai mươi mét vuông", "phòng 20 mét vuông"), ("bốn mươi lít", "40 lít"),
 # must stay words
 ("một chút nhé", "một chút nhé"), ("em chờ một lát", "em chờ một lát"), ("hai bên", "hai bên"), ("ba không", "ba không"),
 ("còn hai không", "còn hai không"), ("hai ba ngày", "hai ba ngày"), ("năm sáu triệu", "năm sáu triệu"), ("ba bốn trăm nghìn", "ba bốn trăm nghìn"),
 ("năm nay", "năm nay"), ("mười mấy người", "mười mấy người"), ("không có", "không có"), ("vâng ạ", "vâng ạ"),
 ("em xem mẫu này đi", "em xem mẫu này đi"), ("cho mình hỏi", "cho mình hỏi"), ("hai lăm", "25"),
 ("không", "không"), ("một", "một"), ("năm", "năm"), ("năm năm", "55"),
 ("ba triệu hai trăm chín mươi", "3.290.000"), ("hai triệu năm trăm", "2.500.000"), ("ba triệu hai mươi", "ba triệu hai mươi"),
 ("tám đến mười hai tháng", "8 đến 12 tháng"), ("hai đến ba ngày", "2 đến 3 ngày"), ("một triệu một trăm sáu mươi mốt nghìn", "1.161.000"),
 ("giá hai triệu bốn trăm năm mươi hai nghìn tám trăm", "giá 2.452.800"), ("năm trăm nghìn", "500.000"),
 ("phụ thu ba mươi nghìn không em", "phụ thu 30.000 không em"), ("tầm sáu triệu không em", "tầm 6.000.000 không em"),
 ("thứ ba ngày hai mươi", "thứ 3 ngày 20"), ("thứ tư", "thứ 4"), ("quận một", "quận 1"), ("phường hai", "phường 2"),
 ("chốt cho chị một máy", "chốt cho chị 1 máy"), ("mã ét ca u ét en nờ", "mã SKU-SN"), ("mã en nờ a em mờ", "mã NAM"),
 # codes
 ("mã ét ca u ây pi ích", "mã SKU-AP-X"), ("size ét", "size S"), ("size ích e lờ", "size XL"), ("size em", "size em"),
 ("size ba mươi chín", "size 39"), ("model ây ích bốn không", "model AX40"), ("size mười hai", "size 12"),
]


class ItnTests(unittest.TestCase):
    def test_every_phrasing(self):
        for spoken, written in CASES:
            with self.subTest(spoken=spoken):
                self.assertEqual(ITN(spoken), written)

    def test_it_is_idempotent(self):
        for spoken, _ in CASES:
            with self.subTest(spoken=spoken):
                once = ITN(spoken)
                self.assertEqual(ITN(once), once)

    def test_an_empty_or_wordless_text_is_returned_as_is(self):
        self.assertEqual(ITN(""), "")
        self.assertEqual(ITN("dạ vâng"), "dạ vâng")

    def test_the_catalog_codes_load(self):
        self.assertIn("SKU-AP-X", catalog_codes())

    def test_a_missing_catalog_gives_no_codes(self):
        self.assertEqual(catalog_codes("no/such/file.json"), frozenset())


if __name__ == "__main__":
    unittest.main()
