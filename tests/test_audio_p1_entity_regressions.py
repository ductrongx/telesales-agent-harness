import unittest

from ecommerce_callcenter_agent.audio.extract import _checked_result
from ecommerce_callcenter_agent.perception.audio_dates import normalize_audio_dates
from ecommerce_callcenter_agent.perception.fallback import fallback_entities


def fields(text: str):
    return [(entity.name, entity.value) for entity in fallback_entities(
        text, "turn-1", "2026-10-23", recording_context=True)]


class MoneyContextRegressionTests(unittest.TestCase):
    def checked_money(self, text, name, value, evidence):
        raw = {"intent": "recording", "uncertainties": [], "entities": [{
            "name": name, "value": value, "source_turn_id": "turn-1",
            "source_text": evidence, "polarity": "assert",
        }]}
        return _checked_result(
            raw, {"turn-1": [(text, "unknown")]}, "turn-1", text, "2026-10-23",
            recording_context=True, catalog_candidates=[], drafts=[]).entities

    def test_cod_confirmation_threshold_is_not_a_payment_fee(self):
        got = fields("COD khi nhận, phí thu hộ không đồng; đơn COD trên hai triệu cần gọi xác nhận.")
        self.assertIn(("payment_fee_vnd", 0), got)
        self.assertIn(("cod_confirmation_threshold_vnd", 2_000_000), got)
        self.assertNotIn(("payment_fee_vnd", 2_000_000), got)

    def test_order_total_is_not_a_payment_fee(self):
        got = fields("COD miễn phí thu hộ, tổng COD một triệu ba trăm sáu mươi lăm nghìn đồng.")
        self.assertIn(("total_vnd", 1_365_000), got)
        self.assertNotIn(("payment_fee_vnd", 1_365_000), got)

    def test_misheard_budget_does_not_become_product_price(self):
        got = fields("Có mẫu nào giá tầm ba triệu ba nghìn không em?")
        self.assertNotIn(("price_vnd", 3_000), got)

    def test_true_product_and_delivery_prices_remain(self):
        got = fields("Máy bán với giá hai triệu chín trăm chín mươi nghìn, phí giao hàng ba mươi nghìn.")
        self.assertIn(("price_vnd", 2_990_000), got)
        self.assertIn(("delivery_fee_vnd", 30_000), got)

    def test_saved_provider_money_is_revalidated_by_context(self):
        cases = [
            ("Phí thu hộ không đồng; đơn COD trên hai triệu cần gọi xác nhận.",
             "payment_fee_vnd", 2_000_000, "hai triệu"),
            ("Tổng COD một triệu ba trăm sáu mươi lăm nghìn đồng.",
             "payment_fee_vnd", 1_365_000, "một triệu ba trăm sáu mươi lăm nghìn"),
            ("Có mẫu nào giá tầm ba triệu ba nghìn không em?",
             "price_vnd", 3_003_000, "ba triệu ba nghìn"),
        ]
        for text, name, value, evidence in cases:
            with self.subTest(name=name, value=value):
                self.assertFalse(self.checked_money(text, name, value, evidence))

    def test_saved_provider_true_price_remains(self):
        entities = self.checked_money(
            "Máy bán với giá hai triệu chín trăm chín mươi nghìn đồng.",
            "price_vnd", 2_990_000, "hai triệu chín trăm chín mươi nghìn")
        self.assertEqual([(entity.name, entity.value) for entity in entities],
                         [("price_vnd", 2_990_000)])


class AssertionContextRegressionTests(unittest.TestCase):
    def test_expired_promotion_is_not_out_of_stock(self):
        self.assertNotIn(("in_stock", False), fields("Khuyến mãi đã hết hạn rồi chị nha."))
        raw = {"intent": "recording", "uncertainties": [], "entities": [{
            "name": "in_stock", "value": False, "source_turn_id": "turn-1",
            "source_text": "đã hết hạn", "polarity": "assert",
        }]}
        result = _checked_result(
            raw, {"turn-1": [("Khuyến mãi đã hết hạn rồi chị nha.", "unknown")]},
            "turn-1", "Khuyến mãi đã hết hạn rồi chị nha.", "2026-10-23",
            recording_context=True, catalog_candidates=[], drafts=[])
        self.assertFalse(result.entities)

    def test_stock_question_is_not_a_fact(self):
        self.assertNotIn(("in_stock", True), fields("Em xem cỡ kế tiếp còn hàng không nhé?"))

    def test_conditional_stock_is_not_a_fact(self):
        self.assertNotIn(("in_stock", True), fields("Size đổi còn hàng mới đổi được nha chị."))

    def test_direct_stock_assertions_remain(self):
        self.assertIn(("in_stock", True), fields("Size L hiện còn hàng chị nha."))
        self.assertIn(("in_stock", False), fields("Xiaomi Smart 4 Pro hiện hết hàng."))


