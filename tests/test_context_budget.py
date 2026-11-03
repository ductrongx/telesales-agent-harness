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
    CONVERSATION_BUDGET_TOKENS, SUMMARY_MAX_CHARS, blocks, build_context, count_tokens,
    summary_plan, summary_rejection, withhold_stale_prices,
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


class SummaryPlanTests(unittest.TestCase):
    def test_a_short_history_is_not_folded_at_all(self):
        self.assertEqual(summary_plan(conversation(2), []).foldable, ())

    def test_a_long_history_folds_the_oldest_blocks_and_keeps_the_recent_ones(self):
        messages = conversation(14)
        plan = summary_plan(messages, [])
        self.assertTrue(plan.foldable)
        folded = set(plan.covers)
        # The last four blocks are the turn being answered and are never folded.
        self.assertEqual(folded & {m.id for m in messages[-4:]}, set())
        self.assertIn("Khách nói câu thứ 0", plan.source_text)

    def test_blocks_already_folded_are_not_folded_again(self):
        messages = conversation(14)
        first = summary_plan(messages, [])
        second = summary_plan(messages, first.covers)
        self.assertEqual(set(first.covers) & set(second.covers), set())

    def test_an_unanswered_call_is_left_out_of_the_fold(self):
        """Placed in the middle on purpose: in the recent tail it would be spared anyway,
        and the rule being checked is that an incomplete block is never folded.
        """
        messages = [*conversation(8), ai_call("c9", turn="t50", mid="ac9"),
                    *conversation(8)]
        plan = summary_plan(messages, [])
        self.assertTrue(plan.foldable)
        self.assertNotIn("ac9", plan.covers)


class SummaryValidationTests(unittest.TestCase):
    def _plan(self):
        return summary_plan(conversation(14), [])

    def test_a_faithful_summary_is_accepted(self):
        plan = self._plan()
        self.assertIsNone(summary_rejection(
            "Khách trao đổi về sản phẩm trong nhiều lượt, chưa chốt điều gì cụ thể.", plan))

    def test_a_summary_that_invents_a_number_is_refused(self):
        """The one place a model folding a conversation could launder a figure nobody
        quoted into something the agent later treats as established.
        """
        plan = self._plan()
        self.assertEqual(
            summary_rejection("Khách đã đồng ý mức giá 4.890.000đ cho máy lọc.", plan),
            "summary_has_unsourced_numbers")

    def test_a_number_that_was_said_may_be_repeated(self):
        plan = summary_plan([*conversation(14),
                             human("Ngân sách của chị 5000000 đồng", turn="tx", mid="hx")],
                            [])
        self.assertIsNone(summary_rejection(
            "Khách cho biết ngân sách khoảng 5000000 đồng và vẫn đang cân nhắc.", plan))

    def test_a_summary_outside_the_episode_bound_is_refused(self):
        plan = self._plan()
        self.assertEqual(summary_rejection("Ngắn", plan), "summary_too_short")
        self.assertEqual(summary_rejection("dài " * SUMMARY_MAX_CHARS, plan),
                         "summary_too_long")


