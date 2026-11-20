"""Prefetch: read calls the host issues before the model's first pass, and nothing else."""
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent import prefetch
from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_turn_contracts import conversation

WRITES = {"order_create", "order_update", "schedule_callback", "handoff_transfer"}
SKU_ENTITY = {"name": "sku", "value": "SKU-AP-X", "source_turn_id": "t1",
              "source_text": "AirPure X", "polarity": "assert"}


def state(text="Còn AirPure X giá sao em?", *, stage="S3", entities=(), cart=(), prefetched=False):
    base = conversation(("c", text))
    base.update(call_date="2026-10-15", stage=stage, cart=list(cart), working_slots={},
                perception={"entities": list(entities)}, call_brief={"is_returning": False})
    base["orchestration"] = {**base["orchestration"], "prefetched": prefetched,
                             "tool_outcomes": []}
    return base


def on(flag="1"):
    return patch.dict("os.environ", {prefetch.PREFETCH_ENV: flag})


class PlanTests(unittest.TestCase):
    def test_a_price_question_about_a_named_product_reads_price_and_stock(self):
        with on():
            plan = prefetch_plan(state(entities=[SKU_ENTITY]))
        self.assertEqual([c["name"] for c in plan], ["pricing_get_quote", "inventory_check"])
        self.assertTrue(all(c["args"] == {"sku": "SKU-AP-X", "on": "2026-10-15"} for c in plan))
        self.assertEqual(len({c["id"] for c in plan}), 2)

    def test_off_by_default(self):
        with patch.dict("os.environ", {}):
            os.environ.pop(prefetch.PREFETCH_ENV, None)
            self.assertEqual(prefetch_plan(state(entities=[SKU_ENTITY])), [])
        with on("0"):
            self.assertEqual(prefetch_plan(state(entities=[SKU_ENTITY])), [])

    def test_only_once_per_turn(self):
        with on():
            self.assertEqual(prefetch_plan(state(entities=[SKU_ENTITY], prefetched=True)), [])

    def test_never_a_write_tool_whatever_the_stage_or_words(self):
        words = ("Chốt đơn cho chị nhé", "Gọi lại cho chị lúc tám giờ", "Chuyển nhân viên giúp em",
                 "Đổi size đơn hôm trước", "Còn hàng không em, giá bao nhiêu")
        with on():
            for stage in ("S1", "S2", "S3", "S4", "S5", "S6", "H1"):
                for text in words:
                    plan = prefetch_plan(state(text, stage=stage, entities=[SKU_ENTITY],
                                               cart=[{"sku": "SKU-AP-X", "qty": 1}]))
                    self.assertFalse({c["name"] for c in plan} & WRITES, (stage, text))

    def test_no_product_known_means_no_price_lookup(self):
        with on():
            self.assertEqual(prefetch_plan(state("Giá bao nhiêu vậy em?")), [])

    def test_in_s5_the_whole_cart_is_quoted_and_each_item_checked(self):
        cart = [{"sku": "SKU-AP-X", "qty": 2}, {"sku": "SKU-AP-Y", "qty": 1}]
        with on():
            plan = prefetch_plan(state("Ok em lên đơn nhé", stage="S5", cart=cart))
        self.assertEqual([c["name"] for c in plan],
                         ["pricing_quote_order", "inventory_check", "inventory_check"])
        self.assertEqual(plan[0]["args"]["lines"],
                         [{"sku": "SKU-AP-X", "qty": 2}, {"sku": "SKU-AP-Y", "qty": 1}])
        self.assertNotIn("customer_phone", json.dumps(plan))

    def test_the_cart_quote_is_capped_at_three_products(self):
        cart = [{"sku": f"SKU-{i}", "qty": 1} for i in range(5)]
        with on():
            plan = prefetch_plan(state("Ok em lên đơn nhé", stage="S5", cart=cart))
        self.assertEqual(len(plan[0]["args"]["lines"]), 3)
        self.assertEqual(len(plan), 4)

    def test_in_s3_a_known_product_is_read_even_without_a_price_question(self):
        with on():
            plan = prefetch_plan(state("Chạy có ồn không em", stage="S3",
                                       entities=[SKU_ENTITY]))
        self.assertEqual([c["name"] for c in plan], ["pricing_get_quote", "inventory_check"])

    def test_a_stage_with_nothing_to_read_reads_nothing(self):
        with on():
            self.assertEqual(prefetch_plan(state("Chạy có ồn không em", stage="S2",
                                                 entities=[SKU_ENTITY])), [])


class Model:
    def __init__(self, entities=()):
        self.entities, self.answers = list(entities), 0

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "x", "entities": self.entities, "uncertainties": [],
                "draft_rejections": []})}}])
        self.answers += 1
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": "Dạ em đã kiểm tra rồi ạ."}}])


class Commerce:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        def spec(mcp, business, props):
            return SimpleNamespace(
                mcp_name=mcp, business_name=business, description=business,
                input_schema={"type": "object", "properties": props, "additionalProperties": False})
        return [spec("pricing_get_quote", "pricing.get_quote",
                     {"sku": {"type": "string"}, "on": {"type": "string"}}),
                spec("inventory_check", "inventory.check",
                     {"sku": {"type": "string"}, "on": {"type": "string"}})]

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append(name)
        data = ({"sku": arguments["sku"], "final_price_vnd": 4890000, "applied_promos": []}
                if name == "pricing_get_quote" else {"sku": arguments["sku"], "on_hand": 5})
        return SimpleNamespace(ok=True, error=None, data=data, as_tool_call=lambda: {
            "name": name.replace("_", ".", 1), "args": dict(arguments), "result": data})


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def run_turn(self, flag):
        model, commerce = Model([SKU_ENTITY]), Commerce()
        with patch.dict("os.environ", {prefetch.PREFETCH_ENV: flag}):
            runtime = AgentRuntime(model, crm_client=commerce, turn_timeout=60)
            response = await runtime.run(AgentRequest(
                session_id="pf", turn_id="t1", message="Còn AirPure X giá sao em?",
                channel="hotline", call_date="2026-10-15", identifiers={}))
            state_ = await runtime.session_state("pf")
        return model, commerce, response, state_

    async def test_a_price_turn_is_answered_in_one_model_call_with_the_tools_traced(self):
        model, commerce, response, state_ = await self.run_turn("1")
        self.assertEqual(response.status, "completed")
        self.assertEqual(model.answers, 1)
        self.assertEqual({c["name"] for c in response.tool_calls},
                         {"pricing.get_quote", "inventory.check"})
        self.assertEqual(state_["orchestration"]["tool_rounds"], 0)     # not the model's rounds
        self.assertEqual(sorted(commerce.calls), ["inventory_check", "pricing_get_quote"])

    async def test_without_the_flag_the_model_would_have_to_ask_for_them(self):
        model, commerce, response, _ = await self.run_turn("0")
        self.assertEqual(commerce.calls, [])
        self.assertEqual(response.tool_calls, [])


if __name__ == "__main__":
    unittest.main()
