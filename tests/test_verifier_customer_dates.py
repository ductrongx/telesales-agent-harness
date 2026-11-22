"""A deadline worked out from the customer's own dates is sourced, not invented.

"Nhận ngày 12/10, đổi trong 7 ngày" -> "hạn đổi tới 19/10, anh đã quá hạn": the receipt date
is the customer's, the window is the policy's. The verifier used to accept only dates sent
to policy_search, so this answer was dropped whole and replaced by a stock "em kiểm tra
lại" line (public C020, C038 in the 2026-11-22 run).
"""
import unittest

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.verifier import _unit_key, question_dates


def state(said: str, canonical: str) -> dict:
    return {"call_date": "2026-10-21", "messages": [
        HumanMessage(content=said, additional_kwargs={"turn_id": "t1", "canonical": canonical})]}


class CustomerDateTests(unittest.TestCase):
    sources = {_unit_key("ngày"): {7}}

    def test_the_customer_receipt_date_anchors_the_policy_deadline(self):
        dates = question_dates(state("nhận ngày mười hai tháng mười, đổi được không em",
                                     "nhận 2026-10-12, đổi được không em"), self.sources)
        self.assertIn(1210, dates)          # the date the customer said
        self.assertIn(1910, dates)          # 12/10 + 7 ngày

    def test_a_hypothetical_the_customer_poses_is_sourced_too(self):
        dates = question_dates(state("ví dụ nhận ngày ba tháng mười, tới ngày mười tám",
                                     "ví dụ nhận 2026-10-03, tới 2026-10-18"), self.sources)
        self.assertTrue({310, 1010, 1810} <= dates)

    def test_a_date_nobody_said_is_still_unsourced(self):
        dates = question_dates(state("nhận ngày mười hai tháng mười", "nhận 2026-10-12"),
                               self.sources)
        self.assertNotIn(2510, dates)


class CatalogWarrantyTests(unittest.TestCase):
    """The catalog's warranty for a SKU wins over the brand-wide policy figure."""

    def state(self):
        import json
        from langchain_core.messages import AIMessage, ToolMessage
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

        product = default_resolver().product("SKU-XM-4L")
        item = {"sku": "SKU-XM-4L", "name": product["name"],
                "attributes": {"warranty_months": 24}}
        return {"turn_id": "t6", "orchestration": {"tool_outcomes": []}, "cart": [],
                "perception": {"entities": []}, "working_slots": {}, "call_brief": {},
                "messages": [
                    HumanMessage(content="Bảo hành bao lâu em?", additional_kwargs={"turn_id": "t6"}),
                    AIMessage(content="", tool_calls=[{"name": "catalog_search", "id": "c",
                                                       "args": {"sku": "SKU-XM-4L"}}],
                              additional_kwargs={"turn_id": "t6"}),
                    ToolMessage(content=json.dumps({"ok": True, "data": {"items": [item]}}),
                                tool_call_id="c")]}

    def test_a_brand_figure_contradicting_the_catalog_is_caught(self):
        from ecommerce_callcenter_agent.agent.verifier import catalog_conflicts, retry_feedback

        found = catalog_conflicts("Dạ máy Xiaomi Smart 4 Lite bảo hành 12 tháng ạ.", self.state())
        self.assertEqual([c.value for c in found], [12])
        self.assertIn("catalog", retry_feedback(found))

    def test_the_catalog_figure_passes(self):
        from ecommerce_callcenter_agent.agent.verifier import catalog_conflicts

        self.assertEqual(catalog_conflicts("Máy Xiaomi Smart 4 Lite bảo hành 24 tháng ạ.",
                                           self.state()), [])


class ShopArithmeticTests(unittest.TestCase):
    """A sum or difference of the shop's own figures is sourced; a new figure is not."""

    def state(self):
        import json
        from langchain_core.messages import AIMessage, ToolMessage

        quote = {"ok": True, "data": {"sku": "SKU-AP-X", "final_price_vnd": 4890000,
                                      "surcharge_vnd": 50000}}
        return {"messages": [
            AIMessage(content="", tool_calls=[{"name": "pricing_get_quote", "id": "q",
                                               "args": {"sku": "SKU-AP-X"}}]),
            ToolMessage(content=json.dumps(quote), tool_call_id="q")],
            "call_brief": {"products_advised": [{"sku": "SKU-AP-X", "price_quoted_vnd": 4390000}],
                           "profile_facts": {"budget_vnd": {"value": 5500000}}}}

    def test_the_change_since_the_last_quote_and_a_surcharged_price_are_sourced(self):
        from ecommerce_callcenter_agent.agent.verifier import source_values

        money = source_values(self.state())["money"]
        self.assertIn(500000, money)       # 4.890.000 - 4.390.000
        self.assertIn(4940000, money)      # 4.890.000 + 50.000

    def test_the_customers_own_budget_is_still_not_a_source(self):
        from ecommerce_callcenter_agent.agent.verifier import source_values

        self.assertNotIn(5500000, source_values(self.state())["money"])


if __name__ == "__main__":
    unittest.main()