class SummariseNodeTests(unittest.IsolatedAsyncioTestCase):
    """What the node records when a fold does not work out."""

    @staticmethod
    def _runtime(behaviour):
        from types import SimpleNamespace

        from litellm import ModelResponse

        class Client:
            async def acompletion(self, **kwargs):
                if isinstance(behaviour, Exception):
                    raise behaviour
                return ModelResponse(choices=[{"message": {
                    "role": "assistant", "content": behaviour}}])

        return SimpleNamespace(context=SimpleNamespace(client=Client(), model="fast"))

    async def _run(self, behaviour, covers=()):
        from ecommerce_callcenter_agent.agent.nodes.summarise import summarise_node

        state = {"turn_id": "t20", "messages": conversation(14),
                 "summary_meta": {"covers": list(covers), "updated_at_turn_id": "t19",
                                  "status": "current"}}
        return await summarise_node(state, self._runtime(behaviour))

    async def test_a_sound_summary_records_the_text_and_its_source_range(self):
        patch = await self._run("Khách trao đổi qua nhiều lượt và vẫn đang cân nhắc.")
        self.assertEqual(patch["summary_meta"]["status"], "current")
        self.assertTrue(patch["summary_meta"]["covers"])
        self.assertIn("cân nhắc", patch["conversation_summary"])

    async def test_a_model_failure_marks_nothing_as_folded(self):
        """The decisive one. If a failed fold still marked blocks covered, the context
        builder would drop turns that no summary preserved.
        """
        patch = await self._run(RuntimeError("provider down"), covers=["h0"])
        self.assertNotIn("conversation_summary", patch)
        self.assertEqual(patch["summary_meta"]["covers"], ["h0"])
        self.assertEqual(patch["summary_meta"]["status"], "failed")
        self.assertIn("summary_call_failed", patch["summary_meta"]["reason"])

    async def test_an_invented_number_marks_nothing_as_folded_either(self):
        patch = await self._run("Khách đã đồng ý mua với giá 7.777.777đ ngay trong cuộc gọi.")
        self.assertNotIn("conversation_summary", patch)
        self.assertEqual(patch["summary_meta"]["covers"], [])
        self.assertEqual(patch["summary_meta"]["reason"],
                         "summary_has_unsourced_numbers")

    async def test_a_short_history_asks_the_model_for_nothing(self):
        from ecommerce_callcenter_agent.agent.nodes.summarise import summarise_node

        state = {"turn_id": "t2", "messages": conversation(2), "summary_meta": None}
        self.assertEqual(await summarise_node(state, self._runtime("khong duoc goi")), {})


