"""Two-way audio of one call: browser microphone ⇄ WebRTC ⇄ turn-taking, STT, agent, TTS (design §4.2, §7.8).

Pipecat's SmallWebRTC connection (aiortc) carries the media and the signalling; everything that
decides what a call does is this project's own code:

    mic 48 kHz ─► 16 kHz ─► TurnManager (VAD, Smart Turn, partial STT) ─► final STT ─► HarnessBridge
            └─► RNNoise ─► 16 kHz ─┘ (the VAD hears this copy; STT hears the original, design §7.1)
    HarnessBridge ─► ZeroTTS ─► WebRtcSink ─► BotVoiceTrack ─► the browser's <audio>

Events go to the softphone and the staff screen over the call's SSE stream, not over the data
channel (one transport for both audiences); the data channel is only the browser's keep-alive.
Heavy work (STT, TTS, Smart Turn, model loading) runs on worker threads, never on the event loop that
also serves chat.
"""
from __future__ import annotations

import asyncio
import ctypes
import fractions
import logging
import sys
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import numpy as np
from aiortc.mediastreams import AudioStreamTrack, MediaStreamError
from av import AudioFrame, AudioResampler

from .backchannel import BackchannelPolicy
from .barge_in import classify, is_backchannel, is_echo, is_explicit_interrupt
from .bridge import HarnessBridge
from .call import VoiceCall
from .config import VoiceConfig
from .metrics import TurnClock
from .phonetics import extract_call_stt_context
from .stt import SttResult, ZipformerSTT
from .turn import Commit, Cue, Dropped, Partial, SmartTurnFn, SpeechStart, TurnManager, VoiceActivity
from .tts import AudioChunk

LOGGER = logging.getLogger(__name__)
STARTUP_LOGGER = logging.getLogger("uvicorn.error")

OUT_RATE = 48000
_OUT_FRAME = OUT_RATE // 50            # 20 ms: what Opus takes
_SPEECH_CONFIRM_MS = 96                # TurnManager reports speech once 3 windows (~100 ms) are voiced

if sys.platform == "win32":
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:  # noqa: BLE001
        pass


# -- outgoing audio ---------------------------------------------------------------------------


