"""Claim field names follow BTC's ``ground_truth_facts`` vocabulary.

``reference_eval.hallucination_rate`` compares a claim with the ground truth only when its
field name is a ground-truth key, and every ``price_vnd`` of a call against the one price
of the call's product. Each figure must therefore carry the field that says what it is: a
list price, a quote from an earlier call, a budget, another product's price. These cases
come from the BTC public sample traces (2026-11-20), where the agent spoke correctly and
the old field names scored as hallucinations.
"""
import unittest

from ecommerce_callcenter_agent.evaluation.speech_rules import (
    bind_trace_claims, extract_claims,
)


def fields(text):
    return [(c["field"], c["value"]) for c in extract_claims(text)]


class MoneyFieldTests(unittest.TestCase):
    def test_the_price_a_discount_starts_from_is_the_list_price(self):
        got = fields("Dạ giá hôm nay vẫn là 1.521.000đ ạ, đã áp mã RUN-10 giảm 10% từ giá 1.690.000đ.")
        self.assertIn(("price_vnd", 1521000), got)
        self.assertIn(("list_price_vnd", 1690000), got)
        self.assertNotIn(("price_vnd", 1690000), got)

    def test_a_dated_quote_from_an_earlier_call_is_a_previous_price(self):
        for text in ("Hôm 25/09 em có tư vấn máy lọc không khí AirPure X cho chị với giá 4.390.000đ.",
                     "Dạ đúng là hôm 25/09 em báo chị giá 4.390.000đ cho AirPure X."):
            with self.subTest(text=text):
                got = fields(text)
                self.assertIn(("previous_price_vnd", 4390000), got)
                self.assertNotIn(("price_vnd", 4390000), got)

    def test_todays_price_next_to_a_recalled_quote_stays_the_price(self):
        got = fields("Hôm 25/09 em báo giá 4.390.000đ. Giá AirPure X hôm nay là 4.890.000đ.")
        self.assertIn(("price_vnd", 4890000), got)

    def test_chi_the_customer_is_not_chi_only(self):
        got = fields("Giá hôm nay là 5.200.000đ, nhích hơn ngân sách 5 triệu của chị 200.000đ.")
        self.assertEqual([v for f, v in got if f == "price_vnd"], [5200000])
        self.assertIn(("budget_vnd", 5000000), got)
        self.assertIn(("price_difference_vnd", 200000), got)

    def test_keeping_to_an_amount_is_a_budget(self):
        got = fields("Nếu chị muốn giữ đúng 5 triệu thì Xiaomi Smart 4 Lite giá 2.990.000đ.")
        self.assertIn(("budget_vnd", 5000000), got)
        self.assertIn(("price_vnd", 2990000), got)

    def test_chi_con_still_states_a_price(self):
        self.assertIn(("price_vnd", 4390000), fields("Sau giảm chỉ còn 4.390.000đ ạ."))


class OtherAmountTests(unittest.TestCase):
    def test_an_accessory_without_a_product_name_is_an_accessory_price(self):
        for text in ("Dạ màng lọc thay thế SKU-AP-FLT-X giá 690.000đ một chiếc ạ.",
                     "Màng lọc thay thế giá hôm nay là 690.000đ một cái ạ."):
            with self.subTest(text=text):
                self.assertEqual(fields(text), [("accessory_price_vnd", 690000)])

    def test_a_delivery_fee_by_zone(self):
        self.assertEqual(fields("Phí ship chỉ chia nội thành 25.000đ và liên tỉnh 35.000đ."),
                         [("delivery_fee_vnd", 25000), ("delivery_fee_vnd", 35000)])

    def test_one_units_price_in_a_multi_buy(self):
        got = fields("Mua 3 máy thì máy thứ ba được giảm 50% còn 2.445.000đ.")
        self.assertIn(("nth_item_price_vnd", 2445000), got)
        self.assertNotIn(("price_vnd", 2445000), got)

    def test_the_earlier_or_recalled_offer_ended(self):
        for text in ("Dạ chương trình giảm giá trước đó không còn áp dụng hôm nay ạ.",
                     "Dạ ưu đãi chị nhắc không còn áp dụng hôm nay ạ."):
            with self.subTest(text=text):
                got = fields(text)
                self.assertIn(("previous_promo_active", False), got)
                self.assertNotIn("promo_active", [f for f, _ in got])


