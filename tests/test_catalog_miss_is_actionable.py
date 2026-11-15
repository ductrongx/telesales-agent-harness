"""A guaranteed-miss catalog query must say why, not just return nothing.

``catalog.search`` matches token-AND substrings over name, brand, category and SKU,
lowercased and without accent folding. Colour and size live on variants and are not
searched at all. So "giày sneaker urban classic trắng 38" cannot match: the catalog
stores "trang", and 38 appears in no parent SKU. The tool answered ``items: []``,
exactly as documented.

The agent then told the customer the product did not exist -- twice, for two colours
that had 5 and 9 units. It had searched correctly minutes earlier, by product name,
and resolved the colour from the ``variants`` it got back. Nothing in the empty
result distinguished "no such product" from "those words are not searchable", so
there was nothing to recover from.

The grounding guard now blocks the false claim, but blocking it leaves the agent
saying it cannot verify a product that is sitting in the catalog. This closes the
other half: when a term is one the index cannot match, the miss says so and names
the terms, so the next attempt can drop them and filter the variants instead.

The hint is additive. ``items`` and ``total`` keep their documented meaning, and the
BTC mock is not modified -- the terms are computed in this server's own envelope.
"""
import unittest

from ecommerce_callcenter_agent.mcp_servers.commerce_server import unmatchable_terms


class UnmatchableTermTests(unittest.TestCase):
    def test_a_colour_and_size_are_named_as_unsearchable(self):
        terms = unmatchable_terms("giày sneaker urban classic trắng 38")

        self.assertIn("trắng", terms)
        self.assertIn("38", terms)

    def test_the_accented_colour_is_unmatchable_although_the_catalog_has_it(self):
        """The catalog stores "trang"; there is no accent folding, so "trắng" misses."""
        self.assertIn("trắng", unmatchable_terms("urban classic trắng"))

    def test_a_query_that_can_match_names_nothing(self):
        self.assertEqual(unmatchable_terms("Urban Classic"), ())

    def test_a_query_of_only_matchable_words_names_nothing(self):
        self.assertEqual(unmatchable_terms("giày sneaker urban classic"), ())

    def test_an_empty_query_names_nothing(self):
        self.assertEqual(unmatchable_terms(""), ())
        self.assertEqual(unmatchable_terms(None), ())


class MissEnvelopeTests(unittest.TestCase):
    def _search(self, **kwargs):
        from ecommerce_callcenter_agent.mcp_servers.commerce_server import catalog_search

        target = getattr(catalog_search, "fn", catalog_search)
        return target(**kwargs)

    def test_a_guaranteed_miss_carries_the_terms_that_caused_it(self):
        result = self._search(query="giày sneaker urban classic trắng 38")

        self.assertEqual(result["items"], [])
        self.assertIn("trắng", result["unmatchable_terms"])
        self.assertTrue(result["hint"])

    def test_the_documented_fields_keep_their_meaning_on_a_miss(self):
        result = self._search(query="giày sneaker urban classic trắng 38")

        self.assertEqual(result["total"], 0)
        self.assertEqual(result["items"], [])

    def test_a_hit_is_not_annotated(self):
        result = self._search(query="Urban Classic")

        self.assertTrue(result["items"])
        self.assertNotIn("hint", result)
        self.assertNotIn("unmatchable_terms", result)

    def test_a_genuine_miss_with_searchable_words_is_not_annotated(self):
        """"No such product" must stay distinguishable from "not searchable"."""
        result = self._search(query="SKU-DOES-NOT-EXIST")

        self.assertEqual(result["items"], [])
        self.assertNotIn("unmatchable_terms", result)

    def test_the_variant_route_still_works_and_is_what_the_hint_points_at(self):
        result = self._search(query="Urban Classic")

        variants = result["items"][0]["variants"]
        white = [v for v in variants if v["color"] == "trang" and v["size"] == 38]
        self.assertEqual(len(white), 1)
        self.assertEqual(white[0]["variant_sku"], "SKU-SN-CAS-38-TRANG")


if __name__ == "__main__":
    unittest.main()
