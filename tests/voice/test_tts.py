"""TTS wrapper and playout buffer with a fake ZeroTTS."""
import asyncio
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from ecommerce_callcenter_agent.voice.config import TtsConfig
from ecommerce_callcenter_agent.voice.tts import (
    AudioChunk, PlayoutBuffer, ZeroTTSProvider, speak_with_lead, to_pcm16,
)

RATE = 48000
CONFIG = TtsConfig(provider="zerotts", repo_id="x", model_dir=Path("m"), voices_dir=Path("v"),
                   voices={"bot": "bot-voice", "staff": "staff-voice"})


def chunk(ms, offset=0):
    return AudioChunk(pcm=bytes(int(RATE * ms / 1000) * 2), sample_rate=RATE, offset_ms=offset)


class FakeZeroTTS:
    sample_rate = RATE

    def __init__(self, frames=4, frame_samples=3840, fail_at=None, delay=0.0):
        self.frames, self.frame_samples, self.fail_at, self.delay = frames, frame_samples, fail_at, delay
        self.generated = 0
        self.voices_used = []
        self.release = threading.Event()
        self.release.set()

    def load_voice(self, name):
        return f"voice:{name}"

    def synthesize_stream(self, text, voice=None, first_chunk_frames=1, max_chunk_frames=16):
        self.voices_used.append(voice)
        self.schedule = (first_chunk_frames, max_chunk_frames)
        for index in range(self.frames):
            self.release.wait(5)
            if self.fail_at == index:
                raise RuntimeError("onnx failed")
            time.sleep(self.delay)
            self.generated += 1
            yield np.full((1, self.frame_samples), 0.5, dtype=np.float32)


class PcmTests(unittest.TestCase):
    def test_float_audio_becomes_clipped_16_bit(self):
        pcm = np.frombuffer(to_pcm16(np.array([[0.0, 0.5, 1.0, 2.0, -2.0]], dtype=np.float32)), dtype="<i2")
        self.assertEqual(list(pcm), [0, 16383, 32767, 32767, -32767])

    def test_a_chunk_knows_its_length(self):
        self.assertAlmostEqual(chunk(80).duration_ms, 80.0)


