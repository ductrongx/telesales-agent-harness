"""Server-sent events: one feed per conversation and one global feed for the lists.

SSE is the only realtime channel in the product: the browser sends HTTP and the server
pushes every change back. These tests pin the wire format the UI depends on, the resume
behaviour after a dropped connection, and that the global feed does not replay the whole
history to a reader that has just loaded the lists over HTTP.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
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


def _frames(text):
    """Parse an SSE payload into [{'id','event','data'}], ignoring comments/heartbeats."""
    frames = []
    for block in text.split("\n\n"):
        frame = {}
        for line in block.splitlines():
            if not line or line.startswith(":"):
                continue
            field, _, value = line.partition(": ")
            frame[field] = value
        if frame.get("event"):
            frame["data"] = json.loads(frame.get("data") or "null")
            frames.append(frame)
    return frames


class SseFeedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        self.store.migrate()
        self.runtime = AgentRuntime(ScriptedClient("agent answer", "second answer"))
        self.chat = ChatService(self.store, self.runtime)

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=self.runtime, chat=self.chat)
            finally:
                self.store.close()

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                      base_url="http://test")
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}})
        self.conversation = created.json()["conversation"]

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def _read(self, target, *, headers=None, minimum=1, timeout=8.0):
        """Open a stream, collect frames until `minimum` arrive, then disconnect.

        httpx's ASGI transport buffers a response until the app finishes, which an event
        stream never does, so the app is driven directly: that still exercises routing and
        the middleware, and it lets the test hang up the way a browser does.
        """
        path, _, query = target.partition("?")
        raw_headers = [(b"host", b"test"), (b"accept", b"text/event-stream")]
        raw_headers += [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
                 "http_version": "1.1", "method": "GET", "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": query.encode(),
                 "root_path": "", "headers": raw_headers,
                 "client": ("test", 1234), "server": ("test", 80)}
        buffer, start, hang_up = "", {}, asyncio.Event()
        requested = False

        async def receive():
            nonlocal requested
            if not requested:
                requested = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await hang_up.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal buffer
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                buffer += message.get("body", b"").decode("utf-8")
                if len(_frames(buffer)) >= minimum:
                    hang_up.set()

        try:
            await asyncio.wait_for(self.app(scope, receive, send), timeout)
        except asyncio.TimeoutError:
            pass
        finally:
            hang_up.set()
        self.assertEqual(start.get("status"), 200)
        self.assertIn((b"content-type", b"text/event-stream; charset=utf-8"),
                      start.get("headers", []))
        return _frames(buffer)

    async def test_a_conversation_feed_replays_its_own_events_with_the_conversation_id(self):
        path = f"/conversations/{self.conversation['id']}/messages"
        await self.http.post(path, json={"client_message_id": "t1", "content": "xin chao"})
        frames = await self._read(f"/conversations/{self.conversation['id']}/events", minimum=3)
        types = [frame["event"] for frame in frames]
        self.assertEqual(types[0], "message.created")
        self.assertIn("message.processed", types)
        # Every frame is routable on its own: no second request to learn where it belongs.
        for frame in frames:
            self.assertEqual(frame["data"]["conversation_id"], self.conversation["id"])
            self.assertGreater(int(frame["id"]), 0)
        created = [f["data"]["message"] for f in frames if f["event"] == "message.created"]
        # The payload is the same public message shape GET /messages returns, so the client
        # can render it without refetching the history.
        listed = (await self.http.get(
            f"/conversations/{self.conversation['id']}/messages")).json()["messages"]
        self.assertEqual([m["id"] for m in created], [m["id"] for m in listed])
        self.assertEqual(created[0].keys(), listed[0].keys())

    async def test_a_conversation_feed_resumes_after_the_last_event_id(self):
        path = f"/conversations/{self.conversation['id']}/messages"
        await self.http.post(path, json={"client_message_id": "t1", "content": "xin chao"})
        first = await self._read(f"/conversations/{self.conversation['id']}/events", minimum=3)
        cursor = first[-1]["id"]
        await self.http.post(path, json={"client_message_id": "t2", "content": "con hang khong"})
        resumed = await self._read(f"/conversations/{self.conversation['id']}/events",
                                   headers={"Last-Event-ID": cursor}, minimum=1)
        self.assertTrue(resumed)
        # Resume means "strictly after": nothing already delivered comes back.
        self.assertTrue(all(int(frame["id"]) > int(cursor) for frame in resumed))
        self.assertIn("message.created", [frame["event"] for frame in resumed])

    async def test_a_broken_resume_cursor_is_rejected(self):
        url = f"/conversations/{self.conversation['id']}/events"
        self.assertEqual((await self.http.get(url, headers={"Last-Event-ID": "abc"})).status_code, 422)
        self.assertEqual((await self.http.get(url, params={"after_id": -1})).status_code, 422)
        self.assertEqual((await self.http.get("/events", headers={"Last-Event-ID": "abc"})).status_code, 422)

    async def test_the_global_feed_starts_at_now_and_carries_every_conversation(self):
        other = (await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": "2026-10-20", "identifiers": {}})).json()["conversation"]
        # History from before the reader connected: it already has that from the HTTP lists.
        await self.http.post(f"/conversations/{self.conversation['id']}/messages",
                             json={"client_message_id": "old", "content": "tin cu"})
        before = self.store.last_event_id()

        async def send_later():
            await asyncio.sleep(0.4)
            await self.http.post(f"/conversations/{other['id']}/messages",
                                 json={"client_message_id": "new", "content": "tin moi"})

        task = asyncio.ensure_future(send_later())
        frames = await self._read("/events", minimum=1)
        await task
        self.assertTrue(frames)
        self.assertTrue(all(int(frame["id"]) > before for frame in frames))
        self.assertEqual({frame["data"]["conversation_id"] for frame in frames}, {other["id"]})

    async def test_the_global_feed_replays_from_an_explicit_cursor(self):
        await self.http.post(f"/conversations/{self.conversation['id']}/messages",
                             json={"client_message_id": "t1", "content": "xin chao"})
        frames = await self._read("/events?after_id=0", minimum=3)
        self.assertGreaterEqual(len(frames), 3)
        self.assertEqual({frame["data"]["conversation_id"] for frame in frames},
                         {self.conversation["id"]})


if __name__ == "__main__":
    unittest.main()
