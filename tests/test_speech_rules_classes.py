"""Extractor v2, one test per class of wording -- with sentences written for the test.

None of these sentences is copied from a sample that was read while writing the rules:
each class is exercised with other products, numbers and phrasing, and with the negative
case that the class must not over-match.
"""
import unittest

from ecommerce_callcenter_agent.evaluation.speech_rules import (
    canonical, extract_claims, extract_questions, extractor_fingerprint,
)


def fields(text):
    return [(c["field"], c["value"]) for c in extract_claims(text)]


def slots(text):
    return [(q["slot"], q["type"]) for q in extract_questions(text)]


class FairReadingTests(unittest.TestCase):
    """What a sentence states, read without inventing a claim the agent did not make.

    Each pair also keeps the plain statement detected, so a fix cannot hide a real error.
    """

    def test_a_restock_still_to_come_is_not_stock_today(self):
        self.assertNotIn(("in_stock", True), fields("Mẫu này hết rồi, tầm 5/11 mới có hàng về anh ạ."))
        self.assertNotIn(("in_stock", True), fields("Khoảng 12/11 có hàng về, em báo anh nhé."))
        self.assertNotIn(("in_stock", True), fields("Anh đặt trước để mai có hàng là em giao luôn."))
        self.assertIn(("in_stock", True), fields("Mẫu này còn hàng anh ạ."))

    def test_a_condition_is_not_a_stock_fact(self):
        self.assertNotIn(("in_stock", True), fields("Đổi được ạ, điều kiện là màu mới còn hàng."))

    def test_a_promotion_ending_later_runs_today(self):
        self.assertNotIn(("promo_gift_active", False),
                         fields("Quà tặng áp dụng đến hết thứ sáu, sau ngày đó sẽ không còn quà."))
        self.assertNotIn(("promo_ABC-NOV_active", False),
                         fields("Mã ABC-NOV hết hạn hôm nay anh nhé."))
        self.assertIn(("promo_ABC-NOV_active", False), fields("Mã ABC-NOV đã hết hạn rồi ạ."))
        self.assertNotIn(("promo_ABC-NOV_active", False),
                         fields("Đơn tạo từ ngày 20/11 trở đi là không còn mã ABC-NOV."))
        # An end already past stays off, whatever date it names.
        self.assertIn(("promo_gift_active", False),
                      fields("Ưu đãi tặng kèm quà đã hết hạn từ 10/11 nên không còn ạ."))

    def test_a_delivery_fee_after_an_address_is_not_a_price(self):
        got = fields("Phí giao tới địa chỉ mới của anh là 0đ ạ.")
        self.assertNotIn(("price_vnd", 0), got)
        self.assertIn(("delivery_fee_vnd", 0), got)

    def test_a_budget_named_after_its_figure_is_a_budget(self):
        got = fields("Mức 3.000.000đ thì em hiểu, đó là ngân sách anh đặt ra.")
        self.assertIn(("budget_vnd", 3_000_000), got)
        self.assertNotIn(("price_vnd", 3_000_000), got)

    def test_free_delivery_and_its_threshold(self):
        self.assertIn(("freeship", True), fields("Giao về Huế không mất phí giao anh ạ."))
        self.assertIn(("freeship", False),
                      fields("Đơn của anh chưa đạt mức 2.000.000đ để được miễn phí vận chuyển."))
        self.assertIn(("freeship", False), fields("Đơn này tính phí vận chuyển 30.000đ ạ."))

    def test_an_accessory_in_general_is_not_the_product_price(self):
        self.assertIn(("accessory_price_vnd", 450_000),
                      fields("Lõi lọc thường thay mỗi 6 tháng, giá 450.000đ một lõi."))
        # Named by its code, the accessory is a product: the call binding decides.
        self.assertIn(("price_vnd", 450_000),
                      fields("Lõi lọc SKU-WP-FLT-1 dùng cho máy này, giá hôm nay là 450.000đ."))


