"""The host looks up the products the customer named, so the model can answer in one round."""
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.prefetch import (
    build_calls, prefetch_update, prefetched_this_turn, select_products,
)
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from tests.test_rewrite_policy import Recording, request

ROOT = Path(__file__).resolve().parents[1]
ON = {"SUDO_PREFETCH": "1"}


def state(text, *, entities=(), kind="question", earlier=()):
    return {"turn_id": "t1", "call_date": "2026-10-20",
            "messages": [*earlier, HumanMessage(content=text, additional_kwargs={"turn_id": "t1"})],
            "perception": {"entities": list(entities)},
            "turn": {"kind": kind}, "identity": {"status": "unresolved"},
            "orchestration": {"step_count": 0, "tool_outcomes": []}}


def context(**overrides):
    base = dict(crm_client=object(), final_continuation=False, turn_stats={})
    return SimpleNamespace(**{**base, **overrides})


def entity(name, value):
    return {"name": name, "value": value, "source_turn_id": "t1", "source_text": str(value)}


class SelectProductsTests(unittest.TestCase):
    def test_a_sku_the_perception_found(self):
        self.assertEqual(select_products(state("Giá bao nhiêu em?", entities=[entity("sku", "SKU-AP-Y")])),
                         ["SKU-AP-Y"])

    def test_a_variant_sku_becomes_its_product(self):
        found = select_products(state("Giá bao nhiêu em?", entities=[entity("sku", "SKU-SN-RUN1-42-DEN")]))
        self.assertEqual(found, ["SKU-SN-RUN1"])

    def test_a_product_name_that_resolves(self):
        found = select_products(state("Giá bao nhiêu em?", entities=[entity("product_name", "AirPure Y")]))
        self.assertIn("SKU-AP-Y", found)

    def test_a_product_named_exactly_without_perception_help(self):
        self.assertEqual(select_products(state("Bên em có xe đẩy Joie Pact không?")), ["SKU-MB-STR1"])
        self.assertEqual(select_products(state("Giá AirPure Y bao nhiêu em?")), ["SKU-AP-Y"])
        self.assertEqual(select_products(state("Giày RunLite 1 giá sao em?")), ["SKU-SN-RUN1"])

    def test_two_named_products_come_in_the_order_they_were_said(self):
        self.assertEqual(select_products(state("So AirPure Y với Xiaomi Smart 4 Lite giúp chị")),
                         ["SKU-AP-Y", "SKU-XM-4L"])

    def test_a_brand_or_a_family_alone_names_no_one_product(self):
        self.assertEqual(select_products(state("Máy AirPure bên em có loại nào?")), [])
        self.assertEqual(select_products(state("Giày RunLite thì có size nào em?")), [])

    def test_a_kind_of_product_names_nothing(self):
        text = "Chị cần máy lọc không khí cho phòng khách khoảng 25 mét vuông, ngân sách tầm 5 triệu."
        self.assertEqual(select_products(state(text)), [])

    def test_a_policy_question_names_nothing(self):
        self.assertEqual(select_products(state("Đổi trả trong bao nhiêu ngày vậy em?")), [])

    def test_an_entity_from_an_earlier_turn_is_not_this_turns(self):
        old = {"name": "sku", "value": "SKU-AP-Y", "source_turn_id": "t0"}
        self.assertEqual(select_products(state("Cảm ơn em nhé", entities=[old])), [])

    def test_at_most_three(self):
        found = select_products(state("x", entities=[entity("sku", s) for s in (
            "SKU-AP-X", "SKU-AP-Y", "SKU-AP-PRO", "SKU-AP-MINI")]))
        self.assertEqual(len(found), 3)


