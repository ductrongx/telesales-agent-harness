"""Acoustic end-of-turn handling on synthetic audio: speech – pause – speech, with stand-in models."""
import asyncio
import unittest
from types import SimpleNamespace

import numpy as np

from ecommerce_callcenter_agent.voice.config import SttConfig, TurnConfig
from ecommerce_callcenter_agent.voice.denoise import FRAME, Denoiser, denoise_16k
from ecommerce_callcenter_agent.voice.stt import SttResult
from ecommerce_callcenter_agent.voice.turn import (
    RATE, Commit, Dropped, Partial, SpeechStart, TurnManager,
)

TURN = TurnConfig(vad_min_silence_ms=200, commit_confident_ms=200, commit_max_ms=1300, smart_turn_threshold=0.5)
STT = SttConfig(source_repo="x", model_dir="x", partial_interval_ms=450, max_utterance_s=10.0)


class AmplitudeVad:
    """Speech where the window is loud: stands in for Silero on synthetic tones."""

    def confidence(self, window):
        return 1.0 if np.abs(window).mean() > 1000 else 0.0

    def reset(self):
        pass


def tone(seconds, loud=True):
    n = int(seconds * RATE)
    if not loud:
        return np.zeros(n, np.int16)
    return (8000 * np.sin(2 * np.pi * 220 * np.arange(n) / RATE)).astype(np.int16)


class Script:
    """Transcribe by how long the speech is, so partials grow like a real decode would."""

    def __init__(self, words_by_second):
        self.words = words_by_second
        self.calls = []

    async def __call__(self, audio, *, call_id, final, generation):
        seconds = len(audio) / RATE
        self.calls.append((round(seconds, 2), generation))
        count = int(seconds * self.words[0])
        return SimpleNamespace(text=" ".join(self.words[1][:count]))


def manager(text_words, probability=0.9, stt=True, smart=True):
    script = Script(text_words)

    async def smart_turn(audio):
        return probability

    tm = TurnManager(TURN, STT, AmplitudeVad(), smart_turn if smart else None,
                     script if stt else None, settle=True)
    return tm, script


async def play(tm, *parts):
    events = []
    for part in parts:
        for start in range(0, len(part), 320):                       # 20 ms frames
            events += await tm.feed(part[start:start + 320])
    events += await tm.drain()
    return events


def kinds(events, cls):
    return [e for e in events if isinstance(e, cls)]


class TurnManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_final_decode_is_reused_after_commit_even_while_pending(self):
        release = asyncio.Event()
        started = []

        async def decode(audio):
            started.append(audio.copy())
            await release.wait()
            return SttResult(text="cho chị hỏi giá", decode_ms=500)

        tm = TurnManager(TURN, STT, AmplitudeVad(), None, None, final_transcribe=decode)
        await tm.feed(tone(1))
        await tm.feed(tone(0.3, loud=False))
        await asyncio.sleep(0)
        self.assertEqual(len(started), 1)
        events = await tm.feed(tone(1.1, loud=False))
        commit = kinds(events, Commit)[0]
        self.assertFalse(commit.final_result.done())
        np.testing.assert_array_equal(commit.audio, started[0])
        release.set()
        self.assertEqual((await commit.final_result).text, "cho chị hỏi giá")
        self.assertEqual(len(started), 1)

    async def test_speech_resuming_cancels_the_previous_pause_final(self):
        finished = asyncio.Event()
        started = []

        async def decode(audio):
            started.append(len(audio))
            if len(started) == 1:
                try:
                    await asyncio.Future()
                finally:
                    finished.set()
            return SttResult(text="dạ cho chị hỏi giá nhé", decode_ms=10)

        tm = TurnManager(TURN, STT, AmplitudeVad(), None, None, final_transcribe=decode)
        await tm.feed(tone(1))
        await tm.feed(tone(0.3, loud=False))
        await asyncio.sleep(0)
        self.assertEqual(len(started), 1)
        self.assertEqual(kinds(await tm.feed(tone(1)), Commit), [])
        await asyncio.wait_for(finished.wait(), timeout=1)
        events = await play(tm, tone(0.8, loud=False))
        commit = kinds(events, Commit)[0]
        self.assertEqual(len(started), 2)
        self.assertGreater(started[1], started[0])
        self.assertEqual((await commit.final_result).text, "dạ cho chị hỏi giá nhé")

    async def test_a_closed_sentence_commits_soon_after_the_pause(self):
        tm, _ = manager((5.0, ["giá", "máy", "này", "bao", "nhiêu", "vậy", "em"]), probability=0.9)
        events = await play(tm, tone(1.5), tone(1.0, loud=False))
        self.assertEqual(len(kinds(events, SpeechStart)), 1)
        commit = kinds(events, Commit)[0]
        self.assertLessEqual(commit.endpoint_ms, 300)
        self.assertGreaterEqual(commit.endpoint_ms, TURN.vad_min_silence_ms)
        self.assertAlmostEqual(commit.speech_end_ms, 1500, delta=70)
        self.assertGreater(len(commit.audio), 1.4 * RATE)
        self.assertEqual(commit.audio.dtype, np.float32)

    async def test_a_hanging_word_keeps_the_turn_open_through_a_pause(self):
        """"... để chị" then 700 ms of quiet then more speech: one turn, not two."""
        tm, _ = manager((5.0, ["cho", "chị", "hỏi", "cái", "này", "để", "chị"]), probability=0.9)
        events = await play(tm, tone(1.5), tone(0.7, loud=False))
        self.assertEqual(kinds(events, Commit), [], "committed inside a pause that follows a hanging phrase")
        events += await play(tm, tone(1.0), tone(2.0, loud=False))
        self.assertEqual(len(kinds(events, SpeechStart)), 1)
        commits = kinds(events, Commit)
        self.assertEqual(len(commits), 1)
        self.assertGreater(len(commits[0].audio), 3.0 * RATE)        # both parts, one turn

    async def test_a_hanging_phrase_commits_only_at_the_longest_wait(self):
        tm, _ = manager((5.0, ["cho", "chị", "hỏi", "cái", "này", "để", "chị"]), probability=0.9)
        events = await play(tm, tone(1.5), tone(2.0, loud=False))
        commit = kinds(events, Commit)[0]
        self.assertGreaterEqual(commit.endpoint_ms, TURN.commit_max_ms)

    async def test_an_unsure_model_waits_longer_than_a_sure_one(self):
        words = (2.0, ["em", "muốn", "xem", "cái", "máy", "lọc"])
        sure, _ = manager(words, probability=0.95)
        unsure, _ = manager(words, probability=0.1)
        fast = kinds(await play(sure, tone(1.5), tone(2.0, loud=False)), Commit)[0].endpoint_ms
        slow = kinds(await play(unsure, tone(1.5), tone(2.0, loud=False)), Commit)[0].endpoint_ms
        self.assertGreater(slow, fast + 400)

    async def test_speech_resuming_after_a_short_pause_is_one_turn(self):
        tm, _ = manager((2.0, ["alo", "em", "ơi", "cho", "chị", "hỏi", "chút", "nhé"]), probability=0.2)
        events = await play(tm, tone(0.8), tone(0.4, loud=False), tone(0.8), tone(2.0, loud=False))
        self.assertEqual(len(kinds(events, SpeechStart)), 1)
        commits = kinds(events, Commit)
        self.assertEqual(len(commits), 1)
        self.assertGreater(len(commits[0].audio), 2.0 * RATE)

    async def test_partials_arrive_while_speaking_with_growing_stable_prefix(self):
        words = ["giá", "máy", "lọc", "không", "khí", "airpure", "x", "là", "bao", "nhiêu", "vậy", "em"]
        tm, script = manager((3.0, words), probability=0.9)
        events = await play(tm, tone(3.0), tone(1.0, loud=False))
        partials = kinds(events, Partial)
        self.assertGreaterEqual(len(partials), 4)
        stable = [p.stable_until for p in partials]
        self.assertEqual(stable, sorted(stable))
        self.assertGreater(stable[-1], stable[0])
        generations = [p.generation for p in partials]
        self.assertEqual(generations, sorted(generations))
        # roughly one partial per partial_interval_ms of speech, not one per window
        self.assertLessEqual(len(script.calls), 3.0 * 1000 / STT.partial_interval_ms + 3)
        # a pause does not keep re-decoding the same speech
        decoded_lengths = [c[0] for c in script.calls]
        self.assertEqual(len(decoded_lengths), len(set(decoded_lengths)))

    async def test_a_click_is_not_a_turn(self):
        tm, _ = manager((2.0, ["x"]))
        events = await play(tm, tone(0.15), tone(1.0, loud=False))
        self.assertEqual(kinds(events, Commit), [])
        self.assertTrue(all(isinstance(e, (SpeechStart, Dropped)) for e in events))

    async def test_silence_alone_produces_nothing(self):
        tm, _ = manager((2.0, ["x"]))
        self.assertEqual(await play(tm, tone(3.0, loud=False)), [])

    async def test_two_turns_in_a_row_commit_separately(self):
        words = (2.0, ["dạ", "vâng", "ạ", "cảm", "ơn", "em", "nhé"])
        tm, _ = manager(words, probability=0.9)
        events = await play(tm, tone(1.5), tone(1.5, loud=False), tone(1.5), tone(1.5, loud=False))
        commits = kinds(events, Commit)
        self.assertEqual(len(commits), 2)
        self.assertGreater(commits[1].speech_end_ms, commits[0].speech_end_ms + 1000)

    async def test_talk_in_the_background_does_not_hold_the_turn_open(self):
        """Silero hears a TV or a café as speech; the caller is louder, so the turn still ends."""

        class HearsEverything:
            def confidence(self, window):
                return 1.0 if np.abs(window).mean() > 100 else 0.0

            def reset(self):
                pass

        background = (900 * np.sin(2 * np.pi * 340 * np.arange(int(3 * RATE)) / RATE)).astype(np.int16)
        tm = TurnManager(TURN, STT, HearsEverything(), None, None, settle=True)
        events = []
        for part in (tone(1.5) + background[:int(1.5 * RATE)], background):
            for start in range(0, len(part), 320):
                events += await tm.feed(part[start:start + 320])
        commits = kinds(events, Commit)
        self.assertEqual(len(commits), 1, "the turn never ended in the presence of background speech")
        self.assertAlmostEqual(commits[0].speech_end_ms, 1500, delta=120)

    async def test_the_vad_can_listen_to_a_cleaned_copy_while_stt_gets_the_original(self):
        """Noise that fools the VAD is gone from ``detect``; the committed audio is still the original."""
        speech = tone(1.5)
        noise = (3000 * np.sin(2 * np.pi * 90 * np.arange(int(2.5 * RATE)) / RATE)).astype(np.int16)
        raw = np.concatenate([speech, np.zeros(0, np.int16)]) + noise[:len(speech)]
        raw = np.concatenate([raw, noise[:int(2.0 * RATE)]])
        cleaned = np.concatenate([speech, np.zeros(int(2.0 * RATE), np.int16)])
        tm = TurnManager(TURN, STT, AmplitudeVad(), None, None, settle=True)
        events = []
        for start in range(0, len(raw), 320):
            events += await tm.feed(raw[start:start + 320], cleaned[start:start + 320])
        commits = kinds(events, Commit)
        self.assertEqual(len(commits), 1)
        np.testing.assert_allclose(commits[0].audio[:1000], raw[:1000].astype(np.float32) / 32768.0, atol=1e-4)
        with self.assertRaises(ValueError):
            await tm.feed(raw[:320], cleaned[:100])

    async def test_a_quiet_caller_is_still_heard_when_no_one_else_is_talking(self):
        quiet = (700 * np.sin(2 * np.pi * 220 * np.arange(int(1.5 * RATE)) / RATE)).astype(np.int16)

        class Sensitive:
            def confidence(self, window):
                return 1.0 if np.abs(window).mean() > 100 else 0.0

            def reset(self):
                pass

        tm = TurnManager(TURN, STT, Sensitive(), None, None, settle=True)
        events = []
        for part in (quiet, tone(2.0, loud=False)):
            for start in range(0, len(part), 320):
                events += await tm.feed(part[start:start + 320])
        self.assertEqual(len(kinds(events, Commit)), 1)

    async def test_works_without_stt_or_smart_turn(self):
        tm, _ = manager((2.0, ["x"]), stt=False, smart=False)
        events = await play(tm, tone(1.0), tone(2.0, loud=False))
        self.assertEqual(len(kinds(events, Commit)), 1)
        self.assertEqual(kinds(events, Partial), [])

    async def test_a_slow_model_never_blocks_the_commit_past_the_longest_wait(self):
        async def hang(audio):
            await asyncio.sleep(30)
            return 0.9

        tm = TurnManager(TURN, STT, AmplitudeVad(), hang, None)
        events = []
        for part in (tone(1.0), tone(2.0, loud=False)):
            for start in range(0, len(part), 320):
                events += await tm.feed(part[start:start + 320])
        tm.close()
        commits = kinds(events, Commit)
        self.assertEqual(len(commits), 1)
        self.assertAlmostEqual(commits[0].endpoint_ms, TURN.commit_max_ms, delta=40)

    async def test_odd_sized_frames_give_the_same_decision(self):
        words = (2.0, ["giá", "bao", "nhiêu", "vậy", "em"])
        a, _ = manager(words)
        b, _ = manager(words)
        audio = np.concatenate([tone(1.2), tone(1.0, loud=False)])
        ev_a = await play(a, audio)
        ev_b = []
        for start in range(0, len(audio), 777):
            ev_b += await b.feed(audio[start:start + 777])
        ev_b += await b.drain()
        self.assertEqual([c.endpoint_ms for c in kinds(ev_a, Commit)],
                         [c.endpoint_ms for c in kinds(ev_b, Commit)])


