"""Trimming a long conversation without changing what it says.

Token count is the easy half. The half that costs something is what the model understands
afterwards: that a tool call still has its answer, that the colour the customer switched to is
the one in force, that a question they are about to answer is still on the table, and that a
price from an earlier cart is history rather than an offer.
"""
import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from ecommerce_callcenter_agent.agent.budget import (
    CONVERSATION_BUDGET_TOKENS, blocks, build_context, count_tokens,
    withhold_stale_prices,
)


def human(text, turn="t1", mid=None):
    return HumanMessage(content=text, id=mid or f"h-{turn}-{abs(hash(text)) % 9999}",
                        additional_kwargs={"turn_id": turn})


def ai(text, turn="t1", mid=None):
    return AIMessage(content=text, id=mid or f"a-{turn}-{abs(hash(text)) % 9999}",
                     additional_kwargs={"turn_id": turn})


def ai_call(call_id, name="pricing_get_quote", args=None, turn="t1", mid=None):
    return AIMessage(content="", id=mid or f"ac-{call_id}", tool_calls=[
        {"id": call_id, "name": name, "args": args or {"sku": "SKU-AP-X"},
         "type": "tool_call"}], additional_kwargs={"turn_id": turn})


def tool_result(call_id, payload, name="pricing_get_quote", mid=None, turn="t1"):
    return ToolMessage(content=json.dumps(payload, ensure_ascii=False),
                       tool_call_id=call_id, name=name, id=mid or f"t-{call_id}",
                       additional_kwargs={"turn_id": turn})


#: Varied wording on purpose. Repeated filler tokenizes at about five characters per token,
#: so a conversation built from it stays under a budget that real Vietnamese speech -- nearer
#: two characters per token -- would pass long before.
_TOPICS = ("máy lọc không khí cho phòng ngủ", "chế độ bảo hành và đổi trả hàng",
           "cách lắp đặt và thay màng lọc", "tiếng ồn khi chạy ban đêm",
           "điện năng tiêu thụ mỗi tháng", "khác biệt giữa các dòng sản phẩm",
           "thời gian giao tới nhà khách", "hình thức thanh toán khi nhận hàng",
           "mùi hương và chế độ khử khuẩn")


def _customer_line(index):
    topic = _TOPICS[index % len(_TOPICS)]
    return (f"Chị muốn hỏi kỹ hơn về {topic}, lượt thứ {index}. "
            f"Bên em tư vấn giúp chị xem {topic} thì nên lưu ý điều gì, "
            f"nhà chị đang cân nhắc và cũng muốn so sánh thêm về {topic} "
            f"so với những gì chị đọc được trước đó về {topic}.") * 3


def conversation(pairs):
    messages = []
    for index in range(pairs):
        messages.append(human(f"Khách nói câu thứ {index} " + "nội dung dài " * 40,
                              turn=f"t{index}", mid=f"h{index}"))
        messages.append(ai(f"Agent đáp câu thứ {index} " + "trả lời dài " * 40,
                           turn=f"t{index}", mid=f"a{index}"))
    return messages


class BlockingTests(unittest.TestCase):
    def test_a_tool_call_and_its_answers_form_one_block(self):
        messages = [human("Giá bao nhiêu?"), ai_call("c1"),
                    tool_result("c1", {"final_price_vnd": 4890000}), ai("Dạ 4.890.000đ.")]
        grouped = blocks(messages)
        self.assertEqual([len(b.messages) for b in grouped], [1, 2, 1])
        self.assertTrue(all(b.complete for b in grouped))

    def test_a_call_still_waiting_for_its_answer_is_an_incomplete_block(self):
        """Mid-flight. Folding it would ask a summary to describe a result that has not
        arrived, and dropping it would leave the provider an unanswered call.
        """
        grouped = blocks([human("Giá bao nhiêu?"), ai_call("c1")])
        self.assertFalse(grouped[-1].complete)

    def test_two_results_for_one_call_batch_stay_with_it(self):
        head = AIMessage(content="", id="ac", tool_calls=[
            {"id": "c1", "name": "inventory_check", "args": {}, "type": "tool_call"},
            {"id": "c2", "name": "pricing_get_quote", "args": {}, "type": "tool_call"}])
        grouped = blocks([head, tool_result("c1", {}, name="inventory_check"),
                          tool_result("c2", {})])
        self.assertEqual(len(grouped), 1)
        self.assertTrue(grouped[0].complete)


