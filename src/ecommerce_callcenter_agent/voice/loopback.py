"""Loopback: a synthetic customer calls the real service over real WebRTC and TTFA is measured (design §9.4).

The customer's lines are spoken by ZeroTTS in a regional voice (different from the bot's), optionally mixed
with street noise and background talk, and pushed into the call in real time as 20 ms frames. t0 of TTFA is the
last sample of the clip; the first loud frame that comes back is the first audio byte the customer gets. Each
turn is recorded twice: from the client side (what a person would wait) and from the server's own marks
(``latency.turn``), so the transport share is visible.

    python -m ecommerce_callcenter_agent.voice.loopback --scenarios-dir <dir> --concurrency 2 \
        --noise-ratio 0.25 --out runs/voice/public

Rows go to ``<out>/turns.jsonl``; ``scripts/voice/latency_report.py <out>`` turns them into a report.
"""
from __future__ import annotations

import argparse
import asyncio
import fractions
import json
import logging
import random
import time
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import numpy as np
from aiortc import RTCBundlePolicy, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import AudioStreamTrack, MediaStreamError
from av import AudioFrame, AudioResampler

from .tts_text import to_spoken

LOGGER = logging.getLogger(__name__)

RATE = 48000
FRAME = RATE // 50
GAP_MS = 600                    # a silence this long inside a reply is dead air, not a pause for breath
LOUD = 500                      # RMS above this in a 20 ms frame counts as bot speech
#: Customer voices by region (design Appendix B); the bot's own voice is never used for a customer.
REGION_VOICES = {"bac": "scrLAi6oWfqId99l7yt6", "trung": "gmelhwHQFKAzmobB8eSo", "nam": "anhquan"}


@dataclass
class CallScript:
    scenario: str
    call: str
    call_date: str
    phone: str | None
    turns: list[str]
    region: str = "bac"


@dataclass
class TurnRow:
    scenario: str
    call: str
    call_id: str
    turn: int
    region: str
    condition: str                      # clean | noisy
    customer_text: str
    clip_ms: int
    spoken_text: str = ""               # customer_text verbalized via to_spoken() (what TTS actually uttered)
    asr_raw_text: str = ""              # raw STT output before product-name correction and ITN
    wer: float | None = None            # turn WER (%) comparing spoken_text vs asr_raw_text
    cer: float | None = None            # turn CER (%) comparing spoken_text vs asr_raw_text
    client_ttfa_ms: int | None = None   # last sample sent → first loud frame received
    server_ttfa_ms: int | None = None
    server_ttfa_content_ms: int | None = None
    voice: dict = field(default_factory=dict)
    brief_ms: int | None = None
    #: silences of at least ``GAP_MS`` inside the bot's reply as the customer heard them (dead air)
    gaps_ms: list = field(default_factory=list)
    #: how many turns the turn-taking made of this one clip: 1 is right, 2 or more is a false cut inside it
    segments: int = 1
    concurrent: int = 1
    error: str | None = None
    capture_speech_end_ms: int | None = None

    def json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


# -- audio ------------------------------------------------------------------------------------


