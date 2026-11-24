"""TN for TTS: the written sentence → what the voice should say."""
import unittest

from ecommerce_callcenter_agent.voice.tts_text import number_words, to_spoken


class NumberWordsTests(unittest.TestCase):
    def test_vietnamese_number_rules(self):
        cases = {
            0: "không", 1: "một", 5: "năm", 10: "mười", 11: "mười một", 15: "mười lăm",
            21: "hai mươi mốt", 25: "hai mươi lăm", 34: "ba mươi bốn", 100: "một trăm",
            105: "một trăm lẻ năm", 110: "một trăm mười", 999: "chín trăm chín mươi chín",
            1000: "một nghìn", 1005: "một nghìn không trăm lẻ năm",
            2026: "hai nghìn không trăm hai mươi sáu",
            249000: "hai trăm bốn mươi chín nghìn",
            4890000: "bốn triệu tám trăm chín mươi nghìn",
            5200000: "năm triệu hai trăm nghìn",
            1000000: "một triệu", 1000500: "một triệu năm trăm",
            1000005: "một triệu không trăm lẻ năm",
        }
        for value, words in cases.items():
            with self.subTest(value=value):
                self.assertEqual(number_words(value), words)


class MoneyTests(unittest.TestCase):
    def test_every_written_form_of_one_price_reads_the_same(self):
        want = "bốn triệu tám trăm chín mươi nghìn đồng"
        for written in ("4.890.000đ", "4.890.000 đ", "4.890.000₫", "4890000đ", "4.890.000 đồng",
                        "4,890,000 VNĐ", "4.890.000vnd"):
            with self.subTest(written=written):
                self.assertEqual(to_spoken(written), want)

    def test_scaled_forms(self):
        self.assertEqual(to_spoken("249k"), "hai trăm bốn mươi chín nghìn")
        self.assertEqual(to_spoken("249 nghìn"), "hai trăm bốn mươi chín nghìn")
        self.assertEqual(to_spoken("5tr"), "năm triệu")
        self.assertEqual(to_spoken("5 triệu"), "năm triệu")
        self.assertEqual(to_spoken("4,5tr"), "bốn phẩy năm triệu")

    def test_price_inside_a_sentence(self):
        self.assertEqual(
            to_spoken("Dạ mẫu X giá 4.890.000đ ạ."),
            "Dạ mẫu X giá bốn triệu tám trăm chín mươi nghìn đồng ạ.")

    def test_a_word_starting_with_d_is_not_a_currency(self):
        self.assertEqual(to_spoken("chị lấy 5 đơn"), "chị lấy năm đơn")


class PhoneTests(unittest.TestCase):
    def test_every_grouping_reads_in_the_same_three_groups(self):
        want = "không chín tám hai, một hai ba, bốn năm sáu"
        for written in ("0982123456", "0982 123 456", "0982.123.456", "0982-123-456", "+84982123456"):
            with self.subTest(written=written):
                self.assertEqual(to_spoken(written), want)

    def test_phone_in_a_question(self):
        self.assertEqual(
            to_spoken("Số của chị là 0982 123 456, đúng không ạ?"),
            "Số của chị là không chín tám hai, một hai ba, bốn năm sáu, đúng không ạ?")

    def test_a_short_digit_run_is_not_a_phone(self):
        self.assertEqual(to_spoken("còn 0912 chiếc"), "còn không chín một hai chiếc")


class DateAndTimeTests(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(to_spoken("hôm 12/03"), "hôm ngày mười hai tháng ba")
        self.assertEqual(to_spoken("ngày 5/10/2026"),
                         "ngày ngày năm tháng mười năm hai nghìn không trăm hai mươi sáu")

    def test_an_impossible_date_is_left_alone(self):
        self.assertEqual(to_spoken("tỷ lệ 45/13"), "tỷ lệ bốn mươi lăm/mười ba")

    def test_clock_times(self):
        self.assertEqual(to_spoken("lúc 9:30"), "lúc chín giờ ba mươi")
        self.assertEqual(to_spoken("lúc 9h30"), "lúc chín giờ ba mươi")
        self.assertEqual(to_spoken("lúc 9h"), "lúc chín giờ")
        self.assertEqual(to_spoken("lúc 14:00"), "lúc mười bốn giờ")


class UnitsAndCodesTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(to_spoken("phòng 25m²"), "phòng hai mươi lăm mét vuông")
        self.assertEqual(to_spoken("phòng 25 m2"), "phòng hai mươi lăm mét vuông")
        self.assertEqual(to_spoken("giảm 10%"), "giảm mười phần trăm")
        self.assertEqual(to_spoken("nặng 2kg"), "nặng hai ki lô gam")

    def test_sizes_are_read_as_letters(self):
        self.assertEqual(to_spoken("size L"), "size e lờ")
        self.assertEqual(to_spoken("size XL"), "size ích e lờ")
        self.assertEqual(to_spoken("cỡ M"), "cỡ em mờ")

    def test_sku_uses_the_catalog_name_or_a_neutral_phrase(self):
        names = {"SKU-AP-X": "máy lọc không khí X"}
        self.assertEqual(to_spoken("Mẫu SKU-AP-X còn hàng", product_name=names.get),
                         "Mẫu máy lọc không khí X còn hàng")
        self.assertEqual(to_spoken("Mẫu SKU-ZZ-9 còn hàng", product_name=names.get),
                         "Mẫu sản phẩm này còn hàng")
        self.assertEqual(to_spoken("Mẫu SKU-AP-X còn hàng"), "Mẫu sản phẩm này còn hàng")

    def test_order_codes_are_spelled_in_groups(self):
        self.assertEqual(to_spoken("đơn DH12345"), "đơn đê hát, một hai ba bốn năm")

    def test_abbreviations(self):
        self.assertEqual(to_spoken("giao COD nhé"), "giao thanh toán khi nhận hàng nhé")
        self.assertEqual(to_spoken("cho em xin SĐT"), "cho em xin số điện thoại")

    def test_plain_numbers_and_decimals(self):
        self.assertEqual(to_spoken("giao trong 2 đến 3 ngày"), "giao trong hai đến ba ngày")
        self.assertEqual(to_spoken("dày 1,5 mm"), "dày một phẩy năm mi li mét")
        self.assertEqual(to_spoken("tối đa 12 mét"), "tối đa mười hai mét")


class SymbolsTests(unittest.TestCase):
    def test_markdown_and_bullets_do_not_reach_the_voice(self):
        self.assertEqual(to_spoken("**Dạ** chị chọn `X` nhé"), "Dạ chị chọn X nhé")
        self.assertEqual(to_spoken("- màu trắng\n- màu đen"), "màu trắng. màu đen")
        self.assertEqual(to_spoken("1. màu trắng\n2. màu đen"), "màu trắng. màu đen")

    def test_nothing_to_change_is_returned_as_is(self):
        text = "Dạ em chào chị Hoa ạ, chị cần em hỗ trợ gì không ạ?"
        self.assertEqual(to_spoken(text), text)

    def test_no_digit_survives_in_a_typical_sales_sentence(self):
        text = ("Dạ mẫu X giá 4.890.000đ, giảm 10%, giao trong 2-3 ngày, "
                "phòng 25m² dùng tốt, khuyến mãi tới 16/03 ạ.")
        self.assertNotRegex(to_spoken(text), r"\d")


if __name__ == "__main__":
    unittest.main()
