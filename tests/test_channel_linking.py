"""An unknown chat account never blocks the phone the customer gave; a known one can.

The CRM answers each identifier separately and the resolver intersects. A chat handle the
CRM has never seen used to make the whole lookup ``not_found``, so a customer who typed a
correct phone into a new Zalo chat could not order. A handle that *is* known and belongs to
someone else must still stop the lookup.
"""
import unittest
from types import SimpleNamespace

from ecommerce_callcenter_agent.identity.resolver import resolve_identity


class ByKindCRM:
    def __init__(self, answers: dict):
        self.answers = answers

    async def call_tool(self, name, arguments, **kwargs):
        (kind, _), = arguments.items()
        return SimpleNamespace(ok=True, data=self.answers[kind])


CUSTOMER = {"found": True, "customer_id": "C-A", "phone": "x"}
OTHER = {"found": True, "customer_id": "C-B", "phone": "y"}


class ChannelLinkingTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_chat_account_plus_known_phone_resolves(self):
        crm = ByKindCRM({"zalo_id": {"found": False}, "phone": CUSTOMER})
        result = await resolve_identity({"zalo_id": "new-handle", "phone": "x"}, None, crm)
        self.assertEqual((result.identity_status, result.customer_ref), ("resolved", "C-A"))

    async def test_chat_account_of_another_customer_still_conflicts(self):
        crm = ByKindCRM({"fb_id": OTHER, "phone": CUSTOMER})
        result = await resolve_identity({"fb_id": "known-handle", "phone": "x"}, None, crm)
        self.assertEqual(result.identity_status, "not_found")
        self.assertEqual(result.reason, "conflicting_identifiers")

    async def test_unknown_phone_is_still_not_found(self):
        crm = ByKindCRM({"zalo_id": {"found": False}, "phone": {"found": False}})
        result = await resolve_identity({"zalo_id": "h", "phone": "z"}, None, crm)
        self.assertEqual(result.identity_status, "not_found")


if __name__ == "__main__":
    unittest.main()
