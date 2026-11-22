"""Carry-over (``facts_used``) is credited when the agent uses what memory holds, and only then.

Written per kind of situation: a remembered coded fact said in other words, a fact recalled
as said before, a fact the customer has just repeated, a topic with no remembered value.
Also the memory writes that fed wrong facts into the next call.
"""
import asyncio
import unittest
from datetime import date

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.checkout import stated_delivery_address
from ecommerce_callcenter_agent.agent.memory import delivery_area_of, quote_candidates
from ecommerce_callcenter_agent.evaluation.annotation import RuleAnnotator
from ecommerce_callcenter_agent.evaluation.speech_rules import extract_claims
from ecommerce_callcenter_agent.memory.sources import TurnSource

HUSBAND = {"key": "can hoi chong", "label": "cần hỏi chồng"}


def used(agent, customer, facts, tool_calls=()):
    result = asyncio.run(RuleAnnotator().annotate(
        agent_text=agent, customer_text=customer, history=[],
        prior_facts=[{"key": k, "value": v} for k, v in facts.items()],
        tool_calls=list(tool_calls)))
    return result.facts_used


class CodedFactTests(unittest.TestCase):
    def test_a_blocker_said_in_other_words_is_used(self):
        self.assertEqual(used(
            "Dạ lần trước em tư vấn máy lọc không khí cho chị, chị hẹn về hỏi chồng rồi quyết định ạ.",
            "Alo em, chị gọi lại về cái máy hôm trước.", {"blocker": HUSBAND}), ["blocker"])

    def test_an_objection_brought_back_by_the_agent_is_used(self):
        self.assertEqual(used(
            "Dạ em chào chị, lần trước chị chưa nhận được cuộc gọi lại, em xin lỗi và đã ghi nhận lại lịch.",
            "Alo em ơi.", {"objection": "chua_nhan_callback"}), ["objection"])

    def test_answering_a_complaint_repeated_in_other_words_needs_no_memory(self):
        # The customer raised it again this turn; replying to it shows no carried fact.
        self.assertEqual(used(
            "Dạ em xin lỗi chị vì chị chưa nhận được cuộc gọi lại, em ghi nhận lại lịch ngay hôm nay.",
            "Chị đợi mấy hôm mà chẳng thấy ai liên hệ.", {"objection": "chua_nhan_callback"}), [])

    def test_a_different_blocker_is_not_this_one(self):
        self.assertEqual(used(
            "Dạ lần trước chị cần so sánh giá với bên khác đúng không ạ?",
            "Chị gọi lại về cái máy hôm trước.", {"blocker": HUSBAND}), [])

    def test_no_mention_is_not_used(self):
        self.assertEqual(used("Dạ máy hôm nay giá 3.290.000đ ạ.", "Giá bao nhiêu em?",
                              {"blocker": HUSBAND}), [])


class RecallTests(unittest.TestCase):
    def test_a_quote_recalled_from_the_earlier_call(self):
        self.assertEqual(used(
            "Dạ quạt em báo anh hôm 3/11 là 2.150.000đ, hôm nay vẫn 2.150.000đ ạ.",
            "e oi hom truoc a hoi cai may do", {"price_quoted_vnd": 2150000}),
            ["price_quoted_vnd"])

    def test_echoing_what_the_customer_just_said_is_not_memory(self):
        self.assertEqual(used("Dạ chị cứ bàn với gia đình rồi nhắn em ạ.",
                              "Để chị bàn với gia đình cuối tuần nhé.",
                              {"blocker": {"key": "can hoi nguoi nha", "label": "cần hỏi người nhà"}}),
                         [])
        self.assertEqual(used("Dạ size 41 hôm nay vẫn 980.000đ ạ.",
                              "Anh hỏi lại đôi size bốn mươi mốt nhé.", {"size": "41"}), [])

    def test_recalling_it_while_the_customer_repeats_it_still_counts(self):
        self.assertEqual(used("Dạ lần trước chị có hẹn về hỏi chồng, giờ anh nhà đồng ý rồi ạ?",
                              "Chồng chị ok rồi em.", {"blocker": HUSBAND}), ["blocker"])

    def test_a_tool_argument_counts_whatever_the_customer_said(self):
        self.assertEqual(used("Dạ em tra rồi ạ.", "Đơn OD123456 của chị sao rồi?",
                              {"order_id": "OD123456"},
                              [{"name": "order.status", "args": {"order_id": "OD123456"}}]),
                         ["order_id"])


class ClaimFieldTests(unittest.TestCase):
    def test_a_quote_dated_after_the_verb(self):
        got = [(c["field"], c["value"]) for c in extract_claims(
            "Quạt em báo anh hôm 3/11 là 2.150.000đ, hôm nay vẫn 2.150.000đ ạ.")]
        self.assertIn(("previous_price_vnd", 2150000), got)
        self.assertIn(("price_vnd", 2150000), got)

    def test_todays_quote_is_not_a_recall(self):
        self.assertEqual([(c["field"], c["value"]) for c in extract_claims(
            "Em báo chị giá hôm nay là 3.150.000đ.")], [("price_vnd", 3150000)])


