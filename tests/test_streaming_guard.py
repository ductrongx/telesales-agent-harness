"""The per-sentence guards: the same checks as the whole-reply path, one sentence at a time."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, ToolMessage

from ecommerce_callcenter_agent.agent import streaming
from ecommerce_callcenter_agent.agent.streaming import (
    SAFE_LINES, check_sentence, render_sentence, stream_allowed,
)
from tests.test_turn_contracts import conversation


def base_state(*messages):
    state = conversation(("c", "Máy lọc không khí này giá bao nhiêu em?"))
    state["messages"] = [*state["messages"], *messages]
    state.update(call_brief={"is_returning": False}, cart=[], working_slots={},
                 perception={"entities": []})
    return state


def with_quote(price=4890000):
    return [AIMessage(content="", tool_calls=[{"id": "q1", "name": "pricing_get_quote",
                                               "args": {"sku": "SKU-AP-X"}}],
                      additional_kwargs={"turn_id": "t1"}),
            ToolMessage(content=json.dumps({"ok": True, "data": {
                "sku": "SKU-AP-X", "final_price_vnd": price, "applied_promos": []}}),
                tool_call_id="q1", additional_kwargs={"turn_id": "t1"})]


class CheckSentenceTests(unittest.TestCase):
    def test_a_price_with_no_tool_result_is_a_price_claim(self):
        self.assertEqual(check_sentence("Dạ máy này giá 4.890.000đ ạ.", base_state()),
                         "price_claim")

    def test_the_same_price_with_a_tool_result_passes(self):
        self.assertIsNone(check_sentence("Dạ máy này giá 4.890.000đ ạ.",
                                         base_state(*with_quote())))

    def test_a_created_order_with_no_order_create_is_a_state_claim(self):
        self.assertEqual(check_sentence("Dạ đơn hàng đã được tạo rồi ạ.", base_state()),
                         "state_claim")

    def test_asking_again_for_a_known_slot_is_an_ask(self):
        state = base_state()
        state["call_brief"] = {"is_returning": True, "must_not_ask": ["room_area_m2"]}
        self.assertEqual(
            check_sentence("Phòng nhà mình rộng bao nhiêu mét vuông ạ?", state), "ask")

    def test_an_ordinary_sentence_passes(self):
        self.assertIsNone(check_sentence("Dạ em chào chị ạ.", base_state()))

    def test_talking_about_the_system_is_internal(self):
        self.assertEqual(check_sentence("Dạ hệ thống CRM của em báo vậy ạ.", base_state()),
                         "internal")


class SafeLineTests(unittest.TestCase):
    def test_every_kind_has_an_entry_and_the_money_one_apologises_for_the_price(self):
        self.assertEqual(set(SAFE_LINES),
                         {"price_claim", "policy_claim", "state_claim", "ask", "internal"})
        self.assertIn("giá", SAFE_LINES["price_claim"])
        self.assertIsNone(SAFE_LINES["ask"])


class RenderTests(unittest.TestCase):
    def test_style_is_normalised_for_one_sentence(self):
        self.assertEqual(render_sentence("**Dạ** giá 4.890.000 đồng ạ.", base_state())[-1], ".")
        self.assertNotIn("**", render_sentence("**Dạ** giá rẻ ạ.", base_state()))
        self.assertIn("4.890.000đ", render_sentence("Giá 4.890.000 đồng ạ.", base_state()))


class StreamAllowedTests(unittest.TestCase):
    def test_off_by_default(self):
        with patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop(streaming.STREAM_ENV, None)
            self.assertFalse(stream_allowed(base_state(), SimpleNamespace(final_continuation=False)))

    def test_on_with_the_flag(self):
        with patch.dict("os.environ", {streaming.STREAM_ENV: "1"}):
            self.assertTrue(streaming.enabled())
            self.assertTrue(stream_allowed(base_state(), SimpleNamespace(final_continuation=False)))

    def test_never_for_a_continuation(self):
        with patch.dict("os.environ", {streaming.STREAM_ENV: "1"}):
            self.assertFalse(stream_allowed(base_state(), SimpleNamespace(final_continuation=True)))

    def test_a_required_transfer_no_longer_turns_streaming_off(self):
        """The host makes that transfer now, and the reply that follows is an ordinary one."""
        with patch.dict("os.environ", {streaming.STREAM_ENV: "1"}), patch(
                "ecommerce_callcenter_agent.agent.turn_kind.classify_turn",
                return_value={"handoff": {"verdict": "required"}}):
            self.assertTrue(stream_allowed(base_state(), SimpleNamespace(final_continuation=False)))


if __name__ == "__main__":
    unittest.main()
