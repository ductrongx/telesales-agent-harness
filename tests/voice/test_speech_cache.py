"""Stock lines are synthesized once, ahead of time, and kept; everything else passes through."""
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
    async def test_a_warmed_line_plays_without_synthesis(self):
        inner = Inner()
        speech = CachedSpeech(inner)
        self.assertEqual(await speech.warm(["Dạ chờ em chút nhé."]), 1)
        calls_after_warm = len(inner.calls)
        first = await collect(speech.speak("Dạ chờ em chút nhé."))
        second = await collect(speech.speak("Dạ chờ em chút nhé."))
        self.assertEqual(first, second)
        self.assertEqual(len(first), 3)
        self.assertEqual(len(inner.calls), calls_after_warm)

    async def test_a_line_that_was_not_warmed_is_synthesized_every_time_and_never_kept(self):
        """The agent's own sentences are said once; keeping them pushed the fillers out of the cache."""
        inner = Inner()
        speech = CachedSpeech(inner)
        await collect(speech.speak("Dạ máy này giá bốn triệu ạ."))
        await collect(speech.speak("Dạ máy này giá bốn triệu ạ."))
        self.assertEqual(len(inner.calls), 2)
        self.assertNotIn(("bot", "Dạ máy này giá bốn triệu ạ."), speech)

    async def test_hundreds_of_other_lines_do_not_push_a_warmed_one_out(self):
        speech = CachedSpeech(Inner(chunks=1))
        await speech.warm(["Dạ chị chờ em một chút nhé."])
        for number in range(300):
            await collect(speech.speak(f"câu số {number}"))
        self.assertIn(("bot", "Dạ chị chờ em một chút nhé."), speech)

    async def test_voice_is_part_of_the_key(self):
        inner = Inner()
        speech = CachedSpeech(inner)
        await speech.warm(["Dạ."], role="bot")
        inner.calls.clear()
        await collect(speech.speak("Dạ.", role="bot"))
        await collect(speech.speak("Dạ.", role="staff"))
        self.assertEqual(inner.calls, [("staff", "Dạ.")])

    async def test_cancelling_a_cached_line_stops_it(self):
        speech = CachedSpeech(Inner())
        await speech.warm(["Dạ."])
        stop = asyncio.Event()
        got = []
        async for chunk in speech.speak("Dạ.", cancel=stop):
            got.append(chunk)
            stop.set()
        self.assertEqual(len(got), 1)

    async def test_warm_skips_what_is_there_and_reports_when_it_is_done(self):
        inner = Inner()
        speech = CachedSpeech(inner)
        self.assertFalse(speech.warmed.is_set())
        self.assertEqual(await speech.warm(["một", "hai"]), 2)
        self.assertEqual(await speech.warm(["hai", "ba"]), 1)
        self.assertEqual(len(inner.calls), 3)
        self.assertTrue(speech.warmed.is_set())
        self.assertEqual(speech.sample_rate, 48000)             # attributes of the voice pass through

    async def test_warming_waits_while_a_call_is_being_spoken_to(self):
        """Warming and a live sentence share the CPU threads that make the voice; the live one must win."""
        gate = asyncio.Event()

        class Gated(Inner):
            async def speak(self, text, *, role="bot", cancel=None):
                if text == "đang nói":
                    await gate.wait()
                async for chunk in super().speak(text, role=role, cancel=cancel):
                    yield chunk

        inner = Gated()
        speech = CachedSpeech(inner)
        live = asyncio.ensure_future(collect(speech.speak("đang nói")))
        await asyncio.sleep(0.05)
        warming = asyncio.ensure_future(speech.warm(["một", "hai"]))
        await asyncio.sleep(0.5)
        self.assertEqual([c for c in inner.calls if c[1] in ("một", "hai")], [],
                         "a line was made for the cache while a call was being spoken to")
        gate.set()
        await live
        self.assertEqual(await warming, 2)
        self.assertTrue(speech.complete.is_set())

    def test_stock_lines_are_the_fillers_for_a_customer_called_by_title(self):
        lines = _stock_lines()
        self.assertGreater(len(lines), 15)
        self.assertTrue(all("{" not in line for line in lines))
        self.assertTrue(any(line.startswith("Dạ chị chờ em") for line in lines), "also for a customer addressed as chị")
        self.assertTrue(any(line.startswith("Dạ anh chờ em") for line in lines), "and as anh")
        self.assertTrue(any("xin lỗi anh" in line for line in lines), "the apology to a complaining customer too")

    def test_the_urgent_lines_are_the_fillers_only(self):
        urgent, everything = _stock_lines(urgent_only=True), _stock_lines()
        self.assertTrue(set(urgent) <= set(everything))
        self.assertLess(len(urgent), len(everything))
        self.assertTrue(any("chờ em" in line for line in urgent))
        self.assertFalse(any("nói lại" in line or "nghe chưa rõ" in line for line in urgent))

    async def test_warmed_is_set_after_the_urgent_lines_while_the_rest_goes_on(self):
        speech = CachedSpeech(Inner())
        release = asyncio.Event()

        class Slow(Inner):
            async def speak(self, text, *, role="bot", cancel=None):
                if text == "ba":
                    await release.wait()
                async for chunk in super().speak(text, role=role, cancel=cancel):
                    yield chunk

        speech = CachedSpeech(Slow())
        task = asyncio.ensure_future(speech.warm(["một", "hai", "ba"], ready_after=2))
        await asyncio.wait_for(speech.warmed.wait(), 2)
        self.assertFalse(task.done(), "the third line is still being made")
        self.assertIn(("bot", "hai"), speech)
        release.set()
        self.assertEqual(await task, 3)

    def test_every_first_filler_the_bridge_can_pick_is_in_the_stock(self):
        """A filler is said with the title only (address_title), so each frame, for each title, must be warmed."""
        from ecommerce_callcenter_agent.voice.filler import APOLOGY_FRAMES, FRAMES, LONG_WAIT_FRAMES
        from ecommerce_callcenter_agent.voice.tts_text import to_spoken

        stock = set(_stock_lines())
        frames = [f for group in FRAMES.values() for f in group] + list(APOLOGY_FRAMES) + list(LONG_WAIT_FRAMES)
        for title in ("anh", "chị"):
            for frame in frames:
                if "{product}" not in frame:
                    self.assertIn(to_spoken(frame.format(who=title)), stock, frame)

    async def test_disk_cache_persists_warmed_lines_across_restarts_without_resynthesis(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            first_inner = Inner(chunks=2)
            first_speech = CachedSpeech(first_inner, cache_dir=Path(tmp), cache_tag="kimoanh_test")
            self.assertEqual(await first_speech.warm(["Dạ chị chờ em một chút nhé.", "Dạ vâng ạ."]), 2)
            self.assertEqual(len(first_inner.calls), 2)

            second_inner = Inner(chunks=2)
            second_speech = CachedSpeech(second_inner, cache_dir=Path(tmp), cache_tag="kimoanh_test")
            self.assertEqual(await second_speech.warm(["Dạ chị chờ em một chút nhé.", "Dạ vâng ạ."]), 2)
            self.assertEqual(len(second_inner.calls), 0, "reloaded from disk cache without touching TTS")
            played = await collect(second_speech.speak("Dạ chị chờ em một chút nhé."))
            self.assertEqual(len(played), 2)


if __name__ == "__main__":
    unittest.main()
