"""A2 tests: the shared MCP client against a real stdio subprocess.

Covers issue #5. Every call here crosses a real process boundary; nothing imports the
BTC reference module to answer a question the client should have answered, except as an independent
oracle for expected values.

Fault injection uses purpose-built stub servers written to a temporary directory, so transport,
timeout and protocol faults are produced rather than simulated with mocks.
"""
import asyncio
import importlib.util
import os
import sys
import textwrap
import unittest
from pathlib import Path

if importlib.util.find_spec("fastmcp") is None:
    # See tests/test_commerce_mcp_server.py: fastmcp is not a project dependency yet.
    raise unittest.SkipTest(
        "fastmcp is not installed; see docs/COMMERCE_MCP_A1_A2_A3.md section 7")

from ecommerce_callcenter_agent.mcp_servers import commerce_server as cs
from tests.test_commerce_mcp_server import _shared_phone, _sole_phone
from ecommerce_callcenter_agent.tools.mcp_client import (
    CommerceMCPClient,
    ServerConfig,
    TrustedContext,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG = REPO_ROOT / "configs" / "mcp.json"
ORACLE = cs.load_btc()

REF_DATE = ORACLE.REF
SKU_AIR = "SKU-AP-X"
SKU_DATED = "SKU-MB-STR1"
SKU_UNKNOWN = "SKU-DOES-NOT-EXIST"
# Fixtures derived from the dataset, so no CRM identifier is hardcoded here (H07).
SHARED_PHONE = _shared_phone()
# Commerce authorization binds a session only on a unique CRM match, so an order path needs
# a phone that identifies one customer; the shared one deliberately identifies nobody.
SOLE_PHONE = _sole_phone()
UNUSED_PHONE = "0000000000"

#: The real server needs this interpreter to have fastmcp; the config substitutes sys.executable.
_ENV = dict(os.environ, PYTHONIOENCODING="utf-8")


def run(coro):
    return asyncio.run(coro)


def client(**kwargs) -> CommerceMCPClient:
    return CommerceMCPClient.from_config(CONFIG, "commerce", **kwargs)


def stub_server(tmp: Path, body: str) -> ServerConfig:
    """Write a stub stdio server and return a config that launches it."""
    script = tmp / "stub_server.py"
    script.write_text(textwrap.dedent(body), encoding="utf-8")
    return ServerConfig(
        name="stub", command=sys.executable, args=[str(script)], cwd=tmp, env={}
    )


class ConfigTests(unittest.TestCase):
    """configs/mcp.json resolves to something launchable without uv on PATH."""

    def test_python_placeholder_resolves_to_the_running_interpreter(self):
        config = ServerConfig.load(CONFIG, "commerce")
        self.assertEqual(config.command, sys.executable)
        self.assertEqual(config.args[:2], ["-m", "ecommerce_callcenter_agent.mcp_servers"
                                                 ".commerce_server"][:2])

    def test_cwd_is_resolved_against_the_repository_root(self):
        config = ServerConfig.load(CONFIG, "commerce")
        self.assertEqual(config.cwd, (REPO_ROOT / "src").resolve())

    def test_unknown_server_name_is_rejected(self):
        with self.assertRaises(KeyError):
            ServerConfig.load(CONFIG, "does-not-exist")


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    """A2-T01: discovery over a real subprocess, with the trust filter applied."""

    async def test_model_safe_listing_hides_the_crm_tool(self):
        async with client() as mcp:
            names = [t.mcp_name for t in await mcp.list_tools()]
        self.assertNotIn("crm_get_customer", names)

    async def test_model_safe_listing_hides_the_identity_binding_tools(self):
        """Commerce authorization rests on these: a model that could bind could bind as anyone."""
        async with client() as mcp:
            names = [t.mcp_name for t in await mcp.list_tools()]
            refused = await mcp.call_tool("session_bind_call", {"phone": SOLE_PHONE})
        self.assertNotIn("session_bind_call", names)
        self.assertNotIn("session_end_call", names)
        self.assertEqual(refused.error.code, "trusted_tool_requires_context")



    async def test_either_namespace_resolves_to_the_published_name(self):
        async with client() as mcp:
            self.assertEqual(mcp.resolve("inventory.check"), "inventory_check")
            self.assertEqual(mcp.resolve("inventory_check"), "inventory_check")
            self.assertIsNone(mcp.resolve("inventory-check"))


class LiveCallTests(unittest.IsolatedAsyncioTestCase):
    """Public reads execute and their results match the BTC oracle."""

    async def test_three_model_safe_tools_match_the_oracle(self):
        async with client() as mcp:
            catalog = await mcp.call_tool("catalog_search", {"query": "lọc khí"})
            inventory = await mcp.call_tool("inventory_check", {"sku": SKU_AIR, "on": REF_DATE})
            quote = await mcp.call_tool("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE})

        self.assertTrue(catalog.ok and inventory.ok and quote.ok)
        self.assertEqual(catalog.data, ORACLE.catalog_search(query="lọc khí"))
        self.assertEqual(inventory.data, ORACLE.inventory_check(SKU_AIR, on=REF_DATE))
        self.assertEqual(
            quote.data,
            {k: v for k, v in ORACLE.pricing_get_quote(SKU_AIR, on=REF_DATE).items()
             if not k.startswith("_")},
        )

    async def test_crm_tool_runs_only_with_a_trusted_context(self):
        solo = next(c for c in ORACLE.CRM if c["phone"] != SHARED_PHONE)
        async with client() as mcp:
            allowed = await mcp.call_tool(
                "crm_get_customer", {"phone": solo["phone"]},
                trusted_context=TrustedContext("identity resolution"),
            )
        self.assertTrue(allowed.ok)
        self.assertEqual(allowed.data, ORACLE.crm_get_customer(phone=solo["phone"]))
        self.assertFalse(allowed.model_safe)

    async def test_result_carries_the_business_name_for_the_trace(self):
        async with client() as mcp:
            result = await mcp.call_tool("inventory_check", {"sku": SKU_AIR, "on": REF_DATE})
        self.assertEqual(result.business_name, "inventory.check")
        self.assertEqual(result.mcp_name, "inventory_check")
        recorded = result.as_tool_call()
        self.assertEqual(recorded["name"], "inventory.check")
        self.assertEqual(recorded["args"], {"sku": SKU_AIR, "on": REF_DATE})
        self.assertIn("result", recorded)

    async def test_failed_call_retains_error_payload_in_trace(self):
        async with client() as mcp:
            result = await mcp.call_tool("inventory_check", {"sku": SKU_UNKNOWN, "on": REF_DATE})
        self.assertFalse(result.ok)
        self.assertIn("result", result.as_tool_call())
        self.assertEqual(result.as_tool_call()["result"], result.data)

    async def test_two_call_dates_reach_btc_unchanged(self):
        async with client() as mcp:
            early = await mcp.call_tool("inventory_check", {"sku": SKU_DATED, "on": "2026-10-15"})
            late = await mcp.call_tool("inventory_check", {"sku": SKU_DATED, "on": "2026-10-25"})
        self.assertEqual(early.arguments["on"], "2026-10-15")
        self.assertEqual(late.arguments["on"], "2026-10-25")
        self.assertEqual(early.data, ORACLE.inventory_check(SKU_DATED, on="2026-10-15"))
        self.assertEqual(late.data, ORACLE.inventory_check(SKU_DATED, on="2026-10-25"))
        self.assertNotEqual(early.data["qty"], late.data["qty"])

    async def test_duration_is_recorded(self):
        async with client() as mcp:
            result = await mcp.call_tool("catalog_search", {"query": "lọc khí"})
        self.assertGreaterEqual(result.duration_ms, 0)


class ErrorTaxonomyTests(unittest.IsolatedAsyncioTestCase):
    """A2-T03, A2-T04, A2-T05, A2-T08: the five classes stay distinct."""

    async def test_unknown_tool_is_validation_not_transport(self):
        async with client() as mcp:
            result = await mcp.call_tool("order_delete", {"sku": SKU_AIR})
        self.assertEqual(result.error.kind, "validation")
        self.assertEqual(result.error.code, "unknown_tool")

    async def test_missing_argument_is_validation_and_never_reaches_the_server(self):
        async with client() as mcp:
            result = await mcp.call_tool("inventory_check", {"sku": SKU_AIR})
        self.assertEqual(result.error.kind, "validation")
        self.assertEqual(result.error.code, "invalid_arguments")
        self.assertIn("on", result.error.message)

    async def test_unknown_argument_is_validation(self):
        async with client() as mcp:
            result = await mcp.call_tool(
                "inventory_check", {"sku": SKU_AIR, "on": REF_DATE, "nope": 1})
        self.assertEqual(result.error.kind, "validation")
        self.assertIn("nope", result.error.message)

    async def test_wrong_argument_type_is_validation(self):
        async with client() as mcp:
            result = await mcp.call_tool("inventory_check", {"sku": 123, "on": REF_DATE})
        self.assertEqual(result.error.kind, "validation")

    async def test_malformed_date_is_validation_reported_by_the_server(self):
        async with client() as mcp:
            result = await mcp.call_tool("inventory_check", {"sku": SKU_AIR, "on": "15/10/2026"})
        self.assertEqual(result.error.kind, "validation")
        self.assertIn("invalid_argument", result.error.message)

    async def test_unknown_sku_is_business_with_the_payload_preserved(self):
        async with client() as mcp:
            inventory = await mcp.call_tool(
                "inventory_check", {"sku": SKU_UNKNOWN, "on": REF_DATE})
            quote = await mcp.call_tool(
                "pricing_get_quote", {"sku": SKU_UNKNOWN, "on": REF_DATE})
        for result in (inventory, quote):
            with self.subTest(tool=result.business_name):
                self.assertEqual(result.error.kind, "business")
                self.assertEqual(result.error.code, "unknown_sku")
                self.assertEqual(result.data["error"], "unknown_sku")

    async def test_cod_business_refusal_is_retained_in_tool_call_result(self):
        async with client() as mcp:
            identity = TrustedContext("resolved customer", {"phone": SOLE_PHONE})
            quote = await mcp.call_tool(
                "pricing_quote_order", {"lines": [{"sku": SKU_AIR, "qty": 3}],
                                        "on": REF_DATE, "customer_phone": SOLE_PHONE},
                trusted_context=identity,
            )
            prices = [unit["final_price_vnd"] for unit in quote.data["units"]]
            result = await mcp.call_tool(
                "order_create",
                {"customer_phone": SOLE_PHONE, "on": REF_DATE, "payment": "COD",
                 "lines": [{"sku": SKU_AIR, "qty": 1, "price_vnd": price}
                           for price in prices]},
                trusted_context=identity,
            )
        self.assertEqual(result.error.kind, "business")
        self.assertEqual(result.error.code, "cod_limit_exceeded")
        self.assertEqual(result.data["error"], "cod_limit_exceeded")
        self.assertEqual(result.as_tool_call()["result"], result.data)


    async def test_ambiguous_legacy_and_lines_order_is_validation_not_protocol(self):
        async with client() as mcp:
            result = await mcp.call_tool(
                "order_create",
                {"customer_phone": SOLE_PHONE, "on": REF_DATE, "sku": SKU_AIR,
                 "price_vnd": 1, "lines": [{"sku": SKU_AIR, "qty": 1, "price_vnd": 1}]},
                trusted_context=TrustedContext("resolved customer", {"phone": SOLE_PHONE}),
            )
        self.assertEqual(result.error.kind, "validation")
    async def test_empty_catalog_result_is_success_not_an_error(self):
        async with client() as mcp:
            result = await mcp.call_tool("catalog_search", {"query": "khong-ton-tai-xyz"})
        self.assertTrue(result.ok)
        self.assertEqual(result.data["total"], 0)

    async def test_customer_not_found_is_success_not_an_error(self):
        async with client() as mcp:
            result = await mcp.call_tool(
                "crm_get_customer", {"phone": UNUSED_PHONE},
                trusted_context=TrustedContext("identity resolution"),
            )
        self.assertTrue(result.ok)
        self.assertEqual(result.data, {"found": False})

    async def test_failure_maps_onto_the_project_error_contract(self):
        async with client() as mcp:
            result = await mcp.call_tool("order_delete", {})
        error = result.error.as_contract_error()
        self.assertEqual(error.source, "mcp")
        self.assertEqual(error.code, "unknown_tool")


class TrustBoundaryTests(unittest.IsolatedAsyncioTestCase):
    """A2-T10, A2-T11: a model-originated caller cannot reach CRM or personal arguments."""

    async def test_crm_without_context_is_refused_before_any_call(self):
        async with client() as mcp:
            result = await mcp.call_tool("crm_get_customer", {"phone": SHARED_PHONE})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.kind, "validation")
        self.assertEqual(result.error.code, "trusted_tool_requires_context")
        self.assertIsNone(result.data)

    async def test_dotted_business_name_does_not_bypass_the_trust_check(self):
        async with client() as mcp:
            result = await mcp.call_tool("crm.get_customer", {"phone": SHARED_PHONE})
        self.assertEqual(result.error.code, "trusted_tool_requires_context")

    async def test_model_cannot_pass_a_customer_phone_to_pricing(self):
        async with client() as mcp:
            result = await mcp.call_tool(
                "pricing_get_quote",
                {"sku": SKU_AIR, "on": REF_DATE, "customer_phone": SHARED_PHONE},
            )
        self.assertEqual(result.error.kind, "validation")
        self.assertEqual(result.error.code, "trusted_argument_requires_context")

    async def test_nested_handoff_identity_requires_host_context(self):
        async with client() as mcp:
            result = await mcp.call_tool(
                "handoff.transfer",
                {"brief": {"customer_phone": SHARED_PHONE, "customer_name": "Other caller"}},
            )
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, "trusted_argument_requires_context")
        self.assertIsNone(result.data)

    async def test_trusted_caller_may_pass_a_customer_phone(self):
        async with client() as mcp:
            result = await mcp.call_tool(
                "pricing_get_quote",
                {"sku": SKU_AIR, "on": REF_DATE, "customer_phone": SHARED_PHONE},
                trusted_context=TrustedContext("promotion eligibility"),
            )
        self.assertTrue(result.ok)

    async def test_internal_price_floor_is_absent_from_a_quote(self):
        async with client() as mcp:
            result = await mcp.call_tool("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE})
        self.assertIn("_internal_price_floor_vnd",
                      ORACLE.pricing_get_quote(SKU_AIR, on=REF_DATE))
        self.assertEqual([k for k in result.data if k.startswith("_")], [])

    async def test_an_unlabelled_tool_is_treated_as_trusted(self):
        """Fail safe: a server that forgets the visibility meta must not expose the tool."""
        import tempfile

        body = '''
            from fastmcp import FastMCP
            mcp = FastMCP("stub")

            @mcp.tool(name="mystery", description="no visibility metadata at all")
            def mystery() -> dict:
                return {"ok": True}

            if __name__ == "__main__":
                mcp.run(transport="stdio")
        '''
        with tempfile.TemporaryDirectory() as tmp:
            config = stub_server(Path(tmp), body)
            async with CommerceMCPClient(config, timeout=30) as mcp:
                visible = [t.mcp_name for t in await mcp.list_tools()]
                result = await mcp.call_tool("mystery", {})
        self.assertEqual(visible, [])
        self.assertEqual(result.error.code, "trusted_tool_requires_context")


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    """A2-T06, A2-T07, A2-T09: bounded, cleaned up, and no orphan process."""

    async def test_repeated_open_and_close_leaves_no_orphan_process(self):
        import gc

        pids = []
        for _ in range(5):
            mcp = client()
            async with mcp:
                result = await mcp.call_tool("catalog_search", {"query": "lọc khí"})
                self.assertTrue(result.ok)
                process = getattr(mcp._client.transport, "_process", None)
                if process is not None and getattr(process, "pid", None):
                    pids.append(process.pid)
            self.assertTrue(mcp._closed)
        gc.collect()
        await asyncio.sleep(0.5)
        for pid in pids:
            with self.subTest(pid=pid):
                self.assertFalse(_process_alive(pid), f"subprocess {pid} outlived its client")

    async def test_close_is_idempotent(self):
        mcp = client()
        async with mcp:
            pass
        await mcp.aclose()
        await mcp.aclose()
        self.assertTrue(mcp._closed)

    async def test_call_after_close_raises_a_programming_error(self):
        mcp = client()
        async with mcp:
            pass
        with self.assertRaises(RuntimeError):
            await mcp.call_tool("catalog_search", {})

    async def test_unstartable_server_is_a_connection_error_not_a_hang(self):
        config = ServerConfig(
            name="broken", command=sys.executable,
            args=["-c", "import sys; sys.exit(3)"], cwd=REPO_ROOT, env={},
        )
        with self.assertRaises((ConnectionError, Exception)):
            async with CommerceMCPClient(config, timeout=20):
                pass

    async def test_a_stalled_tool_times_out_within_the_deadline(self):
        import tempfile
        import time as clock

        body = '''
            import time
            from fastmcp import FastMCP
            mcp = FastMCP("stub")

            @mcp.tool(name="stall", description="sleeps far past any client deadline",
                      meta={"visibility": "model_safe", "business_name": "stub.stall"})
            def stall() -> dict:
                time.sleep(60)
                return {"ok": True}

            if __name__ == "__main__":
                mcp.run(transport="stdio")
        '''
        with tempfile.TemporaryDirectory() as tmp:
            config = stub_server(Path(tmp), body)
            async with CommerceMCPClient(config, timeout=30) as mcp:
                started = clock.perf_counter()
                result = await mcp.call_tool("stall", {}, timeout=2.0)
                elapsed = clock.perf_counter() - started
        self.assertEqual(result.error.kind, "timeout")
        self.assertEqual(result.error.code, "tool_timeout")
        self.assertIn("unknown", result.error.message)
        self.assertLess(elapsed, 20, "timeout was not bounded by the deadline")

    async def test_server_dying_mid_call_is_a_transport_or_protocol_fault_not_a_fake_success(self):
        import tempfile

        body = '''
            import os
            from fastmcp import FastMCP
            mcp = FastMCP("stub")

            @mcp.tool(name="suicide", description="terminates the process during the call",
                      meta={"visibility": "model_safe", "business_name": "stub.suicide"})
            def suicide() -> dict:
                os._exit(1)

            if __name__ == "__main__":
                mcp.run(transport="stdio")
        '''
        with tempfile.TemporaryDirectory() as tmp:
            config = stub_server(Path(tmp), body)
            async with CommerceMCPClient(config, timeout=20) as mcp:
                result = await mcp.call_tool("suicide", {}, timeout=10.0)
        self.assertFalse(result.ok)
        self.assertIn(result.error.kind, ("transport", "protocol", "timeout"))
        self.assertIsNone(result.data)

    async def test_zero_timeout_is_rejected_rather_than_meaning_unbounded(self):
        async with client() as mcp:
            result = await mcp.call_tool("catalog_search", {}, timeout=0)
        self.assertEqual(result.error.code, "invalid_timeout")
        with self.assertRaises(ValueError):
            client(timeout=0)


class ConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    """A2-T13: concurrent reads stay correct under the serialising policy."""

    async def test_concurrent_calls_return_their_own_results(self):
        async with client() as mcp:
            results = await asyncio.gather(
                mcp.call_tool("inventory_check", {"sku": SKU_DATED, "on": "2026-10-15"}),
                mcp.call_tool("inventory_check", {"sku": SKU_DATED, "on": "2026-10-25"}),
                mcp.call_tool("pricing_get_quote", {"sku": SKU_AIR, "on": REF_DATE}),
                mcp.call_tool("catalog_search", {"query": "lọc khí"}),
            )
        early, late, quote, catalog = results
        self.assertTrue(all(r.ok for r in results))
        self.assertEqual(early.data, ORACLE.inventory_check(SKU_DATED, on="2026-10-15"))
        self.assertEqual(late.data, ORACLE.inventory_check(SKU_DATED, on="2026-10-25"))
        self.assertEqual(quote.business_name, "pricing.get_quote")
        self.assertEqual(catalog.business_name, "catalog.search")


def _process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import subprocess

        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, timeout=60,
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


if __name__ == "__main__":
    unittest.main()
