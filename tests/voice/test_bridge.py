"""The turn coordinator with a fake runtime, a fake TTS (with synthesis delay) and a fake sink."""
import asyncio
import dataclasses
import re
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.voice.bridge import HarnessBridge, learn_address
from ecommerce_callcenter_agent.voice.call import CallRegistry
from ecommerce_callcenter_agent.voice.config import load_voice_config
from ecommerce_callcenter_agent.voice.filler import REPEAT_FRAMES
from ecommerce_callcenter_agent.voice.metrics import TurnClock
from ecommerce_callcenter_agent.voice.tts import AudioChunk

RATE = 16000
CHUNK_MS = 100


class ScriptRuntime:
    """Each call to run_stream / open_call_stream plays the next script: (delay_s, event)."""

    def __init__(self, *scripts):
        self.scripts = list(scripts)
        self.requests = []

    async def session_state(self, _session_id):
        return None

    async def _play(self, request):
        self.requests.append(request)
        script = self.scripts.pop(0)
        sentences = []
        for delay, event in script:
            await asyncio.sleep(delay)
            if event["type"] == "sentence":
                sentences.append(event["text"])
            yield event
        yield {"type": "final", "response": SimpleNamespace(
            status="completed", reply=" ".join(sentences), error=None)}

    def run_stream(self, request):
        return self._play(request)

    def open_call_stream(self, request):
        return self._play(request)


def say(text, delay=0.0):
    return (delay, {"type": "sentence", "text": text})


def tool(name, sku=None, delay=0.0, *, origin="model"):
    return (delay, {"type": "tool_planned", "tool_id": name, "name": name, "sku": sku, "origin": origin})


