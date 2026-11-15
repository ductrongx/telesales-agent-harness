"""Only a sku-only probe can prove a sku is not carried, and that is not out of stock.

Two holes, both found by re-running EXT-SUPERSEDE-01 after the first catalog fix.

**A sku probe with other filters proves nothing.** The agent called
``catalog.search(sku="SKU-SN-CAS-38-XAM", query=..., category="giay")`` and got nothing
back. The sku is real, with nine units in stock; what emptied the result was
``category``, since filters are conjunctive and "giay" is not a prefix of
"thoi-trang/giay". The previous rule accepted any empty search carrying a ``sku``
argument as proof of absence, so it would have certified a product that exists. Only a
probe with nothing else narrowing it can prove a sku is unknown.

**A mismatched category is a guaranteed miss with no explanation.** The agent used
"sneaker" and "giay"; neither is a prefix of any category in the catalog, so the search
could not have matched whatever else it asked for. That is the same situation as an
unsearchable colour and deserves the same answer: say so, and name what to use instead,
rather than leaving an empty result to be read as "no such product".

And the separation the review insisted on: not finding a sku in the catalog is not the
same claim as having none in stock. Stock needs inventory evidence, whatever the
catalog said.
"""
import unittest

from ecommerce_callcenter_agent.guardrails.output import grounded_output

REFUSAL = "chưa"
XAM = "SKU-SN-CAS-38-XAM"


def state(*traces):
    return {"tool_calls": list(traces)}


def search(items=(), **args):
    return {"name": "catalog.search", "args": dict(args),
            "result": {"items": list(items), "total": len(items)}}


def inventory(sku, qty=None, error=None):
    result = {"sku": sku, "error": error} if error else {
        "sku": sku, "in_stock": bool(qty), "qty": qty}
    return {"name": "inventory.check", "args": {"sku": sku}, "result": result}


NOT_CARRIED = "Mẫu này không có trong danh mục sản phẩm ạ."
NO_STOCK = "Màu xám size 38 hiện hết hàng ạ."


class CleanProbeTests(unittest.TestCase):
    def test_a_sku_probe_narrowed_by_a_category_proves_nothing(self):
        """The regression: this used to count as proof the sku did not exist."""
        grounded = grounded_output(
            NOT_CARRIED, state(search(sku=XAM, category="giay")))

        self.assertNotEqual(grounded, NOT_CARRIED)
        self.assertIn(REFUSAL, grounded)

    def test_a_sku_probe_narrowed_by_a_query_proves_nothing(self):
        grounded = grounded_output(
            NOT_CARRIED, state(search(sku=XAM, query="urban classic")))

        self.assertIn(REFUSAL, grounded)

    def test_a_sku_probe_narrowed_by_a_price_proves_nothing(self):
        grounded = grounded_output(
            NOT_CARRIED, state(search(sku=XAM, max_price_vnd=100000)))

        self.assertIn(REFUSAL, grounded)

    def test_a_sku_only_probe_does_prove_absence(self):
        self.assertEqual(
            grounded_output(NOT_CARRIED, state(search(sku="SKU-NOPE"))), NOT_CARRIED)

    def test_an_unknown_sku_from_inventory_still_proves_absence(self):
        self.assertEqual(
            grounded_output(NOT_CARRIED, state(inventory("SKU-NOPE", error="unknown_sku"))),
            NOT_CARRIED)


class CatalogIsNotStockTests(unittest.TestCase):
    """Not carried and out of stock are different claims with different evidence."""

    def test_a_clean_sku_miss_does_not_ground_an_out_of_stock_claim(self):
        grounded = grounded_output(NO_STOCK, state(search(sku="SKU-NOPE")))

        self.assertIn(REFUSAL, grounded)

    def test_an_inventory_check_grounds_the_out_of_stock_claim(self):
        self.assertEqual(grounded_output(NO_STOCK, state(inventory(XAM, qty=0))), NO_STOCK)


class CategoryGuidanceTests(unittest.TestCase):
    def _search(self, **kwargs):
        from ecommerce_callcenter_agent.mcp_servers.commerce_server import catalog_search

        target = getattr(catalog_search, "fn", catalog_search)
        return target(**kwargs)

    def test_a_category_that_matches_nothing_is_named(self):
        result = self._search(query="Urban Classic", category="giay")

        self.assertEqual(result["items"], [])
        self.assertEqual(result["unmatched_category"], "giay")
        self.assertEqual(result["miss_reason"], "category_not_a_prefix")

    def test_the_guidance_offers_a_category_that_would_work(self):
        result = self._search(query="Urban Classic", category="sneaker")

        self.assertIn("thoi-trang", " ".join(result["category_suggestions"]))

    def test_a_real_category_prefix_is_not_annotated(self):
        result = self._search(category="thoi-trang")

        self.assertTrue(result["items"])
        self.assertNotIn("unmatched_category", result)

    def test_a_sku_hidden_by_a_bad_category_is_explained(self):
        """The exact call from the failed run."""
        result = self._search(sku=XAM, category="giay")

        self.assertEqual(result["items"], [])
        self.assertEqual(result["unmatched_category"], "giay")

    def test_a_genuine_miss_with_a_valid_category_is_not_annotated(self):
        result = self._search(sku="SKU-NOPE", category="thoi-trang")

        self.assertEqual(result["items"], [])
        self.assertNotIn("unmatched_category", result)


if __name__ == "__main__":
    unittest.main()
