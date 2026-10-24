"""A1 tests: the commerce MCP server publishes exactly the four BTC read tools, faithfully.

Covers issue #3 and the published-contract criterion of issue #9. The BTC reference module is
the oracle: every business assertion
compares the tool result against a second, independent load of ``mock_tools.py`` rather than
against a hardcoded number.

In-memory transport is used for the behavioural tests; A1-T10 spawns a real subprocess to prove
stdout carries protocol frames only.
"""
import ast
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


SHARED_PHONE = _shared_phone()             # one phone, several customers
UNUSED_PHONE = "0000000000"                # deliberately absent from the seed


def call(name, args):
    """Call a tool over an in-memory MCP client and return the structured result."""

    async def run():
        async with Client(cs.mcp) as client:
            return await client.call_tool(name, args)

    return asyncio.run(run()).data


def tools():
    async def run():
        async with Client(cs.mcp) as client:
            return await client.list_tools()

    return asyncio.run(run())


class ToolSurfaceTests(unittest.TestCase):
    """A1-T02, A1-T11: exactly four read tools, with schemas a model can act on."""

    def test_publishes_exactly_the_four_read_tools(self):
        self.assertEqual(
            sorted(t.name for t in tools()),
            ["catalog_search", "crm_get_customer", "inventory_check", "pricing_get_quote"],
        )

    def test_no_write_or_handoff_tool_is_reachable(self):
        published = {t.name for t in tools()}
        for forbidden in (
            "order_create", "order.create", "order_update", "order_status",
            "schedule_callback", "handoff_transfer",
        ):
            self.assertNotIn(forbidden, published)

    def test_published_names_are_provider_safe_and_map_to_business_names(self):
        import re

        pattern = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
        for tool in tools():
            with self.subTest(tool=tool.name):
                self.assertRegex(tool.name, pattern)
                self.assertIn(tool.name, cs.BUSINESS)
                self.assertEqual(tool.meta["business_name"], cs.BUSINESS[tool.name])

    def test_business_names_are_the_dotted_names_the_scorer_matches(self):
        self.assertEqual(
            sorted(cs.BUSINESS.values()),
            ["catalog.search", "crm.get_customer", "inventory.check", "pricing.get_quote"],
        )

    def test_crm_is_the_only_trusted_tool_and_is_marked_as_such(self):
        visibility = {t.name: t.meta["visibility"] for t in tools()}
        self.assertEqual(visibility["crm_get_customer"], "trusted")
        for name in ("catalog_search", "inventory_check", "pricing_get_quote"):
            self.assertEqual(visibility[name], "model_safe")
        self.assertEqual(set(cs.TRUSTED), {"crm_get_customer"})

    def test_date_bearing_tools_require_on_so_the_btc_default_cannot_apply(self):
        schemas = {t.name: t.input_schema for t in tools()}
        for name in ("inventory_check", "pricing_get_quote"):
            with self.subTest(tool=name):
                self.assertIn("on", schemas[name]["required"])
        # The other two take no business date at all.
        for name in ("catalog_search", "crm_get_customer"):
            self.assertNotIn("on", schemas[name].get("properties", {}))

    def test_every_tool_describes_itself_well_enough_for_the_model_to_choose(self):
        for tool in tools():
            with self.subTest(tool=tool.name):
                self.assertIsNotNone(tool.description)
                self.assertGreater(len(tool.description), 120)
                for prop in tool.input_schema.get("properties", {}).values():
                    self.assertIn("description", prop)

    def test_descriptions_state_the_traps_a_model_would_otherwise_miss(self):
        described = {t.name: t.description for t in tools()}
        self.assertIn("20", described["catalog_search"])          # items truncation
        self.assertIn("total", described["catalog_search"])
        self.assertIn("discontinued", described["catalog_search"])
        self.assertIn("ONE unit", described["pricing_get_quote"])  # per-unit price
        self.assertIn("not started", described["pricing_get_quote"])
        self.assertIn("call date", described["inventory_check"])


