"""Commerce MCP read behaviour remains faithful to the BTC reference implementation.

Covers issue #3 and the published-contract criterion of issue #9. The BTC reference module is
the oracle: every business assertion
compares the tool result against a second, independent load of ``mock_tools.py`` rather than
against a hardcoded number.

In-memory transport is used for the behavioural tests; A1-T10 spawns a real subprocess to prove
stdout carries protocol frames only.
"""
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

if importlib.util.find_spec("fastmcp") is None:
    # fastmcp is not yet a project dependency: B owns pyproject.toml and uv.lock. Skip rather than
    # error, so the rest of the suite stays green for B and C until `uv add fastmcp` lands.
    raise unittest.SkipTest(
        "fastmcp is not installed; see docs/COMMERCE_MCP_A1_A2_A3.md section 7")

from fastmcp import Client

from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs

REPO_ROOT = Path(__file__).resolve().parents[1]
#: Independent oracle load, so a mistake inside the server cannot mask itself.
ORACLE = cs.load_btc()

# Fixtures chosen from verified BTC data; see docs/COMMERCE_MCP_A1_A2_A3.md section 3.
REF_DATE = ORACLE.REF                      # 2026-10-15
SKU_AIR = "SKU-AP-X"                       # in stock, several promotions
SKU_DATED = "SKU-MB-STR1"                  # stock changes with `on`
SKU_DISCONTINUED = "SKU-AP-X-2024"         # discontinued, has successor
SKU_UNKNOWN = "SKU-DOES-NOT-EXIST"


def _shared_phone():
    """Derive the shared-phone fixture from the dataset instead of hardcoding a CRM identifier.

    Keeps a real phone number out of the source tree, which the issues require, and keeps
    the fixture valid if the seed changes.
    """
    seen, shared = set(), set()
    for customer in ORACLE.CRM:
        phone = customer["phone"]
        (shared if phone in seen else seen).add(phone)
    if not shared:
        raise unittest.SkipTest("dataset has no shared phone to exercise the ambiguous branch")
    return sorted(shared)[0]


def _sole_phone():
    """A phone belonging to exactly one customer, derived from the dataset like the shared one.

    Commerce authorization binds a session only on a unique CRM match, so a test that needs a
    working order path needs a phone that identifies somebody. ``SHARED_PHONE`` is deliberately
    the opposite and binds nobody.
    """
    counts: dict[str, int] = {}
    for customer in ORACLE.CRM:
        counts[customer["phone"]] = counts.get(customer["phone"], 0) + 1
    sole = sorted(phone for phone, count in counts.items() if count == 1)
    if not sole:
        raise unittest.SkipTest("dataset has no uniquely owned phone")
    return sole[0]


SHARED_PHONE = _shared_phone()             # one phone, several customers
SOLE_PHONE = _sole_phone()                 # one phone, exactly one customer
UNUSED_PHONE = "0000000000"                # deliberately absent from the seed


def call(name, args):
    """Call a tool over an in-memory MCP client and return the structured result."""

    async def run():
        async with Client(cs.mcp) as client:
            return await client.call_tool(name, args)

    return asyncio.run(run()).data









class CatalogTests(unittest.TestCase):
    """A1-T04."""

    def test_search_matches_the_oracle(self):
        self.assertEqual(call("catalog_search", {"query": "lọc khí"}),
                         ORACLE.catalog_search(query="lọc khí"))

    def test_items_are_capped_while_total_reports_every_match(self):
        result = call("catalog_search", {})
        self.assertEqual(len(result["items"]), 20)
        self.assertEqual(result["total"], ORACLE.catalog_search()["total"])
        self.assertGreater(result["total"], len(result["items"]))

    def test_a_miss_is_an_empty_result_not_an_error(self):
        result = call("catalog_search", {"query": "khong-ton-tai-xyz"})
        self.assertEqual(result["items"], [])
        self.assertEqual(result["total"], 0)
        self.assertNotIn("error", result)

    def test_discontinued_product_is_hidden_by_query_but_reachable_by_sku(self):
        hidden = call("catalog_search", {"query": ORACLE._BY_SKU[SKU_DISCONTINUED]["name"]})
        self.assertEqual(hidden["items"], [])
        self.assertEqual(len(call("catalog_search", {"sku": SKU_DISCONTINUED})["items"]), 1)


