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
from ecommerce_callcenter_agent.agent.seed_history import seed_memory_from_history
from ecommerce_callcenter_agent.agent.turn_kind import call_opening_facts, connected_greeting
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_evaluation_adapter import CUSTOMER, PHONE, ResolvingCRM, ScriptedClient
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
        greeting = "Dạ em chào mình. Em là trợ lý ảo của shop. Hôm nay em giúp gì được cho mình ạ?"
        model = Model(greeting)
        runtime = AgentRuntime(model, turn_timeout=30)
        events = await drain(runtime.open_call_stream(opening()))
        self.assertEqual(events[-1]["type"], "final")
        response = events[-1]["response"]
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.reply, greeting)
        self.assertEqual(len(model.requests), 1)
        self.assertNotIn("tools", model.requests[0])
        self.assertEqual([message["content"] for message in model.requests[0]["messages"]
                          if message["role"] == "user"], [OPENING_TRIGGER])
        state = await runtime.session_state("open-1")
        self.assertEqual([type(m) for m in state["messages"]], [AIMessage])

    async def test_the_opening_recovers_from_a_missing_or_unusable_draft(self):
        for draft in (TimeoutError(), "  ", "Em là trợ lý ảo. Mã đơn 123 của chị đúng chưa ạ?"):
            with self.subTest(draft=draft):
                model = Model(draft)
                answer = await drain(AgentRuntime(model, turn_timeout=30).open_call_stream(opening()))
                self.assertIn("cần em giúp gì", answer[-1]["response"].reply)
                self.assertEqual(len(model.requests), 1)

    async def test_the_trigger_is_not_kept_in_the_conversation(self):
        model = Model("Dạ em là trợ lý ảo của shop. Em giúp gì được cho mình ạ?", "Dạ em ghi nhận rồi ạ.")
        runtime = AgentRuntime(model, turn_timeout=30)
        await drain(runtime.open_call_stream(opening()))
        await drain(runtime.run_stream(AgentRequest(
            session_id="open-1", turn_id="t1", message="Em tra giúp chị với", channel="hotline",
            call_date="2026-10-15", identifiers={}, output_mode="speech")))
        self.assertEqual(len(model.requests), 2)
        second = model.requests[1]["messages"]
        flat = json.dumps(second, ensure_ascii=False)
        self.assertNotIn(OPENING_TRIGGER, flat)
        self.assertNotIn(OPENING_NOTE, flat)
        self.assertIn("trợ lý ảo của shop", flat, "the agent's opening is part of the call's history")
        state = await runtime.session_state("open-1")
        self.assertEqual([type(m) for m in state["messages"]], [AIMessage, HumanMessage, AIMessage])

    async def test_opening_twice_is_a_replay_not_a_second_greeting(self):
        model = Model("Em chào mình, em là trợ lý ảo của shop. Mình cần em giúp gì ạ?", "KHÔNG ĐƯỢC DÙNG")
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
    async def test_opening_names_previous_product_and_blocker_in_first_reply(self):
        with tempfile.TemporaryDirectory() as folder:
            with SqliteMemoryStore(Path(folder) / "memory.sqlite3") as store:
                store.migrate()
                memory = MemoryServices(store)
                await seed_memory_from_history(memory, CUSTOMER, [{
                    "session_id": "prior-sale", "date": "2026-10-14", "channel": "phone",
                    "summary": "Tư vấn AirPure X, khách cần hỏi chồng.",
                    "facts": [
                        {"field": "product_advised", "value": "SKU-AP-X"},
                        {"field": "blocker", "value": "can hoi chong"},
                    ],
                }])
                model = Model("Dạ, em chào [[NAME_2]]. Em là trợ lý ảo của shop. "
                              "Mình đã hỏi ý kiến anh nhà về chiếc AirPure X chưa ạ?")
                runtime = AgentRuntime(model, crm_client=ResolvingCRM(), memory=memory, turn_timeout=30)
                response = (await drain(runtime.open_call_stream(opening(
                    identifiers={"phone": PHONE}))))[-1]["response"]
                self.assertEqual(response.status, "completed")
                self.assertEqual(response.reply, "Dạ, em chào Khách A. Em là trợ lý ảo của shop. "
                                 "Mình đã hỏi ý kiến anh nhà về chiếc AirPure X chưa ạ?")
                self.assertEqual(len(model.requests), 1)
                prompt = model.requests[0]["messages"][0]["content"]
                self.assertIn("AirPure X", prompt)
                self.assertIn("cần hỏi chồng", prompt)
                self.assertNotIn("Khách A", prompt)
                self.assertNotIn(PHONE, prompt)

    def test_shared_number_gets_one_identity_question_and_no_recap(self):
        facts = call_opening_facts({
            "identity": {"status": "ambiguous", "matches": []},
            "call_brief": {"is_returning": True, "continuity_anchor": {
                "product": "SKU-AP-X", "concern": ["can hoi chong"]}},
        })
        self.assertEqual(facts, {"kind": "shared", "honorific": "mình"})
        reply = connected_greeting(facts)
        self.assertIn("xin tên", reply)
        self.assertEqual(reply.count("?"), 1)
        self.assertNotIn("AirPure", reply)
        self.assertNotIn("hỏi chồng", reply)

    async def test_opening_does_not_speak_private_brief_before_customer_request(self):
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
        self.assertIn("trợ lý ảo", response.reply)
        self.assertIn("hỗ trợ tiếp việc lần trước", response.reply)
        self.assertNotIn("22 mét vuông", response.reply)
        state = await runtime.session_state("call-2")
        self.assertEqual([type(m) for m in state["messages"]], [AIMessage])
        self.assertTrue(state["call_brief"].get("is_returning"))


if __name__ == "__main__":
    unittest.main()
