"""Chat: with streaming on, each sentence reaches the event feed before the turn finishes."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ecommerce_callcenter_agent.agent import streaming
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.test_runtime_stream import StreamingModel, pieces
from tests.test_harness import ScriptedClient

TEXT = "Dạ em chào chị ạ. Máy này chạy êm lắm ạ. Chị cần em tư vấn thêm gì không ạ?"


class ChatStreamTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = ChatStore(Path(self._tmp.name) / "chat.sqlite3")
        self.store.migrate()
        self.addCleanup(self.store.close)

    async def _send(self, runtime):
        chat = ChatService(self.store, runtime)
        conversation = (await chat.create_conversation(
            channel="web_chat", call_date="2026-10-20", identifiers={}))["conversation"]
        receipt = await chat.send_message(conversation["id"], client_message_id="m1",
                                          content="Máy lọc không khí này thế nào em?")
        return conversation["id"], receipt

    async def test_the_events_carry_each_sentence_and_match_the_final_text(self):
        with patch.dict("os.environ", {streaming.STREAM_ENV: "1"}):
            conversation_id, receipt = await self._send(
                AgentRuntime(StreamingModel(pieces(TEXT)), turn_timeout=30))
        events = self.store.list_events(conversation_id)
        deltas = [e["data"]["text"] for e in events if e["type"] == "message_delta"]
        self.assertGreaterEqual(len(deltas), 3)
        self.assertEqual(" ".join(deltas), receipt["agent_message"]["content"])
        types = [e["type"] for e in events]
        self.assertLess(max(i for i, t in enumerate(types) if t == "message_delta"),
                        types.index("message.processed"))

    async def test_with_streaming_off_there_are_no_deltas(self):
        with patch.dict("os.environ", {streaming.STREAM_ENV: "0"}):
            conversation_id, receipt = await self._send(
                AgentRuntime(ScriptedClient("Dạ em chào chị ạ."), turn_timeout=30))
        self.assertEqual(receipt["agent_message"]["content"], "Dạ em chào chị ạ.")
        self.assertNotIn("message_delta",
                         [e["type"] for e in self.store.list_events(conversation_id)])


class AddEventTests(unittest.TestCase):
    def test_add_event_appends_to_the_feed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatStore(Path(tmp) / "c.sqlite3")
            store.migrate()
            conversation = store.create_conversation(
                channel="web", call_date="2026-10-20", identifiers={})
            store.add_event(conversation["id"], "message_delta", {"text": "x"})
            self.assertEqual([e["type"] for e in store.list_events(conversation["id"])
                              if e["type"] == "message_delta"], ["message_delta"])
            store.close()


if __name__ == "__main__":
    unittest.main()
