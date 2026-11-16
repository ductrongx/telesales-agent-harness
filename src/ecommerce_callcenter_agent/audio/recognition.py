"""Offline speech recognition backed by a lazily loaded faster-whisper model."""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import BinaryIO


@dataclass(frozen=True, slots=True)
class RecognitionWord:
    start: float
    end: float
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class RecognitionSegment:
    start: float
    end: float
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class RecognitionResult:
    text: str = field(repr=False)
    segments: tuple[RecognitionSegment, ...]
    duration_seconds: float
    sample_rate: int
    model: str
    language: str
    decode_seconds: float
    asr_seconds: float
    words: tuple[RecognitionWord, ...] = ()
    audio: object = field(default=None, repr=False, compare=False)
    audio_sample_rate: int = 16000


def _valid_words(words, duration: float) -> tuple:
    """Keep only words with usable timing; drop zero-duration/out-of-range tokens.

    Whisper occasionally emits a zero-duration word (``start == end``) or one slightly
    past the decode window. Its text is already part of the segment transcript; only
    the timing is unusable. A single malformed token must not discard the whole result.
    """
    return tuple(
        word for word in words
        if (math.isfinite(word.start) and math.isfinite(word.end)
            and word.start >= 0 and word.end > word.start
            and word.end <= duration + 1.0 and word.text.strip())
    )


class RecognitionError(Exception):
    """Recognition failure without audio content in its message."""

    def __init__(self, code: str, reason: str):
        self.code = code
        self.reason = reason
        super().__init__(reason)


class LocalRecognizer:
    """A local Whisper recognizer; each instance serializes its own model so that
    multiple recognizers can transcribe in parallel across worker threads."""

    def __init__(self, model: str = "small", device: str = "cpu", compute_type: str = "int8",
                 max_duration_seconds: float = 1800, cpu_threads: int = 0) -> None:
        if not model or not math.isfinite(max_duration_seconds) or max_duration_seconds <= 0:
            raise ValueError("model and positive finite duration limit are required")
        self.model = model
        self.device = device
        self.compute_type = compute_type
        self.max_duration_seconds = float(max_duration_seconds)
        self.cpu_threads = int(cpu_threads)
        self._lock = threading.RLock()
        self._backend = None
        self._closed = False

    def _load(self):
        if self._closed:
            raise RecognitionError("asr_unavailable", "Recognizer is closed")
        if self._backend is None:
            try:
                from faster_whisper import WhisperModel
                self._backend = WhisperModel(self.model, device=self.device,
                                             compute_type=self.compute_type,
                                             cpu_threads=self.cpu_threads)
            except Exception:
                raise RecognitionError("asr_unavailable", "Local speech model is unavailable") from None
        return self._backend

    def transcribe(self, file: BinaryIO) -> RecognitionResult:
        with self._lock:
            try:
                import av
                import numpy as np
            except ImportError:
                raise RecognitionError("asr_unavailable", "Audio recognition dependencies are unavailable") from None
            container = None
            started = time.perf_counter()
            try:
                if hasattr(file, "seek"):
                    file.seek(0)
                container = av.open(file, mode="r")
                stream = next((s for s in container.streams if s.type == "audio"), None)
                if stream is None:
                    raise ValueError
                sample_rate = int(stream.codec_context.sample_rate or 0)
                if sample_rate <= 0:
                    raise ValueError
                resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
                chunks = []
                duration = 0.0
                for frame in container.decode(stream):
                    if frame.sample_rate <= 0:
                        raise ValueError
                    duration += frame.samples / frame.sample_rate
                    if not math.isfinite(duration):
                        raise ValueError
                    if duration > self.max_duration_seconds:
                        raise RecognitionError("audio_too_long", "Audio exceeds the allowed duration")
                    for converted in resampler.resample(frame):
                        data = converted.to_ndarray().reshape(-1)
                        if data.size == 0 or not np.isfinite(data).all():
                            raise ValueError
                        chunks.append(data.astype(np.float32, copy=False))
                for converted in resampler.resample(None):
                    data = converted.to_ndarray().reshape(-1)
                    if data.size == 0 or not np.isfinite(data).all():
                        raise ValueError
                    chunks.append(data.astype(np.float32, copy=False))
                if duration <= 0 or not chunks:
                    raise ValueError
                audio = np.concatenate(chunks)
                if audio.size == 0 or not np.isfinite(audio).all():
                    raise ValueError
            except RecognitionError:
                raise
            except Exception:
                raise RecognitionError("invalid_audio", "Audio file is corrupt or contains no audio") from None
            finally:
                if container is not None:
                    try:
                        container.close()
                    except Exception:
                        pass
            decode_seconds = time.perf_counter() - started
            if not np.any(audio):
                raise RecognitionError("no_speech", "No speech was recognized")
            asr_started = time.perf_counter()
            try:
                backend = self._load()
                # Speech gating reduces silence/noise hallucinations; it is not diarization.
                segments_iter, info = backend.transcribe(audio, language="vi", vad_filter=True,
                                                         word_timestamps=True)
                segment_list = []
                words = []
                for segment in segments_iter:
                    segment_list.append(RecognitionSegment(float(segment.start), float(segment.end), str(segment.text)))
                    for word in (getattr(segment, "words", None) or ()):
                        if word.start is not None and word.end is not None:
                            words.append(RecognitionWord(float(word.start), float(word.end), str(word.word)))
                segments = tuple(segment_list)
                for segment in segments:
                    if (not math.isfinite(segment.start) or not math.isfinite(segment.end)
                            or segment.start < 0 or segment.end < segment.start
                            or segment.end > duration + 1.0):
                        raise ValueError
                words = _valid_words(words, duration)
            except RecognitionError:
                raise
            except Exception:
                raise RecognitionError("asr_unavailable", "Local speech recognition failed") from None
            asr_seconds = time.perf_counter() - asr_started
            text = "".join(s.text for s in segments).strip()
            if not text:
                raise RecognitionError("no_speech", "No speech was recognized")
            return RecognitionResult(text, segments, float(duration), sample_rate, self.model,
                                     str(info.language or "vi"), decode_seconds, asr_seconds,
                                     tuple(words), audio)

    def close(self) -> None:
        with self._lock:
            self._backend = None
            self._closed = True


if __name__ == "__main__":
    import random
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    audio_dir = root / "dataset" / "generated" / "audio"
    extensions = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm", ".mp4", ".aac"}
    files = [path for path in audio_dir.iterdir()
             if path.is_file() and path.suffix.lower() in extensions]
    selected = random.sample(files, 3)
    recognizer = LocalRecognizer()
    output = root / "asr_samples.txt"
    try:
        with output.open("w", encoding="utf-8") as result:
            for path in selected:
                print(f"Transcribing {path.name}...", flush=True)
                with path.open("rb") as audio:
                    text = recognizer.transcribe(audio).text
                result.write(f"=== {path.name} ===\n{text}\n\n")
                result.flush()
        print(f"Saved: {output}")
    finally:
        recognizer.close()