class BuildContextTests(unittest.TestCase):
    def test_a_short_conversation_is_passed_through_untouched(self):
        messages = conversation(2)
        plan = build_context(messages, {"cart": []})
        self.assertEqual(plan.messages, messages)
        self.assertEqual(plan.trimmed, [])
        self.assertFalse(plan.over_budget)

    def test_an_over_budget_history_is_trimmed_from_the_oldest_end(self):
        """Nothing stands in for what goes, so the count is reported: the prompt is told
        the history is incomplete rather than left to read a gap as the whole call.
        """
        messages = conversation(40)
        plan = build_context(messages, {"cart": []})
        self.assertTrue(plan.trimmed, "an over-budget request must shed something")
        self.assertLess(len(plan.messages), len(messages))
        self.assertFalse(plan.over_budget)
        self.assertLessEqual(plan.tokens, CONVERSATION_BUDGET_TOKENS)
        # The tail survives: a conversation with no recent turns cannot be answered.
        self.assertEqual([m.id for m in plan.messages[-4:]],
                         [m.id for m in messages[-4:]])

    def test_the_turn_being_answered_is_never_trimmed(self):
        """Even a turn old enough to be at the front of a long history stays if it is this
        one, because trimming it would ask the model to answer a message it cannot see.
        """
        messages = conversation(40)
        state = {"cart": [], "turn_id": messages[0].additional_kwargs.get("turn_id")}
        plan = build_context(messages, state)
        self.assertIn(messages[0].id, {m.id for m in plan.messages})
        self.assertEqual(plan.trimmed, [])

    def test_no_surviving_block_is_ever_half_a_tool_pair(self):
        messages = [*conversation(14), ai_call("c1", turn="t20", mid="ac1"),
                    tool_result("c1", {"ok": True}, mid="tr1"), ai("Xong.", turn="t20",
                                                                   mid="a20")]
        kept = build_context(messages, {"cart": []}, budget=200).messages
        for block in blocks([m for m in kept if not isinstance(m, SystemMessage)]):
            self.assertTrue(block.complete, f"block split: {block.ids}")


