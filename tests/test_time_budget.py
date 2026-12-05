"""The soft time budget of the tool loop: three rounds at most, and no new round or tool that
would leave too little time for the answer.
"""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.nodes import tool as tool_module
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.agent.state import initial_orchestration
from ecommerce_callcenter_agent.guardrails import action
from ecommerce_callcenter_agent.guardrails.action import (
    BUDGET_EXEMPT_TOOLS, DEADLINE_NOTE, DEADLINE_WRITE_NOTE, MAX_TOOL_ROUNDS, R_FINAL_S,
    T_READ_S, T_WRITE_S, budget_left, may_start_round, may_start_tool,
)

WRITE = {"order_create", "schedule_callback"}


class FunctionTests(unittest.TestCase):
    def test_the_round_cap_is_three(self):
        self.assertEqual(MAX_TOOL_ROUNDS, 3)

    def test_the_budget_is_whole_before_the_first_pass_and_shrinks_after(self):
        self.assertEqual(budget_left({}, 100.0), action.TURN_SOFT_BUDGET_S)
        self.assertEqual(budget_left({"budget_started_at": 100.0}, 102.0),
                         action.TURN_SOFT_BUDGET_S - 2.0)

    def test_a_round_needs_one_read_and_one_answer(self):
        started = {"budget_started_at": 0.0}
        threshold = action.TURN_SOFT_BUDGET_S - (R_FINAL_S + T_READ_S)
        self.assertTrue(may_start_round(started, threshold - 0.01))
        self.assertFalse(may_start_round(started, threshold + 0.01))

    def test_a_write_needs_more_time_than_a_read(self):
        started = {"budget_started_at": 0.0}
        now = action.TURN_SOFT_BUDGET_S - (R_FINAL_S + T_READ_S) - 0.01   # reads fit, writes do not
        self.assertTrue(may_start_tool("pricing_get_quote", started, now, WRITE))
        self.assertFalse(may_start_tool("order_create", started, now, WRITE))
        self.assertTrue(T_WRITE_S > T_READ_S)

    def test_the_initial_orchestration_has_no_start_time(self):
        self.assertIsNone(initial_orchestration()["budget_started_at"])


def call(name, args):
    return {"role": "assistant", "tool_calls": [{"id": "p1", "type": "function", "function": {
        "name": name, "arguments": json.dumps(args)}}]}


class Model:
    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests = []

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            message = {"role": "assistant", "content": json.dumps({
                "intent": "tu_van", "entities": [], "uncertainties": []})}
        else:
            self.requests.append(kwargs)
            step = self.steps.pop(0) if self.steps else "Dạ em ghi nhận ạ."
            message = {"role": "assistant", "content": step} if isinstance(step, str) else step
        return ModelResponse(choices=[{"message": message}])


class Commerce:
    """Publishes a read tool and a write tool and records the timeout each call received."""

    def __init__(self):
        self.timeouts = {}

    async def list_tools(self):
        def spec(mcp, business, props):
            return SimpleNamespace(
                mcp_name=mcp, business_name=business, description=business,
                input_schema={"type": "object", "properties": props, "additionalProperties": False})
        return [spec("pricing_get_quote", "pricing.get_quote",
                     {"sku": {"type": "string"}, "on": {"type": "string"}}),
                spec("schedule_callback", "schedule.callback",
                     {"callback_at": {"type": "string"}, "customer_phone": {"type": "string"}}),
                spec("handoff_transfer", "handoff.transfer", {"brief": {"type": "object"}})]

    async def call_tool(self, name, arguments, *, timeout=None, **kwargs):
        self.timeouts[name] = timeout
        data = {"sku": arguments.get("sku"), "final_price_vnd": 4890000, "applied_promos": []}
        return SimpleNamespace(ok=True, error=None, data=data, as_tool_call=lambda: {
            "name": name.replace("_", ".", 1), "args": dict(arguments), "result": data})


def request(turn="t1"):
    return AgentRequest(session_id=f"budget-{turn}", turn_id=turn, message="Giá SKU-AP-X?",
                        channel="hotline", call_date="2026-10-15", identifiers={})


