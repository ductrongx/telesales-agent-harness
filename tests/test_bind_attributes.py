"""A number has to be the value of the attribute the sentence states, not any number on record."""
import unittest

from ecommerce_callcenter_agent.agent.verifier import bind_earlier_quote, bind_warranty


def state(**brief):
    return {"messages": [], "call_brief": brief, "orchestration": {}, "working_slots": {}, "cart": [],
            "identity": {"status": "resolved"}}


class WarrantyTests(unittest.TestCase):
    """AirPure X and Xiaomi Smart 4 Lite are listed at 24 months, a Panasonic fan at 12."""

    def test_a_wrong_duration_for_the_named_product_takes_the_catalog_value(self):
        for said in ("Máy lọc không khí AirPure X được bảo hành 30 ngày ạ.",
                     "Xiaomi Smart 4 Lite bảo hành là 12 tháng nếu có lỗi nhà sản xuất.",
                     "AirPure X bảo hành 1 năm anh nhé."):
            with self.subTest(said=said):
                text, fixes = bind_warranty(said, state())
                self.assertIn("24 tháng", text)
                self.assertEqual(len(fixes), 1)

    def test_the_right_duration_in_any_unit_stays(self):
        for said in ("AirPure X bảo hành 24 tháng.", "AirPure X được bảo hành 2 năm ạ."):
            with self.subTest(said=said):
                self.assertEqual(bind_warranty(said, state()), (said, []))

    def test_other_guarantees_and_parts_are_not_the_products_warranty(self):
        for said in ("AirPure X bảo hành 24 tháng, đổi mới trong 30 ngày nếu lỗi.",
                     "Màng lọc của AirPure X không bảo hành, thay sau 6 tháng.",
                     "Motor quạt bảo hành 10 năm."):
            with self.subTest(said=said):
                self.assertEqual(bind_warranty(said, state()), (said, []))

    def test_no_product_or_two_products_is_left_alone(self):
        for said in ("Sản phẩm bảo hành 30 ngày ạ.", "AirPure X và Xiaomi Smart 4 Lite bảo hành 12 tháng."):
            with self.subTest(said=said):
                self.assertEqual(bind_warranty(said, state()), (said, []))


class EarlierQuoteTests(unittest.TestCase):
    RECORD = {"products_advised": [{"sku": "SKU-AP-X", "price_quoted_vnd": 4500000}]}

    def test_the_earlier_quote_is_the_recorded_one(self):
        for said in ("Dạ, hôm trước chị được báo giá 4.890.000đ cho máy lọc ạ.",
                     "Lần trước em đã báo anh 4.890.000đ."):
            with self.subTest(said=said):
                text, fixes = bind_earlier_quote(said, state(**self.RECORD))
                self.assertIn("4.500.000đ", text)
                self.assertEqual(fixes, [(4890000, 4500000)])

    def test_todays_price_next_to_it_stays(self):
        said = "Hôm trước chị được báo 4.500.000đ, còn hôm nay giá là 4.890.000đ ạ."
        self.assertEqual(bind_earlier_quote(said, state(**self.RECORD)), (said, []))

    def test_without_a_record_nothing_is_changed(self):
        said = "Hôm trước chị được báo giá 4.890.000đ."
        self.assertEqual(bind_earlier_quote(said, state()), (said, []))


if __name__ == "__main__":
    unittest.main()
