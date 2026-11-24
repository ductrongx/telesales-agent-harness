"""``open_call_stream``: the agent opens a call before the customer has said a word."""
import json
import tempfile
import unittest
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, CallOpeningRequest
from ecommerce_callcenter_agent.agent.memory import MemoryServices
from ecommerce_callcenter_agent.agent.request import OPENING_NOTE, OPENING_TRIGGER
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_evaluation_adapter import PHONE, ResolvingCRM, ScriptedClient
from tests.test_agent_loop import Model


def opening(session="open-1", turn="open", **kwargs):
    return CallOpeningRequest(session_id=session, turn_id=turn, channel="hotline",
                              call_date="2026-10-15", identifiers=kwargs.pop("identifiers", {}),
                              **kwargs)


async def drain(stream):
    return [event async for event in stream]


class ContractTests(unittest.TestCase):
    def test_a_call_opening_carries_no_customer_words(self):
        request = opening()
        self.assertEqual(request.output_mode, "speech")
        self.assertFalse(hasattr(request, "message"))
        with self.assertRaises(ValidationError):
            CallOpeningRequest(session_id="s", turn_id="t", channel="hotline", call_date="2026-10-15",
                               identifiers={}, message="alo")


class NewCallerTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_agent_speaks_first_and_no_customer_message_is_invented(self):
        model = Model("Dạ chào anh chị, em là trợ lý ảo của shop, em có thể giúp gì ạ?")
        runtime = AgentRuntime(model, turn_timeout=30)
        events = await drain(runtime.open_call_stream(opening()))
        self.assertEqual(events[-1]["type"], "final")
        response = events[-1]["response"]
        self.assertEqual(response.status, "completed")
        self.assertIn("trợ lý ảo", response.reply)
        # Only the model's answer: no perception call (it needs customer words).
        self.assertEqual(len(model.requests), 1)
        state = await runtime.session_state("open-1")
        self.assertEqual([type(m) for m in state["messages"]], [AIMessage])

    async def test_the_request_says_how_to_open_and_is_spoken(self):
        model = Model("Dạ chào anh chị ạ.")
        await drain(AgentRuntime(model, turn_timeout=30).open_call_stream(opening()))
        contents = [m["content"] for m in model.requests[0]["messages"] if isinstance(m.get("content"), str)]
        self.assertTrue(any(OPENING_NOTE in c for c in contents))
        self.assertIn(OPENING_TRIGGER, contents)
        self.assertTrue(any("đọc thành tiếng" in c for c in contents), "a voice opening is worded for the ear")

    async def test_the_trigger_is_not_kept_in_the_conversation(self):
        model = Model("Dạ chào anh chị ạ.", "Dạ em ghi nhận rồi ạ.")
        runtime = AgentRuntime(model, turn_timeout=30)
        await drain(runtime.open_call_stream(opening()))
        await drain(runtime.run_stream(AgentRequest(
            session_id="open-1", turn_id="t1", message="Em tra giúp chị với", channel="hotline",
            call_date="2026-10-15", identifiers={}, output_mode="speech")))
        second = model.requests[1]["messages"]
        flat = json.dumps(second, ensure_ascii=False)
        self.assertNotIn(OPENING_TRIGGER, flat)
        self.assertNotIn(OPENING_NOTE, flat)
        self.assertIn("Dạ chào anh chị ạ.", flat, "the agent's opening is part of the call's history")
        state = await runtime.session_state("open-1")
        self.assertEqual([type(m) for m in state["messages"]], [AIMessage, HumanMessage, AIMessage])

    async def test_opening_twice_is_a_replay_not_a_second_greeting(self):
        model = Model("Dạ chào anh chị ạ.", "KHÔNG ĐƯỢC DÙNG")
        runtime = AgentRuntime(model, turn_timeout=30)
        first = (await drain(runtime.open_call_stream(opening())))[-1]["response"]
        again = (await drain(runtime.open_call_stream(opening())))[-1]["response"]
        self.assertEqual(first.reply, again.reply)
        self.assertEqual(len(model.requests), 1)

    async def test_a_chat_turn_never_sees_the_opening_machinery(self):
        model = Model("Dạ em xem ngay ạ.")
        await AgentRuntime(model, turn_timeout=30).run(AgentRequest(
            session_id="chat", turn_id="t1", message="Em tra giúp chị với", channel="web_chat",
            call_date="2026-10-15", identifiers={}))
        flat = json.dumps(model.requests[0]["messages"], ensure_ascii=False)
        self.assertNotIn(OPENING_NOTE, flat)
        self.assertNotIn(OPENING_TRIGGER, flat)


class ReturningCallerTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_brief_reaches_the_model_on_the_opening_turn(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SqliteMemoryStore(Path(tmp.name) / "memory.sqlite3")
        store.migrate()
        self.addCleanup(store.close)
        client = ScriptedClient()
        runtime = AgentRuntime(client, crm_client=ResolvingCRM(), turn_timeout=30,
                               memory=MemoryServices(store))
        # Call one: the customer says the room size; the call ends.
        first = await runtime.run(AgentRequest(
            session_id="call-1", turn_id="c1t1", message="phòng em 22 mét vuông, tư vấn giúp em",
            channel="hotline", call_date="2026-10-15", identifiers={"phone": PHONE}))
        self.assertEqual(first.status, "completed")
        runtime.close_session(await runtime.session_state("call-1"))
        # Call two connects. The caller has said nothing; the agent already knows them.
        events = await drain(runtime.open_call_stream(opening(
            session="call-2", turn="c2open", identifiers={"phone": PHONE})))
        response = events[-1]["response"]
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.identity_status, "resolved")
        # The scripted model only answers with the room area when the brief put it in the request.
        self.assertIn("22 mét vuông", response.reply)
        state = await runtime.session_state("call-2")
        self.assertEqual([type(m) for m in state["messages"]], [AIMessage])
        self.assertTrue(state["call_brief"].get("is_returning"))


if __name__ == "__main__":
    unittest.main()