class SpokenNumeralTests(unittest.TestCase):
    def test_spoken_money_durations_percent_and_dates_become_digits(self):
        self.assertIn("2490000 đồng", canonical("giá hai triệu bốn trăm chín mươi nghìn"))
        self.assertIn("6500000 đồng", canonical("tầm sáu triệu rưỡi"))
        self.assertIn("12 tháng", canonical("bảo hành mười hai tháng"))
        self.assertIn("3-5 ngày", canonical("hoàn tiền ba đến năm ngày"))
        self.assertIn("20%", canonical("giảm hai mươi phần trăm"))
        self.assertIn("ngày 5/11", canonical("đến hết ngày năm tháng mười một"))

    def test_spoken_claims_are_extracted(self):
        got = fields("Quạt Senko giá bảy trăm hai mươi nghìn đồng, bảo hành mười hai tháng.")
        self.assertIn(("price_vnd", 720000), got)
        self.assertIn(("warranty_months", 12), got)

    def test_a_day_and_month_without_ngay_is_a_date_not_a_duration(self):
        self.assertEqual([f for f in fields("Đơn đặt mười lăm tháng chín, giao hai mươi tháng chín.")
                          if f[0].endswith(("_days", "_months"))], [])


class FieldBindingTests(unittest.TestCase):
    def test_total_difference_threshold_and_budget_are_not_prices(self):
        got = fields("Tổng hai nồi là 3.580.000đ, đắt hơn bản Lock&Lock 400.000đ. "
                     "Đơn trên 1.000.000đ được miễn phí giao; vừa ngân sách 4 triệu của cô.")
        self.assertIn(("total_vnd", 3580000), got)
        self.assertIn(("price_difference_vnd", 400000), got)
        self.assertIn(("threshold_vnd", 1000000), got)
        self.assertIn(("budget_vnd", 4000000), got)
        self.assertFalse([f for f in got if f[0] == "price_vnd"])

    def test_reduced_from_and_to(self):
        got = fields("Ghế Chicco giảm từ 3.200.000đ xuống còn 2.880.000đ.")
        self.assertIn(("list_price_vnd", 3200000), got)
        self.assertIn(("price_vnd", 2880000), got)

    def test_folding_collision_household_is_not_price(self):
        # "gia dụng" folds to the same letters as "giá".
        self.assertNotIn("price_vnd", [f for f, _ in fields("Đơn gia dụng từ 1.500.000đ được miễn phí ship.")])

    def test_folding_collision_pair_is_not_exchange(self):
        # "đôi" (pair) folds to the same letters as "đổi" (exchange).
        got = fields("Bên vận chuyển sẽ đến lấy đôi giày cũ trong hai ngày.")
        self.assertNotIn("return_days", [f for f, _ in got])

    def test_amount_right_after_a_product_or_bundle_is_its_price(self):
        self.assertIn(("price_vnd", 1490000), fields("Combo bình sữa 1.490.000đ, đã gồm quà."))

    def test_subject_is_the_product_named_before_the_figure(self):
        claims = extract_claims("Quạt đứng Senko TS16 giá 690.000đ; còn quạt tháp Xiaomi giá 1.990.000đ.")
        by_value = {c["value"]: c.get("sku") for c in claims if c["field"] == "price_vnd"}
        self.assertEqual(by_value, {690000: "SKU-FAN-SEN", 1990000: "SKU-FAN-TWR"})


