"""The bot's "dạ": when it is offered, how it is chosen, and that it stays out of the conversation."""
import asyncio
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.voice.backchannel import BackchannelPolicy
from ecommerce_callcenter_agent.voice.config import load_voice_config
from ecommerce_callcenter_agent.voice.pipeline import AudioEngine, BotVoiceTrack
from ecommerce_callcenter_agent.voice.service import VoiceService
from ecommerce_callcenter_agent.voice.turn import Cue, Commit
from tests.voice.test_pipeline import (
    Browser, FakeStt, FakeTts, FakeVad, RealtimeTestCase, Runtime, kinds, until,
)
from tests.voice.test_turn_manager import manager, play, tone, kinds as of_kind

WORDS = (5.0, ["cho", "chị", "hỏi", "về", "cái", "máy", "lọc", "không", "khí", "loại"] * 8)


class PolicyTests(unittest.TestCase):
    def test_at_most_one_every_gap(self):
        policy = BackchannelPolicy(min_gap_ms=5000)
        self.assertIsNotNone(policy.choose(0))
        self.assertIsNone(policy.choose(3000))
        self.assertIsNotNone(policy.choose(5000))

    def test_never_the_same_word_twice_in_a_row(self):
        policy = BackchannelPolicy(min_gap_ms=0)
        said = [policy.choose(i * 10) for i in range(6)]
        self.assertTrue(all(a != b for a, b in zip(said, said[1:])), said)

    def test_a_single_word_list_still_works(self):
        policy = BackchannelPolicy(min_gap_ms=0, words=("Dạ",))
        self.assertEqual([policy.choose(0), policy.choose(1)], ["Dạ", "Dạ"])


class CueTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_pause_in_a_long_utterance_with_smart_turn_low_offers_a_cue(self):
        tm, _ = manager(WORDS, probability=0.1)
        events = await play(tm, tone(7.0), tone(0.3, loud=False))
        cues = of_kind(events, Cue)
        self.assertEqual(len(cues), 1)
        self.assertGreaterEqual(cues[0].speech_ms, 6000)
        self.assertLess(cues[0].smart_turn, 0.5)

    async def test_a_short_utterance_gets_no_cue(self):
        tm, _ = manager(WORDS, probability=0.1)
        events = await play(tm, tone(3.0), tone(0.3, loud=False))
        self.assertEqual(of_kind(events, Cue), [])

    async def test_no_cue_when_smart_turn_says_the_turn_is_over(self):
        tm, _ = manager(WORDS, probability=0.95)
        events = await play(tm, tone(7.0), tone(0.3, loud=False))
        self.assertEqual(of_kind(events, Cue), [])

    async def test_one_cue_per_pause_and_none_in_a_long_silence(self):
        tm, _ = manager(WORDS, probability=0.1)
        events = await play(tm, tone(7.0), tone(0.3, loud=False), tone(1.0), tone(0.3, loud=False))
        self.assertEqual(len(of_kind(events, Cue)), 2, "one for each pause")
        tm, _ = manager(WORDS, probability=0.1)
        events = await play(tm, tone(7.0), tone(1.5, loud=False))
        self.assertEqual(len(of_kind(events, Cue)), 1)
        self.assertEqual(len(of_kind(events, Commit)), 1)


class OverlayTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_overlay_is_heard_but_not_counted_as_the_bot_speaking(self):
        track = BotVoiceTrack()
        pcm = (6000 * np.sin(2 * np.pi * 300 * np.arange(960) / 48000)).astype("<i2").tobytes()
        track.push_overlay(pcm, 0.5)
        frame = await track.recv()
        samples = frame.to_ndarray().astype(np.float32)
        self.assertGreater(np.abs(samples).max(), 2000)
        self.assertLess(np.abs(samples).max(), 3500, "quieter than the clip itself")
        self.assertEqual(track.played_ms, 0)
        self.assertTrue(track._empty.is_set(), "does not hold up the end of a bot turn")

    async def test_the_overlay_mixes_with_speech(self):
        track = BotVoiceTrack()
        speech = (4000 * np.ones(960)).astype("<i2").tobytes()
        track.push(speech)
        track.push_overlay((2000 * np.ones(960)).astype("<i2").tobytes(), 0.5)
        samples = (await track.recv()).to_ndarray()
        self.assertTrue(np.all(samples == 5000))
        self.assertEqual(track.played_ms, 20)


class SmartTurnLow:
    async def __call__(self, audio):
        return 0.1


class PipelineBackchannelTests(RealtimeTestCase):
    async def test_a_dạ_is_said_over_a_long_utterance_and_stays_out_of_the_conversation(self):
        with tempfile.TemporaryDirectory() as temp:
            store = ChatStore(Path(temp) / "chat.sqlite3")
            store.migrate()
            runtime = Runtime()
            chat = ChatService(store, runtime)
            engine = AudioEngine(stt=FakeStt(), tts=FakeTts(), smart_turn=SmartTurnLow(), vad_factory=FakeVad)
            voice = VoiceService(chat, load_voice_config(), engine=engine)
            browser = Browser()
            try:
                call = await voice.start_call(call_date="2026-10-20")
                await browser.call(voice, call.call_id)
                await until(lambda: call.state == "listening")
                before = len([e for e in call.bus.history() if e["type"] == "agent.sentence"])
                browser.mic.say(7000)
                await asyncio.sleep(7.0)
                self.assertTrue(await until(lambda: any(
                    e["type"] == "backchannel" and e.get("by") == "bot" for e in call.bus.history()), timeout=8.0),
                    kinds(call))
                events = call.bus.history()
                said = [e for e in events if e["type"] == "backchannel" and e["by"] == "bot"]
                self.assertIn(said[0]["text"], ("Dạ", "Vâng"))
                after = len([e for e in events if e["type"] == "agent.sentence"])
                self.assertEqual(after, before, "a backchannel is not an agent sentence")
                self.assertFalse(any(e.get("text") in ("Dạ", "Vâng") for e in events
                                     if e["type"] in ("transcript.final", "transcript.partial")))
            finally:
                await browser.close()
                await voice.aclose()
                store.close()


if __name__ == "__main__":
    unittest.main()
