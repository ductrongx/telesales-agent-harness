"""Turn kinds, output contracts, the claim verifier and persona: classes, not cases.

Each test states a rule that has to hold for any customer: an acknowledgement adds no
facts, a continuation does not restate the call, a number the customer said is not a
source, the customer is addressed the way the data says.
"""
import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.nodes.respond import finalize_reply
from ecommerce_callcenter_agent.agent.persona import apply_persona, customer_honorific, scrub_internal
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn, voice_social_reply
from ecommerce_callcenter_agent.agent.verifier import extract_claims, unsupported_claims

POLICY = {"items": [{"content": "Bảo hành **24 tháng** cho máy lọc nước. Đổi trả trong **7 ngày**; "
                                "hoàn tiền 3–5 ngày làm việc. Phí đổi lần hai 30.000đ."}]}


def conversation(*turns, turn_id=None, honorific=None, policy=POLICY) -> dict:
    messages = []
    for index, (role, text) in enumerate(turns):
        kwargs = {"turn_id": f"t{index // 2 + 1}"}
        messages.append(HumanMessage(content=text, additional_kwargs=kwargs) if role == "c"
                        else AIMessage(content=text, additional_kwargs=kwargs))
    identity = {"status": "unresolved", "matches": []}
    if honorific:
        identity = {"status": "resolved", "customer_ref": "C9",
                    "matches": [{"customer_ref": "C9", "customer_data": {"honorific": honorific}}]}
    return {"turn_id": turn_id or messages[-1].additional_kwargs["turn_id"], "messages": messages,
            "identity": identity, "retrieval_context": {"policy": policy},
            "orchestration": {"tool_outcomes": []}, "tool_calls": []}


class ClassifierTests(unittest.TestCase):
    def kind(self, *turns, **kw):
        return classify_turn(conversation(*turns), **kw)["kind"]

    def test_kinds_from_the_customer_words(self):
        cases = {
            "Ok em, chú hiểu rồi.": "acknowledgement",
            "vâng ạ": "acknowledgement",
            "Máy này bảo hành mấy tháng vậy em?": "question",
            "Cảm ơn em nhé, thế thôi.": "closing",
            "Để cô bàn với ông xã đã nha.": "deferral",
            "Sao đắt thế, bên kia rẻ hơn mà.": "objection",
            "Chốt đơn cho cô cái màu xám nhé.": "decision",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.kind(("a", "Dạ em chào cô."), ("c", text)), expected)

    def test_host_continuation_is_its_own_kind(self):
        self.assertEqual(self.kind(("c", "Cảm ơn"), continuation=True), "continuation")

    def test_yes_to_a_confirmation_question_is_a_decision(self):
        kind = self.kind(("a", "Giá 2.390.000đ, cô xác nhận lên đơn giúp em nhé?"), ("c", "ừ đúng rồi"))
        self.assertEqual(kind, "decision")

    def test_first_turn_of_a_returning_caller(self):
        state = conversation(("c", "Em ơi tuần trước cô có hỏi cái nồi chiên."))
        self.assertEqual(classify_turn(state)["kind"], "opening_returning")

    def test_known_customer_can_start_a_new_topic_without_resuming(self):
        from ecommerce_callcenter_agent.agent.request import conversation_brief
        from ecommerce_callcenter_agent.agent.turn_kind import opening_greeting

        for text in ("Chào em", "Alo em ơi, anh đây.", "Em ơi anh đây"):
            with self.subTest(text=text):
                state = conversation(("c", text), honorific="anh")
                state["call_brief"] = {"is_returning": True, "orders": [{"order_id": "OD1099"}],
                                       "pending_task": "đổi size"}
                self.assertIsNotNone(opening_greeting(state))
                self.assertNotEqual(classify_turn(state)["kind"], "opening_returning")
                self.assertNotIn("orders", conversation_brief(state))
                self.assertNotIn("pending_task", conversation_brief(state))

        state = conversation(("c", "Alo em, đơn hôm qua giao shipper chưa?"), honorific="anh")
        state["call_brief"] = {"is_returning": True, "orders": [{"order_id": "OD1099"}]}
        self.assertIsNone(opening_greeting(state))
        self.assertEqual(conversation_brief(state)["orders"], [{"order_id": "OD1099"}])

    def test_receipt_uses_only_an_order_committed_in_this_turn(self):
        from ecommerce_callcenter_agent.agent.nodes.respond import order_receipt_missing

        state = conversation(("c", "Chị đồng ý lên đơn nha"))
        state["messages"] += [
            AIMessage(content="", additional_kwargs={"turn_id": state["turn_id"]}, tool_calls=[
                {"id": "create", "name": "order_create", "args": {}}]),
            ToolMessage(tool_call_id="create", content=json.dumps({"ok": True, "data": {"order_id": "OD1099"}})),
        ]
        self.assertIn("OD1099", order_receipt_missing("Chị để ý shipper gọi nhé.", state))
        self.assertEqual(order_receipt_missing("Đơn OD1099 đã lên rồi.", state), "")
        self.assertEqual(order_receipt_missing("", {**state, "turn_id": "next"}), "")

    def test_cod_confirmation_notice_uses_the_provider_result(self):
        from ecommerce_callcenter_agent.agent.nodes.respond import order_confirmation_call_missing

        state = conversation(("c", "Chị đồng ý lên đơn nha"))
        state["messages"] += [
            AIMessage(content="", additional_kwargs={"turn_id": state["turn_id"]}, tool_calls=[
                {"id": "create", "name": "order_create", "args": {"payment": "COD"}}]),
            ToolMessage(tool_call_id="create", content=json.dumps({"ok": True, "data": {
                "order_id": "OD1099", "needs_confirmation_call": True,
            }})),
        ]
        self.assertIn("gọi xác nhận", order_confirmation_call_missing("Đơn OD1099 đã lên rồi.", state))
        self.assertEqual(order_confirmation_call_missing("Shop sẽ gọi điện để xác nhận đơn.", state), "")
        self.assertEqual(order_confirmation_call_missing("", {**state, "turn_id": "next"}), "")


