"""Agent faults found on the public team set, 2026-11-17: each test is one kind of fault."""
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent import checkout
from ecommerce_callcenter_agent.agent.checkout import _still_asking, stated_delivery_address
from ecommerce_callcenter_agent.agent.verifier import drop_unsupported


def said(*texts):
    return {"messages": [HumanMessage(content=text) for text in texts]}


class HypotheticalPolicyDatesTests(unittest.TestCase):
    """A deadline worked out from the dates of the question is not an invented date."""

    def state(self):
        call = AIMessage(content="", tool_calls=[{
            "id": "p1", "name": "policy_search",
            "args": {"query": "đơn tạo 1/10 nhận 3/10 đến 16/10 còn hạn đổi không",
                     "order_created_at": "2026-10-01", "received_at": "2026-10-03"}}])
        return {"messages": [HumanMessage(content="x"), call,
                             ToolMessage(content='{"ok": true, "data": {}}', tool_call_id="p1")],
                "retrieval_context": {"policy": {"items": [{"content":
                    "Khách được đổi hoặc trả trong vòng 7 ngày kể từ ngày nhận hàng."}]}}}

    def test_the_answer_with_the_computed_deadline_is_kept(self):
        reply = ("Đơn tạo 01/10 áp dụng chính sách mới, hạn đổi 7 ngày từ ngày nhận 03/10, "
                 "tức là hết hạn ngày 10/10; đến 16/10 là đã quá hạn ạ.")
        kept, missing = drop_unsupported(reply, self.state())
        self.assertEqual(missing, [])
        self.assertEqual(kept, reply)

    def test_a_promotion_date_still_needs_a_shop_source(self):
        _, missing = drop_unsupported("Ưu đãi tặng quà áp dụng đến hết 16/10 ạ.", self.state())
        self.assertEqual([claim.key for claim in missing], ["date:1610"])

    def test_a_date_from_nowhere_is_still_dropped(self):
        _, missing = drop_unsupported("Hạn đổi của chị đến hết 20/10 ạ.", self.state())
        self.assertEqual([claim.key for claim in missing], ["date:2010"])


class StillAskingTests(unittest.TestCase):
    """A yes that still asks a condition of the order is not the decision yet."""

    def test_a_condition_question_without_an_order_word_waits(self):
        text = ("Vâng, chị xác nhận giao về 25 Nguyễn Xí nhé. Được miễn phí vận chuyển nếu "
                "tạo đơn trước ngày 5/11 chứ em?")
        self.assertTrue(_still_asking(said(text), "Vâng, chị xác nhận giao về 25 Nguyễn Xí"))
        self.assertTrue(_still_asking(said("Ừ được, nhưng nếu đặt hôm nay thì có quà không em?"),
                                      "Ừ được"))

    def test_an_explicit_order_with_a_question_still_orders(self):
        for text, quoted in (("Ok em lên đơn nha, khi nào giao em?", "Ok em lên đơn nha"),
                             ("Ừ chốt đơn luôn nhé, có được miễn phí ship không em?", "chốt đơn luôn"),
                             ("Dạ đồng ý, em lên đơn giúp chị.", "em lên đơn giúp chị")):
            with self.subTest(text=text):
                self.assertFalse(_still_asking(said(text), quoted))


class StatedAddressTests(unittest.TestCase):
    def test_a_digit_by_digit_house_number_and_a_lead_in(self):
        self.assertEqual(stated_delivery_address(said(
            "Địa chỉ giao hiện tại của chị là hai sáu Trần Duy Hưng, Cầu Giấy, Hà Nội nhé.")),
            "26 Trần Duy Hưng, Cầu Giấy, Hà Nội")

    def test_a_later_short_form_means_the_full_address(self):
        self.assertEqual(stated_delivery_address(said(
            "Địa chỉ giao của chị là hai sáu Trần Duy Hưng, Cầu Giấy, Hà Nội nhé.",
            "Chị xác nhận đặt máy, giao về hai sáu Trần Duy Hưng và chuyển khoản nhé.")),
            "26 Trần Duy Hưng, Cầu Giấy, Hà Nội")

    def test_unchanged_cases(self):
        self.assertEqual(stated_delivery_address(said(
            "Gửi về bốn mươi hai Lý Thường Kiệt, Quận 10 nhé")), "42 Lý Thường Kiệt, Quận 10")
        self.assertIsNone(stated_delivery_address(said("Giao về địa chỉ cũ nhé")))


class RememberedVariantTests(unittest.TestCase):
    """A colour the agent quoted, remembered from a tool result, is not the customer's choice."""

    def state(self, source_kind):
        return {"messages": [HumanMessage(content="Anh lấy size 43 nhé")],
                "call_brief": {"profile_facts": {
                    "color": {"value": "XAM", "source_kind": source_kind}}}}

    def check(self, source_kind):
        variant = {"size": "43", "color": "XAM"}
        variants = [{"size": "43", "color": "XAM", "stock": 3},
                    {"size": "43", "color": "DEN", "stock": 2}]
        resolver = type("R", (), {"variant": lambda self, sku: variant,
                                  "parent_of": lambda self, sku: "SKU-P",
                                  "variants": lambda self, parent: variants})()
        with patch.object(checkout, "default_resolver", return_value=resolver), \
                patch.object(checkout, "_slot_value", return_value=None), \
                patch.object(checkout, "_latest_entity",
                             side_effect=lambda state, name: "43" if name == "size" else None):
            return checkout.unstated_attributes(self.state(source_kind), "SKU-P-43-XAM")

    def test_a_tool_result_colour_is_not_a_choice(self):
        self.assertEqual(self.check("tool_result"), ["color"])

    def test_the_customers_own_colour_is(self):
        self.assertEqual(self.check("customer_utterance"), [])


if __name__ == "__main__":
    unittest.main()


class SpokenNoIsNotAPhoneTests(unittest.TestCase):
    """"điện thoại không em?" asks a question; it is not a phone number starting with 0."""

    def test_the_question_word_survives_and_a_real_number_is_still_hidden(self):
        from ecommerce_callcenter_agent.guardrails.pii import PIIVault
        from ecommerce_callcenter_agent.perception.audio_text import protect_audio_text

        vault = PIIVault()
        self.assertEqual(protect_audio_text("Máy có kết nối điện thoại không em?", vault),
                         "Máy có kết nối điện thoại không em?")
        self.assertEqual(protect_audio_text("Giá vẫn vậy phải không em?", vault),
                         "Giá vẫn vậy phải không em?")
        masked = protect_audio_text("Số điện thoại là không chín không một hai ba bốn năm sáu bảy",
                                    vault)
        self.assertNotIn("chín", masked)
        self.assertIn("[[PHONE_", masked)
