import copy
import asyncio
import unittest
from types import SimpleNamespace

from fastmcp.exceptions import ToolError

from ecommerce_callcenter_agent.mcp_servers.crm_fixtures import FixtureManager


class FixtureManagerTests(unittest.TestCase):
    def setUp(self):
        self.base = [
            {"customer_id": "a", "phone": "shared", "name": "A", "honorific": "chị", "orders": [{"order_id": "o1", "date": "2026-01-01", "state": "old"}], "sessions": [{"session_id": "s1", "date": "2026-01-01", "summary": "old"}]},
            {"customer_id": "b", "phone": "shared", "name": "B", "honorific": "anh", "orders": [], "sessions": []},
        ]
        self.btc = SimpleNamespace(CRM=copy.deepcopy(self.base), _ORDERS={"runtime": {"x": 1}}, _CALLBACKS=[1], _TICKETS=[2], _ONCE_USED={"x"})
        self.btc.crm_get_customer = self.crm_get_customer
        self.manager = FixtureManager(self.btc)
        self.customer = {"phone": "shared", "customer_id": "a"}

    def crm_get_customer(self, phone=None, zalo_id=None, fb_id=None):
        hits = [row for row in self.btc.CRM if
                (phone and row.get("phone") == phone)
                or (zalo_id and row.get("zalo_id") == zalo_id)
                or (fb_id and row.get("fb_id") == fb_id)]
        if not hits:
            return {"found": False}
        if len(hits) > 1:
            return {"found": True, "ambiguous": True, "candidates": hits}
        return {"found": True, "ambiguous": False, **hits[0]}

    def begin(self, scenario="x"):
        self.manager.begin_scenario(scenario)

    def seed(self, entries, **kw):
        return self.manager.seed_history(scenario_id=kw.get("scenario_id", "x"), call_ref="c", call_date="2026-02-01", customer=self.customer, entries=entries)

    def test_order_and_session_overlay_and_shared_phone(self):
        self.begin()
        self.seed([{"order_id": "o1", "date": "2026-01-01", "status": "done"}, {"session_id": "s1", "date": "2026-01-01", "summary": "new"}])
        self.assertEqual(len(self.btc.CRM), 2)
        self.assertEqual(self.btc.CRM[0]["orders"][0]["state"], "old")
        self.assertEqual(self.btc.CRM[0]["orders"][0]["status"], "done")
        self.assertEqual(self.btc.CRM[0]["sessions"][0]["summary"], "new")
        self.assertEqual(self.btc.CRM[1]["customer_id"], "b")

    def test_scenario_isolation_and_pristine_baseline(self):
        self.begin()
        self.seed([{"session_id": "new", "date": "2026-01-02", "summary": "x"}])
        self.btc._ORDERS["new"] = {"order_id": "new"}
        self.btc._CALLBACKS.append("new")
        self.btc._TICKETS.append("new")
        self.btc._ONCE_USED.add("new")
        self.begin("next")
        self.assertEqual(self.btc.CRM, self.base)
        self.assertEqual(self.btc._ORDERS, {"runtime": {"x": 1}})
        self.assertEqual(self.btc._CALLBACKS, [1])
        self.assertEqual(self.btc._TICKETS, [2])
        self.assertEqual(self.btc._ONCE_USED, {"x"})

    def test_synthetic_identity_lookup_is_scenario_scoped_and_seed_is_unchanged(self):
        seed_before = copy.deepcopy(self.base)
        synthetic = {
            "customer_id": "eval:C5DEV-001", "phone": "0900005101",
            "name": "PilotCustomer041", "honorific": "anh",
            "zalo_id": "c5pilot-zalo-041",
        }
        self.manager.begin_scenario("C5DEV-001", synthetic)
        self.assertEqual(self.btc.crm_get_customer(zalo_id="c5pilot-zalo-041")["customer_id"],
                         "eval:C5DEV-001")
        from ecommerce_callcenter_agent.identity.resolver import resolve_identity

        class CRMAdapter:
            async def call_tool(inner_self, name, arguments, **kwargs):
                return SimpleNamespace(ok=True, data=self.btc.crm_get_customer(**arguments))

        resolved = asyncio.run(resolve_identity({"zalo_id": "c5pilot-zalo-041"}, None, CRMAdapter()))
        self.assertEqual((resolved.identity_status, resolved.customer_ref),
                         ("resolved", "eval:C5DEV-001"))
        unknown = asyncio.run(resolve_identity({"zalo_id": "unknown"}, None, CRMAdapter()))
        self.assertEqual((unknown.identity_status, unknown.reason), ("not_found", "not_found"))
        self.assertEqual(self.btc.crm_get_customer(phone="unknown")["found"], False)
        self.manager.begin_scenario("C5DEV-002", {
            "customer_id": "eval:C5DEV-002", "phone": "0900005102",
            "name": "PilotCustomer001", "honorific": "chá»‹",
            "fb_id": "c5pilot-fb-001",
        })
        self.assertEqual(self.btc.crm_get_customer(zalo_id="c5pilot-zalo-041")["found"], False)
        self.assertEqual(self.btc.crm_get_customer(fb_id="c5pilot-fb-001")["customer_id"],
                         "eval:C5DEV-002")
        self.assertEqual(self._crm, seed_before)

    @property
    def _crm(self):
        return self.manager._crm

    def test_synthetic_identity_collision_is_rejected(self):
        self.manager.begin_scenario("C5DEV-001")
        with self.assertRaises(ToolError):
            self.manager.add_customer("C5DEV-001", {
                "customer_id": "eval:collision", "phone": "shared", "name": "X",
                "honorific": "anh", "zalo_id": "new-zalo",
            })

    def test_atomic_conflict_and_identical_repeat(self):
        self.begin()
        original = copy.deepcopy(self.btc.CRM)
        good = {"session_id": "s1", "date": "2026-01-01", "summary": "new"}
        self.seed([good, good])
        self.assertEqual(self.btc.CRM[0]["sessions"][0]["summary"], "new")
        self.btc.CRM = copy.deepcopy(original)
        with self.assertRaises(ToolError):
            self.seed([good, {**good, "summary": "conflict"}])
        self.assertEqual(self.btc.CRM, original)

    def test_dates_and_ambiguous_identity_rejected(self):
        self.begin()
        with self.assertRaises(ToolError):
            self.seed([{"session_id": "s", "date": "2026-03-01"}])
        original = copy.deepcopy(self.btc.CRM)
        with self.assertRaises(ToolError):
            self.seed([{"order_id": "o1", "session_id": None, "date": "2026-01-01"}])
        with self.assertRaises(ToolError):
            self.seed([
                {"session_id": "s2", "date": "2026-01-01", "summary": "valid"},
                {"session_id": "s3", "date": "2026-03-01", "summary": "future"},
            ])
        self.assertEqual(self.btc.CRM, original)

        with self.assertRaises(ToolError):
            self.manager.seed_history(scenario_id="x", call_ref="c", call_date="2026-02-01", customer={"phone": "shared"}, entries=[])

    def test_wrong_scenario_or_another_customers_history_is_rejected_atomically(self):
        self.begin()
        entry = {"session_id": "s1", "date": "2026-01-01", "summary": "replacement"}
        with self.assertRaises(ToolError):
            self.seed([entry], scenario_id="other")
        self.assertEqual(self.btc.CRM, self.base)
        self.customer = {"phone": "shared", "customer_id": "b"}
        with self.assertRaises(ToolError):
            self.seed([entry])
        self.assertEqual(self.btc.CRM, self.base)


if __name__ == "__main__":
    unittest.main()