class ReturningWithoutHistoryTests(unittest.TestCase):
    """"Hôm trước" in the customer's words is not memory: with no history, no recap."""

    def contract(self, brief):
        from types import SimpleNamespace
        from ecommerce_callcenter_agent.agent.request import NO_HISTORY_OPENING_PROMPT, turn_contract

        state = conversation(("c", "Em ơi chị gọi lại vụ cái quạt tháp hôm trước."))
        state.update(call_brief=brief, cart=[], working_slots={}, perception={"entities": []})
        return turn_contract(state, SimpleNamespace(final_continuation=False)), NO_HISTORY_OPENING_PROMPT

    def test_no_history_means_no_recap(self):
        text, no_history = self.contract({"is_returning": False})
        self.assertIn(no_history, text)

    def test_history_means_no_warning(self):
        # With history, the resume plan travels as data; there is nothing to warn about.
        text, no_history = self.contract({"is_returning": True, "open_blockers": ["can hoi chong"]})
        self.assertNotIn(no_history, text)


class VerifierTests(unittest.TestCase):
    def test_a_number_only_the_customer_said_is_not_a_source(self):
        state = conversation(("c", "Đổi trả 15 ngày đúng không em?"))
        missing = unsupported_claims("Dạ đúng rồi, bên em cho đổi trả trong 15 ngày ạ.", state)
        self.assertEqual([(c.kind, c.value) for c in missing], [("duration:ngay", 15)])

    def test_correcting_the_customer_is_not_asserting_their_number(self):
        state = conversation(("c", "Đổi trả 15 ngày đúng không em?"))
        reply = "Dạ hiện bên em đổi trả trong 7 ngày, không phải 15 ngày như cô đọc ạ."
        self.assertEqual(unsupported_claims(reply, state), [])

    def test_money_from_a_tool_result_and_a_saving_between_two_are_sourced(self):
        state = conversation(("c", "Nồi chiên giá sao em?"))
        state["messages"].append(ToolMessage(content=json.dumps({"ok": True, "data": {
            "sku": "X", "list_price_vnd": 2_590_000, "final_price_vnd": 2_331_000}}), tool_call_id="1"))
        reply = "Dạ giá hôm nay 2.331.000đ, rẻ hơn giá niêm yết 259.000đ ạ."
        self.assertEqual(unsupported_claims(reply, state), [])
        self.assertTrue(unsupported_claims("Dạ giá hôm nay 2.100.000đ ạ.", state))

    def test_a_sourced_price_attached_to_the_wrong_product_is_caught(self):
        def quote(call_id, sku, final, listed):
            return [AIMessage(content="", tool_calls=[{"id": call_id, "name": "pricing_get_quote",
                                                       "args": {"sku": sku}}]),
                    ToolMessage(content=json.dumps({"ok": True, "data": {
                        "sku": sku, "final_price_vnd": final, "list_price_vnd": listed}}),
                        tool_call_id=call_id)]
        state = conversation(("c", "Giá hai cái sao em?"))
        state["messages"] += quote("q1", "SKU-FR-AIR5", 1_890_000, 2_100_000) \
            + quote("q2", "SKU-FAN-ST1", 990_000, 990_000)
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
        resolver = default_resolver()
        if not (resolver.parent_of("SKU-FR-AIR5") and resolver.parent_of("SKU-FAN-ST1")):
            skus = [s for s, p in resolver.products.items() if not p.get("variants")][:2]
            state["messages"] = state["messages"][:1] + quote("q1", skus[0], 1_890_000, 2_100_000) \
                + quote("q2", skus[1], 990_000, 990_000)
            first, second = (resolver.product(s)["name"] for s in skus)
        else:
            first, second = (resolver.product(s)["name"] for s in ("SKU-FR-AIR5", "SKU-FAN-ST1"))
        wrong = unsupported_claims(f"Dạ {second} giá 1.890.000đ ạ.", state)
        self.assertEqual([(c.kind, c.value) for c in wrong], [("money", 1_890_000)])
        self.assertEqual(unsupported_claims(f"Dạ {first} giá 1.890.000đ ạ.", state), [])

    def test_a_remembered_budget_does_not_source_a_quoted_price(self):
        state = conversation(("c", "Hôm trước chị hỏi cái quạt đó."))
        state["call_brief"] = {"profile_facts": {"budget_vnd": 3_000_000},
                               "products_advised": [{"sku": "X", "price_quoted_vnd": 3_290_000}]}
        self.assertTrue(unsupported_claims("Dạ giá em báo hôm trước là 3.000.000đ ạ.", state))
        self.assertEqual(unsupported_claims("Dạ giá em báo hôm trước là 3.290.000đ ạ.", state), [])

    def test_percent_source_is_promo_scoped_and_not_a_random_number(self):
        state = conversation(("c", "Có chương trình nào không?"))
        state["messages"].append(ToolMessage(content=json.dumps(
            {"promo": {"type": "percent", "value": 15}, "unrelated": 40}), tool_call_id="p"))
        self.assertEqual(unsupported_claims("Mẫu này giảm 15% ạ.", state), [])
        self.assertTrue(unsupported_claims("Mẫu này giảm 40% ạ.", state))

    def test_percentage_rate_field_is_a_source(self):
        state = conversation(("c", "Có ưu đãi không?"))
        state["messages"].append(ToolMessage(content=json.dumps(
            {"promotion": {"rate": 12}}), tool_call_id="rate"))
        self.assertEqual(unsupported_claims("Ưu đãi giảm 12% ạ.", state), [])

    def test_promo_expiry_requires_tool_date_not_customer_date(self):
        state = conversation(("c", "Mã này hết hạn 9/8 phải không?"))
        self.assertTrue(unsupported_claims("Mã ưu đãi áp dụng đến 9/8 ạ.", state))
        state["messages"].append(ToolMessage(content=json.dumps(
            {"valid_to": "2027-08-09"}), tool_call_id="d"))
        self.assertEqual(unsupported_claims("Mã ưu đãi áp dụng đến 9/8 ạ.", state), [])
        self.assertEqual(extract_claims("Mã đã hết hạn từ 3/9 như chị nói."), [])

    def test_removed_answer_keeps_followup_question_after_checking_line(self):
        state = conversation(("c", "Cho em biết ưu đãi hiện tại nhé"))
        reply = finalize_reply("Giảm 19%. Chị muốn đặt hàng luôn ạ?", state)
        self.assertIn("kiểm tra lại", reply)
        self.assertIn("muốn đặt hàng", reply)

    def test_valid_answer_is_not_rewritten_without_removed_claims(self):
        state = conversation(("c", "Chị muốn đặt hàng luôn nhé"))
        text = "Mẫu này đang có sẵn ạ. Chị muốn đặt hàng luôn ạ?"
        self.assertEqual(finalize_reply(text, state), text)

    def test_dates_and_budget_echo_are_not_claims(self):
        self.assertEqual(extract_claims("Em hẹn gọi lại cô ngày 20 tháng 10 nhé."), [])
        self.assertEqual(extract_claims("Ngân sách 4 triệu của cô thì vừa ạ."), [])

    def test_the_reply_loses_only_the_unsourced_sentence(self):
        state = conversation(("c", "Phí đổi lần hai 50 nghìn hả em?"))
        reply = finalize_reply("Dạ phí đổi lần hai là 50.000đ ạ. Cô cần em hỗ trợ gì thêm không ạ?",
                               state, continuation=False)
        self.assertNotIn("50.000", reply)


