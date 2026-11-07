"""Real MCP mutations preserve BTC state transitions and rejected-write atomicity."""
import copy
import unittest
from unittest.mock import patch

from fastmcp import Client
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
        self.phone = self.btc.CRM[0]["phone"]
        self.on = self.btc.REF

    async def call(self, name, **args):
        return (await self.client.call_tool(name, args)).data

    async def create(self, sku="SKU-AP-X", **overrides):
        price = self.oracle.pricing_get_quote(sku, on=self.on)["final_price_vnd"]
        args = {"customer_phone": self.phone, "sku": sku, "on": self.on,
                "price_vnd": price, **overrides}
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
        self.assertEqual(order["total_vnd"], order["price_vnd"] * 2)
        self.assertEqual(order["created_on"], self.on)
        crm = await self.call("crm_get_customer", phone=self.phone)
        self.assertEqual(crm["orders"], self.oracle.crm_get_customer(phone=self.phone)["orders"])
        self.assertIn(created["order_id"], [item["order_id"] for item in crm["orders"]])

    async def test_failed_price_cod_or_stock_check_does_not_commit_order_or_promo_usage(self):
        before_orders = copy.deepcopy(self.btc._ORDERS)
        before_used = set(self.btc._ONCE_USED)
        for overrides, error in (({"price_vnd": 1}, "price_mismatch"),
                                 ({"qty": 3, "payment": "COD"}, "cod_limit_exceeded")):
            with self.subTest(error=error):
                result = await self.create(**overrides)
                self.assertEqual(result["error"], error)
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

    async def test_callback_returns_shifted_time_not_the_requested_out_of_hours_time(self):
        args = {"customer_phone": self.phone, "callback_at": "2026-10-25T07:30:00",
                "note": "Goi lai tu van"}
        result = await self.call("schedule_callback", **args)
        self.assertEqual(result, self.oracle.schedule_callback(**args))
        self.assertNotEqual(result["callback_at"], args["callback_at"])
        self.assertIsNotNone(result["moved_from"])
        self.assertEqual(self.btc._CALLBACKS, self.oracle._CALLBACKS)

    async def test_handoff_requires_complete_brief_before_ticket_is_created(self):
        invalid = await self.call("handoff_transfer", brief={})
        self.assertEqual(invalid["error"], "brief_invalid")
        self.assertEqual(self.btc._TICKETS, [])
        brief = {"customer_phone": self.phone, "customer_name": None,
                 "escalation_reason": "khach_yeu_cau_gap_nguoi",
                 "conversation_summary": "Khach yeu cau nhan vien ho tro them ve san pham.",
                 "product_advised": None, "price_quoted_vnd": None, "open_questions": [],
                 "next_action": "Nhan vien goi lai", "generated_at": self.on + "T10:00:00"}
        result = await self.call("handoff_transfer", brief=brief)
        self.assertEqual(result, self.oracle.handoff_transfer(brief))
        self.assertEqual(result["status"], "queued")
        self.assertEqual(self.btc._TICKETS, self.oracle._TICKETS)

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
