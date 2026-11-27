"""The host quotes the variant the customer described, not the parent product.

A size can carry a surcharge and be left out of a promotion, so the parent's discounted
price is not that customer's price (public C024, 2026-11-22: a size-43 customer was quoted
the parent's RUN-10 price after being told RUN-10 excludes size 43).
"""
import unittest

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.prefetch import _priced_sku, _read_pair

RESOLVER = default_resolver()
PARENT = next(sku for sku, product in RESOLVER.products.items()
              if len({v.get("price_delta_vnd", 0) for v in product.get("variants") or []}) > 1)
VARIANTS = RESOLVER.variants(PARENT)
SURCHARGED = next(v for v in VARIANTS if v.get("price_delta_vnd"))


def state(**said) -> dict:
    return {"turn_id": "t1", "working_slots": {}, "perception": {"entities": [
        {"name": name, "value": value, "source_turn_id": "t1", "source_text": str(value)}
        for name, value in said.items()]}}


class VariantQuoteTests(unittest.TestCase):
    def test_a_stated_size_prices_that_size(self):
        priced = _priced_sku(state(size=SURCHARGED["size"]), PARENT)
        self.assertEqual(RESOLVER.variant(priced)["size"], SURCHARGED["size"])

    def test_nothing_stated_keeps_the_parent(self):
        self.assertEqual(_priced_sku(state(), PARENT), PARENT)

    def test_stock_waits_for_the_full_choice(self):
        calls = _read_pair(PARENT, "2026-10-22", state(size=SURCHARGED["size"]))
        quote, stock = calls
        self.assertNotEqual(quote["args"]["sku"], PARENT)
        if len([v for v in VARIANTS if v["size"] == SURCHARGED["size"]]) > 1:
            self.assertEqual(stock["args"]["sku"], PARENT)

    def test_size_and_colour_pick_the_exact_variant_for_both(self):
        calls = _read_pair(PARENT, "2026-10-22",
                           state(size=SURCHARGED["size"], color=SURCHARGED["color"]))
        self.assertEqual({c["args"]["sku"] for c in calls}, {SURCHARGED["variant_sku"]})

    def test_colour_next_to_size_overrides_an_earlier_variant(self):
        from ecommerce_callcenter_agent.perception.fallback import fallback_entities

        for terms in ("size 40 xám", "size 40 màu xám"):
            with self.subTest(terms=terms):
                entities = fallback_entities(f"Lên đơn Urban Classic {terms} nhé.", "t1", "2026-10-22")
                current = {"turn_id": "t1", "perception": {"entities": [e.model_dump() for e in entities]}}
                self.assertEqual(_priced_sku(current, "SKU-SN-CAS-40-TRANG"), "SKU-SN-CAS-40-XAM")


if __name__ == "__main__":
    unittest.main()
