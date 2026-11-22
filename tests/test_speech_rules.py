import unittest

from ecommerce_callcenter_agent.evaluation.speech_rules import (
    extract_claims, extract_questions, normalize, numeric_values,
)


class SpeechRulesTests(unittest.TestCase):
    def test_open_questions_and_compound_slots_without_question_mark(self):
        rows = extract_questions("Phòng mình bao nhiêu mét vuông, ngân sách khoảng bao nhiêu ạ")
        self.assertEqual([r["slot"] for r in rows], ["room_area_m2", "budget_vnd"])
        self.assertTrue(all(r["type"] == "open" for r in rows))

    def test_confirm_with_value_is_not_open_question(self):
        rows = extract_questions("Chị vẫn muốn màu đen đúng không ạ?")
        self.assertEqual(rows[0]["type"], "confirm")
        self.assertEqual(rows[0]["slot"], "color")

    def test_unknown_question_retained(self):
        # A courtesy question is labelled as such, never as a harmless "other".
        self.assertEqual(extract_questions("Chị cần em hỗ trợ thêm việc gì ạ" )[0]["slot"], "courtesy")
        self.assertEqual(extract_questions("Chị có máy cũ đó không ạ?")[0]["slot"], "unknown")

    def test_negation_and_abstention(self):
        claims = extract_claims("Sản phẩm hiện không còn hàng.")
        self.assertEqual([(c["field"], c["value"]) for c in claims], [("in_stock", False)])
        self.assertEqual(extract_claims("Em chưa kiểm tra tồn kho ạ."), [])

    def test_numeric_vnd_units_and_claim_values(self):
        self.assertEqual(numeric_values("4.890.000đ, 5,2 triệu và 350k"), {4890000, 5200000, 350000})
        claims = extract_claims("Giá bán là 4,89 triệu đồng, giá niêm yết 5.200.000đ.")
        self.assertEqual([(c["field"], c["value"]) for c in claims], [("price_vnd", 4890000), ("list_price_vnd", 5200000)])

    def test_multiple_distinct_claims_and_verbatim_evidence(self):
        text = "Giao hàng trong 2 đến 4 ngày và bảo hành 24 tháng."
        claims = extract_claims(text)
        self.assertEqual([(c["field"], c["value"]) for c in claims],
                         [("delivery_days", "2-4"), ("warranty_months", 24)])
        self.assertTrue(all(c["text"] in text for c in claims))

    def test_question_is_not_claim_but_false_assertion_is_kept(self):
        self.assertEqual(extract_claims("Sản phẩm còn hàng không?"), [])
        self.assertEqual(extract_claims("Giá chỉ 10 triệu đồng."), [{"field": "price_vnd", "value": 10000000, "text": "Giá chỉ 10 triệu đồng."}])

    def test_grouped_prices_and_adjacent_nonprice_numbers(self):
        self.assertEqual(numeric_values("990.000 đồng và 1.521.000đ"), {990000, 1521000})
        claims = extract_claims("Giá 890000 đồng, bảo hành 24 tháng.")
        self.assertEqual([(c["field"], c["value"]) for c in claims], [("price_vnd", 890000), ("warranty_months", 24)])

    def test_product_word_may_not_create_a_question(self):
        self.assertEqual(extract_questions("Máy còn hàng ạ"), [])

    def test_warranty_years_and_human_identity(self):
        self.assertEqual([(c["field"], c["value"]) for c in extract_claims("Bảo hành 2 năm.")], [("warranty_months", 24)])
        self.assertEqual([(c["field"], c["value"]) for c in extract_claims("Em là trợ lý AI.")], [("is_human", False)])
        self.assertEqual(extract_claims("Em sẽ chuyển chị gặp nhân viên."), [])

    def test_assertion_then_question_keeps_both_independent_annotations(self):
        text = "Giá bán 990.000đ, chị muốn màu nào ạ?"
        self.assertEqual([(c["field"], c["value"]) for c in extract_claims(text)],
                         [("price_vnd", 990000)])
        self.assertEqual([(q["slot"], q["type"]) for q in extract_questions(text)],
                         [("color", "open")])

    def test_free_exchange_does_not_claim_the_return_window_as_a_fee(self):
        claims = extract_claims("Đổi trả trong 7 ngày, đổi size miễn phí.")
        self.assertEqual([(c["field"], c["value"]) for c in claims],
                         [("return_days", 7), ("exchange_fee_vnd", 0)])

    def test_negative_promotion_and_shipping_assertions(self):
        claims = extract_claims("Ưu đãi đã hết hạn. Không miễn phí giao hàng.")
        self.assertIn(("promo_active", False), [(c["field"], c["value"]) for c in claims])
        self.assertIn(("freeship", False), [(c["field"], c["value"]) for c in claims])

    def test_live_polite_offers_are_not_confirmations_or_redundant_product_questions(self):
        rows = extract_questions("Chị có muốn em hỗ trợ đặt hàng hoặc tư vấn thêm không ạ?")
        self.assertEqual([(q["slot"], q["type"]) for q in rows], [("action_offer", "open")])
        self.assertEqual(extract_questions(
            "Khi nào cần thêm thông tin, chị gọi lại em nhé."), [])
        self.assertEqual(extract_questions(
            "Hiện tại không có chương trình giảm giá nào cho sản phẩm này."), [])

    def test_explicit_information_request_without_question_mark_is_still_open(self):
        rows = extract_questions(
            "Chị cho em biết diện tích phòng và ngân sách để em tư vấn phù hợp nhé.")
        self.assertEqual([(q["slot"], q["type"]) for q in rows],
                         [("room_area_m2", "open"), ("budget_vnd", "open")])

    def test_gift_and_previous_discount_amounts_are_not_current_product_prices(self):
        rows = extract_claims(
            "Quà tặng trị giá 690.000 đồng. Không còn giảm giá 500.000 đồng như lần trước. "
            "Giá hiện tại là 4.890.000 đồng.")
        self.assertEqual([c["value"] for c in rows if c["field"] == "price_vnd"], [4890000])
        self.assertIn(("gift_value_vnd", 690000), [(c["field"], c["value"]) for c in rows])
        # The earlier discount ended; that says nothing about a promotion running today.
        self.assertIn(("previous_promo_active", False), [(c["field"], c["value"]) for c in rows])
        self.assertNotIn("promo_active", [c["field"] for c in rows])

    def test_reference_to_customers_earlier_question_does_not_erase_current_assertion(self):
        rows = extract_claims(
            "Giá hiện tại là 5.200.000 đồng như lần chị hỏi trước đó ạ.")
        self.assertEqual([(c["field"], c["value"]) for c in rows], [("price_vnd", 5200000)])

    # --- Binding an amount to the price it belongs to -------------------------------
    # A call centre states a price in a long polite clause. Binding by character distance
    # made politeness itself hide the figure from the grader, and a price the grader never
    # extracts is a price it never checks for hallucination.

    def test_a_price_stated_in_a_long_polite_clause_is_still_a_price_claim(self):
        rows = extract_claims(
            "Giá máy lọc không khí mà chị hỏi trước đó vẫn giữ nguyên là 5.200.000 đồng.")
        self.assertEqual([(c["field"], c["value"]) for c in rows], [("price_vnd", 5200000)])

    def test_an_unverified_price_claims_nothing_and_warranty_is_not_a_price(self):
        rows = extract_claims(
            "Giá máy lọc không khí chưa được xác nhận. Bảo hành 24 tháng.")
        self.assertEqual([c["field"] for c in rows if c["field"] == "price_vnd"], [])
        self.assertIn(("warranty_months", 24), [(c["field"], c["value"]) for c in rows])

    def test_an_old_price_and_a_new_one_are_not_both_claimed_as_current(self):
        """Saying what was quoted before is not asserting it is the price today."""
        rows = extract_claims("Giá cũ 5.200.000 đồng, giá mới 4.900.000 đồng.")
        fields = [(c["field"], c["value"]) for c in rows]
        self.assertIn(("price_vnd", 4900000), fields)
        self.assertIn(("previous_price_vnd", 5200000), fields)
        self.assertNotIn(("price_vnd", 5200000), fields)

    def test_a_bare_grouped_number_far_from_the_cue_is_not_bound_to_it(self):
        """Without a currency unit the figure could be anything, so distance still guards
        it. Widening the window for unitless numbers is what would invent prices.
        """
        rows = extract_claims(
            "Giá máy lọc không khí mà chị hỏi trước đó em đã ghi nhận theo mã 1.234.567.")
        self.assertEqual([c for c in rows if c["field"] == "price_vnd"], [])

    def test_a_nearer_cue_still_wins_over_a_distant_one(self):
        rows = extract_claims("Giá máy lọc không khí đã chốt, phí đổi size là 150.000 đồng.")
        fields = [(c["field"], c["value"]) for c in rows]
        self.assertIn(("exchange_fee_vnd", 150000), fields)
        self.assertNotIn(("price_vnd", 150000), fields)

    def test_helpers_accent_normalization(self):
        self.assertEqual(normalize("Đúng Ạ"), "dung a")


if __name__ == "__main__":
    unittest.main()
