"""CLI timeout, person-switch sequence and command handling regressions."""
import argparse
import asyncio
import json
import io
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from rich.console import Console

from ecommerce_callcenter_agent.agent.cli import DEFAULT_CLI_TIMEOUT, _chat, _run, positive_seconds
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_harness import ScriptedClient, request
from tests.test_identity import CRMFixture
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from ecommerce_callcenter_agent.rag.schemas import SearchResult


class CLITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        policy = patch("ecommerce_callcenter_agent.rag.selected.search_rag",
                       new=lambda *args, **kwargs: SearchResult("no_result"))
        policy.start()
        self.addCleanup(policy.stop)

    async def test_exact_reported_sequence_completes_and_clears_old_conversation(self):
        client = ScriptedClient("first reply", "second reply", "new person reply")
        runtime = AgentRuntime(client, turn_timeout=DEFAULT_CLI_TIMEOUT)
        output = io.StringIO()
        console = Console(file=output, width=100)
        inputs = ["2", "cli-fixture-user", "1",
                  "Tôi muốn tìm máy lọc không khí dưới 5 triệu cho phòng 25m2",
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
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask",
                   side_effect=["2", "cli-fixture-user", "2", "/quit"]):
            self.assertEqual(await _chat(Console(file=output), runtime), 0)
        self.assertEqual(runtime._trust, {})

    async def test_back_in_session_name_returns_to_menu(self):
        output = io.StringIO()
        runtime = AgentRuntime(ScriptedClient())
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask",
                   side_effect=["2", "cli-fixture-user", "2", "/back", "3"]):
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
        runtime.turn_timeout = 30   # the recovery turn's ceiling, not a speed check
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
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask",
                   side_effect=["2", "cli-fixture-user", "1", "hello", "/quit"]):
            await _chat(Console(file=output, width=100), runtime)
        self.assertIn("turn_timeout", output.getvalue())
        self.assertIn("--turn-timeout", output.getvalue())

    async def test_customer_identifiers_resolve_through_crm_and_stay_with_their_session(self):
        root = Path(__file__).resolve().parents[1]
        customers = json.loads((root / "dataset/btc/catalog/crm_seed.json").read_text(
            encoding="utf-8"))["customers"]
        counts = Counter(c["phone"] for c in customers)
        shared = next(c["phone"] for c in customers if counts[c["phone"]] > 1)
        fb_id = next(c["fb_id"] for c in customers if c.get("fb_id"))
        zalo_id = next(c["zalo_id"] for c in customers if c.get("zalo_id"))
        client = ScriptedClient("Tư vấn công khai.", "Tư vấn Facebook.",
                                "Tiếp tục phiên cũ.", "Tư vấn Zalo.")
        output = io.StringIO()
        inputs = [
            "1", shared, "1", "Xin chào", "/back",
            "2", "facebook", "2", fb_id, "1", "Xin chào", "/back",
            "2", "default", "1", "Tư vấn tiếp", "/back",
            "2", "zalo", "3", zalo_id, "1", "Xin chào", "/quit",
        ]
        async with CommerceMCPClient.from_config(root / "configs/mcp.json") as crm:
            runtime = AgentRuntime(client, crm_client=crm, turn_timeout=60)
            with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=inputs), \
                    patch("ecommerce_callcenter_agent.agent.cli.uuid4", side_effect=[
                        f"00000000-0000-4000-8000-{index:012d}" for index in range(1, 5)]):
                self.assertEqual(await _chat(Console(file=output, width=100), runtime), 0)
            # A turn that exceeds the budget is rolled back, so identity reverts to its
            # bootstrap value and the assertions below would blame identity resolution for
            # what is really a slow machine. Say which one it was.
            self.assertNotIn("turn_timeout", output.getvalue(),
                             "a turn exceeded turn_timeout; identity assertions below would "
                             "report 'unresolved' for a timing failure, not a logic one")
            for session, channel, reason, status, customer_ref in (
                ("default", "hotline", "multiple_candidates", "ambiguous", None),
                ("facebook", "chat_fanpage", "resolved", "resolved",
                 next(c["customer_id"] for c in customers if c.get("fb_id") == fb_id)),
                ("zalo", "zalo_oa", "resolved", "resolved",
                 next(c["customer_id"] for c in customers if c.get("zalo_id") == zalo_id)),
            ):
                state = (await runtime.graph.aget_state(
                    {"configurable": {"thread_id": session}})).values
                self.assertEqual(state["channel"], channel)
                self.assertEqual(state["identity"]["status"], status)
                self.assertEqual(runtime._trust[session].identity.reason, reason)
                self.assertEqual(state["identity"]["customer_ref"], customer_ref)
                for value in (shared, fb_id, zalo_id):
                    self.assertNotIn(value, repr(state))
        for value in (shared, fb_id, zalo_id):
            self.assertNotIn(value, output.getvalue())
            self.assertNotIn(value, repr(client.histories))

    async def test_identity_can_be_cancelled_without_starting_a_turn(self):
        runtime = AgentRuntime(ScriptedClient())
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=["/quit"]):
            self.assertEqual(await _chat(Console(file=io.StringIO()), runtime), 0)
        self.assertEqual(runtime._trust, {})

    async def test_blank_identity_and_reselect_do_not_send_an_empty_identifier(self):
        runtime = AgentRuntime(ScriptedClient("Chào bạn."))
        inputs = ["1", "  ", "/back", "2", "cli-fixture-user", "1", "Xin chào", "/quit"]
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=inputs):
            self.assertEqual(await _chat(Console(file=io.StringIO()), runtime), 0)
        self.assertEqual(runtime._trust["default"].identifiers, {"fb_id": "cli-fixture-user"})
        self.assertEqual(runtime._trust["default"].identity.reason, "lookup_failed")


    async def test_person_switch_does_not_restore_bootstrap_identity_on_later_turns(self):
        crm = CRMFixture({"found": True, "ambiguous": False, "customer_id": "old-customer"})
        client = ScriptedClient("Chào khách cũ.", "Xin định danh mới.", "Tiếp tục tư vấn.")
        runtime = AgentRuntime(client, crm_client=crm)
        output = io.StringIO()
        inputs = ["2", "fixture-old-fb", "1", "Cho chị hỏi máy lọc không khí",
                  "Tôi là người khác", "Tư vấn tiếp", "/quit"]
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=inputs):
            self.assertEqual(await _chat(Console(file=output), runtime), 0)
        state = (await runtime.graph.aget_state({"configurable": {"thread_id": "default"}})).values
        self.assertEqual(state["identity"]["status"], "unresolved")
        self.assertIsNone(state["identity"]["customer_ref"])
        self.assertEqual(runtime._trust["default"].identifiers, {})
        self.assertEqual(len(crm.calls), 1)
        self.assertNotIn("Chào khách cũ.", repr(client.histories[-1]))

    async def test_runtime_setup_failure_closes_an_open_mcp_connection(self):
        class MCPResource:
            opened = False
            closed = False

            async def __aenter__(self):
                self.opened = True
                return self

            async def __aexit__(self, *exc):
                self.closed = True

        resource = MCPResource()
        with patch("ecommerce_callcenter_agent.agent.cli.Console", return_value=Console(file=io.StringIO())), \
             patch("ecommerce_callcenter_agent.agent.cli.load_dotenv"), \
             patch("ecommerce_callcenter_agent.agent.cli.LLMClient", return_value=ScriptedClient()), \
             patch("ecommerce_callcenter_agent.agent.cli.CommerceMCPClient.from_config", return_value=resource):
            self.assertEqual(await _run(turn_timeout=0), 1)
        self.assertTrue(resource.opened)
        self.assertTrue(resource.closed)

    async def test_invalid_mcp_configuration_returns_startup_error_without_exposing_details(self):
        output = io.StringIO()
        with patch("ecommerce_callcenter_agent.agent.cli.Console", return_value=Console(file=output)), \
             patch("ecommerce_callcenter_agent.agent.cli.load_dotenv"), \
             patch("ecommerce_callcenter_agent.agent.cli.LLMClient", return_value=ScriptedClient()), \
             patch("ecommerce_callcenter_agent.agent.cli.CommerceMCPClient.from_config",
                   side_effect=ValueError("private configuration details")):
            self.assertEqual(await _run(), 1)
        self.assertNotIn("private configuration details", output.getvalue())

    async def test_inspection_commands_preserve_history_and_bootstrap_identity(self):
        client = ScriptedClient("Premier message.")
        runtime = AgentRuntime(client)
        output = io.StringIO()
        inputs = [
            "2", "fixture-inspection-fb", "1",
            "/state", "/memory", "/help", "/not-a-command",
            "Bonjour", "/state", "/state messages", "/state missing",
            "/working", "/tools", "/memory", "/quit",
        ]
        with patch("ecommerce_callcenter_agent.agent.cli.Prompt.ask", side_effect=inputs):
            await _chat(Console(file=output, width=160), runtime)
        state = await runtime.session_state("default")
        self.assertEqual([message.content for message in state["messages"]],
                         ["Bonjour", "Premier message."])
        self.assertEqual(runtime._trust["default"].identifiers,
                         {"fb_id": "fixture-inspection-fb"})
        self.assertEqual(len(state["turn_results"]), 1)
        self.assertIn('"working_slots"', output.getvalue())
        self.assertIn('"type": "human"', output.getvalue())
        self.assertIn("--memory-db", output.getvalue())
        self.assertNotIn("fixture-inspection-fb", output.getvalue())
        self.assertNotIn("Không đọc được dữ liệu", output.getvalue())

    async def test_memory_inspection_refuses_ambiguous_customer_without_store_reads(self):
        from ecommerce_callcenter_agent.agent.cli import _inspect_command
        from types import SimpleNamespace

        crm = CRMFixture({"found": True, "ambiguous": True, "candidates": [
            {"customer_id": "candidate-one"}, {"customer_id": "candidate-two"},
        ]})
        runtime = AgentRuntime(ScriptedClient("Anh chị cho em thêm thông tin để phân biệt nhé."), crm_client=crm)
        response = await runtime.run(request("Xin chào").model_copy(
            update={"identifiers": {"phone": "0901234567"}}))
        self.assertEqual(response.identity_status, "ambiguous")
        before = await runtime.session_state("default")
        # No store/recall method: attempting a private read fails this test.
        runtime.context.memory = SimpleNamespace(enabled=True)
        output = io.StringIO()
        await _inspect_command(Console(file=output, width=160), runtime, "default", "/memory")
        self.assertIn('"stored": null', output.getvalue())
        self.assertIn("Chưa chốt khách hàng", output.getvalue())
        self.assertNotIn("candidate-one", output.getvalue())
        self.assertEqual(await runtime.session_state("default"), before)


class TimeoutConfigTests(unittest.TestCase):
    def test_timeout_requires_positive_finite_value(self):
        for value in ("0", "-1", "nan", "inf"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                positive_seconds(value)
            with self.assertRaises(ValueError):
                AgentRuntime(ScriptedClient(), turn_timeout=float(value))
