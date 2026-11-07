import copy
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
        self.manager = FixtureManager(self.btc)
        self.customer = {"phone": "shared", "customer_id": "a"}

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
