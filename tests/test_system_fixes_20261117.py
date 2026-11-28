"""Four faults found reading failed calls on the public and private sets (2026-11-17).

Each test states a rule that holds for any call: a transfer is not refused for a thin brief
nor claimed when refused; a question is not consent; an address said with a filler is cleaned.
"""
import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.checkout import stated_delivery_address
from ecommerce_callcenter_agent.perception.intent import read as _read


def only_asks(text):
    return _read("", text)["acts_now"] < 0.7
from ecommerce_callcenter_agent.agent.handoff_rules import handoff_failed
from ecommerce_callcenter_agent.agent.nodes.respond import finalize_reply
from ecommerce_callcenter_agent.agent.nodes.tool import _complete_brief


def human(text):
    return HumanMessage(content=text)


def transfer(ok):
    call = {"id": "t1", "name": "handoff_transfer", "args": {}}
    payload = {"ok": True, "data": {"ticket_id": "HT1"}} if ok else {
        "ok": False, "error": {"code": "handoff_brief_incomplete"}}
    return [AIMessage(content="", tool_calls=[call]),
            ToolMessage(content=json.dumps(payload), tool_call_id="t1")]


def state(*messages):
    return {"call_date": "2026-10-20", "turn_id": "t1", "messages": list(messages),
            "identity": {"status": "unresolved", "matches": []}, "call_brief": {},
            "retrieval_context": {}, "tool_calls": [], "orchestration": {"tool_outcomes": []}}


class ThinBriefTests(unittest.TestCase):
    def test_the_first_thin_brief_goes_back_to_the_model(self):
        _, missing = _complete_brief(
            state(human("Địa chỉ giao đã đổi xong chưa em?")),
            {"escalation_reason": "Khách hỏi tiến độ đổi địa chỉ", "open_questions": [],
             "next_action": "Kiểm tra yêu cầu trước đó"})
        self.assertEqual(set(missing), {"conversation_summary", "open_questions"})

    def test_after_a_refusal_a_thin_brief_is_completed_from_the_customers_words(self):
        brief, missing = _complete_brief(
            state(human("Địa chỉ giao đã đổi xong chưa em?"), *transfer(False)),
            {"escalation_reason": "Khách hỏi tiến độ đổi địa chỉ", "open_questions": [],
             "next_action": "Kiểm tra yêu cầu trước đó"})
        self.assertEqual(missing, [])
        self.assertIn("Địa chỉ giao đã đổi xong chưa em?", brief["conversation_summary"])
        self.assertEqual(brief["open_questions"], ["Địa chỉ giao đã đổi xong chưa em?"])

    def test_what_the_model_wrote_is_kept(self):
        written = {"escalation_reason": "Lý do", "conversation_summary": "Khách hỏi về đơn đã đặt.",
                   "open_questions": ["Câu hỏi của model"], "next_action": "Làm việc X"}
        brief, missing = _complete_brief(state(human("Chị hỏi đơn."), *transfer(False)), written)
        self.assertEqual(missing, [])
        self.assertEqual(brief["open_questions"], ["Câu hỏi của model"])
        self.assertEqual(brief["conversation_summary"], "Khách hỏi về đơn đã đặt.")
        self.assertEqual(brief["next_action"], "Làm việc X")

    def test_without_a_reason_the_model_is_still_asked(self):
        _, missing = _complete_brief(state(human("Chị cần gặp người."), *transfer(False)), {})
        self.assertIn("escalation_reason", missing)


