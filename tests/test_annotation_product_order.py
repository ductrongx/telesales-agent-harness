"""Product identity and contextual carry-over matching in facts_used."""
import unittest

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.evaluation.annotation import _value_matches


class ProductAndOrderFactTests(unittest.TestCase):
    def setUp(self):
        self.resolver = default_resolver()
        self.product_sku = next(
            sku for sku in self.resolver.products
            if any(v.get("size") and v.get("color") for v in self.resolver.variants(sku)))
        self.product = self.resolver.product(self.product_sku)
        self.name = self.product["name"].split(" — ")[0].split(" - ")[0]

    def test_named_product_matches_its_catalog_sku(self):
        self.assertTrue(_value_matches(self.product_sku, f"Em tư vấn {self.name} ạ.",
                                       "product_advised"))

    def test_another_product_does_not_match_even_when_same_brand(self):
        candidates = [p for sku, p in self.resolver.products.items()
                      if sku != self.product_sku and p.get("brand") == self.product.get("brand")]
        if not candidates:
            self.skipTest("catalog has no second product of the selected brand")
        other_name = candidates[0]["name"].split(" — ")[0].split(" - ")[0]
        self.assertFalse(_value_matches(self.product_sku, f"Em tư vấn {other_name} ạ.",
                                        "product_advised"))

    def test_variant_requires_its_actual_size_and_color(self):
        variant = next(v for v in self.resolver.variants(self.product_sku)
                       if v.get("size") and v.get("color"))
        sku = variant["variant_sku"]
        size, color = str(variant["size"]), str(variant["color"])
        named = f"Em chọn {self.name}, size {size}, màu {'đen' if color == 'den' else color}."
        self.assertTrue(_value_matches(sku, named, "variant_sku"))
        wrong_size = str(int(size) + 1) if size.isdigit() else "M"
        self.assertFalse(_value_matches(sku, f"Em chọn {self.name}, size {wrong_size}, màu đen.",
                                        "variant_sku"))
        wrong_color = "trắng" if color == "den" else "đen"
        self.assertFalse(_value_matches(sku, f"Em chọn {self.name}, size {size}, màu {wrong_color}.",
                                        "variant_sku"))

    def test_order_number_requires_context_and_matches_dotted_digits_exactly(self):
        self.assertTrue(_value_matches("OD1234567", "Em kiểm tra đơn 1234567 giúp chị.", "order_id"))
        self.assertTrue(_value_matches("OD1234567", "Em kiểm tra đơn 1.234.567 giúp chị.", "order_id"))
        self.assertFalse(_value_matches("OD1234567", "Giá là 1.234.567 đồng.", "order_id"))
        self.assertFalse(_value_matches("OD1234567", "Em kiểm tra đơn 91234567 giúp chị.", "order_id"))

    def test_numeric_string_size_is_contextual_and_spoken_words_are_canonicalized(self):
        for value in (42, "42"):
            self.assertTrue(_value_matches(value, "Mẫu này size bốn mươi hai vừa chân.", "size"))
            self.assertFalse(_value_matches(value, "Mẫu này có giá 43 đồng.", "size"))
            self.assertFalse(_value_matches(value, "Mẫu này có bảo hành bốn mươi hai tháng.", "size"))
