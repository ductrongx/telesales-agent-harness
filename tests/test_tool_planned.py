"""``tool_planned``: a listener learns what is about to run, before it runs (voice fills the wait)."""
import unittest

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from tests.test_agent_loop import ROOT, Model, call, request


class ToolPlannedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.crm = CommerceMCPClient.from_config(ROOT / "configs/mcp.json")
        await self.crm.__aenter__()
        self.addAsyncCleanup(self.crm.__aexit__, None, None, None)

    async def events(self, *steps):
        runtime = AgentRuntime(Model(*steps), crm_client=self.crm, turn_timeout=30)
        return [event async for event in runtime.run_stream(request())]

    async def test_a_tool_is_announced_with_its_name_and_product_before_the_reply(self):
        events = await self.events(
            call("inventory_check", {"sku": "SKU-AP-X", "on": "2099-01-01"}), "Dạ còn hàng ạ.")
        planned = [e for e in events if e["type"] == "tool_planned"]
        self.assertEqual(planned, [{"type": "tool_planned", "name": "inventory.check", "sku": "SKU-AP-X"}])
        kinds = [e["type"] for e in events]
        # The scripted model does not stream, so the reply shows up as ``reply_ready``.
        self.assertLess(kinds.index("tool_planned"), kinds.index("reply_ready"))
        self.assertEqual(kinds[-1], "final")

    async def test_nothing_but_the_name_and_the_product_is_announced(self):
        events = await self.events(
            call("catalog_search", {"query": "máy lọc cho phòng của chị 0987654321"}), "Dạ em xem rồi ạ.")
        planned = [e for e in events if e["type"] == "tool_planned"]
        self.assertEqual(len(planned), 1)
        self.assertEqual(set(planned[0]), {"type", "name", "sku"})
        self.assertIsNone(planned[0]["sku"])
        self.assertNotIn("0987654321", str(planned))

    async def test_a_turn_without_tools_announces_nothing(self):
        events = await self.events("Dạ chào chị ạ.")
        self.assertFalse([e for e in events if e["type"] == "tool_planned"])

    async def test_a_rejected_order_does_not_announce_an_execution(self):
        events = await self.events(
            call("order_create", {"sku": "SKU-AP-X", "qty": 1, "price_vnd": 4890000}),
            "Dạ, chị đang xem giá thôi ạ.")
        self.assertNotIn("order.create", [e["name"] for e in events if e["type"] == "tool_planned"])

    async def test_the_reply_is_the_same_whether_or_not_anyone_listens(self):
        steps = (call("inventory_check", {"sku": "SKU-AP-X", "on": "2099-01-01"}), "Dạ còn hàng ạ.")
        streamed = await self.events(*steps)
        plain = await AgentRuntime(Model(*steps), crm_client=self.crm, turn_timeout=30).run(request())
        final = [e for e in streamed if e["type"] == "final"][0]["response"]
        self.assertEqual(final.reply, plain.reply)
        self.assertEqual([c for c in final.tool_calls], [c for c in plain.tool_calls])


if __name__ == "__main__":
    unittest.main()