class StalePriceTests(unittest.TestCase):
    PRICED = {"sku": "SKU-AP-X", "final_price_vnd": 4890000}

    def _history(self):
        return [human("Giá máy X bao nhiêu?"), ai_call("c1"),
                tool_result("c1", self.PRICED), ai("Dạ 4.890.000đ ạ.")]

    def _state(self, cart, snapshot_cart, *, call_date="2026-10-15", on="2026-10-15"):
        # The lookup happened in an earlier turn; this turn is "t9". A result from the
        # current turn is the evidence the turn is being answered from and is left alone.
        return {"call_date": call_date, "turn_id": "t9", "cart": cart, "quote_snapshot": {
            "cart_snapshot": snapshot_cart,
            "quotes": [{"sku": "SKU-AP-X", "final_price_vnd": 4890000}],
            "quoted_on": on, "source_tool_call_ids": ["c1"], "revision": 1}}

    def test_a_live_quote_keeps_its_number_in_the_history(self):
        cart = [{"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": 1}]
        kept = withhold_stale_prices(self._history(), self._state(cart, cart))
        self.assertIn("4890000", repr(kept))

    def test_a_superseded_price_is_withheld_from_the_history_too(self):
        """The projection already refuses to report it. The number is also sitting in the
        tool message, and the model reads both -- so the second path has to agree.
        """
        cart = [{"line_id": "line-SKU-AP-Y", "sku": "SKU-AP-Y", "qty": 1}]
        snapshot_cart = [{"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": 1}]
        kept = withhold_stale_prices(self._history(), self._state(cart, snapshot_cart))
        self.assertNotIn("4890000", repr(kept))
        # The lookup itself stays on the record, which is what lets the agent say so.
        historical = json.loads(
            [m for m in kept if isinstance(m, ToolMessage)][0].content)
        self.assertTrue(historical["historical"])
        self.assertEqual(historical["tool"], "pricing_get_quote")
        self.assertEqual(historical["reason"], "cart_changed")

    def test_a_price_quoted_on_an_earlier_business_date_is_withheld(self):
        cart = [{"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": 1}]
        later = self._state(cart, cart, call_date="2026-10-24", on="2026-10-15")
        kept = withhold_stale_prices(self._history(), later)
        self.assertNotIn("4890000", repr(kept))

    def test_a_stock_level_from_an_earlier_turn_is_withheld_as_well(self):
        """Inventory answers "as of a date" exactly as pricing does, and a stale "còn 12
        cái" is the same promise to a customer as a stale price.
        """
        history = [ai_call("c7", name="inventory_check", turn="t1"),
                   tool_result("c7", {"in_stock": True, "qty": 12},
                               name="inventory_check", turn="t1")]
        kept = withhold_stale_prices(history, {"call_date": "2026-10-15", "turn_id": "t9",
                                               "cart": [], "quote_snapshot": None})
        self.assertNotIn("12", repr(kept))

    def test_a_later_identical_lookup_keeps_the_earlier_one_unchanged(self):
        """A re-quote at the same price, or a stock re-check with the same count, is not
        news: rewriting the earlier result would only change the cached history."""
        history = [ai_call("c1", name="inventory_check", turn="t1"),
                   tool_result("c1", {"sku": "SKU-AP-X", "in_stock": True, "qty": 12},
                               name="inventory_check", turn="t1"),
                   ai_call("c2", name="inventory_check", turn="t2"),
                   tool_result("c2", {"sku": "SKU-AP-X", "in_stock": True, "qty": 12},
                               name="inventory_check", turn="t2")]
        kept = withhold_stale_prices(history, {"call_date": "2026-10-15", "turn_id": "t9",
                                               "cart": [], "quote_snapshot": None})
        contents = [m.content for m in kept if isinstance(m, ToolMessage)]
        self.assertIn('"qty": 12', contents[0])        # vouched for by the later check
        self.assertIn("historical", contents[1])       # the latest still ages as before

    def test_a_later_lookup_with_a_different_figure_still_withholds_the_earlier(self):
        history = [ai_call("c1", name="inventory_check", turn="t1"),
                   tool_result("c1", {"sku": "SKU-AP-X", "in_stock": True, "qty": 12},
                               name="inventory_check", turn="t1"),
                   ai_call("c2", name="inventory_check", turn="t2"),
                   tool_result("c2", {"sku": "SKU-AP-X", "in_stock": True, "qty": 3},
                               name="inventory_check", turn="t2")]
        kept = withhold_stale_prices(history, {"call_date": "2026-10-15", "turn_id": "t9",
                                               "cart": [], "quote_snapshot": None})
        self.assertNotIn('"qty": 12', repr(kept))

    def test_this_turns_own_lookup_is_left_alone(self):
        """The turn is being answered from it, and there is nothing fresher to prefer."""
        history = [ai_call("c7", name="inventory_check", turn="t9"),
                   tool_result("c7", {"in_stock": True, "qty": 12},
                               name="inventory_check", turn="t9")]
        kept = withhold_stale_prices(history, {"call_date": "2026-10-15", "turn_id": "t9",
                                               "cart": [], "quote_snapshot": None})
        self.assertIn("12", repr(kept))

    def test_a_failed_lookup_is_not_rewritten_as_a_historical_one(self):
        """It has no number to misuse, and relabelling it would hide from the agent that
        the call did not succeed.
        """
        failure = {"ok": False, "error": {"kind": "validation",
                                          "code": "invalid_arguments"}}
        history = [ai_call("c8", turn="t1"), tool_result("c8", failure, turn="t1")]
        kept = withhold_stale_prices(history, {"call_date": "2026-10-15", "turn_id": "t9",
                                               "cart": [], "quote_snapshot": None})
        self.assertEqual(json.loads(kept[-1].content)["error"]["code"],
                         "invalid_arguments")

    def test_with_no_quote_the_assembled_context_carries_no_price(self):
        plan = build_context(self._history(), {"call_date": "2026-10-15", "turn_id": "t9",
                                               "cart": [], "quote_snapshot": None})
        self.assertNotIn("4890000", repr(plan.messages))


class SurvivalTests(unittest.TestCase):
    """What a trim must not be able to lose."""

    def _trimmed_state(self):
        from ecommerce_callcenter_agent.agent.working import observe_slots

        messages = conversation(14)
        turn = {"turn_id": "t20", "messages": [
            *messages, human("Chị lấy SKU-AP-X nhé.", turn="t20", mid="h20")],
            "perception": {"entities": [{"name": "sku", "value": "SKU-AP-X",
                                         "source_turn_id": "t20",
                                         "source_text": "lấy SKU-AP-X"},
                                        {"name": "room_area_m2", "value": 25,
                                         "source_turn_id": "t20",
                                         "source_text": "25 mét vuông"}]},
            "working_slots": {}, "confirmed_slots": {}, "cart": [],
            # A catalog result, because the cart's sku is a verified identifier rather
            # than whatever the customer said. This test is about what survives a trim,
            # so it supplies the evidence instead of asserting an unverified line.
            "tool_calls": [{"name": "catalog.search", "args": {}, "result": {
                "items": [{"sku": "SKU-AP-X", "name": "May loc khong khi AirPure X",
                           "variants": []}], "total": 1}}]}
        return {**turn, **observe_slots(turn)}

    def test_a_heavy_trim_does_not_touch_the_working_projection(self):
        """Slots, cart and pending questions are state, not history. They are the reason a
        trim is survivable at all, and they must still be there after one.
        """
        from ecommerce_callcenter_agent.agent.working import working_projection

        state = self._trimmed_state()
        plan = build_context(state["messages"], state, budget=120)
        self.assertTrue(plan.trimmed)
        projection = working_projection(state)
        self.assertEqual(projection["current_product"], "SKU-AP-X")
        self.assertEqual(projection["cart"], [{"sku": "SKU-AP-X", "qty": 1}])
        self.assertIn("room_area_m2", projection["must_not_ask_open"])

    def test_a_message_the_identity_filter_removed_is_not_put_back(self):
        """Ambiguous identity hides private turns before the budget sees them. The builder
        works from that filtered list and must never reach into state for more.
        """
        private = human("Nội dung riêng của khách đã chốt định danh", turn="t1",
                        mid="private-1")
        private.additional_kwargs["visibility"] = "private"
        allowed = [m for m in [private, human("Câu công khai", turn="t2", mid="pub-1")]
                   if m.additional_kwargs.get("visibility") != "private"]
        plan = build_context(allowed, {"cart": []})
        self.assertNotIn("private-1", [m.id for m in plan.messages])
        self.assertNotIn("Nội dung riêng", repr(plan.messages))


