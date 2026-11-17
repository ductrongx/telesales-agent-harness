"""A turn is rewritten at most once, and a rewrite of wording does not open new tool rounds.

Before: one rewrite could call tools again, the new draft went through every guard again, and
one customer question took 6 model rounds (18 s) instead of 3.
"""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.nodes.respond import finalize_reply
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from tests.test_turn_contracts import conversation

ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-10-15"


class Recording:
    """Scripted model that remembers the arguments of every orchestrator call."""

    def __init__(self, *steps):
        self.steps = iter(steps)
        self.requests = []

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            message = {"role": "assistant", "content": json.dumps({
                "intent": "general_inquiry", "entities": [], "uncertainties": []})}
        else:
            self.requests.append(kwargs)
            step = next(self.steps)
            message = step if isinstance(step, dict) else {"role": "assistant", "content": step}
        return ModelResponse(choices=[{"message": message}])


def tool_call(name, args, call_id="c1"):
    return {"role": "assistant", "tool_calls": [{"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}]}


def request(text, session="rw", turn="t1"):
    return AgentRequest(session_id=session, turn_id=turn, message=text, channel="web_chat",
                        call_date=DATE, identifiers={})


class RewriteOnceTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_wording_rewrite_cannot_call_tools(self):
        model = Recording("Dạ theo dữ liệu nội bộ của hệ thống thì được ạ.",
                          "Dạ theo chính sách của shop thì được ạ.")
        runtime = AgentRuntime(model)
        await runtime.run(request("Đổi trả được không em?"))
        first, rewrite = model.requests
        self.assertIn("tools", first)
        self.assertEqual(rewrite.get("tool_choice"), "none")
        self.assertEqual(runtime.last_turn_stats[("rw", "t1")]["llm_rounds"], 2)

    async def test_a_second_bad_draft_in_the_same_turn_is_not_rewritten_again(self):
        async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as commerce:
            model = Recording(
                # grounded claim with no tool result: the host asks for a lookup (tools stay on)
                "Dạ AirPure X hôm nay giá 4.890.000đ và còn hàng ạ.",
                tool_call("pricing_get_quote", {"sku": "SKU-AP-X", "on": DATE}),
                # the new draft has internal words, but this turn already used its rewrite
                "Dạ giá 4.890.000đ theo dữ liệu nội bộ của hệ thống ạ.")
            runtime = AgentRuntime(model, crm_client=commerce, turn_timeout=60)
            response = await runtime.run(request("AirPure X giá bao nhiêu em?"))
            self.assertEqual(response.status, "completed", response.error)
            stats = runtime.last_turn_stats[("rw", "t1")]
            self.assertEqual(len(stats["rewrites"]), 1)
            self.assertEqual(stats["rewrites"][0]["codes"], ["grounding"])
            self.assertEqual(stats["llm_rounds"], 3)
            # the grounding rewrite keeps the tools: its fix is a lookup
            self.assertNotEqual(model.requests[1].get("tool_choice"), "none")
            self.assertNotIn("hệ thống", response.reply)


class CriticalPolicyTests(unittest.TestCase):
    def test_a_known_slot_question_is_removed_in_place_not_rewritten(self):
        state = conversation(("c", "Phòng nhà chị khoảng 25 mét vuông"))
        state["call_brief"] = {"must_not_ask": ["room_area_m2"]}
        text = "Dạ máy này hợp phòng đó ạ. Phòng nhà chị rộng bao nhiêu mét vuông ạ?"
        with patch.dict(os.environ, {"SUDO_REWRITE_POLICY": "critical"}):
            reply = finalize_reply(text, state)
        self.assertIn("hợp phòng", reply)
        self.assertNotIn("rộng bao nhiêu", reply)

    def test_the_old_policy_leaves_the_reply_to_the_rewrite_loop(self):
        state = conversation(("c", "Phòng nhà chị khoảng 25 mét vuông"))
        state["call_brief"] = {"must_not_ask": ["room_area_m2"]}
        text = "Dạ máy này hợp phòng đó ạ. Phòng nhà chị rộng bao nhiêu mét vuông ạ?"
        with patch.dict(os.environ, {"SUDO_REWRITE_POLICY": "all"}):
            self.assertIn("rộng bao nhiêu", finalize_reply(text, state))

    def test_a_reply_that_is_only_the_question_is_kept_rather_than_emptied(self):
        state = conversation(("c", "Phòng nhà chị khoảng 25 mét vuông"))
        state["call_brief"] = {"must_not_ask": ["room_area_m2"]}
        text = "Phòng nhà chị rộng bao nhiêu mét vuông ạ?"
        with patch.dict(os.environ, {"SUDO_REWRITE_POLICY": "critical"}):
            self.assertTrue(finalize_reply(text, state).strip())


if __name__ == "__main__":
    unittest.main()
