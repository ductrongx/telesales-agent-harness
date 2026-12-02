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

    async def messages(self):
        return (await self.http.get(f"{self.base}/messages")).json()["messages"]

    async def test_draft_is_not_sent_and_the_sent_text_is_what_history_keeps(self):
        await self.start("Dạ mẫu này còn hàng ạ.")
        self.assertEqual((await self.http.get(f"{self.base}/copilot")).json(),
                         {"mode": "auto", "pending": None})
        self.assertEqual((await self.http.put(f"{self.base}/mode", json={"mode": "copilot"})).status_code, 200)
        sent = await self.http.post(f"{self.base}/messages", json={
            "client_message_id": "c1", "content": "Mẫu này còn hàng không em?"})
        self.assertEqual(sent.status_code, 202, "the customer waits for the staff member")
        self.assertEqual([m["sender_type"] for m in await self.messages()], ["customer"])
        pending = (await self.http.get(f"{self.base}/copilot")).json()["pending"]
        self.assertEqual(pending["kind"], "reply")
        busy = await self.http.post(f"{self.base}/messages", json={
            "client_message_id": "c2", "content": "Alo?"})
        self.assertEqual(busy.status_code, 409)
        self.assertEqual((await self.http.put(f"{self.base}/mode", json={"mode": "auto"})).status_code, 409)

        wrong = await self.http.post(f"{self.base}/copilot/send", json={
            "text": "Dạ máy này giá 4.500.000đ chị nhé."})
        self.assertEqual(wrong.status_code, 422)
        self.assertIn("unsupported_figure", [f["code"] for f in wrong.json()["findings"]])
        ok = await self.http.post(f"{self.base}/copilot/send", json={
            "text": "Dạ em kiểm tra mẫu này rồi báo chị ngay nhé.", "staff_id": "staff-1"})
        self.assertEqual(ok.status_code, 200, ok.text)
        history = await self.messages()
        self.assertEqual([m["sender_type"] for m in history], ["customer", "agent"])
        self.assertEqual(history[-1]["content"], "Dạ em kiểm tra mẫu này rồi báo chị ngay nhé.")
        state = await self.runtime.session_state(self.cid)
        self.assertEqual(state["messages"][-1].content, "Dạ em kiểm tra mẫu này rồi báo chị ngay nhé.")
        [row] = self.chat.store.list_copilot_feedback(self.cid)
        self.assertEqual((row["author"], row["copilot"]["edited"]), ("staff-1", True))
        stats = (await self.http.get("/staff/copilot/stats")).json()
        self.assertEqual(stats["staff"]["staff-1"]["edited"], 1)

    async def test_an_order_waits_for_approval_then_runs(self):
        await self.start(tool_call("order_create", {"sku": "SKU-1", "qty": 1, "payment": "COD"}),
                         "Dạ vâng ạ.")
        await self.http.put(f"{self.base}/mode", json={"mode": "copilot"})
        draft = (await self.http.post(f"{self.base}/copilot/suggest", json={
            "text": "Chị lấy 1 cái nhé"})).json()
        self.assertEqual(draft["kind"], "action")
        self.assertEqual(self.tools.executed, [], "no order before approval")
        action_id = draft["actions"][0]["id"]
        bad = await self.http.post(f"{self.base}/copilot/decide", json={
            "approve": True, "edits": {action_id: {"sku": "OTHER"}}})
        self.assertEqual((bad.status_code, bad.json()["error"]["code"]), (409, "bad_edit"))
        self.assertEqual(self.tools.executed, [])
        decided = await self.http.post(f"{self.base}/copilot/decide", json={
            "approve": True, "edits": {action_id: {"qty": 2}}})
        self.assertEqual(decided.json()["kind"], "reply", decided.text)
        self.assertEqual(self.tools.executed[0][0][1]["qty"], 2)
        check = await self.http.post(f"{self.base}/copilot/check", json={"text": "Dạ vâng ạ."})
        self.assertEqual(check.json(), {"findings": []})
        send = await self.http.post(f"{self.base}/copilot/send", json={"text": decided.json()["text"]})
        self.assertEqual(send.status_code, 200, send.text)

    async def test_refusal_and_back_to_auto(self):
        await self.start(tool_call("order_create", {"sku": "SKU-1", "qty": 1}),
                         "Dạ em chưa lên đơn ạ.", "Dạ chào chị ạ.")
        await self.http.put(f"{self.base}/mode", json={"mode": "copilot"})
        await self.http.post(f"{self.base}/copilot/suggest", json={"text": "Lấy 1 cái"})
        refused = await self.http.post(f"{self.base}/copilot/decide", json={
            "approve": False, "reason": "khách chưa chốt"})
        self.assertEqual(refused.json()["kind"], "reply")
        self.assertEqual(self.tools.executed, [])
        await self.http.post(f"{self.base}/copilot/send", json={"text": refused.json()["text"]})
        [row] = self.chat.store.list_copilot_feedback(self.cid)
        self.assertEqual(row["copilot"]["actions"][0]["decision"], "rejected")
        self.assertEqual((await self.http.put(f"{self.base}/mode", json={"mode": "auto"})).status_code, 200)
        auto = await self.http.post(f"{self.base}/messages", json={
            "client_message_id": "a1", "content": "Chào em"})
        self.assertEqual(auto.status_code, 200, auto.text)
        self.assertEqual(auto.json()["status"], "completed")

    async def test_closing_drops_the_draft(self):
        await self.start("Dạ vâng ạ.")
        await self.http.put(f"{self.base}/mode", json={"mode": "copilot"})
        await self.http.post(f"{self.base}/copilot/suggest", json={"text": "Alo"})
        await self.http.post(f"{self.base}/close")
        self.assertIsNone((await self.http.get(f"{self.base}/copilot")).json()["pending"])
        state = await self.runtime.session_state(self.cid)
        self.assertNotEqual(state["messages"][-1].type, "ai")


if __name__ == "__main__":
    unittest.main()
