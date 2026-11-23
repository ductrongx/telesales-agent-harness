"""The rules read the customer's words in canonical form, on chat and on the hotline.

Regression for the 2026-11-22 BTC latency audit: "co giam k" (chat teencode) and
"xiao mi bốn pờ rô giá bao nhiêu" (hotline ASR) were read raw, so the host did not
prefetch the quote and the model needed extra rounds to find the product and its price.
"""
import unittest

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.normalize import normalize
from ecommerce_callcenter_agent.perception.pipeline import prepare_text


def canonical(text: str, *, spoken: bool) -> str:
    return prepare_text(text, source="audio" if spoken else "chat", vault=PIIVault(),
                        call_date="2026-10-15")[1]


class ChatTeencodeTests(unittest.TestCase):
    def test_short_forms_are_expanded(self):
        self.assertEqual(normalize("sp nay hk v shop"), "sản phẩm này không vậy shop")
        self.assertEqual(normalize("mua j"), "mua gì")


class HotlineTranscriptTests(unittest.TestCase):
    def test_a_spoken_model_name_resolves_to_its_product(self):
        text = canonical("a lô cho anh hỏi máy lọc không khí xiao mi bốn pờ rô giá bao nhiêu",
                         spoken=True)
        self.assertIn("Xiaomi Smart 4 Pro", text)
        self.assertEqual({sku for _, sku in product_mentions(text)}, {"SKU-XM-4P"})

    def test_spoken_money_is_written_out(self):
        self.assertIn("500000", canonical("đang giảm năm trăm nghìn đúng không", spoken=True))


class RulesReadCanonicalTests(unittest.TestCase):
    def state(self, text: str, *, spoken: bool) -> dict:
        message = HumanMessage(content=text, additional_kwargs={
            "turn_id": "t1", "canonical": canonical(text, spoken=spoken)})
        return {"turn_id": "t1", "call_date": "2026-10-15", "messages": [message],
                "perception": {"entities": []}, "working_slots": {}, "cart": [],
                "orchestration": {"tool_outcomes": []}, "call_brief": {}}

    def test_the_rules_get_the_canonical_words_and_the_message_keeps_the_original(self):
        state = self.state("sp nay con hang ko", spoken=False)
        self.assertEqual(current_customer_message(state), "sản phẩm này còn hàng không")
        self.assertEqual(state["messages"][0].content, "sp nay con hang ko")

    def test_a_spoken_product_name_prefetches_its_quote(self):
        state = self.state("a lô cho anh hỏi máy lọc không khí xiao mi bốn pờ rô giá bao nhiêu",
                           spoken=True)
        calls = {(call["name"], call["args"].get("sku")) for call in prefetch_plan(state)}
        self.assertIn(("pricing_get_quote", "SKU-XM-4P"), calls)
        self.assertIn(("inventory_check", "SKU-XM-4P"), calls)


if __name__ == "__main__":
    unittest.main()
