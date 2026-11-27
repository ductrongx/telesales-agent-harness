"""Local speaker diarization and conservative word-to-speaker alignment."""
from __future__ import annotations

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

    def resolved_model_dir(self) -> Path:
        if self.model_dir is not None:
            return Path(self.model_dir)
        root = Path(__file__).resolve().parents[3] / "models" / "diarization"
        return root / ("sherpa-onnx" if self.backend == "sherpa-onnx" else "pyannote")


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
        if self.config.backend == "sherpa-onnx":
            segmentation = directory / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"
            embedding = directory / "nemo_en_titanet_small.onnx"
            if not segmentation.is_file() or not embedding.is_file():
                raise DiarizationError(
                    f"Diarization models are missing in {directory}; run scripts/download_diarization_models.py"
                )
            try:
                import sherpa_onnx
            except ImportError:
                raise DiarizationError("Install the optional dependency with: pip install .[audio-diarization]") from None
            try:
                config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
                    segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
                        pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                            model=str(segmentation), window_shift_ratio=0.1)),
                    embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                        model=str(embedding), num_threads=self.config.num_threads,
                        provider=self.config.device),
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

    def diarize(self, audio, sample_rate: int) -> tuple[DiarizationInterval, ...]:
        with self._lock:
            if sample_rate != 16000:
                raise DiarizationError("Diarization requires decoded 16 kHz audio")
            intervals = self._diarize_unlocked(audio, sample_rate)
            duration = len(audio) / sample_rate
            for interval in intervals:
                if (not math.isfinite(interval.start) or not math.isfinite(interval.end)
                        or interval.start < 0 or interval.end <= interval.start
                        or interval.end > duration + 1.0 or not interval.speaker_id):
                    raise DiarizationError("Local diarization returned invalid timestamps")
            return intervals

    def _diarize_unlocked(self, audio, sample_rate: int) -> tuple[DiarizationInterval, ...]:
        backend = self._load()
        try:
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


def infer_speaker_roles(turns: list[tuple[str, str]]) -> dict[str, str]:
    """Infer roles from transcript cues and abstain on conflicting speaker evidence."""
    cues: dict[str, set[str]] = {}
    for speaker, text in turns:
        if speaker == "unknown":
            continue
        seen = cues.setdefault(speaker, set())
        text = text.casefold()
        if _AGENT_CUE.search(text):
            seen.add("agent")
        if _CUSTOMER_CUE.search(text):
            seen.add("customer")
    if len(cues) != 2 or any(len(seen) > 1 for seen in cues.values()):
        return {}
    roles = {speaker: next(iter(seen)) for speaker, seen in cues.items() if seen}
    if len(roles) == 1:
        other = next(iter(cues.keys() - roles.keys()))
        roles[other] = "customer" if "agent" in roles.values() else "agent"
    return roles if len(set(roles.values())) == 2 else {}


def align_words(words, intervals: tuple[DiarizationInterval, ...], *, recording_id: str,
                gap_seconds: float = 1.0) -> tuple[DiarizedWord, ...]:
    """Assign only unambiguous temporal overlaps; preserve unknown for gaps/overlap."""
    ordered = sorted(words, key=lambda w: (float(w.start), float(w.end)))
    aligned: list[DiarizedWord] = []
    previous_speaker = None
    previous_end = -1.0
    turn = 0
    try:
        namespace = UUID(recording_id)
    except ValueError:
        namespace = uuid5(NAMESPACE_URL, f"audio-recording:{recording_id}")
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
            covered = sum(overlaps.values())
            duration = end - start
            single_speaker = len(overlap_speakers) == 1 and ranked[0][1] >= duration * 0.5
            # ASR timestamps may cover phrases that extend slightly across a speaker boundary.
            minor_boundary_overlap = (len(ranked) == 2 and ranked[0][1] >= duration * 0.75
                                      and ranked[1][1] <= duration * 0.2)
            speaker = (ranked[0][0] if (single_speaker or minor_boundary_overlap)
                       and covered <= duration + 1e-6 else "unknown")
        if speaker != previous_speaker or start - previous_end > gap_seconds:
            turn += 1
        turn_id = str(uuid5(namespace, f"turn-{turn}"))
        aligned.append(DiarizedWord(start, end, str(word.text), speaker, turn_id, "unknown"))
        previous_speaker, previous_end = speaker, end
    return tuple(aligned)
