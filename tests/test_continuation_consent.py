"""At the end of a call the agent does not act on a question the customer never answered."""
from itertools import count
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.checkout import asked_after_customer
from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.rag.schemas import SearchResult
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-10-15"


def state(*turns):
    messages = [HumanMessage(content=text) if role == "c" else AIMessage(content=text)
                for role, text in turns]
    return {"messages": messages}


class AskedAfterCustomerTests(unittest.TestCase):
    def test_a_confirmation_question_the_customer_did_not_answer(self):
        self.assertTrue(asked_after_customer(state(
            ("c", "Chị muốn đổi lên lớn hơn một size."),
            ("a", "Size 42 còn hàng. Nếu chị muốn em thực hiện đổi sang size 42, chị xác nhận giúp em nhé."))))
        self.assertTrue(asked_after_customer(state(
            ("c", "Chị lấy cái này."), ("a", "Hai máy tổng 11 triệu, anh đồng ý không?"))))

    def test_the_customer_answered(self):
        self.assertFalse(asked_after_customer(state(
            ("c", "Chị muốn đổi size."), ("a", "Chị xác nhận giúp em nhé?"),
            ("c", "Ừ đổi đi em."))))

    def test_a_statement_or_a_closing_is_not_a_question(self):
        self.assertFalse(asked_after_customer(state(
            ("c", "Đổi size giúp chị."), ("a", "Dạ em đã đổi sang size 42 rồi ạ."))))
        self.assertFalse(asked_after_customer(state(
            ("c", "Đổi size giúp chị."), ("a", "Em cảm ơn chị, cần gì chị cứ nhắn em nhé."))))

    def test_no_agent_words_yet(self):
        self.assertFalse(asked_after_customer(state(("c", "Chị lấy cái này."))))


class AskingModel:
    """Asks for confirmation, then tries to create the order anyway at the end of the call."""

    def __init__(self):
        self.phase = 0
        self.lines = []

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            source = json.loads(messages[-1]["content"])
            entities = [{"name": name, "value": value, "source_turn_id": source["turn_id"],
                         "source_text": source["text"]}
                        for name, value in (("product_name", "AirPure Pro"), ("qty", 2))]
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "place_order", "entities": entities, "uncertainties": []})}}])
        phase, self.phase = self.phase, self.phase + 1
        if phase == 0:
            message = self.call("catalog_search", {
                "query": "AirPure Pro", "category": "gia-dung/may-loc-khong-khi"})
        elif phase == 1:
            message = self.call("pricing_quote_order", {
                "lines": [{"sku": "SKU-AP-PRO", "qty": 2}], "on": "2099-01-01"})
        elif phase == 2:
            data = next(json.loads(row["content"])["data"] for row in reversed(messages)
                        if row["role"] == "tool" and "units" in json.loads(row["content"]).get("data", {}))
            self.lines = [{"sku": unit["sku"], "qty": 1, "price_vnd": unit["final_price_vnd"]}
                          for unit in data["units"]]
            message = {"role": "assistant", "content":
                       "Hai máy AirPure Pro đã có giá, anh xác nhận giúp em là mình lên đơn nhé."}
        elif phase == 3:
            message = self.call("order_create", {
                "lines": self.lines, "payment": "bank", "on": "2099-01-01",
                "customer_confirmation": "Chọn hai máy AirPure Pro"})
        elif phase == 4:
            message = {"role": "assistant", "content": "Em cảm ơn anh, khi nào anh chốt em lên đơn ngay ạ."}
        else:
            raise AssertionError(f"Unexpected model round {phase}")
        return ModelResponse(choices=[{"message": message}])

    def call(self, name, args):
        return {"role": "assistant", "tool_calls": [{"id": f"provider-{self.phase}",
                "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class ContinuationConsentTests(unittest.IsolatedAsyncioTestCase):
    @patch("ecommerce_callcenter_agent.agent.nodes.orchestrator.uuid4")
    async def test_unanswered_confirmation_question_blocks_the_final_order(self, host_ids):
        host_ids.side_effect = (
            SimpleNamespace(hex=f"ab123456789012cd{index:016x}") for index in count(1))
        customers = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(
            encoding="utf-8"))["customers"]
        customer = next(row for row in customers if row["customer_id"] == "C001")
        async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as commerce:
            runtime = AgentRuntime(
                AskingModel(), crm_client=commerce, turn_timeout=60,
                policy_search=lambda *args, **kwargs: SearchResult("no_result"))
            first = await runtime.run(AgentRequest(
                session_id="pending", turn_id="select", channel="hotline", call_date=DAY,
                identifiers={"phone": customer["phone"]},
                message="Chọn hai máy AirPure Pro, thanh toán chuyển khoản."))
            self.assertEqual(first.status, "completed", first.error)
            final = await runtime.continue_session("pending", "final", DAY)
            self.assertEqual(final.status, "completed", final.error)
            self.assertFalse(any(call["name"] == "order.create" and call.get("result", {}).get("order_id")
                                 for call in final.tool_calls))
            state_ = await runtime.session_state("pending")
            codes = [json.loads(m.content).get("error", {}).get("code")
                     for m in state_["messages"] if m.type == "tool"
                     and isinstance(json.loads(m.content).get("error"), dict)]
            self.assertIn("customer_confirmation_pending", codes)
            orders = await commerce.call_tool("order_status", {"customer_phone": customer["phone"]})
            self.assertFalse([o for o in (orders.data or {}).get("orders", [])
                              if o.get("order_id", "").startswith("OD6")])


if __name__ == "__main__":
    unittest.main()
