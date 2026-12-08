"""Turn coordinator of a voice call: a committed customer turn in, ordered audio out (design §4.2, §7.5).

For each turn the bridge runs the agent through :class:`ChatService` (so a call is persisted like a
chat), and turns what it says into audio:

* a model-requested tool about to run may get one short line naming the task before the answer;
* each agent sentence → Vietnamese text normalization → TTS behind a lead buffer → the sink;
  sentences play in order, the next one is synthesized while the previous one plays;
* a barge-in stops TTS, flushes what the customer has not heard and reports heard/unheard. The
  agent turn itself is not cancelled (L4 is not in yet): it finishes in the background, unheard.

Audio transport is behind :class:`AudioSink` (WebRTC in the pipeline, a fake in tests).
"""
from __future__ import annotations

import asyncio
import logging
from math import inf
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Protocol

from ecommerce_callcenter_agent.agent.persona import explicit_self_reference
from ecommerce_callcenter_agent.agent.streaming import SentenceSplitter

from .barge_in import split_heard
from .call import VoiceCall
from .config import VoiceConfig
from .filler import CHECK_WAIT_LINE, FAILURE_FRAMES, REPEAT_FRAMES, pre_tool_wait_line, wait_line
from .metrics import TurnClock
from .tts import AudioChunk, PlayoutBuffer
from .tts_text import to_spoken

LOGGER = logging.getLogger(__name__)
PLAYBACK_LOGGER = logging.getLogger("uvicorn.error")
_MIN_TOOL_WAIT_S = 1.2
_PRE_TOOL_WAIT = ""

_UNSAFE_CANCEL_TOOLS = frozenset({
    "order.create", "order.update", "schedule.callback", "crm.register_customer", "handoff.transfer",
})

DEFAULT_ADDRESS = "mình"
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

    async def chunks(self, *, wait_until: float | None = None) -> AsyncIterator[AudioChunk | None]:
        """Yield one timeout marker if playout is still waiting at the given deadline."""
        while True:
            if wait_until is None:
                item = await self._chunks.get()
            else:
                try:
                    remaining = wait_until - time.perf_counter()
                    if remaining <= 0:
                        raise TimeoutError
                    async with asyncio.timeout(remaining):
                        item = await self._chunks.get()
                except TimeoutError:
                    wait_until = None
                    yield None
                    continue
            if item is _END:
                return
            if isinstance(item, Exception):
                raise item
            yield item

    @property
    def backlog_ms(self) -> float:
        """Audio made and not taken yet."""
        return sum(c.duration_ms for c in list(self._chunks._queue) if not isinstance(c, (Exception, type(_END))))

    @property
    def rtf(self) -> float | None:
        audio_after_first = self.audio_ms - self.first_ms
        if self.first_at is None or self.last_at is None or audio_after_first < 240:
            return None
        return (self.last_at - self.first_at) * 1000 / audio_after_first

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
    published_seq: int = 0
    queued_any: bool = False
    content_text: list[str] = field(default_factory=list)
    interrupted: bool = False
    #: sentences taken off ``queue`` (being synthesized, or waiting for the one before) and not spoken yet;
    #: ``interrupt`` reports them as unheard
    upcoming: list = field(default_factory=list)
    response: Any = None
    #: Gaps (ms) in the voice after the turn's first sound: the track had run dry when the next audio came.
    gaps: list[int] = field(default_factory=list)
    underruns: list[int] = field(default_factory=list)
    sentence_ready_at: dict[int, float] = field(default_factory=dict)
    sentence_timings: dict[int, dict] = field(default_factory=dict)
    wait_tools: dict[str, tuple[str, float]] = field(default_factory=dict)
    wait_tool_id: str | None = None
    suppress_wait: bool = False
    heard_any: bool = False
    heard_content: bool = False
    content_begun: bool = False
    unsafe_to_cancel: bool = False
    agent_task: asyncio.Task | None = None

    @property
    def filler_blocked(self) -> bool:
        return (self.suppress_wait or self.wait_tool_id not in self.wait_tools
                or self.heard_any or (bool(self.content_text) and self.wait_tool_id != _PRE_TOOL_WAIT))

    def next_published_seq(self) -> int:
        self.published_seq += 1
        return self.published_seq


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
    last_wait_line: str | None = None