class PublishedContractTests(unittest.TestCase):
    """Issue #9: the published contract must match the real `list_tools`, not intent.

    Parses the mapping table in `docs/tool_contract.md` and compares it against the live server, so
    the document cannot drift from the code without a test going red.
    """

    @classmethod
    def setUpClass(cls):
        cls.doc_path = REPO_ROOT / "docs" / "tool_contract.md"
        if not cls.doc_path.is_file():
            raise unittest.SkipTest("docs/tool_contract.md is absent")
        cls.text = cls.doc_path.read_text(encoding="utf-8")
        cls.tools = {t.name: t for t in tools()}

    def _documented_rows(self):
        """Rows of the business/MCP/visibility table: | `a.b` | `a_b` | ... | visibility |."""
        import re

        pattern = re.compile(
            r"^\|\s*`([a-z]+\.[a-z_]+)`\s*\|\s*`([a-z_]+)`\s*\|([^|]*)\|\s*\*{0,2}(\w+)\*{0,2}\s*\|",
            re.M,
        )
        return [
            {"business": m.group(1), "mcp": m.group(2),
             "offered": m.group(3).strip().strip("*").lower(), "visibility": m.group(4)}
            for m in pattern.finditer(self.text)
        ]

    def test_the_document_actually_contains_the_mapping_table(self):
        rows = self._documented_rows()
        self.assertEqual(len(rows), 4, f"expected 4 documented tools, parsed {len(rows)}")

    def test_documented_names_match_the_live_server_exactly(self):
        rows = self._documented_rows()
        self.assertEqual(
            sorted(r["mcp"] for r in rows), sorted(self.tools),
            "docs/tool_contract.md and list_tools disagree on the published names",
        )
        for row in rows:
            with self.subTest(tool=row["mcp"]):
                self.assertEqual(self.tools[row["mcp"]].meta["business_name"], row["business"])

    def test_documented_visibility_matches_the_live_metadata(self):
        for row in self._documented_rows():
            with self.subTest(tool=row["mcp"]):
                self.assertEqual(self.tools[row["mcp"]].meta["visibility"], row["visibility"])

    def test_the_document_marks_crm_as_not_offered_to_the_model(self):
        crm = next(r for r in self._documented_rows() if r["mcp"] == "crm_get_customer")
        self.assertIn("no", crm["offered"])
        for row in self._documented_rows():
            if row["mcp"] != "crm_get_customer":
                self.assertIn("yes", row["offered"])

    def test_required_on_is_documented_for_exactly_the_tools_that_require_it(self):
        live_required = {
            name: "on" in (tool.input_schema.get("required") or [])
            for name, tool in self.tools.items()
        }
        self.assertEqual(
            live_required,
            {"crm_get_customer": False, "catalog_search": False,
             "inventory_check": True, "pricing_get_quote": True},
        )
        # The document must say so in prose, since that is what a reader acts on, and must warn
        # about the BTC default that the requirement exists to defeat.
        self.assertIn("`on` is **required", self.text)
        self.assertIn("BTC default", self.text)
        for tool in ("inventory_check", "pricing_get_quote"):
            with self.subTest(tool=tool):
                section = self.text.split(f"→ `{tool}`", 1)[1].split("###", 1)[0]
                self.assertRegex(section, r"\|\s*`on`\s*\|[^|]*\|\s*\*\*yes\*\*\s*\|")

    def test_the_document_states_the_per_unit_price_rule(self):
        self.assertIn("ONE unit", self.text)
        self.assertIn("not multiplied by `qty`", self.text)

    def test_the_document_states_the_internal_field_is_stripped(self):
        self.assertIn("_internal_price_floor_vnd", self.text)
        self.assertIn("stripped", self.text)

    def test_readme_documents_the_start_command_that_actually_works(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(
            "uv run --directory src python -m "
            "ecommerce_callcenter_agent.mcp_servers.commerce_server",
            readme,
        )
        self.assertIn("uv add fastmcp", readme)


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
            call("order_create", {"sku": SKU_AIR})


class RuntimeTests(unittest.TestCase):
    """A1-T09: one BTC runtime for the server lifetime."""

    def test_btc_module_object_is_stable_across_calls(self):
        before = cs.BTC
        call("inventory_check", {"sku": SKU_AIR, "on": REF_DATE})
        call("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE})
        self.assertIs(cs.BTC, before)

    def test_server_module_never_reloads_btc_inside_a_tool(self):
        source = (REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "mcp_servers"
                  / "commerce_server.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        tool_functions = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name in cs.BUSINESS
        ]
        self.assertEqual(len(tool_functions), 4)
        for func in tool_functions:
            called = {
                child.func.id for child in ast.walk(func)
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
            }
            self.assertNotIn("load_btc", called)

    def test_a_owned_modules_never_read_the_machine_clock(self):
        a_owned = [
            REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "mcp_servers" / "commerce_server.py",
            REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "tools" / "mcp_client.py",
        ]
        for path in a_owned:
            if not path.is_file():
                continue
            with self.subTest(path=path.name):
                source = path.read_text(encoding="utf-8")
                for forbidden in ("datetime.now(", "date.today(", "time.time("):
                    self.assertNotIn(forbidden, source)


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
