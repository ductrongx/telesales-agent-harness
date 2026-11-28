"""Staff on the microphone, over real WebRTC: both directions, and what they say lands in the transcript."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from aiortc import RTCSessionDescription

from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.voice.quiet import quiet_config
from ecommerce_callcenter_agent.voice.copilot import Copilot
from ecommerce_callcenter_agent.voice.pipeline import AudioEngine
from ecommerce_callcenter_agent.voice.service import VoiceService
from tests.voice.test_pipeline import Browser, FakeStt, FakeTts, FakeVad, RealtimeTestCase, Runtime, until
from tests.voice.test_staff import quote


class StaffBrowser(Browser):
    async def join(self, voice, call_id: str, staff_id: str) -> None:
        await self.pc.setLocalDescription(await self.pc.createOffer())
        answer = await voice.staff_offer(call_id, staff_id, self.pc.localDescription.sdp, "offer")
        self.pc_id = answer["pc_id"]
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))
        if not await until(lambda: self.pc.connectionState == "connected"):
            raise AssertionError(f"Staff WebRTC did not connect: {self.pc.connectionState}")


class StaffAudioTests(RealtimeTestCase):
    async def test_staff_and_customer_hear_each_other_and_staff_words_are_recorded(self):
        # This is a same-host media test. VPN and virtual adapter routes are outside its scope.
        with patch("aioice.ice.get_host_addresses", return_value=["127.0.0.1"]), tempfile.TemporaryDirectory() as temp:
            store = ChatStore(Path(temp) / "chat.sqlite3")
            store.migrate()
            chat = ChatService(store, Runtime())
            stt = FakeStt()
            engine = AudioEngine(stt=stt, tts=FakeTts(), smart_turn=None, vad_factory=FakeVad)
            voice = VoiceService(chat, quiet_config(), engine=engine, copilot=Copilot(quote))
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
                    await voice.staff_offer(call.call_id, "staff-1", "v=0", "offer")
                self.assertEqual(getattr(early.exception, "code", None), "not_staff_active")
                await voice.takeover(call.call_id, "staff-1")
                await staff.join(voice, call.call_id, "staff-1")

                stt.text = "tui muốn tìm hiểu airpure x"
                customer.mic.say(1200)
                self.assertTrue(await until(lambda: any(
                    e["type"] == "transcript.final" and e["speaker"] == "customer" and e["text"] == stt.text
                    for e in call.bus.history())), "customer context was not transcribed")
                before = customer.loud_ms
                stt.text = "giá ba triệu năm trăm nghìn đồng ạ"
                staff.mic.say(1200)
                self.assertTrue(await until(lambda: customer.loud_ms - before >= 600), "customer did not hear staff")
                self.assertTrue(await until(lambda: any(
                    e["type"] == "transcript.final" and e["speaker"] == "staff" and e["text"] == stt.text
                    for e in call.bus.history())), "staff words are not in the transcript")
                self.assertTrue(await until(lambda: any(
                    e["type"] == "guard.alert" and e.get("source") == "voice"
                    and e.get("speaker") == "staff" and "4.890.000" in e.get("expected", "")
                    for e in call.bus.history())), "spoken wrong price did not raise a copilot warning")
                self.assertTrue(any(
                    e["type"] == "copilot.suggestion" and "đính chính" in e["text"].casefold()
                    for e in call.bus.history()), "no correction for the spoken claim")

                stt.text = "mẫu chưa rõ giá ba triệu đồng"
                staff.mic.say(1200)
                self.assertTrue(await until(lambda: any(
                    e["type"] == "guard.alert" and e.get("source") == "voice"
                    and e.get("status") == "needs_product" and not e.get("expected")
                    for e in call.bus.history())), "unknown product needed a clarification")

                heard = staff.loud_ms
                stt.text = "giá máy này bao nhiêu tiền vậy em"
                customer.mic.say(1200)
                self.assertTrue(await until(lambda: staff.loud_ms - heard >= 600), "staff did not hear the customer")
                self.assertTrue(await until(lambda: any(
                    e["type"] == "copilot.suggestion" and "4.890.000" in e["text"] and "-t" in e["turn_id"]
                    for e in call.bus.history())), "no grounded suggestion for a spoken customer question")

                await voice.stop_staff_audio(call.call_id, "staff-1", staff.pc_id)
                await staff.close()
                replacement = StaffBrowser()
                try:
                    await replacement.join(voice, call.call_id, "staff-1")
                    await voice.stop_staff_audio(call.call_id, "staff-1", staff.pc_id)
                    before = customer.loud_ms
                    replacement.mic.say(1200)
                    self.assertTrue(await until(lambda: customer.loud_ms - before >= 600),
                                    "customer did not hear staff after reopening the microphone")
                finally:
                    await replacement.close()
            finally:
                await staff.close()
                await customer.close()
                await voice.aclose()
                store.close()
