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

    def decode_file(self, file: BinaryIO):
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
        return audio, duration, sample_rate, decode_seconds

    def transcribe(self, file: BinaryIO) -> RecognitionResult:
        import numpy as np

        with self._lock:
            audio, duration, sample_rate, decode_seconds = self.decode_file(file)
            if not np.any(audio):
                raise RecognitionError("no_speech", "No speech was recognized")
            asr_started = time.perf_counter()
            try:
                backend = self._load()
                segments, words, language = self._decode(backend, audio)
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
            text = self._join_segments(segments)
            if not text:
                raise RecognitionError("no_speech", "No speech was recognized")
            return RecognitionResult(text, segments, float(duration), sample_rate, self.model,
                                     language, decode_seconds, asr_seconds,
                                     tuple(words), audio)

    @staticmethod
    def _join_segments(segments):
        return "".join(segment.text for segment in segments).strip()

    def _decode(self, backend, audio):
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
        return segments, words, str(info.language or "vi")

    def close(self) -> None:
        with self._lock:
            self._backend = None
            self._closed = True


class ZipformerRecognizer(LocalRecognizer):
    """Decode speech spans with the same Zipformer checkpoint as the hotline."""

    def __init__(self, config, *, max_duration_seconds=1800):
        super().__init__(model=config.stt.source_repo, max_duration_seconds=max_duration_seconds)
        self.config = config
        self.active_provider = None

    def _load(self):
        if self._closed:
            raise RecognitionError("asr_unavailable", "Recognizer is closed")
        if self._backend is None:
            from ecommerce_callcenter_agent.voice.stt import MODEL_FILES, _load_zipformer

            if not all((self.config.stt.model_dir / name).is_file() for name in MODEL_FILES):
                raise RecognitionError("asr_unavailable", "Zipformer weights are missing")
            self._backend, self.active_provider = _load_zipformer(self.config.stt)
        return self._backend

    @staticmethod
    def _join_segments(segments):
        return " ".join(segment.text for segment in segments)

    @staticmethod
    def _alignment_units(result, text, start, end):
        tokens = getattr(result, "tokens", ())
        times = getattr(result, "timestamps", ())
        if len(tokens) != len(times) or not tokens:
            return [RecognitionWord(start, end, text)]

        pieces = []
        for token, timestamp in zip(tokens, times):
            if not pieces or token.startswith((" ", "▁")):
                pieces.append([token.lstrip(" ▁"), timestamp, timestamp])
            else:
                pieces[-1][0] += token
                pieces[-1][2] = timestamp
        if " ".join(piece[0] for piece in pieces).lower() != text:
            return [RecognitionWord(start, end, text)]

        units = []
        for i, (word, first, last) in enumerate(pieces):
            next_start = pieces[i + 1][1] if i + 1 < len(pieces) else end - start
            # A silence before the next token does not belong to this word.
            finish = min(end, start + min(next_start, last + 0.25))
            if not start <= start + first < finish:
                return [RecognitionWord(start, end, text)]
            units.append(RecognitionWord(start + first, finish, word.lower()))
        return units

    def _decode(self, backend, audio):
        # Use a lightweight RMS gate here. Loading faster-whisper's Silero VAD
        # imports a second ONNX Runtime DLL, which conflicts with Sherpa's
        # bundled ONNX Runtime on Windows. Keep the whole ASR path on Sherpa.
        rate = 16000
        cap = int(self.config.stt.max_utterance_s * rate)
        frame = int(0.03 * rate)
        samples = audio[:len(audio) - (len(audio) % frame)]
        if not len(samples):
            return (), [], "vi"
        import numpy as np

        energies = np.sqrt(np.mean(samples.reshape(-1, frame) ** 2, axis=1) + 1e-12)
        floor = float(np.percentile(energies, 20))
        peak = float(np.percentile(energies, 95))
        threshold = max(0.008, floor * 2.8, peak * 0.035)
        active = energies >= threshold
        # Bridge short pauses, then pad speech edges to protect quiet first/last words.
        bridge = max(1, int(0.24 / 0.03))
        starts = np.flatnonzero(active & ~np.r_[False, active[:-1]])
        ends = np.flatnonzero(active & ~np.r_[active[1:], False]) + 1
        merged = []
        for start, end in zip(starts.tolist(), ends.tolist()):
            if merged and start - merged[-1][1] <= bridge:
                merged[-1][1] = end
            else:
                merged.append([start, end])
        pad = int(0.15 / 0.03)
        spans = []
        for start, end in merged:
            start = max(0, start - pad) * frame
            end = min(len(samples) // frame, end + pad) * frame
            # Split long runs at the model's supported utterance duration.
            for pos in range(start, end, cap):
                chunk_start, chunk_end = pos, min(pos + cap, end)
                # The streaming encoder rejects very short inputs. Include nearby
                # silence/context so a brief word still reaches the model safely.
                minimum = int(1.5 * rate)
                if chunk_end - chunk_start < minimum:
                    missing = minimum - (chunk_end - chunk_start)
                    chunk_start = max(0, chunk_start - missing // 2)
                    chunk_end = min(len(audio), chunk_end + missing - (pos - chunk_start))
                    if chunk_end - chunk_start < minimum:
                        chunk_start = max(0, chunk_end - minimum)
                spans.append({"start": chunk_start, "end": chunk_end})
        segments = []
        units = []
        for span in spans:
            for start in range(span["start"], span["end"], cap):
                end = min(start + cap, span["end"])
                stream = backend.create_stream()
                stream.accept_waveform(rate, audio[start:end])
                backend.decode_stream(stream)
                result = stream.result
                text = " ".join(result.text.lower().split())
                if text:
                    segments.append(RecognitionSegment(start / rate, end / rate, text))
                    units.extend(self._alignment_units(result, text, start / rate, end / rate))
        return tuple(segments), units, "vi"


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
