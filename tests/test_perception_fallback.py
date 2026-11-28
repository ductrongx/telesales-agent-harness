import unittest

from ecommerce_callcenter_agent.perception.fallback import fallback_entities


class FallbackEntityTests(unittest.TestCase):
    def recover(self, text):
        entities = fallback_entities(text, "turn-1", "2026-11-13", recording_context=True)
        for item in entities:
            self.assertIn(item.source_text, text)
            self.assertEqual(item.source_turn_id, "turn-1")
        return [(e.name, e.value) for e in entities]

    def test_recovers_token_phone_explicit_price_and_code_with_exact_evidence(self):
        self.assertEqual(self.recover("Gọi [[PHONE_2]], giá 2 triệu đồng; mã SKU: AC-9000"), [
            ("phone_ref", "[[PHONE_2]]"), ("price_vnd", 2000000), ("sku", "AC-9000"),
        ])

    def test_incomplete_amount_and_uncued_number_are_not_facts(self):
        for text in ("Ngân sách khoảng 4 triệu 890, giá bên kia cao hơn 310",
                     "Giá hai triệu năm trăm", "Giá ưu đãi cho đơn trên 5 triệu"):
            self.assertEqual(self.recover(text), [])

    def test_distinguishes_budget_and_competitor_price(self):
        self.assertEqual(self.recover("Ngân sách 8 triệu, đối thủ bán giá 7 triệu"), [
            ("budget_vnd", 8000000), ("competitor_price_vnd", 7000000),
        ])

    def test_recovers_regional_delivery_and_contextual_competitor_price(self):
        self.assertIn(("delivery_days", 3), self.recover("Giao ngoại thành hai đến ba ngày làm việc"))
        self.assertIn(("competitor_price_vnd", 4300000), self.recover("Shop khác chị thấy bán bốn triệu ba"))
        self.assertNotIn(("competitor_price_vnd", 4300000), self.recover("Shop khác không bán bốn triệu ba"))

    def test_compound_money_is_one_amount_and_fees_do_not_reclassify_price(self):
        self.assertEqual(self.recover("Giá năm triệu hai trăm nghìn; phí vận chuyển 30 nghìn"), [
            ("price_vnd", 5200000), ("delivery_fee_vnd", 30000),
        ])

    def test_standalone_sku_keeps_prefix_and_room_count_is_not_quantity(self):
        self.assertEqual(self.recover("SKU-AP-X có trong 2 phòng"), [("sku", "SKU-AP-X")])

    def test_each_callback_date_retains_its_own_evidence(self):
        self.assertEqual(self.recover("Gọi ngày mai; hẹn ngày kia"), [
            ("callback_date", "2026-11-14"), ("callback_date", "2026-11-15"),
        ])

    def test_total_cod_preserves_the_explicit_compound_amount(self):
        self.assertEqual(self.recover("Tổng COD là 1 triệu 365.000 đồng"), [
            ("payment", "COD"), ("price_vnd", 1365000),
        ])

    def test_long_alphanumeric_codes_are_not_monetary_numbers(self):
        self.assertEqual(self.recover("mã " + "1" * 60 + "X"), [])

    def test_budget_limits_and_approximate_budget_are_not_product_prices(self):
        self.assertEqual(self.recover("Giá không quá 5 triệu; ngân sách tối đa của chị khoảng 8 triệu"), [
            ("budget_vnd", 5000000), ("budget_vnd", 8000000),
        ])
        self.assertEqual(self.recover("Đơn từ 5 triệu được giảm giá; giá sản phẩm 3 triệu"), [
            ("price_vnd", 3000000),
        ])

    def test_explicit_free_exchange_and_promo_iso_expiry_keep_exact_evidence(self):
        self.assertEqual(self.recover(
            "Đổi hàng miễn phí; giao hàng miễn phí. Ưu đãi áp dụng đến 2026-12-01"), [
            ("exchange_fee_vnd", 0),
            ("promo_expiry", "2026-12-01"),
        ])
        self.assertEqual(self.recover("Gọi lại ngày 2026-12-02"), [])

    def test_exchange_size_relation_and_duration_are_distinguished(self):
        self.assertEqual(self.recover("Đổi sai em sang eo; đổi sai 7 ngày"), [
            ("size_old", "M"), ("size_new", "L"),
        ])

    def test_stock_and_payment_phonetics_need_context(self):
        self.assertEqual(self.recover(
            "Hiện còn màu đen mỗi màu 2 đôi; thanh toán chuyển khoảng"), [
            ("in_stock", True), ("color", "den"), ("payment", "bank"),
        ])
        self.assertEqual(self.recover("Chuyển khoảng sân rồi đi"), [])

    def test_asr_phonetics_for_stock_cod_and_free_shipping_threshold(self):
        text = ("Hi\u1ec7n c\u00f2n \u0111\u1ee7 ba m\u1ea5y; t\u1ed5ng x\u00ea \u00f4 d\u00ea. "
                "C\u1ea3 hai \u0111\u01a1n \u0111\u1ec1u tr\u00ean hai tri\u1ec7u "
                "n\u00ean \u0111\u01b0\u1ee3c mi\u1ec5n ph\u00ed v\u1eadn chuy\u1ec3n")
        recovered = self.recover(text)
        self.assertIn(("in_stock", True), recovered)
        self.assertIn(("payment", "COD"), recovered)
        self.assertIn(("min_free_ship_vnd", 2000000), recovered)

    def test_recovers_cod_fee_question_and_asr_misheard_exchange_window(self):
        recovered = self.recover(
            "Đơn dưới 10 triệu thanh toán cpt có miễn phí thu hộ không em; "
            "đổi sai lần đầu, vẫn trong hàng bảy ngày")
        self.assertIn(("payment", "COD"), recovered)
        self.assertIn(("return_days", 7), recovered)

    def test_promo_expiry_with_expired_from_date_cue(self):
        self.assertIn(("promo_expiry", "2026-10-07"),
                      self.recover("Mã ưu đãi hết hạn từ ngày bảy tháng mười"))
    def test_budget_punctuation_shipping_threshold_and_negative_free_exchange(self):
        self.assertIn(("budget_vnd", 5690500),
                      self.recover("Ngân sách tối đa của chị, khoảng 5690500 đồng"))
        self.assertIn(("min_free_ship_vnd", 500000),
                      self.recover("Đơn từ 500.000 được miễn phí ship"))
        for text in ("Đổi hàng không được miễn phí", "Đổi hàng tính phí, giao hàng miễn phí"):
            self.assertNotIn(("exchange_fee_vnd", 0), self.recover(text))
        self.assertNotIn(("promo_expiry", "2026-12-01"),
                         self.recover("Gọi lại tới 2026-12-01"))


if __name__ == "__main__":
    unittest.main()
