"""Turn coordinator of a voice call: a committed customer turn in, ordered audio out (design §4.2, §7.5).

For each turn the bridge runs the agent through :class:`ChatService` (so a call is persisted like a
chat), and turns what it says into audio:

* the agent announces a tool (``tool_planned``) before it has anything to say → a filler naming
  that job is spoken at once; a turn without a tool gets none (it answers in ~1.5-2 s);
* nothing to say after ``filler.first_after_ms`` and no tool announced → one neutral filler; while there is
  still no content, a "still working" line every ``filler.repeat_every_ms``;
* each agent sentence → Vietnamese text normalization → TTS behind a lead buffer → the sink;
  sentences play in order, the next one is synthesized while the previous one plays;
* a barge-in stops TTS, flushes what the customer has not heard and reports heard/unheard. The
  agent turn itself is not cancelled (L4 is not in yet): it finishes in the background, unheard.

Audio transport is behind :class:`AudioSink` (WebRTC in the pipeline, a fake in tests).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Protocol

from ecommerce_callcenter_agent.agent.streaming import SentenceSplitter

from .barge_in import split_heard
from .call import VoiceCall
from .config import VoiceConfig
from .filler import (
    FAILURE_FRAMES, REPEAT_FRAMES, TOOL_KINDS, FillerContext, address_title, is_conversational_turn,
)
from .metrics import TurnClock
from .tts import AudioChunk, PlayoutBuffer
from .tts_text import to_spoken

LOGGER = logging.getLogger(__name__)

_UNSAFE_CANCEL_TOOLS = frozenset({
    "order.create", "order.update", "schedule.callback", "crm.register_customer", "handoff.transfer",
})

DEFAULT_ADDRESS = "anh chị"
_ADDRESS = re.compile(r"(?:\bchào|\bcảm ơn|\bdạ|\bvâng)\s+(anh|chị)(?:\s+([A-ZĐ][a-zà-ỹđ]+))?\b", re.IGNORECASE)
_NOT_A_NAME = frozenset({"em", "chị", "anh", "ạ", "nhé", "nha", "vui", "chờ", "đợi", "cho", "đã", "ơi"})


class AudioSink(Protocol):
    """Where a call's outgoing audio goes. Positions count audio actually played, not wall time."""

    async def send(self, chunk: AudioChunk) -> None: ...

    async def flush(self) -> None:
        """Drop every chunk sent but not played yet."""

    def position_ms(self) -> int:
        """Milliseconds of this call's audio played so far (cumulative)."""

    async def drained(self) -> None:
        """Return once everything sent has been played."""


class SpeechSynth(Protocol):
    def speak(self, text: str, *, role: str = "bot",
              cancel: asyncio.Event | None = None) -> AsyncIterator[AudioChunk]: ...


ProductName = Callable[[str], "str | None"]


_END = object()


class _Synth:
    """One sentence being synthesized in the background: chunks queue up while an earlier sentence still plays,
    so the next sentence is ready when the last one ends instead of starting from nothing (design §7.7)."""

    def __init__(self, stream: AsyncIterator) -> None:
        self._chunks: asyncio.Queue = asyncio.Queue()
        #: How fast it was made: when the first and the last chunk came out, and how much audio that is.
        self.first_at: float | None = None
        self.last_at: float | None = None
        self.first_ms = 0.0
        self.audio_ms = 0.0
        self.complete = False
        self.created_at = time.perf_counter()
        self._task = asyncio.ensure_future(self._run(stream))

    async def _run(self, stream: AsyncIterator) -> None:
        try:
            async for chunk in stream:
                self.last_at = time.perf_counter()
                if self.first_at is None:
                    self.first_at, self.first_ms = self.last_at, chunk.duration_ms
                self.audio_ms += chunk.duration_ms
                self._chunks.put_nowait(chunk)
            self.complete = True
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - raised to whoever plays the sentence
            self._chunks.put_nowait(error)
        finally:
            self._chunks.put_nowait(_END)

    async def chunks(self) -> AsyncIterator:
        while True:
            item = await self._chunks.get()
            if item is _END:
                return
            if isinstance(item, Exception):
                raise item
            yield item

    @property
    def backlog_ms(self) -> float:
        """Audio made and not taken yet."""
        return sum(c.duration_ms for c in list(self._chunks._queue) if not isinstance(c, (Exception, type(_END))))

    def cancel(self) -> None:
        self._task.cancel()


