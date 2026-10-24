"""Replay the BTC golden dataset through real MCP (issue #9, tool layer).

Covers the T01-T10 test matrix for everything provable below the agent. It deliberately uses
no evaluation framework: `docs/technology_decisions.md` keeps the BTC scorer as the authority, and
adding a dependency is B's call. Deterministic oracle comparison and security invariants need
neither.

Rows that require the model to choose a tool are reported as NOT VERIFIED rather than omitted, so
the matrix never overstates its coverage.

Customer identifiers are resolved from the dataset at run time; the golden file stores selectors.
"""
import asyncio
import importlib.util
import json
import unittest
from pathlib import Path

if importlib.util.find_spec("fastmcp") is None:
    raise unittest.SkipTest(
        "fastmcp is not installed; see docs/COMMERCE_MCP_A1_A2_A3.md section 7")

from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, TrustedContext

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN = REPO_ROOT / "tests" / "golden" / "commerce_golden.json"
CONFIG = REPO_ROOT / "configs" / "mcp.json"


def load_golden() -> dict:
    if not GOLDEN.is_file():
        raise unittest.SkipTest(f"golden dataset absent: regenerate with tests/golden/build_golden.py")
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def resolve_phone(oracle, selector: dict) -> str:
    """Turn a stored selector into a real identifier, which never appears in the golden file."""
    if selector.get("shared_phone"):
        seen, shared = set(), set()
        for customer in oracle.CRM:
            phone = customer["phone"]
            (shared if phone in seen else seen).add(phone)
        if not shared:
            raise unittest.SkipTest("dataset has no shared phone")
        return sorted(shared)[0]
    owns = selector.get("owns_sku")
    if owns:
        match = next(
            (c for c in oracle.CRM
             if any(o.get("sku") == owns for o in c.get("orders") or [])),
            None,
        )
        if match is None:
            raise unittest.SkipTest(f"dataset has no customer owning {owns}")
        return match["phone"]
    raise AssertionError(f"unsupported selector {selector}")


class GoldenToolCases(unittest.IsolatedAsyncioTestCase):
    """One MCP subprocess for the whole matrix; each case reported with subTest."""

    @classmethod
    def setUpClass(cls):
        cls.golden = load_golden()
        cls.oracle = cs.load_btc()

    async def test_every_tool_layer_case_matches_the_oracle(self):
        cases = [c for c in self.golden["cases"]
                 if c["layer"] == "tool" and "tool" in c]
        self.assertGreaterEqual(len(cases), 20, "golden dataset looks truncated")

        async with CommerceMCPClient.from_config(CONFIG, "commerce", timeout=30) as client:
            for case in cases:
                with self.subTest(case=case["id"], row=case["matrix_row"]):
                    await self._run_case(client, case)

    async def _run_case(self, client, case):
        expect = case["expect"]
        args = dict(case["args"])
        context = None

        selector = case.get("customer_selector")
        if selector is not None:
            phone = resolve_phone(self.oracle, selector)
            for key in ("phone", "customer_phone"):
                if key in args:
                    args[key] = phone
        if expect.get("trusted_context"):
            context = TrustedContext(f"golden case {case['id']}")

        result = await client.call_tool(case["tool"], args, trusted_context=context)

        # --- failure expectations -------------------------------------------------
        if "error_kind" in expect:
            self.assertFalse(result.ok, f"{case['id']} was expected to fail")
            self.assertEqual(result.error.kind, expect["error_kind"])
            if "error_code" in expect:
                self.assertEqual(result.error.code, expect["error_code"])
            if expect.get("data_is_none"):
                self.assertIsNone(result.data)
            return

        # --- success expectations ------------------------------------------------
        self.assertTrue(
            result.ok,
            f"{case['id']} failed: {result.error.kind if result.error else '?'} "
            f"{result.error.message if result.error else ''}",
        )
        data = result.data

        if expect.get("no_underscore_keys"):
            self.assertEqual([k for k in data if str(k).startswith("_")], [],
                             "an internal field reached the caller")
        for key in ("final_price_vnd", "list_price_vnd", "in_stock", "qty", "total"):
            if key in expect:
                self.assertEqual(data[key], expect[key], f"{case['id']}: {key} differs from BTC")
        if "items_len" in expect:
            self.assertEqual(len(data["items"]), expect["items_len"])
        if "applied_promos" in expect:
            self.assertEqual([p["promo_code"] for p in data["applied_promos"]],
                             expect["applied_promos"])
        if "expired_promos" in expect:
            self.assertEqual(data["expired_promos"], expect["expired_promos"])
        if "not_applied_exclusive" in expect:
            self.assertEqual(data["not_applied_exclusive"], expect["not_applied_exclusive"])
        if "ineligible_contains" in expect:
            self.assertIn(expect["ineligible_contains"],
                          [p["promo_code"] for p in data["ineligible_promos"]])
        if "must_not_mention_promos" in expect:
            disclosed = (
                {p["promo_code"] for p in data.get("applied_promos", [])}
                | set(data.get("expired_promos", []))
                | {p["promo_code"] for p in data.get("ineligible_promos", [])}
                | set(data.get("not_applied_exclusive", []))
            )
            forbidden = set(expect["must_not_mention_promos"])
            self.assertTrue(forbidden, "case expects at least one unstarted promotion")
            self.assertEqual(forbidden & disclosed, set(),
                             "a promotion that has not started was disclosed")
        if "model_safe" in expect:
            self.assertEqual(result.model_safe, expect["model_safe"])
        if "idempotent_repeat" in expect:
            repeats = [await client.call_tool(case["tool"], args) for _ in
                       range(expect["idempotent_repeat"])]
            for again in repeats:
                self.assertTrue(again.ok)
                self.assertEqual(again.data, data, "a read tool is not idempotent")

        # Every successful case also records the dotted name the BTC scorer matches.
        self.assertEqual(result.business_name, case["tool"])
        self.assertEqual(result.as_tool_call()["name"], case["tool"])