def learn_address(text: str) -> str | None:
    """How the agent addresses the customer in ``text`` ("chị Hoa", "anh"), if it says so."""
    for match in _ADDRESS.finditer(text):
        title, name = match.group(1).lower(), match.group(2)
        if title == "anh" and re.match(r"\s*[/ ]?\s*chị\b", text[match.end(1):], re.IGNORECASE):
            return None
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
        #: The speaking rate estimates how much audio is left to synthesize.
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

    def suppress_wait_audio(self, call: VoiceCall) -> None:
        audio = self._calls.get(call.call_id)
        if audio is not None and audio.turn is not None:
            audio.turn.suppress_wait = True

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
        if garbage and not bot_answers:
            return None
        if bot_answers and call.state != "thinking":
            call.transition("thinking")
        if garbage:
            line = self._repeat_line(audio)
            receipt = await self._run(call, audio, turn, None, fillers=False, scripted=[line])
        else:
            audio.repeats = 0
            title = explicit_self_reference(transcript)
            if title:
                audio.who = title
            receipt = await self._run(call, audio, turn, lambda on_event: self.chat.voice_turn(
                call.conversation_id, client_message_id=turn.turn_id, content=transcript,
                on_event=on_event), fillers=bot_answers)
        if audio.turn is turn and not turn.interrupted:
            await self._after_turn(call, audio)
        call.turns.append(clock)
        return receipt

    def _lead_for(self, spoken: str, synth: _Synth, *, queued_ms: float = 0) -> float:
        """Use this sentence's measured delivery rate before starting it."""
        if synth.complete:
            return 0
        rtf = synth.rtf
        if rtf is None or rtf > 1.25:
            return inf
        tts = self.config.tts
        estimated_ms = max(synth.audio_ms, len(spoken) / max(self._chars_per_ms, 0.005))
        chunk_ms = tts.max_chunk_frames * 80
        deficit_ms = estimated_ms * max(0.0, 1 - 1 / max(rtf, 1.0))
        lead = max(tts.lead_ms, chunk_ms * max(rtf, 1.0) + deficit_ms + 150)
        # A latency cap cannot make a slow producer sustainable. Wait at the sentence boundary.
        if lead > tts.max_lead_ms:
            return inf
        return max(0, lead - max(0, queued_ms))

    async def say_as_staff(self, call: VoiceCall, text: str) -> None:
        """Read a typed staff reply using the same rate-aware startup guard as bot speech."""
        audio = self._audio(call)
        spoken = to_spoken(text, product_name=self.product_name)
        speech = audio.tts or self.tts
        synth = _Synth(speech.speak(spoken, role="staff"))
        buffer = PlayoutBuffer(inf)
        try:
            async for raw in synth.chunks():
                for chunk in buffer.feed(raw, lead_ms=self._lead_for(spoken, synth)):
                    await audio.sink.send(chunk)
                    audio.sent_ms += chunk.duration_ms
            for chunk in buffer.finish():
                await audio.sink.send(chunk)
                audio.sent_ms += chunk.duration_ms
        finally:
            synth.cancel()
        if synth.audio_ms:
            await audio.sink.drained()

    async def stop_for_staff(self, call: VoiceCall) -> None:
        audio = self._audio(call)
        if audio.turn is not None:
            audio.turn.interrupted = True
            audio.turn.cancel.set()
            audio.turn.queue.put_nowait(None)
        await audio.sink.flush()
        audio.sent_ms = audio.sink.position_ms()
        if call.active:
            call.bus.publish("flush")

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
        delayed_filler: asyncio.Task | None = None
        stock_read = False

        async def play_wait_line(tool_id: str, line: str, due: float) -> None:
            await asyncio.sleep(max(0, due - time.perf_counter()))
            if (not call.active or turn.queued_any or turn.suppress_wait or turn.cancel.is_set()
                    or tool_id not in turn.wait_tools or turn.agent_task.done()):
                return
            spoken = to_spoken(line, product_name=self.product_name)
            if not hasattr(speech, "__contains__") or ("bot", spoken) in speech:
                turn.wait_tool_id = tool_id
                self._enqueue(turn, line, "filler")

        def schedule_wait_line() -> None:
            nonlocal delayed_filler
            if delayed_filler is not None:
                delayed_filler.cancel()
            if not fillers or turn.queued_any or turn.suppress_wait or not turn.wait_tools:
                return
            tool_id, (line, due) = min(turn.wait_tools.items(), key=lambda item: item[1][1])
            delayed_filler = asyncio.create_task(play_wait_line(tool_id, line, due))

        def on_event(event: dict) -> None:
            nonlocal stock_read
            if turn.interrupted:
                return
            if event["type"] == "tool_planned":
                if event.get("name") in _UNSAFE_CANCEL_TOOLS:
                    turn.unsafe_to_cancel = True
                    if turn.wait_tools.pop(_PRE_TOOL_WAIT, None) is not None:
                        schedule_wait_line()
                call.bus.publish("tool.call", turn_id=turn.turn_id, name=event["name"], status="planned")
                origin = event.get("origin")
                if origin == "voice_inventory":
                    stock_read = True
                if fillers and not turn.queued_any and not turn.suppress_wait and (tool_id := event.get("tool_id")):
                    line = wait_line(turn.transcript, event["name"], sku=event.get("sku"),
                                     origin=origin, previous=audio.last_wait_line)
                    if line:
                        now = time.perf_counter()
                        since_commit = turn.clock.marks.get("turn_commit", now)
                        due = max(since_commit + self.config.filler.first_after_ms / 1000, now + _MIN_TOOL_WAIT_S)
                        turn.wait_tools[tool_id] = (line, due)
                        schedule_wait_line()
            elif event["type"] == "tool_finished":
                if turn.wait_tools.pop(event["tool_id"], None) is not None:
                    schedule_wait_line()
            elif event["type"] == "sentence":
                self._enqueue(turn, event["text"], "content")
            elif event["type"] == "reply_ready" and stock_read and not turn.content_text:
                self._enqueue_rest(turn, event.get("reply"))
            elif event["type"] == "final":
                turn.response = event["response"]

        receipt = None
        try:
            if scripted:
                for line in scripted:
                    self._enqueue(turn, line, "content")
            if start_agent is not None:
                turn.agent_task = asyncio.create_task(start_agent(on_event))
                if fillers and self.config.filler.pre_tool_after_ms > 0:
                    line = pre_tool_wait_line(turn.transcript)
                    if line:
                        if line == audio.last_wait_line:
                            line = CHECK_WAIT_LINE
                        due = turn.clock.marks["turn_commit"] + self.config.filler.pre_tool_after_ms / 1000
                        turn.wait_tools[_PRE_TOOL_WAIT] = (line, due)
                        schedule_wait_line()
                try:
                    receipt = await turn.agent_task
                except asyncio.CancelledError:
                    if not turn.interrupted:
                        raise
            if start_agent is not None and call.state in ("greeting", "thinking", "speaking", "listening"):
                conversation = await self.chat.get_conversation(call.conversation_id)
                if conversation["owner_type"] == "queue" and conversation["handoff_id"]:
                    handoff = None
                    get_handoff = getattr(self.chat, "get_handoff", None)
                    if callable(get_handoff):
                        try:
                            handoff = await get_handoff(conversation["handoff_id"])
                        except Exception:  # noqa: BLE001
                            handoff = None
                    brief_snap = (handoff or {}).get("brief_snapshot") if isinstance(handoff, dict) else None
                    reason = (brief_snap.get("escalation_reason") if isinstance(brief_snap, dict) else None) or None
                    call.wait_for_staff(conversation["handoff_id"], reason=reason, handoff=handoff)
                    get_context = getattr(self.chat, "get_staff_context", None)
                    if callable(get_context):
                        try:
                            refreshed = await get_context(call.conversation_id)
                        except Exception:  # noqa: BLE001
                            refreshed = None
                        if isinstance(refreshed, dict):
                            call.bus.publish("brief.ready", latency_ms=0, brief=refreshed)
            if not turn.interrupted and start_agent is not None:
                self._speak_unstreamed_rest(audio, turn, receipt)
            turn.queue.put_nowait(None)
            await speaker
            return receipt
        finally:
            if delayed_filler is not None:
                delayed_filler.cancel()
            if not speaker.done():
                turn.cancel.set()
                speaker.cancel()
                await asyncio.gather(speaker, return_exceptions=True)
            if track_live:
                speech._live -= 1

    def _speak_unstreamed_rest(self, audio: _CallAudio, turn: _Turn, receipt: dict | None) -> None:
        """A reply that did not stream (fallback model) or stopped mid-way, and failures."""
        response = turn.response
        reply = (receipt or {}).get("agent_message") or {}
        # The runtime has already rendered the reply for the customer. The stored receipt
        # can still contain vault tokens, which must not be read out by TTS.
        text = (response.reply if response is not None else None) or reply.get("content")
        status = (receipt or {}).get("status")
        if text:
            self._enqueue_rest(turn, text)
        elif status == "failed" and not turn.content_text:
            index = audio.turns % len(FAILURE_FRAMES)
            self._enqueue(turn, FAILURE_FRAMES[index].format(who=audio.who), "content")

    def _enqueue_rest(self, turn: _Turn, text: str | None) -> None:
        if text:
            said = " ".join(turn.content_text)
            rest = text[len(said):].strip() if said and text.startswith(said) else (None if said else text)
            if rest:
                splitter = SentenceSplitter()
                for sentence in [*splitter.feed(rest + " "), splitter.flush()]:
                    if sentence:
                        self._enqueue(turn, sentence, "content")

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
            turn.content_text.append(text)
        turn.seq += 1
        turn.queued_any = True
        turn.sentence_ready_at[turn.seq] = time.perf_counter()
        turn.queue.put_nowait((turn.seq, text, kind))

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
            except BaseException:
                if synth is not None:
                    synth.cancel()
                for pending in ahead:
                    pending.cancel()
                raise
            finally:
                getter.remove_done_callback(on_next)
                if getter.cancel():
                    await asyncio.gather(getter, return_exceptions=True)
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
        if item is not None and getattr(audio.tts or self.tts, "text_only", False) is True:
            if synth is not None:
                synth.cancel()
            if item in turn.upcoming:
                turn.upcoming.remove(item)
            _, text, kind = item
            if not turn.cancel.is_set() and (kind != "filler" or not turn.filler_blocked):
                turn.clock.sentence(kind)
                call.bus.publish("agent.sentence", turn_id=turn.turn_id, seq=turn.next_published_seq(),
                                 speaker="bot", kind=kind, text=text)
            return
        if synth is None and item is not None:
            if turn.cancel.is_set():
                return
            synth = self._begin(audio, turn, item)
        if synth is None:
            LOGGER.error("missing TTS synthesizer for sentence in %s", turn.turn_id)
            return
        seq, text, kind = item
        await self._play_sentence_inner(call, audio, turn, seq, text, kind, item, synth)

    async def _play_sentence_inner(self, call: VoiceCall, audio: _CallAudio, turn: _Turn, seq: int, text: str, kind: str, item, synth: "_Synth") -> None:
        # The sentence was synthesized ahead, but it is not sent (nor shown as spoken) until the one before is
        # nearly played: what is queued in the sink is lost on a barge-in, and "heard" must stay truthful.
        while audio.sent_ms - audio.sink.position_ms() > self.config.tts.lead_ms and not turn.cancel.is_set():
            await asyncio.sleep(0.02)
        if turn.cancel.is_set():
            synth.cancel()
            return
        if kind == "filler" and turn.filler_blocked:
            synth.cancel()
            if item in turn.upcoming:
                turn.upcoming.remove(item)
            return
        if kind == "content":
            learned = learn_address(text)
            if learned:
                audio.who = learned
        spoken = to_spoken(text, product_name=self.product_name)
        speech = audio.tts or self.tts
        cached = hasattr(speech, "__contains__") and ("bot", spoken) in speech
        ready_at = turn.sentence_ready_at[seq]
        speech_end = turn.clock.marks.get("speech_end", ready_at)
        timing = turn.sentence_timings[seq] = {
            "kind": kind, "cached": cached,
            "text_ready_ms": round((ready_at - speech_end) * 1000),
            "tts_requested_ms": round((synth.created_at - speech_end) * 1000),
        }
        entry = [spoken, audio.sent_ms, 0.0]
        started = False
        recovering = False
        failed = False
        lead = 0 if cached else inf
        buffer = PlayoutBuffer(lead)
        wait_line_due = turn.wait_tools.get(_PRE_TOOL_WAIT) if kind == "content" and not turn.heard_any else None
        try:
            async for raw in synth.chunks(wait_until=wait_line_due[1] if wait_line_due else None):
                if turn.cancel.is_set():
                    break
                if raw is None:
                    # Content is already being synthesized. Use the cached acknowledgement
                    # on this same playback loop so it cannot overlap the answer.
                    current_wait = turn.wait_tools.get(_PRE_TOOL_WAIT)
                    if call.active and not started and not synth.complete and not turn.suppress_wait and current_wait:
                        line, _ = current_wait
                        spoken_line = to_spoken(line, product_name=self.product_name)
                        if not hasattr(speech, "__contains__") or ("bot", spoken_line) in speech:
                            turn.wait_tool_id = _PRE_TOOL_WAIT
                            turn.seq += 1
                            turn.sentence_ready_at[turn.seq] = time.perf_counter()
                            await self._play_sentence(call, audio, turn, (turn.seq, line, "filler"), None)
                    continue
                if kind == "filler" and not started and turn.filler_blocked:
                    return
                if "first_chunk_ready_ms" not in timing:
                    timing["first_chunk_ready_ms"] = round((synth.first_at - speech_end) * 1000)
                    worker_started = raw.synthesis_started_at
                    if not cached and worker_started is not None and worker_started >= synth.created_at:
                        timing["tts_worker_started_ms"] = round((worker_started - speech_end) * 1000)
                if started and not recovering and not synth.complete and getattr(audio.sink, "starved", False):
                    # A slowdown after streaming began gets one pause, followed by the complete tail.
                    recovering = True
                    buffer = PlayoutBuffer(inf)
                if not started and not cached:
                    queued_ms = audio.sent_ms - audio.sink.position_ms()
                    lead = self._lead_for(spoken, synth, queued_ms=queued_ms)
                for chunk in buffer.feed(raw, lead_ms=None if recovering else lead):
                    started = await self._send(call, audio, turn, entry, chunk, item, started, synth)
                if turn.cancel.is_set():
                    break
            if not turn.cancel.is_set() and (kind != "filler" or started or not turn.filler_blocked):
                for chunk in buffer.finish():
                    started = await self._send(call, audio, turn, entry, chunk, item, started, synth)
        except Exception:  # noqa: BLE001 - one sentence failing must not kill the call
            LOGGER.exception("TTS failed for sentence %s of %s", seq, turn.turn_id)
            failed = True
        finally:
            synth.cancel()
            if item in turn.upcoming:
                turn.upcoming.remove(item)
        if kind == "content" and not turn.cancel.is_set() and (failed or not started):
            timing["audio_failed"] = True
            turn.clock.sentence(kind, at=ready_at)
            if not started:
                timing["seq"] = turn.next_published_seq()
            call.bus.publish("agent.audio_error", turn_id=turn.turn_id, seq=timing["seq"], text=text, started=started)
        if synth.complete and synth.audio_ms >= 1500 and not cached:
            self._chars_per_ms = 0.5 * self._chars_per_ms + 0.5 * (len(spoken) / synth.audio_ms)
        if synth.complete and synth.last_at is not None and synth.audio_ms:
            made_ms = (synth.last_at - synth.created_at) * 1000
            LOGGER.info("sentence %s of %s: %d chars, %d ms of audio, made in %d ms (x%.2f), first chunk after %d ms, lead %s",
                        seq, turn.turn_id, len(spoken), synth.audio_ms, made_ms, made_ms / synth.audio_ms,
                        (synth.first_at - synth.created_at) * 1000, "complete" if lead == inf else round(lead))
        if started:
            call.bus.publish("agent.audio", turn_id=turn.turn_id, seq=timing["seq"],
                             state="cut" if turn.cancel.is_set() else "end")

    async def _send(self, call, audio, turn, entry, chunk, item, started, synth: _Synth) -> bool:
        if turn.cancel.is_set():
            return started
        queued_seq, text, kind = item
        timing = turn.sentence_timings[queued_seq]
        await audio.sink.send(chunk)
        gap = getattr(audio.sink, "last_gap_ms", 0)
        gap_before = gap if turn.heard_any else 0
        if turn.heard_any and gap >= 40:
            turn.gaps.append(gap)
            if started:
                turn.underruns.append(gap)
            LOGGER.warning("voice gap of %d ms in %s (sentence %s: %r)",
                           gap, turn.turn_id, timing.get("seq", turn.published_seq + 1), text[:60])
        turn.heard_any = True
        if not started:
            if item in turn.upcoming:
                turn.upcoming.remove(item)
            entry[1] = audio.sent_ms
            turn.played.append(entry)
        audio.sent_ms += chunk.duration_ms
        entry[2] += chunk.duration_ms
        if not started:
            seq = timing["seq"] = turn.next_published_seq()
            sent_at = time.perf_counter()
            ready_at = turn.sentence_ready_at[queued_seq]
            speech_end = turn.clock.marks.get("speech_end", ready_at)
            turn.clock.sentence(kind, at=ready_at)
            turn.clock.mark("tts_first_chunk", at=synth.first_at)
            turn.clock.extra.setdefault("first_sentence_cached", timing["cached"])
            if kind == "filler":
                audio.last_wait_line = text
            timing.update(audio_sent_ms=round((sent_at - speech_end) * 1000),
                          gap_before_ms=gap_before)
            PLAYBACK_LOGGER.info("Hotline sentence timing: turn=%s %s", turn.turn_id, timing)
            audio.recent.append(entry[0])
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
        if turn.interrupted or not call.active:
            return
        turn.clock.extra["voice_gaps_ms"] = list(turn.gaps)
        turn.clock.extra["voice_underruns_ms"] = list(turn.underruns)
        turn.clock.extra["sentence_timings"] = sorted(
            (timing for timing in turn.sentence_timings.values() if "seq" in timing),
            key=lambda timing: timing["seq"],
        )
        trace = turn.clock.to_trace()
        call.bus.publish("latency.turn", turn_id=turn.turn_id, ttfa_ms=trace["ttfa_ms"],
                         ttfa_content_ms=trace["ttfa_content_ms"], voice=trace["voice"])
        if call.state in ("greeting", "thinking", "speaking"):
            call.transition("listening")

    def _audio(self, call: VoiceCall) -> _CallAudio:
        audio = self._calls.get(call.call_id)
        if audio is None:
            raise KeyError(f"call {call.call_id} has no audio sink attached")
        return audio