class StockFieldTests(unittest.TestCase):
    def test_an_expected_restock_is_not_stock_today(self):
        got = fields("Hiện máy đã hết hàng, dự kiến có hàng về ngày 21/10.")
        self.assertIn(("in_stock", False), got)
        self.assertNotIn(("in_stock", True), got)

    def test_stock_named_as_the_topic_then_denied(self):
        got = fields("Còn hàng thì hôm nay vẫn chưa có, dự kiến về ngày 21/10 ạ.")
        self.assertIn(("in_stock", False), got)
        self.assertNotIn(("in_stock", True), got)

    def test_a_price_for_another_size_under_a_condition(self):
        got = fields("Mã RUN-10 chỉ dùng được cho size 42 với giá 1.161.000đ thôi ạ.")
        self.assertNotIn(("price_vnd", 1161000), got)
        self.assertIn(("conditional:price_vnd", 1161000), got)


class PromotionFieldTests(unittest.TestCase):
    def test_a_gift_and_free_delivery_are_not_a_price_promotion(self):
        got = fields("Hiện máy AirPure X giá 4.890.000đ đã được miễn phí giao hàng và "
                     "tặng kèm một màng lọc thay thế.")
        self.assertNotIn("promo_active", [f for f, _ in got])
        self.assertIn(("promo_gift_active", True), got)
        self.assertIn(("freeship", True), got)

    def test_free_cod_collection_is_not_a_promotion_or_freeship(self):
        got = fields("Dạ giá hôm nay là 890.000đ ạ, đang áp chương trình miễn phí thu hộ COD "
                     "nên anh không mất thêm phí thu hộ.")
        self.assertNotIn("promo_active", [f for f, _ in got])
        self.assertNotIn("freeship", [f for f, _ in got])
        self.assertIn(("cod_fee_vnd", 0), got)

    def test_a_discount_is_a_price_promotion(self):
        self.assertIn(("promo_active", True), fields("Đang áp mã RUN-10 giảm 10% nên giá còn 1.521.000đ."))

    def test_a_named_code_that_expired_is_that_codes_status_only(self):
        got = fields("Nhưng chương trình áp mã AP-SEP đó đã hết hạn ngày 30/09 rồi ạ.")
        self.assertIn(("promo_AP-SEP_active", False), got)
        self.assertNotIn("promo_active", [f for f, _ in got])


