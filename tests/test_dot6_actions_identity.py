"""Order changes need the customer's words and happen once; a false speaker change
cannot empty the conversation; the advised product is checked against stated needs.
"""
import json
import random
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.advisor import advice_check
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.nodes.tool import _update_already_done
from ecommerce_callcenter_agent.identity.context import invalidate_private_context
from ecommerce_callcenter_agent.perception.extract import _SPEAKER_HANDOVER

RESOLVER = default_resolver()


def update_history(order_id, variant):
    return [
        AIMessage(content="", tool_calls=[{"id": "u1", "name": "order_update", "args": {
            "order_id": order_id, "action": "exchange_size", "new_variant_sku": variant}}]),
        ToolMessage(content=json.dumps({"ok": True, "data": {"status": "pickup_scheduled",
                                                             "fee_vnd": 0}}),
                    tool_call_id="u1"),
    ]


class OrderUpdateOnceTests(unittest.TestCase):
    def test_the_same_change_is_not_executed_twice(self):
        rng = random.Random(61)
        variant_products = [sku for sku, p in RESOLVER.products.items() if p.get("variants")]
        for _ in range(5):
            parent = rng.choice(variant_products)
            a, b = rng.sample(RESOLVER.variants(parent), 2)
            order = f"OD{rng.randrange(100000, 999999)}"
            state = {"messages": update_history(order, a["variant_sku"]),
                     "orchestration": {"tool_outcomes": []}, "perception": {"entities": []},
                     "call_brief": {}}
            self.assertTrue(_update_already_done(state, {
                "order_id": order, "action": "exchange_size",
                "new_variant_sku": a["variant_sku"]}))
            # Another size for the same order is another change, not a repeat.
            self.assertFalse(_update_already_done(state, {
                "order_id": order, "action": "exchange_size",
                "new_variant_sku": b["variant_sku"]}))


class SpeakerChangeEvidenceTests(unittest.TestCase):
    def test_requests_and_complaints_are_not_a_new_speaker(self):
        for text in ("vậy em đổi giúp anh nhé", "đổi xuống size m được không",
                     "chị muốn đổi địa chỉ giao", "thôi đổi sang màu đen đi em",
                     "anh nhận áo rồi mà mặc hơi rộng"):
            with self.subTest(text=text):
                self.assertIsNone(_SPEAKER_HANDOVER.search(text))

    def test_a_handover_is_a_new_speaker(self):
        for text in ("vợ anh cầm máy nói chuyện với em nhé", "mình là chồng chị ấy",
                     "em là người khác, không phải chị lúc nãy", "cháu gọi hộ bà ạ"):
            with self.subTest(text=text):
                self.assertIsNotNone(_SPEAKER_HANDOVER.search(text))

    def test_invalidation_keeps_the_current_words_visible(self):
        old = HumanMessage(content="câu cũ", id="m1",
                           additional_kwargs={"turn_id": "t1", "visibility": "private"})
        now = HumanMessage(content="câu mới", id="m2",
                           additional_kwargs={"turn_id": "t2", "visibility": "private"})
        state = {"messages": [old, now], "identity": {"input_revision": 1, "identifiers": {}},
                 "retrieval_context": {"policy": {}}, "perception": {"entities": []}}
        update = invalidate_private_context(state, "t2")
        kept = [m for m in update["messages"] if getattr(m, "id", None) == "m2"
                and getattr(m, "content", None) == "câu mới"]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].additional_kwargs["visibility"], "conversation")
        removed = [m.id for m in update["messages"] if type(m).__name__ == "RemoveMessage"]
        self.assertEqual(removed, ["m1"])


class AdviceCheckTests(unittest.TestCase):
    def test_a_product_missing_a_stated_need_is_flagged(self):
        locked = {s for s, p in RESOLVER.products.items()
                  if (p.get("attributes") or {}).get("child_safe_lock") is True}
        unlocked = [s for s, p in RESOLVER.products.items()
                    if (p.get("attributes") or {}).get("child_safe_lock") is False]
        self.assertTrue(locked and unlocked)
        state = {"call_brief": {"profile_facts": {"has_children": True}},
                 "messages": [], "orchestration": {"tool_outcomes": []},
                 "working_slots": {}, "perception": {"entities": []}}
        for sku in unlocked:
            with self.subTest(sku=sku):
                check = advice_check(state, sku)
                self.assertIsNotNone(check)
                self.assertTrue(any("child_safe_lock" in n for n in check["unmet_needs"]))
        for sku in locked:
            with self.subTest(sku=sku):
                self.assertIsNone(advice_check(state, sku))


if __name__ == "__main__":
    unittest.main()
