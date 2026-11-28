"""Speech to text for a live call: Zipformer-30M RNN-T through sherpa-onnx, on CUDA when available or CPU (design §7.3).

The recognizer decodes a whole utterance at once, so a *partial* transcript is a re-decode of the utterance so
far, and the *final* one is a decode of the whole utterance when the turn is committed. One model serves every
call, decoded on one worker thread (never on the event loop, which also carries chat), with a priority queue:
a final always goes before a partial, and a partial that a newer one for the same call has overtaken is
dropped instead of decoded.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import queue
import re
import sys
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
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
    context: Any = None

    def __lt__(self, other: "_Job") -> bool:
        return (self.priority, self.seq) < (other.priority, other.seq)


class ZipformerSTT:
    """One shared model, one worker thread, finals before partials."""

    accepts_context = True

    def __init__(self, config: SttConfig, *, model_factory: Callable[[SttConfig], Any] | None = None,
                 corrector: Any = None, normalizer: Callable[[str], str] | None = None):
        self.config = config
        #: Fixes how the model writes product names (``correct(text) -> text``): "bình cờ lá sích" → "Urban Classic".
        self.corrector = corrector
        #: Spoken numbers, dates, amounts and codes → digits (``voice/itn.py``); runs after the product names are fixed.
        self.normalizer = normalizer
        self._is_whisper = (config.backend or "zipformer").lower() == "whisper" and model_factory is None
        self._model_factory = model_factory or (_load_whisper if self._is_whisper else _load_zipformer)
        self._model: Any = None
        self.active_provider: str = "cpu"
        self._jobs: queue.PriorityQueue[_Job] = queue.PriorityQueue()
        self._seq = itertools.count()
        self._latest_partial: dict[str, int] = {}
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()

    async def load(self) -> None:
        """Load the model (blocking work, off the loop) and start the worker."""
        if self._model is not None:
            return
        loaded = await asyncio.get_running_loop().run_in_executor(None, self._model_factory, self.config)
        if isinstance(loaded, tuple) and len(loaded) == 2:
            self._model, self.active_provider = loaded
        else:
            self._model = loaded
            self.active_provider = getattr(loaded, "_active_provider", "cpu")
        if hasattr(self._model, "transcribe") and not hasattr(self._model, "create_stream"):
            self._is_whisper = True
        self._worker = threading.Thread(target=self._run, name="stt-worker", daemon=True)
        self._worker.start()

    def close(self) -> None:
        self._stop.set()
        self._jobs.put(_Job(-1, -1, "", 0, np.zeros(0, np.float32), None, None))  # type: ignore[arg-type] - wake-up sentinel

    async def transcribe(self, audio: np.ndarray, *, call_id: str,
                         final: bool = False, generation: int = 0,
                         context: Any = None) -> SttResult:
        """Decode ``audio`` (float32, 16 kHz). Partials carry a ``generation``: a higher one for the
        same call makes lower ones that are still waiting raise :class:`SttCancelled`."""
        if self._model is None:
            raise RuntimeError("STT model not loaded; call load() first")
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        if not final:
            self._latest_partial[call_id] = max(generation, self._latest_partial.get(call_id, 0))
        self._jobs.put(_Job(_FINAL if final else _PARTIAL, next(self._seq), call_id, generation,
                            audio, future, loop, context=context))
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

    def _decode_zipformer(self, audio: np.ndarray) -> str:
        stream = self._model.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio)
        self._model.decode_stream(stream)
        # The model writes capitals and no punctuation; lower case is what the rest of the pipeline reads.
        return " ".join(stream.result.text.lower().split())

    def _decode(self, job: _Job) -> SttResult:
        started = time.perf_counter()
        if self._is_whisper:
            raw = _decode_whisper(
                self._model, job.audio, self.config,
                final=(job.priority == _FINAL), context=job.context,
            )
        else:
            raw = self._decode_zipformer(job.audio)
        text = raw
        if self.corrector is not None and text:
            if job.context is not None:
                try:
                    text = self.corrector.correct(text, context=job.context)
                except TypeError:
                    text = self.corrector.correct(text)
            else:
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


def _sherpa_lib_dir() -> Path | None:
    import importlib.util

    spec = importlib.util.find_spec("sherpa_onnx")
    if spec is None or not spec.submodule_search_locations:
        return None
    lib_dir = Path(next(iter(spec.submodule_search_locations))) / "lib"
    return lib_dir if lib_dir.is_dir() else None


def _has_sherpa_cuda_provider() -> bool:
    """True when the installed sherpa-onnx wheel bundles the CUDA execution provider DLL/SO."""
    lib_dir = _sherpa_lib_dir()
    if lib_dir is None:
        return False
    return (lib_dir / "onnxruntime_providers_cuda.dll").is_file() or (lib_dir / "libonnxruntime_providers_cuda.so").is_file()


def _expose_cuda_dlls() -> None:
    """Add NVIDIA wheel DLL folders (cuBLAS, cuDNN, cuFFT, CUDA runtime) to Windows search path."""
    import os

    from ecommerce_callcenter_agent.voice.gpu import nvidia_bin_dirs

    for directory in nvidia_bin_dirs():
        if sys.platform == "win32":
            os.add_dll_directory(str(directory))
        os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")


_dlls_prepared = False


def preload_sherpa_dlls() -> None:
    """Pin sherpa-onnx's own onnxruntime.dll + CUDA runtime DLLs before ``onnxruntime`` or System32 loads.

    On Windows, only one ``onnxruntime.dll`` base name can live in a process:
    - System32 ships ORT 1.17.1 (too old -> API [28] error);
    - Python ``onnxruntime`` (1.31.x, used by Pipecat SmartTurn / ZeroTTS) ships its own C API DLL whose ABI
      differs from ``sherpa-onnx`` 2.0.1+cuda (ORT 1.24.4), causing Error 1114 when ``onnxruntime_providers_cuda.dll``
      initializes after ``onnxruntime`` was imported first.
    Preloading ``sherpa_onnx/lib/onnxruntime.dll`` first satisfies ``sherpa_onnx``'s CUDA provider while
    ``onnxruntime``'s self-contained ``onnxruntime_pybind11_state.pyd`` continues working normally.
    """
    global _dlls_prepared
    if _dlls_prepared or sys.platform != "win32":
        return
    import ctypes
    import os

    lib_dir = _sherpa_lib_dir()
    if _has_sherpa_cuda_provider():
        _expose_cuda_dlls()
    if lib_dir is not None and (lib_dir / "onnxruntime.dll").is_file():
        os.add_dll_directory(str(lib_dir))
        os.environ["PATH"] = str(lib_dir) + os.pathsep + os.environ.get("PATH", "")
        ctypes.WinDLL(str(lib_dir / "onnxruntime.dll"))
        shared = lib_dir / "onnxruntime_providers_shared.dll"
        if shared.is_file():
            ctypes.WinDLL(str(shared))
        _dlls_prepared = True
        return
    try:
        import onnxruntime

        ort_dll = Path(onnxruntime.__file__).parent / "capi" / "onnxruntime.dll"
        if ort_dll.is_file():
            ctypes.WinDLL(str(ort_dll))
            _dlls_prepared = True
    except Exception:  # noqa: BLE001
        pass


# Pin DLL search order as soon as voice.stt is imported (before pipecat/zerotts import onnxruntime).
preload_sherpa_dlls()


def _warmup_recognizer(recognizer: Any) -> None:
    """Run one short dummy decode so CUDA/cuDNN JIT kernel compilation happens at startup, not on turn 1."""
    stream = recognizer.create_stream()
    stream.accept_waveform(SAMPLE_RATE, np.zeros(SAMPLE_RATE // 2, dtype=np.float32))
    recognizer.decode_stream(stream)


def _load_zipformer(config: SttConfig):
    preload_sherpa_dlls()
    folder = Path(config.model_dir)
    wanted = (config.provider or "auto").lower()
    use_cuda = wanted in ("auto", "cuda") and _has_sherpa_cuda_provider()
    if use_cuda:
        _expose_cuda_dlls()

    import sherpa_onnx

    kwargs = dict(
        encoder=str(folder / ENCODER), decoder=str(folder / DECODER), joiner=str(folder / JOINER),
        tokens=str(folder / TOKENS), num_threads=config.num_threads, sample_rate=SAMPLE_RATE, feature_dim=80,
        decoding_method="greedy_search",
    )
    if use_cuda:
        try:
            LOGGER.info("Loading STT %s on CUDA", folder)
            recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(**kwargs, provider="cuda")
            _warmup_recognizer(recognizer)
            return recognizer, "cuda"
        except Exception as exc:  # noqa: BLE001 - fall back cleanly to CPU when CUDA init fails
            LOGGER.warning("STT CUDA unavailable (%s); falling back to CPU", exc)
    elif wanted == "cuda":
        LOGGER.warning("STT provider='cuda' requested but sherpa-onnx CUDA wheel is not installed; falling back to CPU")

    LOGGER.info("Loading STT %s on the CPU (%d threads)", folder, config.num_threads)
    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(**kwargs, provider="cpu")
    return recognizer, "cpu"


_HALLUCINATION_RE = re.compile(
    r"(?:subscribe|đăng\s+ký\s+kênh|ghiền\s+mì\s+gõ|lalaschool|bỏ\s+lỡ\s+những\s+video|"
    r"theo\s+dõi\s+và\s+hẹn\s+gặp\s+lại|cảm\s+ơn\s+các\s+bạn\s+đã\s+(?:xem|theo\s+dõi)|"
    r"subtitles?\s+by|amara\.org)",
    re.I,
)
_SHORT_NOISE_PHRASES = frozenset({"no way", "thank you", "thanks for watching", "bye", "you"})
_SPACED_PHONE_RE = re.compile(r"(?<!\d)(0\d(?:[\s-]*\d){8,9})(?!\d)")


@lru_cache(maxsize=1)
def _catalog_whisper_prompt() -> tuple[str, dict[str, str]]:
    from ecommerce_callcenter_agent.catalog.search import DEFAULT_CATALOG

    names: list[str] = []
    skus: list[str] = []
    by_sku: dict[str, str] = {}
    try:
        products = json.loads(Path(DEFAULT_CATALOG).read_text(encoding="utf-8"))["products"]
        for p in products:
            if p.get("attributes", {}).get("discontinued") or p.get("attributes", {}).get("bundle_of"):
                continue
            if str(p.get("category", "")).endswith("/phu-kien"):
                continue
            sku = p["sku"]
            brand = p.get("brand", "")
            name = p.get("name", "")
            m = re.search(re.escape(brand), name, re.I) if brand else None
            short_name = name[m.start():].strip() if m else brand
            short_name = re.sub(
                r"\s+(?:\d+\s+(?:lõi|chức năng|túi)|PPSU\s+\d+ml|4\.5L|6\.2L|4L)$",
                "", short_name, flags=re.I,
            ).strip()
            by_sku[sku] = short_name
            if short_name and short_name not in names:
                names.append(short_name)
            skus.append(sku)
    except Exception:  # noqa: BLE001
        pass
    if not names:
        return "Khách gọi mua hàng tại shop.", {}
    key_skus = ", ".join(s for s in skus if s in {
        "SKU-AP-X", "SKU-AP-Y", "SKU-XM-4P", "SKU-SS-AX40",
        "SKU-SN-RUN1", "SKU-SN-RUN2", "SKU-SN-CAS", "SKU-MB-PUMP1",
    })
    prompt = f"Khách gọi mua hàng tại shop: {', '.join(names)}, mã {key_skus}."
    return prompt, by_sku


def _build_whisper_prompt(_context: Any = None) -> str:
    base_prompt, _ = _catalog_whisper_prompt()
    return base_prompt


def _clean_whisper_text(text: str) -> str:
    text = " ".join(text.strip().split())
    # Collapse spaces/hyphens inside 10-digit Vietnamese phone numbers ("0866 225534" -> "0866225534")
    text = _SPACED_PHONE_RE.sub(lambda m: re.sub(r"[\s-]+", "", m.group(1)), text)
    # Trim trailing punctuation noise that Whisper adds on single utterances
    text = text.rstrip(".,;!? ")
    return text


def _decode_whisper(model: Any, audio: np.ndarray, config: SttConfig, *, final: bool = True, context: Any = None) -> str:
    duration_s = len(audio) / SAMPLE_RATE
    if duration_s < 0.2:
        return ""
    prompt = _build_whisper_prompt(context) if final else None
    beam = max(1, config.beam_size) if final else 1
    try:
        segments_iter, _ = model.transcribe(
            audio,
            language="vi",
            beam_size=beam,
            temperature=0.0,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
            repetition_penalty=1.2,
            no_repeat_ngram_size=3,
            no_speech_threshold=0.75,
            initial_prompt=prompt,
        )
        segments = list(segments_iter)
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("Whisper decode failed (%s)", exc)
        return ""
    if not segments:
        return ""
    avg_logprob = sum(getattr(s, "avg_logprob", 0.0) for s in segments) / len(segments)
    max_no_speech = max(getattr(s, "no_speech_prob", 0.0) for s in segments)
    raw = _clean_whisper_text(" ".join(s.text.strip() for s in segments))
    if not raw or max_no_speech > 0.80 or avg_logprob < config.min_logprob:
        return ""
    if _HALLUCINATION_RE.search(raw):
        return ""
    tok_count = len(words(raw))
    if duration_s < 1.6 and tok_count >= 10:
        return ""
    if duration_s < 1.5 and avg_logprob < -0.60 and " ".join(words(raw)) in _SHORT_NOISE_PHRASES:
        return ""
    return raw


def _load_whisper(config: SttConfig):
    preload_sherpa_dlls()
    _expose_cuda_dlls()
    import ctranslate2
    from faster_whisper import WhisperModel

    wanted = (config.provider or "auto").lower()
    has_cuda = ctranslate2.get_cuda_device_count() > 0
    use_cuda = wanted in ("auto", "cuda") and has_cuda
    device = "cuda" if use_cuda else "cpu"
    compute_type = config.compute_type if use_cuda else "int8"

    model = None
    last_err: Exception | None = None
    for local_only in (True, False):
        try:
            model = WhisperModel(
                config.whisper_model,
                device=device,
                compute_type=compute_type,
                cpu_threads=config.num_threads,
                local_files_only=local_only,
            )
            break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    if model is None:
        raise RuntimeError(f"Could not load Whisper STT model {config.whisper_model!r}: {last_err}") from last_err
    list(model.transcribe(
        np.zeros(SAMPLE_RATE // 2, dtype=np.float32),
        language="vi", beam_size=1, temperature=0.0, vad_filter=False, without_timestamps=True,
    )[0])
    LOGGER.info("Loaded Whisper STT %r on %s (%s)", config.whisper_model, device, compute_type)
    return model, f"{device}:{compute_type}"