class CallBindingTests(unittest.TestCase):
    @staticmethod
    def call(*turns):
        """Rows of one call: each turn is (agent_text, tool_calls)."""
        return [{"scenario_id": "S", "call": "call_1", "turn": i, "claims": extract_claims(text),
                 "tool_calls": tools} for i, (text, tools) in enumerate(turns, start=1)]

    @staticmethod
    def priced(rows):
        return {(c["field"], c["value"]) for r in rows for c in r["claims"] if "price" in c["field"]}

    def test_another_products_price_is_an_alternative(self):
        rows = bind_trace_claims(self.call(
            ("Máy AirPure Y giá hôm nay 5.200.000đ. Nếu cần rẻ hơn thì Xiaomi Smart 4 Lite giá 2.990.000đ.", []),
            ("Dạ AirPure Y vẫn giá 5.200.000đ ạ.", [])))
        self.assertEqual(self.priced(rows), {("price_vnd", 5200000), ("alt_price_vnd", 2990000)})
        alt = next(c for r in rows for c in r["claims"] if c["field"] == "alt_price_vnd")
        self.assertEqual((alt["sku"], alt["main_sku"]), ("SKU-XM-4L", "SKU-AP-Y"))

    def test_the_product_the_call_ends_on_is_the_main_one(self):
        rows = bind_trace_claims(self.call(
            ("Máy AirPure Y giá hôm nay 5.200.000đ.", []),
            ("Phòng 35m2 thì Xiaomi Smart 4 Lite giá 2.990.000đ hợp hơn ạ.", [])))
        self.assertEqual(self.priced(rows), {("alt_price_vnd", 5200000), ("price_vnd", 2990000)})

    def test_an_accessory_is_never_the_main_product(self):
        rows = bind_trace_claims(self.call(
            ("Máy AirPure Y giá hôm nay 5.200.000đ.", []),
            ("Màng lọc thay thế AirPure X/Y giá 690.000đ một chiếc ạ.", [])))
        self.assertIn(("price_vnd", 5200000), self.priced(rows))
        self.assertNotIn(("price_vnd", 690000), self.priced(rows))

    def test_the_ordered_product_is_the_main_one(self):
        order = {"name": "order.create", "args": {"sku": "SKU-SN-RUN2-40-DEN", "qty": 1},
                 "result": {"order_id": "OD1", "status": "created"}}
        rows = bind_trace_claims(self.call(
            ("Giày RunLite 2 Pro giá 1.521.000đ ạ.", [order]),
            ("Còn RunLite 1 giá 1.290.000đ ạ.", [])))
        self.assertEqual(self.priced(rows), {("price_vnd", 1521000), ("alt_price_vnd", 1290000)})

    def test_a_gift_takes_the_code_the_tools_applied(self):
        quote = {"name": "pricing.get_quote", "args": {"sku": "SKU-AP-X"},
                 "result": {"sku": "SKU-AP-X", "final_price_vnd": 4890000, "applied_promos": [
                     {"promo_code": "COD-0", "type": "freecod"},
                     {"promo_code": "GIFT-FILTER", "type": "gift", "gift_sku": "SKU-AP-FLT-X"}]}}
        rows = bind_trace_claims(self.call(
            ("AirPure X giá 4.890.000đ và được tặng kèm một màng lọc.", [quote])))
        self.assertIn(("promo_GIFT-FILTER_active", True),
                      [(c["field"], c["value"]) for c in rows[0]["claims"]])

    def test_a_discontinued_edition_is_another_product(self):
        rows = bind_trace_claims(self.call(
            ("AirPure X giá hôm nay 4.890.000đ ạ.", []),
            ("Bản AirPure X 2024 đã ngừng bán và hiện hết hàng ạ.", [])))
        stock = [c for r in rows for c in r["claims"] if c["field"].endswith("in_stock")]
        self.assertEqual([c["field"] for c in stock], ["alt_in_stock"])

    def test_calls_are_bound_separately(self):
        rows = self.call(("Xiaomi Smart 4 Lite giá 2.990.000đ.", []))
        rows += [dict(self.call(("AirPure Y giá 5.200.000đ.", []))[0], call="call_2")]
        bind_trace_claims(rows)
        self.assertEqual([c["field"] for r in rows for c in r["claims"]], ["price_vnd", "price_vnd"])


class OrdinaryStockAndPromoSpeechTests(unittest.TestCase):
    """Sentences outside the samples: the rules must hold for everyday wording."""

    def test_stock_that_has_arrived_is_in_stock(self):
        for text in ("Hàng về rồi chị, em giữ cho chị một máy nhé.", "Máy đã có hàng lại rồi ạ."):
            with self.subTest(text=text):
                self.assertIn(("in_stock", True), fields(text))

    def test_stock_still_to_come_is_not_in_stock(self):
        for text in ("Hàng về ngày 5/12 ạ.", "Khi nào có hàng lại em báo chị nhé.",
                     "Dự kiến tuần sau có hàng về ạ."):
            with self.subTest(text=text):
                self.assertNotIn(("in_stock", True), fields(text))

    def test_no_promotion_on_the_product_asked_about_is_todays_state(self):
        self.assertIn(("promo_active", False), fields("Mẫu chị hỏi hiện không có khuyến mãi ạ."))

    def test_a_gift_no_tool_applied_is_scored_as_a_promotion(self):
        rows = [{"scenario_id": "S", "call": "call_1", "turn": 1, "tool_calls": [],
                 "claims": extract_claims("Máy được tặng kèm bình giữ nhiệt ạ.")}]
        bind_trace_claims(rows)
        self.assertIn(("promo_active", True), [(c["field"], c["value"]) for c in rows[0]["claims"]])


if __name__ == "__main__":
    unittest.main()
