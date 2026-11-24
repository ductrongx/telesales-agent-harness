"""Staff on the microphone, over real WebRTC: both directions, and what they say lands in the transcript."""
import tempfile
from pathlib import Path

from aiortc import RTCSessionDescription

from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.voice.config import load_voice_config
from ecommerce_callcenter_agent.voice.copilot import Copilot
from ecommerce_callcenter_agent.voice.pipeline import AudioEngine
from ecommerce_callcenter_agent.voice.service import VoiceService
from tests.voice.test_pipeline import Browser, FakeStt, FakeTts, FakeVad, RealtimeTestCase, Runtime, until
from tests.voice.test_staff import quote


class StaffBrowser(Browser):
    async def join(self, voice, call_id: str, staff_id: str) -> None:
        await self.pc.setLocalDescription(await self.pc.createOffer())
        answer = await voice.staff_offer(call_id, staff_id, self.pc.localDescription.sdp, "offer")
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))


class StaffAudioTests(RealtimeTestCase):
    async def test_staff_and_customer_hear_each_other_and_staff_words_are_recorded(self):
        with tempfile.TemporaryDirectory() as temp:
            store = ChatStore(Path(temp) / "chat.sqlite3")
            store.migrate()
            chat = ChatService(store, Runtime())
            stt = FakeStt()
            engine = AudioEngine(stt=stt, tts=FakeTts(), smart_turn=None, vad_factory=FakeVad)
            voice = VoiceService(chat, load_voice_config(), engine=engine, copilot=Copilot(quote))
            customer, staff = Browser(), StaffBrowser()
            try:
                call = await voice.start_call(call_date="2026-10-20")
                await customer.call(voice, call.call_id)
                await until(lambda: call.state == "listening")
                handoff = store.start_handoff(call.conversation_id, turn_id="t-h", call_id="state",
                                              brief={"summary": "x"}, provider="agent-state")
                store.settle_handoff(handoff["id"], status="queued", external_ticket_id="T-1")
                await voice.utterance(call.call_id, "cho chị gặp người")
                self.assertTrue(await until(lambda: call.state == "handoff_pending"), call.state)

                with self.assertRaises(Exception) as early:
                    await staff.join(voice, call.call_id, "staff-1")
                self.assertEqual(getattr(early.exception, "code", None), "not_staff_active")
                await voice.takeover(call.call_id, "staff-1")
                await staff.join(voice, call.call_id, "staff-1")

                before = customer.loud_ms
                stt.text = "dạ em nghe đây ạ"
                staff.mic.say(1200)
                self.assertTrue(await until(lambda: customer.loud_ms - before >= 600), "customer did not hear staff")
                self.assertTrue(await until(lambda: any(
                    e["type"] == "transcript.final" and e["speaker"] == "staff" and e["text"] == "dạ em nghe đây ạ"
                    for e in call.bus.history())), "staff words are not in the transcript")

                heard = staff.loud_ms
                customer.mic.say(1200)
                self.assertTrue(await until(lambda: staff.loud_ms - heard >= 600), "staff did not hear the customer")
            finally:
                await staff.close()
                await customer.close()
                await voice.aclose()
                store.close()
