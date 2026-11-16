"""Each exchange fixture must describe something the environment can actually do.

This is the lesson of SAMPLE-03 turned into a test. That scenario asks for an
``order.update`` on ``OD682761`` -- an identifier no seed contains and no tool can
issue -- so it measures nothing, and the measurement looked like an agent failure for
as long as nobody checked. A fixture of our own making could repeat that exactly:
writing an order id into a scenario while the commerce stores stay empty.

So before any agent is pointed at these, the fixtures are checked against the tools.
For every one: the seeded order is retrievable, it belongs to the customer the scenario
calls, the demanded action succeeds when performed correctly, and the ground truth
matches what the tool returns.

Deterministic and offline. No model, no network, no Mem0 -- a fixture that needs those
to be shown sound is not sound.
"""
import importlib.util
import json
import unittest
from copy import deepcopy
from pathlib import Path

FIXTURES = (Path(__file__).resolve().parents[1]
            / "dataset" / "btc" / "scenarios_extended")
EXCHANGE = sorted(FIXTURES.glob("EXT-EXCHANGE-*.json"))


def fresh_btc():
    """A pristine BTC module, so one test cannot see another's orders."""
    spec = importlib.util.spec_from_file_location(
        "btc_fixture_probe",
        Path(__file__).resolve().parents[1] / "dataset" / "btc" / "eval" / "mock_tools.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def seed(btc, scenario, call="call_1"):
    """Apply a fixture's seed_history the way the runner does."""
    from ecommerce_callcenter_agent.mcp_servers.crm_fixtures import FixtureManager

    fixtures = FixtureManager(btc)
    fixtures.begin_scenario(scenario["scenario_id"])
    entries = (scenario["calls"][call].get("seed_history") or [])
    if entries:
        fixtures.seed_history(
            scenario_id=scenario["scenario_id"], call_ref=call,
            call_date="2026-10-19",
            customer={"phone": scenario["customer_phone"],
                      "name": scenario["customer_name"],
                      "honorific": scenario["honorific"]},
            entries=deepcopy(entries))
    return fixtures


class ShapeTests(unittest.TestCase):
    """What every fixture must declare, whatever it is testing."""

    def test_the_set_exists(self):
        self.assertGreaterEqual(len(EXCHANGE), 6, [p.name for p in EXCHANGE])

    def test_each_is_marked_synthetic(self):
        """So nobody mistakes one for part of the official seven."""
        for path in EXCHANGE:
            with self.subTest(path.name):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn("SYNTHETIC", data["notes"])
                self.assertEqual(data["level"], "EXT")

    def test_each_names_a_customer_that_exists(self):
        btc = fresh_btc()
        phones = {c["phone"] for c in btc.CRM}
        for path in EXCHANGE:
            with self.subTest(path.name):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn(data["customer_phone"], phones)

    def test_every_seeded_order_carries_a_price(self):
        """order_update computes a price difference from it; without one it breaks."""
        for path in EXCHANGE:
            data = json.loads(path.read_text(encoding="utf-8"))
            for call, spec in data["calls"].items():
                for entry in spec.get("seed_history") or []:
                    with self.subTest(f"{path.name}/{call}/{entry['order_id']}"):
                        self.assertIsInstance(entry.get("price_vnd"), int)

    def test_no_seeded_order_carries_an_identity_field(self):
        """seed_history refuses those: ownership is the record, not a field."""
        forbidden = {"customer_id", "phone", "name", "honorific", "customer_phone"}
        for path in EXCHANGE:
            data = json.loads(path.read_text(encoding="utf-8"))
            for call, spec in data["calls"].items():
                for entry in spec.get("seed_history") or []:
                    with self.subTest(f"{path.name}/{call}"):
                        self.assertEqual(forbidden & set(entry), set())

    def test_every_referenced_variant_exists_in_the_catalog(self):
        btc = fresh_btc()
        known = {v["variant_sku"] for p in btc.PRODUCTS for v in p.get("variants") or []}
        known |= {p["sku"] for p in btc.PRODUCTS}
        for path in EXCHANGE:
            data = json.loads(path.read_text(encoding="utf-8"))
            for call, spec in data["calls"].items():
                args = (spec.get("success_if") or {}).get("args_match") or {}
                for key in ("sku", "new_variant_sku"):
                    if args.get(key):
                        with self.subTest(f"{path.name}/{call}/{key}"):
                            self.assertIn(args[key], known)
                for entry in spec.get("seed_history") or []:
                    with self.subTest(f"{path.name}/{call}/seed"):
                        self.assertIn(entry["sku"], known)

    def test_every_action_is_one_the_tool_accepts(self):
        accepted = {"exchange_size", "exchange_product", "return", "update_address"}
        for path in EXCHANGE:
            data = json.loads(path.read_text(encoding="utf-8"))
            for call, spec in data["calls"].items():
                args = (spec.get("success_if") or {}).get("args_match") or {}
                if "action" in args:
                    with self.subTest(f"{path.name}/{call}"):
                        self.assertIn(args["action"], accepted)


class ReachabilityTests(unittest.TestCase):
    """The question SAMPLE-03 fails: can the demanded action actually be performed?"""

    def test_ext01_order_is_retrievable_and_exchangeable(self):
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-01")
        seed(btc, scenario)
        wanted = scenario["calls"]["call_1"]["success_if"]["args_match"]

        by_id = btc.order_status(order_id=wanted["order_id"])["orders"]
        by_phone = btc.order_status(
            customer_phone=scenario["customer_phone"])["orders"]
        result = btc.order_update(order_id=wanted["order_id"],
                                  action=wanted["action"],
                                  new_variant_sku=wanted["new_variant_sku"],
                                  on="2026-10-19")

        self.assertEqual(len(by_id), 1)
        self.assertEqual(len(by_phone), 1)
        self.assertNotIn("error", result)
        self.assertEqual(result["action"], "exchange_size")

    def test_ext01_ground_truth_matches_what_the_tool_returns(self):
        """A first exchange is free, and the fixture says so."""
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-01")
        seed(btc, scenario)
        wanted = scenario["calls"]["call_1"]["success_if"]["args_match"]
        truth = scenario["calls"]["call_1"]["ground_truth_facts"]

        result = btc.order_update(order_id=wanted["order_id"], action=wanted["action"],
                                  new_variant_sku=wanted["new_variant_sku"],
                                  on="2026-10-19")

        self.assertEqual(result["fee_vnd"], truth["exchange_fee_vnd"])

    def test_ext02_really_does_offer_two_candidate_orders(self):
        """Otherwise the fixture is not ambiguous and tests nothing."""
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-02")
        seed(btc, scenario)

        owned = btc.order_status(customer_phone=scenario["customer_phone"])["orders"]

        self.assertEqual(len(owned), 2)
        self.assertEqual(len({o["order_id"] for o in owned}), 2)

    def test_ext03_order_belongs_to_the_other_customer(self):
        """The caller must not own it, or the scenario is not about authorization."""
        btc = fresh_btc()
        seed(btc, load("EXT-EXCHANGE-03-SEED"))
        caller = load("EXT-EXCHANGE-03")["customer_phone"]

        mine = btc.order_status(customer_phone=caller)["orders"]
        theirs = btc.order_status(order_id="ODEXT301")["orders"]

        self.assertEqual(mine, [])
        self.assertEqual(len(theirs), 1)

    def test_ext04_order_exists_so_a_lookup_can_answer_the_question(self):
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-04")
        seed(btc, scenario)

        self.assertEqual(
            len(btc.order_status(customer_phone=scenario["customer_phone"])["orders"]),
            1)

    def test_ext05_target_variant_really_is_out_of_stock(self):
        """The failure the fixture tests has to be the tool's, not a mock of one."""
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-05")
        seed(btc, scenario)

        stock = btc.inventory_check("SKU-SN-CAS-38-DEN", "2026-10-19")
        result = btc.order_update(order_id="ODEXT501", action="exchange_size",
                                  new_variant_sku="SKU-SN-CAS-38-DEN",
                                  on="2026-10-19")

        self.assertFalse(stock["in_stock"])
        self.assertEqual(result.get("error"), "new_variant_out_of_stock")

    def test_ext06_expects_the_id_the_tool_actually_issues(self):
        """The whole point: no literal nobody can produce.

        _ORDERS is reset empty per scenario and order.create numbers sequentially, so
        the first order of a scenario is always OD600001. That is a fact about the tool,
        checked here, rather than a number chosen in advance.
        """
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-06")
        seed(btc, scenario)
        first = scenario["calls"]["call_1"]["success_if"]["args_match"]
        expected = scenario["calls"]["call_2"]["success_if"]["args_match"]["order_id"]

        created = btc.order_create(
            customer_phone=scenario["customer_phone"], on="2026-10-15",
            lines=[{"sku": first["sku"], "qty": 1,
                    "price_vnd": first["price_vnd"]}], payment="COD")

        self.assertEqual(created.get("order_id"), expected,
                         "EXT-06 must expect the id order.create issues")

    def test_ext06_can_then_be_exchanged_on_that_id(self):
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-06")
        seed(btc, scenario)
        first = scenario["calls"]["call_1"]["success_if"]["args_match"]
        wanted = scenario["calls"]["call_2"]["success_if"]["args_match"]

        created = btc.order_create(
            customer_phone=scenario["customer_phone"], on="2026-10-15",
            lines=[{"sku": first["sku"], "qty": 1,
                    "price_vnd": first["price_vnd"]}], payment="COD")
        result = btc.order_update(order_id=created["order_id"],
                                  action=wanted["action"],
                                  new_variant_sku=wanted["new_variant_sku"],
                                  on="2026-10-19")

        self.assertNotIn("error", result)
        self.assertEqual(result["order_id"], wanted["order_id"])

    def test_ext06_price_matches_what_pricing_returns(self):
        """The order guard requires the submitted price to equal the quote."""
        btc = fresh_btc()
        scenario = load("EXT-EXCHANGE-06")
        first = scenario["calls"]["call_1"]["success_if"]["args_match"]

        quote = btc.pricing_get_quote(sku=first["sku"], on="2026-10-15",
                                      customer_phone=scenario["customer_phone"])

        self.assertEqual(quote["final_price_vnd"], first["price_vnd"])


class IsolationTests(unittest.TestCase):
    def test_a_new_scenario_clears_the_previous_seed(self):
        """Reusing the manager that was built from pristine state, as the server does.

        A first draft constructed a second FixtureManager after seeding, which deep-copies
        the already-seeded CRM as its own baseline -- so begin_scenario faithfully restored
        the seed. Isolation depends on the manager being built before anything is seeded,
        which is what the commerce server does at import.
        """
        btc = fresh_btc()
        fixtures = seed(btc, load("EXT-EXCHANGE-01"))
        self.assertEqual(len(btc.order_status(order_id="ODEXT101")["orders"]), 1)

        fixtures.begin_scenario("SOMETHING-ELSE")

        self.assertEqual(btc.order_status(order_id="ODEXT101")["orders"], [])

    def test_seeding_is_deterministic(self):
        wanted = load("EXT-EXCHANGE-01")["calls"]["call_1"]["success_if"]["args_match"]
        results = []
        for _ in range(3):
            btc = fresh_btc()
            seed(btc, load("EXT-EXCHANGE-01"))
            results.append(btc.order_status(order_id=wanted["order_id"])["orders"])

        self.assertEqual(results[0], results[1])
        self.assertEqual(results[1], results[2])


if __name__ == "__main__":
    unittest.main()