class PersonaTests(unittest.TestCase):
    def test_hotline_uses_neutral_address_until_the_customer_self_identifies(self):
        reply = "Anh/chị cần em hỗ trợ gì?"
        unknown = {**conversation(("c", "Cho hỏi giá")), "channel": "hotline"}
        known = {**conversation(("c", "Chị muốn hỏi giá mẫu này")), "channel": "hotline"}
        self.assertEqual(apply_persona(reply, unknown), "Mình cần em hỗ trợ gì?")
        self.assertEqual(apply_persona(reply, known), "Chị cần em hỗ trợ gì?")

    def test_crm_honorific_replaces_generic_address(self):
        state = conversation(("c", "Cho hỏi giá"), honorific="chú")
        self.assertEqual(apply_persona("Anh/chị cần em hỗ trợ gì? Tôi gửi bạn nhé.", state),
                         "Chú cần em hỗ trợ gì? Em gửi chú nhé.")

    def test_self_reference_decides_before_identity_resolves(self):
        state = conversation(("c", "Cô muốn hỏi cái quạt"), ("a", "Dạ"), ("c", "cho cô xem mẫu khác"))
        self.assertEqual(customer_honorific(state), "cô")

    def test_speaker_title_overrides_crm_for_address_only(self):
        state = conversation(("c", "Dạ, chị hỏi giá mẫu này."), honorific="anh")
        self.assertEqual(customer_honorific(state), "chị")
        third_person = conversation(("c", "Em muốn mua một máy cho chị."), honorific="anh")
        self.assertEqual(customer_honorific(third_person), "anh")

    def test_voice_signoffs_shortcut_only_clear_non_transactional_turns(self):
        for text in ("Cảm ơn em, chị không cần gì thêm. Chào em.",
                     "Chị chỉ tham khảo, để chị hỏi gia đình rồi chị tự gọi lại nha.",
                     "Để chị hỏi gia đình rồi gọi lại nha."):
            with self.subTest(text=text):
                state = conversation(("a", "Em hỗ trợ gì cho chị?"), ("c", text), honorific="chị")
                self.assertTrue(voice_social_reply(state))
        for text in ("Cảm ơn em, chị chốt máy này.",
                     "Cảm ơn em, cho chị hỏi giá máy?",
                     "Em gọi lại cho chị lúc ba giờ nhé."):
            with self.subTest(text=text):
                state = conversation(("a", "Em hỗ trợ gì cho chị?"), ("c", text), honorific="chị")
                self.assertIsNone(voice_social_reply(state))

    def test_internal_limits_become_a_request_for_the_phone(self):
        state = conversation(("c", "Đặt cho cô nhé"))
        reply = scrub_internal("Dạ hiện hệ thống chưa hỗ trợ đặt hàng vì chưa xác minh được thông tin "
                               "định danh của cô.", state)
        self.assertNotRegex(reply, r"hệ thống|định danh")
        self.assertIn("số điện thoại", reply)

    def test_internal_system_disclosure_is_filtered_except_storefront(self):
        state = conversation(("c", "Em ở đâu vậy?"))
        self.assertNotIn("hệ thống yêu cầu", scrub_internal("Do hệ thống yêu cầu xác nhận ạ.", state))
        self.assertEqual(scrub_internal("Hệ thống cửa hàng ở Hà Nội ạ.", state), "Hệ thống cửa hàng ở Hà Nội ạ.")
        self.assertEqual(scrub_internal("Máy dùng hệ thống lọc HEPA nhiều lớp ạ.", state),
                         "Máy dùng hệ thống lọc HEPA nhiều lớp ạ.")

    def test_warranty_defect_phrase_is_preserved_while_host_technical_error_is_scrubbed(self):
        state = conversation(("c", "Quạt bảo hành những gì?"))
        state["identity"] = {"status": "resolved", "customer_ref": "c1"}
        warranty = "Bảo hành áp dụng cho lỗi kỹ thuật do nhà sản xuất, không bảo hành hao mòn tự nhiên."
        self.assertEqual(scrub_internal(warranty, state), warranty)
        generic_warranty = "Sản phẩm chỉ được bảo hành lỗi kỹ thuật, không bảo hành linh kiện hao mòn ạ."
        self.assertEqual(scrub_internal(generic_warranty, state), generic_warranty)
        self.assertIn("chưa hoàn tất ngay được", scrub_internal("Hiện bên em đang gặp lỗi kỹ thuật, chị thử lại sau.", state))


if __name__ == "__main__":
    unittest.main()
