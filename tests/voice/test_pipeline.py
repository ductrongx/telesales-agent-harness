"""A call over real WebRTC: an aiortc client in the test is the browser, the server side is the real
CallPipeline + VoiceService + HarnessBridge. STT/TTS/VAD are fakes (speech = loud tone), so the test
checks the plumbing: audio in → turn → agent → audio out, barge-in, hangup, and that chat is not slowed."""
import asyncio
import random
import statistics
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import AudioStreamTrack, MediaStreamError
from av import AudioFrame

from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from tests.voice.quiet import quiet_config
from ecommerce_callcenter_agent.voice.loopback import CallScript, run_call
from ecommerce_callcenter_agent.voice.pipeline import AudioEngine
from ecommerce_callcenter_agent.voice.service import VoiceService
from ecommerce_callcenter_agent.voice.stt import SttResult
from ecommerce_callcenter_agent.voice.tts import AudioChunk

RATE = 48000
FRAME = RATE // 50


def tone(ms: int, amplitude: int = 9000, rate: int = RATE) -> bytes:
    t = np.arange(rate * ms // 1000) / rate
    return (amplitude * np.sin(2 * np.pi * 220 * t)).astype("<i2").tobytes()


class Mic(AudioStreamTrack):
    """The browser's microphone: silence, plus whatever the test makes the customer say."""

    def __init__(self):
        super().__init__()
        self._speech = bytearray()
        self._pts = 0
        self._start = None

    def say(self, ms: int) -> None:
        self._speech += tone(ms)

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        if self._start is None:
            self._start = time.monotonic()
        else:
            wait = self._start + self._pts / RATE - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
        data = bytes(self._speech[:FRAME * 2])
        del self._speech[:FRAME * 2]
        samples = np.zeros(FRAME, np.int16)
        samples[:len(data) // 2] = np.frombuffer(data, dtype="<i2")
        frame = AudioFrame.from_ndarray(samples[None, :], format="s16", layout="mono")
        frame.sample_rate = RATE
        frame.pts = self._pts
        frame.time_base = __import__("fractions").Fraction(1, RATE)
        self._pts += FRAME
        return frame


class Browser:
    """An RTCPeerConnection that sends ``mic`` and measures the audio it receives."""

    def __init__(self):
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))     # the default STUN server costs ~5 s offline
        self.mic = Mic()
        self.loud_ms = 0
        self._reader: asyncio.Task | None = None
        self.pc.addTrack(self.mic)
        self.pc.createDataChannel("voice")

        @self.pc.on("track")
        def on_track(track):
            self._reader = asyncio.ensure_future(self._listen(track))

    async def _listen(self, track):
        try:
            while True:
                frame = await track.recv()
                samples = frame.to_ndarray().astype(np.float32)
                if np.sqrt(np.mean(samples ** 2)) > 800:
                    self.loud_ms += 20
        except MediaStreamError:
            return

    async def call(self, voice, call_id: str) -> None:
        await self.pc.setLocalDescription(await self.pc.createOffer())
        answer = await voice.accept_offer(call_id, self.pc.localDescription.sdp, "offer")
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))

    async def close(self):
        if self._reader:
            self._reader.cancel()
        await self.pc.close()


class FakeVad:
    """Speech = anything loud."""

    def confidence(self, window):
        return 0.9 if np.sqrt(np.mean(np.asarray(window, np.float32) ** 2)) > 1500 else 0.0

    def reset(self):
        pass


class FakeStt:
    active_provider = "cuda:int8_float16"

    def __init__(self):
        self.text = "cho chị hỏi giá"
        self.calls = []

    async def transcribe(self, audio, *, call_id, final=False, generation=0):
        self.calls.append((call_id, final, len(audio)))
        await asyncio.sleep(0.01)
        return SttResult(text=self.text, decode_ms=10)

    def close(self):
        pass