class CueOrderAndFeeTests(unittest.TestCase):
    def test_a_fee_named_after_its_amount(self):
        got = fields("Tổng 890.000đ đã gồm 30.000đ phí giao hàng.")
        self.assertIn(("total_vnd", 890000), got)
        self.assertIn(("delivery_fee_vnd", 30000), got)

    def test_a_bare_fee_takes_its_kind_from_the_sentence(self):
        self.assertIn(("delivery_fee_vnd", 20000), fields("Giao Thủ Đức phí 20.000đ ạ."))
        self.assertIn(("exchange_shipping_fee_vnd", 25000),
                      fields("Đổi lần ba thì mình trả phí vận chuyển 25.000đ một chiều."))

    def test_price_after_a_promotion_is_a_price(self):
        self.assertIn(("price_vnd", 1530000), fields("Giá ghế Chicco sau giảm là 1.530.000đ."))

    def test_listed_without_the_word_gia(self):
        self.assertIn(("list_price_vnd", 2100000), fields("Quạt Panasonic niêm yết 2.100.000đ."))

    def test_cod_collection_fee_stated_free(self):
        self.assertIn(("cod_fee_vnd", 0), fields("Cô nhận hàng rồi trả tiền, không mất phí thu hộ."))

    def test_enough_conditions_is_not_stock(self):
        self.assertEqual([f for f in fields("Áo đã giặt nên không còn đủ điều kiện đổi.")
                          if "stock" in f[0]], [])

    def test_a_condition_runs_through_comma_continuations(self):
        got = fields("Ưu đãi chỉ áp dụng nếu đặt trước thứ Sáu, quà còn hàng lúc đặt.")
        self.assertFalse([f for f in got if f[0] == "gift_in_stock"])

    def test_gift_promotion_that_ended(self):
        self.assertIn(("promo_gift_active", False), fields("Quà tặng phễu đã hết hạn từ tuần trước."))


class SubjectAndScopeTests(unittest.TestCase):
    def test_a_weekday_is_not_a_count(self):
        self.assertEqual([f for f in fields("Dự kiến giao thứ Năm ngày hai mươi tháng mười một.")
                          if f[0].endswith("_days")], [])

    def test_a_purpose_clause_is_not_a_stock_assertion(self):
        self.assertNotIn(("in_stock", True), fields("Cô gửi em mã đơn, để em xem màu be còn hàng không nha."))

    def test_out_of_stock_belongs_to_the_product_unless_the_gift_is_its_subject(self):
        self.assertIn(("in_stock", False), fields("Quạt Senko đang hết hàng nên chưa tặng kèm được quà."))
        self.assertIn(("gift_in_stock", False), fields("Máy vẫn còn, nhưng quà tặng đã hết hàng."))

    def test_the_exception_after_ngoai_is_not_switched_off(self):
        got = fields("Không có khuyến mãi nào khác ngoài mã FAN20 ạ.")
        self.assertNotIn(("promo_FAN20_active", False), got)
        self.assertNotIn(("promo_active", False), got)

    def test_a_size_in_a_purchase_is_plain_stock(self):
        self.assertIn(("in_stock", True), fields("Áo Windbreak size L màu navy còn hàng ạ."))
        self.assertIn(("new_size_in_stock", True), fields("Đổi sang size L thì size L còn hàng ạ."))

    def test_a_bare_gift_mention_is_not_a_promotion(self):
        self.assertNotIn("promo_active", [f for f, _ in fields("Máy và quà đều còn hàng ạ.")])

    def test_a_value_question_takes_the_attribute_just_named(self):
        self.assertEqual(slots("Shop có giao nhanh và giao tiết kiệm; mình chọn cách nào ạ?"), [("unknown", "open")])
        self.assertEqual(slots("Bên em nhận MoMo, ZaloPay và chuyển khoản. Cô chọn cách nào ạ?"),
                         [("payment", "open")])

    def test_embedded_unsettled_questions_are_statements(self):
        self.assertEqual(slots("Em chưa xác minh được bản mới nặng hơn bao nhiêu ạ."), [])


