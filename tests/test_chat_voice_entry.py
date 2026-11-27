"""Voice entry points of ChatService: the call opening and a spoken turn.

They persist like a chat message (receipt, deltas, lock, ownership) but ask the runtime for a
reply worded to be read aloud, and hand every runtime event to the voice pipeline.
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, CallOpeningRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import CALL_OPENING_SENDER, ChatStore
from tests.test_harness import ScriptedClient
from tests.test_runtime_stream import StreamingModel, pieces

TEXT = "Dạ em chào chị ạ. Em là trợ lý ảo của cửa hàng ạ. Chị cần em hỗ trợ gì ạ?"


class FakeRuntime:
    """Records the requests and replays a fixed reply as sentence events."""

    def __init__(self, reply="Dạ em chào chị ạ.", status="completed"):
        self.reply, self.status, self.requests = reply, status, []

    async def session_state(self, _session_id):
        return None

    async def _events(self, request):
        self.requests.append(request)
        yield {"type": "tool_planned", "name": "catalog", "sku": None}
        yield {"type": "sentence", "text": self.reply}
        yield {"type": "final", "response": SimpleNamespace(
            status=self.status, reply=self.reply, error=None)}

    def run_stream(self, request):
        return self._events(request)

    def open_call_stream(self, request):
        return self._events(request)


class VoiceEntryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = ChatStore(Path(self._tmp.name) / "chat.sqlite3")
        self.store.migrate()
        self.addCleanup(self.store.close)

    async def _call(self, runtime):
        chat = ChatService(self.store, runtime)
        conversation = (await chat.create_conversation(
            channel="hotline", call_date="2026-10-20",
            identifiers={"phone": "0901234567"}))["conversation"]
        return chat, conversation["id"]

    async def test_a_spoken_turn_asks_for_a_spoken_reply(self):
        runtime = FakeRuntime()
        chat, cid = await self._call(runtime)
        seen = []
        receipt = await chat.voice_turn(cid, client_message_id="t1",
                                        content="máy lọc này giá bao nhiêu", on_event=seen.append)
        request = runtime.requests[0]
        self.assertIsInstance(request, AgentRequest)
        self.assertEqual((request.input_mode, request.output_mode), ("speech", "speech"))
        self.assertEqual(request.identifiers["phone"], "0901234567")
        self.assertEqual([e["type"] for e in seen], ["tool_planned", "sentence", "final"])
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["agent_message"]["content"], "Dạ em chào chị ạ.")
        deltas = [e for e in self.store.list_events(cid) if e["type"] == "message_delta"]
        self.assertEqual([d["data"]["text"] for d in deltas], ["Dạ em chào chị ạ."])

    async def test_the_opening_replies_to_a_system_marker(self):
        runtime = FakeRuntime()
        chat, cid = await self._call(runtime)
        receipt = await chat.open_voice_call(cid, client_message_id="open-1")
        request = runtime.requests[0]
        self.assertIsInstance(request, CallOpeningRequest)
        self.assertEqual(request.output_mode, "speech")
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["message"]["sender_type"], "system")
        self.assertEqual(receipt["message"]["sender_id"], CALL_OPENING_SENDER)
        messages = self.store.list_messages(cid)
        self.assertEqual([m["sender_type"] for m in messages], ["system", "agent"])

    async def test_a_retried_connect_does_not_open_twice(self):
        runtime = FakeRuntime()
        chat, cid = await self._call(runtime)
        first = await chat.open_voice_call(cid, client_message_id="open-1")
        again = await chat.open_voice_call(cid, client_message_id="open-1")
        self.assertEqual(len(runtime.requests), 1)
        self.assertEqual(first, again)

    async def test_an_async_listener_is_awaited_in_order(self):
        runtime = FakeRuntime()
        chat, cid = await self._call(runtime)
        seen = []

        async def listener(event):
            seen.append(event["type"])

        await chat.voice_turn(cid, client_message_id="t1", content="alo", on_event=listener)
        self.assertEqual(seen, ["tool_planned", "sentence", "final"])

    async def test_a_staff_owned_call_never_reaches_the_runtime(self):
        runtime = FakeRuntime()
        chat, cid = await self._call(runtime)
        with self.store._tx():
            self.store._conn.execute(
                "UPDATE conversations SET owner_type='staff', assigned_staff_id='s1' WHERE id=?", (cid,))
        receipt = await chat.voice_turn(cid, client_message_id="t1", content="alo")
        self.assertEqual(receipt["status"], "staff_owned")
        self.assertEqual(runtime.requests, [])

    async def test_a_stream_without_final_fails_the_turn_cleanly(self):
        class NoFinal(FakeRuntime):
            async def _events(self, request):
                self.requests.append(request)
                yield {"type": "sentence", "text": "Dạ."}

        chat, cid = await self._call(NoFinal())
        receipt = await chat.voice_turn(cid, client_message_id="t1", content="alo")
        self.assertEqual(receipt["status"], "failed")
        self.assertEqual(receipt["error"]["code"], "execution_error")


class VoiceEntryRuntimeTests(unittest.IsolatedAsyncioTestCase):
    """The same entry points against the real runtime."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = ChatStore(Path(self._tmp.name) / "chat.sqlite3")
        self.store.migrate()
        self.addCleanup(self.store.close)

    async def _conversation(self, chat):
        return (await chat.create_conversation(
            channel="hotline", call_date="2026-10-20", identifiers={}))["conversation"]["id"]

    async def test_a_streamed_spoken_reply_matches_its_deltas(self):
        chat = ChatService(self.store, AgentRuntime(StreamingModel(pieces(TEXT)), turn_timeout=30))
        cid = await self._conversation(chat)
        sentences = []
        receipt = await chat.voice_turn(
            cid, client_message_id="t1", content="alo shop, em là trợ lý ảo hả",
            on_event=lambda e: sentences.append(e["text"]) if e["type"] == "sentence" else None)
        self.assertEqual(receipt["status"], "completed")
        self.assertGreaterEqual(len(sentences), 2)
        self.assertEqual(" ".join(sentences), receipt["agent_message"]["content"])

    async def test_the_opening_runs_and_then_the_customer_speaks(self):
        runtime = AgentRuntime(ScriptedClient("Dạ em chào chị ạ.", "Dạ máy này êm lắm ạ.", "Dạ máy này êm lắm ạ."), turn_timeout=30)
        chat = ChatService(self.store, runtime)
        cid = await self._conversation(chat)
        opening = await chat.open_voice_call(cid, client_message_id="open-1")
        self.assertEqual(opening["status"], "completed")
        turn = await chat.voice_turn(cid, client_message_id="t1", content="máy này chạy ồn không")
        self.assertEqual(turn["status"], "completed")
        self.assertEqual([m["sender_type"] for m in self.store.list_messages(cid)],
                         ["system", "agent", "customer", "agent"])


if __name__ == "__main__":
    unittest.main()
