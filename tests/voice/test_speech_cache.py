"""Stock lines are synthesized once; nothing half-made is ever kept."""
import asyncio
import unittest

from ecommerce_callcenter_agent.voice.pipeline import _stock_lines
from ecommerce_callcenter_agent.voice.tts import AudioChunk, CachedSpeech


class Inner:
    def __init__(self, chunks=3):
        self.calls = []
        self.chunks = chunks
        self.sample_rate = 48000

    async def speak(self, text, *, role="bot", cancel=None):
        self.calls.append((role, text))
        for i in range(self.chunks):
            if cancel is not None and cancel.is_set():
                return
            await asyncio.sleep(0)
            yield AudioChunk(pcm=bytes(9600), sample_rate=48000, offset_ms=i * 100)


async def collect(stream):
    return [c async for c in stream]


class CachedSpeechTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_second_time_plays_from_the_cache(self):
        inner = Inner()
        speech = CachedSpeech(inner)
        first = await collect(speech.speak("Dạ chờ em chút nhé."))
        second = await collect(speech.speak("Dạ chờ em chút nhé."))
        self.assertEqual(first, second)
        self.assertEqual(len(inner.calls), 1)

    async def test_voice_is_part_of_the_key(self):
        inner = Inner()
        speech = CachedSpeech(inner)
        await collect(speech.speak("Dạ.", role="bot"))
        await collect(speech.speak("Dạ.", role="staff"))
        self.assertEqual(len(inner.calls), 2)

    async def test_a_line_cut_short_is_not_kept(self):
        inner = Inner()
        speech = CachedSpeech(inner)
        stop = asyncio.Event()
        got = []
        async for chunk in speech.speak("Dạ chờ em chút nhé.", cancel=stop):
            got.append(chunk)
            stop.set()
        self.assertEqual(len(got), 1)
        self.assertNotIn(("bot", "Dạ chờ em chút nhé."), speech)
        again = await collect(speech.speak("Dạ chờ em chút nhé."))
        self.assertEqual(len(again), 3, "the next play is a whole line, not the cut one")

    async def test_a_consumer_that_stops_early_does_not_store_a_partial_line(self):
        speech = CachedSpeech(Inner())
        stream = speech.speak("Dạ vâng.")
        await stream.__anext__()
        await stream.aclose()
        self.assertNotIn(("bot", "Dạ vâng."), speech)

    async def test_cancelling_a_cached_line_stops_it(self):
        speech = CachedSpeech(Inner())
        await collect(speech.speak("Dạ."))
        stop = asyncio.Event()
        got = []
        async for chunk in speech.speak("Dạ.", cancel=stop):
            got.append(chunk)
            stop.set()
        self.assertEqual(len(got), 1)

    async def test_the_oldest_line_goes_first_and_long_clips_are_not_kept(self):
        speech = CachedSpeech(Inner(), max_entries=2)
        for text in ("một", "hai", "ba"):
            await collect(speech.speak(text))
        self.assertNotIn(("bot", "một"), speech)
        self.assertIn(("bot", "ba"), speech)
        long = CachedSpeech(Inner(chunks=100), max_clip_ms=1000)
        await collect(long.speak("rất dài"))
        self.assertNotIn(("bot", "rất dài"), long)

    async def test_warm_makes_lines_ready_and_skips_what_is_there(self):
        inner = Inner()
        speech = CachedSpeech(inner)
        self.assertEqual(await speech.warm(["một", "hai"]), 2)
        self.assertEqual(await speech.warm(["hai", "ba"]), 1)
        self.assertEqual(len(inner.calls), 3)
        self.assertEqual(speech.sample_rate, 48000)             # attributes of the voice pass through

    def test_stock_lines_are_the_fillers_for_an_unnamed_customer(self):
        lines = _stock_lines()
        self.assertGreater(len(lines), 15)
        self.assertTrue(all("{" not in line for line in lines))
        self.assertTrue(any("anh chị" in line for line in lines))
        self.assertTrue(any(line.startswith("Dạ chị chờ em") for line in lines), "also for a customer addressed as chị")
        self.assertTrue(any(line.startswith("Dạ anh chờ em") for line in lines), "and as anh")


if __name__ == "__main__":
    unittest.main()