@dataclass
class _Turn:
    turn_id: str
    clock: TurnClock
    transcript: str
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    #: [spoken text, start on the call's audio timeline (ms), duration so far (ms)]
    played: list[list] = field(default_factory=list)
    seq: int = 0
    queued_any: bool = False
    content_any: bool = False
    content_text: list[str] = field(default_factory=list)
    interrupted: bool = False
    #: sentences taken off ``queue`` (being synthesized, or waiting for the one before) and not spoken yet;
    #: ``interrupt`` reports them as unheard
    upcoming: list = field(default_factory=list)
    response: Any = None
    #: Gaps (ms) in the voice after the turn's first sound: the track had run dry when the next audio came.
    gaps: list[int] = field(default_factory=list)
    heard_any: bool = False
    heard_content: bool = False
    content_begun: bool = False
    playing_now: bool = False
    fillers_queued: int = 0
    tool_announced: bool = False
    unsafe_to_cancel: bool = False
    agent_task: asyncio.Task | None = None


@dataclass
class _CallAudio:
    sink: AudioSink
    tts: SpeechSynth | None = None     # None: the bridge's default voice
    recent: deque = field(default_factory=lambda: deque(maxlen=6))   # what the bot said last
    sent_ms: float = 0.0               # end of the audio timeline sent to the sink
    turn: _Turn | None = None
    who: str = DEFAULT_ADDRESS
    repeats: int = 0                   # consecutive unusable transcripts
    turns: int = 0


def learn_address(text: str) -> str | None:
    """How the agent addresses the customer in ``text`` ("chị Hoa", "anh"), if it says so."""
    for match in _ADDRESS.finditer(text):
        title, name = match.group(1).lower(), match.group(2)
        if name and name.lower() not in _NOT_A_NAME:
            return f"{title} {name}"
        return title
    return None


