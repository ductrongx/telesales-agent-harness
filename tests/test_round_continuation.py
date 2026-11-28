"""A later model round of a turn extends the request the previous round sent.

Rebuilt from scratch, the round after a tool call put the call and its result before the
notes and the data block, so the provider read everything after the history again,
uncached: about 2,500 tokens a round on the 2026-11-22 public run.
"""
import json
import unittest

from ecommerce_callcenter_agent.agent.request import COMPACT_STYLE_REMINDER, DATA_UPDATE_HEADER, cache_key
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from tests.test_agent_loop import ROOT, Model, call, request


class RoundContinuationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.crm = CommerceMCPClient.from_config(ROOT / "configs/mcp.json")
        await self.crm.__aenter__()
        self.addAsyncCleanup(self.crm.__aexit__, None, None, None)

    async def turn(self, *steps):
        model = Model(*steps)
        response = await AgentRuntime(model, crm_client=self.crm, turn_timeout=30).run(request())
        self.assertEqual(response.status, "completed")
        return model.requests

    async def test_the_second_round_starts_with_the_first_round_request(self):
        first, second = await self.turn(
            call("inventory_check", {"sku": "SKU-AP-X", "on": "2099-01-01"}), "Dạ còn hàng ạ.")
        sent = first["messages"]
        self.assertEqual(second["messages"][:len(sent)], sent)
        added = second["messages"][len(sent):]
        self.assertEqual([m["role"] for m in added[:2]], ["assistant", "tool"])

    async def test_what_the_tools_changed_follows_them(self):
        first, second = await self.turn(
            call("inventory_check", {"sku": "SKU-AP-X", "on": "2099-01-01"}), "Dạ còn hàng ạ.")
        # The answer is written next: the style reminder is last, the update right before it.
        self.assertEqual(second["messages"][-1]["content"], COMPACT_STYLE_REMINDER)
        update = second["messages"][-2]["content"]
        self.assertTrue(update.startswith(DATA_UPDATE_HEADER))
        changed = json.loads(update[len(DATA_UPDATE_HEADER):])
        self.assertEqual(changed["remaining_tool_rounds"], 2)

    async def test_every_round_of_a_session_shares_one_cache_key(self):
        first, second = await self.turn(
            call("inventory_check", {"sku": "SKU-AP-X", "on": "2099-01-01"}), "Dạ còn hàng ạ.")
        self.assertEqual(first["cache_key"], second["cache_key"])
        self.assertEqual(first["cache_key"], cache_key({"session_id": "loop"}))
        self.assertNotIn("loop", first["cache_key"])


if __name__ == "__main__":
    unittest.main()