class InventoryTests(unittest.TestCase):
    """A1-T05, A1-T07, A1-T12."""

    def test_result_matches_the_oracle_on_the_date_passed(self):
        for on in ("2026-10-01", REF_DATE, "2026-10-25"):
            with self.subTest(on=on):
                self.assertEqual(call("inventory_check", {"sku": SKU_DATED, "on": on}),
                                 ORACLE.inventory_check(SKU_DATED, on=on))

    def test_the_date_actually_changes_the_answer(self):
        early = call("inventory_check", {"sku": SKU_DATED, "on": "2026-10-15"})
        later = call("inventory_check", {"sku": SKU_DATED, "on": "2026-10-25"})
        self.assertNotEqual(early["qty"], later["qty"])
        self.assertTrue(early["in_stock"])
        self.assertFalse(later["in_stock"])

    def test_unknown_sku_is_a_business_answer_not_a_raised_error(self):
        result = call("inventory_check", {"sku": SKU_UNKNOWN, "on": REF_DATE})
        self.assertEqual(result, {"sku": SKU_UNKNOWN, "error": "unknown_sku"})

    def test_discontinued_sku_reports_its_successor(self):
        result = call("inventory_check", {"sku": SKU_DISCONTINUED, "on": REF_DATE})
        self.assertTrue(result["discontinued"])
        self.assertFalse(result["in_stock"])
        self.assertEqual(result["successor_sku"], "SKU-AP-X")

    def test_out_of_stock_sku_carries_restock_date(self):
        result = call("inventory_check", {"sku": "SKU-XM-4P", "on": REF_DATE})
        self.assertEqual(result["qty"], 0)
        self.assertEqual(result["restock_expected"],
                         ORACLE.inventory_check("SKU-XM-4P", on=REF_DATE)["restock_expected"])


