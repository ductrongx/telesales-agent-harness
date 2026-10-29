"""Identity rules plus a real stdio CRM round trip; fixture identifiers resolved at run time."""
import json
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from ecommerce_callcenter_agent.agent.contracts import IdentityResult
from ecommerce_callcenter_agent.identity.resolver import resolve_identity
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

ROOT = Path(__file__).resolve().parents[1]
 


class CRMFixture:
    def __init__(self, data=None, ok=True):
        self.data, self.ok = data, ok
        self.calls = []

    async def list_tools(self):
        # Resolver fixture publishes no planner-visible commerce tools.
        return []

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append((name, arguments, kwargs))
        data = self.data.pop(0) if isinstance(self.data, list) else self.data
        if isinstance(data, Exception):
            raise data
        return SimpleNamespace(ok=self.ok, data=data)

class ResolverTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_unknown_ambiguous_and_tool_error(self):
        for hints, data, ok, status, reason in (
            ({}, {}, True, "unresolved", "no_identifier"),
            ({"fb_id": "fixture-id"}, {"found": False}, True, "not_found", "not_found"),
            ({"fb_id": "fixture-id"}, {"found": True, "ambiguous": True, "candidates": [
                {"customer_id": "c1"}, {"customer_id": "c2"}]}, True, "ambiguous", "multiple_candidates"),
            ({"fb_id": "fixture-id"}, None, False, "error", "lookup_failed"),
            ({"fb_id": "fixture-id"}, RuntimeError("transport"), True, "error", "lookup_failed"),
        ):
            result = await resolve_identity(hints, None, CRMFixture(data, ok))
            self.assertEqual((result.identity_status, result.reason), (status, reason))
            self.assertIsNone(result.customer_ref)

        candidate = {"found": True, "ambiguous": False, "customer_id": "fixture-customer",
                     "identities": {"fb_id": "fixture-id"}, "orders": [{"private": "not public"}]}
        crm = CRMFixture(candidate)
        result = await resolve_identity({"fb_id": "fixture-id"}, None, crm)
        self.assertEqual(result.identity_status, "resolved")
        self.assertEqual(result.customer_ref, "fixture-customer")
        self.assertIn("orders", result.matches[0])

    async def test_identifiers_intersect_and_conflict(self):
        crm = CRMFixture([
            {"found": True, "ambiguous": True, "candidates": [
                {"customer_id": "c1", "name": "One"}, {"customer_id": "c2", "name": "Two"}]},
            {"found": True, "ambiguous": False, "customer_id": "c2", "phone": "555"},
        ])
        result = await resolve_identity({"phone": "555", "fb_id": "id"}, None, crm)
        self.assertEqual(result.customer_ref, "c2")
        self.assertEqual(result.identity_status, "resolved")
        crm = CRMFixture([
            {"found": True, "ambiguous": False, "customer_id": "c1"},
            {"found": True, "ambiguous": False, "customer_id": "c2"},
        ])
        result = await resolve_identity({"phone": "555", "fb_id": "id"}, None, crm)
        self.assertEqual(result.reason, "conflicting_identifiers")

    async def test_changed_identifiers_clear_prior_resolution(self):
        prior = IdentityResult(identity_status="resolved", customer_ref="fixture-customer",
            reason="resolved", identifiers={"fb_id": "old"}, matches=[{"customer_id": "fixture-customer"}],
            identity_changed=False)
        result = await resolve_identity({"fb_id": "other-id"}, prior, CRMFixture({"found": False}))
        self.assertTrue(result.identity_changed)
        self.assertIsNone(result.customer_ref)


class RealCRMTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_shared_and_unique_candidate_over_real_stdio(self):
        rows = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(encoding="utf-8"))["customers"]
        counts = Counter(r["phone"] for r in rows)
        shared = next(r for r in rows if counts[r["phone"]] > 1)
        unique = next(r for r in rows if counts[r["phone"]] == 1)
        async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as crm:
            unknown = await resolve_identity({"fb_id": "fixture-does-not-exist"}, None, crm)
            self.assertEqual(unknown.reason, "not_found")
            ambiguous = await resolve_identity({"phone": shared["phone"]}, None, crm)
            self.assertEqual(ambiguous.identity_status, "ambiguous")
            resolved = await resolve_identity({"phone": unique["phone"]}, None, crm)
            self.assertEqual(resolved.customer_ref, unique["customer_id"])
            self.assertEqual(resolved.identity_status, "resolved")
