"""/voice/* over HTTP with a scripted runtime: a call driven by typed customer words."""
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import asyncio
import json
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.voice.config import load_voice_config
from ecommerce_callcenter_agent.voice.dependencies import VoiceDependencyError
from ecommerce_callcenter_agent.voice.service import VoiceService, catalog_product_name


class Runtime:
    """Greets, then answers every turn with a price in digits."""

    def __init__(self):
        self.requests = []

    async def session_state(self, _session_id):
        return None

    async def set_owner(self, _session_id, _owner):
        return None

    async def _play(self, request, text):
        self.requests.append(request)
        yield {"type": "sentence", "text": text}
        yield {"type": "final", "response": SimpleNamespace(status="completed", reply=text, error=None)}

    def open_call_stream(self, request):
        return self._play(request, "Dạ em chào chị ạ.")

    def run_stream(self, request):
        return self._play(request, "Dạ máy này giá 4.890.000đ ạ.")


def parse_sse(body: str) -> list[dict]:
    events = []
    for block in body.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "data" in fields:
            events.append({"id": int(fields["id"]), "type": fields["event"], **json.loads(fields["data"])})
    return events


class VoiceApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        self.store.migrate()
        self.runtime = Runtime()
        chat = ChatService(self.store, self.runtime)
        self.voice = VoiceService(chat, load_voice_config(), audio_ready=False)

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=self.runtime, chat=chat, voice=self.voice)
            finally:
                await self.voice.aclose()
                self.store.close()

        self.app = create_app(Settings(), service_factory=services)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temp.cleanup()

    async def start(self):
        response = await self.http.post("/voice/calls", json={"call_date": "2026-10-20", "phone": "0901234567"})
        self.assertEqual(response.status_code, 201, response.text)
        call = response.json()["call"]
        await self.voice.idle(call["call_id"])
        return call

    async def events(self, call_id, **headers):
        # A call that has ended: the stream replays everything and closes.
        response = await self.http.get(f"/voice/calls/{call_id}/events", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        return parse_sse(response.text)

    async def test_a_typed_call_end_to_end(self):
        call = await self.start()
        self.assertNotIn("0901234567", json.dumps(call))
        listed = (await self.http.get("/voice/calls")).json()["calls"]
        self.assertEqual([c["call_id"] for c in listed], [call["call_id"]])
        detail = await self.http.get(f"/voice/calls/{call['call_id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["call"]["conversation_id"], call["conversation_id"])

        response = await self.http.post(f"/voice/calls/{call['call_id']}/utterance",
                                         json={"text": "máy này giá bao nhiêu, số chị 0901234567"})
        self.assertEqual(response.status_code, 202)
        await self.voice.idle(call["call_id"])
        ended = (await self.http.post(f"/voice/calls/{call['call_id']}/hangup")).json()["call"]
        self.assertEqual(ended["state"], "ended")
        self.assertEqual((await self.http.get("/voice/calls")).json()["calls"], [])

        events = await self.events(call["call_id"])
        types = [e["type"] for e in events]
        for expected in ("call.state", "brief.ready", "agent.sentence", "transcript.final",
                         "turn.commit", "latency.turn"):
            self.assertIn(expected, types)
        self.assertLess(types.index("brief.ready"), types.index("transcript.final"))
        self.assertEqual(events[-1], {**events[-1], "type": "call.state", "state": "ended"})
        said = [e["text"] for e in events if e["type"] == "agent.sentence"]
        self.assertEqual(said, ["Dạ em chào chị ạ.", "Dạ máy này giá 4.890.000đ ạ."])
        heard = [e["text"] for e in events if e["type"] == "transcript.final"][0]
        self.assertNotIn("0901234567", heard)        # the customer's words are redacted
        self.assertEqual(self.runtime.requests[1].output_mode, "speech")

        conversation = self.store.get_conversation(call["conversation_id"])
        self.assertEqual(conversation["status"], "closed")
        self.assertEqual(conversation["channel"], "hotline")

    async def test_last_event_id_resumes_the_stream(self):
        call = await self.start()
        await self.http.post(f"/voice/calls/{call['call_id']}/hangup")
        everything = await self.events(call["call_id"])
        resumed = await self.events(call["call_id"], **{"Last-Event-ID": str(everything[1]["id"])})
        self.assertEqual(resumed, everything[2:])

    async def test_audio_endpoints_say_why_they_are_unavailable(self):
        call = await self.start()
        offer = {"sdp": "v=0", "type": "offer"}
        response = await self.http.post(f"/voice/calls/{call['call_id']}/offer", json=offer)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "voice_unavailable")
        staff = {"staff_id": "staff-1", **offer}
        response = await self.http.post(f"/voice/calls/{call['call_id']}/staff/offer", json=staff)
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "not_staff_active"))
        self.assertEqual((await self.http.post(f"/voice/calls/{call['call_id']}/release")).status_code, 501)

    async def test_offer_distinguishes_dependency_and_engine_failures(self):
        call = await self.start()
        self.voice.audio_ready = True
        for failure, code in ((VoiceDependencyError("SessionOptions missing"), "voice_dependencies"),
                              (RuntimeError("initialization failed"), "voice_engine_failed")):
            async def broken_loader(_config):
                raise failure

            self.voice._engine_loader = broken_loader
            with self.assertLogs("ecommerce_callcenter_agent.voice.service", level="ERROR"):
                response = await self.http.post(f"/voice/calls/{call['call_id']}/offer",
                                                json={"sdp": "v=0", "type": "offer"})
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, code))

    async def test_staff_endpoints_follow_the_handoff(self):
        call = await self.start()
        path = f"/voice/calls/{call['call_id']}"
        refused = await self.http.post(path + "/takeover", json={"staff_id": "staff-1"})
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "not_waiting"))
        handoff = self.store.start_handoff(call["conversation_id"], turn_id="t-h", call_id="state",
                                           brief={"summary": "x"}, provider="agent-state")
        self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="T-1")
        await self.http.post(path + "/utterance", json={"text": "cho chị gặp người"})
        await self.voice.idle(call["call_id"])
        taken = await self.http.post(path + "/takeover", json={"staff_id": "staff-1"})
        self.assertEqual((taken.status_code, taken.json()["call"]["state"]), (200, "staff_active"))
        other = await self.http.post(path + "/takeover", json={"staff_id": "staff-2"})
        self.assertEqual((other.status_code, other.json()["error"]["code"]), (409, "already_assigned"))
        said = await self.http.post(path + "/staff/say", json={"staff_id": "staff-1", "text": "Dạ em nghe ạ."})
        self.assertEqual((said.status_code, said.json()["sent"]), (200, True))
        wrong = await self.http.post(path + "/staff/say", json={"staff_id": "staff-2", "text": "alo"})
        self.assertEqual(wrong.status_code, 409)
        invalid = await self.http.post(path + "/staff/say", json={"staff_id": "staff-1"})
        self.assertEqual(invalid.status_code, 422)
        await self.voice.idle(call["call_id"])

        active = self.voice.get(call["call_id"])
        active.bus.publish("guard.alert", turn_id="spoken", speaker="staff", rule="Giá sai",
                           source="voice", staff_id="staff-1")
        active.bus.publish("copilot.suggestion", turn_id="spoken", text="Đính chính giá.",
                           staff_id="staff-1")
        await self.http.post(path + "/hangup")
        for staff_id in (None, "staff-2", "staff-1"):
            response = await self.http.get(path + "/events", params={"staff_id": staff_id} if staff_id else {})
            events = {e["type"] for e in parse_sse(response.text) if e.get("turn_id") == "spoken"}
            self.assertEqual(events, {"guard.alert", "copilot.suggestion"} if staff_id == "staff-1" else set())

    async def test_queue_takes_live_call_before_announcement_and_only_one_staff_wins(self):
        call = await self.start()
        voice = self.voice.get(call["call_id"])
        voice.transition("thinking")
        voice.transition("speaking")
        handoff = self.store.start_handoff(call["conversation_id"], turn_id="t-h", call_id="state",
                                           brief={"summary": "x"}, provider="agent-state")
        self.store.settle_handoff(handoff["id"], status="queued", external_ticket_id="T-1")
        queue_path = f"/staff/handoffs/{handoff['id']}/accept"
        call_path = f"/voice/calls/{call['call_id']}"

        results = await asyncio.gather(*(self.http.post(queue_path, json={"staff_id": staff_id})
                                         for staff_id in ("staff-1", "staff-2")))
        self.assertEqual(sorted(response.status_code for response in results), [200, 409])
        accepted = next(response.json() for response in results if response.status_code == 200)
        winner = accepted["assigned_staff_id"]
        self.assertEqual(accepted["voice_call_id"], call["call_id"])
        self.assertEqual((voice.state, voice.staff_id), ("staff_active", winner))
        states = [event["state"] for event in voice.bus.history() if event["type"] == "call.state"]
        self.assertEqual(states[-3:], ["speaking", "handoff_pending", "staff_active"])
        repeated = await self.http.post(call_path + "/takeover", json={"staff_id": winner})
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(sum(event.get("state") == "staff_active" for event in voice.bus.history()), 1)
        said = await self.http.post(call_path + "/staff/say", json={"staff_id": winner, "text": "Dạ em nghe ạ."})
        self.assertTrue(said.json()["sent"])

    async def test_unknown_and_ended_calls(self):
        self.assertEqual((await self.http.get("/voice/calls/call-000000000000/events")).status_code, 404)
        self.assertEqual((await self.http.post("/voice/calls/nope/hangup")).status_code, 422)
        call = await self.start()
        await self.http.post(f"/voice/calls/{call['call_id']}/hangup")
        response = await self.http.post(f"/voice/calls/{call['call_id']}/utterance", json={"text": "alo"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "call_ended")

    async def test_too_many_calls_is_refused(self):
        for _ in range(self.voice.registry.max_concurrent):
            await self.start()
        response = await self.http.post("/voice/calls", json={"call_date": "2026-10-20"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "voice_busy")


class RealRuntimeCallTests(unittest.IsolatedAsyncioTestCase):
    """The same service over the real AgentRuntime (scripted model): opening, then a turn."""

    async def test_opening_and_a_turn_through_the_harness(self):
        from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
        from tests.test_harness import ScriptedClient

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = ChatStore(Path(tmp.name) / "chat.sqlite3")
        store.migrate()
        self.addCleanup(store.close)
        greeting = "Dạ, em là trợ lý ảo của shop. Mình cần em giúp gì ạ?"
        answer = "Dạ máy chạy êm lắm ạ."
        runtime = AgentRuntime(ScriptedClient(greeting, answer, answer), turn_timeout=30)
        voice = VoiceService(ChatService(store, runtime), load_voice_config(), audio_ready=False)
        call = await voice.start_call(call_date="2026-10-20")
        await voice.idle(call.call_id)
        await voice.utterance(call.call_id, "máy này chạy có ồn không")
        await voice.idle(call.call_id)
        await voice.hangup(call.call_id)
        said = [e["text"] for e in call.bus.history()
                if e["type"] == "agent.sentence" and e["kind"] == "content"]
        self.assertEqual(said, ["Dạ, em là trợ lý ảo của shop.", "Mình cần em giúp gì ạ?", answer])
        self.assertIn("brief.ready", [e["type"] for e in call.bus.history()])
        self.assertEqual([m["sender_type"] for m in store.list_messages(call.conversation_id)],
                         ["system", "agent", "customer", "agent"])


class CatalogNameTests(unittest.TestCase):
    def test_a_known_sku_has_its_name(self):
        self.assertEqual(catalog_product_name("SKU-AP-X"), "Máy lọc không khí AirPure X")
        self.assertIsNone(catalog_product_name("SKU-NOPE"))


if __name__ == "__main__":
    unittest.main()
