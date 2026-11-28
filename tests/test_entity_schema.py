"""Canonical coercion and deterministic SKU resolution invariants."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from ecommerce_callcenter_agent.perception.entity_schema import (
    catalog_candidates, coerce_entity_value, resolve_product_name_to_sku,
    return_days_reject,
)


class CoercionTests(unittest.TestCase):

    def test_shoe_size_strings_coerce_to_int_and_clothing_to_canonical(self):
        cases = [("42", 42), ("41", 41), (42, 42), ("eo", "L"), ("em", "M"), ("XL", "XL")]
        for raw, expected in cases:
            value, reason = coerce_entity_value("size_new", raw)
            self.assertIsNone(reason, raw)
            self.assertEqual(value, expected, raw)

    def test_noncanonical_size_is_rejected(self):
        for raw in ("cỡ lớn", "xlarge", 0, -1, True):
            value, reason = coerce_entity_value("size", raw)
            self.assertIsNone(value, raw)
            self.assertIsNotNone(reason, raw)

    def test_vietnamese_color_and_payment_coerce_to_canonical(self):
        for raw, expected in (("đen", "den"), ("trắng", "trang"), ("xám", "xam")):
            value, reason = coerce_entity_value("color", raw)
            self.assertIsNone(reason, raw)
            self.assertEqual(value, expected, raw)
        for raw, expected in (("cê ô đê", "COD"), ("chuyển khoản", "bank"), ("mô mô", "momo")):
            value, reason = coerce_entity_value("payment", raw)
            self.assertIsNone(reason, raw)
            self.assertEqual(value, expected, raw)

    def test_unknown_color_and_payment_are_rejected(self):
        self.assertIsNone(coerce_entity_value("color", "hồng")[0])
        self.assertIsNone(coerce_entity_value("payment", "tiền mặt")[0])

    def test_blocker_must_be_canonical(self):
        value, reason = coerce_entity_value("blocker", "can can nhac them")
        self.assertIsNone(reason)
        self.assertEqual(value, "can can nhac them")
        self.assertIsNone(coerce_entity_value("blocker", "cân nhắc")[0])

    def test_promo_expiry_must_be_iso_date(self):
        self.assertEqual(coerce_entity_value("promo_expiry", "2026-10-22")[0], "2026-10-22")
        self.assertIsNone(coerce_entity_value("promo_expiry", "22/10")[0])
        self.assertIsNone(coerce_entity_value("promo_expiry", "2026-02-30")[0])

    def test_sku_resolves_catalog_names_and_order_id_requires_identifier_form(self):
        self.assertEqual(coerce_entity_value("sku", "SKU-AP-X")[0], "SKU-AP-X")
        self.assertEqual(coerce_entity_value("sku", "AirPure X")[0], "SKU-AP-X")
        self.assertIsNone(coerce_entity_value("sku", "AirPure")[0])
        self.assertEqual(coerce_entity_value("order_id", "OD-TEST-01")[0], "OD-TEST-01")
        self.assertIsNone(coerce_entity_value("order_id", "đơn cũ")[0])

    def test_exchange_fee_zero_is_kept_but_other_money_must_be_positive(self):
        self.assertEqual(coerce_entity_value("exchange_fee_vnd", 0)[0], 0)
        self.assertIsNone(coerce_entity_value("price_vnd", 0)[0])
        self.assertIsNone(coerce_entity_value("price_vnd", -1)[0])

    def test_room_area_is_positive_number(self):
        self.assertEqual(coerce_entity_value("room_area_m2", 30)[0], 30)
        self.assertEqual(coerce_entity_value("room_area_m2", 30.5)[0], 30.5)
        self.assertIsNone(coerce_entity_value("room_area_m2", 0)[0])
        self.assertIsNone(coerce_entity_value("room_area_m2", -1)[0])
        self.assertIsNone(coerce_entity_value("room_area_m2", "30")[0])


class ReturnDaysTests(unittest.TestCase):

    def test_lifespan_is_not_a_return_window(self):
        self.assertIsNotNone(return_days_reject("tuổi thọ khoảng 8 đến 12 tháng"))
        self.assertIsNotNone(return_days_reject("thay màng H3 sau 6 đến 12 tháng"))

    def test_exchange_window_is_allowed(self):
        self.assertIsNone(return_days_reject("hạn đổi bảy ngày"))
        self.assertIsNone(return_days_reject("đổi trả trong vòng 7 ngày"))


class SkuResolutionTests(unittest.TestCase):

    def test_unique_base_product_resolves(self):
        self.assertEqual(resolve_product_name_to_sku("Spectra S1"), "SKU-MB-PUMP1")
        self.assertEqual(resolve_product_name_to_sku("AirPure Mini"), "SKU-AP-MINI")
        self.assertEqual(resolve_product_name_to_sku("Combi Sugocal"), "SKU-MB-STR2")

    def test_exact_names_and_brand_model_aliases_resolve_without_fuzzy_margin(self):
        for name, sku in (
            ("Giày chạy bộ RunLite 1", "SKU-SN-RUN1"),
            ("RunLite 1", "SKU-SN-RUN1"),
            ("RunLite 2 Pro", "SKU-SN-RUN2"),
            ("máy lọc không khí AIRPURE X", "SKU-AP-X"),
            ("AirPure X", "SKU-AP-X"),
            ("Urban Classic", "SKU-SN-CAS"),
        ):
            with self.subTest(name=name):
                self.assertEqual(resolve_product_name_to_sku(name), sku)

    def test_duplicate_exact_names_remain_ambiguous(self):
        from ecommerce_callcenter_agent.catalog.search import ProductSearch
        search = ProductSearch([
            {"sku": sku, "name": "Máy Lumora S1", "brand": "Lumora", "category": ""}
            for sku in ("SKU-LUMORA-A", "SKU-LUMORA-B")
        ])
        with patch("ecommerce_callcenter_agent.catalog.search.default_search", return_value=search):
            self.assertIsNone(resolve_product_name_to_sku("Máy Lumora S1"))
            self.assertIsNone(resolve_product_name_to_sku("Lumora S1"))

    def test_bare_brand_and_mangled_names_stay_unresolved(self):
        # Bare brand spans variants; mangled ASR names must not be force-resolved.
        self.assertIsNone(resolve_product_name_to_sku("AirPure"))
        self.assertIsNone(resolve_product_name_to_sku("APX"))
        self.assertIsNone(resolve_product_name_to_sku("RuneLine 1"))
        self.assertIsNone(resolve_product_name_to_sku("AirPure Z"))
        self.assertIsNone(resolve_product_name_to_sku("RunLite"))


class CatalogCandidatesTests(unittest.TestCase):

    def test_mangled_turn_retrieves_correct_candidates_for_llm(self):
        # The candidate list is the grounded bridge for the LLM; the right SKU must
        # be present even when the spoken name is mis-heard.
        epx = {row["sku"] for row in catalog_candidates("chị hỏi máy lọc không khí EPX")}
        self.assertIn("SKU-AP-X", epx)
        doona = {row["sku"] for row in catalog_candidates(
            "anh muốn hỏi xe đẩy gấp gọn dòpac với xe Kombisu Gokan")}
        self.assertIn("SKU-MB-STR1", doona)
        self.assertIn("SKU-MB-STR2", doona)

    def test_empty_input_yields_no_candidates(self):
        self.assertEqual(catalog_candidates(""), [])
        self.assertEqual(catalog_candidates(None), [])


if __name__ == "__main__":
    unittest.main()
