"""Zipformer wrapper: priority, stale partials, garbage detection (with a fake recognizer)."""
import asyncio
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ecommerce_callcenter_agent.voice.config import SttConfig
from ecommerce_callcenter_agent.voice.stt import (
    SttCancelled, SttResult, ZipformerSTT, stable_prefix_words,
)

CONFIG = SttConfig(source_repo="x", model_dir=Path("m"))
AUDIO = np.zeros(16000, dtype=np.float32)


class FakeModel:
    """Stands in for the sherpa-onnx recognizer: records what it decoded, and can block the worker so a queue builds up."""

    def __init__(self):
        self.calls = []
        self.gate = threading.Event()
        self.gate.set()
        self.texts = {}

    def create_stream(self):
        return SimpleNamespace(audio=None, result=SimpleNamespace(text=""), rate=None)

    def decode_stream(self, stream):
        self.gate.wait(5)
        self.calls.append((stream.rate, len(stream.audio)))
        stream.result.text = self.texts.get(len(stream.audio), "DẠ EM CHÀO CHỊ")


def _accept(stream, rate, audio):
    stream.rate, stream.audio = rate, audio


class _Stream(SimpleNamespace):
    def accept_waveform(self, rate, audio):
        _accept(self, rate, audio)


def make(model):
    original = model.create_stream
    model.create_stream = lambda: _Stream(**vars(original()))
    return ZipformerSTT(CONFIG, model_factory=lambda config: model)


class StablePrefixTests(unittest.TestCase):
    def test_words_both_partials_agree_on(self):
        self.assertEqual(stable_prefix_words("cho chị hỏi cái", "cho chị hỏi cái máy lọc"), 4)
        self.assertEqual(stable_prefix_words("Cho chị, hỏi", "cho chị hỏi cái"), 3)
        self.assertEqual(stable_prefix_words("alo", "dạ alo"), 0)
        self.assertEqual(stable_prefix_words("", "dạ"), 0)


class GarbageTests(unittest.TestCase):
    def test_garbage(self):
        self.assertTrue(SttResult("", 1).is_garbage)
        self.assertTrue(SttResult("...", 1).is_garbage)

    def test_a_transcript_is_not(self):
        self.assertFalse(SttResult("cho chị hỏi giá", 1).is_garbage)
        self.assertFalse(SttResult("dạ", 1).is_garbage)


class DecodeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.model = FakeModel()
        self.stt = make(self.model)
        await self.stt.load()
        self.addCleanup(self.stt.close)

    async def test_a_transcript_comes_back_in_lower_case(self):
        result = await self.stt.transcribe(AUDIO, call_id="c1", final=True)
        self.assertEqual(result.text, "dạ em chào chị")
        self.assertFalse(result.is_garbage)

    async def test_the_model_gets_the_audio_at_16_khz(self):
        await self.stt.transcribe(AUDIO, call_id="c1", final=True)
        self.assertEqual(self.model.calls[-1], (16000, len(AUDIO)))

    async def test_product_names_are_corrected_in_what_comes_back(self):
        from ecommerce_callcenter_agent.audio.corrections import DEFAULT_CORRECTIONS_PATH, ProductNameCorrector

        model = FakeModel()
        model.create_stream = lambda: _Stream(audio=None, result=SimpleNamespace(text=""), rate=None)
        model.texts[len(AUDIO)] = "EM ƠI ĐÔI Ơ BẦN CLASIC MÀ SAI BA MƯƠI CHÍN CHẬT"
        stt = ZipformerSTT(CONFIG, model_factory=lambda config: model,
                            corrector=ProductNameCorrector.from_json(DEFAULT_CORRECTIONS_PATH))
        await stt.load()
        self.addCleanup(stt.close)
        result = await stt.transcribe(AUDIO, call_id="c1", final=True)
        self.assertIn("Urban Classic", result.text)
        self.assertNotIn("bần clasic", result.text)

    async def test_numbers_are_written_as_digits_after_the_product_names_are_fixed(self):
        from ecommerce_callcenter_agent.voice.itn import Itn

        model = FakeModel()
        model.create_stream = lambda: _Stream(audio=None, result=SimpleNamespace(text=""), rate=None)
        model.texts[len(AUDIO)] = "SỐ ĐIỆN THOẠI KHÔNG TÁM SÁU SÁU HAI HAI NĂM NĂM BA BỐN PHÒNG HAI LĂM MÉT VUÔNG"
        stt = ZipformerSTT(CONFIG, model_factory=lambda config: model, normalizer=Itn())
        await stt.load()
        self.addCleanup(stt.close)
        result = await stt.transcribe(AUDIO, call_id="c1", final=True)
        self.assertEqual(result.text, "số điện thoại 0866225534 phòng 25 mét vuông")
        self.assertIn("không tám sáu sáu", result.raw)          # what the model wrote is kept for debugging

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
        original = self.model.decode_stream

        def boom(stream):
            self.model.decode_stream = original
            raise RuntimeError("out of memory")

        self.model.decode_stream = boom
        with self.assertRaises(RuntimeError):
            await self.stt.transcribe(AUDIO, call_id="c", final=True)
        self.assertEqual((await self.stt.transcribe(AUDIO, call_id="c", final=True)).text, "dạ em chào chị")

    async def test_using_the_model_before_loading_is_an_error(self):
        with self.assertRaises(RuntimeError):
            await make(FakeModel()).transcribe(AUDIO, call_id="c")

    async def test_records_active_provider_returned_by_factory(self):
        stt = ZipformerSTT(CONFIG, model_factory=lambda _cfg: (FakeModel(), "cuda"))
        await stt.load()
        self.addCleanup(stt.close)
        self.assertEqual(stt.active_provider, "cuda")

    async def test_whisper_backend_decodes_and_drops_hallucinations(self):
        class FakeWhisper:
            def __init__(self, reply_text, avg_logprob=-0.3, no_speech_prob=0.05):
                self.reply_text = reply_text
                self.avg_logprob = avg_logprob
                self.no_speech_prob = no_speech_prob
                self.last_kwargs = {}

            def transcribe(self, _audio, **kwargs):
                self.last_kwargs = kwargs
                seg = SimpleNamespace(
                    text=self.reply_text,
                    avg_logprob=self.avg_logprob,
                    no_speech_prob=self.no_speech_prob,
                )
                return [seg], SimpleNamespace(language="vi")

        cfg = SttConfig(source_repo="x", model_dir=Path("m"), backend="whisper", beam_size=2)
        whisper_ok = FakeWhisper("Anh cần tìm mẫu AirPure X.", avg_logprob=-0.35)
        stt = ZipformerSTT(cfg, model_factory=lambda _c: (whisper_ok, "cuda:float16"))
        await stt.load()
        self.addCleanup(stt.close)
        partial = await stt.transcribe(AUDIO, call_id="c1", final=False, generation=1)
        self.assertEqual(partial.text, "Anh cần tìm mẫu AirPure X")
        self.assertEqual(whisper_ok.last_kwargs["beam_size"], 1)
        final = await stt.transcribe(AUDIO, call_id="c1", final=True)
        self.assertEqual(final.text, "Anh cần tìm mẫu AirPure X")
        self.assertEqual(whisper_ok.last_kwargs["beam_size"], 2)

        whisper_bad = FakeWhisper("Hãy subscribe cho kênh Ghiền Mì Gõ", avg_logprob=-0.4)
        stt_bad = ZipformerSTT(cfg, model_factory=lambda _c: whisper_bad)
        await stt_bad.load()
        self.addCleanup(stt_bad.close)
        dropped = await stt_bad.transcribe(AUDIO, call_id="c2", final=True)
        self.assertTrue(dropped.is_garbage)


if __name__ == "__main__":
    unittest.main()
