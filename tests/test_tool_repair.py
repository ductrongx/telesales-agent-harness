"""Validation feedback must allow a supported repair without executing refused calls."""
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from tests.test_agent_loop import Model, call, request


class ToolRepairTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_invalid_attempts_can_be_repaired_to_one_real_execution(self):
        model = Model(
            call("inventory_check", "invalid-json"),
            call("inventory_check", {"sku": "SKU-AP-X", "customer_phone": "0" + "123456789"}),
            call("inventory_check", {"sku": "SKU-AP-X"}),
            "Em đã kiểm tra tồn kho.",
        )
        config = Path(__file__).resolve().parents[1] / "configs/mcp.json"
        async with CommerceMCPClient.from_config(config) as crm:
            runtime = AgentRuntime(model, crm_client=crm, turn_timeout=60)
            response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual([item["name"] for item in response.tool_calls], ["inventory.check"])
        self.assertIn("result", response.tool_calls[0])
        state = await runtime.session_state("loop")
        self.assertEqual(len(state["rejected_calls"]), 2)
        self.assertEqual(state["orchestration"]["tool_rounds"], 3)
