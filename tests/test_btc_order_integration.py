"""Order-level pricing and final agent continuation across the real commerce boundary."""
from itertools import count
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import HumanMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.rag.schemas import SearchResult
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, TrustedContext

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-10-15"


class OrderConversation:
    """Choose actions deterministically; prices and order IDs come only from real tools."""

    def __init__(self):
        self.phase = 0
        self.perceptions = 0
        self.lines = []
        self.total = None

    async def acompletion(self, *, messages, **kwargs):
        schema = ((kwargs.get("response_format") or {}).get("json_schema") or {}).get("name")
        if schema == "advice":
            # The after-reply reading of which product was advised: none here.
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "recommended_sku": None, "alternative_skus": [], "customer_chose_sku": None})}}])
        if kwargs.get("response_format"):
            source = json.loads(messages[-1]["content"])
            entities = []
            if self.perceptions == 0:
                entities = [
                    {"name": name, "value": value, "source_turn_id": source["turn_id"],
                     "source_text": source["text"]}
                    for name, value in (("product_name", "AirPure Pro"), ("qty", 2))
                ]
            self.perceptions += 1
            message = {"role": "assistant", "content": json.dumps({
                "intent": "place_order", "entities": entities, "uncertainties": []})}
        else:
            phase = self.phase
            self.phase += 1
            if phase == 0:
                message = self.call("catalog_search", {
                    "query": "AirPure Pro", "category": "gia-dung/may-loc-khong-khi"})
            elif phase == 1:
                message = self.call("pricing_quote_order", {
                    "lines": [{"sku": "SKU-AP-PRO", "qty": 2}], "on": "2099-01-01"})
            elif phase == 2:
                data = next(json.loads(row["content"])["data"] for row in reversed(messages)
                            if row["role"] == "tool" and "units" in json.loads(row["content"]).get("data", {}))
                self.lines = [{"sku": unit["sku"], "qty": 1,
                               "price_vnd": unit["final_price_vnd"]} for unit in data["units"]]
                self.total = data["total_vnd"]
                message = {"role": "assistant", "content":
                           f"Hai máy AirPure Pro tổng {self.total} đồng, anh đồng ý không?"}
            elif phase == 3:
                message = {"role": "assistant", "content": "Tôi sẽ đọc lại và hoàn tất đơn đã xác nhận."}
            elif phase in (4, 6):
                message = self.call("order_create", {
                    "lines": self.lines, "payment": "bank", "on": "2099-01-01"})
            elif phase == 5:
                message = {"role": "assistant", "content":
                           f"Đã tạo đơn hai máy AirPure Pro, tổng {self.total} đồng."}
            elif phase == 7:
                message = {"role": "assistant", "content": "Đơn đã tạo, không tạo lại."}
            else:
                raise AssertionError(f"Unexpected model round {phase}")
        return ModelResponse(choices=[{"message": message}])

    def call(self, name, args):
        return {"role": "assistant", "tool_calls": [{"id": f"provider-{self.phase}",
                "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class BTCOrderIntegrationTests(unittest.IsolatedAsyncioTestCase):
    @patch("ecommerce_callcenter_agent.agent.nodes.agent.uuid4")
    async def test_final_turn_creates_one_order_with_distinct_same_sku_unit_prices(self, host_ids):
        host_ids.side_effect = (
            SimpleNamespace(hex=f"ab123456789012cd{index:016x}") for index in count(1)
        )
        customers = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(
            encoding="utf-8"))["customers"]
        customer = next(row for row in customers if row["customer_id"] == "C001")
        model = OrderConversation()
        async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as commerce:
            runtime = AgentRuntime(
                model, crm_client=commerce, turn_timeout=60,
                policy_search=lambda *args, **kwargs: SearchResult("no_result"))
            first = await runtime.run(AgentRequest(
                session_id="multi-order", turn_id="select", channel="hotline", call_date=DAY,
                identifiers={"phone": customer["phone"]},
                message="Chọn hai máy AirPure Pro, thanh toán chuyển khoản."))
            self.assertEqual(first.status, "completed", first.error)
            self.assertEqual([line["price_vnd"] for line in model.lines], [7690000, 3995000])
            consent = await runtime.run(AgentRequest(
                session_id="multi-order", turn_id="consent", channel="hotline", call_date=DAY,
                identifiers={},
                # C001 has no earlier order, so the address has to be said for the order.
                message="Đồng ý, lên đơn chuyển khoản. Giao về 12 Lê Duẩn, Quận 1, TP.HCM nhé."))
            self.assertEqual(consent.status, "completed", consent.error)
            created = await runtime.continue_session("multi-order", "final", DAY)
            self.assertEqual(created.status, "completed", created.error)
            creations = [call for call in created.tool_calls if call["name"] == "order.create"]
            state = await runtime.session_state("multi-order")
            errors = [json.loads(message.content).get("error") for message in state["messages"]
                      if message.type == "tool" and json.loads(message.content).get("error")]
            self.assertEqual(len(creations), 1, errors)
            creation = creations[0]
            self.assertEqual(creation["args"]["on"], DAY)
            self.assertEqual(creation["result"]["total_vnd"], 11685000)
            order_id = creation["result"]["order_id"]
            replay = await runtime.continue_session("multi-order", "final", DAY)
            self.assertEqual(replay, created)
            duplicate = await runtime.continue_session("multi-order", "final-again", DAY)
            self.assertEqual(duplicate.status, "completed", duplicate.error)
            self.assertFalse(any(call["name"] == "order.create" for call in duplicate.tool_calls))
            stored = await commerce.call_tool("order_status", {"order_id": order_id})
            self.assertEqual(len(stored.data["orders"]), 1)
            self.assertEqual([line["price_vnd"] for line in stored.data["orders"][0]["lines"]],
                             [7690000, 3995000])
            all_orders = await commerce.call_tool(
                "order_status", {"customer_phone": customer["phone"]},
                trusted_context=TrustedContext("isolated customer order verification"))
            self.assertEqual({row["order_id"] for row in all_orders.data["orders"]}, {order_id})
            state = await runtime.session_state("multi-order")
            self.assertEqual([message.content for message in state["messages"]
                              if isinstance(message, HumanMessage)], [
                "Chọn hai máy AirPure Pro, thanh toán chuyển khoản.",
                "Đồng ý, lên đơn chuyển khoản. Giao về 12 Lê Duẩn, Quận 1, TP.HCM nhé."])
            self.assertEqual(model.perceptions, 2)

    def test_named_replacement_invalidates_old_price_before_new_quote_returns(self):
        from ecommerce_callcenter_agent.agent.working import observe_slots

        text = "Chọn AirPure Mini thay cho Pro."
        cart = [{"line_id": "line-SKU-AP-PRO", "sku": "SKU-AP-PRO", "qty": 2}]
        update = observe_slots({
            "turn_id": "replacement", "cart": cart,
            "messages": [HumanMessage(content=text,
                                     additional_kwargs={"turn_id": "replacement"})],
            "perception": {"entities": [{
                "name": "product_name", "value": "AirPure Mini",
                "source_turn_id": "replacement", "source_text": text}]},
            "quote_snapshot": {"product_names": ["airpure pro"], "cart_snapshot": cart},
        })
        self.assertIn("quote_snapshot", update)
        self.assertIsNone(update["quote_snapshot"])

    def test_final_order_consent_rejects_negation_and_understands_money_readback(self):
        """Ported to the event-based CheckoutState: same refusals, same approvals."""
        import json

        from langchain_core.messages import AIMessage, ToolMessage
        from ecommerce_callcenter_agent.agent.checkout import checkout_view
        from ecommerce_callcenter_agent.agent.turn_kind import consents_to_order

        readback_text = "Tổng đơn 4,89 triệu đồng, anh đồng ý không?"
        for text in ("Không lên đơn.", "Không đồng ý lên đơn.", "Đừng lên đơn.",
                     "Chưa đặt hàng.", "Không, lên đơn sau.", "Do not place the order."):
            with self.subTest(refusal=text):
                self.assertFalse(consents_to_order(text, readback_text))
        for text in ("Đồng ý.", "Đúng, lên đơn.", "Không COD nữa, chuyển khoản rồi lên đơn."):
            with self.subTest(approval=text):
                self.assertTrue(consents_to_order(text, readback_text))

        def state(readback: str) -> dict:
            return {
                "turn_id": "t2", "call_date": DAY, "identity": {"status": "resolved"},
                "perception": {"entities": []}, "working_slots": {}, "cart": [],
                "orchestration": {"tool_outcomes": []},
                "messages": [
                    HumanMessage(content="Giá AirPure X?", additional_kwargs={"turn_id": "t1"}),
                    AIMessage(content="", tool_calls=[{"id": "quote", "name": "pricing_get_quote",
                                                       "args": {"sku": "SKU-AP-X"}}]),
                    ToolMessage(content=json.dumps({"ok": True, "data": {
                        "sku": "SKU-AP-X", "final_price_vnd": 4890000}}), tool_call_id="quote"),
                    AIMessage(content=readback, additional_kwargs={"turn_id": "t1"}),
                    HumanMessage(content="Đồng ý.", additional_kwargs={"turn_id": "t2"}),
                ]}
        # "4,89 triệu" is the quoted 4.890.000; "4,88 triệu" is not the price being charged.
        self.assertEqual(checkout_view(state(readback_text))["status"], "ready")
        self.assertNotEqual(checkout_view(state("Tổng 4,88 triệu đồng, anh đồng ý không?"))["status"],
                            "ready")

    def test_unknown_order_survives_failed_turn_history_rollback(self):
        from ecommerce_callcenter_agent.agent.nodes.tool import _same_order_already_resolved

        args = {"lines": [{"sku": "SKU-AP-PRO", "qty": 2, "price_vnd": 7690000}]}
        state = {
            "messages": [HumanMessage(content="Đồng ý, lên đơn chuyển khoản.")],
            "turn_results": {"failed": {"response": {
                "status": "failed",
                "tool_calls": [{"name": "order.create", "args": args}],
            }}},
        }
        self.assertTrue(_same_order_already_resolved(state, {"args": args}))
        state["turn_results"]["failed"]["response"]["tool_calls"][0]["result"] = {
            "error": "cod_limit_exceeded"}
        self.assertFalse(_same_order_already_resolved(state, {"args": args}))

    def test_declining_an_additional_order_does_not_override_duplicate_guard(self):
        from langchain_core.messages import AIMessage, ToolMessage
        from ecommerce_callcenter_agent.agent.nodes.tool import _same_order_already_resolved

        args = {"sku": "SKU-AP-X", "qty": 1, "price_vnd": 4890000}
        state = {"messages": [
            AIMessage(content="", tool_calls=[{"id": "created", "name": "order_create", "args": args}]),
            ToolMessage(content=json.dumps({"ok": True, "data": {"order_id": "OD600001"}}),
                        tool_call_id="created"),
            HumanMessage(content="Không mua thêm, lên đơn đã chốt thôi."),
        ]}
        self.assertTrue(_same_order_already_resolved(state, {"id": "repeat", "args": args}))

    def test_distinct_unit_prices_persist_without_session_identity_tokens(self):
        import tempfile
        from ecommerce_callcenter_agent.agent.memory import MemoryServices, remember_turn
        from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

        with tempfile.TemporaryDirectory() as folder:
            with SqliteMemoryStore(Path(folder) / "quotes.sqlite3") as store:
                store.migrate()
                services = MemoryServices(store=store)
                state = {
                    "session_id": "unit-quotes", "turn_id": "quote", "call_date": DAY,
                    "channel": "hotline", "identity": {"status": "resolved", "customer_ref": "C001"},
                    "final_response": "Máy thứ nhất 7690000 đồng, máy thứ hai 3995000 đồng.",
                    "perception": {"entities": []}, "orchestration": {"tool_outcomes": []},
                    "tool_calls": [{
                        "name": "pricing.quote_order",
                        "args": {"on": DAY, "lines": [{"sku": "SKU-AP-PRO", "qty": 2}],
                                 "customer_phone": "[[PHONE_1]]", "address": "[[ADDRESS_1]]"},
                        "result": {"units": [
                            {"sku": "SKU-AP-PRO", "final_price_vnd": 7690000},
                            {"sku": "SKU-AP-PRO", "final_price_vnd": 3995000}]},
                    }],
                }
                remember_turn(state, services)
                rows = store._conn.execute(
                    "SELECT price_quoted_vnd, source_tool_trace_json FROM quote_history "
                    "ORDER BY price_quoted_vnd").fetchall()
                self.assertEqual([row["price_quoted_vnd"] for row in rows], [3995000, 7690000])
                for row in rows:
                    args = json.loads(row["source_tool_trace_json"])["args"]
                    self.assertNotIn("customer_phone", args)
                    self.assertNotIn("address", args)
