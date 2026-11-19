"""Callers outside the CRM seed: the overlay class and the MCP tools around it."""
import asyncio
import importlib.util
import unittest

from ecommerce_callcenter_agent.mcp_servers.crm_overlay import CrmOverlay, customer_id_for

PHONE = "0399000001"      # deliberately not in dataset/btc/catalog/crm_seed.json


class OverlayTests(unittest.TestCase):
    def test_the_id_is_stable_keyed_and_hides_the_phone(self):
        first = customer_id_for("0987000111", salt="s")
        self.assertEqual(first, customer_id_for("0987000111", salt="s"))
        self.assertNotEqual(first, customer_id_for("0987000111", salt="other"))
        self.assertTrue(first.startswith("NEW-"))
        self.assertNotIn("0987000111", first)

    def test_registering_the_same_phone_twice_keeps_one_record(self):
        overlay = CrmOverlay()
        one = overlay.register(phone=PHONE, channel="hotline")
        two = overlay.register(phone=PHONE, channel="zalo")
        self.assertEqual(one["customer_id"], two["customer_id"])
        self.assertEqual(len(overlay.find(phone=PHONE)), 1)

    def test_a_later_channel_id_is_added_to_the_same_record(self):
        overlay = CrmOverlay()
        overlay.register(phone=PHONE, channel="hotline")
        overlay.register(phone=PHONE, channel="zalo", zalo_id="z-1")
        found = overlay.find(zalo_id="z-1")
        self.assertEqual([r["phone"] for r in found], [PHONE])

    def test_a_channel_id_owned_by_another_record_is_refused(self):
        overlay = CrmOverlay()
        overlay.register(phone=PHONE, channel="zalo", zalo_id="z-1")
        with self.assertRaisesRegex(ValueError, "channel_id_taken"):
            overlay.register(phone="0399000002", channel="zalo", zalo_id="z-1")

    def test_reset_empties_it(self):
        overlay = CrmOverlay()
        overlay.register(phone=PHONE, channel="hotline")
        overlay.reset()
        self.assertEqual(overlay.find(phone=PHONE), [])

    def test_find_returns_copies(self):
        overlay = CrmOverlay()
        overlay.register(phone=PHONE, channel="hotline")
        overlay.find(phone=PHONE)[0]["name"] = "changed"
        self.assertIsNone(overlay.find(phone=PHONE)[0]["name"])


if importlib.util.find_spec("fastmcp") is not None:
    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs

    def _call(name, args):
        async def run():
            async with Client(cs.mcp) as client:
                return await client.call_tool(name, args)
        return asyncio.run(run()).data

    class ServerTests(unittest.TestCase):
        def setUp(self):
            cs.OVERLAY.reset()
            self.addCleanup(cs.OVERLAY.reset)

        def test_a_phone_in_the_seed_cannot_be_registered(self):
            seeded = cs.BTC.CRM[0]["phone"]
            with self.assertRaisesRegex(Exception, "phone_in_crm"):
                _call("crm_register_customer", {"phone": seeded, "channel": "hotline"})

        def test_a_new_phone_is_registered_then_found(self):
            self.assertFalse(_call("crm_get_customer", {"phone": PHONE})["found"])
            registered = _call("crm_register_customer", {"phone": PHONE, "channel": "hotline"})
            self.assertTrue(registered["found"])
            looked_up = _call("crm_get_customer", {"phone": PHONE})
            self.assertTrue(looked_up["found"])
            self.assertTrue(looked_up["customer_id"].startswith("NEW-"))
            self.assertEqual(looked_up["customer_id"], registered["customer_id"])
            self.assertEqual(looked_up["orders"], [])

        def test_the_seed_still_wins_a_lookup(self):
            seeded = cs.BTC.CRM[0]
            result = _call("crm_get_customer", {"phone": seeded["phone"]})
            self.assertFalse(str(result.get("customer_id", "")).startswith("NEW-"))

        def test_the_register_tool_is_trusted_and_hidden_from_the_model(self):
            self.assertIn("crm_register_customer", cs.TRUSTED)
            self.assertEqual(cs.BUSINESS["crm_register_customer"], "crm.register_customer")

            async def names():
                async with Client(cs.mcp) as client:
                    tools = await client.list_tools()
                    return {t.name: (t.meta or {}).get("visibility") for t in tools}
            self.assertEqual(asyncio.run(names())["crm_register_customer"], "trusted")


if __name__ == "__main__":
    unittest.main()
