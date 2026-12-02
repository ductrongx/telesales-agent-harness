"""C.6 copilot on the runtime: drafts are not sent, write tools wait for a person.

A scripted model and a recording tool node stand in for the provider and commerce MCP, so
the test is about the copilot mechanics only: what runs, when, and what history keeps.
"""
import json
import unittest
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.copilot import (
    BadEdit, WRITE_TOOLS, blocking, check_reply, validate_edits,
)


def tool_call(name, args):
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": "provider-id", "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)}}]}


class Model:
    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests = []

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            message = {"role": "assistant", "content": json.dumps({
                "intent": "general_inquiry", "entities": [], "uncertainties": []})}
        else:
            self.requests.append(kwargs)
            step = self.steps.pop(0) if self.steps else "Dạ em cảm ơn chị ạ."
            message = {"role": "assistant", "content": step} if isinstance(step, str) else step
        return ModelResponse(choices=[{"message": message}])


class RecordingTools:
    """Stands in for ``tool_node``: records each batch it is asked to execute."""

    def __init__(self):
        self.executed = []

    async def __call__(self, state, runtime):
        calls = state["messages"][-1].tool_calls
        self.executed.append([(call["name"], dict(call["args"])) for call in calls])
        orchestration = dict(state["orchestration"])
        orchestration.update(next_action=None, tool_outcomes=[{
            "id": call["id"], "name": call["name"],
            "payload": {"ok": True, "data": {"order_id": "ORD-TEST-1"}}} for call in calls])
        return {"orchestration": orchestration}


def request(turn="t1", message="Chị lấy 1 cái giao về nhà nhé"):
    return AgentRequest(session_id="copilot", turn_id=turn, message=message,
                        channel="web_chat", call_date="2026-10-15", identifiers={})


def runtime_with(model, tools):
    from ecommerce_callcenter_agent.agent.runtime import AgentRuntime

    with patch("ecommerce_callcenter_agent.agent.harness.tool_node", tools):
        return AgentRuntime(model, turn_timeout=30)


class CopilotRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_draft_is_not_a_reply_until_it_is_sent(self):
        runtime = runtime_with(Model("Dạ mẫu này còn hàng ạ."), RecordingTools())
        draft = await runtime.copilot_suggest(request())
        self.assertEqual(draft["kind"], "reply")
        self.assertTrue(draft["text"])
        state = await runtime.session_state("copilot")
        self.assertIsNone(state["final_response"], "a draft is not settled")
        self.assertEqual(state["messages"][-1].additional_kwargs["copilot"], "pending")
        self.assertNotIn("copilot", runtime._memory_tasks, "nothing is remembered before sending")

        sent = await runtime.copilot_send("copilot", "Dạ mẫu này bên em còn hàng chị nhé.", edited=True)
        self.assertEqual(sent["text"], "Dạ mẫu này bên em còn hàng chị nhé.")
        state = await runtime.session_state("copilot")
        last = state["messages"][-1]
        self.assertEqual(last.content, "Dạ mẫu này bên em còn hàng chị nhé.")
        self.assertEqual(last.additional_kwargs["author"], "staff")
        self.assertEqual(state["final_response"], last.content)
        with self.assertRaises(ValueError):
            await runtime.copilot_send("copilot", "lần hai", edited=False)

    async def test_order_create_waits_and_runs_only_after_approval(self):
        tools = RecordingTools()
        model = Model(tool_call("order_create", {"sku": "SKU-1", "qty": 1, "payment": "COD"}),
                      "Dạ em lên đơn cho chị rồi ạ.")
        runtime = runtime_with(model, tools)
        draft = await runtime.copilot_suggest(request())
        self.assertEqual(draft["kind"], "action")
        [action] = draft["actions"]
        self.assertEqual(action["name"], "order_create")
        self.assertIn("payment", action["editable"])
        self.assertNotIn("sku", action["editable"])
        self.assertEqual(tools.executed, [], "no order exists before approval")
        self.assertEqual(await runtime.copilot_pending_actions("copilot"), draft["actions"])

        result = await runtime.copilot_resume("copilot", {
            "approve": True, "edits": {action["id"]: {"qty": 2}}})
        self.assertEqual(result["kind"], "reply")
        self.assertEqual(tools.executed, [[("order_create", {"sku": "SKU-1", "qty": 2, "payment": "COD"})]])
        self.assertEqual(await runtime.copilot_pending_actions("copilot"), [])
        state = await runtime.session_state("copilot")
        self.assertTrue(any(m.type == "tool" and "ORD-TEST-1" in m.content for m in state["messages"]),
                        "the tool result stays in history")

        await runtime.copilot_send("copilot", result["text"], edited=False)
        state = await runtime.session_state("copilot")
        self.assertTrue(any(m.type == "tool" for m in state["messages"]))
        self.assertEqual(state["messages"][-1].additional_kwargs["author"], "agent")

    async def test_a_refused_action_never_runs_and_the_agent_answers_otherwise(self):
        tools = RecordingTools()
        model = Model(tool_call("schedule_callback", {"callback_at": "2026-10-16T09:00"}),
                      "Dạ vậy em chưa đặt lịch, chị cần gì thêm không ạ?")
        runtime = runtime_with(model, tools)
        draft = await runtime.copilot_suggest(request(message="Mai gọi lại cho chị nhé"))
        self.assertEqual(draft["kind"], "action")
        result = await runtime.copilot_resume("copilot", {"approve": False, "reason": "khách đổi ý"})
        self.assertEqual(result["kind"], "reply")
        self.assertEqual(tools.executed, [])
        refusal = json.dumps(model.requests[-1]["messages"], ensure_ascii=False)
        self.assertIn("khách đổi ý", refusal)

    async def test_discarding_a_pending_action_leaves_no_dangling_call(self):
        tools = RecordingTools()
        runtime = runtime_with(Model(tool_call("order_create", {"sku": "SKU-1", "qty": 1})), tools)
        self.assertEqual((await runtime.copilot_suggest(request()))["kind"], "action")
        await runtime.copilot_discard("copilot")
        self.assertEqual(await runtime.copilot_pending_actions("copilot"), [])
        state = await runtime.session_state("copilot")
        self.assertFalse(any(getattr(m, "tool_calls", None) for m in state["messages"]))
        self.assertEqual(tools.executed, [])

    async def test_the_automatic_graph_still_runs_write_tools_directly(self):
        tools = RecordingTools()
        runtime = runtime_with(Model(tool_call("order_create", {"sku": "SKU-1", "qty": 1}),
                                     "Dạ vâng ạ."), tools)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual(len(tools.executed), 1)
        self.assertNotIn("confirm", runtime.graph.nodes)
        self.assertIn("confirm", runtime.copilot_graph.nodes)


class CopilotRulesTests(unittest.TestCase):
    def test_write_tools(self):
        self.assertEqual(WRITE_TOOLS, {"order_create", "order_update", "schedule_callback",
                                       "handoff_transfer", "privacy_delete_data"})

    def test_a_price_without_a_source_blocks_sending(self):
        findings = check_reply("Dạ máy này giá 4.500.000đ chị nhé.", {"messages": []})
        self.assertIn("unsupported_figure", [f["code"] for f in findings])
        self.assertTrue(blocking(findings))

    def test_internal_words_and_false_actions_are_reported(self):
        codes = [f["code"] for f in check_reply(
            "Hệ thống CRM báo vậy ạ. Em đã đặt lịch gọi lại cho chị lúc 9 giờ.", {"messages": []})]
        self.assertIn("internal_leak", codes)
        self.assertIn("action_unproven", codes)

    def test_cod_over_the_limit(self):
        codes = [f["code"] for f in check_reply(
            "Đơn 12.000.000đ chị thanh toán COD được ạ.", {"messages": []})]
        self.assertIn("cod_over_limit", codes)

    def test_a_plain_sentence_passes(self):
        self.assertEqual(check_reply("Dạ chị cần em tư vấn thêm gì không ạ?", {"messages": []}), [])

    def test_edits(self):
        actions = [{"id": "a1", "args": {"sku": "S", "qty": 1, "payment": "COD"}}]
        self.assertEqual(validate_edits(actions, {"a1": {"qty": 3}}), {"a1": {"qty": 3}})
        for bad in ({"a2": {"qty": 1}}, {"a1": {"sku": "X"}}, {"a1": {"qty": 0}},
                    {"a1": {"payment": " "}}, {"a1": {"address": "x"}}):
            with self.subTest(bad=bad), self.assertRaises(BadEdit):
                validate_edits(actions, bad)


if __name__ == "__main__":
    unittest.main()