class UnsentTransferClaimTests(unittest.TestCase):
    CLAIM = "Địa chỉ chưa được xác nhận là đã đổi xong ạ. Em đã gửi yêu cầu cho nhân viên kiểm tra lại."

    def test_a_refused_transfer_is_not_claimed(self):
        self.assertTrue(handoff_failed(state(human("Đổi chưa em?"), *transfer(False))))
        reply = finalize_reply(self.CLAIM, state(human("Đổi chưa em?"), *transfer(False)))
        self.assertNotIn("đã gửi yêu cầu", reply)
        self.assertIn("chưa được xác nhận", reply)

    def test_a_reply_that_was_only_the_claim_says_it_was_not_sent(self):
        reply = finalize_reply("Em đã gửi yêu cầu để nhân viên hỗ trợ chị ạ.",
                               state(human("Chị cần gặp người."), *transfer(False)))
        self.assertIn("chưa chuyển được", reply)

    def test_a_transfer_that_went_through_is_claimed_as_before(self):
        s = state(human("Chị cần gặp người."), *transfer(True))
        self.assertFalse(handoff_failed(s))
        text = "Em đã gửi yêu cầu để nhân viên hỗ trợ chị ạ."
        self.assertEqual(finalize_reply(text, s), text)

    def test_no_transfer_attempt_leaves_the_reply_alone(self):
        # The record of the earlier call shows it was transferred, which is what makes the sentence true.
        text = "Dạ hôm trước em đã chuyển yêu cầu cho nhân viên rồi ạ."
        earlier = state(human("Việc hôm trước sao rồi?"))
        earlier["call_brief"] = {"last_session": {"outcome": "chuyen_may"}}
        self.assertEqual(finalize_reply(text, earlier), text)


class QuestionIsNotConsentTests(unittest.TestCase):
    def test_a_question_about_whether_something_is_possible(self):
        self.assertTrue(only_asks("Giữ nguyên hộp thì có được gia hạn để đổi size không em?"))

    def test_a_question_checking_understanding(self):
        self.assertTrue(only_asks("Chị chuyển khoản xong thì gửi xác nhận để chốt đơn phải không em?"))

    def test_a_request_phrased_as_a_question_is_a_request(self):
        self.assertFalse(only_asks("Đổi giúp chị sang size 42 được không em?"))

    def test_a_message_that_ends_on_a_condition_still_waits(self):
        # "Tách hai đơn" is the plan, but the customer asks whether COD works first.
        self.assertTrue(only_asks("Vậy em tách hai đơn nha. Mỗi đơn thanh toán COD được không em?"))

    def test_a_fact_before_the_question_is_not_a_decision(self):
        """Public J064: a box still sealed, then whether the deadline can be extended."""
        self.assertTrue(only_asks("Em ơi, đôi giày của chị vẫn còn nguyên hộp. Hạn bảy ngày đã "
                                  "qua rồi; giữ nguyên hộp thì có được gia hạn để đổi không em?"))

    def test_an_explicit_order_with_a_trailing_question_decides(self):
        self.assertFalse(only_asks("Ok em lên đơn nha, khi nào giao em?"))


class AddressFillerTests(unittest.TestCase):
    def test_a_leading_and_trailing_filler_is_not_part_of_the_address(self):
        s = state(human("Địa chỉ giao vẫn là mười hai Hoàng Cầu, Đống Đa chứ?"))
        self.assertEqual(stated_delivery_address(s), "12 Hoàng Cầu, Đống Đa")
        for recipient in ("Nguyễn QA", "[[NAME_1]]"):
            with self.subTest(recipient=recipient):
                sent = human(f"Giao cho {recipient} tại 123 đường Nguyễn Trãi, phường Bến Thành, Quận 1. Thanh toán COD.")
                self.assertEqual(stated_delivery_address(state(sent)),
                                 "123 đường Nguyễn Trãi, phường Bến Thành, Quận 1")

    def test_slash_in_address_does_not_allow_delivery_dates(self):
        for text in ("Giao tới 14/2 nhé.", "Giao tới 14/2 lúc 8 giờ.", "Giao tới 14/2 Anh sẽ ở nhà.",
                     "Giao tới 14/02/2027 nhé."):
            with self.subTest(text=text):
                self.assertIsNone(stated_delivery_address(state(human(text))))
        self.assertEqual(stated_delivery_address(state(human("Giao tới 14/2/3 đường Lê Lợi, Quận 1 nhé."))),
                         "14/2/3 đường Lê Lợi, Quận 1")


if __name__ == "__main__":
    unittest.main()