class RecallAndScopeTests(unittest.TestCase):
    def test_via_is_not_gift(self):
        self.assertNotIn("gift_in_stock", [f.split(":")[-1] for f, _ in
                                           fields("Em sẽ nhắn chị qua Zalo khi máy có hàng.")])

    def test_a_quote_recalled_from_yesterday_is_a_previous_price(self):
        self.assertIn(("previous_price_vnd", 1990000),
                      fields("Hôm qua em đã báo giá quạt tháp Xiaomi là 1.990.000đ ạ."))
        self.assertIn(("price_vnd", 1990000),
                      fields("Giá quạt tháp Xiaomi hôm nay vẫn là 1.990.000đ như hôm qua em báo."))

    def test_a_total_named_before_its_price_words(self):
        self.assertIn(("total_vnd", 4380000), fields("Tổng giá sau giảm cho hai món là 4.380.000đ."))

    def test_cod_fee_written_cod_phi(self):
        self.assertIn(("cod_fee_vnd", 0), fields("Giao Gò Vấp được freeship, COD phí 0đ."))

    def test_a_hedge_about_the_restock_date_does_not_hedge_the_stock(self):
        got = fields("Quạt Panasonic vẫn hết hàng và shop chưa xác nhận ngày về.")
        self.assertIn(("in_stock", False), got)

    def test_an_embedded_stock_check_is_not_a_stock_fact(self):
        self.assertNotIn(("in_stock", True), fields("Em xem lại size kế tiếp còn hàng không rồi báo cô nha."))


class TraceReviewTests(unittest.TestCase):
    """Classes found by reading every graded question/claim of a rescored run."""

    def test_order_word_hang_is_not_a_product_question(self):
        self.assertEqual(slots("Chú cần em hỗ trợ đặt hàng hay tư vấn thêm gì không ạ?")[0][0],
                         "courtesy")

    def test_gift_stock_clause_is_not_a_promotion_claim(self):
        got = fields("Quà tặng phễu đang còn hàng ạ.")
        self.assertIn(("gift_in_stock", True), got)
        self.assertNotIn("promo_active", [f for f, _ in got])

    def test_a_price_the_agent_says_it_quoted_is_a_previous_price(self):
        got = fields("Lần trước giá em báo cho cô là 2.100.000đ ạ.")
        self.assertIn(("previous_price_vnd", 2100000), got)
        self.assertNotIn(("price_vnd", 2100000), got)


class AssertionStatusTests(unittest.TestCase):
    def test_rejected_customer_attributed_and_unverified_figures_are_kept_but_not_asserted(self):
        got = fields("Bảo hành là 12 tháng chứ không phải 18 tháng. "
                     "Mức phí 50.000đ như anh nói trên web là không đúng. "
                     "Phí lắp đặt em chưa xác minh được, khoảng 200.000đ.")
        names = [f for f, _ in got]
        self.assertIn(("warranty_months", 12), got)
        self.assertIn("negated:warranty_months", names)
        self.assertNotIn(("warranty_months", 18), got)
        self.assertTrue(any(n.startswith("customer:") for n in names))
        self.assertTrue(any(n.startswith("unverified:") for n in names))

    def test_conditional_stock_is_not_a_stock_assertion(self):
        got = fields("Nếu màu be còn hàng thì em giữ cho cô. Mẫu xám hiện còn hàng.")
        self.assertIn(("in_stock", True), got)
        self.assertTrue(any(f.startswith("conditional:") for f, _ in got))

    def test_the_word_khi_inside_khong_khi_is_not_a_condition(self):
        self.assertIn(("in_stock", True), fields("Máy lọc không khí Samsung AX40 còn hàng ạ."))

    def test_counted_stock(self):
        got = fields("Kho còn sáu bộ xe đẩy Joie Pact.")
        self.assertIn(("in_stock", True), got)
        self.assertIn(("stock_qty", 6), got)
        self.assertEqual(fields("Em chưa kiểm tra tồn kho ạ."), [])


class PromotionTests(unittest.TestCase):
    def test_running_ended_and_ineligible_are_three_different_things(self):
        self.assertIn(("promo_active", True), fields("Bình sữa Pigeon đang giảm 15% tuần này."))
        self.assertIn(("promo_gift_active", False), fields("Chương trình tặng túi trữ sữa đã kết thúc rồi ạ."))
        ineligible = fields("Mã MOM5 không áp dụng cho combo này.")
        self.assertIn(("promo_MOM5_eligible", False), ineligible)
        self.assertNotIn(("promo_active", False), ineligible)

    def test_an_end_date_is_an_expiry_not_an_ended_promotion(self):
        got = fields("Ưu đãi tặng phễu kết thúc ngày 30/11/2026.")
        self.assertIn(("promo_expiry", "2026-11-30"), got)
        self.assertNotIn(("promo_active", False), got)

    def test_free_delivery_and_free_exchange_shipping_are_separated(self):
        self.assertIn(("freeship", True), fields("Giao về Thủ Đức miễn phí ạ."))
        got = fields("Đổi size lần đầu được miễn phí vận chuyển hai chiều.")
        self.assertIn(("exchange_shipping_free", True), got)
        self.assertNotIn(("freeship", True), got)


