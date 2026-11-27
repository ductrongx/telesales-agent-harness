"""A reply says the shop did something only when the call shows it did.

Each group is one kind of claim in several wordings; each wording is run with no evidence (the
sentence is replaced), with the evidence of its own kind (it stays) and with the evidence of
another kind (it is still replaced), so a claim is held to proof of the same kind of act.
"""
import json
import unittest

from langchain_core.messages import AIMessage, ToolMessage

from ecommerce_callcenter_agent.agent.action_claims import ground_actions

CLAIMS = {
    "request": ["Dạ, yêu cầu đổi của chị đã được ghi nhận.", "Cuộc gọi hôm đó đã được tiếp nhận thành yêu cầu đổi chính thức.",
                "Yêu cầu đã được xử lý xong.", "Phản ánh của anh đã được lưu lại trên hệ thống."],
    "sent": ["Em đã gửi yêu cầu cho nhân viên phụ trách.", "Yêu cầu của chị đã được chuyển cho bộ phận kỹ thuật.",
             "Em đã chuyển yêu cầu sang chuyên viên rồi."],
    "ordered": ["Em đã tạo đơn cho chị rồi ạ.", "Đơn hàng đã được đặt thành công.", "Em đã lên đơn giúp anh."],
    "callback": ["Em đã hẹn gọi lại cho chị lúc chín giờ.", "Lịch gọi lại đã được đặt hẹn vào chiều mai.",
                 # Giờ hẹn chen giữa hành động và tân ngữ là cách câu xác nhận lịch thường
                 # được viết; thiếu nó, một lịch chưa hề đặt vẫn được khẳng định với khách.
                 "Em đã đặt lịch 15:00 ngày 27/11 gọi lại hỗ trợ chị nhé ạ.",
                 "Em đã đặt lịch vào ba giờ chiều mai gọi lại cho chị ạ."],
    "changed": ["Em đã đổi size cho đơn của chị.", "Đơn của anh đã được hủy.", "Em đã cập nhật địa chỉ giao hàng."],
}
WRITE_FOR = {"request": "order_update", "sent": "handoff_transfer", "ordered": "order_create",
             "callback": "schedule_callback", "changed": "order_update"}
STAYS = [
    "Chị đã đặt hàng hôm qua đúng không ạ.",             # the customer's own act
    "Em đã hẹn với anh Minh, gọi cho shop giúp em nhé.",  # dấu phẩy là biên mệnh đề
    "Em chưa thể xác nhận yêu cầu đã được ghi nhận.",    # a refusal
    "Nếu đơn đã được tạo thì em báo chị ngay.",          # a condition
    "Yêu cầu đã được ghi nhận chưa em?",                 # a question
    "Em sẽ ghi nhận yêu cầu của chị.",                   # a promise, not a claim
    "Dạ, em đã ghi nhận yêu cầu của anh về việc đó.",    # hearing the customer, as the playbook asks
    "Máy lọc không khí này giá bốn triệu tám trăm nghìn.",
]


def state(*writes, brief=None):
    messages = []
    for index, name in enumerate(writes):
        call_id = f"c{index}"
        messages.append(AIMessage(content="", tool_calls=[{"id": call_id, "name": name, "args": {}}]))
        data = {"action": "update_address", "status": "updated"} if name == "order_update" else {"status": "ok"}
        messages.append(ToolMessage(content=json.dumps({"ok": True, "data": data}),
                                    tool_call_id=call_id, name=name))
    return {"messages": messages, "call_brief": brief or {}, "orchestration": {}, "identity": {"status": "resolved"}}


class PriceChangeClaimTests(unittest.TestCase):
    def test_a_price_update_is_not_a_customer_order_update(self):
        from ecommerce_callcenter_agent.agent.action_claims import ground_actions

        text = "Giá máy đã được cập nhật theo khuyến mãi mới."
        self.assertEqual(ground_actions(text, {}), (text, []))
        _, missing = ground_actions("Địa chỉ trên đơn đã được cập nhật.", {})
        self.assertEqual(missing, ["changed"])