class HarnessBridge:
    """One per process; per-call audio state is kept by ``call_id``."""

    def __init__(self, chat, tts: SpeechSynth, config: VoiceConfig, *,
                 product_name: ProductName | None = None,
                 clock: Callable[[], float] = time.perf_counter) -> None:
        self.chat = chat
        self.tts = tts
        self.config = config
        self.product_name = product_name
        self.clock = clock
        self._calls: dict[str, _CallAudio] = {}
        #: How fast the voice is made (seconds of work per second of audio) and how fast it talks, learned from the
        #: sentences made so far. They decide how much audio is held back before a sentence starts to play.
        self._rtf = 1.85
        self._chars_per_ms = 0.015

    # -- call lifecycle --------------------------------------------------------------------

    def attach(self, call: VoiceCall, sink: AudioSink, tts: SpeechSynth | None = None) -> None:
        self._calls[call.call_id] = _CallAudio(sink=sink, tts=tts)

    def attach_audio(self, call: VoiceCall, sink: AudioSink, tts: SpeechSynth) -> None:
        """Real audio connected: from now on the call speaks through ``sink`` with ``tts`` (state is kept)."""
        audio = self._audio(call)
        audio.sink, audio.tts = sink, tts
        audio.sent_ms = sink.position_ms()

    def turn_active(self, call: VoiceCall) -> bool:
        """The bot is producing or playing an answer (a customer speaking now would be cutting in)."""
        audio = self._calls.get(call.call_id)
        return bool(audio and audio.turn is not None and not audio.turn.interrupted
                    and call.state in ("greeting", "thinking", "speaking"))

    def recently_played(self, call: VoiceCall) -> str:
        audio = self._calls.get(call.call_id)
        return " ".join(audio.recent) if audio else ""

    def next_turn_id(self, call: VoiceCall) -> str:
        audio = self._calls.get(call.call_id)
        return f"{call.call_id}-t{(audio.turns if audio else 0) + 1}"

    def detach(self, call: VoiceCall) -> None:
        audio = self._calls.pop(call.call_id, None)
        if audio and audio.turn:
            audio.turn.interrupted = True
            audio.turn.cancel.set()

    async def open(self, call: VoiceCall, *,
                   brief: Callable[[VoiceCall], Awaitable[dict]] | None = None) -> dict:
        """The call connected: the agent greets (or picks up where the last call left off).

        ``brief`` builds the Call Brief for the staff screen. It is fetched as soon as the
        runtime emits its first event of the opening, i.e. once identity and retrieval have
        run, and published as ``brief.ready`` with its latency from the start of the call.
        """
        audio = self._audio(call)
        started = self.clock()
        call.transition("greeting")
        clock = TurnClock(clock=self.clock)
        clock.mark("speech_end")
        turn = _Turn(turn_id=f"{call.call_id}-open", clock=clock, transcript="", unsafe_to_cancel=True)
        fetch: list[asyncio.Task] = []

        async def publish_brief() -> None:
            try:
                data = await brief(call)
            except Exception:  # noqa: BLE001 - the call goes on without a brief
                LOGGER.exception("Call Brief failed for %s", call.call_id)
                return
            if call.active:
                call.bus.publish("brief.ready", latency_ms=round((self.clock() - started) * 1000),
                                 brief=data)

        def opening(on_event):
            async def watch(event: dict) -> None:
                on_event(event)
                if brief is not None and not fetch and event.get("type") in ("brief_ready", "sentence", "final"):
                    task = asyncio.create_task(publish_brief())
                    fetch.append(task)
                    if event.get("type") == "brief_ready":
                        await task
            return self.chat.open_voice_call(
                call.conversation_id, client_message_id=turn.turn_id, on_event=watch)

        try:
            receipt = await self._run(call, audio, turn, opening, fillers=False)
            if brief is not None and not fetch:
                fetch.append(asyncio.ensure_future(publish_brief()))
        finally:
            if fetch:
                await asyncio.gather(*fetch, return_exceptions=True)
        if audio.turn is turn and not turn.interrupted:
            await self._after_turn(call, audio)
        return receipt

    async def customer_turn(self, call: VoiceCall, transcript: str, clock: TurnClock, *,
                            garbage: bool = False) -> dict | None:
        """A committed customer turn. ``garbage``: STT heard nothing usable (never sent to the agent)."""
        audio = self._audio(call)
        audio.turns += 1
        turn = _Turn(turn_id=f"{call.call_id}-t{audio.turns}", clock=clock, transcript=transcript)
        clock.mark("turn_commit")
        commit = clock.marks.get("turn_commit", 0.0) - clock.marks.get("speech_end", clock.marks["turn_commit"])
        if not garbage:
            call.bus.publish("transcript.final", turn_id=turn.turn_id, speaker="customer",
                             text=transcript, raw=clock.extra.get("asr_raw") or transcript)
        call.bus.publish("turn.commit", turn_id=turn.turn_id, endpoint_ms=round(commit * 1000))
        bot_answers = call.state in ("listening", "speaking", "greeting", "thinking")
        if bot_answers and call.state != "thinking":
            call.transition("thinking")
        if garbage:
            line = self._repeat_line(audio)
            receipt = await self._run(call, audio, turn, None, fillers=False, scripted=[line])
        else:
            audio.repeats = 0
            receipt = await self._run(call, audio, turn, lambda on_event: self.chat.voice_turn(
                call.conversation_id, client_message_id=turn.turn_id, content=transcript,
                on_event=on_event), fillers=bot_answers)
        if audio.turn is turn and not turn.interrupted:
            await self._after_turn(call, audio)
        call.turns.append(clock)
        return receipt

    def _lead_for(self, spoken: str, speech, *, heard_any: bool = True, first_content: bool = False) -> int:
        """Audio (ms) to have made before a sentence starts playing, so that it does not run dry half-way.

        The voice is made a little slower than it plays (RTF ~1.1-1.8), so a sentence falls behind by (RTF - 1) of its
        length. A line that is already made (a filler) needs none; an uncached first sound of the turn caps at 500 ms
        to fit TTFA, the first content sentence after a filler caps at 1100 ms, and follow-up sentences synthesized
        ahead use up to ``max_lead_ms`` for stutter-free playback.
        """
        tts = self.config.tts
        if hasattr(speech, "__contains__") and ("bot", spoken) in speech:
            return 0
        duration = len(spoken) / max(self._chars_per_ms, 0.005)
        underrun_ratio = max(0.0, 1.0 - 1.0 / max(self._rtf, 1.0))
        need = tts.max_chunk_frames * 80 + duration * underrun_ratio + 150
        if not heard_any:
            cap = min(tts.max_lead_ms, 700)
        elif first_content:
            cap = min(tts.max_lead_ms, 1800)
        else:
            cap = tts.max_lead_ms
        return int(min(max(need, tts.lead_ms), cap))

    def _learn_speed(self, synth: "_Synth", spoken: str) -> None:
        """Update the RTF and speaking rate from a sentence that was made in full."""
        if not synth.complete or synth.first_at is None or synth.last_at is None:
            return
        rest = synth.audio_ms - synth.first_ms
        if rest < 1500:                                   # too short to say anything about the rate
            return
        rtf = (synth.last_at - synth.first_at) * 1000 / rest
        self._rtf = 0.5 * self._rtf + 0.5 * min(max(rtf, 0.8), 4.0)
        self._chars_per_ms = 0.5 * self._chars_per_ms + 0.5 * (len(spoken) / synth.audio_ms)

    async def say_as_staff(self, call: VoiceCall, text: str) -> None:
        """Staff's typed reply, read to the customer in the staff voice. It is not an agent turn: nothing
        is generated, filler or ordered; the words are spoken as written (text normalization aside)."""
        audio = self._audio(call)
        spoken = to_spoken(text, product_name=self.product_name)
        buffer = PlayoutBuffer(self._lead_for(spoken, audio.tts or self.tts))
        started = False
        async for raw in (audio.tts or self.tts).speak(spoken, role="staff"):
            for chunk in buffer.feed(raw):
                await audio.sink.send(chunk)
                audio.sent_ms += chunk.duration_ms
                started = True
        for chunk in buffer.finish():
            await audio.sink.send(chunk)
            audio.sent_ms += chunk.duration_ms
            started = True
        if started:
            await audio.sink.drained()

    async def interrupt(self, call: VoiceCall, *, barge_class: str = "interrupt") -> dict | None:
        """The customer cut in: stop speaking now and report what they did and did not hear."""
        audio = self._calls.get(call.call_id)
        turn = audio.turn if audio else None
        if turn is None or turn.interrupted:
            return None
        turn.interrupted = True
        turn.cancel.set()
        if turn.agent_task is not None and not turn.agent_task.done() and not turn.unsafe_to_cancel:
            turn.agent_task.cancel()
        position = audio.sink.position_ms()
        await audio.sink.flush()
        pending = [item[1] for item in turn.upcoming]
        turn.upcoming.clear()
        while not turn.queue.empty():
            item = turn.queue.get_nowait()
            if item is not None:
                pending.append(item[1])
        turn.queue.put_nowait(None)
        base = turn.played[0][1] if turn.played else position
        sentences = [(text, round(duration)) for text, _start, duration in turn.played]
        sentences += [(text, 0) for text in pending]
        heard, unheard = split_heard(sentences, max(0, round(position - base)))
        audio.sent_ms = position
        call.bus.publish("barge_in", turn_id=turn.turn_id, heard=heard, unheard=unheard,
                         **{"class": barge_class})
        call.bus.publish("flush")
        if call.state in ("speaking", "thinking", "greeting"):
            call.transition("listening")
        return {"turn_id": turn.turn_id, "heard": heard, "unheard": unheard}

    # -- one turn --------------------------------------------------------------------------

    async def _run(self, call: VoiceCall, audio: _CallAudio, turn: _Turn,
                   start_agent: Callable[[Callable[[dict], None]], Awaitable[dict]] | None, *,
                   fillers: bool, scripted: list[str] | None = None) -> dict | None:
        audio.turn = turn
        speech = audio.tts or self.tts
        track_live = hasattr(speech, "_live")
        if track_live:
            speech._live += 1
        speaker = asyncio.create_task(self._speak_loop(call, audio, turn))
        timer = asyncio.create_task(self._filler_timer(call, audio, turn)) if fillers else None

        def on_event(event: dict) -> None:
            if turn.interrupted:
                return
            if event["type"] == "tool_planned":
                turn.tool_announced = True
                if event.get("name") in _UNSAFE_CANCEL_TOOLS:
                    turn.unsafe_to_cancel = True
                call.bus.publish("tool.call", turn_id=turn.turn_id, name=event["name"], status="planned")
                if fillers and not turn.queued_any and event["name"] in TOOL_KINDS \
                        and TOOL_KINDS[event["name"]] is None:
                    return                  # a transfer: the agent announces it itself
                if fillers and not turn.queued_any:
                    self._filler(call, audio, turn, kind=TOOL_KINDS.get(event["name"]))
            elif event["type"] == "sentence":
                self._enqueue(turn, event["text"], "content")
            elif event["type"] == "final":
                turn.response = event["response"]

        receipt = None
        try:
            try:
                if scripted:
                    for line in scripted:
                        self._enqueue(turn, line, "content")
                if start_agent is not None:
                    turn.agent_task = asyncio.create_task(start_agent(on_event))
                    try:
                        receipt = await turn.agent_task
                    except asyncio.CancelledError:
                        if not turn.interrupted:
                            raise
            finally:
                if timer:
                    timer.cancel()
            if not turn.interrupted and start_agent is not None:
                self._speak_unstreamed_rest(audio, turn, receipt)
            turn.queue.put_nowait(None)
            await speaker
            return receipt
        finally:
            if track_live:
                speech._live -= 1

    def _speak_unstreamed_rest(self, audio: _CallAudio, turn: _Turn, receipt: dict | None) -> None:
        """A reply that did not stream (fallback model) or stopped mid-way, and failures."""
        response = turn.response
        reply = (receipt or {}).get("agent_message") or {}
        text = reply.get("content") or (response.reply if response is not None else None)
        status = (receipt or {}).get("status")
        if text:
            said = " ".join(turn.content_text)
            rest = text[len(said):].strip() if said and text.startswith(said) else (None if said else text)
            if rest:
                splitter = SentenceSplitter()
                for sentence in [*splitter.feed(rest + " "), splitter.flush()]:
                    if sentence:
                        self._enqueue(turn, sentence, "content")
        elif status == "failed" and not turn.content_any:
            index = audio.turns % len(FAILURE_FRAMES)
            self._enqueue(turn, FAILURE_FRAMES[index].format(who=audio.who), "content")

    def _enqueue(self, turn: _Turn, text: str, kind: str) -> None:
        if kind == "content":
            # Real content has arrived: drop any unplayed filler still waiting in the queue so it never delays the answer.
            kept = []
            while not turn.queue.empty():
                queued = turn.queue.get_nowait()
                if queued is None or queued[2] != "filler":
                    kept.append(queued)
            for queued in kept:
                turn.queue.put_nowait(queued)
            turn.content_any = True
            turn.content_text.append(text)
        else:
            turn.fillers_queued += 1
        turn.seq += 1
        turn.queued_any = True
        turn.queue.put_nowait((turn.seq, text, kind))

    def _filler(self, call: VoiceCall, audio: _CallAudio, turn: _Turn, *, kind: str | None = None,
                long_wait: bool = False, brief_ack: bool = False) -> None:
        # Title only, no name and no product: the line is then one of a fixed set, already synthesized.
        line = call.filler.compose(FillerContext(transcript=turn.transcript, who=address_title(audio.who),
                                                 kind=kind), long_wait=long_wait, brief_ack=brief_ack)
        if line:
            self._enqueue(turn, line, "filler")

    async def _sleep_until(self, seconds: float, turn: _Turn) -> None:
        deadline = self.clock() + max(0.0, seconds)
        while not turn.content_any and not turn.interrupted:
            remaining = deadline - self.clock()
            if remaining <= 0:
                return
            await asyncio.sleep(min(0.01, remaining))

    async def _filler_timer(self, call: VoiceCall, audio: _CallAudio, turn: _Turn) -> None:
        cfg = self.config.filler
        conversational = is_conversational_turn(turn.transcript)
        raw_conv = getattr(cfg, "conversational_after_ms", cfg.first_after_ms)
        conv_wait_ms = max(cfg.first_after_ms, min(raw_conv, cfg.first_after_ms * 2))
        first_wait_ms = conv_wait_ms if conversational else cfg.first_after_ms
        # Clamp against speech_end so even a slow 1.1 s VAD commit triggers the cached filler well inside 2.5 s TTFA.
        if cfg.first_after_ms >= 300 and "speech_end" in turn.clock.marks:
            elapsed_ms = (self.clock() - turn.clock.marks["speech_end"]) * 1000
            budget_left_ms = max(250.0, 2050.0 - elapsed_ms)
            first_wait_ms = min(first_wait_ms, round(budget_left_ms))
        await self._sleep_until(first_wait_ms / 1000, turn)
        if not turn.queued_any and not turn.interrupted and not turn.content_any:
            if conversational and not turn.tool_announced:
                self._filler(call, audio, turn, brief_ack=True)
            else:
                self._filler(call, audio, turn, kind="generic")      # no tool announced: it must not claim a job
        if conversational and not turn.tool_announced:
            while not turn.content_any and not turn.interrupted and not turn.tool_announced:
                await asyncio.sleep(0.05)
            if turn.content_any or turn.interrupted:
                return
        max_per_turn = max(1, int(getattr(cfg, "max_per_turn", 3)))
        while not turn.content_any and not turn.interrupted and turn.fillers_queued < max_per_turn:
            # Wait until the previous filler has actually finished synthesizing and playing on the sink before counting dead air.
            while not turn.content_any and not turn.interrupted and (
                turn.playing_now or not turn.queue.empty() or bool(turn.upcoming) or (audio.sent_ms - audio.sink.position_ms()) > 50
            ):
                await asyncio.sleep(0.005)
            await self._sleep_until(cfg.repeat_every_ms / 1000, turn)
            if not turn.content_any and not turn.interrupted and turn.fillers_queued < max_per_turn:
                self._filler(call, audio, turn, long_wait=True)

    def _repeat_line(self, audio: _CallAudio) -> str:
        step = min(audio.repeats, len(REPEAT_FRAMES) - 1)
        variants = REPEAT_FRAMES[step]
        audio.repeats += 1
        return variants[(audio.turns + audio.repeats) % len(variants)].format(who=audio.who)

    async def _speak_loop(self, call: VoiceCall, audio: _CallAudio, turn: _Turn) -> None:
        """Play the turn's sentences in order. The next sentence is synthesized while the current one plays."""
        item = await turn.queue.get()
        if item is not None:
            turn.upcoming.append(item)
        synth = self._begin(audio, turn, item)
        while item is not None and not turn.cancel.is_set():
            getter = asyncio.ensure_future(turn.queue.get())
            ahead: list = []
            claimed = False

            def on_next(done: asyncio.Future) -> None:
                nonlocal claimed
                if claimed or done.cancelled() or done.exception() is not None:
                    return
                claimed = True
                nxt = done.result()
                if nxt is not None:
                    turn.upcoming.append(nxt)         # even after a barge-in: it was taken off the queue, so it is unheard
                    if not turn.cancel.is_set():
                        ahead.append(self._begin(audio, turn, nxt))

            getter.add_done_callback(on_next)
            try:
                await self._play_sentence(call, audio, turn, item, synth)
                item = await getter
            finally:
                getter.remove_done_callback(on_next)
                getter.cancel()
            if not claimed:
                claimed = True
                if item is not None:
                    turn.upcoming.append(item)
                    if not turn.cancel.is_set():
                        ahead.append(self._begin(audio, turn, item))
            synth = ahead[0] if ahead else None
        for pending in ([synth] if synth else []):
            pending.cancel()

    def _begin(self, audio: _CallAudio, turn: _Turn, item) -> "_Synth | None":
        if item is None:
            return None
        text, kind = item[1], item[2]
        spoken = to_spoken(text, product_name=self.product_name)
        speech = audio.tts or self.tts
        first_content = (kind == "content" and not turn.content_begun)
        if first_content:
            turn.content_begun = True
        prio = 0 if first_content else 1
        stream = (speech.speak(spoken, role="bot", cancel=turn.cancel, priority=prio)
                  if getattr(speech, "supports_priority", False)
                  else speech.speak(spoken, role="bot", cancel=turn.cancel))
        return _Synth(stream)

    async def _play_sentence(self, call: VoiceCall, audio: _CallAudio, turn: _Turn, item, synth: "_Synth | None") -> None:
        if synth is None and item is not None:
            if turn.cancel.is_set():
                return
            synth = self._begin(audio, turn, item)
        if synth is None:
            LOGGER.error("missing TTS synthesizer for sentence in %s", turn.turn_id)
            return
        seq, text, kind = item
        turn.playing_now = True
        try:
            await self._play_sentence_inner(call, audio, turn, seq, text, kind, item, synth)
        finally:
            turn.playing_now = False

    async def _play_sentence_inner(self, call: VoiceCall, audio: _CallAudio, turn: _Turn, seq: int, text: str, kind: str, item, synth: "_Synth") -> None:
        # The sentence was synthesized ahead, but it is not sent (nor shown as spoken) until the one before is
        # nearly played: what is queued in the sink is lost on a barge-in, and "heard" must stay truthful.
        while audio.sent_ms - audio.sink.position_ms() > self.config.tts.lead_ms and not turn.cancel.is_set():
            await asyncio.sleep(0.02)
        if turn.cancel.is_set():
            synth.cancel()
            return
        if item in turn.upcoming:
            turn.upcoming.remove(item)
        if kind == "content":
            learned = learn_address(text)
            if learned:
                audio.who = learned
        spoken = to_spoken(text, product_name=self.product_name)
        speech = audio.tts or self.tts
        if "first_sentence_cached" not in turn.clock.extra:     # does the first line of the turn skip synthesis?
            turn.clock.extra["first_sentence_cached"] = bool(
                hasattr(speech, "__contains__") and ("bot", spoken) in speech)
        turn.clock.sentence(kind)
        entry = [spoken, audio.sent_ms, 0.0]
        turn.played.append(entry)
        audio.recent.append(spoken)
        started = False
        # Audio of the previous sentence still waiting to play covers the start of this one: no head start needed.
        queued = audio.sent_ms - audio.sink.position_ms()
        lead = self._lead_for(
            spoken,
            speech,
            heard_any=turn.heard_any,
            first_content=(kind == "content" and not turn.heard_content),
        )
        buffer = PlayoutBuffer(0 if queued >= lead / 2 else lead)
        try:
            async for raw in synth.chunks():
                turn.clock.mark("tts_first_chunk")
                for chunk in buffer.feed(raw):
                    started = await self._send(call, audio, turn, entry, chunk, seq, kind, started, text)
                if turn.cancel.is_set():
                    break
            if not turn.cancel.is_set():
                for chunk in buffer.finish():
                    started = await self._send(call, audio, turn, entry, chunk, seq, kind, started, text)
        except Exception:  # noqa: BLE001 - one sentence failing must not kill the call
            LOGGER.exception("TTS failed for sentence %s of %s", seq, turn.turn_id)
        finally:
            synth.cancel()
        self._learn_speed(synth, spoken)
        if synth.complete and synth.last_at is not None and synth.audio_ms:
            made_ms = (synth.last_at - synth.created_at) * 1000
            LOGGER.info("sentence %s of %s: %d chars, %d ms of audio, made in %d ms (x%.2f), first chunk after %d ms, lead %d ms",
                        seq, turn.turn_id, len(spoken), synth.audio_ms, made_ms, made_ms / synth.audio_ms,
                        (synth.first_at - synth.created_at) * 1000, lead)
        if started:
            call.bus.publish("agent.audio", turn_id=turn.turn_id, seq=seq,
                             state="cut" if turn.cancel.is_set() else "end")

    async def _send(self, call, audio, turn, entry, chunk, seq, kind, started, text) -> bool:
        if turn.cancel.is_set():
            return started
        await audio.sink.send(chunk)
        gap = getattr(audio.sink, "last_gap_ms", 0)
        if turn.heard_any and gap >= 40:
            turn.gaps.append(gap)
            LOGGER.warning("voice gap of %d ms in %s (sentence %s: %r)", gap, turn.turn_id, seq, text[:60])
        turn.heard_any = True
        audio.sent_ms += chunk.duration_ms
        entry[2] += chunk.duration_ms
        if not started:
            # The words appear on screen when their sound starts, not while the voice is still being made (that was
            # 1-2 s of text without sound), and a sentence cut before any sound never appears.
            if kind == "content":
                turn.heard_content = True
            call.bus.publish("agent.sentence", turn_id=turn.turn_id, seq=seq, speaker="bot", kind=kind, text=text)
            turn.clock.audio_started(kind)
            call.bus.publish("agent.audio", turn_id=turn.turn_id, seq=seq, state="start")
            if call.state == "thinking":
                call.transition("speaking")
        return True

    async def _after_turn(self, call: VoiceCall, audio: _CallAudio) -> None:
        """Wait for the turn's audio to finish playing, report latency, move the call on."""
        turn = audio.turn
        drained = asyncio.ensure_future(audio.sink.drained())
        cancelled = asyncio.ensure_future(turn.cancel.wait())
        await asyncio.wait([drained, cancelled], return_when=asyncio.FIRST_COMPLETED)
        for task in (drained, cancelled):
            task.cancel()
        if turn.interrupted:
            return
        turn.clock.extra["voice_gaps_ms"] = list(turn.gaps)
        trace = turn.clock.to_trace()
        call.bus.publish("latency.turn", turn_id=turn.turn_id, ttfa_ms=trace["ttfa_ms"],
                         ttfa_content_ms=trace["ttfa_content_ms"], voice=trace["voice"])
        conversation = await self.chat.get_conversation(call.conversation_id)
        if conversation["owner_type"] == "queue" and call.state in ("greeting", "thinking", "speaking", "listening"):
            call.bus.publish("handoff", handoff_id=conversation["handoff_id"], reason="agent_transfer")
            call.transition("handoff_pending")
        elif call.state in ("greeting", "thinking", "speaking"):
            call.transition("listening")

    def _audio(self, call: VoiceCall) -> _CallAudio:
        audio = self._calls.get(call.call_id)
        if audio is None:
            raise KeyError(f"call {call.call_id} has no audio sink attached")
        return audio