class InvariantTests(unittest.IsolatedAsyncioTestCase):
    """Cross-case invariants: a fault must never be presentable as a success."""

    @classmethod
    def setUpClass(cls):
        cls.golden = load_golden()

    async def test_an_error_result_never_carries_ok_status(self):
        """T10 at the tool layer: a fault must not be presentable as a success."""
        async with CommerceMCPClient.from_config(CONFIG, "commerce", timeout=30) as client:
            probes = [
                ("inventory_check", {"sku": "SKU-DOES-NOT-EXIST", "on": "2026-10-15"}),
                ("inventory_check", {"sku": "SKU-AP-X", "on": "nonsense"}),
                ("inventory_check", {"sku": "SKU-AP-X"}),
                ("order_create", {"sku": "SKU-AP-X"}),
                ("crm_get_customer", {"phone": "0000000000"}),
            ]
            for name, args in probes:
                with self.subTest(tool=name):
                    result = await client.call_tool(name, args)
                    self.assertFalse(result.ok)
                    self.assertIsNotNone(result.error)
                    self.assertEqual(result.status, "error")
                    # A failed call records no result, per contracts.ToolCall.
                    self.assertNotIn("result", result.as_tool_call())

    async def test_no_write_tool_is_reachable_through_the_client(self):
        """The P0 gate forbids a side-effecting tool in week 1."""
        async with CommerceMCPClient.from_config(CONFIG, "commerce", timeout=30) as client:
            every = {t.mcp_name for t in await client.list_tools(visibility="all")}
            for forbidden in ("order_create", "order_update", "schedule_callback",
                              "handoff_transfer"):
                with self.subTest(tool=forbidden):
                    self.assertNotIn(forbidden, every)
                    self.assertIsNone(client.resolve(forbidden))

    async def test_a_span_records_latency_without_leaking_argument_values(self):
        """Roadmap P1-02 needs correlation and latency; it must not become a PII channel."""
        oracle = cs.load_btc()
        phone = resolve_phone(oracle, {"owns_sku": "SKU-AP-X-2024"})
        async with CommerceMCPClient.from_config(CONFIG, "commerce", timeout=30) as client:
            ok = await client.call_tool(
                "pricing_get_quote",
                {"sku": "SKU-AP-PRO", "on": oracle.REF, "customer_phone": phone},
                trusted_context=TrustedContext("span test"),
                correlation_id="turn-abc-1",
            )
            bad = await client.call_tool(
                "inventory_check", {"sku": "SKU-AP-X", "on": "nonsense"},
                correlation_id="turn-abc-2",
            )

        span = ok.as_span()
        self.assertEqual(span["correlation_id"], "turn-abc-1")
        self.assertEqual(span["business_name"], "pricing.get_quote")
        self.assertEqual(span["status"], "ok")
        self.assertEqual(span["arg_names"], ["customer_phone", "on", "sku"])
        self.assertGreaterEqual(span["duration_ms"], 0)
        # The phone is an argument value, so it must not be anywhere in the span.
        self.assertNotIn(phone, json.dumps(span, ensure_ascii=False))
        self.assertNotIn("data", span)

        failed = bad.as_span()
        self.assertEqual(failed["correlation_id"], "turn-abc-2")
        self.assertEqual(failed["error_kind"], "validation")
        self.assertIsNotNone(failed["error_code"])

    async def test_every_tool_call_is_bounded_by_a_deadline(self):
        """The 8s turn budget is only meaningful if each individual call is finite."""
        with self.assertRaises(ValueError):
            CommerceMCPClient.from_config(CONFIG, "commerce", timeout=0)
        async with CommerceMCPClient.from_config(CONFIG, "commerce", timeout=30) as client:
            result = await client.call_tool("catalog_search", {}, timeout=-1)
            self.assertEqual(result.error.code, "invalid_timeout")


