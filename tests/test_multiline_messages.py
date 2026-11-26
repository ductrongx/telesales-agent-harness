"""A customer message may span several lines, and every surface must keep the breaks.

The three-line message below is the acceptance case: a price acknowledgement, a delivery
question and a "let me ask my family" hold. One send, one turn, three lines - so the
perception layer sees the question and the hesitation that live on lines two and three
rather than only the first sentence.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.test_harness import ScriptedClient

MULTILINE = ("Dạ, giá này vẫn trong tầm chị dự tính.\n"
             "Cho chị hỏi giao tới Bình Thạnh có tính phí không em?\n"
             "Chị hỏi người nhà thêm rồi mới quyết định nha.")

WITH_PII = ("Chị tên Nguyễn Thị Lan.\n"
            "Số của chị là 0912345678.\n"
            "Giao tới 12 Lê Lợi, Bình Thạnh nha em.")


class MultilineMessageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "chat.sqlite3"
        store = ChatStore(self.path)
        store.migrate()
        self.store = store
        self.model = ScriptedClient("Dạ em xác nhận lại ạ.", "Dạ vâng ạ.", "Dạ em ghi nhận ạ.")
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
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                      base_url="http://test")
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}})
        self.assertEqual(created.status_code, 201)
        self.conversation = created.json()["conversation"]

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def send(self, content, *, client_message_id="cid-1"):
        return await self.http.post(
            f"/conversations/{self.conversation['id']}/messages",
            json={"client_message_id": client_message_id, "content": content})

    async def history(self, **params):
        response = await self.http.get(
            f"/conversations/{self.conversation['id']}/messages", params=params)
        self.assertEqual(response.status_code, 200)
        return response.json()["messages"]

    def rows(self):
        """Read the stored content straight from SQLite, bypassing every renderer."""
        raw = sqlite3.connect(self.path)
        try:
            return [r[0] for r in raw.execute(
                "SELECT content FROM messages WHERE sender_type = 'customer' "
                "ORDER BY sequence").fetchall()]
        finally:
            raw.close()

    async def test_the_three_lines_survive_the_round_trip(self):
        sent = await self.send(MULTILINE)
        self.assertIn(sent.status_code, {200, 202})
        rows = await self.history()
        customer = [m for m in rows if m["sender_type"] == "customer"]
        self.assertEqual(len(customer), 1, "one send is one message, not one per line")
        self.assertEqual(customer[0]["content"], MULTILINE)
        self.assertEqual(customer[0]["content"].count("\n"), 2)

    async def test_sqlite_keeps_the_breaks(self):
        await self.send(MULTILINE)
        stored = self.rows()
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].count("\n"), 2)
        self.assertIn("Bình Thạnh", stored[0])

    async def test_the_agent_reads_every_line(self):
        await self.send(MULTILINE)
        seen = json.dumps(self.model.histories + self.model.extractions, ensure_ascii=False)
        for line in MULTILINE.split("\n"):
            self.assertIn(line, seen, "the model must receive the whole message")

    async def test_pii_on_a_later_line_is_still_tokenised(self):
        await self.send(WITH_PII)
        stored = self.rows()[0]
        self.assertEqual(stored.count("\n"), 2, "masking must not join the lines")
        self.assertNotIn("0912345678", stored)
        self.assertNotIn("Lê Lợi", stored)

    async def test_the_customer_reads_their_own_lines_as_typed(self):
        await self.send(WITH_PII)
        own = [m for m in await self.history(viewer="customer")
               if m["sender_type"] == "customer"][0]
        self.assertEqual(own["content"].count("\n"), 2)
        self.assertIn("0912345678", own["content"])

    async def test_a_retry_adds_no_second_message(self):
        await self.send(MULTILINE, client_message_id="cid-retry")
        await self.send(MULTILINE, client_message_id="cid-retry")
        customer = [m for m in await self.history() if m["sender_type"] == "customer"]
        self.assertEqual(len(customer), 1)
        self.assertEqual(customer[0]["content"], MULTILINE)

    async def test_a_message_of_only_blank_lines_is_refused(self):
        for blank in ("\n\n", "   \n  \t\n", "\r\n"):
            with self.subTest(blank=blank):
                response = await self.send(blank, client_message_id="cid-blank")
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.rows(), [])


if __name__ == "__main__":
    unittest.main()
