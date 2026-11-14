"""Refused tool attempts: visible to us, invisible to the BTC trace.

The two halves are the whole point. A guard refusal leaves no trace entry, so the official
metrics cannot tell "the agent never tried" from "the agent tried and was stopped" -- and
it must stay that way, because ``reference_eval.check_call`` matches ``order.create`` on
arguments alone and would read a refused attempt as a created order.

So these tests check a pair of claims at once: the refusal is recorded on its own key, and
it reaches neither ``tool_calls`` nor the prompt.
"""
import json
import unittest

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_agent_loop import Model, call, request

CONFIG = {"configurable": {"thread_id": "loop"}}


async def state_after(*steps):
    runtime = AgentRuntime(Model(*steps))
    response = await runtime.run(request())
    state = (await runtime.graph.aget_state(CONFIG)).values
    return response, state, runtime


class RejectionRecordingTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_refused_call_is_recorded_once_with_its_guard_and_code(self):
        """``check_tool_call`` refuses an unknown tool: no MCP client is configured, so
        every commerce name is unknown and the guard is the only thing that can answer.
        """
        response, state, _ = await state_after(
            call("order_create", {"sku": "SKU-AP-X", "qty": 1}), "Dạ em xin lỗi ạ.")
        self.assertEqual(response.status, "completed")
        refused = state.get("rejected_calls") or []
        self.assertEqual(len(refused), 1, refused)
        record = refused[0]
        self.assertEqual(record["tool_name"], "order_create")
        self.assertEqual(record["attempt"], 1)
        self.assertTrue(record["reason_code"])
        self.assertIn("guard", record)
        self.assertEqual(record["turn_id"], "one")

    async def test_two_refusals_in_one_turn_keep_separate_attempt_numbers(self):
        response, state, _ = await state_after(
            call("order_create", {"sku": "SKU-AP-X", "qty": 1}),
            call("order_create", {"sku": "SKU-AP-X", "qty": 2}),
            "Dạ em xin lỗi ạ.")
        refused = state.get("rejected_calls") or []
        self.assertEqual([r["attempt"] for r in refused], [1, 2], refused)
        self.assertEqual(response.stop_reason, "tool_error",
                         "hai lần bị từ chối vẫn phải dừng lượt như trước")

    async def test_a_turn_with_no_refusal_records_nothing(self):
        _, state, _ = await state_after("Dạ em tư vấn cho chị ạ.")
        self.assertFalse(state.get("rejected_calls"))


class IsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_refused_call_never_enters_the_btc_tool_calls(self):
        """The one that protects the score: ``check_call`` matches order.create on args."""
        response, state, _ = await state_after(
            call("order_create", {"sku": "SKU-AP-X", "qty": 1}), "Dạ em xin lỗi ạ.")
        self.assertEqual(state["tool_calls"], [])
        self.assertEqual(response.tool_calls, [])
        self.assertTrue(state.get("rejected_calls"))

    async def test_a_refused_call_never_reaches_the_prompt(self):
        from ecommerce_callcenter_agent.agent.request import application_data
        from ecommerce_callcenter_agent.agent.budget import ContextPlan

        _, state, _ = await state_after(
            call("order_create", {"sku": "SKU-AP-X", "qty": 1}), "Dạ em xin lỗi ạ.")
        self.assertTrue(state.get("rejected_calls"))
        data = application_data(state, ContextPlan())
        self.assertNotIn("rejected_calls", data)
        self.assertNotIn("rejected_calls", json.dumps(data, ensure_ascii=False))


class MaskingTests(unittest.IsolatedAsyncioTestCase):
    async def test_arguments_are_masked_before_they_are_stored(self):
        """A refused call carries the identifiers an accepted one would have carried."""
        runtime = AgentRuntime(Model(
            call("order_create", {"sku": "SKU-AP-X", "customer_phone": "0901234567"}),
            "Dạ em xin lỗi ạ."))
        await runtime.run(request().model_copy(
            update={"identifiers": {"phone": "0901234567"}}))
        state = (await runtime.graph.aget_state(CONFIG)).values
        blob = json.dumps(state.get("rejected_calls") or [], ensure_ascii=False)
        self.assertTrue(blob)
        self.assertNotIn("0901234567", blob)


if __name__ == "__main__":
    unittest.main()
