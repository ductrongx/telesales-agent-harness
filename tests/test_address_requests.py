"""An address change filed by the agent waits for a staff confirmation, then the customer is told."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, ToolMessage

from ecommerce_callcenter_agent.chat.coordinator import ConversationCoordinator
from ecommerce_callcenter_agent.chat.errors import ChatError
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore


def _commerce_runtime():
    async def confirm(name, args, **kwargs):
        assert name == "order_confirm_address"
        assert kwargs["trusted_context"]
        return SimpleNamespace(ok=True, error=None, data={
            "order_id": args["order_id"], "address": args["address"], "status": "applied",
        })

    return SimpleNamespace(context=SimpleNamespace(crm_client=SimpleNamespace(call_tool=AsyncMock(side_effect=confirm))))


def _state(turn_id, *, action="update_address", ok=True):
    call = {"id": "c1", "name": "order_update",
            "args": {"order_id": "OD600001", "action": action, "reason": "số 5 Láng Hạ, Đống Đa, Hà Nội"}}
    data = {"order_id": "OD600001", "action": action, "status": "requested",
            "address": "số 5 Láng Hạ, Đống Đa, Hà Nội"}
    return {"turn_id": turn_id, "messages": [
        AIMessage(content="", tool_calls=[call], additional_kwargs={"turn_id": turn_id}),
        ToolMessage(content=json.dumps({"ok": ok, "data": data}), tool_call_id="c1")]}


class AddressRequestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ChatStore(Path(temp.name) / "chat.sqlite3")
        self.store.migrate()
        self.addCleanup(self.store.close)
        self.chat = ChatService(self.store, runtime=_commerce_runtime())
        self.cid = self.store.create_conversation(channel="zalo_oa", call_date="2026-10-21",
                                                  identifiers={})["id"] \
            if hasattr(self.store, "create_conversation") else None
        if self.cid is None:
            self.skipTest("store has no create_conversation")
        self.coordinator = ConversationCoordinator.__new__(ConversationCoordinator)
        self.coordinator.store = self.store

    def test_update_address_tool_call_is_filed_once_and_listed_pending(self):
        for _ in range(2):
            self.coordinator._consume_address_requests(self.cid, _state("t2"))
        rows = asyncio.run(self.chat.list_address_requests())
        self.assertEqual([(r["order_id"], r["status"]) for r in rows], [("OD600001", "pending")])

    def test_staff_queue_is_notified_once_on_creation_and_again_on_decision(self):
        self.coordinator._consume_address_requests(self.cid, _state("t2"))
        created = self.store.latest_handoff_change()
        self.assertIsNotNone(created)
        self.coordinator._consume_address_requests(self.cid, _state("t2"))
        self.assertIsNone(self.store.latest_handoff_change(after_id=created))

        request_id = self.store.list_address_requests()[0]["id"]
        self.store.decide_address_request(request_id, approve=False, staff_id="staff-1")
        self.assertGreater(self.store.latest_handoff_change(after_id=created), created)

    def test_other_actions_and_failures_are_not_filed(self):
        self.coordinator._consume_address_requests(self.cid, _state("t2", action="return"))
        self.coordinator._consume_address_requests(self.cid, _state("t3", ok=False))
        self.assertEqual(asyncio.run(self.chat.list_address_requests(status="all")), [])

    def test_confirm_tells_the_customer_and_cannot_be_decided_twice(self):
        self.coordinator._consume_address_requests(self.cid, _state("t2"))
        request_id = asyncio.run(self.chat.list_address_requests())[0]["id"]
        decided = asyncio.run(self.chat.decide_address_request(request_id, approve=True, staff_id="staff-1"))
        self.assertEqual(decided["status"], "confirmed")
        last = self.store.list_messages(self.cid)[-1]
        self.assertEqual(last["sender_type"], "system")
        self.assertIn("OD600001", last["content"])
        self.assertEqual(asyncio.run(self.chat.list_address_requests()), [])
        with self.assertRaises(ChatError):
            asyncio.run(self.chat.decide_address_request(request_id, approve=False, staff_id="staff-1"))
        retried = asyncio.run(self.chat.decide_address_request(request_id, approve=True, staff_id="staff-1"))
        self.assertEqual(retried["status"], "confirmed")
        self.chat.runtime.context.crm_client.call_tool.assert_awaited_once()
        self.assertEqual(len(self.store.list_messages(self.cid)), 1)

    def test_an_unknown_provider_outcome_keeps_the_request_pending(self):
        self.coordinator._consume_address_requests(self.cid, _state("t2"))
        request_id = self.store.list_address_requests()[0]["id"]
        crm = self.chat.runtime.context.crm_client
        confirm = crm.call_tool.side_effect
        crm.call_tool.side_effect = None
        crm.call_tool.return_value = SimpleNamespace(ok=False, data=None, error=SimpleNamespace(kind="timeout"))
        with self.assertRaisesRegex(ChatError, "address_application_pending"):
            asyncio.run(self.chat.decide_address_request(request_id, approve=True, staff_id="staff-1"))
        self.assertEqual(self.store.get_address_request(request_id)["status"], "pending")
        self.assertEqual(self.store.list_messages(self.cid), [])
        with self.assertRaisesRegex(ChatError, "address_application_pending"):
            asyncio.run(self.chat.decide_address_request(request_id, approve=False, staff_id="staff-1"))
        crm.call_tool.side_effect = confirm
        asyncio.run(self.chat.decide_address_request(request_id, approve=True, staff_id="staff-1"))
        self.assertEqual([call.args[1]["idempotency_key"] for call in crm.call_tool.await_args_list],
                         [request_id, request_id])


if __name__ == "__main__":
    unittest.main()


class ConfirmedAddressMemoryTests(unittest.TestCase):
    def test_confirming_updates_the_customer_profile_address(self):
        from ecommerce_callcenter_agent.agent.memory import MemoryServices, recall_profile_patch
        from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = ChatStore(Path(temp.name) / "chat.sqlite3")
        store.migrate()
        self.addCleanup(store.close)
        memory_store = SqliteMemoryStore(Path(temp.name) / "memory.sqlite3")
        memory_store.migrate()
        self.addCleanup(memory_store.close)
        memory = MemoryServices(store=memory_store)
        chat = ChatService(store, runtime=_commerce_runtime(), memory=memory)
        cid = store.create_conversation(channel="zalo_oa", call_date="2026-10-21", identifiers={})["id"]
        store.set_identity(cid, identity_status="resolved", customer_ref="C001", customer_name=None)
        coordinator = ConversationCoordinator.__new__(ConversationCoordinator)
        coordinator.store = store
        coordinator._consume_address_requests(cid, _state("t2"))
        request_id = asyncio.run(chat.list_address_requests())[0]["id"]
        asyncio.run(chat.decide_address_request(request_id, approve=True, staff_id="staff-1"))
        profile = recall_profile_patch({"call_date": "2026-10-21",
                                        "identity": {"status": "resolved", "customer_ref": "C001"}}, memory)
        self.assertIn("Láng Hạ", json.dumps(profile, ensure_ascii=False))