class CallbackAndPaymentRegressionTests(unittest.TestCase):
    def test_non_callback_time_phrases_are_ignored(self):
        self.assertFalse(any(name.startswith("callback_") for name, _ in fields(
            "Shop chịu phí vận chuyển hai chiều.")))
        self.assertFalse(any(name.startswith("callback_") for name, _ in fields(
            "Anh đã liên hệ hai lần, ngân sách tối đa ba triệu.")))
        self.assertFalse(any(name.startswith("callback_") for name, _ in fields(
            "Chị gọi lại hỏi quà, hôm nay 23 rồi.")))

    def test_explicit_callback_schedule_remains(self):
        got = fields("Nhờ em gọi lại cho chị vào chiều mai nhé.")
        self.assertIn(("callback_period", "chiều"), got)
        self.assertIn(("callback_date", "2026-10-24"), got)

    def test_offered_methods_are_not_selected(self):
        got = fields("Chị chọn COD hay thanh toán online bằng chuyển khoản, MoMo hoặc ZaloPay ạ?")
        self.assertFalse(any(name == "payment" for name, _ in got))
        self.assertFalse(any(name == "payment" for name, _ in fields(
            "Nếu em chọn mẫu này thì bên mình có nhận thanh toán chuyển khoản ngân hàng không?")))

    def test_selected_method_remains(self):
        self.assertIn(("payment", "COD"), fields("Chị chọn COD miễn phí thu hộ nhé em."))


class SkuAndDateRegressionTests(unittest.TestCase):
    def test_catalog_candidate_alone_does_not_confirm_accessory_sku(self):
        source = "Xiaomi Smart 4 Lite giá hai triệu chín trăm chín mươi nghìn."
        raw = {"intent": "recording", "uncertainties": [], "entities": [{
            "name": "sku", "value": "SKU-XM-FLT", "source_turn_id": "turn-1",
            "source_text": "Xiaomi Smart 4 Lite",
        }]}
        result = _checked_result(
            raw, {"turn-1": [(source, "unknown")]}, "turn-1", source, "2026-10-23",
            recording_context=True,
            catalog_candidates=[{"sku": "SKU-XM-FLT", "name": "Màng lọc thay thế Xiaomi Smart 4"}],
            drafts=[],
        )
        self.assertNotIn("SKU-XM-FLT", [entity.value for entity in result.entities])

    def test_short_candidate_loses_to_full_product_evidence(self):
        source = "Anh nghiêng về Xiaomi 4 Pro hơn."
        raw = {"intent": "recording", "uncertainties": [], "entities": [{
            "name": "sku", "value": "SKU-AF-XM", "source_turn_id": "turn-1",
            "source_text": "Xiaomi 4", "polarity": "assert",
        }]}
        result = _checked_result(
            raw, {"turn-1": [(source, "unknown")]}, "turn-1", source, "2026-10-23",
            recording_context=True,
            catalog_candidates=[{"sku": "SKU-AF-XM", "name": "Nồi chiên không dầu Xiaomi 4.5L"}],
            drafts=[])
        self.assertNotIn("SKU-AF-XM", [entity.value for entity in result.entities])

    def test_relative_date_consumes_matching_spoken_day(self):
        self.assertEqual(normalize_audio_dates("hôm nay 23 rồi", "2026-10-23"),
                         "2026-10-23 rồi")

    def test_conflicting_spoken_day_is_preserved(self):
        self.assertEqual(normalize_audio_dates("hôm nay 22 rồi", "2026-10-23"),
                         "hôm nay 22 rồi")


if __name__ == "__main__":
    unittest.main()
