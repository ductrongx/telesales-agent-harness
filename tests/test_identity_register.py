"""A caller whose phone is not in the CRM is registered by the host and treated as resolved."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.brief import compact_call_brief
from ecommerce_callcenter_agent.agent.context import SessionTrust
from ecommerce_callcenter_agent.agent.nodes import identity as identity_module
from ecommerce_callcenter_agent.agent.state import initial_orchestration
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from tests.test_brief_retention import heavy_state

PHONE = "0399000001"


class OverlayCRM:
    """Answers get_customer with not_found, and register_customer with a new record."""

    def __init__(self, register_ok=True):
        self.register_ok = register_ok
        self.calls = []

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append((name, dict(arguments)))
        if name == "crm.get_customer":
            return SimpleNamespace(ok=True, data={"found": False})
        if not self.register_ok:
            return SimpleNamespace(ok=False, data=None)
        return SimpleNamespace(ok=True, data={
            "found": True, "ambiguous": False, "customer_id": "NEW-ABC123",
            "name": None, "honorific": None, "phone": arguments["phone"],
            "identities": {"zalo_id": None, "fb_id": None}, "orders": [], "sessions": []})


class IdentityRegisterTests(unittest.TestCase):
    def setUp(self):
        self.trust = SessionTrust()
        self.trust.vault = PIIVault()
        self.crm = OverlayCRM()
        runtime = SimpleNamespace(context=SimpleNamespace(trust=self.trust, crm_client=self.crm))
        patcher = patch.object(identity_module, "get_runtime", return_value=runtime)
        patcher.start()
        self.addCleanup(patcher.stop)

    def state(self, channel, entities=()):
        return {"turn_id": "t1", "channel": channel,
                "messages": [HumanMessage(content="Chị muốn mua máy lọc",
                                          additional_kwargs={"turn_id": "t1"})],
                "perception": {"intent": "inquiry", "entities": list(entities),
                               "uncertainties": []},
                "identity": {"status": "unresolved", "customer_ref": None, "identifiers": {},
                             "matches": [], "reason": "no_identifier", "input_revision": 0,
                             "checked_revision": None},
                "orchestration": {**initial_orchestration(), "task": None}}

    def run_node(self, state):
        return asyncio.run(identity_module.identity_node(state))

    def test_a_hotline_caller_with_a_new_number_is_resolved(self):
        self.trust.identifiers = {"phone": PHONE}
        self.trust.request_phone = PHONE
        identity = self.run_node(self.state("hotline"))["identity"]
        self.assertEqual((identity["status"], identity["reason"]), ("resolved", "resolved"))
        self.assertTrue(identity["customer_ref"].startswith("NEW-"))
        self.assertEqual([call[0] for call in self.crm.calls],
                         ["crm.get_customer", "crm.register_customer"])

    def test_a_chat_customer_who_typed_a_new_number_is_self_registered(self):
        token = self.trust.vault.token(PHONE, "PHONE")
        entity = {"name": "phone_ref", "value": token, "source_turn_id": "t1",
                  "source_text": "số em là " + token}
        identity = self.run_node(self.state("zalo", entities=[entity]))["identity"]
        self.assertEqual((identity["status"], identity["reason"]),
                         ("resolved", "self_registered"))
        self.assertTrue(identity["customer_ref"].startswith("NEW-"))

    def test_a_failed_registration_keeps_not_found(self):
        self.crm.register_ok = False
        self.trust.identifiers = {"phone": PHONE}
        identity = self.run_node(self.state("hotline"))["identity"]
        self.assertEqual((identity["status"], identity["reason"]), ("not_found", "not_found"))

    def test_a_registered_caller_is_not_registered_again_next_turn(self):
        self.trust.identifiers = {"phone": PHONE}
        self.trust.request_phone = PHONE
        self.run_node(self.state("hotline"))
        self.run_node(self.state("hotline"))
        self.assertEqual(
            [c[0] for c in self.crm.calls].count("crm.register_customer"), 1)


class BriefTests(unittest.TestCase):
    def test_self_registered_hides_orders_like_self_identified(self):
        for reason in ("self_identified", "self_registered"):
            state = heavy_state()
            state["identity"] = {"status": "resolved", "customer_ref": "NEW-ABC123",
                                 "reason": reason}
            brief = compact_call_brief(state)
            self.assertEqual(brief["orders"], [], reason)
            self.assertEqual(brief["identity_method"], reason)

    def test_a_plain_resolved_caller_keeps_orders(self):
        state = heavy_state()
        state["identity"] = {"status": "resolved", "customer_ref": "C001",
                             "reason": "resolved"}
        self.assertTrue(compact_call_brief(state, budget_tokens=10 ** 6)["orders"])


class SelfRegisteredNoteTests(unittest.TestCase):
    """The rule for a freshly registered caller rides in the turn, not the system prompt."""

    def contract(self, reason):
        from ecommerce_callcenter_agent.agent.request import turn_contract
        from tests.test_turn_contracts import conversation

        state = conversation(("c", "Máy lọc không khí này giá bao nhiêu em?"))
        state["identity"] = {"status": "resolved", "customer_ref": "NEW-ABC123",
                             "reason": reason, "matches": []}
        state.update(call_brief={"is_returning": False}, cart=[], working_slots={},
                     perception={"entities": []})
        return turn_contract(state, SimpleNamespace(final_continuation=False))

    def test_the_note_is_said_only_for_a_self_registered_caller(self):
        from ecommerce_callcenter_agent.agent.request import SELF_REGISTERED_NOTE

        self.assertIn(SELF_REGISTERED_NOTE, self.contract("self_registered"))
        for reason in ("resolved", "self_identified"):
            self.assertNotIn(SELF_REGISTERED_NOTE, self.contract(reason))

    def test_the_static_system_prompt_does_not_carry_it(self):
        from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT

        self.assertNotIn("self_registered", CHAT_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
