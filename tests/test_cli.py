"""CLI timeout, person-switch sequence and command handling regressions."""
import argparse
import asyncio
import io
import unittest
from unittest.mock import patch

from rich.console import Console

from ecommerce_callcenter_agent.agent.cli import DEFAULT_CLI_TIMEOUT, _chat, positive_seconds
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_harness import ScriptedClient, request


class CLITests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_reported_sequence_completes_and_clears_old_conversation(self):
        client = ScriptedClient("first reply", "second reply", "new person reply")
        runtime = AgentRuntime(client, turn_timeout=DEFAULT_CLI_TIMEOUT)
        output = io.StringIO()
        console = Console(file=output, width=100)
        inputs = ["1", "Tôi muốn tìm máy lọc không khí dưới 5 triệu cho phòng 25m2",
                  "Mẫu đó phù hợp không?", "Tôi là người khác, muốn hỏi sản phẩm khác", "/quit"]
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=inputs):
            self.assertEqual(await _chat(console, runtime), 0)
        self.assertEqual(len(client.histories), 3)
        self.assertIn("new person reply", output.getvalue())
        self.assertNotIn("Không thể hoàn thành", output.getvalue())
        self.assertNotIn("phòng 25m2", repr(client.histories[-1]))

    async def test_quit_in_session_name_does_not_create_a_session(self):
        output = io.StringIO()
        runtime = AgentRuntime(ScriptedClient())
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=["2", "/quit"]):
            self.assertEqual(await _chat(Console(file=output), runtime), 0)
        self.assertEqual(runtime._trust, {})

    async def test_back_in_session_name_returns_to_menu(self):
        output = io.StringIO()
        runtime = AgentRuntime(ScriptedClient())
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=["2", "/back", "3"]):
            self.assertEqual(await _chat(Console(file=output), runtime), 0)
        self.assertNotIn("Phiên: /back", output.getvalue())

    async def test_timeout_is_distinguished_and_recovery_does_not_keep_failed_input(self):
        class SlowOnce(ScriptedClient):
            slow = True

            async def acompletion(self, **kwargs):
                if not kwargs.get("response_format") and self.slow:
                    self.slow = False
                    await asyncio.sleep(1)
                return await super().acompletion(**kwargs)

        runtime = AgentRuntime(SlowOnce("recovered"), turn_timeout=0.02)
        first = await runtime.run(request("failed input"))
        self.assertEqual(first.status, "failed")
        self.assertEqual(first.error.code, "turn_timeout")
        runtime.turn_timeout = 2
        second = await runtime.run(request("retry input", turn_id="turn-2"))
        self.assertEqual(second.status, "completed")
        state = (await runtime.graph.aget_state({"configurable": {"thread_id": "default"}})).values
        self.assertNotIn("failed input", [m.content for m in state["messages"]])

    async def test_timeout_message_in_cli_contains_safe_diagnostic_code(self):
        class SlowClient(ScriptedClient):
            async def acompletion(self, **kwargs):
                await asyncio.sleep(1)

        runtime = AgentRuntime(SlowClient(), turn_timeout=0.01)
        output = io.StringIO()
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=["1", "hello", "/quit"]):
            await _chat(Console(file=output, width=100), runtime)
        self.assertIn("turn_timeout", output.getvalue())
        self.assertIn("--turn-timeout", output.getvalue())


class TimeoutConfigTests(unittest.TestCase):
    def test_cli_has_longer_explicit_test_budget_without_changing_runtime_default(self):
        self.assertEqual(DEFAULT_CLI_TIMEOUT, 45)
        self.assertEqual(AgentRuntime(ScriptedClient()).turn_timeout, 8)
        self.assertEqual(positive_seconds("60"), 60)

    def test_timeout_requires_positive_finite_value(self):
        for value in ("0", "-1", "nan", "inf"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                positive_seconds(value)
            with self.assertRaises(ValueError):
                AgentRuntime(ScriptedClient(), turn_timeout=float(value))
