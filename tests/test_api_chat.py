"""Persistent chat API integration coverage."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.test_harness import BlockingClient, ScriptedClient


class EventCursorTests(unittest.TestCase):
    def test_the_feed_resumes_after_the_later_of_the_two_markers(self):
        from ecommerce_callcenter_agent.api.chat import event_cursor

        self.assertEqual(event_cursor(None, None), 0)
        self.assertEqual(event_cursor(12, None), 12)
        self.assertEqual(event_cursor(None, "30"), 30)
        # The browser repeats the URL it first opened and adds what it last received.
        self.assertEqual(event_cursor(12, "30"), 30)
        self.assertEqual(event_cursor(40, "30"), 40)
        with self.assertRaises(ValueError):
            event_cursor(None, "abc")
        with self.assertRaises(ValueError):
            event_cursor(None, "-1")


class ApiChatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        store.migrate()
        self.model = ScriptedClient("agent answer", "later answer", "third answer")
        self.runtime = AgentRuntime(self.model)
        self.chat = ChatService(store, self.runtime)

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=self.runtime, chat=self.chat)
            finally:
                store.close()

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")
        response = await self.http.post("/conversations", json={"channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}})
        self.assertEqual(response.status_code, 201)
        self.conversation = response.json()["conversation"]

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def test_no_auth_strict_creation_and_message_retries(self):
        self.assertNotIn("access_token", self.conversation)
        self.assertNotIn("identifiers", self.conversation)
        self.assertEqual((await self.http.get(f"/conversations/{self.conversation['id']}")).status_code, 200)
        response = await self.http.post("/conversations", json={"channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}, "owner": "staff"})
        self.assertEqual(response.status_code, 422)
        path = f"/conversations/{self.conversation['id']}/messages"
        body = {"client_message_id": "turn-1", "content": "hello"}
        first = await self.http.post(path, json=body)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["message"]["content"], "hello")
        self.assertEqual((await self.runtime.session_state(self.conversation["id"]))["session_id"],
                         self.conversation["id"])
        self.assertEqual((await self.http.post(path, json=body)).json(), first.json())
        self.assertEqual((await self.http.post(path, json={**body, "content": "changed"})).status_code, 409)
        messages = await self.http.get(f"/conversations/{self.conversation['id']}/messages")
        self.assertEqual([m["sender_type"] for m in messages.json()["messages"]], ["customer", "agent"])

    async def test_a_simulated_hotline_call_is_typed_text_not_a_transcript(self):
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-10-20", "identifiers": {"phone": "0901234567"}})
        self.assertEqual(created.status_code, 201)
        cid = created.json()["conversation"]["id"]
        sent = await self.http.post(f"/conversations/{cid}/messages", json={
            "client_message_id": "h1", "content": "sp nay co ship cod k a"})
        self.assertEqual(sent.status_code, 200)
        extraction = json.dumps(self.model.extractions[-1], ensure_ascii=False)
        self.assertIn("sản phẩm", extraction, "chat spelling rules apply to a typed call")

    async def test_backend_protects_chat_display_and_stores_no_id_or_account_number(self):
        cid = self.conversation["id"]
        raw = "phone 0912345678; STK 1234567890; CCCD 123456789012"
        rendered_agent = "Địa chỉ: 12 Đường Thử Nghiệm; SĐT ******5678."
        incoming = self.chat.store.begin_message(
            cid, client_message_id="pii-customer", content=raw,
            sender_type="customer", sender_id=cid)
        self.chat.store.finish_message(cid, incoming["message"]["id"], agent_text=rendered_agent)
        handoff = self.chat.store.start_handoff(
            cid, turn_id="pii-handoff", call_id="pii-call",
            brief={"conversation_summary": raw}, provider="test")
        self.chat.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="pii-ticket")
        await self.http.post(f"/staff/handoffs/{handoff['id']}/accept", json={"staff_id": "staff-1"})
        path = f"/staff/conversations/{cid}/messages"
        body = {"staff_id": "staff-1", "client_message_id": "pii-staff", "content": raw}
        receipt = (await self.http.post(path, json=body)).json()
        self.assertEqual((await self.http.post(path, json=body)).json(), receipt)
        history = (await self.http.get(f"/conversations/{cid}/messages")).json()["messages"]
        self.assertEqual(history[1]["content"], rendered_agent)
        preview = (await self.http.get("/conversations")).json()["conversations"][0]["last_message"]
        context = (await self.http.get(f"/staff/conversations/{cid}/context")).json()
        # Lời của chính khách hiện đúng như họ gõ, kể cả ở màn nhân viên: số điện thoại
        # mở, còn CCCD và số tài khoản vẫn dừng ở bốn số cuối theo quy trình hoàn tiền.
        self.assertIn("0912345678", history[0]["content"])
        for sensitive in ("1234567890", "123456789012"):
            self.assertNotIn(sensitive, history[0]["content"])
        # Những gì shop nói lại, dòng xem trước và brief thì vẫn che tất cả.
        for displayed in (receipt["message"]["content"], history[2]["content"],
                          preview["content"],
                          context["handoff"]["brief_snapshot"]["conversation_summary"]):
            for identifier in ("0912345678", "1234567890", "123456789012"):
                self.assertNotIn(identifier, displayed)
        stored = self.chat.store.list_messages(cid)
        # Nothing personal is kept as said any more: the row holds this conversation's
        # tokens and the vault holds the values, sealed. The agent's own reply was
        # already rendered when it was stored, so it reads as it did.
        # The first row went in through the store directly, the way a build before the
        # vault wrote it: only the ID and the account number were masked there.
        legacy = "phone 0912345678; STK ******7890; CCCD ********9012"
        tokenised = "phone [[PHONE_1]]; STK [[BANK_3]]; CCCD [[ID_2]]"
        self.assertEqual([row["content"] for row in stored],
                         [legacy, rendered_agent, tokenised])
        self.assertEqual(self.chat.store.get_handoff(handoff["id"])["brief_snapshot"]["conversation_summary"], raw)

    async def test_staff_assignment_exchange_without_llm_and_close(self):
        handoff = self.chat.store.start_handoff(self.conversation["id"], turn_id="handoff-turn", call_id="call-1", brief={"conversation_summary": "Customer requested staff."}, provider="test")
        self.chat.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="ticket-1")
        accepted = await self.http.post(f"/staff/handoffs/{handoff['id']}/accept", json={"staff_id": "staff-1"})
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual((await self.http.post(f"/staff/handoffs/{handoff['id']}/accept", json={"staff_id": "staff-1"})).status_code, 200)
        self.assertEqual((await self.http.post(f"/staff/handoffs/{handoff['id']}/accept", json={"staff_id": "staff-2"})).status_code, 409)
        before = len(self.model.histories)
        sale = await self.http.post(f"/conversations/{self.conversation['id']}/messages", json={"client_message_id": "sale-turn", "content": "I want to buy"})
        self.assertEqual(sale.json()["status"], "staff_owned")
        reply = await self.http.post(f"/staff/conversations/{self.conversation['id']}/messages", json={"staff_id": "staff-1", "client_message_id": "staff-turn", "content": "How can I help?"})
        self.assertEqual(reply.json()["status"], "completed")
        self.assertEqual(len(self.model.histories), before)
        self.assertEqual((await self.http.post(f"/conversations/{self.conversation['id']}/close")).status_code, 200)
        self.assertEqual((await self.http.post(f"/conversations/{self.conversation['id']}/messages", json={"client_message_id": "closed", "content": "again"})).status_code, 409)

    async def test_handoff_accept_preserves_provider_result_and_public_local_state(self):
        cid = self.conversation["id"]
        handoff = self.chat.store.start_handoff(
            cid, turn_id="handoff", call_id="call", brief={"summary": "help"}, provider="test")
        self.chat.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="ticket-1")
        hid = handoff["id"]
        path = f"/staff/handoffs/{hid}"
        queued = (await self.http.get(path)).json()
        self.assertEqual(queued["status"], "queued")
        self.assertNotIn("provider_status", queued)
        self.assertNotIn("provider_status", (await self.http.get("/staff/handoffs")).json()["handoffs"][0])

        accepted = await self.http.post(path + "/accept", json={"staff_id": "staff-1"})
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json()["status"], "accepted")
        self.assertEqual(accepted.json()["assigned_staff_id"], "staff-1")
        self.assertNotIn("provider_status", accepted.json())
        repeated = await self.http.post(path + "/accept", json={"staff_id": "staff-1"})
        self.assertEqual(repeated.json(), accepted.json())
        self.assertEqual((await self.http.get(path)).json(), accepted.json())
        context = (await self.http.get(f"/staff/conversations/{cid}/context")).json()
        self.assertNotIn("provider_status", context["handoff"])
        self.assertEqual(context["conversation"]["owner_type"], "staff")
        self.assertEqual(context["conversation"]["assigned_staff_id"], "staff-1")
        self.assertEqual(self.chat.store.get_handoff(hid)["provider_status"], "queued")
        events = self.chat.store.list_events(cid)
        self.assertEqual(sum(event["type"] == "handoff.accepted" for event in events), 1)

    async def test_staff_context_resolves_product_names_without_changing_memory_values_or_quotes(self):
        customer_ref = "customer-cross-session"
        self.chat.store.set_identity(self.conversation["id"],
                                     identity_status="resolved", customer_ref=customer_ref)
        self.chat.memory = SimpleNamespace(enabled=True)
        recalled = {
            "profile": {"data": {
                "product_advised": {"value": "SKU-AP-Y", "status": "usable", "source": "turn-1"},
                "product_interest": {"value": "SKU-AP-X", "status": "usable", "source": "turn-2"},
            }},
            "episodic": {"items": []},
            "commerce": {"quotes_history": [
                {"sku": "SKU-AP-Y", "variant_sku": None, "price_quoted_vnd": 5_200_000,
                 "quoted_on": "2026-11-25", "is_current_price": False},
                {"sku": "SKU-AP-Y", "variant_sku": None, "price_quoted_vnd": 5_200_000,
                 "quoted_on": "2026-11-26", "is_current_price": False},
                {"sku": "SKU-AP-X", "variant_sku": None, "price_quoted_vnd": 5_200_000,
                 "quoted_on": "2026-11-26", "is_current_price": False},
                {"sku": "SKU-SN-CAS", "variant_sku": "SKU-SN-CAS-39-DEN",
                 "price_quoted_vnd": 5_200_000, "quoted_on": "2026-11-26",
                 "is_current_price": False},
                {"sku": "SKU-UNKNOWN", "variant_sku": None, "price_quoted_vnd": 5_200_000,
                 "quoted_on": "2026-11-26", "is_current_price": False},
            ]},
        }
        with patch("ecommerce_callcenter_agent.chat.service.recall_patch", return_value=recalled):
            response = await self.http.get(
                f"/staff/conversations/{self.conversation['id']}/context")
        self.assertEqual(response.status_code, 200)
        memory = response.json()["memory"]["data"]
        facts = memory["profile"]["data"]
        self.assertEqual(facts["product_advised"]["value"], "SKU-AP-Y")
        self.assertEqual(facts["product_advised"]["product_name"], "Máy lọc không khí AirPure Y")
        self.assertEqual(facts["product_interest"]["value"], "SKU-AP-X")
        self.assertEqual(facts["product_interest"]["product_name"], "Máy lọc không khí AirPure X")
        quotes = memory["commerce"]["quotes_history"]
        self.assertEqual(len(quotes), 5)
        self.assertEqual([q["product_name"] for q in quotes[:4]], [
            "Máy lọc không khí AirPure Y", "Máy lọc không khí AirPure Y",
            "Máy lọc không khí AirPure X", "Giày sneaker Urban Classic"])
        self.assertEqual([q["quoted_on"] for q in quotes[:2]], ["2026-11-25", "2026-11-26"])
        self.assertNotIn("product_name", quotes[4])
        self.assertEqual([q["price_quoted_vnd"] for q in quotes], [5_200_000] * 5)

    async def test_two_staff_cannot_accept_the_same_handoff(self):
        cid = self.conversation["id"]
        handoff = self.chat.store.start_handoff(
            cid, turn_id="handoff", call_id="call", brief={"summary": "help"}, provider="test")
        self.chat.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="ticket-1")
        path = f"/staff/handoffs/{handoff['id']}/accept"
        responses = await asyncio.gather(*(
            self.http.post(path, json={"staff_id": staff}) for staff in ("staff-1", "staff-2")))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        winner = next(response.json()["assigned_staff_id"] for response in responses if response.status_code == 200)
        stored = self.chat.store.get_handoff(handoff["id"])
        conversation = self.chat.store.get_conversation(cid)
        self.assertEqual((stored["status"], stored["provider_status"], stored["assigned_staff_id"]),
                         ("accepted", "queued", winner))
        self.assertEqual((conversation["owner_type"], conversation["assigned_staff_id"]), ("staff", winner))
        self.assertEqual(sum(event["type"] == "handoff.accepted" for event in self.chat.store.list_events(cid)), 1)

    async def test_managed_conversation_legacy_endpoint_blocked(self):
        response = await self.http.post("/agent/message", json={"session_id": self.conversation["id"], "turn_id": "legacy", "message": "bypass", "channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "managed_conversation_requires_chat_api")

    async def test_agent_failure_keeps_customer_message_without_fake_reply(self):
        self.model.results = iter([RuntimeError("private provider detail")])
        response = await self.http.post(f"/conversations/{self.conversation['id']}/messages", json={"client_message_id": "failure-turn", "content": "please help"})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["status"], "failed")
        self.assertIsNone(response.json()["agent_message"])
        self.assertEqual(response.json()["message"]["content"], "please help")
        self.assertNotIn("private provider detail", response.text)
        history = await self.http.get(f"/conversations/{self.conversation['id']}/messages")
        self.assertEqual([m["sender_type"] for m in history.json()["messages"]], ["customer"])

    async def test_receipt_and_messages_survive_runtime_restart(self):
        path = f"/conversations/{self.conversation['id']}/messages"
        body = {"client_message_id": "persisted-turn", "content": "remember this"}
        original = await self.http.post(path, json=body)
        path_on_disk = self.chat.store.path
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        restored_model = ScriptedClient("must not be used")
        store = ChatStore(path_on_disk)
        store.migrate()
        restored_runtime = AgentRuntime(restored_model)
        restored_chat = ChatService(store, restored_runtime)

        @asynccontextmanager
        async def restored_services(settings):
            try:
                yield Services(runtime=restored_runtime, chat=restored_chat)
            finally:
                store.close()

        self.app = create_app(Settings(), service_factory=restored_services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")
        self.assertEqual((await self.http.post(path, json=body)).json(), original.json())
        messages = await self.http.get(f"/conversations/{self.conversation['id']}/messages")
        self.assertEqual([m["content"] for m in messages.json()["messages"]], ["remember this", "agent answer"])
        self.assertEqual(restored_model.histories, [])
        failed = await self.http.post(path, json={"client_message_id": "new-after-restart", "content": "do not lose state"})
        self.assertEqual(failed.status_code, 502)
        self.assertEqual(failed.json()["status"], "failed")
        self.assertEqual(failed.json()["error"]["code"], "runtime_session_unavailable")
        self.assertEqual(restored_model.histories, [])

    async def test_rejects_bad_dates_whitespace_and_private_ids(self):
        self.assertEqual((await self.http.post("/conversations", json={"channel": "web_chat", "call_date": "2026-02-30", "identifiers": {}})).status_code, 422)
        self.assertEqual((await self.http.post("/conversations", json={"channel": "unknown", "call_date": "2026-10-20", "identifiers": {}})).status_code, 422)
        self.assertEqual((await self.http.post(f"/conversations/{self.conversation['id']}/messages", json={"client_message_id": "space-turn", "content": "   "})).status_code, 422)
        private_id = await self.http.get("/conversations/0912345678")
        self.assertEqual(private_id.status_code, 422)
        self.assertNotIn("0912345678", private_id.text)

    async def test_close_while_agent_runs_keeps_only_customer_message(self):
        model = BlockingClient("stale agent reply")
        runtime = AgentRuntime(model)
        self.app.state.services = Services(runtime, ChatService(self.chat.store, runtime))
        path = f"/conversations/{self.conversation['id']}"
        pending = asyncio.create_task(self.http.post(path + "/messages", json={
            "client_message_id": "inflight-close", "content": "please help"}))
        try:
            await asyncio.wait_for(model.started.wait(), timeout=5)
            closed = await self.http.post(path + "/close")
            self.assertEqual(closed.json()["status"], "closed")
        finally:
            model.release.set()
            result = await pending
        self.assertEqual(result.json()["status"], "closed")
        self.assertIsNone(result.json()["agent_message"])
        messages = (await self.http.get(path + "/messages")).json()["messages"]
        self.assertEqual([(row["sender_type"], row["content"]) for row in messages],
                         [("customer", "please help")])

    async def test_duplicate_inflight_request_runs_agent_once(self):
        model = BlockingClient("one durable answer")
        runtime = AgentRuntime(model)
        self.app.state.services = Services(runtime, ChatService(self.chat.store, runtime))
        path = f"/conversations/{self.conversation['id']}/messages"
        body = {"client_message_id": "inflight-retry", "content": "please help"}
        pending = asyncio.create_task(self.http.post(path, json=body))
        try:
            await asyncio.wait_for(model.started.wait(), timeout=5)
            duplicate = await self.http.post(path, json=body)
            self.assertEqual(duplicate.status_code, 202)
            self.assertEqual(duplicate.json()["status"], "processing")
        finally:
            model.release.set()
            result = await pending
        self.assertEqual(result.json()["agent_message"]["content"], "one durable answer")
        self.assertEqual((await self.http.post(path, json=body)).json(), result.json())
        self.assertEqual(model.calls_started, 1)

    async def test_monitoring_routes_validate_filters_and_expose_context(self):
        sent = await self.http.post(f"/conversations/{self.conversation['id']}/messages",
                                    json={"client_message_id": "monitor-origin", "content": "please help"})
        self.assertEqual(sent.status_code, 200)
        newer = (await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": "2026-10-20"})).json()["conversation"]
        first = (await self.http.get("/conversations", params={"limit": 1})).json()["conversations"]
        self.assertEqual([row["id"] for row in first], [newer["id"]])
        second = (await self.http.get("/conversations", params={
            "before_id": newer["id"], "owner_type": "agent"})).json()["conversations"]
        self.assertEqual([row["id"] for row in second], [self.conversation["id"]])
        self.assertEqual(second[0]["last_message"]["content"], "agent answer")
        filtered = await self.http.get("/conversations", params={"owner_type": "queue"})
        self.assertEqual(filtered.json()["conversations"], [])
        for params in ({"owner_type": "robot"}, {"status": "pending"}, {"limit": "0"},
                       {"limit": "101"}, {"before_id": "0912345678"}):
            self.assertEqual((await self.http.get("/conversations", params=params)).status_code, 422)
        context = await self.http.get(
            f"/staff/conversations/{self.conversation['id']}/context")
        self.assertEqual(context.status_code, 200)
        self.assertEqual(context.json()["conversation"]["id"], self.conversation["id"])
        self.assertEqual(context.json()["identity"], {"status": "unresolved", "customer_ref": None})
        self.assertEqual(context.json()["memory"], {"status": "disabled", "data": None})

    async def test_explicit_checkpoint_handoff_is_consumed_and_staff_owned(self):
        conversation_id = self.conversation["id"]
        path = f"/conversations/{conversation_id}/messages"
        sent = await self.http.post(path, json={
            "client_message_id": "producer-origin", "content": "Please connect me to staff",
        })
        self.assertEqual(sent.status_code, 200)
        config = {"configurable": {"thread_id": conversation_id}}
        state = (await self.runtime.graph.aget_state(config)).values
        brief = {"conversation_summary": "Customer requested staff assistance.",
                 "next_action": "Review the customer's request."}
        await self.runtime.graph.aupdate_state(config, {
            "handoff_brief": brief, "handoff_status": "queued",
            "handoff_ticket_id": "HT-test", "handoff_turn_id": state["turn_id"],
        }, as_node="orchestrator")

        # The fixture publishes producer output explicitly; production producer logic is
        # intentionally outside this test and implementation slice.
        view = await self.http.get(f"/conversations/{conversation_id}")
        self.assertEqual(view.status_code, 200)
        self.assertEqual(view.json()["handoff_status"], "queued")
        cases = await self.http.get("/staff/handoffs")
        case = next(row for row in cases.json()["handoffs"]
                    if row["conversation_id"] == conversation_id)
        self.assertEqual(case["external_ticket_id"], "HT-test")
        self.assertEqual(case["brief_snapshot"], brief)
        context = await self.http.get(f"/staff/conversations/{conversation_id}/context")
        self.assertEqual(context.json()["handoff"]["id"], case["id"])
        calls_before = len(self.model.histories)
        pending = await self.http.post(path, json={
            "client_message_id": "while-queued", "content": "Waiting for a person."})
        self.assertEqual(pending.json()["status"], "queued")
        self.assertEqual(len(self.model.histories), calls_before)
        await self.http.get(f"/conversations/{conversation_id}")
        self.assertEqual([event["type"] for event in self.chat.store.list_events(conversation_id)].count(
            "handoff.queued"), 1)

        accepted = await self.http.post(
            f"/staff/handoffs/{case['id']}/accept", json={"staff_id": "staff-state"})
        self.assertEqual(accepted.status_code, 200)
        accepted_again = await self.http.post(
            f"/staff/handoffs/{case['id']}/accept", json={"staff_id": "staff-state"})
        self.assertEqual(accepted_again.json(), accepted.json())
        state = (await self.runtime.graph.aget_state(config)).values
        self.assertEqual(state["owner"], "staff")
        self.assertEqual(state["assigned_staff_id"], "staff-state")
        self.assertEqual(state["handoff_status"], "accepted")
        self.assertEqual(state["handoff_brief"], brief)

        calls_before = len(self.model.histories)
        queued_message = await self.http.post(path, json={
            "client_message_id": "pending-staff", "content": "Another customer message",
        })
        self.assertEqual(queued_message.json()["status"], "staff_owned")
        self.assertEqual(len(self.model.histories), calls_before)
        messages = (await self.http.get(f"/conversations/{conversation_id}/messages")).json()["messages"]
        self.assertEqual(messages[-1]["content"], "Another customer message")
        monitor = await self.http.get("/conversations", params={"owner_type": "staff", "staff_id": "staff-state"})
        self.assertEqual(monitor.status_code, 200)
        self.assertIn(conversation_id, [row["id"] for row in monitor.json()["conversations"]])

    async def test_malformed_queued_checkpoint_cannot_claim_conversation(self):
        conversation_id = self.conversation["id"]
        await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "malformed-origin", "content": "Please connect me to staff",
        })
        config = {"configurable": {"thread_id": conversation_id}}
        state = (await self.runtime.graph.aget_state(config)).values
        await self.runtime.graph.aupdate_state(config, {
            "handoff_brief": {"conversation_summary": "Incomplete producer result"},
            "handoff_status": "queued", "handoff_ticket_id": None,
            "handoff_turn_id": state["turn_id"],
        }, as_node="orchestrator")
        response = await self.http.get(f"/conversations/{conversation_id}")
        self.assertEqual(response.status_code, 409)
        cases = await self.http.get("/staff/handoffs")
        self.assertFalse(any(row["conversation_id"] == conversation_id
                             for row in cases.json()["handoffs"]))

    async def test_trace_only_tool_call_does_not_create_handoff(self):
        conversation_id = self.conversation["id"]
        await self.http.post(f"/conversations/{conversation_id}/messages", json={
            "client_message_id": "trace-only-origin", "content": "I need help",
        })
        config = {"configurable": {"thread_id": conversation_id}}
        await self.runtime.graph.aupdate_state(config, {
            "tool_calls": [{"name": "handoff.transfer",
                            "args": {"brief": {"conversation_summary": "trace"}},
                            "result": {"ticket_id": "HT-trace", "status": "queued"}}],
        }, as_node="orchestrator")
        view = await self.http.get(f"/conversations/{conversation_id}")
        self.assertEqual(view.status_code, 200)
        self.assertEqual(view.json()["handoff_status"], "none")
        cases = await self.http.get("/staff/handoffs")
        self.assertFalse(any(row["conversation_id"] == conversation_id
                             for row in cases.json()["handoffs"]))

    async def test_hotline_conversation_exposes_masked_phone_and_resolved_name(self):
        created = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-10-20", "identifiers": {"phone": "0901234567"}})
        self.assertEqual(created.status_code, 201)
        conv = created.json()["conversation"]
        self.assertNotIn("identifiers", conv)
        self.assertEqual(conv["phone"], "******4567")
        self.assertIsNone(conv["customer_name"])

        self.chat.store.set_identity(
            conv["id"], identity_status="resolved", customer_ref="KH-99", customer_name="Nguyễn An")
        rows = (await self.http.get("/conversations")).json()["conversations"]
        matched = next(row for row in rows if row["id"] == conv["id"])
        self.assertEqual(matched["phone"], "******4567")
        self.assertEqual(matched["customer_name"], "Nguyễn An")
        self.assertNotIn("0901234567", json.dumps(rows, ensure_ascii=False))

    async def test_zalo_and_facebook_chat_handoff_copilot_opening_alerts_and_hold(self):
        from ecommerce_callcenter_agent.voice.copilot import Copilot

        async def quote(sku, _date):
            if sku == "SKU-AP-X":
                return {"sku": "SKU-AP-X", "final_price_vnd": 4_890_000, "list_price_vnd": 5_290_000}
            return None

        self.chat.copilot = Copilot(quote)
        created = await self.http.post("/conversations", json={
            "channel": "zalo_oa",
            "call_date": "2026-10-20",
            "identifiers": {"phone": "0901234567"},
        })
        self.assertEqual(created.status_code, 201)
        cid = created.json()["conversation"]["id"]
        incoming = self.chat.store.begin_message(
            cid,
            client_message_id="zalo-c1",
            content="Ủa bên Facebook báo anh máy AirPure X giá 3.500.000đ đúng không?",
            sender_type="customer",
            sender_id=cid,
        )
        self.chat.store.finish_message(cid, incoming["message"]["id"], agent_text="Dạ em xin chuyển nhân viên hỗ trợ anh ạ.")
        handoff = self.chat.store.start_handoff(
            cid,
            turn_id="zalo-h1",
            call_id="call-z1",
            brief={
                "escalation_reason": "khach_yeu_cau_gap_nguoi",
                "product_advised": "SKU-AP-X",
                "price_quoted_vnd": 4_890_000,
                "open_questions": ["Khách đối chiếu giá AirPure X giữa Facebook và Zalo"],
            },
            provider="test",
        )
        self.chat.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="T-Z1")
        accepted = await self.http.post(f"/staff/handoffs/{handoff['id']}/accept", json={"staff_id": "staff-1"})
        self.assertEqual(accepted.status_code, 200)

        ctx = (await self.http.get(f"/staff/conversations/{cid}/context")).json()
        self.assertIn("copilot", ctx)
        self.assertIn("Máy lọc không khí AirPure X", ctx["copilot"]["opening"])
        self.assertEqual(len(ctx["copilot"]["alerts"]), 1)
        self.assertEqual(ctx["copilot"]["alerts"][0]["speaker"], "customer")
        self.assertEqual(ctx["copilot"]["alerts"][0]["product_name"], "Máy lọc không khí AirPure X")
        self.assertIn("4.890.000", ctx["copilot"]["alerts"][0]["expected"])
        self.assertEqual(ctx["copilot"]["suggestions"], [])  # Drafts use the private turn endpoint.

        # Staff types wrong price on Zalo -> held before saving
        wrong_body = {
            "staff_id": "staff-1",
            "client_message_id": "zalo-s1",
            "content": "Dạ máy AirPure X bên em giảm còn 2.000.000đ anh nhé.",
        }
        held = (await self.http.post(f"/staff/conversations/{cid}/messages", json=wrong_body)).json()
        self.assertEqual((held["status"], held["sent"]), ("held", False))
        self.assertEqual(held["alerts"][0]["product_name"], "Máy lọc không khí AirPure X")
        self.assertIn("4.890.000", held["alerts"][0]["expected"])
        msgs_before = (await self.http.get(f"/conversations/{cid}/messages")).json()["messages"]
        self.assertFalse(any(m["sender_type"] == "staff" for m in msgs_before))

        # Force send or send corrected price
        right_body = {
            "staff_id": "staff-1",
            "client_message_id": "zalo-s2",
            "content": "Dạ mẫu Máy lọc không khí AirPure X hiện có giá 4.890.000đ ạ.",
        }
        ok = (await self.http.post(f"/staff/conversations/{cid}/messages", json=right_body)).json()
        self.assertEqual(ok["status"], "completed")
        msgs_after = (await self.http.get(f"/conversations/{cid}/messages")).json()["messages"]
        self.assertTrue(any(m["sender_type"] == "staff" for m in msgs_after))

    async def test_mid_turn_refresh_does_not_steal_inflight_handoff_before_final_response(self):
        cid = self.conversation["id"]
        path = f"/conversations/{cid}/messages"
        await self.http.post(path, json={"client_message_id": "t0", "content": "Please connect me to staff"})
        config = {"configurable": {"thread_id": cid}}
        state = (await self.runtime.graph.aget_state(config)).values
        # Simulate mid-turn checkpoint where tool_node wrote handoff_status='queued' while final_response is still None
        await self.runtime.graph.aupdate_state(config, {
            "final_response": None,
            "handoff_brief": {"conversation_summary": "In-flight handoff"},
            "handoff_status": "queued",
            "handoff_ticket_id": "HT-inflight",
            "handoff_turn_id": state["turn_id"],
        }, as_node="orchestrator")
        mid = await self.http.get(f"/conversations/{cid}")
        self.assertEqual(mid.status_code, 200)
        self.assertEqual(mid.json()["owner_type"], "agent")
        self.assertEqual(mid.json()["handoff_status"], "none")
        # Once respond_node finishes and sets final_response, refresh consumes the handoff cleanly
        await self.runtime.graph.aupdate_state(config, {
            "final_response": "Dạ em chuyển nhân viên hỗ trợ mình ngay ạ.",
        }, as_node="orchestrator")
        done = await self.http.get(f"/conversations/{cid}")
        self.assertEqual(done.json()["owner_type"], "queue")
        self.assertEqual(done.json()["handoff_status"], "queued")

 
