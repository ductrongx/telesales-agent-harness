"""Speech to text for a live call: PhoWhisper through faster-whisper (design §7.3).

Whisper does not stream, so a *partial* transcript is a re-decode of the utterance so far, and the
*final* one is a decode of the whole utterance when the turn is committed. One model serves every
call, decoded on one worker thread (never on the event loop, which also carries chat), with a
priority queue: a final always goes before a partial, and a partial that a newer one for the same
call has overtaken is dropped instead of decoded.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from ecommerce_callcenter_agent.voice.barge_in import words
from ecommerce_callcenter_agent.voice.config import SttConfig
from ecommerce_callcenter_agent.voice.gpu import select_device

LOGGER = logging.getLogger(__name__)

SAMPLE_RATE = 16000
_FINAL, _PARTIAL = 0, 1


@dataclass(frozen=True)
class SttHints:
    """What this call is likely to be about: names the model should prefer (design §7.3)."""

    terms: tuple[str, ...] = ()

    def hotwords(self) -> str | None:
        seen: list[str] = []
        for term in self.terms:
            term = term.strip()
            if term and term not in seen:
                seen.append(term)
        return " ".join(seen[:24]) or None


@dataclass(frozen=True)
class SttResult:
    text: str
    avg_logprob: float | None
    no_speech_prob: float | None
    decode_ms: int

    @property
    def is_garbage(self) -> bool:
        """Nothing usable: empty, or the model itself says it heard no speech and is unsure."""
        if not words(self.text):
            return True
        return (self.no_speech_prob is not None and self.no_speech_prob > 0.6
                and self.avg_logprob is not None and self.avg_logprob < -1.0)


class SttCancelled(Exception):
    """A partial that a newer one for the same call overtook before it was decoded."""


def stable_prefix_words(previous: str, current: str) -> int:
    """How many leading words two successive partials agree on (local agreement).

    Only those words are shown as settled; the tail may still change as more audio arrives.
    """
    count = 0
    for before, after in zip(words(previous), words(current)):
        if before != after:
            break
        count += 1
    return count


@dataclass
class _Job:
    priority: int
    seq: int
    call_id: str
    generation: int
    audio: np.ndarray
    hints: SttHints
    future: asyncio.Future
    loop: asyncio.AbstractEventLoop

    def __lt__(self, other: "_Job") -> bool:
        return (self.priority, self.seq) < (other.priority, other.seq)


class PhoWhisperSTT:
    """One shared model, one worker thread, finals before partials."""

    def __init__(self, config: SttConfig, *, model_factory: Callable[[SttConfig, str], Any] | None = None):
        self.config = config
        self._model_factory = model_factory or _load_faster_whisper
        self._model: Any = None
        self.device = "cpu"
        self._jobs: queue.PriorityQueue[_Job] = queue.PriorityQueue()
        self._seq = itertools.count()
        self._latest_partial: dict[str, int] = {}
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()

    async def load(self) -> None:
        """Load the model (blocking work, off the loop) and start the worker."""
        if self._model is not None:
            return
        self.device = select_device(self.config.device)
        self._model = await asyncio.get_running_loop().run_in_executor(
            None, self._model_factory, self.config, self.device)
        self._worker = threading.Thread(target=self._run, name="stt-worker", daemon=True)
        self._worker.start()

    def close(self) -> None:
        self._stop.set()
        self._jobs.put(_Job(-1, -1, "", 0, np.zeros(0, np.float32), SttHints(),
                            None, None))  # type: ignore[arg-type] - wake-up sentinel

    async def transcribe(self, audio: np.ndarray, *, call_id: str, hints: SttHints = SttHints(),
                         final: bool = False, generation: int = 0) -> SttResult:
        """Decode ``audio`` (float32, 16 kHz). Partials carry a ``generation``: a higher one for the
        same call makes lower ones that are still waiting raise :class:`SttCancelled`."""
        if self._model is None:
            raise RuntimeError("STT model not loaded; call load() first")
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        if not final:
            self._latest_partial[call_id] = max(generation, self._latest_partial.get(call_id, 0))
        self._jobs.put(_Job(_FINAL if final else _PARTIAL, next(self._seq), call_id, generation,
                            audio, hints, future, loop))
        return await future

    # -- the worker thread -------------------------------------------------------------

    def _run(self) -> None:
        while not self._stop.is_set():
            job = self._jobs.get()
            if job.priority < 0:
                return
            if job.priority == _PARTIAL and job.generation < self._latest_partial.get(job.call_id, 0):
                job.loop.call_soon_threadsafe(_set_exception, job.future, SttCancelled())
                continue
            try:
                result = self._decode(job)
            except Exception as exc:  # noqa: BLE001 - delivered to the awaiting call
                job.loop.call_soon_threadsafe(_set_exception, job.future, exc)
            else:
                job.loop.call_soon_threadsafe(_set_result, job.future, result)

    def _decode(self, job: _Job) -> SttResult:
        started = time.perf_counter()
        segments, _ = self._model.transcribe(
            job.audio, language="vi", beam_size=self.config.beam_size, vad_filter=False,
            condition_on_previous_text=False, without_timestamps=True,
            hotwords=job.hints.hotwords())
        segments = list(segments)
        text = " ".join(s.text.strip() for s in segments).strip()
        logprobs = [s.avg_logprob for s in segments if getattr(s, "avg_logprob", None) is not None]
        silence = [s.no_speech_prob for s in segments if getattr(s, "no_speech_prob", None) is not None]
        return SttResult(
            text=text,
            avg_logprob=sum(logprobs) / len(logprobs) if logprobs else None,
            no_speech_prob=max(silence) if silence else None,
            decode_ms=round((time.perf_counter() - started) * 1000))


def _set_result(future: asyncio.Future, value: SttResult) -> None:
    if not future.done():
        future.set_result(value)


def _set_exception(future: asyncio.Future, error: BaseException) -> None:
    if not future.done():
        future.set_exception(error)


def _load_faster_whisper(config: SttConfig, device: str):
    from faster_whisper import WhisperModel

    compute = config.compute_type if device == "cuda" else config.cpu_compute_type
    LOGGER.info("Loading STT %s on %s/%s", config.model_dir, device, compute)
    return WhisperModel(str(config.model_dir), device=device, compute_type=compute)