class MemoryWriteTests(unittest.TestCase):
    def test_a_clause_after_a_comma_is_not_an_address(self):
        text = "Báo anh phí giao tới Quận 3 luôn nha, để anh tính tiền."
        address = stated_delivery_address({"messages": [HumanMessage(content=text)]})
        self.assertFalse(address and delivery_area_of(address)
                         and "để" in str(delivery_area_of(address)))

    def test_a_full_address_still_gives_the_area(self):
        address = stated_delivery_address({"messages": [HumanMessage(
            content="Giao về số 7 ngõ 15 Tây Sơn, Đống Đa, Hà Nội, chị nhận giờ hành chính nhé.")]})
        self.assertEqual(delivery_area_of(address), {"province": "Hà Nội", "district": "Đống Đa"})

    @staticmethod
    def quote_state(sku, promos):
        return {
            "session_id": "s", "turn_id": "t1", "call_date": "2026-10-15",
            "final_response": "Giá 690000 đồng ạ.",
            "messages": [HumanMessage(content="Màng lọc giá bao nhiêu?",
                                      additional_kwargs={"turn_id": "t1"})],
            "perception": {"entities": []}, "orchestration": {"tool_outcomes": []},
            "tool_calls": [{"name": "pricing.get_quote", "id": "q1", "args": {"sku": sku},
                            "result": {"sku": sku, "final_price_vnd": 690000,
                                       "applied_promos": promos}}],
        }

    def test_an_accessory_quote_is_not_the_product_interest(self):
        candidates = quote_candidates(self.quote_state("SKU-AP-FLT-X", []),
                                      TurnSource("s", "t1", date(2026, 10, 15)))
        self.assertFalse([c for c in candidates if c.canonical_key == "need.product_interest"])

    def test_a_zero_value_promotion_is_not_the_quoted_code(self):
        candidates = quote_candidates(
            self.quote_state("SKU-AP-FLT-X", [{"promo_code": "FREE-COD", "type": "freecod",
                                               "discount_vnd": 0}]),
            TurnSource("s", "t1", date(2026, 10, 15)))
        quote = next(c for c in candidates if c.target == "quote")
        self.assertIsNone(quote.payload["promo_code"])
        self.assertEqual(quote.payload["promo_conditions"]["applied_promos"], ["FREE-COD"])


class OrdinarySpeechIsNotACodeTests(unittest.TestCase):
    """Everyday agent sentences must not read as a remembered blocker or objection."""

    def test_topic_words_are_not_the_objection(self):
        import re
        from ecommerce_callcenter_agent.evaluation.speech_rules import normalize
        from ecommerce_callcenter_agent.perception.entity_schema import CODE_SPEECH
        for text in ("Em đặt đơn cho chị luôn nhé.", "Em xác nhận đơn cho chị rồi ạ.",
                     "Em kiểm tra lại giúp chị ngay ạ.", "Chị quyết định lấy màu đen đúng không ạ?",
                     "Máy bảo hành 24 tháng ạ.", "Máy có chế độ chống ồn, anh hỏi thêm gì không ạ?",
                     "Anh gọi lại sau cũng được ạ.", "Vỏ máy bằng nhựa ABS ạ.",
                     "Đặt hơn hai máy thì được giảm ạ."):
            for code, pattern in CODE_SPEECH.items():
                with self.subTest(text=text, code=code):
                    self.assertIsNone(re.search(pattern, normalize(text)))

    def test_the_objection_itself_is_recognised(self):
        import re
        from ecommerce_callcenter_agent.evaluation.speech_rules import normalize
        from ecommerce_callcenter_agent.perception.entity_schema import CODE_SPEECH
        for code, text in (("dat_qua", "Dạ máy đắt hơn một chút vì có màng HEPA ạ."),
                           ("can hoi chong", "Anh nhà đồng ý rồi đúng không chị?"),
                           ("can hoi vo", "Anh cứ hỏi ý kiến vợ rồi báo em nhé."),
                           ("cho_xac_minh", "Lần trước mình đang chờ xác minh thông số đó ạ."),
                           ("chua_nhan_callback", "Em xin lỗi đã để chị phải chờ cuộc gọi lại."),
                           ("chua_ro_bao_hanh", "Mốc tính bảo hành là từ ngày nhận hàng ạ."),
                           ("vuot ngan sach", "Máy hơi vượt ngân sách chị tính một chút.")):
            with self.subTest(code=code):
                self.assertIsNotNone(re.search(CODE_SPEECH[code], normalize(text)))

    def test_this_turns_own_work_is_not_a_recall(self):
        import re
        from ecommerce_callcenter_agent.evaluation.annotation import _RECALL
        from ecommerce_callcenter_agent.evaluation.speech_rules import normalize
        self.assertIsNone(re.search(_RECALL, normalize("Em đã ghi nhận địa chỉ giao của chị rồi ạ.")))
        self.assertIsNone(re.search(_RECALL, normalize("Chị hẹn em giờ nào tiện ạ?")))
        self.assertIsNotNone(re.search(_RECALL, normalize("Lần trước chị có hẹn về hỏi chồng ạ.")))

    def test_a_place_name_after_a_comma_stays_in_the_address(self):
        address = stated_delivery_address({"messages": [HumanMessage(
            content="Giao về 12 Trần Phú, Giá Rai, Bạc Liêu nhé.")]})
        self.assertEqual(delivery_area_of(address), {"province": "Bạc Liêu", "district": "Giá Rai"})


if __name__ == "__main__":
    unittest.main()