class GuardTests(unittest.TestCase):
    def test_a_speaker_change_takes_the_brief_with_it(self):
        from ecommerce_callcenter_agent.identity.context import invalidate_private_context

        state = {
            "messages": [],
            "call_brief": {"available": True, "profile_facts": {"budget_vnd": 5000000}},
            "identity": {"status": "resolved", "customer_ref": "C001", "identifiers": {},
                         "input_revision": 1, "checked_revision": 1, "matches": [],
                         "reason": ""},
            "retrieval_context": {"policy": {"items": [], "sources": [],
                                             "refreshed_for_turn_id": None}},
            "confirmed_slots": {}, "working_slots": {}, "pending_items": [],
            "deferred_candidates": [{"candidate_id": "private-source",
                                     "provenance": {"source_text": "PRIVATE_MARKER"}}],
        }
        update = invalidate_private_context(state, "t4")
        # The brief is the previous caller's memory compacted, so it cannot survive them.
        self.assertIsNone(update["call_brief"])
        self.assertNotIn("5000000", repr(update))
        self.assertEqual(update["deferred_candidates"], [])
        self.assertNotIn("PRIVATE_MARKER", repr(update))


class RequestBudgetTests(unittest.IsolatedAsyncioTestCase):
    """The budget is checked on the request that is actually sent."""

    async def test_a_long_session_trims_instead_of_summarising(self):
        from litellm import ModelResponse

        from ecommerce_callcenter_agent.agent.contracts import AgentRequest
        from ecommerce_callcenter_agent.agent.runtime import AgentRuntime

        folded = ("Khách đã hỏi về máy lọc không khí qua nhiều lượt, chưa chốt sản phẩm "
                  "nào và vẫn đang so sánh các lựa chọn trong tầm ngân sách.")

        class Client:
            def __init__(self):
                self.histories = []
                self.summaries = []

            async def acompletion(self, *, messages, **kwargs):
                if kwargs.get("response_format"):
                    return ModelResponse(choices=[{"message": {
                        "role": "assistant", "content": json.dumps({
                            "intent": "hoi san pham", "entities": [],
                            "uncertainties": []})}}])
                if messages[0]["content"].startswith("Bạn tóm tắt"):
                    self.summaries.append(messages)
                    return ModelResponse(choices=[{"message": {
                        "role": "assistant", "content": folded}}])
                self.histories.append(messages)
                return ModelResponse(choices=[{"message": {
                    "role": "assistant", "content": "Dạ em ghi nhận ạ."}}])

        client = Client()
        runtime = AgentRuntime(client, turn_timeout=180)
        for index in range(18):
            response = await runtime.run(AgentRequest(
                session_id="long", turn_id=f"turn-{index}", message=_customer_line(index),
                channel="web_chat", call_date="2026-10-20", identifiers={}))
            self.assertEqual(response.status, "completed")

        self.assertFalse(client.summaries, "no node summarises a conversation any more")
        state = (await runtime.graph.aget_state(
            {"configurable": {"thread_id": "long"}})).values
        self.assertNotIn("conversation_summary", state)

        last = client.histories[-1]
        self.assertNotIn(folded, "".join(m["content"] for m in last
                                         if m["role"] == "system"))
        # The conversation part is trimmed to fit; the whole request is larger than that
        # budget because the system prompt and the data block are charged separately.
        conversation_part = [m for m in last if m["role"] != "system"]
        self.assertLessEqual(count_tokens(conversation_part), CONVERSATION_BUDGET_TOKENS)


if __name__ == "__main__":
    unittest.main()
