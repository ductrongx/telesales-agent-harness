"""End-to-end coverage for trusted evaluation-only CRM fixture setup."""
import json
import hashlib
import os
import unittest
from pathlib import Path

from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, TrustedContext

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "mcp.json"


def crm_customer(customer_id):
    customers = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(
        encoding="utf-8"))["customers"]
    return next(customer for customer in customers if customer["customer_id"] == customer_id)


class EvaluationFixtureMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_synthetic_identity_uses_normal_lookup_and_is_scenario_isolated(self):
        from ecommerce_callcenter_agent.identity.resolver import resolve_identity

        seed_path = ROOT / "dataset/btc/catalog/crm_seed.json"
        before = hashlib.sha256(seed_path.read_bytes()).hexdigest()
        async with CommerceMCPClient.from_config(CONFIG, evaluation_mode=True) as mcp:
            await mcp.begin_scenario("synthetic-A", {
                "customer_id": "eval:synthetic-A", "phone": "0900005101",
                "name": "Pilot A", "honorific": "anh", "zalo_id": "c5pilot-zalo-041",
            })
            resolved = await resolve_identity({"zalo_id": "c5pilot-zalo-041"}, None, mcp)
            self.assertEqual((resolved.identity_status, resolved.customer_ref),
                             ("resolved", "eval:synthetic-A"))
            missing = await resolve_identity({"zalo_id": "unknown-synthetic"}, None, mcp)
            self.assertEqual((missing.identity_status, missing.reason), ("not_found", "not_found"))

            await mcp.begin_scenario("synthetic-B", {
                "customer_id": "eval:synthetic-B", "phone": "0900005102",
                "name": "Pilot B", "honorific": "chị", "fb_id": "c5pilot-fb-001",
            })
            leaked = await resolve_identity({"zalo_id": "c5pilot-zalo-041"}, None, mcp)
            self.assertEqual((leaked.identity_status, leaked.reason), ("not_found", "not_found"))
            resolved_b = await resolve_identity({"fb_id": "c5pilot-fb-001"}, None, mcp)
            self.assertEqual(resolved_b.customer_ref, "eval:synthetic-B")
        self.assertEqual(hashlib.sha256(seed_path.read_bytes()).hexdigest(), before)

    async def test_history_overlay_is_scenario_scoped_and_trusted(self):
        parent_env = os.environ.get("COMMERCE_EVAL_FIXTURES")
        client = CommerceMCPClient.from_config(CONFIG, evaluation_mode=True)
        async with client as mcp:
            discovered = await mcp.list_tools("all")
            fixture_names = {tool.business_name for tool in discovered}
            self.assertIn("evaluation.begin_scenario", fixture_names)
            self.assertIn("evaluation.seed_history", fixture_names)
            self.assertNotIn("evaluation.begin_scenario", {
                tool.business_name for tool in await mcp.list_tools()
            })

            denied = await mcp.call_tool(
                "evaluation.begin_scenario", {"scenario_id": "untrusted"}
            )
            self.assertFalse(denied.ok)

            await mcp.begin_scenario("fixture-overlay")
            phone = crm_customer("C034")["phone"]
            baseline = await mcp.call_tool(
                "crm.get_customer", {"phone": phone},
                trusted_context=TrustedContext("fixture test lookup"),
            )
            self.assertTrue(baseline.ok)
            self.assertTrue(baseline.data["ambiguous"])
            self.assertEqual(len(baseline.data["candidates"]), 2)

            await mcp.seed_history(
                scenario_id="fixture-overlay",
                call_ref="call-next",
                call_date="2026-11-01",
                customer={"phone": phone, "customer_id": "C034", "name": "Loan", "honorific": "cô"},
                entries=[{"session_id": "EVAL-OLD-LOAN", "date": "2026-10-30", "summary": "fixture history"}],
            )
            overlaid = await mcp.call_tool(
                "crm.get_customer", {"phone": phone},
                trusted_context=TrustedContext("fixture test lookup"),
            )
            self.assertTrue(overlaid.ok)
            self.assertTrue(overlaid.data["ambiguous"])
            self.assertEqual(len(overlaid.data["candidates"]), 2)
            candidates = {candidate["customer_id"]: candidate for candidate in overlaid.data["candidates"]}
            self.assertIn("EVAL-OLD-LOAN", {entry["session_id"] for entry in candidates["C034"]["sessions"]})
            self.assertNotIn("EVAL-OLD-LOAN", {entry["session_id"] for entry in candidates["C035"]["sessions"]})

            await mcp.begin_scenario("fixture-overlay-reset")
            reset = await mcp.call_tool(
                "crm.get_customer", {"phone": phone},
                trusted_context=TrustedContext("fixture test lookup"),
            )
            self.assertTrue(reset.ok)
            self.assertTrue(reset.data["ambiguous"])
            self.assertNotIn("EVAL-OLD-LOAN", {
                entry["session_id"]
                for candidate in reset.data["candidates"]
                for entry in candidate["sessions"]
            })
        self.assertEqual(os.environ.get("COMMERCE_EVAL_FIXTURES"), parent_env)

    async def test_default_server_hides_fixture_endpoints(self):
        async with CommerceMCPClient.from_config(CONFIG) as mcp:
            names = {tool.business_name for tool in await mcp.list_tools("all")}
            self.assertNotIn("evaluation.begin_scenario", names)
            self.assertNotIn("evaluation.seed_history", names)
            denied = await mcp.call_tool(
                "evaluation.begin_scenario", {"scenario_id": "untrusted"},
                trusted_context=TrustedContext("test context"),
            )
            self.assertFalse(denied.ok)

    async def test_fixture_wrappers_require_evaluation_mode(self):
        client = CommerceMCPClient.from_config(CONFIG)
        with self.assertRaisesRegex(RuntimeError, "evaluation_mode=True"):
            await client.begin_scenario("not-enabled")
        with self.assertRaisesRegex(RuntimeError, "evaluation_mode=True"):
            await client.seed_history(
                scenario_id="not-enabled", call_ref="call", call_date="2026-11-01",
                customer={"phone": "unused"}, entries=[],
            )

    async def test_generated_public_histories_are_imported_without_duplicate_records(self):
        from ecommerce_callcenter_agent.evaluation.scenarios import load_scenarios

        plans = load_scenarios(ROOT / "dataset/generated/test_set/public")
        async with CommerceMCPClient.from_config(CONFIG, evaluation_mode=True) as mcp:
            for plan in plans:
                await mcp.begin_scenario(plan.scenario_id)
                for call in plan.calls:
                    entries = call.spec.get("seed_history", [])
                    if not entries:
                        continue
                    with self.subTest(scenario=plan.scenario_id, call=call.call):
                        prior = await mcp.call_tool(
                            "crm.get_customer", {"phone": plan.customer_phone},
                            trusted_context=TrustedContext("fixture overlay baseline"))
                        self.assertTrue(prior.ok)
                        prior_records = (prior.data["candidates"] if prior.data.get("ambiguous")
                                         else [prior.data])
                        prior_record = next(c for c in prior_records if c["name"] == plan.customer_name)
                        expected_entries = []
                        for entry in entries:
                            id_key = "order_id" if "order_id" in entry else "session_id"
                            group = "orders" if id_key == "order_id" else "sessions"
                            existing = next((item for item in prior_record[group]
                                             if item[id_key] == entry[id_key]), {})
                            expected_entries.append({**existing, **entry})
                        for _ in range(2):
                            await mcp.seed_history(
                                scenario_id=plan.scenario_id, call_ref=call.call,
                                call_date=call.call_date.isoformat(),
                                customer={"phone": plan.customer_phone, "name": plan.customer_name,
                                          "honorific": plan.honorific},
                                entries=entries,
                            )
                        result = await mcp.call_tool(
                            "crm.get_customer", {"phone": plan.customer_phone},
                            trusted_context=TrustedContext("fixture import verification"))
                        self.assertTrue(result.ok)
                        data = result.data
                        records = data["candidates"] if data.get("ambiguous") else [data]
                        record = next(c for c in records if c["name"] == plan.customer_name)
                        for entry in expected_entries:
                            id_key = "order_id" if "order_id" in entry else "session_id"
                            group = "orders" if id_key == "order_id" else "sessions"
                            matches = [item for item in record[group]
                                       if item[id_key] == entry[id_key]]
                            self.assertEqual(len(matches), 1)
                            # seed_history overlays the supplied fields; richer
                            # seeded CRM records retain fields such as tracking.
                            self.assertEqual({key: matches[0][key] for key in entry}, entry)


if __name__ == "__main__":
    unittest.main()
