"""Customer display must not leak restored PII back into model state or traces."""
import unittest

from ecommerce_callcenter_agent.agent.context import SessionTrust
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_harness import ScriptedClient, request
from ecommerce_callcenter_agent.rag.schemas import SearchResult
from tests.test_agent_retrieval import SearchFixture


class CustomerReplyTests(unittest.IsolatedAsyncioTestCase):
    async def test_customer_confirmation_restores_address_but_masks_identifiers_and_replay_state(self):
        address, name = "12 Sample Road", "Example Person"
        phone, bank, national_id = "0912345678", "1234567890", "123456789012"
        trust = SessionTrust()
        address_ref = trust.vault.token(address, "ADDRESS")
        name_ref = trust.vault.token(name, "NAME")
        phone_ref = trust.vault.token(phone, "PHONE")
        bank_ref = trust.vault.token(bank, "BANK")
        id_ref = trust.vault.token(national_id, "ID")
        draft = (f"Chị {name_ref} xác nhận giao đến {address_ref}; "
                 f"SĐT {phone_ref}; STK {bank_ref}; CCCD {id_ref}.")
        client = ScriptedClient(draft, "Em tiếp tục hỗ trợ chị.")
        runtime = AgentRuntime(client, policy_search=SearchFixture(
            SearchResult("no_result"), SearchResult("no_result")))
        runtime._trust["display"] = trust
        incoming = request(
            f"địa chỉ: {address}; tôi tên là {name}; SĐT {phone}; STK {bank}; CCCD {national_id}",
            session_id="display")
        response = await runtime.run(incoming)
        self.assertEqual(response.status, "completed")
        self.assertIn(address, response.reply)
        self.assertIn(name, response.reply)
        self.assertIn("******5678", response.reply)
        self.assertIn("******7890", response.reply)
        self.assertIn("********9012", response.reply)
        self.assertNotIn("[[", response.reply)
        for value in (phone, bank, national_id):
            self.assertNotIn(value, response.reply)
        state = await runtime.session_state("display")
        logged = runtime.redact_for_trace("display", response.reply)
        for value in (address, name, phone, bank, national_id):
            self.assertNotIn(value, repr(state))
            self.assertNotIn(value, logged)
            self.assertNotIn(value, repr(client.extractions) + repr(client.histories))
        replay = await runtime.run(incoming)
        self.assertEqual(replay, response)
        await runtime.run(request("Tiếp tục hỗ trợ nhé", session_id="display", turn_id="turn-2"))
        for value in (address, name, phone, bank, national_id):
            self.assertNotIn(value, repr(client.extractions) + repr(client.histories))

    async def test_new_speaker_cannot_restore_previous_speakers_address(self):
        trust = SessionTrust()
        address = "12 Former Customer Road"
        old_ref = trust.vault.token(address, "ADDRESS")
        client = ScriptedClient(f"Giao đến {old_ref}.", f"Giao đến {old_ref}.")
        runtime = AgentRuntime(client, policy_search=SearchFixture(
            SearchResult("no_result"), SearchResult("no_result")))
        runtime._trust["display"] = trust
        first = await runtime.run(request("Xác nhận giao hàng", session_id="display"))
        self.assertIn(address, first.reply)
        second = await runtime.run(request(
            "tôi là người khác, cần tư vấn", session_id="display", turn_id="turn-2"))
        self.assertEqual(second.status, "completed")
        self.assertNotIn(address, second.reply)
        self.assertNotIn(old_ref, second.reply)
        self.assertIn("thông tin đã ẩn", second.reply)


if __name__ == "__main__":
    unittest.main()