class DenoiseTests(unittest.TestCase):
    def test_rnnoise_keeps_length_and_type(self):
        rng = np.random.default_rng(2)
        x = (rng.normal(0, 2500, 48000 + 123)).astype(np.int16)
        d = Denoiser()
        y = d.denoise(x)
        d.close()
        self.assertEqual(len(y), len(x))
        self.assertEqual(y.dtype, np.int16)

    def test_rnnoise_streaming_in_odd_chunks_matches_one_shot_length(self):
        x = (np.random.default_rng(3).normal(0, 2500, 48000)).astype(np.int16)
        d = Denoiser()
        out = [d.process(x[i:i + 700]) for i in range(0, len(x), 700)] + [d.flush()]
        d.close()
        self.assertEqual(sum(len(o) for o in out), len(x))
        self.assertTrue(all(len(o) % FRAME == 0 for o in out[:-1]))

    def test_rnnoise_quietens_steady_noise(self):
        x = (np.random.default_rng(4).normal(0, 3000, 48000)).astype(np.int16)
        d = Denoiser()
        y = d.denoise(x)
        d.close()
        self.assertLess(np.abs(y[12000:]).mean(), 0.5 * np.abs(x[12000:]).mean())

    def test_16k_helper_keeps_length_and_rate(self):
        x = (np.random.default_rng(5).normal(0, 0.1, 16000 * 2)).astype(np.float32)
        y = denoise_16k(x)
        self.assertEqual(y.shape, x.shape)
        self.assertEqual(y.dtype, np.float32)


class RealModelsLoadTests(unittest.IsolatedAsyncioTestCase):
    """Silero and Smart Turn from Pipecat: they load and answer sensibly on trivial audio."""

    async def test_silero_and_smart_turn_run(self):
        from ecommerce_callcenter_agent.voice.turn import SileroActivity, SmartTurnV3

        vad = SileroActivity()
        silence = np.zeros(512, np.int16)
        self.assertLess(vad.confidence(silence), 0.5)
        smart = SmartTurnV3()
        probability = await smart(np.zeros(16000, np.float32))
        self.assertTrue(0.0 <= probability <= 1.0)


if __name__ == "__main__":
    unittest.main()
