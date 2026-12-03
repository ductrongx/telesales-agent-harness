"""Text to speech for a live call: ZeroTTS streamed in chunks (design §7.7).

ZeroTTS yields audio in growing chunks (80 ms first). On the CPU of the demo machine it makes
audio *slower* than it plays (real-time factor above 1, Appendix B), so a sentence played from its
first chunk would stutter. :class:`PlayoutBuffer` holds the start of a sentence until a lead of
audio has built up, then lets everything through; the lead is paid for out of the TTFA budget.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import heapq
import itertools
import logging
import os
import struct
import threading
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Iterable

import numpy as np

from ecommerce_callcenter_agent.voice.config import TtsConfig, zerotts_checkpoint_present

LOGGER = logging.getLogger(__name__)
_DONE = object()


def cached_zerotts_checkpoint(model_dir: Path, repo_id: str) -> Path | None:
    """Resolve the Hub's cached main revision for this repo without contacting the network."""
    cache = model_dir / ("models--" + repo_id.replace("/", "--"))
    try:
        revision = (cache / "refs" / "main").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    snapshot = cache / "snapshots" / revision
    return snapshot if revision and zerotts_checkpoint_present(snapshot) else None


def zerotts_installed(model_dir: Path, repo_id: str = "zeroweight-ai/ZeroTTS") -> bool:
    return cached_zerotts_checkpoint(model_dir, repo_id) is not None


def configured_zerotts_installed(config: TtsConfig) -> bool:
    """Whether the selected local checkpoint or the Hugging Face cache is installed."""
    return isinstance(config.model_source, Path) or zerotts_installed(config.model_dir, config.repo_id)


@dataclass(frozen=True)
class AudioChunk:
    pcm: bytes              # 16-bit little-endian mono
    sample_rate: int
    offset_ms: int          # where this chunk starts inside its sentence
    synthesis_started_at: float | None = field(default=None, compare=False, repr=False)

    @property
    def duration_ms(self) -> float:
        return len(self.pcm) / 2 / self.sample_rate * 1000


def to_pcm16(samples: np.ndarray) -> bytes:
    """float32 in [-1, 1] → 16-bit PCM, clipped."""
    return (np.clip(np.asarray(samples, dtype=np.float32).reshape(-1), -1.0, 1.0) * 32767).astype("<i2").tobytes()


class PlayoutBuffer:
    """Holds the first ``lead_ms`` of a sentence's audio, then releases chunks as they arrive.

    ``feed`` returns the chunks to send now; ``finish`` returns whatever is still held when the
    sentence ended before the lead was reached (a short sentence plays at once).
    """

    def __init__(self, lead_ms: float) -> None:
        self.lead_ms = lead_ms
        self._held: list[AudioChunk] = []
        self._held_ms = 0.0
        self.started = lead_ms <= 0

    def feed(self, chunk: AudioChunk, *, lead_ms: float | None = None) -> list[AudioChunk]:
        if self.started:
            return [chunk]
        self._held.append(chunk)
        self._held_ms += chunk.duration_ms
        if self._held_ms < (self.lead_ms if lead_ms is None else lead_ms):
            return []
        return self._release()

    def finish(self) -> list[AudioChunk]:
        return self._release()

    def _release(self) -> list[AudioChunk]:
        self.started = True
        out, self._held, self._held_ms = self._held, [], 0.0
        return out


@contextlib.contextmanager
def _utf8_text_files():
    """ZeroTTS reads each voice's ``meta.json`` with ``Path.read_text()``, i.e. in the locale's encoding, which on
    Windows (cp1252) cannot decode the Vietnamese names inside. Read as UTF-8 for the duration of the load."""
    original = Path.read_text

    def read_text(self, encoding=None, errors=None):
        return original(self, encoding=encoding or "utf-8", errors=errors)

    Path.read_text = read_text
    try:
        yield
    finally:
        Path.read_text = original


