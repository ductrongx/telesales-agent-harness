"""Local speaker diarization and conservative word-to-speaker alignment."""
from __future__ import annotations

from collections import Counter

from dataclasses import dataclass
import math
import re
from pathlib import Path
import threading
from uuid import UUID, NAMESPACE_URL, uuid5


@dataclass(frozen=True, slots=True)
class DiarizationConfig:
    backend: str = "sherpa-onnx"
    model_dir: Path | None = None
    device: str = "cpu"
    num_speakers: int | None = None
    num_threads: int = 2
    role_model_path: Path | None = None

    def resolved_model_dir(self) -> Path:
        if self.model_dir is not None:
            return Path(self.model_dir)
        root = Path(__file__).resolve().parents[3] / "models" / "diarization"
        return root / ("pyannote" if self.backend == "pyannote" else "sherpa-onnx")


@dataclass(frozen=True, slots=True)
class DiarizationInterval:
    start: float
    end: float
    speaker_id: str


@dataclass(frozen=True, slots=True)
class DiarizedWord:
    start: float
    end: float
    text: str
    speaker_id: str = "unknown"
    turn_id: str = ""
    role: str = "unknown"




class DiarizationError(RuntimeError):
    """Safe, actionable local diarization failure."""


class LocalDiarizer:
    def __init__(self, config: DiarizationConfig | None = None):
        self.config = config or DiarizationConfig()
        self._backend = None
        self._lock = threading.RLock()

    def _load(self):
        if self._backend is not None:
            return self._backend
        directory = self.config.resolved_model_dir()
        if self.config.backend in {"sherpa-onnx", "sherpa-onnx-windowed"}:
            segmentation = directory / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"
            embedding = directory / "nemo_en_titanet_small.onnx"
            windowed = self.config.backend == "sherpa-onnx-windowed"
            if not embedding.is_file() or (not windowed and not segmentation.is_file()):
                raise DiarizationError(
                    f"Diarization models are missing in {directory}; run scripts/download_diarization_models.py"
                )
            try:
                # Replay and offline callers may reach diarization before loading STT.
                from ecommerce_callcenter_agent.voice.stt import preload_sherpa_dlls

                preload_sherpa_dlls()
                import sherpa_onnx
            except ImportError:
                raise DiarizationError("Install the optional dependency with: pip install .[audio-diarization]") from None
            try:
                embedding_config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=str(embedding), num_threads=self.config.num_threads,
                    provider=self.config.device)
                if windowed:
                    self._backend = sherpa_onnx.SpeakerEmbeddingExtractor(embedding_config)
                    return self._backend
                config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
                    segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
                        pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                            model=str(segmentation), window_shift_ratio=0.1)),
                    embedding=embedding_config,
                    clustering=sherpa_onnx.FastClusteringConfig(
                        num_clusters=self.config.num_speakers or -1),
                    min_duration_on=0.3, min_duration_off=0.5)
                if not config.validate():
                    raise ValueError
                self._backend = sherpa_onnx.OfflineSpeakerDiarization(config)
            except Exception:
                raise DiarizationError("Could not load local sherpa-onnx diarization models") from None
        elif self.config.backend == "pyannote":
            if not directory.is_dir() or not any(directory.iterdir()):
                raise DiarizationError(
                    f"Diarization models are missing in {directory}; run scripts/download_diarization_models.py --backend pyannote"
                )
            try:
                from pyannote.audio import Pipeline
                local_pipeline = directory / "speaker-diarization-3.1"
                if not (local_pipeline / "config.yaml").is_file():
                    raise DiarizationError(
                        f"Local pyannote configuration missing in {local_pipeline}; rerun scripts/download_diarization_models.py --backend pyannote"
                    )
                import yaml
                configuration = yaml.safe_load((local_pipeline / "config.yaml").read_text(encoding="utf-8"))
                parameters = configuration["pipeline"]["params"]
                for name in ("segmentation", "embedding"):
                    checkpoint = Path(parameters[name])
                    if (not checkpoint.is_file()
                            or not checkpoint.resolve().is_relative_to(directory.resolve())):
                        raise DiarizationError("Local pyannote checkpoints missing; rerun model setup")
                self._backend = Pipeline.from_pretrained(str(local_pipeline / "config.yaml"), use_auth_token=False)
                import torch
                self._backend.to(torch.device(self.config.device))
            except ImportError:
                raise DiarizationError("Install pyannote with: pip install .[audio-pyannote]") from None
            except DiarizationError:
                raise
            except Exception:
                raise DiarizationError("Could not load the local pyannote diarization snapshot") from None
        else:
            raise DiarizationError("Unknown diarization backend; choose sherpa-onnx or pyannote")
        return self._backend

    def diarize(self, audio, sample_rate: int, speech_segments=()) -> tuple[DiarizationInterval, ...]:
        with self._lock:
            if sample_rate != 16000:
                raise DiarizationError("Diarization requires decoded 16 kHz audio")
            intervals = self._diarize_unlocked(audio, sample_rate, speech_segments)
            duration = len(audio) / sample_rate
            for interval in intervals:
                if (not math.isfinite(interval.start) or not math.isfinite(interval.end)
                        or interval.start < 0 or interval.end <= interval.start
                        or interval.end > duration + 1.0 or not interval.speaker_id):
                    raise DiarizationError("Local diarization returned invalid timestamps")
            return intervals

    def _diarize_unlocked(self, audio, sample_rate: int, speech_segments) -> tuple[DiarizationInterval, ...]:
        backend = self._load()
        try:
            if self.config.backend == "sherpa-onnx-windowed":
                return _cluster_speech_windows(backend, audio, sample_rate, speech_segments,
                                               self.config.num_speakers or 2)
            if self.config.backend == "sherpa-onnx":
                result = backend.process(audio).sort_by_start_time()
                return tuple(DiarizationInterval(float(s.start), float(s.end), f"speaker_{int(s.speaker)}")
                             for s in result)
            import torch
            waveform = torch.from_numpy(audio).unsqueeze(0)
            options = ({"num_speakers": self.config.num_speakers}
                       if self.config.num_speakers is not None else {})
            result = backend({"waveform": waveform, "sample_rate": sample_rate}, **options)
            return tuple(DiarizationInterval(float(turn.start), float(turn.end), str(speaker))
                         for turn, _, speaker in result.itertracks(yield_label=True))
        except Exception:
            raise DiarizationError("Local speaker diarization failed") from None


