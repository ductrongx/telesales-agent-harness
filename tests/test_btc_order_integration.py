"""Order-level pricing and final agent continuation across the real commerce boundary."""
from itertools import count
import json
import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import HumanMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.rag.schemas import SearchResult
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, ServerConfig, TrustedContext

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
    async def test_explicit_exchange_checks_delivery_and_quotes_before_any_mutation(self):
        from ecommerce_callcenter_agent.mcp_servers import commerce_server as commerce
        from ecommerce_callcenter_agent.mcp_servers.commerce_store import CommerceStore

        class ReplyOnly(OrderConversation):
            async def acompletion(self, *, messages, **kwargs):
                if kwargs.get("response_format"):
                    return await super().acompletion(messages=messages, **kwargs)
                return ModelResponse(choices=[{"message": {"role": "assistant", "content": "Dạ em đã ghi nhận ạ."}}])

        temp = self.enterContext(tempfile.TemporaryDirectory())
        config = ServerConfig.load(ROOT / "configs/mcp.json", "commerce")
        path = Path(temp) / "commerce.sqlite3"
        config.env["COMMERCE_DB_PATH"] = str(path)
        config.env["COMMERCE_EVAL_FIXTURES"] = "0"
        store = CommerceStore(path)
        engine = commerce.load_btc()
        phone = next(row["phone"] for row in engine.CRM if row["customer_id"] == "C001")
        order_id = "OD970043"

        def seed():
            engine._ORDERS[order_id] = {"order_id": order_id, "sku": "SKU-SN-CAS-40-XAM",
                                       "qty": 1, "price_vnd": 890_000, "customer_phone": phone,
                                       "status": "created", "created_on": DAY, "promos": []}
            return {}

        store.execute(engine, commerce.OVERLAY, seed, write=True)

        async with CommerceMCPClient(config) as crm:
            runtime = AgentRuntime(ReplyOnly(), crm_client=crm, require_checkout_readback=True, turn_timeout=60,
                                   policy_search=lambda *args, **kwargs: SearchResult("no_result"))

            async def talk(turn, message, *, identify=False):
                response = await runtime.run(AgentRequest(
                    session_id="exchange-stock", turn_id=turn, channel="web_chat", call_date=DAY,
                    identifiers={"phone": phone} if identify else {}, message=message,
                ))
                self.assertEqual(response.status, "completed", response.error)
                return response

            request = (f"Đơn {order_id} đang là size 40 màu xám hơi nhỏ. "
                       "Đổi lên size 43 màu trắng được không em?")
            blocked = await talk("in_transit", request, identify=True)
            self.assertIn("chưa được xác minh", blocked.reply)
            self.assertNotIn("order.update", {tool["name"] for tool in blocked.tool_calls})
            self.assertFalse(store.execute(engine, commerce.OVERLAY, lambda: list(engine._TICKETS)))

            def receive():
                engine._ORDERS[order_id].update(status="delivered", received_on=DAY)
                return {}

            store.execute(engine, commerce.OVERLAY, receive, write=True)
            preview = await talk("delivered", request)
            self.assertIn("size 43", preview.reply)
            self.assertIn("50.000đ", preview.reply)
            self.assertNotIn("order.update", {tool["name"] for tool in preview.tool_calls})
            self.assertFalse(store.execute(engine, commerce.OVERLAY, lambda: list(engine._TICKETS)))

            confirmed = await talk("confirm", "Vâng, đồng ý như em vừa đọc lại.")
            receipts = [tool["result"] for tool in confirmed.tool_calls if tool["name"] == "order.update"]
            self.assertEqual(len(receipts), 1)
            self.assertEqual(receipts[0]["status"], "request_accepted")
            self.assertEqual(receipts[0]["new_variant_sku"], "SKU-SN-CAS-43-TRANG")
            self.assertEqual(len(store.execute(engine, commerce.OVERLAY, lambda: list(engine._TICKETS))), 1)

    async def test_operational_readback_binds_terms_before_creating_the_order(self):
        class OperationalConversation(OrderConversation):
            async def acompletion(self, *, messages, **kwargs):
                if kwargs.get("response_format") or self.phase < 3:
                    return await super().acompletion(messages=messages, **kwargs)
                self.phase += 1
                if self.phase == 4:
                    return ModelResponse(choices=[{"message": self.call(
                        "order_create", {"lines": self.lines, "payment": "bank", "on": DAY},
                    )}])
                return ModelResponse(choices=[{"message": {"role": "assistant", "content": "Dạ em đã ghi nhận ạ."}}])

        temp = self.enterContext(tempfile.TemporaryDirectory())
        config = ServerConfig.load(ROOT / "configs/mcp.json", "commerce")
        config.env["COMMERCE_DB_PATH"] = str(Path(temp) / "commerce.sqlite3")
        customer = next(row for row in json.loads(
            (ROOT / "dataset/btc/catalog/crm_seed.json").read_text(encoding="utf8"))["customers"]
                        if row["customer_id"] == "C001")
        async with CommerceMCPClient(config) as crm:
            runtime = AgentRuntime(OperationalConversation(), crm_client=crm, require_checkout_readback=True,
                                   turn_timeout=60, policy_search=lambda *args, **kwargs: SearchResult("no_result"))

            async def talk(turn, message, phone=False):
                return await runtime.run(AgentRequest(
                    session_id="strict-order", turn_id=turn, channel="web_chat", call_date=DAY,
                    identifiers={"phone": customer["phone"]} if phone else {}, message=message))

            first = await talk("quote", "Chọn hai máy AirPure Pro, thanh toán chuyển khoản.", phone=True)
            self.assertEqual(first.status, "completed", first.error)
            readback = await talk("delivery", "nghe hop ly rui chot hai may AirPure Pro nha, chuyển khoản. "
                                  "Giao về 12 Lê Duẩn, Quận 1, TP.HCM nhé.")
            self.assertEqual(readback.status, "completed", readback.error)
            self.assertNotIn("order.create", {tool["name"] for tool in readback.tool_calls})
            state = await runtime.session_state("strict-order")
            self.assertIn("checkout_readback", state["messages"][-1].additional_kwargs)
            self.assertIn("11.685.000đ", readback.reply)
            from ecommerce_callcenter_agent.agent.checkout_readback import accepted_readback

            for change in ("Dạ, cho em lấy 3 máy nhé.", "Khoan đặt giúp em.", "Đổi sang giao COD nhé."):
                with self.subTest(change=change):
                    altered = {**state, "turn_id": "change", "messages": [*state["messages"], HumanMessage(
                        content=change, additional_kwargs={"turn_id": "change"})]}
                    self.assertIsNone(accepted_readback(altered))
            broken_delivery = {**state, "turn_id": "retry", "messages": [
                *state["messages"],
                HumanMessage(content="Khoan đặt giúp em.", additional_kwargs={"turn_id": "cancel"}),
                HumanMessage(content="Dạ vâng.", additional_kwargs={"turn_id": "retry"}),
            ]}
            self.assertIsNone(accepted_readback(broken_delivery))
            for accepted_message in ("Vâng, mình đồng ý đúng như em vừa đọc lại.",
                                     "Đúng rồi, chị đồng ý như em vừa đọc lại."):
                for name in ("order_create", "order_update"):
                    with self.subTest(name=name, message=accepted_message):
                        readback_msg = state["messages"][-1]
                        kwargs = readback_msg.additional_kwargs
                        offer = readback_msg.model_copy(update={"additional_kwargs": {
                            **kwargs, "checkout_readback": {**kwargs["checkout_readback"], "name": name},
                        }})
                        altered = {**state, "turn_id": "approve", "messages": [*state["messages"][:-1], offer,
                            HumanMessage(content=accepted_message, additional_kwargs={"turn_id": "approve"})]}
                        self.assertIsNotNone(accepted_readback(altered))
                        changed = {**altered, "messages": [*altered["messages"][:-1], HumanMessage(
                            content=f"{accepted_message[:-1]}, nhưng cho chị đổi địa chỉ.",
                            additional_kwargs={"turn_id": "approve"})]}
                        self.assertIsNone(accepted_readback(changed))
            created = await talk("agree", "Vâng, mình đồng ý đúng như em vừa đọc lại.")
            self.assertEqual(created.status, "completed", created.error)
            successful = [tool for tool in created.tool_calls if tool["name"] == "order.create"
                          and (tool.get("result") or {}).get("order_id")]
            self.assertEqual(len(successful), 1)
            self.assertEqual(successful[0]["result"]["payment_status"], "awaiting_payment")
            self.assertNotIn("offer_version", successful[0]["args"])
            self.assertNotIn("idempotency_key", successful[0]["args"])
            order_id = successful[0]["result"]["order_id"]
            incomplete = await talk("address-landmark", f"Đơn {order_id} xuất kho chưa, với đổi nơi nhận sang "
                                    "cổng cơ quan ở Nghệ An giúp anh.")
            self.assertEqual(incomplete.status, "completed", incomplete.error)
            self.assertIn("nơi nhận cụ thể", incomplete.reply)
            self.assertNotIn("order.update", {tool["name"] for tool in incomplete.tool_calls})
            submitted = await talk("address-full", f"Đơn {order_id} xuất kho chưa, với đổi nơi nhận sang số 88 "
                                   "đường Lê Lợi, Quận 1, TP.HCM giúp anh.")
            self.assertEqual(submitted.status, "completed", submitted.error)
            receipt, = [tool["result"] for tool in submitted.tool_calls if tool["name"] == "order.update"]
            self.assertEqual((receipt["order_id"], receipt["status"]), (order_id, "requested"))
            order = await crm.call_tool("order.status", {"order_id": order_id})
            self.assertIn("Lê Duẩn", order.data["orders"][0]["address"])

    async def test_order_shipping_promotion_uses_eligible_basket_subtotal(self):
        from ecommerce_callcenter_agent.catalog.reference import load_reference

        commerce = load_reference()
        eligible = "SKU-MB-BAG"
        unrelated = "SKU-SN-SOCK"
        for day, lines, applies in (
            (DAY, [{"sku": eligible, "qty": 5}], True),
            (DAY, [{"sku": eligible, "qty": 4}], False),
            (DAY, [{"sku": eligible, "qty": 4}, {"sku": unrelated, "qty": 1}], False),
            ("2026-11-29", [{"sku": eligible, "qty": 5}], True),
            ("2026-11-30", [{"sku": eligible, "qty": 5}], False),
        ):
            with self.subTest(day=day, lines=lines):
                quote = commerce.pricing_quote_order(lines, on=day, address="Nam Định")
                self.assertEqual(quote["freeship"], applies)
                self.assertEqual("MOM-FREESHIP" in {p["promo_code"] for p in quote["order_promos"]}, applies)
        quote = commerce.pricing_get_quote(eligible, qty=5, on=DAY)
        self.assertEqual(quote["final_price_vnd"], 119_000)
        self.assertTrue(quote["freeship"])
        order = commerce.order_create(customer_phone="0900000000", lines=[
            {"sku": eligible, "qty": 5, "price_vnd": quote["final_price_vnd"]},
        ], on=DAY, address="Nam Định")
        self.assertEqual(order["total_vnd"], 595_000)
        self.assertIn("MOM-FREESHIP", commerce.order_status(order_id=order["order_id"])["orders"][0]["promos"])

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
        readback_text = "Tổng đơn 4,89 triệu đồng, anh đồng ý không?"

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