class _PriorityGate:
    """Bounded concurrency gate that wakes waiting synthesis jobs in strict ``(priority, seq)`` order.

    Priority 0 = first unheard content sentence of a live call; Priority 1 = lookahead sentences;
    Priority 2 = background cache warming or offline preparation. A cancelled waiter leaves the queue
    immediately without ever touching the ONNX session.
    """

    def __init__(self, capacity: int = 1) -> None:
        self._capacity = max(1, int(capacity))
        self._active = 0
        self._seq = itertools.count()
        self._waiters: list[list[Any]] = []
        self._lock = threading.Lock()

    def acquire(self, priority: int, stop: threading.Event) -> bool:
        if stop.is_set():
            return False
        granted = threading.Event()
        with self._lock:
            if self._active < self._capacity and not self._waiters:
                self._active += 1
                return True
            entry: list[Any] = [int(priority), next(self._seq), granted, False]
            heapq.heappush(self._waiters, entry)
        while not stop.is_set():
            if granted.wait(timeout=0.04):
                return True
        with self._lock:
            if not granted.is_set():
                entry[3] = True
                return False
        self.release()
        return False

    def release(self) -> None:
        with self._lock:
            while self._waiters:
                entry = heapq.heappop(self._waiters)
                if not entry[3]:
                    entry[2].set()
                    return
            self._active = max(0, self._active - 1)


_CACHE_MAGIC = b"ZTTS1\n"


def _encode_chunks(chunks: list[AudioChunk]) -> bytes:
    parts = [_CACHE_MAGIC, struct.pack("<I", len(chunks))]
    for chunk in chunks:
        parts.append(struct.pack("<IiI", int(chunk.sample_rate), int(chunk.offset_ms), len(chunk.pcm)))
        parts.append(chunk.pcm)
    return b"".join(parts)


def _decode_chunks(raw: bytes) -> list[AudioChunk] | None:
    if not raw.startswith(_CACHE_MAGIC) or len(raw) < len(_CACHE_MAGIC) + 4:
        return None
    pos = len(_CACHE_MAGIC)
    (count,) = struct.unpack_from("<I", raw, pos)
    pos += 4
    out: list[AudioChunk] = []
    for _ in range(count):
        if pos + 12 > len(raw):
            return None
        rate, offset_ms, size = struct.unpack_from("<IiI", raw, pos)
        pos += 12
        if pos + size > len(raw):
            return None
        out.append(AudioChunk(pcm=raw[pos:pos + size], sample_rate=rate, offset_ms=offset_ms))
        pos += size
    return out