class LoopTests(unittest.IsolatedAsyncioTestCase):
    async def run_turn(self, model, commerce=None):
        runtime = AgentRuntime(model, crm_client=commerce or Commerce(), turn_timeout=30)
        return await runtime.run(request())

    async def test_out_of_time_leaves_only_the_tools_that_finish_an_agreed_action(self):
        model = Model("Dạ em ghi nhận ạ.")
        with patch.object(action, "TURN_SOFT_BUDGET_S", 1.0):
            response = await self.run_turn(model)
        self.assertEqual(response.status, "completed")
        first = model.requests[0]
        names = {tool["function"]["name"] for tool in first["tools"]}
        self.assertTrue(names)
        self.assertTrue(names <= BUDGET_EXEMPT_TOOLS, names)
        self.assertEqual(first["tool_choice"], "auto")
        self.assertEqual(first["messages"][-1],
                         {"role": "system", "content": DEADLINE_WRITE_NOTE})

    async def test_out_of_time_with_no_finishing_tool_forces_the_answer(self):
        class ReadOnly(Commerce):
            async def list_tools(self):
                return [tool for tool in await super().list_tools()
                        if tool.mcp_name == "pricing_get_quote"]

        model = Model("Dạ em ghi nhận ạ.")
        with patch.object(action, "TURN_SOFT_BUDGET_S", 1.0):
            await self.run_turn(model, ReadOnly())
        first = model.requests[0]
        self.assertEqual(first["tool_choice"], "none")
        self.assertEqual(first["messages"][-1], {"role": "system", "content": DEADLINE_NOTE})

    async def test_with_time_to_spare_the_model_may_still_call_tools(self):
        model = Model("Dạ em ghi nhận ạ.")
        with patch.object(action, "TURN_SOFT_BUDGET_S", 1000.0):
            await self.run_turn(model)
        self.assertEqual(model.requests[0]["tool_choice"], "auto")
        self.assertNotIn(DEADLINE_NOTE, [m.get("content") for m in model.requests[0]["messages"]])

    async def test_after_three_rounds_the_next_call_cannot_use_tools(self):
        priced = lambda: call("pricing_get_quote", {"sku": "SKU-AP-X", "on": "2026-10-15"})
        model = Model(priced(), priced(), priced(), "Dạ giá là 4.890.000đ ạ.")
        with patch.object(action, "TURN_SOFT_BUDGET_S", 1000.0):
            await self.run_turn(model)
        self.assertEqual([r["tool_choice"] for r in model.requests],
                         ["auto", "auto", "auto", "none"])

    async def test_a_write_tool_still_runs_when_only_a_read_would_fit(self):
        # Time left is pinned between "a read fits" and "a write fits". The soft budget stops
        # lookups, not the action the customer agreed to, so the write is not refused.
        commerce = Commerce()
        model = Model(call("schedule_callback", {"callback_at": "2026-10-16T09:00"}),
                      "Dạ em đã hẹn gọi lại ạ.")
        events = []
        real_record = tool_module.capture_trace.record
        with patch.object(action, "budget_left", return_value=R_FINAL_S + T_READ_S + 0.3), \
                patch.object(tool_module.capture_trace, "record",
                             side_effect=lambda *a, **k: (events.append((a, k)),
                                                          real_record(*a, **k))[1]):
            response = await self.run_turn(model, commerce)
        self.assertEqual(response.status, "completed")
        # Other guards (identity) may still stop this call; the time budget must not.
        deferred = [e for e in events if e[1].get("event") == "tool_deferred"]
        self.assertEqual(deferred, [])

    async def test_a_read_tool_is_still_refused_when_the_budget_is_spent(self):
        commerce = Commerce()
        model = Model(call("pricing_get_quote", {"sku": "SKU-AP-X", "on": "2026-10-15"}),
                      "Dạ em sẽ kiểm tra và báo lại ạ.")
        with patch.object(action, "budget_left", return_value=0.1):
            response = await self.run_turn(model, commerce)
        self.assertEqual(response.status, "completed")
        self.assertNotIn("pricing_get_quote", commerce.timeouts)

    async def test_a_required_transfer_is_not_dropped_for_lack_of_time(self):
        """Safety comes first: the soft budget never stops a transfer the host is making."""
        commerce = Commerce()
        model = Model("Dạ em đã chuyển yêu cầu của chị ạ.")
        runtime = AgentRuntime(model, crm_client=commerce, turn_timeout=30)
        with patch.object(action, "budget_left", return_value=0.1):
            response = await runtime.run(AgentRequest(
                session_id="late", turn_id="t1", message="cho chị gặp nhân viên",
                channel="hotline", call_date="2026-10-15", identifiers={}))
        self.assertEqual(response.status, "completed")
        transfer = next(tool for tool in response.tool_calls if tool["name"] == "workspace.handoff")
        self.assertEqual(transfer["result"]["status"], "queued")

    async def test_a_read_tool_that_fits_runs_with_the_read_timeout(self):
        commerce = Commerce()
        model = Model(call("pricing_get_quote", {"sku": "SKU-AP-X", "on": "2026-10-15"}),
                      "Dạ em kiểm tra rồi ạ.")
        with patch.object(action, "budget_left", return_value=R_FINAL_S + T_READ_S + 0.3):
            await self.run_turn(model, commerce)
        self.assertEqual(commerce.timeouts["pricing_get_quote"], T_READ_S)

    async def test_the_start_time_survives_a_tool_round(self):
        commerce = Commerce()
        model = Model(call("pricing_get_quote", {"sku": "SKU-AP-X", "on": "2026-10-15"}),
                      "Dạ em kiểm tra rồi ạ.")
        runtime = AgentRuntime(model, crm_client=commerce, turn_timeout=30)
        with patch.object(action, "TURN_SOFT_BUDGET_S", 1000.0):
            await runtime.run(request("t9"))
        state = await runtime.session_state("budget-t9")
        self.assertIsNotNone(state["orchestration"]["budget_started_at"])


if __name__ == "__main__":
    unittest.main()