class BuildCallsTests(unittest.TestCase):
    def names(self, calls):
        return [(c["name"], c["args"].get("sku")) for c in calls]

    def test_a_product_is_looked_up_and_priced(self):
        calls = build_calls(state("Giá AirPure Y bao nhiêu em?"), ["SKU-AP-Y"])
        self.assertEqual(self.names(calls), [("catalog_search", "SKU-AP-Y"), ("pricing_get_quote", "SKU-AP-Y")])
        self.assertEqual(calls[1]["args"]["on"], "2026-10-20")

    def test_stock_only_when_the_customer_asks_for_it(self):
        calls = build_calls(state("AirPure Y còn hàng không em?"), ["SKU-AP-Y"])
        self.assertIn(("inventory_check", "SKU-AP-Y"), self.names(calls))

    def test_a_product_with_sizes_is_only_looked_up_not_priced(self):
        calls = build_calls(state("Giày RunLite 1 giá sao em?"), ["SKU-SN-RUN1"])
        self.assertEqual(self.names(calls), [("catalog_search", "SKU-SN-RUN1")])

    def test_what_the_call_already_has_is_not_looked_up_again(self):
        call = {"id": "c1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-Y", "on": "2026-10-20"}}
        earlier = [AIMessage(content="", tool_calls=[call]),
                   ToolMessage(content=json.dumps({"ok": True, "data": {"final_price_vnd": 1}}),
                               tool_call_id="c1")]
        calls = build_calls(state("Giá AirPure Y bao nhiêu em?", earlier=earlier), ["SKU-AP-Y"])
        self.assertEqual(self.names(calls), [("catalog_search", "SKU-AP-Y")])

    def test_ids_are_unique(self):
        calls = build_calls(state("AirPure Y còn hàng không?"), ["SKU-AP-Y", "SKU-AP-X"])
        self.assertEqual(len({c["id"] for c in calls}), len(calls))


class PrefetchUpdateTests(unittest.TestCase):
    def update(self, st, ctx=None, env=ON):
        with patch.dict(os.environ, env):
            return prefetch_update(st, ctx or context())

    def test_it_issues_the_lookups_as_a_host_message(self):
        ctx = context()
        result = self.update(state("Giá AirPure Y bao nhiêu em?"), ctx)
        message = result["messages"][0]
        self.assertTrue(message.additional_kwargs["host_prefetch"])
        self.assertEqual(result["orchestration"]["next_action"], "tools")
        self.assertEqual([c["name"] for c in message.tool_calls], ["catalog_search", "pricing_get_quote"])
        self.assertEqual(len(ctx.turn_stats["prefetch"]), 2)

    def test_it_is_off_by_default(self):
        self.assertIsNone(self.update(state("Giá AirPure Y bao nhiêu em?"), env={"SUDO_PREFETCH": "0"}))

    def test_nothing_for_an_acknowledgement_or_the_end_of_a_call(self):
        self.assertIsNone(self.update(state("Giá AirPure Y bao nhiêu em?", kind="acknowledgement")))
        self.assertIsNone(self.update(state("Giá AirPure Y bao nhiêu em?"),
                                      context(final_continuation=True)))

    def test_nothing_without_a_commerce_client(self):
        self.assertIsNone(self.update(state("Giá AirPure Y bao nhiêu em?"), context(crm_client=None)))

    def test_once_per_turn(self):
        first = self.update(state("Giá AirPure Y bao nhiêu em?"))
        again = state("Giá AirPure Y bao nhiêu em?", earlier=first["messages"])
        self.assertTrue(prefetched_this_turn(again))
        self.assertIsNone(self.update(again))


class PrefetchIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_models_first_call_already_has_the_price_and_it_answers_at_once(self):
        async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as commerce:
            model = Recording("Dạ AirPure Y em đã tra giá cho mình rồi ạ, mình muốn đặt không ạ?")
            runtime = AgentRuntime(model, crm_client=commerce, turn_timeout=60)
            with patch.dict(os.environ, ON):
                response = await runtime.run(request("Giá hôm nay của AirPure Y bao nhiêu em?"))
            self.assertEqual(response.status, "completed", response.error)
            stats = runtime.last_turn_stats[("rw", "t1")]
            self.assertEqual(stats["llm_rounds"], 1)
            self.assertEqual([item["name"] for item in stats["prefetch"]],
                             ["catalog_search", "pricing_get_quote"])
            first = model.requests[0]["messages"]
            self.assertTrue(any(m["role"] == "tool" for m in first))
            self.assertTrue(any("tra sẵn" in str(m.get("content")) for m in first if m["role"] == "system"))
            state_ = await runtime.session_state("rw")
            self.assertEqual(state_["orchestration"]["tool_rounds"], 0)
            self.assertEqual([c["name"] for c in response.tool_calls],
                             ["catalog.search", "pricing.get_quote"])


if __name__ == "__main__":
    unittest.main()