class FakeTts:
    """100 ms tone chunks; 'dài' sentences are 2 s long, the rest 300 ms."""

    async def speak(self, text, *, role="bot", cancel=None):
        chunks = 20 if "dài" in text else 3
        for i in range(chunks):
            if cancel is not None and cancel.is_set():
                return
            await asyncio.sleep(0.02)
            yield AudioChunk(pcm=tone(100, 6000), sample_rate=RATE, offset_ms=i * 100)


class Runtime:
    def __init__(self):
        self.answer = "Dạ giá máy này là bốn triệu tám ạ."

    async def session_state(self, _session_id):
        return None

    async def set_owner(self, _session_id, _owner):
        return None

    async def _play(self, text):
        yield {"type": "sentence", "text": text}
        yield {"type": "final", "response": SimpleNamespace(status="completed", reply=text, error=None)}

    def open_call_stream(self, request):
        return self._play("Dạ em chào chị ạ.")

    def run_stream(self, request):
        return self._play(self.answer)


async def until(check, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        await asyncio.sleep(0.02)
    return False


def kinds(call):
    return [e["type"] for e in call.bus.history()]


class RealtimeTestCase(unittest.IsolatedAsyncioTestCase):
    def _setupAsyncioRunner(self):
        # asyncio debug mode (the default here) makes 50 frames/s each way several times slower than real time
        self._asyncioRunner = asyncio.Runner(debug=False)


class PipelineTests(RealtimeTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        self.store.migrate()
        self.runtime = Runtime()
        self.chat = ChatService(self.store, self.runtime)
        self.stt = FakeStt()
        engine = AudioEngine(stt=self.stt, tts=FakeTts(), smart_turn=None, vad_factory=FakeVad)
        self.voice = VoiceService(self.chat, quiet_config(), engine=engine)
        self.browsers = []

    async def asyncTearDown(self):
        for browser in self.browsers:
            await browser.close()
        await self.voice.aclose()
        self.store.close()
        self.temp.cleanup()

    async def dial(self):
        call = await self.voice.start_call(call_date="2026-10-20")
        browser = Browser()
        self.browsers.append(browser)
        await browser.call(self.voice, call.call_id)
        return call, browser

    async def test_the_agent_greets_once_the_audio_connects(self):
        call = await self.voice.start_call(call_date="2026-10-20")
        await asyncio.sleep(0.3)
        self.assertNotIn("agent.sentence", kinds(call), "no greeting before the caller can hear it")
        browser = Browser()
        self.browsers.append(browser)
        await browser.call(self.voice, call.call_id)
        self.assertTrue(await until(lambda: "agent.audio" in kinds(call)))
        self.assertTrue(await until(lambda: browser.loud_ms >= 200), f"heard {browser.loud_ms} ms")

    async def test_a_spoken_turn_is_answered_in_speech(self):
        call, browser = await self.dial()
        await until(lambda: call.state == "listening")
        browser.mic.say(1200)
        self.assertTrue(await until(lambda: any(
            e["type"] == "latency.turn" and e["turn_id"].endswith("-t1") for e in call.bus.history())), kinds(call))
        events = call.bus.history()
        final = next(e for e in events if e["type"] == "transcript.final")
        self.assertEqual((final["speaker"], final["text"]), ("customer", "cho chị hỏi giá"))
        order = [e["type"] for e in events]
        position = order.index("transcript.final")
        for later in ("turn.commit", "agent.sentence", "agent.audio"):
            self.assertIn(later, order[position + 1:], f"{later} must follow the customer's words")
            position = order.index(later, position + 1)
        latency = next(e for e in events if e["type"] == "latency.turn" and e["turn_id"].endswith("-t1"))
        self.assertEqual(sum(final for _, final, _ in self.stt.calls), 1)
        self.assertIsNotNone(latency["ttfa_ms"])
        self.assertLess(latency["ttfa_ms"], 2500)
        self.assertGreater(browser.loud_ms, 400)               # the greeting and the answer
        partials = [e for e in events if e["type"] == "transcript.partial"]
        self.assertTrue(partials, "partial transcripts reach the staff screen while the customer talks")

    async def test_loopback_records_both_audio_tracks_and_timing(self):
        out = Path(self.temp.name)
        script = CallScript("capture", "1", "2026-10-20", None, ["cho chị hỏi giá"])
        rows = await run_call(self.voice, script, [(np.frombuffer(tone(900), dtype="<i2"), "clean")],
                              rng=random.Random(0), concurrent=1, reply_timeout=8,
                              events_dir=out / "events", capture_dir=out / "audio")
        [row] = rows
        self.assertIsNone(row.error)
        wav_path = out / "audio" / f"{row.call_id}.wav"
        with wave.open(str(wav_path), "rb") as wav:
            self.assertEqual((wav.getnchannels(), wav.getframerate()), (2, RATE))
            samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").reshape(-1, 2)
        self.assertTrue(np.any(samples[:, 0]))
        self.assertTrue(np.any(samples[:, 1]))
        self.assertGreater(row.capture_speech_end_ms, 0)
        self.assertGreater(row.client_ttfa_ms, 0)
        self.assertTrue(wav_path.with_suffix(".json").is_file())

    async def test_an_explicit_addition_during_thinking_is_queued(self):
        original = self.runtime.run_stream
        release_reply = asyncio.Event()

        async def delayed(request):
            await release_reply.wait()
            async for event in original(request):
                yield event

        self.runtime.run_stream = delayed
        call, browser = await self.dial()
        self.assertTrue(await until(lambda: call.state == "listening"))
        browser.mic.say(850)
        self.assertTrue(await until(lambda: call.state == "thinking"))
        self.stt.text = "Cho chị hỏi thêm phí giao"
        browser.mic.say(650)
        try:
            self.assertTrue(await until(lambda: "turn.queued" in kinds(call)))
            self.assertNotIn("barge_in", kinds(call))
        finally:
            release_reply.set()
        self.assertTrue(await until(lambda: sum(e["type"] == "transcript.final" for e in call.bus.history()) == 2))

    async def test_cutting_in_stops_the_bot(self):
        self.runtime.answer = "Dạ đây là một câu trả lời rất dài dài dài ạ."
        call, browser = await self.dial()
        await until(lambda: call.state == "listening")
        browser.mic.say(900)
        self.assertTrue(await until(lambda: call.state == "speaking"), call.state)
        self.stt.text = "khoan đã chị hỏi cái khác"
        browser.mic.say(1500)
        self.assertTrue(await until(lambda: "barge_in" in kinds(call)), kinds(call))
        barge = next(e for e in call.bus.history() if e["type"] == "barge_in")
        self.assertEqual(barge["class"], "interrupt")
        self.assertTrue(barge["unheard"])
        played = self.voice._pipelines[call.call_id].track.played_ms
        self.assertLess(played, 2500, "the 2 s sentence was cut, not played to the end")
        self.assertTrue(await until(
            lambda: sum(1 for e in call.bus.history() if e["type"] == "transcript.final") >= 2))

    async def test_saying_dạ_over_the_bot_does_not_cut_it(self):
        self.runtime.answer = "Dạ đây là một câu trả lời rất dài dài dài ạ."
        call, browser = await self.dial()
        await until(lambda: call.state == "listening")
        browser.mic.say(900)
        self.assertTrue(await until(lambda: call.state == "speaking"))
        self.stt.text = "dạ"
        browser.mic.say(500)
        self.assertTrue(await until(lambda: "backchannel" in kinds(call)), kinds(call))
        self.assertNotIn("barge_in", kinds(call))

    async def test_what_the_server_heard_can_be_saved_for_debugging(self):
        import dataclasses
        import json

        folder = Path(self.temp.name) / "capture"
        config = self.voice.config
        self.voice.config = dataclasses.replace(config, calls=dataclasses.replace(config.calls, capture_dir=str(folder)))
        call, browser = await self.dial()
        await until(lambda: call.state == "listening")
        browser.mic.say(1200)
        self.assertTrue(await until(lambda: any(folder.glob("*.wav")) if folder.exists() else False))
        wav = next(folder.glob("*.wav"))
        info = json.loads(wav.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(info["text"], "cho chị hỏi giá")
        self.assertGreater(info["duration_s"], 1.0)
        self.assertGreater(info["peak"], 0.1)

    async def test_nothing_is_saved_unless_a_folder_is_set(self):
        call, browser = await self.dial()
        await until(lambda: call.state == "listening")
        browser.mic.say(900)
        self.assertTrue(await until(lambda: any(e["type"] == "transcript.final" for e in call.bus.history())))
        self.assertEqual(self.voice.config.calls.capture_dir, "")

    async def test_closing_the_browser_ends_the_call(self):
        call, browser = await self.dial()
        await until(lambda: call.state == "listening")
        await browser.close()
        self.assertTrue(await until(lambda: not call.active, timeout=15.0), call.state)

    async def test_an_offer_waits_while_the_stock_voice_lines_are_still_being_made(self):
        """The CPU is too busy then for a WebRTC handshake to be sure to complete (seen: 1 call in 40)."""
        class Warming(FakeTts):
            warmed = asyncio.Event()

        warming = Warming()
        self.voice._engine = AudioEngine(stt=self.stt, tts=warming, smart_turn=None, vad_factory=FakeVad)
        call = await self.voice.start_call(call_date="2026-10-20")
        browser = Browser()
        self.browsers.append(browser)
        connecting = asyncio.ensure_future(browser.call(self.voice, call.call_id))
        await asyncio.sleep(0.6)
        self.assertFalse(connecting.done(), "the offer was answered while the voice lines were still being made")
        warming.warmed.set()
        await asyncio.wait_for(connecting, 15)
        self.assertTrue(await until(lambda: "agent.audio" in kinds(call)))

    async def test_a_second_offer_is_refused(self):
        call, _browser = await self.dial()
        with self.assertRaises(Exception) as caught:
            await self.voice.accept_offer(call.call_id, "v=0", "offer")
        self.assertEqual(getattr(caught.exception, "code", None), "audio_connected")


class ChatNotSlowedTests(RealtimeTestCase):
    """Two calls decoding audio (real Silero + RNNoise on the event loop) must not slow a chat message."""

    async def test_send_message_latency_with_two_calls_running(self):
        from ecommerce_callcenter_agent.voice.denoise import Denoiser
        from ecommerce_callcenter_agent.voice.turn import SileroActivity

        with tempfile.TemporaryDirectory() as temp:
            store = ChatStore(Path(temp) / "chat.sqlite3")
            store.migrate()
            chat = ChatService(store, Runtime())
            engine = AudioEngine(stt=FakeStt(), tts=FakeTts(), smart_turn=None,
                                 vad_factory=SileroActivity, denoiser_factory=Denoiser)
            voice = VoiceService(chat, quiet_config(), engine=engine)
            conversation = (await chat.create_conversation(
                channel="web", call_date="2026-10-20", identifiers={}))["conversation"]

            async def one_message(index: int) -> float:
                started = time.perf_counter()
                await chat.send_message(conversation["id"], client_message_id=f"m{index}",
                                        content="giá bao nhiêu")
                return (time.perf_counter() - started) * 1000

            async def sample(count: int, first: int) -> list[float]:
                out = []
                for i in range(count):
                    out.append(await one_message(first + i))
                    await asyncio.sleep(0.05)
                return out

            baseline = await sample(8, 0)
            browsers = []
            try:
                for _ in range(2):
                    call = await voice.start_call(call_date="2026-10-20")
                    browser = Browser()
                    browsers.append(browser)
                    await browser.call(voice, call.call_id)
                    browser.mic.say(8000)
                await asyncio.sleep(1.5)                       # both pipelines are decoding by now
                loaded = await sample(8, 100)
            finally:
                for browser in browsers:
                    await browser.close()
                await voice.aclose()
                store.close()
        slack = 80
        self.assertLess(statistics.median(loaded), statistics.median(baseline) + slack,
                        f"baseline {baseline} loaded {loaded}")
        self.assertLess(max(loaded), max(baseline) + 250, f"baseline {baseline} loaded {loaded}")


if __name__ == "__main__":
    unittest.main()