def _cluster_speech_windows(extractor, audio, rate, speech_segments, speaker_count):
    """Cluster speaker embeddings from speech windows and join neighboring labels."""
    import numpy as np
    from sklearn.cluster import AgglomerativeClustering

    hop = rate // 2
    radius = round(0.8 * rate)
    centers = np.arange(hop // 2, len(audio), hop)
    active = np.zeros(centers.size, dtype=bool)
    for segment in speech_segments:
        left, right = np.searchsorted(centers, [segment.start * rate, segment.end * rate])
        active[left:right] = True

    kept_centers, embeddings = [], []
    for center in centers[active]:
        window = audio[max(0, center - radius):center + radius]
        stream = extractor.create_stream()
        stream.accept_waveform(rate, window)
        stream.input_finished()
        if extractor.is_ready(stream):
            vector = extractor.compute(stream)
            if np.isfinite(vector).all() and np.linalg.norm(vector) > 0:
                kept_centers.append(center)
                embeddings.append(vector)
    if not embeddings:
        return ()
    count = min(speaker_count, len(embeddings))
    labels = (np.zeros(len(embeddings), dtype=int) if count == 1 else
              AgglomerativeClustering(n_clusters=count, metric="cosine", linkage="average")
              .fit_predict(embeddings))

    intervals = []
    for center, label in zip(kept_centers, labels):
        start, end = (center - hop // 2) / rate, min(len(audio), center + hop // 2) / rate
        speaker = f"speaker_{label}"
        if intervals and intervals[-1].speaker_id == speaker and intervals[-1].end == start:
            start = intervals.pop().start
        intervals.append(DiarizationInterval(start, end, speaker))
    return _refine_window_boundaries(intervals, speech_segments)


def _refine_window_boundaries(intervals, speech_segments):
    """Move coarse window boundaries to nearby pauses found by the ASR speech gate."""
    if not intervals or not speech_segments:
        return tuple(intervals)
    segments = sorted(speech_segments, key=lambda segment: segment.start)
    pauses = []
    speech_end = segments[0].end
    for segment in segments[1:]:
        if segment.start - speech_end >= 0.025:
            pauses.append((speech_end + segment.start) / 2)
        speech_end = max(speech_end, segment.end)

    starts = [interval.start for interval in intervals]
    ends = [interval.end for interval in intervals]
    if 0 < starts[0] - segments[0].start <= 0.25:
        starts[0] = segments[0].start
    if 0 < speech_end - ends[-1] <= 0.25:
        ends[-1] = speech_end

    for index, (left, right) in enumerate(zip(intervals, intervals[1:])):
        if not 0 <= right.start - left.end <= 0.55:
            continue
        if left.speaker_id == right.speaker_id:
            ends[index] = right.start
            continue
        boundary = (left.end + right.start) / 2
        left_center = (left.start + left.end) / 2
        right_center = (right.start + right.end) / 2
        nearby = [pause for pause in pauses if left_center < pause < right_center
                  and abs(pause - boundary) <= 0.5]
        if nearby:
            ends[index] = starts[index + 1] = min(nearby, key=lambda pause: abs(pause - boundary))
    return tuple(DiarizationInterval(start, end, interval.speaker_id)
                 for start, end, interval in zip(starts, ends, intervals))


_AGENT_CUE = re.compile(
    r"(?:để em |em (?:xin phép |sẽ |chưa |đã ))"
    r"(?:kiểm tra|tra cứu|ghi nhận|xác nhận|xác minh|gửi lại|hỗ trợ)\b|"
    r"em xin chuyển máy\b|"
    r"em sẽ chuyển (?:máy|cuộc gọi)\b|"
    r"em chuyển (?:anh|chị|trị|cô|chú|bác) (?:qua|sang) (?:nhân viên|người thật)\b|"
    r"anh chị cần hỗ trợ"
)
_CUSTOMER_CUE = re.compile(
    r"tư vấn giúp (?:anh|chị|tôi|mình)\b|"
    r"(?:anh|chị|tôi|mình) (?:đang tìm|muốn mua|muốn đổi|muốn trả|muốn lấy)\b|"
    r"(?:đơn hàng|mã đơn|địa chỉ) của (?:anh|chị|tôi|mình) (?:là|đây)\b"
)
_AGENT_GREETING = re.compile(
    r"\bem (?:xin )?chào (?:anh|chị|cô|chú|bác)\b|"
    r"\b(?:shop|cửa hàng|tổng đài)(?:\s+\w+){0,4}\s+xin nghe\b"
)


_STAFF_SERVICE_CUE = re.compile(
    r"\b(?:hiện (?:còn hàng|tồn|còn \w+ (?:đôi|chiếc|cái|bộ))|áp dụng đến hết|"
    r"(?:em|bên em) (?:tra thấy|đã kiểm tra|xác nhận lại|ghi nhận lại)|"
    r"dạ (?:đúng rồi|vâng) (?:anh|chị|cô|chú|bác))\b"
)
_CUSTOMER_REQUEST_CUE = re.compile(
    r"\b(?:(?:còn hàng|được|phải) không em|"
    r"(?:chị|anh|cô|chú|bác|tôi|mình) (?:gọi lại hỏi|xác nhận lấy|muốn hỏi)|"
    r"(?:em|cháu) (?:báo|xem|kiểm tra) (?:giúp|cho) (?:chị|anh|cô|chú|bác|tôi))\b"
)


def infer_speaker_roles(turns: list[tuple[str, str]]) -> dict[str, str]:
    roles = _infer_speaker_roles(turns)
    if roles:
        return roles
    evidence: dict[str, set[str]] = {}
    for speaker, text in turns:
        if speaker == "unknown":
            continue
        text = text.casefold()
        seen = evidence.setdefault(speaker, set())
        if _STAFF_SERVICE_CUE.search(text):
            seen.add("agent")
        if _CUSTOMER_REQUEST_CUE.search(text):
            seen.add("customer")
    # Require positive evidence for both roles on separate clusters. This
    # also allows a third, ambiguous fragment to remain unassigned.
    inferred = {speaker: next(iter(seen)) for speaker, seen in evidence.items() if len(seen) == 1}
    return inferred if set(inferred.values()) == {"customer", "agent"} else {}


def _infer_speaker_roles(turns: list[tuple[str, str]]) -> dict[str, str]:
    """Infer roles from transcript cues and abstain on conflicting speaker evidence."""
    cues: dict[str, set[str]] = {}
    acknowledgements: Counter[str] = Counter()
    greetings = set()
    for speaker, text in turns:
        if speaker == "unknown":
            continue
        seen = cues.setdefault(speaker, set())
        text = text.casefold()
        if re.match(r"^\s*dạ\b", text):
            acknowledgements[speaker] += 1
        if _AGENT_GREETING.search(text):
            greetings.add(speaker)
        if _AGENT_CUE.search(text):
            seen.add("agent")
        if _CUSTOMER_CUE.search(text):
            seen.add("customer")
    if len(cues) > 2:
        # Acoustic clustering may split one person into several clusters.
        # Label only clusters with their own clear evidence in that case.
        return {
            speaker: "agent" if speaker in greetings else next(iter(seen))
            for speaker, seen in cues.items()
            if speaker in greetings or len(seen) == 1
        }
    if len(cues) != 2:
        return {}
    # Staff often repeat a customer's request as a question. An explicit shop
    # greeting is stronger evidence than those bare first-person phrases.
    if len(greetings) == 1:
        agent = next(iter(greetings))
        return {speaker: "agent" if speaker == agent else "customer" for speaker in cues}
    if any(len(seen) > 1 for seen in cues.values()):
        return {}
    roles = {speaker: next(iter(seen)) for speaker, seen in cues.items() if seen}
    if len(roles) == 1:
        other = next(iter(cues.keys() - roles.keys()))
        roles[other] = "customer" if "agent" in roles.values() else "agent"
    if not roles:
        first, second = sorted(cues, key=lambda speaker: acknowledgements[speaker], reverse=True)
        if acknowledgements[first] >= 2 and acknowledgements[first] >= acknowledgements[second] + 2:
            return {first: "agent", second: "customer"}
    return roles if len(set(roles.values())) == 2 else {}


def align_words(words, intervals: tuple[DiarizationInterval, ...], *, recording_id: str,
                gap_seconds: float = 1.0, bridge_short_gaps: bool = False) -> tuple[DiarizedWord, ...]:
    """Assign clear speaker matches and preserve unknown when evidence is weak."""
    ordered = sorted(words, key=lambda w: (float(w.start), float(w.end)))
    speakers = []
    for word in ordered:
        start, end = float(word.start), float(word.end)
        if end <= start:
            speaker = "unknown"
        else:
            overlaps: dict[str, float] = {}
            overlap_speakers: set[str] = set()
            for interval in intervals:
                amount = max(0.0, min(end, interval.end) - max(start, interval.start))
                if amount > 0:
                    overlaps[interval.speaker_id] = overlaps.get(interval.speaker_id, 0.0) + amount
                    overlap_speakers.add(interval.speaker_id)
            ranked = sorted(overlaps.items(), key=lambda item: item[1], reverse=True)
            duration = end - start
            single_speaker = len(overlap_speakers) == 1 and ranked[0][1] >= duration * 0.5
            # ASR timestamps may cover phrases that extend slightly across a speaker boundary.
            minor_boundary_overlap = (len(ranked) == 2 and ranked[0][1] >= duration * 0.75
                                      and ranked[1][1] <= duration * 0.2)
            # Speaker intervals can overlap. Summing their coverage double-counts
            # shared time and can reject a clear match near a turn boundary.
            speaker = ranked[0][0] if single_speaker or minor_boundary_overlap else "unknown"
        speakers.append(speaker)

    if bridge_short_gaps:
        index = 1
        while index < len(ordered) - 1:
            if speakers[index] != "unknown":
                index += 1
                continue
            stop = index + 1
            while stop < len(ordered) and speakers[stop] == "unknown":
                stop += 1
            neighbor = speakers[index - 1]
            start = ordered[index].start
            end = max(word.end for word in ordered[index:stop])
            if (stop < len(ordered) and neighbor != "unknown" and neighbor == speakers[stop]
                    and 0 < end - start <= 0.65
                    and 0 <= ordered[stop].start - ordered[index - 1].end <= 0.8
                    and not any(interval.speaker_id != neighbor and interval.end > start
                                and interval.start < end for interval in intervals)):
                speakers[index:stop] = [neighbor] * (stop - index)
            index = stop

    aligned: list[DiarizedWord] = []
    previous_speaker = None
    previous_end = -1.0
    turn = 0
    try:
        namespace = UUID(recording_id)
    except ValueError:
        namespace = uuid5(NAMESPACE_URL, f"audio-recording:{recording_id}")
    for word, speaker in zip(ordered, speakers):
        start, end = float(word.start), float(word.end)
        if speaker != previous_speaker or start - previous_end > gap_seconds:
            turn += 1
        turn_id = str(uuid5(namespace, f"turn-{turn}"))
        aligned.append(DiarizedWord(start, end, str(word.text), speaker, turn_id, "unknown"))
        previous_speaker, previous_end = speaker, end
    return tuple(aligned)