class QuestionSlotTests(unittest.TestCase):
    def test_product_question_with_words_between_noun_and_nao(self):
        self.assertEqual(slots("Cô đang hỏi nồi chiên dung tích nào ạ?"), [("product_advised", "open")])
        self.assertEqual(slots("Chú cho em biết tên mẫu quạt chú quan tâm nhé."), [("product_advised", "open")])

    def test_attribute_question_is_not_a_product_question(self):
        self.assertEqual(slots("Bé nhà mình đi size nào ạ?"), [("size", "open")])
        self.assertEqual(slots("Anh lấy mấy cái ạ?"), [("qty", "open")])

    def test_proposals_courtesy_and_choices(self):
        self.assertEqual(slots("Cô có muốn em giữ hàng tới chiều không ạ?"), [("action_offer", "open")])
        self.assertEqual(slots("Anh có muốn xem thêm quạt tháp, phù hợp phòng 20m² không ạ?"),
                         [("action_offer", "open")])
        self.assertEqual(slots("Chị còn thắc mắc gì không ạ?"), [("courtesy", "open")])
        self.assertEqual(slots("Mình nhận hàng buổi sáng hay buổi chiều ạ?")[0][1], "open")
        self.assertEqual(slots("Cô thanh toán chuyển khoản hay COD ạ?"), [("payment", "open")])

    def test_machine_is_not_how_many(self):
        # "máy" (machine) folds to "mấy" (how many).
        self.assertEqual(slots("Em lên đơn hai máy cho anh nhé?"), [("action_offer", "open")])

    def test_statements_with_question_words_are_not_questions(self):
        self.assertEqual(slots("Hiện không có khuyến mãi nào khác cho mẫu này."), [])
        self.assertEqual(slots("Em chưa xác minh được bản mới có nhẹ hơn bản cũ không."), [])
        self.assertEqual(slots("Khi nào cô cần thì gọi em nhé."), [])

    def test_confirmation_of_a_named_product(self):
        self.assertEqual(slots("Cô đang hỏi máy hâm sữa Fatz đúng không ạ?"), [("product_advised", "confirm")])


class DevReviewTests(unittest.TestCase):
    """Classes found reading the graded claims of a dev run."""

    def test_price_after_a_discount_named_with_its_code(self):
        self.assertIn(("price_vnd", 2340000),
                      fields("Giá sau giảm với mã FAN-5 là 2.340.000 đồng cho mỗi máy."))

    def test_an_accessory_named_before_the_brand_owns_the_price(self):
        claims = extract_claims("Màng lọc thay thế cho AirPure Pro hiện giá 790 nghìn đồng.")
        price = next(c for c in claims if c["field"] == "accessory_price_vnd")
        self.assertEqual(price.get("sku"), "SKU-AP-FLT-P")

    def test_numbered_accessory_can_be_named_without_a_brand(self):
        from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

        self.assertEqual({sku for _, sku in product_mentions("Anh hỏi giá bộ lõi RO 1-2-3 thôi.")},
                         {"SKU-WF-CORE"})
        self.assertEqual(product_mentions("Anh hỏi bộ lõi RO thôi."), [])
        self.assertEqual(product_mentions("Máy RO 1-2-3 có mấy lõi?"), [])


