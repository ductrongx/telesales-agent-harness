"""An invitation to order is made once, not at the end of every reply."""
import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.offers import drop_repeated_offer, is_offer

OFFERS = ["Anh có muốn em tạo đơn ngay không ạ?", "Chị có muốn đặt hàng máy này không?",
          "Anh có muốn em hỗ trợ lên đơn cho mẫu này không?", "Em lên đơn cho chị luôn nhé."]
NOT_OFFERS = ["Chị cần size nào ạ?", "Đơn của anh đang được giao ạ.", "Em đã tạo đơn cho chị rồi ạ.",
              "Anh có muốn em hẹn gọi lại không ạ?"]


def state(previous, *, ordered=False):
    messages = [HumanMessage(content="Giá bao nhiêu em?", additional_kwargs={"turn_id": "t1"}),
                AIMessage(content=previous, additional_kwargs={"turn_id": "t1"})]
    if ordered:
        messages += [AIMessage(content="", tool_calls=[{"id": "c1", "name": "order_create", "args": {}}],
                               additional_kwargs={"turn_id": "t1"}),
                     ToolMessage(content=json.dumps({"ok": True, "data": {"order_id": "OD1"}}), tool_call_id="c1")]
    messages.append(HumanMessage(content="Bảo hành bao lâu em?", additional_kwargs={"turn_id": "t2"}))
    return {"messages": messages, "turn_id": "t2", "orchestration": {}}


class OfferTests(unittest.TestCase):
    def test_offers_are_recognised_in_their_wordings(self):
        for sentence in OFFERS:
            with self.subTest(sentence=sentence):
                self.assertTrue(is_offer(sentence))
        for sentence in NOT_OFFERS:
            with self.subTest(sentence=sentence):
                self.assertFalse(is_offer(sentence))

    def test_the_offer_the_previous_reply_made_is_not_repeated(self):
        reply = "Dạ máy bảo hành 24 tháng ạ. Anh có muốn em tạo đơn ngay không ạ?"
        text, dropped = drop_repeated_offer(reply, state("Máy giá 4.890.000đ. Anh có muốn đặt hàng không ạ?"))
        self.assertEqual((text, dropped), ("Dạ máy bảo hành 24 tháng ạ.", 1))

    def test_a_first_offer_stays(self):
        reply = "Dạ máy bảo hành 24 tháng ạ. Anh có muốn em tạo đơn ngay không ạ?"
        self.assertEqual(drop_repeated_offer(reply, state("Máy giá 4.890.000đ ạ.")), (reply, 0))

    def test_no_offer_after_an_order_of_this_call(self):
        reply = "Dạ đơn giao trong 3 ngày ạ. Chị có muốn đặt thêm không ạ?"
        self.assertEqual(drop_repeated_offer(reply, state("Dạ vâng ạ.", ordered=True))[1], 1)

    def test_a_reply_that_is_only_the_offer_is_kept(self):
        reply = "Anh có muốn em tạo đơn ngay không ạ?"
        self.assertEqual(drop_repeated_offer(reply, state("Anh có muốn đặt hàng không ạ?")), (reply, 0))

    def test_answering_a_separate_price_stops_before_the_upsell(self):
        from ecommerce_callcenter_agent.agent.streaming import check_sentence

        history = state("Máy bên em có kèm màng lọc.")
        history["messages"][-1].content = "Anh hỏi riêng giá bộ lõi thôi, giá máy anh biết rồi."
        price = "Bộ lõi bên em còn hàng."
        invite = "Anh lấy riêng bộ lõi này hay lấy kèm máy luôn ạ?"
        self.assertEqual(drop_repeated_offer(f"{price} {invite}", history), (price, 1))
        self.assertEqual(check_sentence(invite, history), "unsolicited_sale")


if __name__ == "__main__":
    unittest.main()