class ActionClaimTests(unittest.TestCase):
    def test_a_claim_without_proof_is_replaced_in_place(self):
        for kind, wordings in CLAIMS.items():
            for sentence in wordings:
                with self.subTest(sentence=sentence):
                    text, replaced = ground_actions(f"Dạ chào chị. {sentence} Chị cần gì thêm không ạ?", state())
                    self.assertEqual(replaced, [kind])
                    self.assertIn("hiện em chưa có thông tin về", text)
                    self.assertNotIn(sentence, text)
                    self.assertIn("Chị cần gì thêm không ạ?", text)   # the rest of the reply is untouched

    def test_proof_of_the_same_kind_keeps_the_sentence(self):
        for kind, wordings in CLAIMS.items():
            for sentence in wordings:
                with self.subTest(sentence=sentence):
                    self.assertEqual(ground_actions(sentence, state(WRITE_FOR[kind])), (sentence, []))

    def test_proof_of_another_kind_does_not_count(self):
        for sentence in CLAIMS["ordered"] + CLAIMS["callback"]:
            with self.subTest(sentence=sentence):
                self.assertTrue(ground_actions(sentence, state("inventory_check"))[1])
        # An order placed is not a callback booked.
        self.assertTrue(ground_actions(CLAIMS["callback"][0], state("order_create"))[1])

    def test_the_record_of_an_earlier_call_is_proof(self):
        brief = {"last_session": {"outcome": "hen_goi_lai", "actions": []}, "orders": [{"order_id": "OD1"}]}
        self.assertEqual(ground_actions(CLAIMS["callback"][0], state(brief=brief)), (CLAIMS["callback"][0], []))
        self.assertEqual(ground_actions(CLAIMS["ordered"][0], state(brief=brief)), (CLAIMS["ordered"][0], []))
        self.assertTrue(ground_actions(CLAIMS["sent"][0], state(brief=brief))[1])

    def test_sentences_that_do_not_assert_the_shop_did_it_stay(self):
        for sentence in STAYS:
            with self.subTest(sentence=sentence):
                self.assertEqual(ground_actions(sentence, state()), (sentence, []))

    def test_a_failed_write_is_not_proof(self):
        failed = state("order_create")
        failed["messages"][1] = ToolMessage(
            content=json.dumps({"ok": True, "data": {"error": "out_of_stock"}}), tool_call_id="c0", name="order_create")
        self.assertTrue(ground_actions(CLAIMS["ordered"][0], failed)[1])


if __name__ == "__main__":
    unittest.main()


class NoteClaimTests(unittest.TestCase):
    """No tool writes a note on an order or a delivery, so "đã ghi chú" can never be true."""

    def test_a_note_is_never_proved(self):
        for sentence in ("Em đã ghi chú giao hàng gần nhau cho đơn của chị.",
                         "Yêu cầu giao chung đã được ghi chú cho đơn hàng.",
                         "Em đã lưu ý bên giao hàng gọi trước cho anh rồi ạ."):
            with self.subTest(sentence=sentence):
                text, replaced = ground_actions(sentence, state("schedule_callback", "order_update"))
                self.assertEqual(replaced, ["noted"])
                self.assertIn("hiện em chưa có thông tin", text)


class CallbackConsentTests(unittest.TestCase):
    """A callback is booked only when the customer asked for one, agreed to one, or put off deciding."""

    def wanted(self, *turns):
        from langchain_core.messages import HumanMessage
        from ecommerce_callcenter_agent.agent.nodes.tool import _callback_wanted
        messages = []
        for index, (speaker, text) in enumerate(turns, start=1):
            if speaker == "c":
                messages.append(HumanMessage(content=text, additional_kwargs={"turn_id": f"t{index}"}))
            else:
                messages.append(AIMessage(content=text, additional_kwargs={"turn_id": f"t{index}"}))
        return _callback_wanted({"messages": messages, "turn_id": f"t{len(turns)}"})

    def test_asked_agreed_or_deferred(self):
        self.assertTrue(self.wanted(("c", "Chiều mai gọi lại cho chị nhé")))
        self.assertTrue(self.wanted(("a", "Em hẹn gọi lại cho chị chiều mai nhé?"), ("c", "Ừ được em")))
        self.assertTrue(self.wanted(("c", "Để chị hỏi chồng đã")))

    def test_a_request_no_tool_performs_is_not_a_callback(self):
        self.assertFalse(self.wanted(("c", "Em ghi chú giúp chị giao hai đơn gần nhau được không?")))
        self.assertFalse(self.wanted(("c", "Máy này còn hàng không em")))