class FakeTTS:
    """One 100 ms chunk per two words, ``delay`` seconds of synthesis per chunk."""

    def __init__(self, delay=0.005):
        self.delay = delay
        self.starts = []
        self.texts = []
        self.chunks_made = 0

    async def speak(self, text, *, role="bot", cancel=None):
        self.texts.append(text)
        self.starts.append(time.monotonic())
        for i in range(max(1, len(text.split()) // 2)):
            await asyncio.sleep(self.delay)
            if cancel is not None and cancel.is_set():
                return
            self.chunks_made += 1
            yield AudioChunk(pcm=b"\0\0" * (RATE * CHUNK_MS // 1000), sample_rate=RATE,
                             offset_ms=i * CHUNK_MS)


class FakeSink:
    """Plays instantly: the position is everything sent and not flushed."""

    def __init__(self):
        self.chunks = []
        self.played = 0.0
        self.flushes = 0

    async def send(self, chunk):
        self.chunks.append(chunk)
        self.played += chunk.duration_ms

    async def flush(self):
        self.flushes += 1

    def position_ms(self):
        return round(self.played)

    async def drained(self):
        return None


class PacedSink(FakeSink):
    """Plays what it is sent at ``speed`` times real time, like a transport: audio can be sent well ahead."""

    def __init__(self, speed=5.0):
        super().__init__()
        self.speed, self.started, self.sent = speed, None, 0.0

    async def send(self, chunk):
        self.started = self.started or time.monotonic()
        self.sent += chunk.duration_ms
        self.chunks.append(chunk)

    def position_ms(self):
        if self.started is None:
            return 0
        return round(min(self.sent, (time.monotonic() - self.started) * 1000 * self.speed))

    async def drained(self):
        while self.position_ms() < self.sent:
            await asyncio.sleep(0.005)


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = ChatStore(Path(self._tmp.name) / "chat.sqlite3")
        self.store.migrate()
        self.addCleanup(self.store.close)
        base = load_voice_config()
        self.config = dataclasses.replace(base, tts=dataclasses.replace(base.tts, lead_ms=200))

    async def make(self, *scripts, tts=None, product_name=None):
        self.runtime = ScriptRuntime(*scripts)
        self.chat = ChatService(self.store, self.runtime)
        conversation = (await self.chat.create_conversation(
            channel="hotline", call_date="2026-10-20", identifiers={"phone": "0901234567"}))["conversation"]
        self.tts = tts or FakeTTS()
        self.sink = FakeSink()
        self.bridge = HarnessBridge(self.chat, self.tts, self.config, product_name=product_name)
        self.call = CallRegistry().create(conversation_id=conversation["id"], call_date="2026-10-20")
        self.events = self.call.bus.subscribe()
        self.bridge.attach(self.call, self.sink)

    def published(self, type_=None):
        out = []
        while not self.events.empty():
            event = self.events.get_nowait()
            if event is not None:
                out.append(event)
        self._seen = getattr(self, "_seen", []) + out
        return [e for e in self._seen if type_ is None or e["type"] == type_]

    async def turn(self, text, **kwargs):
        clock = TurnClock()
        clock.mark("speech_end")
        await self.bridge.customer_turn(self.call, text, clock, **kwargs)
        return clock

    async def opened(self, *scripts, **kwargs):
        await self.make([say("Dạ em chào chị Hoa ạ.")], *scripts, **kwargs)
        await self.bridge.open(self.call)

    async def test_a_tool_turn_speaks_a_filler_before_the_content(self):
        await self.opened([tool("pricing.get_quote", "SKU-AP-01"),
                           say("Dạ máy lọc này giá 4.890.000đ ạ.", delay=1.45)],
                          product_name=lambda sku: "máy lọc không khí" if sku == "SKU-AP-01" else None)
        clock = await self.turn("máy lọc này giá bao nhiêu")
        kinds = [e["kind"] for e in self.published("agent.sentence") if e["turn_id"].endswith("-t1")]
        self.assertEqual(kinds[0], "filler")
        self.assertIn("content", kinds)
        self.assertLessEqual(clock.ttfa_ms, clock.ttfa_content_ms)
        filler = [e["text"] for e in self.published("agent.sentence")
                  if e["kind"] == "filler"][0]
        self.assertEqual(filler, "Dạ, em xem giá ạ.")

    async def test_a_gap_in_the_voice_is_reported_with_the_turn(self):
        await self.opened([say("Dạ máy này chạy rất êm và tiết kiệm điện ạ.")])
        self.sink.last_gap_ms = 120                 # the track says it had run dry before every chunk
        await self.turn("máy có êm không")
        trace = [e for e in self.published("latency.turn") if e["turn_id"].endswith("-t1")][0]
        gaps = trace["voice"]["voice_gaps_ms"]
        self.assertTrue(gaps and set(gaps) == {120})

    async def test_a_voice_without_gaps_reports_none(self):
        await self.opened([say("Dạ máy này chạy rất êm và tiết kiệm điện ạ.")])
        await self.turn("máy có êm không")
        trace = [e for e in self.published("latency.turn") if e["turn_id"].endswith("-t1")][0]
        self.assertEqual(trace["voice"]["voice_gaps_ms"], [])

    async def test_sentence_timings_distinguish_text_and_first_chunk(self):
        await self.opened([say("Dạ em đã kiểm tra."), say("Máy này còn hàng ạ.")])
        await self.turn("máy còn hàng không")
        trace = next(e for e in self.published("latency.turn") if e["turn_id"].endswith("-t1"))
        timings = trace["voice"]["sentence_timings"]
        self.assertEqual([row["seq"] for row in timings], [1, 2])
        for row in timings:
            self.assertLessEqual(row["text_ready_ms"], row["tts_requested_ms"])
            self.assertLessEqual(row["tts_requested_ms"], row["first_chunk_ready_ms"])
            self.assertLessEqual(row["first_chunk_ready_ms"], row["audio_sent_ms"])

    async def test_voice_inventory_waits_before_using_a_stock_filler(self):
        await self.opened(
            [tool("inventory.check", "SKU-AP-X", origin="voice_inventory"), say("Dạ, AirPure X còn hàng ạ.")],
            [tool("inventory.check", "SKU-AP-X", origin="voice_inventory"), say("Dạ, AirPure X còn hàng ạ.", delay=1.5)],
        )
        await self.turn("AirPure X còn hàng không?")
        await self.turn("AirPure X còn hàng không?")
        events = self.published("agent.sentence")
        self.assertEqual([e["kind"] for e in events if e["turn_id"].endswith("-t1")], ["content"])
        self.assertEqual([e["kind"] for e in events if e["turn_id"].endswith("-t2")], ["filler", "content"])

    async def test_a_fast_reply_without_a_tool_gets_no_filler(self):
        await self.opened([say("Dạ máy chạy êm lắm ạ.")])
        await self.turn("máy có ồn không")
        self.assertNotIn("filler", [e["kind"] for e in self.published("agent.sentence")])

    async def test_a_slow_reply_without_a_tool_skips_the_disabled_neutral_line(self):
        filler = dataclasses.replace(self.config.filler, pre_tool_after_ms=0)
        self.config = dataclasses.replace(self.config, filler=filler)
        await self.opened([say("Dạ giá máy này là bốn triệu rưỡi ạ.", delay=2.75)])
        await self.turn("máy này giá bao nhiêu")
        self.assertEqual([e["kind"] for e in self.published("agent.sentence")
                          if e["turn_id"].endswith("-t1")], ["content"])

    async def test_a_clear_lookup_waiting_for_the_agent_gets_one_neutral_line(self):
        self.config = dataclasses.replace(self.config, filler=dataclasses.replace(self.config.filler, pre_tool_after_ms=2500))
        await self.opened([say("Dạ giá là bốn triệu rưỡi ạ.", delay=2.75)])
        await self.turn("máy này giá bao nhiêu")
        self.assertEqual([e["text"] for e in self.published("agent.sentence") if e["kind"] == "filler"],
                         ["Dạ, em xem ạ."])

    async def test_a_search_for_a_price_can_get_a_neutral_line(self):
        filler = dataclasses.replace(self.config.filler, pre_tool_after_ms=50)
        self.config = dataclasses.replace(self.config, filler=filler)
        await self.opened([tool("catalog.search"), say("Dạ giá máy là bốn triệu ạ.", delay=0.2)])
        await self.turn("Còn AirPure X thì bao nhiêu?")
        sentences = [e for e in self.published("agent.sentence") if e["turn_id"].endswith("-t1")]
        self.assertEqual([e["kind"] for e in sentences], ["filler", "content"])

    async def test_advice_gets_one_neutral_line_while_the_answer_audio_buffers(self):
        class SlowAnswerTTS(FakeTTS):
            async def speak(self, text, *, role="bot", cancel=None):
                async for chunk in super().speak(text, role=role, cancel=cancel):
                    if "phòng ngủ" in text and chunk.offset_ms:
                        await asyncio.sleep(0.15)
                    yield chunk

        filler = dataclasses.replace(self.config.filler, pre_tool_after_ms=80)
        self.config = dataclasses.replace(self.config, filler=filler)
        await self.opened([tool("pricing.get_quote"), say("Dạ mẫu này phù hợp với phòng ngủ của chị ạ.")],
                          tts=SlowAnswerTTS())
        clock = await self.turn("Chị muốn hỏi máy lọc không khí cho phòng ngủ khoảng 25m2")
        sentences = [e for e in self.published("agent.sentence") if e["turn_id"].endswith("-t1")]
        self.assertEqual([(e["seq"], e["kind"]) for e in sentences], [(1, "filler"), (2, "content")])
        self.assertEqual(clock.to_trace()["voice"]["first_sentence_kind"], "filler")
        self.assertLess(clock.ttfa_ms, clock.ttfa_content_ms)

    async def test_a_slow_purchase_request_has_no_pre_tool_line(self):
        self.config = dataclasses.replace(self.config, filler=dataclasses.replace(self.config.filler, pre_tool_after_ms=2500))
        await self.opened([say("Dạ mình xác nhận giúp em thông tin đặt hàng ạ.", delay=2.75)])
        await self.turn("giá bao nhiêu, đặt hàng luôn giúp chị")
        self.assertFalse([e for e in self.published("agent.sentence") if e["kind"] == "filler"])

    async def test_tts_failure_leaves_the_rendered_answer_available_as_text(self):
        class BrokenTTS(FakeTTS):
            async def speak(self, text, **kwargs):
                if "bốn triệu" in text:
                    raise RuntimeError("synthesis failed")
                async for chunk in super().speak(text, **kwargs):
                    yield chunk

        text = "Dạ giá là bốn triệu ạ."
        await self.opened([say(text)], tts=BrokenTTS())
        clock = await self.turn("máy này giá bao nhiêu")
        [event] = self.published("agent.audio_error")
        self.assertEqual(event["text"], text)
        self.assertFalse(event["started"])
        self.assertIsNone(clock.ttfa_content_ms)

    async def test_cancelling_while_the_agent_thinks_stops_the_speech_task(self):
        await self.opened([say("Dạ, em hỗ trợ mình ạ.", delay=5)])
        work = asyncio.create_task(self.turn("máy này giá bao nhiêu"))
        await asyncio.sleep(0.05)
        self.assertEqual(self.call.state, "thinking")
        work.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await work
        self.assertFalse(any(task.get_coro().__qualname__.endswith("HarnessBridge._speak_loop")
                             for task in asyncio.all_tasks()))

    async def test_multiple_tools_and_a_long_wait_only_get_one_filler(self):
        await self.opened([tool("inventory.check", "SKU-AP-X"), tool("pricing.get_quote", delay=0.15),
                           say("Dạ còn hàng, giá bốn triệu rưỡi ạ.", delay=1.4)])
        await self.turn("AirPure X còn hàng và giá bao nhiêu")
        self.assertEqual([e["kind"] for e in self.published("agent.sentence")
                          if e["turn_id"].endswith("-t1")], ["filler", "content"])

    async def test_prefetch_unknown_and_transfer_tools_do_not_fill(self):
        await self.opened([tool("pricing.get_quote", origin="prefetch"), tool("internal.search"),
                           tool("handoff.transfer"), say("Dạ, em đã gửi yêu cầu chuyển nhân viên.", delay=0.25)])
        await self.turn("cho chị gặp nhân viên")
        self.assertEqual([e["kind"] for e in self.published("agent.sentence")
                          if e["turn_id"].endswith("-t1")], ["content"])

    async def test_an_order_tool_never_announces_a_write_before_its_result(self):
        await self.opened([tool("order.create"), say("Dạ em đã ghi đơn ạ.", delay=1.4)])
        await self.turn("lên đơn cho mình đi")
        self.assertFalse([e for e in self.published("agent.sentence") if e["kind"] == "filler"])

    async def test_a_finished_tool_leaves_only_the_neutral_wait_line(self):
        filler = dataclasses.replace(self.config.filler, pre_tool_after_ms=100)
        self.config = dataclasses.replace(self.config, filler=filler)
        await self.opened([tool("pricing.get_quote"), (0.05, {"type": "tool_finished",
                                                            "tool_id": "pricing.get_quote"}),
                           say("Dạ giá máy là bốn triệu ạ.", delay=0.25)])
        await self.turn("giá máy bao nhiêu")
        fillers = [e["text"] for e in self.published("agent.sentence") if e["kind"] == "filler"]
        self.assertEqual(fillers, ["Dạ, em xem ạ."])

    async def test_catalog_search_does_not_fill_a_question_about_an_unknown_sku(self):
        await self.opened([tool("catalog.search"),
                           say("Dạ, mình hỏi mẫu AirPure nào ạ?", delay=1.4)])
        await self.turn("Mẫu AirPure đó còn hàng không em?")
        self.assertFalse([e for e in self.published("agent.sentence") if e["kind"] == "filler"])

    async def test_resumed_customer_speech_suppresses_the_wait_line(self):
        await self.opened([tool("pricing.get_quote"), say("Dạ giá máy là bốn triệu ạ.", delay=1.4)])
        current = asyncio.create_task(self.turn("Giá máy bao nhiêu ạ?"))
        await asyncio.sleep(0.1)
        self.bridge.suppress_wait_audio(self.call)
        await current
        self.assertFalse([e for e in self.published("agent.sentence") if e["kind"] == "filler"])

    async def test_playout_waits_for_slow_synthesis_but_streams_fast_synthesis(self):
        sentence = "Mẫu máy lọc này còn hàng và được tặng kèm một màng lọc thay thế."
        await self.opened([say(sentence)], [say(sentence)], [say(sentence)])
        for delay, expect_complete, starve in ((0.15, True, False), (0.015, False, False), (0.015, False, True)):
            with self.subTest(delay=delay, starve=starve):
                made = 0
                started_after = []
                original_send = self.sink.send

                class TimedTTS:
                    async def speak(self, text, *, role="bot", cancel=None):
                        nonlocal made
                        for i in range(8):
                            await asyncio.sleep(delay)
                            made += 1
                            yield AudioChunk(pcm=bytes(RATE // 5), sample_rate=RATE,
                                             offset_ms=100 * i)

                async def send(chunk):
                    started_after.append(made)
                    if starve:
                        self.sink.starved = made < 8
                    await original_send(chunk)

                self.bridge.tts = TimedTTS()
                self.sink.starved = False
                self.sink.send = send
                try:
                    await self.turn("mẫu này còn hàng không")
                finally:
                    self.sink.send = original_send
                self.assertEqual(len(started_after), 8)
                self.assertEqual(started_after[0] == 8, expect_complete)
                if starve:
                    first = started_after[0]
                    self.assertEqual(started_after, [first] * first + [8] * (8 - first))

    async def test_numbers_reach_tts_as_words(self):
        await self.opened([say("Dạ giá 4.890.000đ, giao 2 ngày, gọi 0901234567 ạ.")])
        await self.turn("giá sao em")
        for text in self.tts.texts:
            self.assertIsNone(re.search(r"\d", text), text)

    async def test_an_interruption_stops_speech_and_splits_heard(self):
        long = ["Dạ máy này có ba chế độ lọc khác nhau ạ.",
                "Chế độ đầu tiên dành cho phòng ngủ rất êm ạ.",
                "Chế độ thứ ba dành cho phòng khách rộng ạ."]
        await self.opened([say(s) for s in long], tts=FakeTTS(delay=0.01))
        self.sink = PacedSink()
        self.bridge.attach(self.call, self.sink)
        task = asyncio.create_task(self.turn("máy có mấy chế độ"))
        while self.sink.position_ms() < 650:                 # the first sentence is heard and the second under way
            await asyncio.sleep(0.005)
        made = self.tts.chunks_made
        result = await self.bridge.interrupt(self.call)
        await task
        self.assertLessEqual(self.tts.chunks_made, made + 1)
        self.assertIn("ba chế độ lọc", result["heard"])
        self.assertIn("phòng khách", result["unheard"])
        self.assertNotIn("phòng khách", result["heard"])
        sentences = [e["seq"] for e in self.published("agent.sentence") if e["turn_id"].endswith("-t1")]
        self.assertNotIn(3, sentences)
        self.assertEqual(self.sink.flushes, 1)
        self.assertEqual(self.call.state, "listening")
        barge = self.published("barge_in")[0]
        self.assertEqual(barge["class"], "interrupt")

    async def test_the_next_sentence_is_synthesized_while_the_current_one_plays(self):
        """Synthesis runs about as fast as playback, so starting a sentence only when the one before has been made
        leaves a silence at every boundary (measured ~1.1 s on a real call)."""
        long = ["Dạ máy này có ba chế độ lọc khác nhau ạ.", "Chế độ đầu tiên dành cho phòng ngủ rất êm ạ."]
        await self.opened([say(s) for s in long], tts=FakeTTS(delay=0.05))
        self.sink = PacedSink(speed=1.0)
        self.bridge.attach(self.call, self.sink)
        self.tts.starts.clear()
        await self.turn("máy có mấy chế độ")
        self.assertEqual(len(self.tts.starts), 2)
        self.assertLess(self.tts.starts[1] - self.tts.starts[0], 0.15,
                        "the second sentence waited for the first to be synthesized")
        spoken = [e for e in self.published("agent.audio") if e["turn_id"].endswith("-t1") and e["state"] == "start"]
        self.assertEqual([e["seq"] for e in spoken], [1, 2])

    async def test_missing_synth_does_not_crash_sentence_cancellation(self):
        await self.opened()
        turn = SimpleNamespace(turn_id="missing-synth")
        await self.bridge._play_sentence(self.call, None, turn, None, None)

    async def test_two_fillers_in_a_call_differ(self):
        await self.opened([tool("inventory.check", "SKU-AP-X"), say("Dạ còn ạ.", delay=1.4)],
                          [tool("inventory.check", "SKU-AP-Y"), say("Dạ có ạ.", delay=1.4)])
        await self.turn("AirPure X còn hàng không em")
        await self.turn("AirPure Y còn hàng không em")
        fillers = [e["text"] for e in self.published("agent.sentence") if e["kind"] == "filler"]
        self.assertEqual(len(fillers), 2)
        self.assertEqual(len(fillers), len(set(fillers)))

    async def test_garbage_never_reaches_the_agent(self):
        await self.opened()
        for _ in range(3):
            await self.turn("", garbage=True)
        self.assertEqual(len(self.runtime.requests), 1)        # the opening only
        lines = [e["text"] for e in self.published("agent.sentence") if not e["turn_id"].endswith("open")]
        self.assertEqual(len(lines), 3)
        self.assertIn(lines[-1], [f.format(who="chị Hoa") for f in REPEAT_FRAMES[-1]])
        self.assertNotIn("transcript.final", [e["type"] for e in self.published()])

    async def test_a_three_turn_call_reports_latency_for_every_turn(self):
        await self.opened([say("Dạ chào chị ạ.")],
                          [tool("inventory.check"), say("Dạ còn hàng ạ.", delay=0.1)],
                          [say("Dạ em cảm ơn chị ạ.")])
        for text in ("alo", "còn hàng không", "cảm ơn em"):
            await self.turn(text)
        latency = [e for e in self.published("latency.turn") if not e["turn_id"].endswith("open")]
        self.assertEqual(len(latency), 3)
        for event in latency:
            self.assertIsNotNone(event["ttfa_ms"])
            self.assertIsNotNone(event["voice"]["tts_first_chunk_ms"])
            self.assertIsNotNone(event["voice"]["first_audio_sent_ms"])
        self.assertEqual(len(self.call.turns), 3)
        self.assertEqual(self.call.state, "listening")
        states = [e["state"] for e in self.published("call.state")]
        self.assertEqual(states[:2], ["greeting", "listening"])
        self.assertIn("speaking", states)

    async def test_a_non_streaming_reply_is_still_spoken(self):
        class Whole(ScriptRuntime):
            async def _play(self, request):
                self.requests.append(request)
                yield {"type": "final", "response": SimpleNamespace(
                    status="completed", reply="Dạ em chào chị. Chị cần gì ạ?", error=None)}

        await self.make()
        self.runtime.__class__ = Whole
        await self.bridge.open(self.call)
        contents = [e["text"] for e in self.published("agent.sentence")]
        self.assertEqual(contents, ["Dạ em chào chị.", "Chị cần gì ạ?"])

    async def test_call_brief_publishes_on_brief_ready_without_waiting_for_llm_greeting(self):
        await self.make([
            (0.01, {"type": "brief_ready"}),
            say("Dạ em chào chị Hoa ạ.", delay=0.6),
        ])

        async def load_brief(_call):
            return {"identity": {"status": "resolved", "customer_ref": "C001"}}

        await self.bridge.open(self.call, brief=load_brief)
        ready = self.published("brief.ready")[0]
        self.assertLess(ready["latency_ms"], 250, ready)
        self.assertEqual(ready["brief"]["identity"]["customer_ref"], "C001")

    async def test_goodbye_gets_only_the_agent_reply(self):
        await self.opened([say("Dạ, em cảm ơn chị. Chào chị ạ.", delay=1.4)])
        await self.turn("dạ chị không cần gì thêm, chào em")
        self.assertEqual([e["kind"] for e in self.published("agent.sentence")
                          if e["turn_id"].endswith("-t1")], ["content"])

    async def test_ready_content_supersedes_an_unplayed_filler(self):
        await self.opened([tool("pricing.get_quote"), say("Dạ giá máy là bốn triệu ạ.")], tts=FakeTTS(delay=0.025))
        await self.turn("máy lọc này giá bao nhiêu")
        self.assertEqual([e["kind"] for e in self.published("agent.sentence")
                          if e["turn_id"].endswith("-t1")], ["content"])

    async def test_barge_in_cancels_safe_inflight_agent_turn_immediately(self):
        cancelled = asyncio.Event()

        class SlowReadRuntime(ScriptRuntime):
            async def _play(self, request):
                self.requests.append(request)
                if len(self.requests) == 1:
                    yield {"type": "sentence", "text": "Dạ em chào chị ạ."}
                    yield {"type": "final", "response": SimpleNamespace(status="completed", reply="Dạ em chào chị ạ.", error=None)}
                    return
                try:
                    yield {"type": "tool_planned", "name": "pricing.get_quote", "sku": "SKU-1"}
                    await asyncio.sleep(10.0)
                except asyncio.CancelledError:
                    cancelled.set()
                    raise

        await self.make()
        self.runtime.__class__ = SlowReadRuntime
        await self.bridge.open(self.call)
        t0 = time.monotonic()
        task = asyncio.create_task(self.turn("giá bao nhiêu em"))
        await asyncio.sleep(0.08)
        await self.bridge.interrupt(self.call)
        await asyncio.wait_for(task, timeout=1.0)
        self.assertTrue(cancelled.is_set())
        self.assertLess(time.monotonic() - t0, 0.8)

    async def test_speak_loop_handles_next_sentence_arriving_before_done_callback(self):
        """Regression for race where await getter resumes before getter.add_done_callback(on_next) runs."""
        class SameTickRuntime(ScriptRuntime):
            async def _play(self, request):
                self.requests.append(request)
                if len(self.requests) == 1:
                    yield {"type": "sentence", "text": "Dạ em chào chị Hoa ạ."}
                    yield {"type": "final", "response": SimpleNamespace(status="completed", reply="Dạ em chào chị Hoa ạ.", error=None)}
                    return
                yield {"type": "sentence", "text": "Dạ máy lọc không khí bên em đang sẵn hàng ạ."}
                # Yield once so Sentence 1 finishes on FakeSink right as Sentence 2 is queued on the same loop turn.
                await asyncio.sleep(0)
                yield {"type": "sentence", "text": "Chị muốn giao về quận mấy để em tính phí ạ?"}
                yield {"type": "final", "response": SimpleNamespace(
                    status="completed",
                    reply="Dạ máy lọc không khí bên em đang sẵn hàng ạ. Chị muốn giao về quận mấy để em tính phí ạ?",
                    error=None,
                )}

        await self.make(tts=FakeTTS(delay=0.0))
        self.runtime.__class__ = SameTickRuntime
        await self.bridge.open(self.call)
        await self.turn("máy lọc còn hàng không em")
        spoken = [e["text"] for e in self.published("agent.sentence") if e["turn_id"].endswith("-t1") and e["kind"] == "content"]
        self.assertEqual(len(spoken), 2, spoken)
        self.assertEqual(
            [e["state"] for e in self.published("agent.audio") if e["turn_id"].endswith("-t1")],
            ["start", "end", "start", "end"],
        )


class AddressTests(unittest.TestCase):
    def test_learns_the_title_and_name(self):
        self.assertEqual(learn_address("Dạ em chào chị Hoa ạ."), "chị Hoa")
        self.assertEqual(learn_address("Dạ anh chờ em chút nhé."), "anh")
        self.assertEqual(learn_address("Cảm ơn chị đã gọi."), "chị")
        self.assertIsNone(learn_address("Máy này giá tốt ạ."))
        self.assertIsNone(learn_address("Dạ em chào anh chị ạ."))


if __name__ == "__main__":
    unittest.main()
