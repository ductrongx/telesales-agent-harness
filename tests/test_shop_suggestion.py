"""advisor.suggestion: what the shop's own catalog check says fits the customer's stated needs.

The host compares the products looked up in this call with the needs the customer gave (room
size, a small child, a budget) on the catalog's own attributes, and hands the model the result
as data. Items here are built for the tests, not taken from any scenario.
"""
import unittest

from tests.test_advisor_and_ask_guard import state_with

from ecommerce_callcenter_agent.agent.advisor import BUDGET_TOLERANCE, suggestion


def product(sku, name, price, area, lock):
    return {"sku": sku, "name": name, "list_price_vnd": price, "variants": [],
            "attributes": {"room_area_m2": area, "child_safe_lock": lock}}


SMALL = product("T-SMALL", "Máy nhỏ", 2_000_000, 15, False)
MID = product("T-MID", "Máy vừa", 4_000_000, 30, False)
SAFE = product("T-SAFE", "Máy có khoá", 5_200_000, 30, True)
BIG = product("T-BIG", "Máy lớn", 8_000_000, 50, True)
ITEMS = [SMALL, MID, SAFE, BIG]


class SuggestionTests(unittest.TestCase):
    def test_the_product_that_meets_every_stated_need_is_the_suggestion(self):
        result = suggestion(state_with({"room_area_m2": 25, "has_children": True}, items=ITEMS))
        self.assertEqual(result["best"]["sku"], "T-SAFE")
        self.assertEqual(set(result["best"]["matched_needs"]), {"room_area_m2", "child_safe_lock"})
        self.assertNotIn("over_budget_vnd", result)

    def test_products_that_miss_a_need_are_listed_with_what_they_miss(self):
        result = suggestion(state_with({"room_area_m2": 25, "has_children": True}, items=ITEMS))
        missed = {entry["name"]: entry["unmet_needs"] for entry in result["not_fitting"]}
        self.assertIn("Máy vừa", missed)
        self.assertTrue(any("child_safe_lock" in need for need in missed["Máy vừa"]))
        self.assertTrue(any("room_area_m2" in need for need in missed["Máy nhỏ"]))
        self.assertNotIn("Máy có khoá", missed)

    def test_a_budget_the_best_fit_exceeds_is_said_not_hidden(self):
        budget = 4_500_000
        result = suggestion(state_with({"room_area_m2": 25, "has_children": True,
                                        "budget_vnd": budget}, items=ITEMS))
        self.assertEqual(result["best"]["sku"], "T-SAFE")
        self.assertEqual(result["over_budget_vnd"], SAFE["list_price_vnd"] - budget)

    def test_a_product_a_little_over_budget_still_counts_as_within_tolerance(self):
        budget = int(SAFE["list_price_vnd"] / BUDGET_TOLERANCE) + 1
        result = suggestion(state_with({"room_area_m2": 25, "has_children": True,
                                        "budget_vnd": budget}, items=ITEMS))
        self.assertEqual(result["best"]["sku"], "T-SAFE")
        self.assertNotIn("over_budget_vnd", result)

    def test_when_nothing_fits_there_is_no_best_and_the_gaps_are_listed(self):
        result = suggestion(state_with({"room_area_m2": 80}, items=ITEMS))
        self.assertIsNone(result["best"])
        self.assertEqual(len(result["not_fitting"]), len(ITEMS))

    def test_equally_good_products_are_both_offered(self):
        twin = product("T-TWIN", "Máy song sinh", SAFE["list_price_vnd"], 30, True)
        result = suggestion(state_with({"room_area_m2": 25, "has_children": True}, items=[SAFE, twin]))
        self.assertIsNone(result["best"])
        self.assertEqual(set(result["ties"]), {"Máy có khoá", "Máy song sinh"})

    def test_no_stated_need_or_no_looked_up_product_means_no_suggestion(self):
        self.assertIsNone(suggestion(state_with({}, items=ITEMS)))
        self.assertIsNone(suggestion(state_with({"room_area_m2": 25}, items=[])))

    def test_needs_the_catalog_cannot_test_give_no_suggestion(self):
        bare = {"sku": "T-BARE", "name": "Sản phẩm trơn", "list_price_vnd": 1_000_000,
                "variants": [], "attributes": {}}
        self.assertIsNone(suggestion(state_with({"room_area_m2": 25}, items=[bare])))


if __name__ == "__main__":
    unittest.main()