class BotVoiceTrack(AudioStreamTrack):
    """The audio the browser plays: queued speech paced out in 20 ms frames, silence in between."""

    def __init__(self) -> None:
        super().__init__()
        self._buffer = bytearray()
        self._overlay = bytearray()              # backchannel: mixed over the speech, never counted as played
        self._overlay_gain = 0.5
        self._pts = 0
        self._started: float | None = None
        self._played = 0                         # samples of speech (not silence) sent so far
        self._empty = asyncio.Event()
        self._empty.set()
        self._dry_at: float | None = None        # when the speech ran out (monotonic), until more is pushed
        #: How long the track had nothing to play just before the last ``push`` (0: it had audio queued).
        self.last_gap_ms = 0

    # -- the sink's side ---------------------------------------------------------------------

    def push(self, pcm: bytes) -> None:
        self.last_gap_ms = round((time.monotonic() - self._dry_at) * 1000) if self._dry_at is not None else 0
        self._dry_at = None
        self._buffer += pcm
        self._empty.clear()

    def push_overlay(self, pcm: bytes, gain: float) -> None:
        self._overlay += pcm
        self._overlay_gain = gain

    def clear(self) -> None:
        """Drop speech that has not gone out yet (a barge-in)."""
        self._buffer.clear()
        self._empty.set()

    @property
    def played_ms(self) -> int:
        return round(self._played * 1000 / OUT_RATE)

    async def wait_empty(self) -> None:
        await self._empty.wait()

    # -- aiortc's side -----------------------------------------------------------------------

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        if self._started is None:
            self._started = time.monotonic()
        else:
            wait = self._started + self._pts / OUT_RATE - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
        take = bytes(self._buffer[:_OUT_FRAME * 2])
        del self._buffer[:_OUT_FRAME * 2]
        if not take and self._played and self._dry_at is None:
            self._dry_at = time.monotonic()
        if not self._buffer:
            self._empty.set()
        self._played += len(take) // 2
        samples = np.zeros(_OUT_FRAME, np.int16)
        samples[:len(take) // 2] = np.frombuffer(take, dtype="<i2")
        if self._overlay:
            side = bytes(self._overlay[:_OUT_FRAME * 2])
            del self._overlay[:_OUT_FRAME * 2]
            mixed = samples[:len(side) // 2].astype(np.int32) + (
                np.frombuffer(side, dtype="<i2").astype(np.float32) * self._overlay_gain).astype(np.int32)
            samples[:len(side) // 2] = np.clip(mixed, -32768, 32767)
        frame = AudioFrame.from_ndarray(samples[None, :], format="s16", layout="mono")
        frame.sample_rate = OUT_RATE
        frame.pts = self._pts
        frame.time_base = fractions.Fraction(1, OUT_RATE)
        self._pts += _OUT_FRAME
        return frame


class WebRtcSink:
    """:class:`AudioSink` over a :class:`BotVoiceTrack`."""

    def __init__(self, track: BotVoiceTrack, playout_delay_ms: int) -> None:
        self.track = track
        self.playout_delay_ms = playout_delay_ms

    async def send(self, chunk: AudioChunk) -> None:
        pcm = chunk.pcm
        if chunk.sample_rate != OUT_RATE:
            from math import gcd

            from scipy.signal import resample_poly

            divisor = gcd(OUT_RATE, chunk.sample_rate)
            samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
            samples = resample_poly(samples, OUT_RATE // divisor, chunk.sample_rate // divisor)
            pcm = np.clip(samples, -32768, 32767).astype("<i2").tobytes()
        self.track.push(pcm)

    async def flush(self) -> None:
        self.track.clear()

    def position_ms(self) -> int:
        return self.track.played_ms

    @property
    def starved(self) -> bool:
        """The outbound track has already emitted a frame without speech."""
        return self.track._dry_at is not None

    @property
    def last_gap_ms(self) -> int:
        """How long nothing was playing just before the chunk that was sent last."""
        return self.track.last_gap_ms

    async def drained(self) -> None:
        await self.track.wait_empty()
        await asyncio.sleep(self.playout_delay_ms / 1000)


def _pcm48(chunks: list[AudioChunk]) -> bytes:
    """Synthesized chunks as one 48 kHz 16-bit mono clip."""
    out = []
    for chunk in chunks:
        samples = np.frombuffer(chunk.pcm, dtype="<i2")
        if chunk.sample_rate != OUT_RATE:
            from math import gcd

            from scipy.signal import resample_poly

            divisor = gcd(OUT_RATE, chunk.sample_rate)
            samples = np.clip(resample_poly(samples.astype(np.float32), OUT_RATE // divisor,
                                            chunk.sample_rate // divisor), -32768, 32767).astype("<i2")
        out.append(samples)
    return np.concatenate(out).astype("<i2").tobytes() if out else b""


# -- incoming audio ---------------------------------------------------------------------------


class Downsampler:
    """Streaming 48 kHz mono int16 → 16 kHz (PyAV's resampler keeps its filter state between calls)."""

    def __init__(self) -> None:
        self._resampler = AudioResampler(format="s16", layout="mono", rate=16000)

    def push(self, samples: np.ndarray) -> np.ndarray:
        samples = np.asarray(samples, np.int16).reshape(-1)
        if not len(samples):
            return np.zeros(0, np.int16)
        frame = AudioFrame.from_ndarray(samples[None, :], format="s16", layout="mono")
        frame.sample_rate = OUT_RATE
        out = [f.to_ndarray().reshape(-1) for f in self._resampler.resample(frame)]
        return np.concatenate(out).astype(np.int16) if out else np.zeros(0, np.int16)


def _to_mono_resampler() -> AudioResampler:
    """Any layout/rate of a browser frame → 48 kHz mono 16-bit."""
    return AudioResampler(format="s16", layout="mono", rate=OUT_RATE)


class _Aligned:
    """Two sample streams that may be delivered in different amounts (the denoiser holds a partial
    frame back); ``take`` returns only what both have, so ``TurnManager`` gets equal lengths."""

    def __init__(self) -> None:
        self._a = np.zeros(0, np.int16)
        self._b = np.zeros(0, np.int16)

    def push(self, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        self._a = np.concatenate([self._a, a])
        self._b = np.concatenate([self._b, b])
        n = min(len(self._a), len(self._b))
        out = self._a[:n], self._b[:n]
        self._a, self._b = self._a[n:], self._b[n:]
        return out


# -- shared models ----------------------------------------------------------------------------


@dataclass
class AudioEngine:
    """The heavy, shared parts: one STT model and one TTS model for every call (design §4.2)."""

    stt: ZipformerSTT
    tts: Any                                        # SpeechSynth
    smart_turn: SmartTurnFn | None
    vad_factory: Callable[[], VoiceActivity]
    denoiser_factory: Callable[[], Any] | None = None
    closer: Callable[[], None] | None = None

    def close(self) -> None:
        self.stt.close()
        if self.closer:
            self.closer()


async def load_audio_engine(config: VoiceConfig) -> AudioEngine:
    """Load the configured STT, ZeroTTS and Smart Turn."""
    from .denoise import Denoiser
    from .dependencies import check_onnx_runtime
    from .itn import Itn, catalog_codes
    from .phonetics import VoiceTranscriptResolver
    from .tts import CachedSpeech, ZeroTTSProvider
    from .turn import SileroActivity, SmartTurnV3

    started = time.monotonic()
    backend = config.stt.backend.lower()
    model_name = config.stt.whisper_model if backend == "whisper" else Path(config.stt.model_dir).name
    STARTUP_LOGGER.info("Hotline STT loading: backend=%s model=%s requested_device=%s",
                        backend, model_name, config.stt.provider)
    # Zipformer may need Sherpa's CUDA libraries loaded before creating Python ORT sessions.
    if backend == "whisper":
        check_onnx_runtime()
    stt = ZipformerSTT(config.stt, corrector=VoiceTranscriptResolver(),
                       normalizer=Itn(codes=catalog_codes()))
    try:
        await stt.load()
        device, _, compute = stt.active_provider.partition(":")
        STARTUP_LOGGER.info("Hotline STT loaded: backend=%s model=%s device=%s compute=%s beam=%s",
                            backend, model_name, device, compute or "default",
                            config.stt.beam_size if backend == "whisper" else "greedy")
        if backend == "zipformer":
            check_onnx_runtime()
        loop = asyncio.get_running_loop()
        smart = await loop.run_in_executor(None, SmartTurnV3)
        await loop.run_in_executor(None, SileroActivity)
        tts = ZeroTTSProvider(config.tts)
        STARTUP_LOGGER.info("Hotline TTS loading: model=%s source=%s", config.tts.repo_id, tts.model_source)
        await tts.load()
        STARTUP_LOGGER.info(
            "Hotline TTS loaded: model=%s source=%s device=cpu threads=%d sample_rate=%d Hz lead_ms=%d voices=%s",
            config.tts.repo_id, tts.model_source, config.tts.num_threads, tts.sample_rate,
            config.tts.lead_ms, ", ".join(f"{role}={voice}" for role, voice in config.tts.voices.items()),
        )
    except BaseException:
        stt.close()
        raise
    from .config import REPO_ROOT

    raw_cache_dir = getattr(config.tts, "cache_dir", "") or ""
    cache_dir = (Path(raw_cache_dir) if Path(raw_cache_dir).is_absolute() else REPO_ROOT / raw_cache_dir) if raw_cache_dir else None
    cache_tag = (f"{config.tts.voices.get('bot', 'bot')}_sr{tts.sample_rate}"
                 f"_f{config.tts.first_chunk_frames}_m{config.tts.max_chunk_frames}")
    if isinstance(tts.model_source, Path):
        cache_tag += f"_{tts.model_source.name}"
    speech = CachedSpeech(tts, cache_dir=cache_dir, cache_tag=cache_tag)
    # In the background. A call waits only for the fillers (the first thing said when the agent is slow); the
    # rarer lines ("nói lại", failures) are made after, and are synthesized on the spot if needed before then.
    include_pre_tool = config.filler.pre_tool_after_ms > 0
    urgent = _stock_lines(urgent_only=True, include_pre_tool=include_pre_tool)
    backchannels = config.backchannel.words

    async def warm_stock_audio() -> None:
        await speech.warm([*urgent, *backchannels, *_stock_lines(include_pre_tool=include_pre_tool)],
                          ready_after=len(urgent) + len(backchannels))
        STARTUP_LOGGER.info("Hotline stock audio warmup complete")

    STARTUP_LOGGER.info("Hotline audio engine ready in %.1f s; warming stock audio in the background",
                        time.monotonic() - started)
    warming = asyncio.create_task(warm_stock_audio())
    return AudioEngine(stt=stt, tts=speech, smart_turn=smart, vad_factory=SileroActivity,
                       denoiser_factory=Denoiser, closer=warming.cancel)


def _stock_lines(*, urgent_only: bool = False, include_pre_tool: bool = False) -> list[str]:
    """Warm fixed lines, starting with the fillers that can open a turn."""
    from .filler import (
        ALTERNATE_STOCK_WAIT_LINE, APOLOGY_FRAMES, CHECK_WAIT_LINE, FAILURE_FRAMES, FRAMES,
        PRE_TOOL_WAIT_LINE, REPEAT_FRAMES, WAIT_LINES,
    )
    from .tts_text import to_spoken

    fillers = (
        [f for group in FRAMES.values() for f in group]
        + list(APOLOGY_FRAMES)
        + [
            "Dạ em chào {who}, em là trợ lý ảo của shop.",
            "Dạ chào {who}, em là trợ lý ảo của shop.",
        ]
    )
    frames = fillers if urgent_only else [*fillers, *FAILURE_FRAMES, *[f for level in REPEAT_FRAMES for f in level]]
    frames = [f for f in frames if "{product}" not in f]
    lines = [to_spoken(f.format(who=who)) for who in ("anh", "chị") for f in frames]
    lines.extend(to_spoken(line) for line in (
        CHECK_WAIT_LINE, ALTERNATE_STOCK_WAIT_LINE, *WAIT_LINES.values(),
        "Dạ em chào mình, em là trợ lý ảo của shop.",
    ))
    if include_pre_tool:
        lines.append(to_spoken(PRE_TOOL_WAIT_LINE))
    if not urgent_only:
        lines.extend(to_spoken(f.format(who="mình")) for f in (*FAILURE_FRAMES, *[f for level in REPEAT_FRAMES for f in level]))
    return list(dict.fromkeys(lines))


# -- one call ---------------------------------------------------------------------------------

SubmitTurn = Callable[[VoiceCall, str, TurnClock, bool], None]


class CallPipeline:
    """The audio of one call. ``accept`` answers the browser's offer; frames then flow until it closes."""

    def __init__(self, call: VoiceCall, engine: AudioEngine, bridge: HarnessBridge, config: VoiceConfig, *,
                 submit: SubmitTurn, on_closed: Callable[[], Awaitable[None]] | None = None,
                 connection_factory: Callable[[], Any] | None = None) -> None:
        self.call, self.engine, self.bridge, self.config = call, engine, bridge, config
        self._submit, self._on_closed = submit, on_closed
        self._connection_factory = connection_factory or self._default_connection
        self.connection: Any = None
        self.track: BotVoiceTrack | None = None
        self.sink: WebRtcSink | None = None
        self.turns: TurnManager | None = None
        self._denoiser: Any = None
        self._tasks: set[asyncio.Task] = set()
        self._closed = False
        # What the customer is doing right now
        self._partial = ""
        self._speech_start = 0                 # stream ms at which the current utterance was confirmed
        self._over_bot = False                 # they talked while the bot was producing or playing speech
        self._while_thinking = False
        self._cut = False                      # …and that was judged an interruption
        bc = config.backchannel
        self._policy = BackchannelPolicy(min_gap_ms=bc.min_gap_ms, words=tuple(bc.words))
        self._clips: dict[str, bytes] = {}
        self._captured = 0
        #: Called with every 48 kHz mono frame of the customer's voice (staff on the microphone listen here).
        self.tap: Callable[[np.ndarray], None] | None = None

    # -- setup -------------------------------------------------------------------------------

    def _default_connection(self):
        from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection

        return SmallWebRTCConnection(ice_servers=self.config.calls.ice_servers or None,
                                    connection_timeout_secs=self.config.calls.connect_timeout_s)

    async def accept(self, sdp: str, type: str) -> dict:  # noqa: A002 - the wire name
        """Answer the browser's SDP offer; returns ``{"sdp", "type", "pc_id"}``."""
        loop = asyncio.get_running_loop()
        vad = await loop.run_in_executor(None, self.engine.vad_factory)
        if self.engine.denoiser_factory is not None:
            self._denoiser = await loop.run_in_executor(None, self.engine.denoiser_factory)
        stt = self.config.stt
        overlap = (stt.backend.lower() == "whisper" and stt.overlap_final_decode
                   and getattr(self.engine.stt, "active_provider", "").startswith("cuda:"))
        self.turns = TurnManager(self.config.turn, stt, vad, self.engine.smart_turn,
                                 self.engine.stt.transcribe, call_id=self.call.call_id,
                                 final_transcribe=self._transcribe_final if overlap else None)
        self._down, self._down_clean, self._aligned = Downsampler(), Downsampler(), _Aligned()
        self._to_mono48 = _to_mono_resampler()

        self.connection = self._connection_factory()
        for state in ("closed", "failed"):
            self.connection.event_handler(state)(self._connection_ended)
        await self.connection.initialize(sdp, type)
        self.track = BotVoiceTrack()
        self.sink = WebRtcSink(self.track, self.config.audio.playout_delay_ms)
        self.connection.replace_audio_track(self.track)
        await self.connection.connect()
        self._spawn(self._receive())
        answer = self.connection.get_answer()
        if answer is None:
            raise RuntimeError("WebRTC answer was not created")
        return answer

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in list(self._tasks):
            task.cancel()
        if self.turns:
            self.turns.close()
        if self._denoiser is not None:
            self._denoiser.close()
        if self.track is not None:
            self.track.stop()
        if self.connection is not None:
            try:
                await self.connection.disconnect()
            except Exception:  # noqa: BLE001 - the call is over either way
                LOGGER.debug("closing the WebRTC connection of %s failed", self.call.call_id, exc_info=True)

    async def _connection_ended(self, _connection) -> None:
        if not self._closed and self._on_closed is not None:
            await self._on_closed()

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)

        def done(finished: asyncio.Task) -> None:
            self._tasks.discard(finished)
            if not finished.cancelled() and finished.exception() is not None:
                LOGGER.error("audio task of %s failed", self.call.call_id, exc_info=finished.exception())
        task.add_done_callback(done)
        return task

    # -- microphone → turns ------------------------------------------------------------------

    async def _receive(self) -> None:
        track = self.connection.audio_input_track()
        if track is None:
            LOGGER.warning("%s: the browser offered no audio", self.call.call_id)
            return
        while not self._closed:
            try:
                frame = await asyncio.wait_for(track.recv(), timeout=2.0)
            except TimeoutError:
                continue
            except MediaStreamError:
                return
            try:
                await self.feed_frame(frame)
            except Exception:  # noqa: BLE001 - one bad frame must not end the call
                LOGGER.exception("audio frame of %s dropped", self.call.call_id)

    async def feed_frame(self, frame) -> None:
        """One decoded browser frame (any rate/layout) through denoise → turn manager."""
        mono = [f.to_ndarray().reshape(-1) for f in self._to_mono48.resample(frame)]
        if mono:
            await self.feed_48k(np.concatenate(mono).astype(np.int16))

    async def feed_48k(self, pcm48: np.ndarray) -> None:
        if self.tap is not None:
            self.tap(pcm48)
        pcm16 = self._down.push(pcm48)
        if self._denoiser is not None:
            clean16 = self._down_clean.push(self._denoiser.process(pcm48))
            pcm16, detect = self._aligned.push(pcm16, clean16)
        else:
            detect = None
        if not len(pcm16):
            return
        for event in await self.turns.feed(pcm16, detect):
            self._on_event(event)
        await self._check_barge_in()

    # -- what the turn manager reports -------------------------------------------------------

    def _on_event(self, event) -> None:
        if isinstance(event, SpeechStart):
            self._speech_start, self._partial, self._cut = event.at_ms, "", False
            self._over_bot = self.bridge.turn_active(self.call)
            self._while_thinking = self._over_bot and self.call.state == "thinking"
            if self._over_bot:
                self.bridge.suppress_wait_audio(self.call)
        elif isinstance(event, Partial):
            self._partial = event.text
            if (not self._over_bot or self._cut) and event.text and self.call.active:
                self.call.bus.publish("transcript.partial", turn_id=self.bridge.next_turn_id(self.call),
                                      speaker="customer", text=event.text, stable_until=event.stable_until)
        elif isinstance(event, Commit):
            self._on_commit(event)
        elif isinstance(event, Cue):
            self._spawn(self._backchannel(event))
        elif isinstance(event, Dropped):
            self._over_bot = self._cut = self._while_thinking = False

    async def _check_barge_in(self) -> None:
        """Customer speech while the bot talks: an interruption stops the bot; an echo or a "dạ" does not."""
        turns = self.turns
        if not turns.speaking or self._cut:
            return
        if self.bridge.turn_active(self.call):
            self._over_bot = True
        if not self._over_bot:
            return
        if (self._while_thinking and self.call.state == "thinking"
                and not is_explicit_interrupt(self._partial)):
            return
        speech_ms = turns.now_ms - self._speech_start + _SPEECH_CONFIRM_MS
        kind = classify(self._partial, speech_ms=speech_ms,
                        recently_played=self.bridge.recently_played(self.call),
                        min_speech_ms=self.config.barge_in.min_speech_ms)
        if kind == "interrupt":
            self._cut = True
            await self.bridge.interrupt(self.call, barge_class="interrupt")

    async def _backchannel(self, cue: Cue) -> None:
        """Say "dạ" on the mixing channel. Not a turn: no agent, no history, no customer transcript."""
        if self.bridge.turn_active(self.call) or self.track is None or self.call.state != "listening":
            return
        word = self._policy.choose(cue.at_ms)
        if word is None:
            return
        if word not in self._clips:
            chunks = [c async for c in self.engine.tts.speak(word, role="bot")]   # cached after the first time
            self._clips[word] = await asyncio.get_running_loop().run_in_executor(
                None, _pcm48, chunks)
        if self._clips[word] and self.call.state == "listening" and not self._closed:
            self.track.push_overlay(self._clips[word], self.config.backchannel.gain)
            self.call.bus.publish("backchannel", by="bot", text=word)

    def _capture(self, commit: Commit, text: str, result) -> None:
        """Save what was heard (``calls.capture_dir``), exactly as STT got it, next to what it made of it."""
        folder = self.config.calls.capture_dir
        if not folder:
            return
        import json

        import soundfile

        from .config import REPO_ROOT

        try:
            path = Path(folder) if Path(folder).is_absolute() else REPO_ROOT / folder
            path.mkdir(parents=True, exist_ok=True)
            self._captured += 1
            name = f"{self.call.call_id}-{self._captured:03d}"
            soundfile.write(str(path / f"{name}.wav"), commit.audio, 16000, subtype="PCM_16")
            samples = commit.audio
            (path / f"{name}.json").write_text(json.dumps({
                "text": text, "raw": result.raw, "partial_text": commit.text, "garbage": result.is_garbage,
                "duration_s": round(len(samples) / 16000, 2), "peak": round(float(abs(samples).max()), 3),
                "rms": round(float((samples ** 2).mean() ** 0.5), 4), "endpoint_ms": commit.endpoint_ms,
                "smart_turn": commit.smart_turn}, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:  # noqa: BLE001 - a debugging aid must never break a call
            LOGGER.exception("saving the heard utterance failed")

    def _on_commit(self, commit: Commit) -> None:
        over_bot = self._over_bot and not self._cut
        while_thinking = self._while_thinking and over_bot
        self._over_bot = self._cut = self._while_thinking = False
        # t0 of TTFA: the last speech window, which is ``endpoint_ms`` of audio ago
        clock = TurnClock()
        speech_end = clock.mark(
            "speech_end", at=time.perf_counter() - (self.turns.now_ms - commit.speech_end_ms) / 1000)
        clock.mark("turn_commit", at=speech_end + commit.endpoint_ms / 1000)
        self._spawn(self._finish_turn(commit, clock, over_bot, while_thinking=while_thinking))

    async def _transcribe_final(self, audio: np.ndarray) -> SttResult:
        extra = {"context": extract_call_stt_context(self.call)} if getattr(self.engine.stt, "accepts_context", False) else {}
        return await self.engine.stt.transcribe(audio, call_id=self.call.call_id, final=True, **extra)

    async def _finish_turn(self, commit: Commit, clock: TurnClock, over_bot: bool, *, while_thinking: bool = False) -> None:
        result = await commit.final_result if commit.final_result is not None else None
        if result is None:
            result = await self._transcribe_final(commit.audio)
        clock.mark("stt_final")
        text = result.text.strip()
        clock.extra["asr_raw"] = (result.raw or text).strip()
        self._capture(commit, text, result)
        if over_bot and (result.is_garbage or is_echo(text, self.bridge.recently_played(self.call))
                         or is_backchannel(text)):
            # Spoken over the bot but not a turn: its own voice coming back, or "dạ"/"vâng".
            if text and is_backchannel(text) and self.call.active:
                self.call.bus.publish("backchannel", by="customer", text=text)
            return
        if self.call.active:
            if while_thinking and self.call.state == "thinking":
                self.call.bus.publish("turn.queued")
            self._submit(self.call, text, clock, result.is_garbage)
