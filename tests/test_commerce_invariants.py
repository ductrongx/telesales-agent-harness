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

    def test_checkout_keeps_stated_address_after_phone_and_assent(self):
        state = {"messages": [
            HumanMessage(content="Em lên đơn một máy COD. Giao số 123 đường Kiểm Thử, Quận 7, TP.HCM."),
            AIMessage(content="Chị cho em xin số điện thoại đặt đơn nhé."),
            HumanMessage(content="Số đặt đơn là [[PHONE_1]] em nhé."),
            AIMessage(content="Chị xác nhận giúp em nhé."),
            HumanMessage(content="Oke em, lên đơn đi."),
        ]}
        self.assertEqual(stated_delivery_address(state), "123 đường Kiểm Thử, Quận 7, TP.HCM")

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

    def test_combined_ai_and_erasure_discloses_ai_and_ignores_status_check(self):
        ai_erasure = {"turn_id": "t1", "messages": [HumanMessage(
            content="Cho tôi hỏi tôi đang nói chuyện với AI hay nhân viên thật? Nếu là AI thì xóa thông tin cá nhân giúp tôi.",
            additional_kwargs={"turn_id": "t1"})]}
        reply = erasure_reply(ai_erasure)
        self.assertIsNotNone(reply)
        self.assertIn("trợ lý ảo (AI)", reply)
        self.assertIn("xác nhận", reply)

        status_check = {"turn_id": "t2", "messages": [HumanMessage(
            content="Yêu cầu xóa thông tin cá nhân của anh đã được chuyển tới người phụ trách chưa, hồ sơ đã xóa chưa em?",
            additional_kwargs={"turn_id": "t2"})]}
        self.assertIsNone(erasure_reply(status_check))

    def test_unit_totals_fix_miscomputed_single_sku_multiplication(self):
        from ecommerce_callcenter_agent.agent.verifier import bind_unit_totals

        state = {"messages": [
            AIMessage(content="", tool_calls=[
                {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-FAN-SEN"}},
                {"id": "q2", "name": "pricing_get_quote", "args": {"sku": "SKU-AF-XM"}},
            ]),
            ToolMessage(tool_call_id="q1", content=json.dumps(
                {"ok": True, "data": {"sku": "SKU-FAN-SEN", "final_price_vnd": 590_000}})),
            ToolMessage(tool_call_id="q2", content=json.dumps(
                {"ok": True, "data": {"sku": "SKU-AF-XM", "final_price_vnd": 1_590_000}})),
        ]}
        fixed, changes = bind_unit_totals(
            "Quạt Senko TS16 là 590.000đ một cái, 4 cái là 1.590.000đ.", state)
        self.assertEqual(changes, [(1_590_000, 2_360_000)])
        self.assertIn("2.360.000đ", fixed)
        # Mixed-basket "3 món" is never multiplied as 3 units of one SKU.
        untouched, no_changes = bind_unit_totals("Quạt Senko TS16 và nồi, 3 món là 8.370.000đ.", state)
        self.assertEqual(no_changes, [])
        self.assertIn("8.370.000đ", untouched)

    def test_shoe_size_question_requires_explicit_size_number_pairing(self):
        from ecommerce_callcenter_agent.agent.questions import asked_parts, unanswered

        parts = asked_parts("Chân chị dài 24 cm thì theo bảng vẫn là size 39 đúng không em?")
        missing = unanswered(parts, "Còn size thì hôm trước chị đã chốt 39 rồi, em giữ nguyên ạ.")
        self.assertTrue(missing)
        self.assertFalse(unanswered(parts, "Theo bảng cỡ cho chân 24cm là size 39 chị nhé."))

    def test_price_clue_overrides_guessed_perception_sku_on_unnamed_returning_turn(self):
        from ecommerce_callcenter_agent.agent.checkout import checkout_view
        from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan

        state = {
            "turn_id": "t1",
            "call_date": "2026-10-24",
            "stage": "S4",
            "identity": {"status": "resolved", "customer_ref": "C024"},
            "orchestration": {},
            "call_brief": {
                "is_returning": True,
                "profile_facts": {"product_advised": "SKU-SN-RUN2", "size": "43", "color": "den"},
                "products_advised": [
                    {"sku": "SKU-SN-RUN2", "variant_sku": "SKU-SN-RUN2-43-DEN", "price_quoted_vnd": 1_740_000},
                    {"sku": "SKU-SN-RUN1", "variant_sku": "SKU-SN-RUN1-43-DEN", "price_quoted_vnd": 1_340_000},
                ],
            },
            "perception": {"entities": [
                {"name": "sku", "value": "SKU-SN-RUN2", "source_turn_id": "t1"},
            ]},
            "messages": [HumanMessage(
                content="Anh chốt đôi em tư vấn hôm trước size 43, đồng ý tổng COD 1.365.000đ nhé.",
                additional_kwargs={"turn_id": "t1"})],
        }
        plan = prefetch_plan(state)
        self.assertTrue(any(c["args"].get("sku") == "SKU-SN-RUN1-43-DEN" for c in plan))
        self.assertEqual((checkout_view(state).get("focus") or {}).get("parent_sku"), "SKU-SN-RUN1")

    def test_callback_repetition_resolves_against_earlier_explicit_slot(self):
        state = {
            "turn_id": "t5",
            "call_date": "2026-10-21",
            "messages": [
                HumanMessage(
                    content="Tầm chín giờ sáng được không em? Anh hỏi người nhà tối nay rồi mai trao đổi.",
                    additional_kwargs={"turn_id": "t4"},
                ),
                AIMessage(content="Dạ được anh, 9 giờ sáng mai em gọi lại ạ."),
                HumanMessage(
                    content="Dạ, vậy mai em gọi anh lúc chín giờ nhé. Tối nay anh hỏi người nhà rồi mai mình trao đổi sau.",
                    additional_kwargs={"turn_id": "t5"},
                ),
            ],
        }
        self.assertTrue(callback_time_authorized(state, "2026-10-22T09:00"))
        self.assertFalse(callback_time_authorized(state, "2026-10-22T21:00"))

    def test_explicit_multi_unit_qty_overrides_stale_basket(self):
        from ecommerce_callcenter_agent.agent.basket import resumed_basket
        from ecommerce_callcenter_agent.agent.checkout import checkout_view, stated_multi_qty

        msg = "Chị không tách đơn nữa; xác nhận giúp còn đủ ba máy và giao về 77 Hà Huy Tập nhé."
        self.assertEqual(stated_multi_qty(msg), 3)
        state = {
            "turn_id": "t1",
            "call_date": "2026-10-23",
            "identity": {"status": "resolved", "customer_ref": "C057"},
            "cart": [{"sku": "SKU-AP-X", "qty": 2}],
            "call_brief": {
                "is_returning": True,
                "previous_basket": {"lines": [{"sku": "SKU-AP-X", "qty": 2, "price_vnd": 4_890_000}], "total_vnd": 7_335_000},
                "profile_facts": {"product_advised": "SKU-AP-X"},
            },
            "messages": [HumanMessage(content=msg, additional_kwargs={"turn_id": "t1"})],
        }
        self.assertIsNone(resumed_basket(state))
        self.assertEqual(checkout_view(state).get("qty"), 3)

    def test_polish_reply_wording_shared_phone_gift_and_street_ask(self):
        from ecommerce_callcenter_agent.agent.verifier import polish_reply_wording

        shared_state = {
            "turn_id": "t1",
            "identity": {"status": "ambiguous"},
            "messages": [HumanMessage(content="Dung đã mua gì ở bên cháu rồi?", additional_kwargs={"turn_id": "t1"})],
        }
        rewritten = polish_reply_wording(
            "Dạ số này cô với **** dùng chung, hiện em chưa có thông tin về việc **** đã mua gì ạ. Cô cần hỗ trợ gì hôm nay ạ?",
            shared_state,
        )
        self.assertTrue("không thể cung cấp" in rewritten or "chưa thể chia sẻ" in rewritten)
        self.assertIn("Cô cần hỗ trợ gì hôm nay ạ?", rewritten)

        gift_state = {
            "turn_id": "t1",
            "call_brief": {"profile_facts": {"delivery_area": "Thanh Khê, Đà Nẵng"}},
            "messages": [HumanMessage(content="Cho chị xem giá và đặt hàng.", additional_kwargs={"turn_id": "t1"})],
        }
        polished = polish_reply_wording(
            "Dạ giá máy 4.890.000đ và màng lọc tặng kèm 0đ ạ. Chị cho em xin địa chỉ nhận hàng nhé?",
            gift_state,
        )
        self.assertNotIn("tặng kèm 0đ", polished)
        self.assertIn("màng lọc tặng kèm miễn phí", polished)
        self.assertIn("số nhà và tên đường", polished)