class PlayoutBufferTests(unittest.TestCase):
    def test_nothing_plays_until_the_lead_is_built(self):
        buffer = PlayoutBuffer(300)
        self.assertEqual(buffer.feed(chunk(80)), [])
        self.assertEqual(buffer.feed(chunk(160, 80)), [])
        released = buffer.feed(chunk(160, 240))
        self.assertEqual(len(released), 3, "the held chunks go out together, in order")
        self.assertEqual([c.offset_ms for c in released], [0, 80, 240])

    def test_after_the_lead_every_chunk_goes_straight_through(self):
        buffer = PlayoutBuffer(100)
        buffer.feed(chunk(160))
        self.assertEqual(len(buffer.feed(chunk(80, 160))), 1)

    def test_a_short_sentence_is_released_when_it_ends(self):
        buffer = PlayoutBuffer(500)
        self.assertEqual(buffer.feed(chunk(80)), [])
        self.assertEqual(len(buffer.finish()), 1)
        self.assertEqual(buffer.finish(), [])

    def test_no_lead_means_no_waiting(self):
        self.assertEqual(len(PlayoutBuffer(0).feed(chunk(80))), 1)


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def provider(self, **kwargs):
        model = FakeZeroTTS(**kwargs)
        provider = ZeroTTSProvider(CONFIG, model=model)
        await provider.load()
        return provider, model

    async def test_a_sentence_comes_back_as_chunks_with_offsets(self):
        provider, model = await self.provider(frames=3)
        chunks = [c async for c in provider.speak("Dạ em chào chị ạ.")]
        self.assertEqual(len(chunks), 3)
        self.assertEqual([c.offset_ms for c in chunks], [0, 80, 160])
        self.assertTrue(all(c.sample_rate == RATE for c in chunks))
        self.assertEqual(model.voices_used, ["voice:bot-voice"])
        configured = provider.config
        self.assertEqual(model.schedule, (configured.first_chunk_frames, configured.max_chunk_frames))

    async def test_a_role_picks_its_voice(self):
        provider, model = await self.provider(frames=1)
        [c async for c in provider.speak("Dạ vâng.", role="staff")]
        self.assertEqual(model.voices_used, ["voice:staff-voice"])
        with self.assertRaises(KeyError):
            [c async for c in provider.speak("x", role="nobody")]

    async def test_cancelling_stops_the_synthesis(self):
        provider, model = await self.provider(frames=50, delay=0.02)
        cancel = asyncio.Event()
        got = []
        async for item in provider.speak("Một câu rất dài.", cancel=cancel):
            got.append(item)
            if len(got) == 2:
                cancel.set()
        await asyncio.sleep(0.1)
        self.assertLess(len(got), 6)
        self.assertLess(model.generated, 50, "the worker thread stops, it does not finish the sentence")

    async def test_a_synthesis_error_reaches_the_consumer(self):
        provider, _ = await self.provider(frames=3, fail_at=1)
        with self.assertRaises(RuntimeError):
            [c async for c in provider.speak("Dạ.")]

    async def test_cancelling_the_consumer_cleans_up_its_waiters(self):
        provider, model = await self.provider()
        model.release.clear()
        before = asyncio.all_tasks()
        consumer = asyncio.create_task(anext(provider.speak("Dạ.", cancel=asyncio.Event())))
        try:
            await asyncio.sleep(0.01)
            consumer.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await consumer
            self.assertFalse(asyncio.all_tasks() - before)
        finally:
            model.release.set()

    async def test_speak_with_lead_delays_the_start_not_the_content(self):
        provider, _ = await self.provider(frames=4)
        chunks = [c async for c in speak_with_lead(provider, "Dạ em chào chị.", lead_ms=200)]
        self.assertEqual(len(chunks), 4)
        self.assertEqual([c.offset_ms for c in chunks], [0, 80, 160, 240])

    async def test_max_concurrent_serializes_parallel_syntheses(self):
        active = 0
        peak = 0
        lock = threading.Lock()

        class TrackingFake(FakeZeroTTS):
            def synthesize_stream(self, text, voice=None, first_chunk_frames=1, max_chunk_frames=16):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                try:
                    yield from super().synthesize_stream(text, voice=voice,
                                                         first_chunk_frames=first_chunk_frames,
                                                         max_chunk_frames=max_chunk_frames)
                finally:
                    with lock:
                        active -= 1

        cfg = TtsConfig(provider="zerotts", repo_id="x", model_dir=Path("m"), voices_dir=Path("v"),
                        voices={"bot": "bot-voice"}, max_concurrent=1)
        provider = ZeroTTSProvider(cfg, model=TrackingFake(frames=3, delay=0.02))
        await provider.load()

        async def collect(text):
            return [c async for c in provider.speak(text)]

        a, b = await asyncio.gather(collect("Câu một."), collect("Câu hai."))
        self.assertEqual(len(a), 3)
        self.assertEqual(len(b), 3)
        self.assertEqual(peak, 1)

    async def test_priority_zero_jumps_ahead_of_queued_lower_priority_jobs(self):
        order = []

        class OrderedFake(FakeZeroTTS):
            def synthesize_stream(self, text, voice=None, first_chunk_frames=1, max_chunk_frames=16):
                order.append(text)
                yield from super().synthesize_stream(text, voice=voice,
                                                     first_chunk_frames=first_chunk_frames,
                                                     max_chunk_frames=max_chunk_frames)

        model = OrderedFake(frames=1, delay=0.0)
        model.release.clear()
        cfg = TtsConfig(provider="zerotts", repo_id="x", model_dir=Path("m"), voices_dir=Path("v"),
                        voices={"bot": "bot-voice"}, max_concurrent=1)
        provider = ZeroTTSProvider(cfg, model=model)
        await provider.load()
        order.clear()

        async def collect(text, priority):
            return [c async for c in provider.speak(text, priority=priority)]

        t_hold = asyncio.create_task(collect("running", priority=1))
        await asyncio.sleep(0.03)
        t_bg = asyncio.create_task(collect("background", priority=2))
        t_look = asyncio.create_task(collect("lookahead", priority=1))
        t_urgent = asyncio.create_task(collect("first_content", priority=0))
        await asyncio.sleep(0.03)
        model.release.set()
        await asyncio.gather(t_hold, t_bg, t_look, t_urgent)
        self.assertEqual(order, ["running", "first_content", "lookahead", "background"])


if __name__ == "__main__":
    unittest.main()