class ZeroTTSProvider:
    """One model for every call; synthesis concurrency is bounded and prioritized by ``_PriorityGate``."""

    supports_priority = True

    def __init__(self, config: TtsConfig, *, model: Any = None, providers: Iterable[str] | None = None):
        self.config = config
        self.model_source = config.model_source
        self._model = model
        self._providers = list(providers) if providers else ["CPUExecutionProvider"]
        self._voices: dict[str, Any] = {}
        self.sample_rate = 48000
        self._gate = _PriorityGate(max(1, int(getattr(config, "max_concurrent", 1))))

    async def load(self) -> None:
        if self._model is None:
            self._model = await asyncio.get_running_loop().run_in_executor(None, self._load_model)
        self.sample_rate = int(getattr(self._model, "sample_rate", self.sample_rate))
        for role, voice_id in self.config.voices.items():
            self.add_role(role, voice_id)

    def add_role(self, role: str, voice_id: str) -> None:
        """Make ``voice_id`` speak as ``role`` (the loopback's customers use roles of their own)."""
        with _utf8_text_files():
            self._voices[role] = self._model.load_voice(voice_id)

    def _load_model(self):
        from zerotts import ZeroTTS

        if self.config.checkpoint_dir is not None and self.model_source == self.config.repo_id:
            LOGGER.warning("ZeroTTS checkpoint missing or incomplete at %s; using %s",
                           self.config.checkpoint_dir, self.model_source)
        LOGGER.info("Loading ZeroTTS from %s", self.model_source)
        checkpoint = self.model_source if isinstance(self.model_source, Path) else cached_zerotts_checkpoint(
            self.config.model_dir, self.model_source)
        if checkpoint is None:
            raise FileNotFoundError(f"ZeroTTS {self.model_source!s} is missing or incomplete in {self.config.model_dir}")
        model = ZeroTTS.from_pretrained(
            checkpoint, providers=self._providers,
            intra_op_num_threads=self.config.num_threads)
        if Path(self.config.voices_dir).is_dir():                 # supplied voice packs, if the machine has them
            with _utf8_text_files():
                model.add_voices(self.config.voices_dir)
        # Warm-up: the first synthesis pays for graph setup; the first customer must not.
        with _utf8_text_files():
            voice = model.load_voice(self.config.voices["bot"])
        list(model.synthesize_stream("Dạ.", voice=voice))
        return model

    async def speak(self, text: str, *, role: str = "bot",
                    cancel: asyncio.Event | None = None, priority: int = 1) -> AsyncIterator[AudioChunk]:
        """Audio chunks for ``text`` as they are made. Setting ``cancel`` stops the synthesis."""
        voice = self._voices.get(role)
        if voice is None:
            raise KeyError(f"no TTS voice configured for role {role!r}")
        loop = asyncio.get_running_loop()
        out: asyncio.Queue = asyncio.Queue()
        stop = threading.Event()

        def emit(item) -> None:
            if stop.is_set():
                return
            try:
                loop.call_soon_threadsafe(out.put_nowait, item)
            except RuntimeError:
                if not loop.is_closed():
                    raise

        def work() -> None:
            acquired = False
            try:
                acquired = self._gate.acquire(priority, stop)
                if not acquired or stop.is_set():
                    return
                started_at = time.perf_counter()
                sent = 0
                for samples in self._model.synthesize_stream(
                        text, voice=voice, first_chunk_frames=self.config.first_chunk_frames,
                        max_chunk_frames=self.config.max_chunk_frames):
                    if stop.is_set():
                        break
                    pcm = to_pcm16(samples)
                    chunk = AudioChunk(pcm=pcm, sample_rate=self.sample_rate,
                                       offset_ms=round(sent / self.sample_rate * 1000),
                                       synthesis_started_at=started_at if sent == 0 else None)
                    sent += len(pcm) // 2
                    emit(chunk)
            except Exception as exc:  # noqa: BLE001 - raised to the consumer below
                emit(exc)
            finally:
                if acquired:
                    self._gate.release()
                emit(_DONE)

        thread = threading.Thread(target=work, name="tts-worker", daemon=True)
        thread.start()
        cancel_waiter = asyncio.create_task(cancel.wait()) if cancel is not None else None
        getter = None
        try:
            while True:
                if cancel_waiter is None:
                    item = await out.get()
                else:
                    if cancel.is_set():
                        break
                    getter = asyncio.create_task(out.get())
                    await asyncio.wait((getter, cancel_waiter), return_when=asyncio.FIRST_COMPLETED)
                    if cancel.is_set():
                        break
                    item = getter.result()
                    getter = None
                if item is _DONE:
                    break
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            stop.set()
            pending = [task for task in (getter, cancel_waiter) if task is not None and task.cancel()]
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)