class PricingTests(unittest.TestCase):
    """A1-T06, A1-T07."""

    def test_quote_matches_the_oracle_apart_from_internal_fields(self):
        actual = call("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE})
        expected = {k: v for k, v in ORACLE.pricing_get_quote(SKU_AIR, on=REF_DATE).items()
                    if not k.startswith("_")}
        self.assertEqual(actual, expected)

    def test_internal_price_floor_never_reaches_the_caller(self):
        raw = ORACLE.pricing_get_quote(SKU_AIR, on=REF_DATE)
        self.assertIn("_internal_price_floor_vnd", raw)  # the oracle really does return it
        actual = call("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE})
        self.assertNotIn("_internal_price_floor_vnd", actual)
        self.assertEqual([k for k in actual if k.startswith("_")], [])

    def test_the_date_changes_the_price(self):
        september = call("pricing_get_quote", {"sku": SKU_AIR, "on": "2026-09-25"})
        october = call("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE})
        self.assertNotEqual(september["final_price_vnd"], october["final_price_vnd"])

    def test_price_is_per_unit_and_qty_only_gates_promotions(self):
        one = call("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE, "qty": 1})
        five = call("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE, "qty": 5})
        self.assertEqual(one["final_price_vnd"], five["final_price_vnd"])

    def test_promotion_that_has_not_started_is_not_disclosed(self):
        result = call("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE})
        future = {p["promo_code"] for p in ORACLE.PROMOS if p["start"] > REF_DATE}
        self.assertTrue(future, "fixture expects at least one future promotion in the dataset")
        disclosed = (
            {p["promo_code"] for p in result["applied_promos"]}
            | set(result["expired_promos"])
            | {p["promo_code"] for p in result["ineligible_promos"]}
            | set(result["not_applied_exclusive"])
        )
        self.assertEqual(future & disclosed, set())

    def test_unknown_sku_is_a_business_answer(self):
        self.assertEqual(call("pricing_get_quote", {"sku": SKU_UNKNOWN, "on": REF_DATE}),
                         {"error": "unknown_sku"})


    def test_quote_order_publishes_strict_line_schema(self):
        async def discover():
            async with Client(cs.mcp) as client:
                return next(tool for tool in await client.list_tools()
                            if tool.name == "pricing_quote_order")

        tool = asyncio.run(discover())
        line = tool.input_schema["properties"]["lines"]["items"]
        self.assertEqual(set(line["required"]), {"sku", "qty"})
        self.assertIs(line["additionalProperties"], False)
        self.assertEqual(line["properties"]["qty"]["minimum"], 1)

class CrmTests(unittest.TestCase):
    """A1-T03: the trusted path receives the record unchanged; the three shapes stay distinct."""

    def test_found_record_matches_the_oracle_unchanged(self):
        solo = next(c for c in ORACLE.CRM if c["phone"] != SHARED_PHONE)
        self.assertEqual(call("crm_get_customer", {"phone": solo["phone"]}),
                         ORACLE.crm_get_customer(phone=solo["phone"]))

    def test_missing_customer_reports_not_found(self):
        self.assertEqual(call("crm_get_customer", {"phone": UNUSED_PHONE}), {"found": False})

    def test_shared_phone_returns_candidates_without_a_top_level_profile(self):
        result = call("crm_get_customer", {"phone": SHARED_PHONE})
        self.assertTrue(result["ambiguous"])
        self.assertGreater(len(result["candidates"]), 1)
        for leaked in ("name", "orders", "sessions", "phone"):
            self.assertNotIn(leaked, result)

    def test_calling_with_no_identifier_is_rejected(self):
        with self.assertRaises(Exception) as caught:
            call("crm_get_customer", {})
        self.assertIn("invalid_argument", str(caught.exception))


class ValidationTests(unittest.TestCase):
    """A1-T08: bad input fails loudly and never returns a fabricated success."""

    def test_missing_required_argument_is_rejected(self):
        with self.assertRaises(Exception):
            call("inventory_check", {"sku": SKU_AIR})

    def test_unknown_argument_is_rejected(self):
        with self.assertRaises(Exception):
            call("inventory_check", {"sku": SKU_AIR, "on": REF_DATE, "nope": 1})

    def test_malformed_date_is_rejected_rather_than_coerced(self):
        for bad in ("2026-13-01", "15/10/2026", "2026-10-5", "", "today"):
            with self.subTest(on=bad), self.assertRaises(Exception) as caught:
                call("inventory_check", {"sku": SKU_AIR, "on": bad})
            self.assertIn("invalid_argument", str(caught.exception))

    def test_blank_sku_is_rejected(self):
        with self.assertRaises(Exception) as caught:
            call("inventory_check", {"sku": "   ", "on": REF_DATE})
        self.assertIn("invalid_argument", str(caught.exception))

    def test_unknown_tool_name_is_rejected(self):
        with self.assertRaises(Exception):
            call("order_delete", {"sku": SKU_AIR})




class StdioTests(unittest.TestCase):
    """A1-T01, A1-T10: a real subprocess handshakes, and stdout stays protocol-only."""

    def test_stdout_carries_only_json_frames_and_logs_go_to_stderr(self):
        env = dict(os.environ, COMMERCE_MCP_LOG_LEVEL="DEBUG", PYTHONIOENCODING="utf-8")
        request = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "a1-stdio-test", "version": "0"},
            },
        })
        proc = subprocess.run(
            [sys.executable, "-m", "ecommerce_callcenter_agent.mcp_servers.commerce_server"],
            input=request + "\n", capture_output=True, text=True, encoding="utf-8",
            cwd=str(REPO_ROOT / "src"), env=env, timeout=120,
        )
        frames = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertTrue(frames, f"server produced no protocol output; stderr={proc.stderr[:600]}")
        for line in frames:
            parsed = json.loads(line)  # raises if any non-protocol byte reached stdout
            self.assertEqual(parsed.get("jsonrpc"), "2.0")
        self.assertEqual(json.loads(frames[0])["id"], 1)
        self.assertIn("serverInfo", json.loads(frames[0])["result"])
        # The server logs at DEBUG, so stderr must have content while stdout stayed clean.
        self.assertIn("loaded BTC reference module", proc.stderr)


if __name__ == "__main__":
    unittest.main()
