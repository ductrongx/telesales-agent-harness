"""Identity rules plus a real stdio CRM round trip; fixture identifiers resolved at run time."""
import json
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from ecommerce_callcenter_agent.agent.contracts import IdentityResult, PerceptionResult
from ecommerce_callcenter_agent.identity.evidence import IdentityEvidence
from ecommerce_callcenter_agent.identity.resolver import resolve_identity
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

ROOT = Path(__file__).resolve().parents[1]
PERCEPTION = PerceptionResult(intent="inquiry", entities=[], uncertainties=[])


def evidence(ref="fixture-customer", session="test-session", expired=False):
    return IdentityEvidence(session, ref, "internal_demo", datetime.now(timezone.utc)
                            + timedelta(minutes=-1 if expired else 5))


class CRMFixture:
    def __init__(self, data=None, ok=True):
        self.data, self.ok = data, ok
        self.calls = []

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append((name, arguments, kwargs))
        if isinstance(self.data, Exception):
            raise self.data
        return SimpleNamespace(ok=self.ok, data=self.data)


class ResolverTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_unknown_ambiguous_and_tool_error(self):
        for hints, data, ok, reason in (
            ({}, {}, True, "no_identifier"),
            ({"fb_id": "fixture-id"}, {"found": False}, True, "not_found"),
            ({"fb_id": "fixture-id"}, {"found": True, "ambiguous": True}, True, "multiple_candidates"),
            ({"fb_id": "fixture-id"}, None, False, "lookup_failed"),
            ({"fb_id": "fixture-id"}, RuntimeError("transport"), True, "lookup_failed"),
        ):
            with self.subTest(reason=reason):
                result = await resolve_identity(hints, PERCEPTION, None, (), CRMFixture(data, ok))
                self.assertEqual(result.reason, reason)
                self.assertIsNone(result.customer_ref)

    async def test_one_candidate_needs_real_host_evidence(self):
        candidate = {"found": True, "customer_id": "fixture-customer",
                     "identities": {"fb_id": "fixture-id"}, "orders": [{"private": "not public"}]}
        crm = CRMFixture(candidate)
        for items in ((), (evidence(expired=True),), ({"verified": True},), (evidence("wrong-subject"),)):
            with self.subTest(items=type(items[0]).__name__ if items else "none"):
                result = await resolve_identity({"fb_id": "fixture-id"}, PERCEPTION, None, items, crm)
                self.assertEqual(result.reason, "verification_required")
        result = await resolve_identity({"fb_id": "fixture-id"}, PERCEPTION, None, (evidence(),), crm)
        self.assertEqual(result.identity_status, "verified")
        self.assertNotIn("orders", result.model_dump())
        self.assertIsNotNone(crm.calls[-1][2]["trusted_context"])

    async def test_conflicting_hints_and_revocation(self):
        prior = IdentityResult(identity_status="verified", customer_ref="fixture-customer",
                               reason="verified", pending_checks=[], identity_changed=False)
        crm = CRMFixture({"found": False})
        result = await resolve_identity({"fb_id": "other-id"}, PERCEPTION, prior, (), crm)
        self.assertTrue(result.identity_changed)
        self.assertIsNone(result.customer_ref)
        crm.data = {"found": True, "customer_id": "fixture-customer", "identities": {"fb_id": "other"}}
        result = await resolve_identity({"fb_id": "fixture-id"}, PERCEPTION, prior, (evidence(),), crm)
        self.assertEqual(result.identity_status, "unverified")


class RealCRMTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_shared_and_unique_candidate_over_real_stdio(self):
        rows = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(encoding="utf-8"))["customers"]
        counts = Counter(r["phone"] for r in rows)
        shared = next(r for r in rows if counts[r["phone"]] > 1)
        unique = next(r for r in rows if counts[r["phone"]] == 1)
        async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as crm:
            unknown = await resolve_identity({"fb_id": "fixture-does-not-exist"}, PERCEPTION, None, (), crm)
            self.assertEqual(unknown.reason, "not_found")
            ambiguous = await resolve_identity({"phone": shared["phone"]}, PERCEPTION, None, (), crm)
            self.assertEqual(ambiguous.identity_status, "ambiguous")
            hints = {"phone": unique["phone"]}
            if unique.get("fb_id"):
                hints["fb_id"] = unique["fb_id"]
            unverified = await resolve_identity(hints, PERCEPTION, None, (), crm)
            self.assertEqual(unverified.reason, "verification_required")
            verified = await resolve_identity(hints, PERCEPTION, None,
                                               (evidence(unique["customer_id"]),), crm)
            self.assertEqual(verified.customer_ref, unique["customer_id"])
            self.assertEqual(verified.identity_status, "verified")
