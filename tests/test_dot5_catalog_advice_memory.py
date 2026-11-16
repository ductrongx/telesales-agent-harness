"""A product advised from a catalog lookup is remembered, without a pricing quote.

Before: memory kept a product only when a pricing-tool price was read out, so a call that
advised a machine at its catalog list price left the next call nothing to resume on.
Parameterised over catalogue products, not over any scenario.
"""
import random
import unittest
from datetime import date

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.memory import catalog_advice_candidates
from ecommerce_callcenter_agent.memory.sources import TurnSource

RESOLVER = default_resolver()
PRODUCTS = [p for sku, p in RESOLVER.products.items()
            if not (p.get("attributes") or {}).get("discontinued")
            and not (p.get("attributes") or {}).get("bundle_of")]


def source():
    return TurnSource(business_session_ref="s", source_turn_ref="t1", call_date=date(2026, 10, 15))


def state(reply, items, customer="Em tư vấn giúp mình với", quotes=()):
    calls = [{"name": "catalog.search", "args": {"query": "x"},
              "result": {"items": items}}]
    calls += [{"name": "pricing.get_quote", "args": {"sku": q["sku"]}, "result": q}
              for q in quotes]
    return {"turn_id": "t1", "final_response": reply, "tool_calls": calls,
            "messages": [HumanMessage(content=customer, additional_kwargs={"turn_id": "t1"})]}


class CatalogAdviceMemoryTests(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(2026)

    def test_the_one_product_named_from_the_lookup_is_remembered(self):
        for product in self.rng.sample(PRODUCTS, 8):
            other = self.rng.choice([p for p in PRODUCTS if p["sku"] != product["sku"]])
            reply = f"Dạ em gợi ý {product['name']} cho mình ạ."
            with self.subTest(sku=product["sku"]):
                found = catalog_advice_candidates(state(reply, [product, other]), source())
                self.assertEqual([c.value for c in found], [product["sku"]])
                self.assertEqual(found[0].canonical_key, "need.product_interest")

    def test_two_products_named_is_not_a_choice(self):
        a, b = self.rng.sample(PRODUCTS, 2)
        reply = f"Dạ có {a['name']} và {b['name']} ạ."
        self.assertEqual(catalog_advice_candidates(state(reply, [a, b]), source()), [])

    def test_a_product_the_lookup_did_not_return_is_not_remembered(self):
        a, b = self.rng.sample(PRODUCTS, 2)
        self.assertEqual(catalog_advice_candidates(
            state(f"Dạ {b['name']} ạ.", [a]), source()), [])

    def test_a_read_out_quote_takes_precedence(self):
        a = self.rng.choice(PRODUCTS)
        quote = {"sku": a["sku"], "final_price_vnd": 1234000, "applied_promos": []}
        reply = f"Dạ {a['name']} giá hôm nay 1.234.000đ ạ."
        self.assertEqual(catalog_advice_candidates(
            state(reply, [a], quotes=[quote]), source()), [])


if __name__ == "__main__":
    unittest.main()
