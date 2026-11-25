"""Speech to text for a live call: Zipformer-30M RNN-T through sherpa-onnx, on the CPU (design §7.3).

The recognizer decodes a whole utterance at once, so a *partial* transcript is a re-decode of the utterance so
far, and the *final* one is a decode of the whole utterance when the turn is committed. One model serves every
call, decoded on one worker thread (never on the event loop, which also carries chat), with a priority queue:
a final always goes before a partial, and a partial that a newer one for the same call has overtaken is
dropped instead of decoded.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import queue
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ecommerce_callcenter_agent.voice.barge_in import words
from ecommerce_callcenter_agent.voice.config import SttConfig

LOGGER = logging.getLogger(__name__)

SAMPLE_RATE = 16000
#: The files of hynt/Zipformer-30M-RNNT-6000h that are used (float32; the int8 ones were slower and no better).
ENCODER, DECODER, JOINER = "encoder-epoch-20-avg-10.onnx", "decoder-epoch-20-avg-10.onnx", "joiner-epoch-20-avg-10.onnx"
#: The token table. The repository names it config.json (it is a plain "<token> <id>" list, not a JSON config).
TOKENS = "config.json"
MODEL_FILES = (ENCODER, DECODER, JOINER, TOKENS)
_FINAL, _PARTIAL = 0, 1


@dataclass(frozen=True)
class SttResult:
    text: str
    decode_ms: int
    #: What the model wrote, before product names and numbers were corrected (``text`` is what the agent reads).
    raw: str = ""

    @property
    def is_garbage(self) -> bool:
        """Nothing usable: no word came out."""
        return not words(self.text)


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
    future: asyncio.Future
    loop: asyncio.AbstractEventLoop

    def __lt__(self, other: "_Job") -> bool:
        return (self.priority, self.seq) < (other.priority, other.seq)


class ZipformerSTT:
    """One shared model, one worker thread, finals before partials."""

    def __init__(self, config: SttConfig, *, model_factory: Callable[[SttConfig], Any] | None = None,
                 corrector: Any = None, normalizer: Callable[[str], str] | None = None):
        self.config = config
        #: Fixes how the model writes product names (``correct(text) -> text``): "bình cờ lá sích" → "Urban Classic".
        self.corrector = corrector
        #: Spoken numbers, dates, amounts and codes → digits (``voice/itn.py``); runs after the product names are fixed.
        self.normalizer = normalizer
        self._model_factory = model_factory or _load_zipformer
        self._model: Any = None
        self._jobs: queue.PriorityQueue[_Job] = queue.PriorityQueue()
        self._seq = itertools.count()
        self._latest_partial: dict[str, int] = {}
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()

    async def load(self) -> None:
        """Load the model (blocking work, off the loop) and start the worker."""
        if self._model is not None:
            return
        self._model = await asyncio.get_running_loop().run_in_executor(None, self._model_factory, self.config)
        self._worker = threading.Thread(target=self._run, name="stt-worker", daemon=True)
        self._worker.start()

    def close(self) -> None:
        self._stop.set()
        self._jobs.put(_Job(-1, -1, "", 0, np.zeros(0, np.float32), None, None))  # type: ignore[arg-type] - wake-up sentinel

    async def transcribe(self, audio: np.ndarray, *, call_id: str,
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
                            audio, future, loop))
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
        stream = self._model.create_stream()
        stream.accept_waveform(SAMPLE_RATE, job.audio)
        self._model.decode_stream(stream)
        # The model writes capitals and no punctuation; lower case is what the rest of the pipeline reads.
        raw = " ".join(stream.result.text.lower().split())
        text = raw
        if self.corrector is not None and text:
            text = self.corrector.correct(text)
        if self.normalizer is not None and text:
            text = self.normalizer(text)
        return SttResult(text=text, decode_ms=round((time.perf_counter() - started) * 1000), raw=raw)


def _set_result(future: asyncio.Future, value: SttResult) -> None:
    if not future.done():
        future.set_result(value)


def _set_exception(future: asyncio.Future, error: BaseException) -> None:
    if not future.done():
        future.set_exception(error)


def _preload_onnxruntime() -> None:
    """Windows: load the venv's onnxruntime.dll by full path before sherpa-onnx, which would otherwise find the old
    old onnxruntime.dll of the Windows System32 folder and fail with "API version [28] is not available"."""
    if sys.platform != "win32":
        return
    import ctypes

    import onnxruntime

    ctypes.WinDLL(str(Path(onnxruntime.__file__).parent / "capi" / "onnxruntime.dll"))


def _load_zipformer(config: SttConfig):
    _preload_onnxruntime()
    import sherpa_onnx

    folder = Path(config.model_dir)
    LOGGER.info("Loading STT %s on the CPU (%d threads)", folder, config.num_threads)
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(folder / ENCODER), decoder=str(folder / DECODER), joiner=str(folder / JOINER),
        tokens=str(folder / TOKENS), num_threads=config.num_threads, sample_rate=SAMPLE_RATE, feature_dim=80,
        decoding_method="greedy_search", provider="cpu")
