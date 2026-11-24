"""PhoWhisper wrapper: priority, stale partials, hints, garbage detection (with a fake model)."""
import asyncio
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ecommerce_callcenter_agent.voice.config import SttConfig
from ecommerce_callcenter_agent.voice.stt import (
    PhoWhisperSTT, SttCancelled, SttHints, SttResult, stable_prefix_words,
)

CONFIG = SttConfig(source_repo="x", model_dir=Path("m"), device="cpu")
AUDIO = np.zeros(16000, dtype=np.float32)


class FakeModel:
    """Records what it was asked and can block the worker so a queue builds up."""

    def __init__(self):
        self.calls = []
        self.gate = threading.Event()
        self.gate.set()
        self.texts = {}

    def transcribe(self, audio, **kwargs):
        self.gate.wait(5)
        self.calls.append(kwargs)
        text = self.texts.get(len(audio), "dạ em chào chị")
        seg = SimpleNamespace(text=text, avg_logprob=-0.2, no_speech_prob=0.01)
        return iter([seg]), SimpleNamespace()


def make(model):
    return PhoWhisperSTT(CONFIG, model_factory=lambda config, device: model)


class StablePrefixTests(unittest.TestCase):
    def test_words_both_partials_agree_on(self):
        self.assertEqual(stable_prefix_words("cho chị hỏi cái", "cho chị hỏi cái máy lọc"), 4)
        self.assertEqual(stable_prefix_words("Cho chị, hỏi", "cho chị hỏi cái"), 3)
        self.assertEqual(stable_prefix_words("alo", "dạ alo"), 0)
        self.assertEqual(stable_prefix_words("", "dạ"), 0)


class GarbageTests(unittest.TestCase):
    def test_garbage(self):
        self.assertTrue(SttResult("", -0.1, 0.0, 1).is_garbage)
        self.assertTrue(SttResult("...", None, None, 1).is_garbage)
        self.assertTrue(SttResult("ừ", -1.6, 0.9, 1).is_garbage)

    def test_a_confident_transcript_is_not(self):
        self.assertFalse(SttResult("cho chị hỏi giá", -0.3, 0.02, 1).is_garbage)

    def test_a_short_but_confident_transcript_is_not(self):
        self.assertFalse(SttResult("dạ", -0.2, 0.1, 1).is_garbage)


class HintsTests(unittest.TestCase):
    def test_terms_become_hotwords_without_duplicates(self):
        self.assertEqual(SttHints(("máy lọc X", " chị Hoa ", "máy lọc X", "")).hotwords(), "máy lọc X chị Hoa")
        self.assertIsNone(SttHints().hotwords())


class DecodeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.model = FakeModel()
        self.stt = make(self.model)
        await self.stt.load()
        self.addCleanup(self.stt.close)

    async def test_a_transcript_comes_back_with_its_confidence(self):
        result = await self.stt.transcribe(AUDIO, call_id="c1", final=True)
        self.assertEqual(result.text, "dạ em chào chị")
        self.assertAlmostEqual(result.avg_logprob, -0.2)
        self.assertFalse(result.is_garbage)

    async def test_the_model_is_told_the_settings_and_the_hints(self):
        await self.stt.transcribe(AUDIO, call_id="c1", final=True, hints=SttHints(("máy lọc X",)))
        call = self.model.calls[-1]
        self.assertEqual(call["language"], "vi")
        self.assertEqual(call["beam_size"], 1)
        self.assertFalse(call["condition_on_previous_text"])
        self.assertTrue(call["without_timestamps"])
        self.assertEqual(call["hotwords"], "máy lọc X")

    async def test_a_final_goes_before_partials_that_were_waiting(self):
        self.model.gate.clear()
        first = asyncio.create_task(self.stt.transcribe(np.zeros(1000, np.float32), call_id="a", generation=1))
        await asyncio.sleep(0.05)           # the worker is now blocked on the first job
        self.model.texts = {2000: "partial b", 3000: "FINAL"}
        partial = asyncio.create_task(self.stt.transcribe(np.zeros(2000, np.float32), call_id="b", generation=1))
        final = asyncio.create_task(self.stt.transcribe(np.zeros(3000, np.float32), call_id="b", final=True))
        await asyncio.sleep(0.05)
        self.model.gate.set()
        order = []
        for name, task in (("first", first), ("partial", partial), ("final", final)):
            task.add_done_callback(lambda _t, n=name: order.append(n))
        await asyncio.gather(first, partial, final)
        self.assertLess(order.index("final"), order.index("partial"))

    async def test_a_partial_overtaken_by_a_newer_one_is_dropped(self):
        self.model.gate.clear()
        blocker = asyncio.create_task(self.stt.transcribe(AUDIO, call_id="x", final=True))
        await asyncio.sleep(0.05)
        old = asyncio.create_task(self.stt.transcribe(np.zeros(2000, np.float32), call_id="c", generation=1))
        new = asyncio.create_task(self.stt.transcribe(np.zeros(3000, np.float32), call_id="c", generation=2))
        await asyncio.sleep(0.05)
        self.model.gate.set()
        await blocker
        with self.assertRaises(SttCancelled):
            await old
        self.assertEqual((await new).text, "dạ em chào chị")
        # The model decoded the blocker and the new partial, never the overtaken one.
        self.assertEqual(len(self.model.calls), 2)

    async def test_another_calls_partial_is_not_dropped(self):
        self.model.gate.clear()
        blocker = asyncio.create_task(self.stt.transcribe(AUDIO, call_id="x", final=True))
        await asyncio.sleep(0.05)
        a = asyncio.create_task(self.stt.transcribe(np.zeros(2000, np.float32), call_id="a", generation=1))
        b = asyncio.create_task(self.stt.transcribe(np.zeros(3000, np.float32), call_id="b", generation=5))
        await asyncio.sleep(0.05)
        self.model.gate.set()
        await asyncio.gather(blocker, a, b)

    async def test_a_decode_error_reaches_the_caller_and_the_worker_survives(self):
        original = self.model.transcribe

        def boom(audio, **kwargs):
            self.model.transcribe = original
            raise RuntimeError("cuda out of memory")

        self.model.transcribe = boom
        with self.assertRaises(RuntimeError):
            await self.stt.transcribe(AUDIO, call_id="c", final=True)
        self.assertEqual((await self.stt.transcribe(AUDIO, call_id="c", final=True)).text, "dạ em chào chị")

    async def test_using_the_model_before_loading_is_an_error(self):
        with self.assertRaises(RuntimeError):
            await make(FakeModel()).transcribe(AUDIO, call_id="c")


if __name__ == "__main__":
    unittest.main()
