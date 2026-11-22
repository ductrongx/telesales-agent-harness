"""The per-sentence guards: the same checks as the whole-reply path, one sentence at a time."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, ToolMessage

from ecommerce_callcenter_agent.agent import streaming
from ecommerce_callcenter_agent.agent.streaming import (
    check_sentence, render_sentence, stream_allowed,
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

    def test_a_tool_call_written_as_text_is_never_sent(self):
        for fragment in ('<｜｜DSML｜｜ invoke name="order_status">',
                         '2026-10-19</｜｜DSML｜｜ parameter>', '<tool_call>{"name": "x"}'):
            with self.subTest(fragment=fragment):
                self.assertEqual(check_sentence(fragment, base_state()), "tool_markup")

    def test_a_less_than_sign_in_prose_is_not_markup(self):
        self.assertIsNone(check_sentence("Dạ phòng dưới 20m2 thì < 25m2 là đủ ạ.", base_state()))

    def test_talking_about_the_system_is_internal(self):
        self.assertEqual(check_sentence("Dạ hệ thống CRM của em báo vậy ạ.", base_state()),
                         "internal")


class RenderTests(unittest.TestCase):
    def test_style_is_normalised_for_one_sentence(self):
        self.assertEqual(render_sentence("**Dạ** giá 4.890.000 đồng ạ.", base_state())[-1], ".")
        self.assertNotIn("**", render_sentence("**Dạ** giá rẻ ạ.", base_state()))
        self.assertIn("4.890.000đ", render_sentence("Giá 4.890.000 đồng ạ.", base_state()))


class StreamAllowedTests(unittest.TestCase):
    def test_every_customer_turn_is_streamed(self):
        self.assertTrue(stream_allowed(base_state(), SimpleNamespace(final_continuation=False)))

    def test_never_for_a_continuation(self):
        self.assertFalse(stream_allowed(base_state(), SimpleNamespace(final_continuation=True)))

    def test_a_required_transfer_no_longer_turns_streaming_off(self):
        """The host makes that transfer now, and the reply that follows is an ordinary one."""
        with patch("ecommerce_callcenter_agent.agent.turn_kind.classify_turn",
                   return_value={"handoff": {"verdict": "required"}}):
            self.assertTrue(stream_allowed(base_state(), SimpleNamespace(final_continuation=False)))


class WholeResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_provider_that_returns_the_whole_reply_is_handled_unstreamed(self):
        """A fallback model may answer a streamed request at once: nothing is sent early."""
        from litellm import ModelResponse

        from ecommerce_callcenter_agent.agent.streaming import stream_completion

        whole = ModelResponse(choices=[{"message": {"role": "assistant", "content": "Dạ có ạ."}}])

        class Client:
            async def acompletion(self, **kwargs):
                return whole

        sent = []
        context = SimpleNamespace(client=Client(), model="fast", final_continuation=False)
        response, delivered = await stream_completion(
            base_state(), context, [{"role": "user", "content": "x"}], {}, writer=sent.append)
        self.assertIs(response, whole)
        self.assertIsNone(delivered)
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
