"""Load configs/voice.yaml into typed settings; relative paths resolve against the repo root."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG_PATH = REPO_ROOT / "configs" / "voice.yaml"


def zerotts_checkpoint_present(path: Path) -> bool:
    required = ("config.json", "tokenizer.json", "null_voice_emb.npy", "onnx/text_encoder.onnx",
                "onnx/prefix_step.onnx", "onnx/local_frame_decode.onnx")
    if not all((path / name).is_file() for name in required):
        return False
    codec = path / "onnx" / "codec"
    try:
        files = json.loads((codec / "codec_browser_onnx_meta.json").read_text(encoding="utf-8"))["files"]
        return all((codec / files[key]).is_file() for key in ("decode_full", "decode_step"))
    except (OSError, ValueError, KeyError, TypeError):
        return False


@dataclass(frozen=True)
class SttConfig:
    source_repo: str
    model_dir: Path
    #: Recognizer backend: "zipformer" (sherpa-onnx) or "whisper" (faster-whisper CTranslate2, e.g. large-v3-turbo).
    backend: str = "zipformer"
    #: Execution provider: "auto" (CUDA when available, else CPU), "cpu", or "cuda".
    provider: str = "auto"
    #: CPU threads of the recognizer when running on CPU.
    num_threads: int = 2
    partial_interval_ms: int = 800
    max_utterance_s: float = 10.0
    #: Whisper model id or local CTranslate2 path when ``backend == "whisper"`` (e.g. "turbo").
    whisper_model: str = "turbo"
    compute_type: str = "float16"
    beam_size: int = 2
    min_logprob: float = -1.0
    overlap_final_decode: bool = True


@dataclass(frozen=True)
class TtsConfig:
    provider: str
    repo_id: str
    model_dir: Path
    voices_dir: Path
    voices: dict[str, str]
    num_threads: int = 2
    #: Max concurrent ZeroTTS synthesis threads. Keeping this at 1 prevents concurrent calls / next-sentence
    #: prefetch from saturating P-cores and spilling onto E-cores (where RTF degrades 2-4x).
    max_concurrent: int = 1
    lead_ms: int = 300
    #: Upper bound of the adaptive head start (``lead_ms`` is its floor): what a long sentence may be held back.
    max_lead_ms: int = 3200
    #: ZeroTTS chunk schedule in 80 ms frames: the first chunk, then doubling up to the cap. A small cap
    #: delivers audio steadily (little lead needed); a large one saves codec overhead (design Appendix B).
    first_chunk_frames: int = 1
    max_chunk_frames: int = 16
    #: Optional folder (relative to repo root) to persist pre-synthesized stock filler clips across restarts.
    cache_dir: str = ".cache/voice_stock"
    #: Prefer a local checkpoint when its inference graphs are installed.
    checkpoint_dir: Path | None = None

    @property
    def model_source(self) -> str | Path:
        checkpoint = self.checkpoint_dir
        if checkpoint is not None and zerotts_checkpoint_present(checkpoint):
            return checkpoint
        return self.repo_id


@dataclass(frozen=True)
class TurnConfig:
    vad_min_silence_ms: int = 200
    commit_confident_ms: int = 200
    commit_max_ms: int = 1300
    smart_turn_threshold: float = 0.5
    #: A "dạ" is offered in a pause of at most ``cue_max_pause_ms`` after ``cue_min_speech_ms`` of speech
    #: when Smart Turn says the customer is not done (below ``cue_max_smart_turn``).
    cue_min_speech_ms: int = 6000
    cue_max_pause_ms: int = 400
    cue_max_smart_turn: float = 0.5


@dataclass(frozen=True)
class FillerConfig:
    # Accept the legacy timer keys in existing configuration files.
    #: Minimum time after turn commit before a matching, active lookup can get a wait line.
    first_after_ms: int = 850
    pre_tool_after_ms: int = 0
    #: Longer wait on purely conversational / closing / acknowledgement turns before a brief "Dạ vâng ạ."
    conversational_after_ms: int = 1300
    #: Post-playout silence (ms after the previous filler finished playing) before saying a "still working" line.
    repeat_every_ms: int = 6500
    #: Hard cap on fillers spoken in a single customer turn so a slow turn never babbles endlessly.
    max_per_turn: int = 3


@dataclass(frozen=True)
class BargeInConfig:
    min_speech_ms: int = 300


@dataclass(frozen=True)
class BackchannelConfig:
    min_gap_ms: int = 5000
    gain: float = 0.5                   # of speech level
    words: list = field(default_factory=lambda: ["Dạ", "Vâng"])


@dataclass(frozen=True)
class AudioConfig:
    input_rate: int = 16000
    output_rate: int = 48000
    #: Network + jitter buffer between the server's last sample and the customer's ear: a turn counts as
    #: finished this long after its last sample left.
    playout_delay_ms: int = 120


@dataclass(frozen=True)
class CallsConfig:
    max_concurrent: int = 4
    replay_events: int = 200
    #: A call made while the audio models are installed waits this long for the browser's WebRTC offer
    #: before the agent greets anyway (text-only callers).
    audio_wait_ms: int = 30000
    #: A WebRTC connection that has not come up in this long is given up (it holds one of ``max_concurrent`` slots).
    connect_timeout_s: int = 15
    #: A folder (relative to the repo root) where every utterance the server heard is saved as a WAV with what STT made
    #: of it, to find out why speech is misheard. Empty: nothing is saved.
    capture_dir: str = ""
    #: STUN/TURN URLs. Empty: host candidates only, which is enough on localhost and one LAN.
    ice_servers: list = field(default_factory=list)


@dataclass(frozen=True)
class VoiceConfig:
    stt: SttConfig
    tts: TtsConfig
    turn: TurnConfig = field(default_factory=TurnConfig)
    filler: FillerConfig = field(default_factory=FillerConfig)
    barge_in: BargeInConfig = field(default_factory=BargeInConfig)
    backchannel: BackchannelConfig = field(default_factory=BackchannelConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    calls: CallsConfig = field(default_factory=CallsConfig)


def _build(cls, raw: dict[str, Any] | None, section: str):
    raw = dict(raw or {})
    known = {f.name for f in fields(cls)}
    unknown = set(raw) - known
    if unknown:
        raise ValueError(f"Unknown key(s) in voice config [{section}]: {', '.join(sorted(unknown))}")
    for f in fields(cls):
        if f.name not in raw:
            continue
        if f.type in ("Path", Path) or (f.type in ("Path | None", Path | None) and raw[f.name] is not None):
            raw[f.name] = _resolve(raw[f.name])
    return cls(**raw)


def _resolve(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else REPO_ROOT / path


def load_voice_config(path: str | Path = DEFAULT_CONFIG_PATH) -> VoiceConfig:
    import os

    with Path(path).open(encoding="utf-8") as stream:
        raw = yaml.safe_load(stream) or {}
    env_provider = os.environ.get("VOICE_STT_PROVIDER", "").strip().lower()
    if env_provider in ("auto", "cuda", "cpu") and isinstance(raw.get("stt"), dict):
        raw["stt"] = {**raw["stt"], "provider": env_provider}
    sections = {"stt": SttConfig, "tts": TtsConfig, "turn": TurnConfig, "filler": FillerConfig,
                "barge_in": BargeInConfig, "backchannel": BackchannelConfig, "audio": AudioConfig, "calls": CallsConfig}
    unknown = set(raw) - set(sections)
    if unknown:
        raise ValueError(f"Unknown voice config section(s): {', '.join(sorted(unknown))}")
    missing = {"stt", "tts"} - set(raw)
    if missing:
        raise ValueError(f"Voice config needs section(s): {', '.join(sorted(missing))}")
    config = VoiceConfig(**{name: _build(cls, raw.get(name), name)
                            for name, cls in sections.items() if name in raw})
    return config