def colored(n: int, rng: np.random.Generator, exponent: float) -> np.ndarray:
    """1/f^exponent noise, unit variance (1 = pink, 2 = brown)."""
    spectrum = rng.standard_normal(n // 2 + 1) + 1j * rng.standard_normal(n // 2 + 1)
    f = np.arange(n // 2 + 1)
    f[0] = 1
    x = np.fft.irfft(spectrum / f ** (exponent / 2), n)
    return x / (np.std(x) + 1e-9)


def mix(signal: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    ps, pn = np.mean(signal ** 2) + 1e-12, np.mean(noise ** 2) + 1e-12
    return signal + noise * np.sqrt(ps / (pn * 10 ** (snr_db / 10)))


def add_noise(clip: np.ndarray, rng: np.random.Generator, babble: np.ndarray | None) -> np.ndarray:
    """Street-like: traffic rumble + hiss at 10 dB, and background talk at 15 dB (as bench_asr's "noisy")."""
    n = len(clip)
    street = 0.7 * colored(n, rng, 2.0) + 0.3 * colored(n, rng, 1.0)
    out = mix(clip.astype(np.float64), street, 10.0)
    if babble is not None and len(babble):
        out = mix(out, np.resize(babble.astype(np.float64), n), 15.0)
    peak = np.abs(out).max()
    return (out / peak * 0.9 * 32767).astype(np.int16) if peak > 32767 else out.astype(np.int16)


async def synthesize(tts: Any, text: str, role: str, *, clip_cache_dir: Path | None = None) -> np.ndarray:
    """``text`` as 48 kHz int16 mono, in a voice that is not the bot's."""
    cache_path: Path | None = None
    if clip_cache_dir is not None:
        import hashlib
        import os

        voice_tag = REGION_VOICES.get(role.removeprefix("customer_"), role)
        digest = hashlib.sha256(f"v1|{voice_tag}|{RATE}|{text}".encode("utf-8")).hexdigest()[:28]
        cache_path = clip_cache_dir / f"{digest}.pcm"
        if cache_path.is_file():
            try:
                return np.frombuffer(cache_path.read_bytes(), dtype="<i2").copy()
            except OSError:
                pass
    if getattr(tts, "supports_priority", False):
        chunks = [c async for c in tts.speak(text, role=role, priority=2)]
    else:
        chunks = [c async for c in tts.speak(text, role=role)]
    parts = []
    for chunk in chunks:
        samples = np.frombuffer(chunk.pcm, dtype="<i2")
        if chunk.sample_rate != RATE:
            from math import gcd

            from scipy.signal import resample_poly

            g = gcd(RATE, chunk.sample_rate)
            samples = np.clip(resample_poly(samples.astype(np.float32), RATE // g, chunk.sample_rate // g),
                              -32768, 32767).astype("<i2")
        parts.append(samples)
    audio = np.concatenate(parts).astype(np.int16) if parts else np.zeros(0, np.int16)
    if cache_path is not None and len(audio):
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_bytes(audio.tobytes())
            os.replace(tmp, cache_path)
        except OSError:
            pass
    return audio


# -- the customer's end of the call -----------------------------------------------------------


class _StereoCapture:
    """Align the sent mic and received bot frames on the loopback client's clock."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.wall_ms = round(time.time() * 1000)
        self.frames: list[tuple[int, int, np.ndarray]] = []
        self.cursor = [0, 0]

    def elapsed_ms(self, at: float) -> int:
        return round((at - self.started) * 1000)

    def add(self, channel: int, samples: np.ndarray, at: float) -> None:
        offset = max(self.cursor[channel], round((at - self.started) * RATE))
        self.frames.append((channel, offset, samples.copy()))
        self.cursor[channel] = offset + len(samples)

    def write(self, path: Path) -> None:
        stereo = np.zeros((max(self.cursor), 2), dtype="<i2")
        for channel, offset, samples in self.frames:
            stereo[offset:offset + len(samples), channel] = samples
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as wav:
            wav.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            wav.writeframes(stereo.tobytes())
        path.with_suffix(".json").write_text(json.dumps({
            "started_unix_ms": self.wall_ms,
            "left": "client_mic_sent", "right": "client_bot_received",
        }), encoding="utf-8")


class _Mic(AudioStreamTrack):
    def __init__(self, capture: _StereoCapture | None = None) -> None:
        super().__init__()
        self.capture = capture
        self._pcm = bytearray()
        self._pts = 0
        self._start: float | None = None
        self.sent_end: float | None = None     # monotonic time the last sample of the latest clip went out

    def play(self, samples: np.ndarray) -> None:
        self._pcm += np.asarray(samples, "<i2").tobytes()
        self.sent_end = None

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        now = time.monotonic()
        if self._start is None:
            self._start = now
        else:
            wait = self._start + self._pts / RATE - now
            if wait > 0:
                await asyncio.sleep(wait)
        data = bytes(self._pcm[:FRAME * 2])
        del self._pcm[:FRAME * 2]
        if data and not self._pcm:
            self.sent_end = time.monotonic()
        samples = np.zeros(FRAME, np.int16)
        samples[:len(data) // 2] = np.frombuffer(data, dtype="<i2")
        if data and self.capture is not None:
            self.capture.add(0, samples, time.monotonic())
        frame = AudioFrame.from_ndarray(samples[None, :], format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = RATE, self._pts, fractions.Fraction(1, RATE)
        self._pts += FRAME
        return frame


class LoopbackCustomer:
    """An aiortc peer that speaks clips and timestamps the bot's audio."""

    def __init__(self, capture: _StereoCapture | None = None) -> None:
        # No ICE servers: aiortc's default is a public STUN server, and gathering waits ~5 s for it when offline.
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[], bundlePolicy=RTCBundlePolicy.MAX_BUNDLE))
        self.capture = capture
        self.mic = _Mic(capture)
        self.loud_at: list[float] = []            # monotonic time of every loud frame received
        self._reader: asyncio.Task | None = None
        self.pc.addTrack(self.mic)
        self.pc.createDataChannel("voice")

        @self.pc.on("track")
        def on_track(track):
            self._reader = asyncio.ensure_future(self._listen(track))

    async def _listen(self, track) -> None:
        resampler = AudioResampler(format="s16", layout="mono", rate=RATE) if self.capture else None
        try:
            while True:
                frame = await track.recv()
                received_at = time.monotonic()
                if resampler is not None:
                    for mono in resampler.resample(frame):
                        self.capture.add(1, mono.to_ndarray().reshape(-1), received_at)
                if np.sqrt(np.mean(frame.to_ndarray().astype(np.float32) ** 2)) > LOUD:
                    self.loud_at.append(received_at)
        except MediaStreamError:
            return

    async def connect(self, offer: Callable[[str], Awaitable[dict]]) -> None:
        await self.pc.setLocalDescription(await self.pc.createOffer())
        answer = await offer(self.pc.localDescription.sdp)
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))

    async def connected(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.pc.connectionState == "connected":
                return True
            if self.pc.connectionState in ("failed", "closed"):
                return False
            await asyncio.sleep(0.05)
        return False

    def first_loud_after(self, moment: float) -> float | None:
        return next((t for t in self.loud_at if t > moment), None)

    async def quiet_for(self, seconds: float, timeout: float = 30.0) -> bool:
        """Wait until the bot has been silent for ``seconds``."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            last = self.loud_at[-1] if self.loud_at else 0.0
            if time.monotonic() - last >= seconds:
                return True
            await asyncio.sleep(0.05)
        return False

    async def close(self) -> None:
        if self._reader:
            self._reader.cancel()
        await self.pc.close()


# -- running ----------------------------------------------------------------------------------


async def run_call(service: Any, script: CallScript, clips: list[tuple[np.ndarray, str]], *,
                   rng: random.Random, concurrent: int, reply_timeout: float = 120.0,
                   events_dir: Path | None = None, capture_dir: Path | None = None) -> list[TurnRow]:
    """One call: greet, then the customer speaks each clip after the bot has finished and a short pause."""
    call = await service.start_call(call_date=script.call_date, phone=script.phone)
    capture = _StereoCapture() if capture_dir is not None else None
    customer = LoopbackCustomer(capture) if capture is not None else LoopbackCustomer()
    rows: list[TurnRow] = []

    async def offer(sdp: str) -> dict:
        return await service.accept_offer(call.call_id, sdp, "offer")

    try:
        await customer.connect(offer)
        if not await customer.connected(15.0):               # a call that never got its media is a failed call, not a slow one
            return [TurnRow(script.scenario, script.call, call.call_id, 0, script.region, "clean", "", 0,
                            concurrent=concurrent,
                            error=f"no_media:{customer.pc.connectionState}/{customer.pc.iceConnectionState}")]
        await customer.quiet_for(0.6)                     # the greeting (waits for it to start, then to end)
        for _ in range(800):                              # the greeting can run to two sentences, ~10 s
            if call.state == "listening":
                break
            await asyncio.sleep(0.05)
        for number, (samples, condition) in enumerate(clips, 1):
            await customer.quiet_for(0.3 + rng.random() * 0.7)
            customer_text = script.turns[number - 1]
            spoken_text = to_spoken(customer_text)
            row = TurnRow(scenario=script.scenario, call=script.call, call_id=call.call_id, turn=number,
                          region=script.region, condition=condition, customer_text=customer_text,
                          clip_ms=round(len(samples) * 1000 / RATE), spoken_text=spoken_text,
                          concurrent=concurrent)
            mark = call.bus.history()[-1]["id"] if call.bus.history() else 0
            customer.mic.play(samples)
            while customer.mic.sent_end is None and call.active:
                await asyncio.sleep(0.01)
            t0 = customer.mic.sent_end or time.monotonic()
            if capture is not None:
                row.capture_speech_end_ms = capture.elapsed_ms(t0)
            event = await _turn_latency(call, mark, reply_timeout)
            finals = [e for e in call.bus.history()
                      if e["id"] > mark and e["type"] == "transcript.final" and e.get("speaker") == "customer"]
            row.segments = max(1, len(finals))
            row.asr_raw_text = " ".join((e.get("raw") or e.get("text") or "").strip()
                                        for e in finals if (e.get("raw") or e.get("text") or "").strip())
            from .report import utterance_error_rates

            row.wer, row.cer = utterance_error_rates(spoken_text, row.asr_raw_text)
            first = customer.first_loud_after(t0)
            if first is not None:
                row.client_ttfa_ms = round((first - t0) * 1000)
                row.gaps_ms = reply_gaps(customer.loud_at, first)
            if event is not None:
                row.server_ttfa_ms = event.get("ttfa_ms")
                row.server_ttfa_content_ms = event.get("ttfa_content_ms")
                row.voice = event.get("voice") or {}
            else:
                row.error = "no_reply"
            rows.append(row)
        brief = next((e for e in call.bus.history() if e["type"] == "brief.ready"), None)
        for row in rows:
            row.brief_ms = brief["latency_ms"] if brief else None
    finally:
        await customer.close()
        await service.hangup(call.call_id)
        if capture is not None and capture_dir is not None and capture.frames:
            await asyncio.to_thread(capture.write, capture_dir / f"{call.call_id}.wav")
        if events_dir is not None:                      # what the call did, event by event, for a turn that went wrong
            events_dir.mkdir(parents=True, exist_ok=True)
            with (events_dir / f"{script.scenario}-{script.call}.jsonl").open("w", encoding="utf-8") as stream:
                for event in call.bus.history():
                    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    return rows


def reply_gaps(loud_at: list[float], first: float) -> list[int]:
    """Silences of at least ``GAP_MS`` between loud frames from ``first`` on, in ms."""
    times = [t for t in loud_at if t >= first]
    return [round((b - a) * 1000) for a, b in zip(times, times[1:]) if (b - a) * 1000 >= GAP_MS]


async def _turn_latency(call, after_id: int, timeout: float) -> dict | None:
    """The latency of the reply to what was just said: the last ``latency.turn`` after ``after_id``, once the call
    is listening again (a clip the turn-taking cut in two gives an interrupted first turn with none)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = [e for e in call.bus.history() if e["id"] > after_id and e["type"] == "latency.turn"]
        if found and call.state in ("listening", "handoff_pending", "staff_active", "ended"):
            return found[-1]
        await asyncio.sleep(0.05)
    return None


async def run_suite(service: Any, tts: Any, scripts: list[CallScript], out: Path, *, concurrency: int = 2,
                    noise_ratio: float = 0.25, seed: int = 7, max_turns: int | None = None,
                    record_stereo: bool = False) -> list[TurnRow]:
    """Every script as a call, ``concurrency`` at a time; clips are made once, noise is seeded."""
    out.mkdir(parents=True, exist_ok=True)
    rng, nrng = random.Random(seed), np.random.default_rng(seed)
    voices = {}
    for region, voice_id in REGION_VOICES.items():
        role = f"customer_{region}"
        if hasattr(tts, "add_role"):
            tts.add_role(role, voice_id)
        voices[region] = role
    clip_cache_dir: Path | None = None
    if getattr(tts, "cache_dir", None) is not None:
        clip_cache_dir = Path(tts.cache_dir).parent / "voice_loopback"
    babble = await synthesize(tts, "Em ơi cái này bao nhiêu vậy, để chị xem đã, anh có thấy cái kia không",
                              voices.get("nam", "bot"), clip_cache_dir=clip_cache_dir) if voices else None
    # Pre-synthesize all customer utterances BEFORE opening live WebRTC calls so synthetic customer TTS
    # never competes with the bot's own TTS worker during latency measurement.
    prepared: list[tuple[CallScript, list[tuple[np.ndarray, str]]]] = []
    for raw_script in scripts:
        texts = raw_script.turns[:max_turns] if max_turns else raw_script.turns
        trimmed = CallScript(**{**asdict(raw_script), "turns": texts})
        clips: list[tuple[np.ndarray, str]] = []
        for text in texts:
            clip = await synthesize(tts, to_spoken(text), voices.get(trimmed.region, "bot"),
                                    clip_cache_dir=clip_cache_dir)
            noisy = rng.random() < noise_ratio
            clips.append((add_noise(clip, nrng, babble) if noisy else clip, "noisy" if noisy else "clean"))
        prepared.append((trimmed, clips))

    sem = asyncio.Semaphore(concurrency)
    rows: list[TurnRow] = []
    done_calls = 0
    path = out / "turns.jsonl"
    path.write_text("", encoding="utf-8")

    async def one(script: CallScript, clips: list[tuple[np.ndarray, str]]) -> None:
        nonlocal done_calls
        async with sem:
            try:
                made = await run_call(service, script, clips, rng=rng, concurrent=concurrency,
                                      events_dir=out / "events", capture_dir=out / "audio" if record_stereo else None)
            except Exception as error:  # noqa: BLE001 - one broken call must not end the suite
                LOGGER.exception("loopback call %s/%s failed", script.scenario, script.call)
                made = [TurnRow(script.scenario, script.call, "", 0, script.region, "clean", "", 0,
                                error=type(error).__name__)]
            rows.extend(made)
            done_calls += 1
            with path.open("a", encoding="utf-8") as stream:
                for row in made:
                    stream.write(row.json() + "\n")
            ttfas = [r.server_ttfa_ms for r in made if r.server_ttfa_ms is not None]
            errs = [r.error for r in made if r.error]
            print(
                f"[{done_calls}/{len(scripts)}] {script.scenario}/{script.call} ({script.region}): "
                f"turns={len(made)} ttfa_ms={ttfas}" + (f" errors={errs}" if errs else ""),
                flush=True,
            )

    await asyncio.gather(*(one(s, c) for s, c in prepared))
    return rows


def scripts_from_scenarios(directory: str | Path, *, regions: tuple[str, ...] = ("bac", "trung", "nam"),
                           channel: str | None = "hotline", max_turns: int | None = None) -> list[CallScript]:
    """The customer's lines of every call of every scenario in ``directory`` (``evaluation.scenarios``).

    Only calls on ``channel`` (the hotline: typed chat lines are not something a person says), and, with
    ``max_turns``, calls are taken in order until that many customer turns are reached.
    """
    from ecommerce_callcenter_agent.evaluation.scenarios import load_scenarios

    scripts = []
    taken = 0
    for index, plan in enumerate(load_scenarios(directory)):
        for call in plan.calls:
            if max_turns is not None and taken >= max_turns:
                return scripts
            if call.turns and (channel is None or call.channel == channel):
                taken += len(call.turns)
                scripts.append(CallScript(
                    scenario=plan.scenario_id, call=call.call, call_date=call.call_date.isoformat(),
                    phone=plan.customer_phone, turns=list(call.turns), region=regions[index % len(regions)]))
    return scripts


async def _main(args: argparse.Namespace) -> None:
    import os

    from dotenv import load_dotenv

    from ecommerce_callcenter_agent.api.services import open_services
    from ecommerce_callcenter_agent.api.settings import Settings

    if args.env_file:
        load_dotenv(args.env_file, override=False)
    # A run of its own: fresh chat and memory databases next to the results, never the live ones.
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["API_CHAT_DB"] = str(out / "chat.sqlite3")
    os.environ["API_MEMORY_DB"] = str(out / "memory.sqlite3")
    async with open_services(Settings.from_env()) as services:
        voice = services.voice
        if voice is None or not voice.audio_ready:
            raise SystemExit("voice is not available: run scripts/voice/setup_models.py")
        engine = await voice.audio_engine()
        complete = getattr(engine.tts, "complete", None) or getattr(engine.tts, "warmed", None)
        if complete is not None:                       # the stock lines are made after the models load
            await asyncio.wait_for(complete.wait(), 360)
        scripts = [s for s in scripts_from_scenarios(args.scenarios_dir, max_turns=args.total_turns)
                   if not args.scenario or any(part in s.scenario for part in args.scenario)][:args.max_calls]
        rows = await run_suite(voice, engine.tts, scripts, out,
                               concurrency=args.concurrency, noise_ratio=args.noise_ratio, seed=args.seed,
                               max_turns=args.max_turns, record_stereo=args.record_stereo)
        print(f"{len(rows)} turns → {Path(args.out) / 'turns.jsonl'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenarios-dir", required=True)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--noise-ratio", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--max-turns", type=int, default=None, help="turns per call (smoke runs)")
    parser.add_argument("--scenario", action="append", help="only scenarios whose id contains this (repeatable)")
    parser.add_argument("--total-turns", type=int, default=None, help="stop adding calls after this many turns")
    parser.add_argument("--max-calls", type=int, default=None, help="calls to make (smoke runs)")
    parser.add_argument("--env-file", default=None, help="a .env with the model API keys (not read from the repo's own)")
    parser.add_argument("--out", required=True)
    parser.add_argument("--record-stereo", action="store_true", help="record test mic and received bot audio in OUT/audio")
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
