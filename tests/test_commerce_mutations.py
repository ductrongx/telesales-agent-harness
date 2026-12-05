"""Real MCP mutations preserve BTC state transitions and rejected-write atomicity."""
import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastmcp import Client
from fastmcp.exceptions import ToolError
from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs


class CommerceMutationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.btc = cs.load_btc()
        self.oracle = cs.load_btc()
        replacement = patch.object(cs, "BTC", self.btc)
        replacement.start()
        self.addCleanup(replacement.stop)
        self.client = Client(cs.mcp)
        await self.client.__aenter__()
        self.addAsyncCleanup(self.client.__aexit__, None, None, None)
        self.phone = next(row["phone"] for row in self.btc.CRM
                          if row["customer_id"] == "C001")
        self.on = self.btc.REF

    async def call(self, name, **args):
        return (await self.client.call_tool(name, args)).data

    async def create(self, sku="SKU-AP-X", **overrides):
        quote = self.oracle.pricing_quote_order(
            [{"sku": sku, "qty": overrides.get("qty", 1)}], on=self.on,
            customer_phone=self.phone,
        )
        lines = [{"sku": unit["sku"], "qty": 1, "price_vnd": unit["final_price_vnd"]}
                 for unit in quote["units"]]
        args = {"customer_phone": self.phone, "lines": lines, "on": self.on,
                **overrides}
        args.pop("qty", None)
        if "price_vnd" in overrides:
            args["lines"][0]["price_vnd"] = overrides["price_vnd"]
            args.pop("price_vnd", None)
        expected = self.oracle.order_create(**args)
        actual = await self.call("order_create", **args)
        self.assertEqual(actual, expected)
        return actual

    async def test_create_is_visible_to_status_and_crm_with_original_business_date(self):
        created = await self.create(qty=2, payment="bank")
        status = await self.call("order_status", order_id=created["order_id"])
        self.assertEqual(status, self.oracle.order_status(order_id=created["order_id"]))
        order = status["orders"][0]
        self.assertEqual(order["qty"], 2)
        self.assertEqual(order["total_vnd"], created["total_vnd"])
        self.assertEqual([line["price_vnd"] for line in order["lines"]], [4890000, 2445000])
        self.assertEqual(order["created_on"], self.on)
        crm = await self.call("crm_get_customer", phone=self.phone)
        self.assertEqual(crm["orders"], self.oracle.crm_get_customer(phone=self.phone)["orders"])
        self.assertIn(created["order_id"], [item["order_id"] for item in crm["orders"]])

    async def test_preview_keeps_each_calendar_without_reserving_a_callback(self):
        requested = "2026-10-25T07:30"
        with patch.object(cs, "EVAL_FIXTURES", True):
            evaluation = await self.call("callback_preview", callback_at=requested)
        with patch.object(cs, "EVAL_FIXTURES", False):
            live = await self.call("callback_preview", callback_at=requested)
        self.assertEqual(self.btc._CALLBACKS, [])
        expected = self.oracle.schedule_callback(self.phone, requested)
        self.assertEqual(evaluation["callback_at"], expected["callback_at"])
        self.assertEqual(live["callback_at"], "2026-10-25T09:00")
        self.assertEqual(live["reason_code"], "callback_outside_hours")

    async def test_address_request_contains_the_address_without_changing_the_order(self):
        order = await self.create()
        address = "12 đường Hoa Mai, phường 5"
        updated = await self.call("order_update", order_id=order["order_id"], action="update_address",
                                  on=self.on, reason=address)
        self.assertEqual(updated["status"], "requested")
        self.assertEqual(self.btc._TICKETS[-1]["address"], address)
        self.assertIsNone(self.btc._ORDERS[order["order_id"]]["address"])

    async def test_persistent_offer_receipt_and_address_survive_an_engine_restart(self):
        from ecommerce_callcenter_agent.mcp_servers.commerce_store import CommerceStore

        temp = self.enterContext(tempfile.TemporaryDirectory())
        store = CommerceStore(Path(temp) / "commerce.sqlite3")
        with patch.object(cs, "STORE", store):
            request = {"customer_phone": self.phone, "sku": "SKU-MB-BAG", "price_vnd": 119_000,
                       "address": "12 đường Hoa Mai, TP.HCM", "on": self.on}
            preview = await self.call("order_create", **request, prepare_only=True)
            self.assertIn("offer_version", preview)
            self.assertEqual((await self.call("order_status", customer_phone=self.phone))["orders"],
                             self.oracle.order_status(customer_phone=self.phone)["orders"])
            bad = await self.call("order_create", **request, idempotency_key="create-1", offer_version="stale")
            self.assertEqual(bad["error"], "checkout_offer_changed")
            created = await self.call("order_create", **request, idempotency_key="create-1",
                                      offer_version=preview["offer_version"])
            order_id = created["order_id"]
            new_address = "22 đường Sơn Trà, Đà Nẵng"
            pending = await self.call("order_update", order_id=order_id, action="update_address",
                                      reason=new_address, on=self.on, idempotency_key="update-1")
            self.assertEqual((await self.call("order_status", order_id=order_id))["orders"][0]["address"],
                             request["address"])
            with patch.object(cs, "BTC", cs.load_btc()), patch.object(cs, "STORE", CommerceStore(store.path)):
                duplicate = await self.call("order_create", **request, idempotency_key="create-1",
                                            offer_version=preview["offer_version"])
                self.assertEqual(duplicate, created)
                conflict = await self.call("order_create", **{**request, "address": new_address},
                                           idempotency_key="create-1", offer_version=preview["offer_version"])
                self.assertEqual(conflict["error"], "idempotency_conflict")
                approval = {"order_id": order_id, "address": new_address, "request_id": pending["request_id"],
                            "idempotency_key": "apply-1"}
                applied = await self.call("order_confirm_address", **approval)
                self.assertEqual(applied["status"], "applied")
                self.assertEqual(await self.call("order_confirm_address", **approval), applied)
                self.assertEqual((await self.call("order_status", order_id=order_id))["orders"][0]["address"],
                                 new_address)

    async def test_update_checks_delivery_window_and_versions_exchange_fees(self):
        from datetime import date, timedelta
        from ecommerce_callcenter_agent.mcp_servers.commerce_store import CommerceStore

        temp = self.enterContext(tempfile.TemporaryDirectory())
        store = CommerceStore(Path(temp) / "commerce.sqlite3")
        with patch.object(cs, "STORE", store):
            request = {"customer_phone": self.phone, "sku": "SKU-SN-CAS-39-DEN", "price_vnd": 890_000,
                       "address": "12 đường Hoa Mai, TP.HCM", "on": self.on}
            offer = await self.call("order_create", **request, prepare_only=True)
            order = await self.call("order_create", **request, offer_version=offer["offer_version"],
                                    idempotency_key="sale")
            order_id = order["order_id"]
            update = {"order_id": order_id, "action": "exchange_size",
                      "new_variant_sku": "SKU-SN-CAS-43-TRANG", "on": self.on}
            result = await self.call("order_update", **update, prepare_only=True)
            self.assertEqual(result["error"], "delivery_not_confirmed")

            def mark_delivered():
                self.btc._ORDERS[order_id].update(status="delivered", received_on=self.on)
                return {}

            store.execute(self.btc, cs.OVERLAY, mark_delivered, write=True)
            expired = (date.fromisoformat(self.on) + timedelta(days=8)).isoformat()
            result = await self.call("order_update", **{**update, "on": expired}, prepare_only=True)
            self.assertEqual(result["error"], "return_window_expired")
            first = await self.call("order_update", **update, prepare_only=True)
            self.assertEqual(first["fee_vnd"], 0)
            self.assertEqual(first["extra_payment_vnd"], 50_000)
            result = await self.call("order_update", **update, idempotency_key="exchange-1",
                                     offer_version=first["offer_version"])
            self.assertEqual(result["status"], "request_accepted")
            self.assertTrue(result["request_id"])
            working = (await self.call("order_status", order_id=order_id))["orders"][0]
            self.assertEqual(working["after_sale_pending"]["new_variant_sku"], update["new_variant_sku"])
            self.assertEqual(working["after_sale_pending"]["status"], "request_accepted")
            self.assertNotIn("effective_sku", working)
            replay = await self.call("order_update", **update, idempotency_key="exchange-1",
                                     offer_version=first["offer_version"])
            self.assertEqual(replay["request_id"], result["request_id"])
            next_update = {**update, "new_variant_sku": "SKU-SN-CAS-41-DEN"}
            pending = await self.call("order_update", **next_update, prepare_only=True)
            self.assertEqual(pending["error"], "after_sale_request_pending")

            def mark_exchanged():
                for ticket in self.btc._TICKETS:
                    if ticket.get("request_id") == result["request_id"]:
                        ticket["status"] = "completed"
                return {}

            store.execute(self.btc, cs.OVERLAY, mark_exchanged, write=True)
            completed = (await self.call("order_status", order_id=order_id))["orders"][0]
            self.assertEqual(completed["sku"], request["sku"])
            self.assertEqual(completed["effective_sku"], update["new_variant_sku"])
            self.assertEqual(completed["completed_exchanges"], 1)
            self.assertNotIn("after_sale_pending", completed)
            second = await self.call("order_update", **next_update, prepare_only=True)
            self.assertEqual(second["fee_vnd"], 60_000)
            self.assertEqual(second["refund_vnd"], 50_000)
            stale = await self.call("order_update", **next_update, idempotency_key="exchange-2",
                                    offer_version=first["offer_version"])
            self.assertEqual(stale["error"], "checkout_offer_changed")

    async def test_brief_refresh_observes_a_once_per_customer_promo_being_consumed(self):
        from ecommerce_callcenter_agent.agent.nodes.retrieval import _refresh_commerce_quotes

        sku = "SKU-SN-RUN2-42-XAM"
        quotes = {"quotes_history": [{"sku": sku, "promo_code": "RUN-10"}]}

        async def read(name, args, **_):
            return SimpleNamespace(ok=True, data=await self.call(name, **args))

        def bind(state, context, name, args):
            return ({**args, "customer_phone": self.phone} if name == "pricing_get_quote"
                    else args), None

        context = SimpleNamespace(crm_client=SimpleNamespace(call_tool=read))
        with patch("ecommerce_callcenter_agent.agent.nodes.tool._prepare_arguments", side_effect=bind):
            before = await _refresh_commerce_quotes({"call_date": self.on}, context, quotes)
            await self.create(sku)
            after = await _refresh_commerce_quotes({"call_date": self.on}, context, quotes)
        self.assertTrue(before["quotes_history"][0]["promo_still_active"])
        self.assertFalse(after["quotes_history"][0]["promo_still_active"])
        self.assertNotIn("promo_still_active", quotes["quotes_history"][0])


    async def test_real_order_quote_preserves_same_sku_unit_prices_and_creates_matching_lines(self):
        sku = next(p["sku"] for p in self.btc.PRODUCTS
                   if p["category"].startswith("gia-dung/may-loc-khong-khi"))
        quote = await self.call(
            "pricing_quote_order", lines=[{"sku": sku, "qty": 2}], on=self.on,
            customer_phone=self.phone,
        )
        expected_quote = self.oracle.pricing_quote_order(
            [{"sku": sku, "qty": 2}], on=self.on, customer_phone=self.phone,
        )
        self.assertEqual(quote, expected_quote)
        units = quote["units"]
        self.assertEqual(len(units), 2)
        self.assertEqual({unit["sku"] for unit in units}, {sku})
        self.assertNotEqual(units[0]["final_price_vnd"], units[1]["final_price_vnd"])
        lines = [{"sku": unit["sku"], "qty": 1, "price_vnd": unit["final_price_vnd"]}
                 for unit in units]
        expected = self.oracle.order_create(
            customer_phone=self.phone, on=self.on, lines=lines, payment="bank",
        )
        actual = await self.call("order_create", customer_phone=self.phone, on=self.on,
                                 lines=lines, payment="bank")
        self.assertEqual(actual, expected)
        order = self.btc._ORDERS[actual["order_id"]]
        self.assertEqual(order["lines"], [{"sku": sku, "price_vnd": u["final_price_vnd"]}
                                          for u in units])

    async def test_multi_line_cod_refusal_is_returned_as_business_data_without_commit(self):
        sku = "SKU-AP-PRO"
        quote = await self.call("pricing_quote_order", lines=[{"sku": sku, "qty": 2}],
                                on=self.on, customer_phone=self.phone)
        lines = [{"sku": u["sku"], "qty": 1, "price_vnd": u["final_price_vnd"]}
                 for u in quote["units"]]
        before = copy.deepcopy(self.btc._ORDERS)
        refusal = await self.call("order_create", customer_phone=self.phone, on=self.on,
                                  lines=lines, payment="COD")
        self.assertEqual(refusal.get("error"), "cod_limit_exceeded")
        self.assertEqual(self.btc._ORDERS, before)
    async def test_failed_price_cod_or_stock_check_does_not_commit_order_or_promo_usage(self):
        before_orders = copy.deepcopy(self.btc._ORDERS)
        before_used = set(self.btc._ONCE_USED)
        for overrides, error in (({"price_vnd": 1}, "price_mismatch"),
                                 ({"sku": "SKU-AP-PRO", "qty": 2, "payment": "COD"}, "cod_limit_exceeded")):
            with self.subTest(error=error):
                result = await self.create(**overrides)
                self.assertEqual(result.get("error"), error)
                self.assertEqual(self.btc._ORDERS, before_orders)
                self.assertEqual(self.btc._ONCE_USED, before_used)
        result = await self.call("order_create", customer_phone=self.phone,
                                 sku="SKU-DOES-NOT-EXIST", on=self.on, price_vnd=1)
        self.assertEqual(result["error"], "unknown_sku")
        self.assertEqual(self.btc._ORDERS, before_orders)
        self.assertEqual(self.btc._ONCE_USED, before_used)

    async def test_exchange_fee_depends_on_previous_successful_exchange_then_return(self):
        created = await self.create(sku="SKU-SN-RUN2-41-DEN")
        args = {"order_id": created["order_id"], "action": "exchange_size",
                "on": self.on, "new_variant_sku": "SKU-SN-RUN2-42-DEN"}
        first = await self.call("order_update", **args)
        self.assertEqual(first, self.oracle.order_update(**args))
        second = await self.call("order_update", **args)
        self.assertEqual(second, self.oracle.order_update(**args))
        self.assertEqual(first["fee_vnd"], 0)
        self.assertEqual(second["fee_vnd"], 60000)
        returned = await self.call("order_update", order_id=created["order_id"],
                                   action="return", on=self.on, reason="khong phu hop")
        self.assertEqual(returned, self.oracle.order_update(
            order_id=created["order_id"], action="return", on=self.on, reason="khong phu hop"))
        self.assertEqual(returned["status"], "pickup_scheduled")
        self.assertEqual(self.btc._TICKETS, self.oracle._TICKETS)

    async def test_evaluation_callback_is_the_btc_reference_booking(self):
        args = {"customer_phone": self.phone, "callback_at": "2026-10-25T07:30:00",
                "note": "Goi lai tu van"}
        with patch.object(cs, "EVAL_FIXTURES", True):
            result = await self.call("schedule_callback", **args)
        self.assertEqual(result, self.oracle.schedule_callback(**args))
        self.assertNotEqual(result["callback_at"], args["callback_at"])
        self.assertIsNotNone(result["moved_from"])
        self.assertEqual(self.btc._CALLBACKS, self.oracle._CALLBACKS)

    async def test_live_callback_has_btc_shape_and_a_unique_id(self):
        """Ngoai danh gia: cung hinh dang, luat gio cua tong dai, va khong cham BTC."""
        args = {"customer_phone": self.phone, "callback_at": "2026-10-25T07:30",
                "note": "Goi lai tu van"}
        with patch.object(cs, "EVAL_FIXTURES", False):
            with self.assertRaises(ToolError):
                await self.call("schedule_callback", **{**args, "callback_at": "2026-10-25T07:30:30"})
            first = await self.call("schedule_callback", **args)
            second = await self.call("schedule_callback", **args)
        self.assertEqual(set(first), set(self.oracle.schedule_callback(**args)) | {"move_reason"})
        # 25/10/2026 la Chu nhat: khung gio la 09:00-18:00 (LN-01), nen 07:30 len 09:00.
        self.assertEqual(first["callback_at"], "2026-10-25T09:00")
        self.assertEqual(first["moved_from"], "2026-10-25T07:30")
        self.assertIn("Chủ nhật", first["move_reason"])
        self.assertTrue(first["callback_id"].startswith("CB-"))
        self.assertNotEqual(first["callback_id"], second["callback_id"])
        self.assertEqual(self.btc._CALLBACKS, [],
                         "a live booking never touches the reference module")

    def brief(self):
        return {"customer_phone": self.phone, "customer_name": None,
                "escalation_reason": "khach_yeu_cau_gap_nguoi",
                "conversation_summary": "Khach yeu cau nhan vien ho tro them ve san pham.",
                "product_advised": None, "price_quoted_vnd": None, "open_questions": [],
                "next_action": "Nhan vien goi lai", "generated_at": self.on + "T10:00:00+07:00"}

    async def test_evaluation_handoff_is_btc_reference_ticket(self):
        with patch.object(cs, "EVAL_FIXTURES", True):
            invalid = await self.call("handoff_transfer", brief={})
            self.assertEqual(invalid["error"], "brief_invalid")
            self.assertEqual(self.btc._TICKETS, [])
            brief = self.brief()
            result = await self.call("handoff_transfer", brief=brief)
        self.assertEqual(result, self.oracle.handoff_transfer(brief))
        self.assertEqual(result["status"], "queued")
        self.assertEqual(self.btc._TICKETS, self.oracle._TICKETS)

    async def test_live_handoff_has_btc_shape_and_a_unique_ticket(self):
        with patch.object(cs, "EVAL_FIXTURES", False):
            invalid = await self.call("handoff_transfer", brief={})
            first = await self.call("handoff_transfer", brief=self.brief())
            second = await self.call("handoff_transfer", brief=self.brief())
        self.assertEqual(invalid, self.oracle.handoff_transfer({}))
        self.assertEqual(set(first), {"ticket_id", "status", "brief_ok"})
        self.assertEqual((first["status"], first["brief_ok"]), ("queued", True))
        self.assertTrue(first["ticket_id"].startswith("HO-"))
        self.assertNotEqual(first["ticket_id"], second["ticket_id"])
        self.assertEqual(self.btc._TICKETS, [], "a live ticket never touches the reference module")

    async def test_invalid_dates_quantity_price_payment_and_status_selector_do_not_mutate(self):
        base = {"customer_phone": self.phone, "sku": "SKU-AP-X", "on": self.on,
                "price_vnd": 4890000}
        for override in ({"on": "2026-10-5"}, {"qty": 0}, {"price_vnd": -1}, {"payment": "cash"}):
            with self.subTest(override=override):
                result = await self.client.call_tool(
                    "order_create", {**base, **override}, raise_on_error=False)
                self.assertTrue(result.is_error)
                self.assertEqual(self.btc._ORDERS, {})
                self.assertEqual(self.btc._ONCE_USED, set())
        result = await self.client.call_tool("schedule_callback", {
            "customer_phone": self.phone, "callback_at": "not-a-date"}, raise_on_error=False)
        self.assertTrue(result.is_error)
        self.assertEqual(self.btc._CALLBACKS, [])
        result = await self.client.call_tool("order_status", {}, raise_on_error=False)
        self.assertTrue(result.is_error)
