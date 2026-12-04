"""C.6 copilot over HTTP: mode switch, draft, approval, check and send."""
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

import httpx

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.test_copilot import Model, RecordingTools, runtime_with, tool_call


class ApiCopilotTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, *steps):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        store.migrate()
        self.tools = RecordingTools()
        self.model = Model(*steps)
        self.runtime = runtime_with(self.model, self.tools)
        self.chat = ChatService(store, self.runtime)

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=self.runtime, chat=self.chat)
            finally:
                store.close()

        app = create_app(Settings(), service_factory=services)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        self.addAsyncCleanup(lifespan.__aexit__, None, None, None)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.http.aclose)
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": "2026-10-15", "identifiers": {}})
        self.cid = created.json()["conversation"]["id"]
        self.base = f"/conversations/{self.cid}"

    def queue_handoff(self):
        store = self.chat.store
        handoff = store.start_handoff(self.cid, turn_id="transfer", call_id="qa",
                                      brief={}, provider="test")
        store.settle_handoff(handoff["id"], status="queued", external_ticket_id="QA-1")
        return handoff["id"]

    async def accept(self):
        await self.chat.coordinator.accept(self.queue_handoff(), staff_id="staff-1")

    async def test_copilot_requires_accepted_handoff(self):
        await self.start("Chào chị.")
        mode = {"mode": "copilot", "staff_id": "staff-1"}
        for owner in ("agent", "queue"):
            if owner == "queue":
                handoff = self.queue_handoff()
            for body in (mode, {"mode": "copilot"}):
                response = await self.http.put(f"{self.base}/mode", json=body)
                self.assertGreaterEqual(response.status_code, 400)
            self.assertEqual(self.chat.store.get_conversation(self.cid)["owner_type"], owner)
        await self.chat.coordinator.accept(handoff, staff_id="staff-1")
        self.assertEqual(self.chat.conversation_mode(self.cid), "copilot")
        await self.http.put(f"{self.base}/mode", json={**mode, "mode": "auto"})
        await self.chat.coordinator.accept(handoff, staff_id="staff-1")
        self.assertEqual(self.chat.conversation_mode(self.cid), "auto")
        self.assertEqual(self.chat.store.get_conversation(self.cid)["assigned_staff_id"], "staff-1")
        self.assertEqual((await self.http.put(f"{self.base}/mode", json=mode)).status_code, 200)

    async def messages(self):
        return (await self.http.get(f"{self.base}/messages")).json()["messages"]

    async def test_chat_holds_unsupported_discount_written_in_shorthand(self):
        from ecommerce_callcenter_agent.voice.copilot import Copilot

        await self.start()
        await self.accept()

        async def quote(sku, call_date):
            return {"final_price_vnd": 4_890_000, "list_price_vnd": 4_890_000}

        self.chat.copilot = Copilot(quote)
        for index, text in enumerate(("AirPure X giảm cho chị 2 trăm", "AirPure X giảm cho chị 200.000d")):
            with self.subTest(text=text):
                response = await self.http.post(f"/staff{self.base}/messages", json={
                    "staff_id": "staff-1", "client_message_id": f"discount-{index}", "content": text})
                body = response.json()
                self.assertEqual(body["status"], "held", response.text)
                alert = next(a for a in body["alerts"] if a.get("claim_kind") == "discount")
                self.assertEqual((alert["said"], alert["expected"], alert["patch"]), (200_000, "0 ₫", None))
        self.assertEqual(await self.messages(), [])

    async def test_staff_context_flags_recent_wrong_price_only_after_it_is_sent(self):
        from ecommerce_callcenter_agent.voice.copilot import Copilot

        await self.start()
        await self.accept()

        async def quote(sku, call_date):
            return {"final_price_vnd": 4_890_000, "list_price_vnd": 4_890_000}

        self.chat.copilot = Copilot(quote)
        for index in range(31):
            self.chat.store.begin_message(
                self.cid, client_message_id=f"history-{index}", content="Dạ em đang kiểm tra.",
                sender_type="staff", sender_id="staff-1")

        body = {"staff_id": "staff-1", "client_message_id": "wrong-price",
                "content": "AirPure X giá 2.890.000 đồng anh nhé."}
        held = await self.http.post(f"/staff{self.base}/messages", json=body)
        self.assertEqual(held.json()["status"], "held", held.text)
        context_path = f"/staff{self.base}/context"
        context = (await self.http.get(context_path)).json()
        self.assertEqual(context["copilot"]["alerts"], [])

        body.update(force=True, warning_token=held.json()["warning_token"])
        for _ in range(2):
            sent = await self.http.post(f"/staff{self.base}/messages", json=body)
            self.assertEqual(sent.status_code, 200, sent.text)
            self.assertIn("message", sent.json(), sent.text)
        context = (await self.http.get(context_path)).json()
        self.assertEqual(
            [(a["turn_id"], a["speaker"], a["said"], a["expected"])
             for a in context["copilot"]["alerts"]],
            [(sent.json()["message"]["id"], "staff", 2_890_000, "4.890.000 ₫")],
        )

    async def test_staff_copilot_uses_real_customer_message_and_staff_composer(self):
        await self.start("Dạ em có thể hỗ trợ chị ạ.")
        await self.accept()
        self.assertEqual((await self.http.put(f"{self.base}/mode", json={
            "mode": "copilot", "staff_id": "staff-1"})).status_code, 200)
        body = {"client_message_id": "c1", "content": "Chào em"}
        for _ in range(2):
            received = await self.http.post(f"{self.base}/messages", json=body)
            self.assertEqual(received.json()["status"], "staff_owned")
        self.assertEqual([m["sender_type"] for m in await self.messages()], ["customer"])
        await self.chat._copilot_workers[self.cid]
        forbidden = await self.http.get(f"{self.base}/copilot?staff_id=staff-2")
        self.assertGreaterEqual(forbidden.status_code, 400)
        pending = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        self.assertEqual(pending["kind"], "reply", pending)
        self.assertEqual(pending["message_id"], (await self.messages())[0]["id"])
        send = {"staff_id": "staff-1", "client_message_id": "reply-1",
                "suggestion_id": pending["turn_id"], "content": "Dạ em hỗ trợ ngay ạ."}
        for _ in range(2):
            result = await self.http.post(f"/staff{self.base}/messages", json=send)
            self.assertEqual(result.status_code, 200, result.text)
        messages = await self.messages()
        self.assertEqual([m["sender_type"] for m in messages], ["customer", "staff"])
        self.assertEqual(messages[-1]["in_reply_to"], messages[0]["id"])
        self.assertEqual(len(self.chat.store.list_copilot_feedback(self.cid)), 1)

    async def test_staff_copilot_approval_runs_only_once(self):
        import asyncio
        await self.start(tool_call("order_create", {"sku": "SKU-1", "qty": 1, "payment": "COD"}),
                         "Dạ vâng ạ.")
        await self.accept()
        await self.http.put(f"{self.base}/mode", json={"mode": "copilot", "staff_id": "staff-1"})
        await self.http.post(f"{self.base}/messages", json={"client_message_id": "c1",
                                                           "content": "Chị lấy một cái nhé"})
        await self.chat._copilot_workers[self.cid]
        pending = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        self.assertEqual(pending["kind"], "action", pending)
        self.assertEqual(self.tools.executed, [])
        decision = {"staff_id": "staff-1", "turn_id": pending["turn_id"],
                    "revision": pending["revision"], "approve": True}
        responses = await asyncio.gather(*(self.http.post(f"{self.base}/copilot/decide", json=decision)
                                           for _ in range(2)))
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(len(self.tools.executed), 1)
        self.assertEqual([m["sender_type"] for m in await self.messages()], ["customer"])

    async def test_text_copilot_mode_does_not_take_over_hotline(self):
        await self.start()
        hotline = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-10-15", "identifiers": {}})
        cid = hotline.json()["conversation"]["id"]
        response = await self.http.put(f"/conversations/{cid}/mode", json={
            "mode": "copilot", "staff_id": "staff-1"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.chat.store.get_conversation(cid)["owner_type"], "agent")

    async def test_staff_held_hotline_queues_spoken_turn_for_copilot(self):
        await self.start("Dạ em hỗ trợ chị ngay ạ.")
        hotline = await self.http.post("/conversations", json={
            "channel": "hotline", "call_date": "2026-10-15", "identifiers": {}})
        self.cid = hotline.json()["conversation"]["id"]
        self.base = f"/conversations/{self.cid}"
        await self.accept()
        mode = await self.http.put(f"{self.base}/mode", json={"mode": "copilot", "staff_id": "staff-1"})
        self.assertEqual(mode.status_code, 200, mode.text)
        receipt = await self.chat.voice_turn(self.cid, client_message_id="call-t1", content="Chào em")
        self.assertEqual(receipt["status"], "staff_owned")
        await self.chat._copilot_workers[self.cid]
        pending = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        self.assertEqual(pending["kind"], "reply", pending)
        self.assertEqual(pending["message_id"], (await self.messages())[0]["id"])
        self.assertEqual([m["sender_type"] for m in await self.messages()], ["customer"])

    async def test_inbox_continues_while_agent_is_drafting(self):
        import asyncio

        await self.start("Gợi ý cũ.", "Gợi ý mới.")
        received = asyncio.Event()
        release = asyncio.Event()
        complete = self.model.acompletion

        async def delayed(**kwargs):
            if not kwargs.get("response_format") and not received.is_set():
                received.set()
                await release.wait()
            return await complete(**kwargs)

        with patch.object(self.model, "acompletion", delayed):
            await self.accept()
            await self.http.put(f"{self.base}/mode", json={
                "mode": "copilot", "staff_id": "staff-1"})
            await self.http.post(f"{self.base}/messages", json={
                "client_message_id": "c1", "content": "Mẫu A."})
            await asyncio.wait_for(received.wait(), timeout=5)
            worker = self.chat._copilot_workers[self.cid]
            try:
                await self.http.post(f"{self.base}/messages", json={
                    "client_message_id": "c2", "content": "Em đổi mẫu B."})
                messages = await self.messages()
                self.assertEqual([m["sender_type"] for m in messages], ["customer", "customer"])
                self.assertFalse(worker.done())
            finally:
                release.set()
                await worker
        pending = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        self.assertEqual(pending["message_id"], messages[-1]["id"])
        self.assertEqual(pending["text"], "Gợi ý mới.")

    async def test_new_message_replaces_a_waiting_proposal(self):
        await self.start(tool_call("order_create", {"sku": "SKU-1", "qty": 1}), "Em hiểu ạ.")
        await self.accept()
        await self.http.put(f"{self.base}/mode", json={"mode": "copilot", "staff_id": "staff-1"})
        await self.http.post(f"{self.base}/messages", json={"client_message_id": "c1", "content": "Chị lấy mẫu A."})
        await self.chat._copilot_workers[self.cid]
        pending = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        self.assertEqual(pending["kind"], "action")
        await self.http.post(f"{self.base}/messages", json={"client_message_id": "c2", "content": "Chị đổi mẫu B."})
        await self.chat._copilot_workers[self.cid]
        latest = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        self.assertNotEqual(latest["turn_id"], pending["turn_id"])
        old = await self.http.post(f"{self.base}/copilot/decide", json={
            "staff_id": "staff-1", "turn_id": pending["turn_id"],
            "revision": pending["revision"], "approve": True})
        self.assertEqual(old.status_code, 409)
        self.assertEqual(self.tools.executed, [])
        self.assertEqual([m["sender_type"] for m in await self.messages()], ["customer", "customer"])
        seen = (await self.runtime.session_state(self.cid))["messages"]
        self.assertEqual([m.content for m in seen if m.type == "human"],
                         ["Chị lấy mẫu A.", "Chị đổi mẫu B."])

    async def test_local_callback_cancellation_also_needs_approval(self):
        await self.start("Dạ em đã hủy lịch hẹn gọi lại theo yêu cầu ạ.")
        store = self.chat.store
        store.set_identity(self.cid, identity_status="resolved", customer_ref="test-customer")
        callback = store.record_callback(self.cid, turn_id="original", callback_at="2026-10-16T15:00",
                                         customer_ref="test-customer")
        suggest = self.runtime.copilot_suggest

        async def with_cancel_notice(request, **kwargs):
            result = await suggest(request, **kwargs)
            await self.runtime.graph.aupdate_state(
                {"configurable": {"thread_id": self.cid}},
                {"callback_notices": [{"action": "cancel", "turn_id": request.turn_id,
                    "customer_ref": "test-customer", "target_id": callback["id"],
                    "expected_at": callback["callback_at"], "callback_at": callback["callback_at"]}]},
                as_node="orchestrator")
            return result

        with patch.object(self.runtime, "copilot_suggest", with_cancel_notice):
            await self.accept()
            await self.http.put(f"{self.base}/mode", json={"mode": "copilot", "staff_id": "staff-1"})
            await self.http.post(f"{self.base}/messages", json={"client_message_id": "c1",
                                                               "content": "Hủy lịch gọi lại giúp chị."})
            await self.chat._copilot_workers[self.cid]
        self.assertEqual(store.get_callback(callback["id"])["status"], "scheduled")
        pending = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        self.assertEqual(pending["actions"][0]["name"], "callback_cancel")
        approved = await self.http.post(f"{self.base}/copilot/decide", json={
            "staff_id": "staff-1", "turn_id": pending["turn_id"],
            "revision": pending["revision"], "approve": True})
        self.assertEqual(approved.json()["kind"], "reply")
        self.assertEqual(store.get_callback(callback["id"])["status"], "cancelled")
        self.assertEqual([m["sender_type"] for m in await self.messages()], ["customer"])

    async def test_recovery_never_replays_uncertain_order(self):
        async def interrupted_after_tool(*args, **kwargs):
            raise TimeoutError

        await self.start(tool_call("order_create", {"sku": "SKU-1", "qty": 1}), "Dạ vâng ạ.")
        await self.accept()
        await self.http.put(f"{self.base}/mode", json={"mode": "copilot", "staff_id": "staff-1"})
        await self.http.post(f"{self.base}/messages", json={"client_message_id": "c1", "content": "Chị lấy mẫu A."})
        await self.chat._copilot_workers[self.cid]
        pending = (await self.http.get(f"{self.base}/copilot?staff_id=staff-1")).json()["pending"]
        decision = {"staff_id": "staff-1", "turn_id": pending["turn_id"],
                    "revision": pending["revision"], "approve": True}
        with patch.object(self.chat.coordinator, "commit_copilot_actions", interrupted_after_tool):
            result = await self.http.post(f"{self.base}/copilot/decide", json=decision)
        self.assertEqual(result.json()["status"], "interrupted")
        self.chat.store.recover_copilot()
        again = await self.http.post(f"{self.base}/copilot/decide", json=decision)
        self.assertEqual(again.json()["status"], "interrupted")
        self.assertEqual(self.chat.store.queued_copilot_conversations(), [])
        self.assertEqual(len(self.tools.executed), 1)

    def test_local_price_patch_uses_utf16_and_changes_only_one_span(self):
        from ecommerce_callcenter_agent.chat.copilot import price_patch
        from ecommerce_callcenter_agent.voice.copilot import Alert

        sentence = "Dạ mẫu này giá 4.500.000đ, em giao chiều nay nhé."
        text = "🙂 " + sentence
        alert = Alert("Giá sai", 4500000, "4.890.000 ₫", "SKU-1", sentence)
        patch = price_patch(text, alert)
        self.assertEqual(patch["start"], text.index("4.500.000") + 1)
        self.assertEqual(patch["original"], "4.500.000đ")
        self.assertEqual(patch["replacement"], "4.890.000 ₫")
        self.assertIsNone(price_patch(text + " " + sentence, alert))

if __name__ == "__main__":
    unittest.main()