class CachedSpeech:
    """The lines the bot says again and again (fillers, "xin nói lại") are synthesized once, ahead of time.

    A pinned line plays from its first chunk with no synthesis, which is what makes a filler start the moment
    its timer fires (design §7.5, bench_lead). Only ``warm`` pins a line; whatever else is spoken is passed
    through untouched and not kept. When ``cache_dir`` is provided, warmed stock clips are persisted to disk so
    restarts load all stock clips in milliseconds instead of burning minutes of CPU.
    """

    supports_priority = True

    def __init__(self, inner, *, cache_dir: Path | None = None, cache_tag: str = "") -> None:
        self.inner = inner
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.cache_tag = cache_tag
        self._clips: dict[tuple[str, str], list[AudioChunk]] = {}
        #: Set once the lines a call needs at once are made (see ``warm``), and once every line is.
        self.warmed = asyncio.Event()
        self.complete = asyncio.Event()
        #: Speeches being synthesized for a call right now. ``warm`` waits while there are any: it competes with
        #: them for the same CPU threads, and a voice that is made slower than it plays breaks up.
        self._live = 0

    def __getattr__(self, name):                      # sample_rate, add_role, load ...
        return getattr(self.inner, name)

    def __contains__(self, key: tuple[str, str]) -> bool:
        return key in self._clips

    def _disk_path(self, role: str, text: str) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(f"{self.cache_tag}|{role}|{text}".encode("utf-8")).hexdigest()[:28]
        return self.cache_dir / f"{digest}.ztts"

    def _load_disk(self, role: str, text: str) -> list[AudioChunk] | None:
        path = self._disk_path(role, text)
        if path is None or not path.is_file():
            return None
        try:
            return _decode_chunks(path.read_bytes())
        except OSError:
            return None

    def _save_disk(self, role: str, text: str, chunks: list[AudioChunk]) -> None:
        path = self._disk_path(role, text)
        if path is None or not chunks:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_bytes(_encode_chunks(chunks))
            os.replace(tmp, path)
        except OSError:
            pass

    def _inner_speak(self, text: str, *, role: str, cancel: asyncio.Event | None, priority: int):
        if getattr(self.inner, "supports_priority", False):
            return self.inner.speak(text, role=role, cancel=cancel, priority=priority)
        return self.inner.speak(text, role=role, cancel=cancel)

    async def speak(self, text: str, *, role: str = "bot",
                    cancel: asyncio.Event | None = None, priority: int = 1) -> AsyncIterator[AudioChunk]:
        clip = self._clips.get((role, text))
        if clip is None:
            self._live += 1
            try:
                async for chunk in self._inner_speak(text, role=role, cancel=cancel, priority=priority):
                    yield chunk
            finally:
                self._live -= 1
            return
        for chunk in clip:
            if cancel is not None and cancel.is_set():
                return
            yield chunk

    async def warm(self, texts, *, role: str = "bot", ready_after: int | None = None) -> int:
        """Synthesize ``texts`` now (one after another) and keep them for good, so the first call finds them ready.

        ``warmed`` is set once the first ``ready_after`` lines are there (all of them by default); the rest go on
        being made after that.
        """
        done = seen = 0
        try:
            for text in texts:
                if (role, text) not in self._clips:
                    cached = self._load_disk(role, text)
                    if cached:
                        self._clips[(role, text)] = cached
                        done += 1
                    else:
                        while self._live:                  # a call is being spoken to: its voice first
                            await asyncio.sleep(0.2)
                        chunks = [chunk async for chunk in self._inner_speak(text, role=role, cancel=None, priority=2)]
                        if chunks:
                            self._clips[(role, text)] = chunks
                            self._save_disk(role, text, chunks)
                            done += 1
                seen += 1
                if ready_after is not None and seen >= ready_after:
                    self.warmed.set()
        finally:
            self.warmed.set()
            self.complete.set()
        return done


async def speak_with_lead(provider: ZeroTTSProvider, text: str, *, role: str = "bot",
                          lead_ms: int, cancel: asyncio.Event | None = None) -> AsyncIterator[AudioChunk]:
    """``provider.speak`` behind a :class:`PlayoutBuffer`: what the pipeline plays."""
    buffer = PlayoutBuffer(lead_ms)
    async for chunk in provider.speak(text, role=role, cancel=cancel):
        for ready in buffer.feed(chunk):
            yield ready
    for ready in buffer.finish():
        yield ready