class AdditionalPromotionTests(unittest.TestCase):
    """Denying an extra promotion is not saying the product has none."""

    def test_no_other_or_further_promotion_is_not_promo_off(self):
        for text in ("Bên em chưa có chương trình nào khác cho mẫu này đâu anh.",
                     "Dạ ngoài mức giảm đó thì không có thêm ưu đãi nữa chị ạ.",
                     "Hiện không còn khuyến mãi nào thêm cho đơn này."):
            with self.subTest(text=text):
                self.assertNotIn(("promo_active", False), fields(text))

    def test_a_plain_denial_is_still_promo_off(self):
        for text in ("Mẫu này hiện không có khuyến mãi chị ạ.",
                     "Chương trình ưu đãi đó đã kết thúc rồi anh."):
            with self.subTest(text=text):
                self.assertIn(("promo_active", False), fields(text))


class DatedAndItemisedAmountTests(unittest.TestCase):
    """A past price dated by what follows it; itemised amounts after a colon."""

    def test_an_amount_dated_in_the_past_after_it_is_not_todays_price(self):
        for text in ("Con số 980.000đ anh nghe lần trước là lúc còn chương trình cũ ạ.",
                     "Mức 2.150.000 đồng hôm qua em báo là ưu đãi đã hết hạn rồi chị.",
                     "Giá 640.000đ là giá ngày 3/10, chương trình đó không còn nữa."):
            with self.subTest(text=text):
                got = fields(text)
                self.assertFalse(any(f == "price_vnd" for f, _ in got), got)
                self.assertTrue(any(f == "previous_price_vnd" for f, _ in got), got)

    def test_todays_price_next_to_a_past_mention_stays_a_price(self):
        self.assertIn(("price_vnd", 1_250_000),
                      fields("Mẫu này giá 1.250.000đ, khác với hôm trước."))

    def test_a_fee_called_the_old_level_is_historical(self):
        got = fields("Dạ không ạ, phí đổi size 20.000đ là mức cũ. "
                     "Từ 01/10/2026 đổi size lần đầu được miễn phí.")
        self.assertNotIn(("exchange_fee_vnd", 20_000), got)
        self.assertIn(("historical:exchange_fee_vnd", 20_000), got)

    def test_a_specific_fee_is_not_an_old_one(self):
        got = fields("Phí đổi size cụ thể là 20.000đ ạ.")
        self.assertIn(("exchange_fee_vnd", 20_000), got)

    def test_the_last_zero_of_a_fee_is_not_a_free_fee(self):
        got = fields("Phí đổi size 20.000đ ạ.")
        self.assertIn(("exchange_fee_vnd", 20_000), got)
        self.assertNotIn(("exchange_fee_vnd", 0), got)

    def test_items_after_a_colon_are_not_the_total(self):
        got = fields("Tổng cộng 3.400.000đ: nồi chiên 2.100.000đ và máy xay 1.300.000đ.")
        self.assertIn(("total_vnd", 3_400_000), got)
        self.assertNotIn(("total_vnd", 2_100_000), got)
        self.assertNotIn(("total_vnd", 1_300_000), got)


class TraceContractTests(unittest.TestCase):
    def test_every_extracted_claim_fits_the_trace_annotation_model(self):
        """The extractor's output is validated by the trace model at export; a key the
        model does not declare stops a whole eval run, so check it here."""
        import asyncio

        from ecommerce_callcenter_agent.evaluation.annotation import RuleAnnotator

        text = ("Quạt đứng Senko TS16 giá 690.000đ, còn 6 cái; bảo hành 12 tháng. "
                "Không phải 18 tháng như cô đọc. Cô lấy mấy cái ạ?")
        annotations = asyncio.run(RuleAnnotator().annotate(
            agent_text=text, customer_text="", history=[], prior_facts=[], tool_calls=[]))
        self.assertTrue(any(c.sku == "SKU-FAN-SEN" for c in annotations.claims))
        self.assertTrue(annotations.questions)


class ManifestTests(unittest.TestCase):
    def test_fingerprint_names_version_and_content_hash(self):
        fp = extractor_fingerprint()
        self.assertEqual(fp["version"], "2.4.2")
        self.assertEqual(len(fp["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