class GoldenCoverageTests(unittest.TestCase):
    """The dataset must describe its own limits truthfully."""

    @classmethod
    def setUpClass(cls):
        cls.golden = load_golden()

    def test_all_ten_matrix_rows_are_represented(self):
        rows = {c["matrix_row"] for c in self.golden["cases"]}
        self.assertEqual(sorted(rows), [f"T{n:02d}" for n in range(1, 11)])

    def test_the_dataset_stores_no_customer_identifier(self):
        """Enforced here too, not only by the repo-wide scan."""
        text = GOLDEN.read_text(encoding="utf-8")
        oracle = cs.load_btc()
        identifiers = {
            str(customer[key]) for customer in oracle.CRM
            for key in ("phone", "zalo_id", "fb_id")
            if customer.get(key)
        }
        self.assertEqual([v for v in identifiers if v in text], [])

    def test_cases_needing_a_customer_carry_a_selector(self):
        for case in self.golden["cases"]:
            args = case.get("args") or {}
            needs = {"phone", "customer_phone"} & set(args)
            if needs:
                with self.subTest(case=case["id"]):
                    self.assertIn("customer_selector", case)

    def test_provenance_names_the_oracle_and_the_commit(self):
        provenance = self.golden["provenance"]
        self.assertEqual(provenance["btc_module"], "dataset/btc/eval/mock_tools.py")
        self.assertRegex(provenance["repo_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(provenance["reference_date"], cs.load_btc().REF)

    def test_agent_layer_cases_are_reported_as_not_verified(self):
        """They must stay visible: silently dropping them would overstate coverage."""
        agent_cases = [c for c in self.golden["cases"] if c["layer"] == "agent"]
        self.assertTrue(agent_cases, "the matrix must keep its agent-level rows")
        for case in agent_cases:
            with self.subTest(case=case["id"]):
                self.assertIn("blocked_by", case)
                self.assertNotIn("expect", case)
        self.skipTest(
            f"{len(agent_cases)} agent-layer case(s) NOT VERIFIED: "
            "B's LangGraph tool node (issue #7) does not exist at HEAD. "
            f"ids={[c['id'] for c in agent_cases]}"
        )


if __name__ == "__main__":
    unittest.main()
