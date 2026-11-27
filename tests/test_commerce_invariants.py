import json
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.checkout import (
    _repeats_committed_lines, pending_address_update, stated_delivery_address,
    unmatched_returning_quote,
)
from ecommerce_callcenter_agent.agent.verifier import freeship_conflicts
from ecommerce_callcenter_agent.agent.action_claims import ground_actions
from ecommerce_callcenter_agent.agent.nodes.orchestrator import callback_time_authorized
from ecommerce_callcenter_agent.agent.privacy_request import ERASURE_CONFIRMATION, ERASURE_REVIEW, erasure_reply
from ecommerce_callcenter_agent.mcp_servers.commerce_server import callback_preview, schedule_callback


class CommerceInvariantTests(unittest.TestCase):
    def test_changed_basket_cannot_reinclude_committed_lines(self):
        prior = {"ok": True, "name": "order_create", "args": {"sku": "SKU-AP-X", "qty": 2},
                 "data": {"order_id": "OD600001"}}
        state = {"turn_id": "t", "messages": [
            HumanMessage(content="Ừ, chốt luôn em.", additional_kwargs={"turn_id": "t"})]}
        with patch("ecommerce_callcenter_agent.agent.checkout.tool_events", return_value=[prior]):
            self.assertTrue(_repeats_committed_lines(
                state, {"lines": [{"sku": "SKU-AP-X", "qty": 2}, {"sku": "SKU-AP-Y"}]}))
            self.assertFalse(_repeats_committed_lines(state, {"sku": "SKU-AP-Y"}))

    def test_delivery_cue_and_standalone_reply_use_customer_address(self):
        addressed = {"messages": [HumanMessage(content="Giao 15 ngõ Chùa Láng, Đống Đa nhé.")]}
        self.assertIn("15 ngõ Chùa Láng", stated_delivery_address(addressed))
        messages = [
            AIMessage(content="", tool_calls=[{"name": "order_create", "id": "a",
                                               "args": {"sku": "SKU-AP-X"}}]),
            ToolMessage(tool_call_id="a", content=json.dumps(
                {"ok": True, "data": {"order_id": "OD600001", "address_pending": True}})),
            AIMessage(content="Chị cho em xin địa chỉ giao hàng nhé?"),
            HumanMessage(content="15 ngõ Chùa Láng, Đống Đa. Trả lúc nhận nhé.",
                         additional_kwargs={"turn_id": "t2"}),
        ]
        state = {"messages": messages, "turn_id": "t2"}
        update = pending_address_update(state)
        self.assertEqual(update["order_id"], "OD600001")
        self.assertEqual(update["action"], "update_address")
        self.assertIn("15 ngõ Chùa Láng", update["reason"])
        self.assertIsNone(pending_address_update({**state, "turn_id": "t3"}))
        messages[-1].content = "Giao 15 ngõ Chùa Láng, Đống Đa nhé. Có trả bằng thẻ không em?"
        self.assertIn("15 ngõ Chùa Láng", pending_address_update(state)["reason"])
        messages[-1].content = "Nếu giao 15 ngõ Chùa Láng, Đống Đa thì tốn bao nhiêu?"
        self.assertIsNone(pending_address_update(state))

    def test_callback_write_is_bound_to_current_customer_authorization(self):
        def state(text, prior=""):
            return {"turn_id": "now", "call_date": "2026-10-15", "messages": [
                AIMessage(content=prior), HumanMessage(content=text, additional_kwargs={"turn_id": "now"})]}

        target = "2026-10-16T10:00"
        self.assertTrue(callback_time_authorized(state("Em gọi lại lúc 10 giờ sáng mai nhé."), target))
        self.assertFalse(callback_time_authorized(state("Mai em gọi lại nhé."), target))
        self.assertFalse(callback_time_authorized(state("Em gọi lại lúc 9 giờ sáng mai nhé."), target))
        morning = state("Em gọi lại lúc 8 giờ sáng mai nhé.")
        morning["messages"][-1].additional_kwargs["canonical"] = "Em gọi lại lúc 08:00 2026-10-16 nhé."
        self.assertTrue(callback_time_authorized(morning, "2026-10-16T08:00"))
        self.assertFalse(callback_time_authorized(morning, "2026-10-16T20:00"))
        offer = "Chị có đồng ý để em gọi lại lúc 10 giờ sáng mai không ạ?"
        self.assertTrue(callback_time_authorized(state("Dạ được em.", offer), target))
        self.assertFalse(callback_time_authorized(state("Để chị hỏi người nhà đã.", offer), target))

    def test_erasure_confirmation_requires_verified_channel(self):
        state = {"turn_id": "first", "messages": [HumanMessage(
            content="Em xóa hộ chị toàn bộ hồ sơ cá nhân với nhé.", additional_kwargs={"turn_id": "first"})]}
        self.assertEqual(erasure_reply(state), ERASURE_CONFIRMATION)
        state["messages"].extend([
            AIMessage(content=ERASURE_CONFIRMATION, additional_kwargs={"erasure_confirmation": True}),
            HumanMessage(content="Ừ, xóa hết giúp chị.", additional_kwargs={"turn_id": "confirm"}),
        ])
        self.assertEqual(erasure_reply({**state, "turn_id": "confirm"}), ERASURE_REVIEW)
        state["messages"][-1].content = "Chị không muốn xóa hồ sơ nữa."
        self.assertIsNone(erasure_reply({**state, "turn_id": "confirm"}))

    def test_an_order_in_memory_does_not_prove_its_address_changed(self):
        claims = ("Em đã cập nhật địa chỉ cho đơn này ạ.", "Địa chỉ mới em đã ghi nhận vào đơn cho chị ạ.")
        for claim in claims:
            with self.subTest(claim=claim):
                reply, replaced = ground_actions(claim, {"call_brief": {"orders": [{"order_id": "OD-1"}]}})
                self.assertEqual(replaced, ["changed"])
                self.assertIn("chưa có thông tin", reply)
                receipt = {"ok": True, "name": "order_update", "args": {"action": "update_address"},
                           "data": {"status": "requested"}}
                with patch("ecommerce_callcenter_agent.agent.checkout.tool_events", return_value=[receipt]):
                    reply, _ = ground_actions(claim, {})
                self.assertIn("đã gửi yêu cầu", reply)

    def test_free_shipping_on_another_quote_does_not_authorize_the_current_product(self):
        events = [
            {"ok": True, "name": "pricing_get_quote",
             "data": {"sku": "SKU-FAN-SEN", "freeship": False}},
            {"ok": True, "name": "pricing_quote_order",
             "data": {"units": [{"sku": "SKU-AP-Y"}], "freeship": True}},
        ]
        with patch("ecommerce_callcenter_agent.agent.checkout.tool_events", return_value=events):
            self.assertTrue(freeship_conflicts("Quạt Senko TS16 này được miễn phí vận chuyển.", {}))
            self.assertFalse(freeship_conflicts("Giỏ AirPure Y được miễn phí vận chuyển.", {}))

    def test_preview_checks_closed_day_without_creating_a_callback(self):
        from ecommerce_callcenter_agent.mcp_servers import commerce_server
        from ecommerce_callcenter_agent.mcp_servers.commerce_server import BTC

        with (patch.object(commerce_server, "EVAL_FIXTURES", True),
              patch.object(BTC, "HOLIDAYS", {"2026-10-20"})):
            self.assertEqual(callback_preview("2026-10-20T10:00")["callback_at"], "2026-10-21T10:00")
            with patch.object(BTC, "schedule_callback") as write:
                refused = schedule_callback("customer-phone", "2026-10-20T10:00", exact_time=True)
                self.assertEqual(refused["error"], "callback_time_requires_confirmation")
                write.assert_not_called()
        self.assertEqual(callback_preview("2026-10-21T10:00")["callback_at"], "2026-10-21T10:00")

    def test_unmatched_previous_quote_does_not_silently_select_a_product(self):
        brief = {"is_returning": True, "products_advised": [
            {"sku": "SKU-AP-X", "price_quoted_vnd": 4_890_000},
            {"sku": "SKU-AP-Y", "price_quoted_vnd": 5_200_000}]}
        for amount, verdict in (("5.490.000đ", True), ("5.200.000đ", False)):
            with self.subTest(amount=amount):
                state = {"call_brief": brief, "turn_id": "t2", "messages": [
                    HumanMessage(content=f"Mẫu em tư vấn hôm trước giá {amount} còn hàng không?",
                                 additional_kwargs={"turn_id": "t2"})]}
                self.assertEqual(unmatched_returning_quote(state), verdict)