class BuildContextTests(unittest.TestCase):
    def test_a_short_conversation_is_passed_through_untouched(self):
        messages = conversation(2)
        plan = build_context(messages, {"cart": []})
        self.assertEqual(plan.messages, messages)
        self.assertEqual(plan.dropped, [])
        self.assertFalse(plan.over_budget)

    def test_folded_blocks_are_replaced_by_the_summary(self):
        messages = conversation(14)
        covers = summary_plan(messages, []).covers
        state = {"cart": [], "conversation_summary": "Khách đã trao đổi nhiều lượt.",
                 "summary_meta": {"covers": covers, "updated_at_turn_id": "t13",
                                  "status": "current"}}
        plan = build_context(messages, state)
        self.assertEqual(sorted(plan.dropped), sorted(covers))
        self.assertIsInstance(plan.messages[0], SystemMessage)
        self.assertIn("Khách đã trao đổi nhiều lượt.", plan.messages[0].content)
        self.assertEqual({m.id for m in plan.messages[1:]} & set(covers), set())
        self.assertLess(plan.tokens, count_tokens(
            [{"role": "user", "content": " ".join(str(m.content) for m in messages)}]))

    def test_a_failed_summary_keeps_every_turn_and_reports_the_overflow(self):
        """Nothing is marked folded, so nothing may be dropped. The request goes out long
        and the overflow is stated rather than paid for with lost turns.
        """
        messages = conversation(40)
        state = {"cart": [], "conversation_summary": "",
                 "summary_meta": {"covers": [], "updated_at_turn_id": "t1",
                                  "status": "failed", "reason": "summary_call_failed"}}
        plan = build_context(messages, state)
        self.assertEqual(plan.dropped, [])
        self.assertEqual(len(plan.messages), len(messages))
        self.assertTrue(plan.over_budget)
        self.assertGreater(plan.tokens, CONVERSATION_BUDGET_TOKENS)

    def test_a_summary_with_no_source_range_is_not_shown_as_context(self):
        messages = conversation(2)
        plan = build_context(messages, {"cart": [], "conversation_summary": "Có tóm tắt.",
                                        "summary_meta": {"covers": []}})
        self.assertNotIn("Có tóm tắt.", repr(plan.messages))

    def test_no_surviving_block_is_ever_half_a_tool_pair(self):
        messages = [*conversation(14), ai_call("c1", turn="t20", mid="ac1"),
                    tool_result("c1", {"ok": True}, mid="tr1"), ai("Xong.", turn="t20",
                                                                   mid="a20")]
        covers = summary_plan(messages, []).covers
        state = {"cart": [], "conversation_summary": "Đã trao đổi nhiều lượt.",
                 "summary_meta": {"covers": covers, "status": "current",
                                  "updated_at_turn_id": "t20"}}
        kept = build_context(messages, state).messages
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

    def _folded_state(self):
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
            "working_slots": {}, "confirmed_slots": {}, "cart": []}
        state = {**turn, **observe_slots(turn)}
        state["conversation_summary"] = "Khách đã trao đổi nhiều lượt về sản phẩm."
        state["summary_meta"] = {"covers": summary_plan(messages, []).covers,
                                 "updated_at_turn_id": "t20", "status": "current"}
        return state

    def test_a_heavy_fold_does_not_touch_the_working_projection(self):
        """Slots, cart and pending questions are state, not history. They are the reason a
        trim is survivable at all, and they must still be there after one.
        """
        from ecommerce_callcenter_agent.agent.working import working_projection

        state = self._folded_state()
        plan = build_context(state["messages"], state)
        self.assertTrue(plan.dropped)
        projection = working_projection(state)
        self.assertEqual(projection["current_product"], "SKU-AP-X")
        self.assertEqual(projection["cart"], [{"sku": "SKU-AP-X", "qty": 1}])
        self.assertIn("room_area_m2", projection["must_not_ask_open"])

    def test_the_summary_is_labelled_as_context_and_not_as_evidence(self):
        """The current choice lives in the projection, which the summary cannot overrule.
        Saying so in the one message that carries folded text is what keeps a paraphrase
        from being read as a confirmation or a tool result.
        """
        state = self._folded_state()
        head = build_context(state["messages"], state).messages[0]
        self.assertIn("không phải bằng chứng", head.content)
        self.assertIn("không thay thế kết quả công cụ", head.content)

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
    def test_the_folded_text_is_masked_before_it_reaches_a_checkpoint(self):
        from ecommerce_callcenter_agent.agent.context import LLMContext, SessionTrust
        from ecommerce_callcenter_agent.guardrails.result import check_result

        context = LLMContext(client=None, trust=SessionTrust())
        result = check_result({
            "conversation_summary": "Khách gọi từ số 0901234567 và hỏi về máy lọc.",
            "summary_meta": {"covers": ["h0"], "updated_at_turn_id": "t1",
                             "status": "current"}}, context)
        self.assertNotIn("0901234567", result["conversation_summary"])
        self.assertEqual(result["summary_meta"]["covers"], ["h0"])

    def test_a_speaker_change_takes_the_summary_and_its_source_range(self):
        from ecommerce_callcenter_agent.identity.context import invalidate_private_context

        state = {
            "messages": [], "conversation_summary": "Tóm tắt của người gọi trước.",
            "summary_meta": {"covers": ["h0", "a0"], "updated_at_turn_id": "t3",
                             "status": "current"},
            "identity": {"status": "resolved", "customer_ref": "C001", "identifiers": {},
                         "input_revision": 1, "checked_revision": 1, "matches": [],
                         "reason": ""},
            "retrieval_context": {"policy": {"items": [], "sources": [],
                                             "refreshed_for_turn_id": None}},
            "confirmed_slots": {}, "working_slots": {}, "pending_items": [],
        }
        update = invalidate_private_context(state, "t4")
        self.assertEqual(update["conversation_summary"], "")
        self.assertIsNone(update["summary_meta"])
        # Clearing the text but keeping the range would leave blocks marked folded and gone.
        self.assertNotIn("h0", repr(build_context([], update).dropped))


class RequestBudgetTests(unittest.IsolatedAsyncioTestCase):
    """The budget is checked on the request that is actually sent."""

    async def test_a_long_session_sends_a_request_within_budget_once_folded(self):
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

        self.assertTrue(client.summaries, "a long session never folded anything")
        state = (await runtime.graph.aget_state(
            {"configurable": {"thread_id": "long"}})).values
        self.assertEqual(state["summary_meta"]["status"], "current")
        self.assertTrue(state["summary_meta"]["covers"])
        self.assertEqual(state["conversation_summary"], folded)

        last = client.histories[-1]
        self.assertIn(folded, "".join(m["content"] for m in last
                                      if m["role"] == "system"))
        # The whole request, not the history alone: the system prompt and the
        # application-data block are charged against the same window.
        self.assertLess(count_tokens(last), 12000)
        # And it is smaller than sending every turn would have been.
        self.assertLess(
            len("".join(str(m["content"]) for m in last)),
            sum(len(str(m.content)) for m in state["messages"]))


if __name__ == "__main__":
    unittest.main()
