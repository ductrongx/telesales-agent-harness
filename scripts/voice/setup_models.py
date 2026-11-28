"""Explicit setup-time install and check of the realtime voice models: one command, everything the hotline needs.

    python scripts/voice/setup_models.py            # download what is missing (STT ~100 MB, TTS + voices ~1 GB), then check
    python scripts/voice/setup_models.py --check    # only check: STT decode, TTS model and voices
    python scripts/voice/setup_models.py --config path/to/voice.yaml   # another config (other model folders)

* STT: hynt/Zipformer-30M-RNNT-6000h (ONNX). Only the four files that are used; never the TorchScript checkpoint.
* TTS: zeroweight-ai/ZeroTTS, with the built-in voices the config names (``kimoanh``, ``quangminh``).
* Silero VAD, Smart Turn v3 and RNNoise come with the Python packages (``uv sync --extra tts --extra voice``).

Everything runs out of the box on CPU; when the CUDA build of ``sherpa-onnx`` + ``nvidia-*`` runtime wheels are
installed on an NVIDIA GPU machine, STT automatically runs on ``cuda`` (`provider: auto` in `configs/voice.yaml`).
The server never downloads models (same rule as diarization): without them the audio endpoints answer 503 and calls by
typing still work.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.voice.config import DEFAULT_CONFIG_PATH, load_voice_config  # noqa: E402
from ecommerce_callcenter_agent.voice.stt import MODEL_FILES  # noqa: E402
from ecommerce_callcenter_agent.voice.tts import configured_zerotts_installed, zerotts_installed  # noqa: E402


def stt_installed(model_dir: Path) -> bool:
    return all((model_dir / name).is_file() for name in MODEL_FILES)


def download_stt(source_repo: str, model_dir: Path) -> None:
    from huggingface_hub import snapshot_download

    model_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading STT {source_repo} -> {model_dir} (about 100 MB, once)")
    snapshot_download(repo_id=source_repo, local_dir=str(model_dir), allow_patterns=list(MODEL_FILES))
    if not stt_installed(model_dir):
        raise RuntimeError(f"Download finished but {model_dir} is incomplete")


def _copy_instead_of_symlink() -> None:
    """Windows without Developer Mode cannot create symlinks, and huggingface_hub sometimes tries anyway and stops with
    WinError 1314 instead of copying. Say "no symlinks" up front: the files are then plain copies, the same layout."""
    if sys.platform != "win32":
        return
    from huggingface_hub import file_download

    file_download.are_symlinks_supported = lambda *_args, **_kwargs: False


def download_tts(repo_id: str, model_dir: Path) -> None:
    """The ZeroTTS model and its built-in voices, into a Hugging Face cache folder: the call (and the layout) zerotts
    itself uses when it loads the model."""
    from zerotts import hub

    _copy_instead_of_symlink()
    model_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading TTS {repo_id} -> {model_dir} (about 1 GB, once)")
    hub.resolve_model_dir(repo_id, cache_dir=str(model_dir))
    if not zerotts_installed(model_dir):
        raise RuntimeError(f"Download finished but {model_dir} has no ZeroTTS model")


def check_stt(config) -> bool:
    import numpy as np

    from ecommerce_callcenter_agent.voice.stt import _load_zipformer

    if not stt_installed(config.stt.model_dir):
        print(f"[FAIL] STT model missing at {config.stt.model_dir}; run without --check")
        return False
    try:
        loaded = _load_zipformer(config.stt)
        recognizer, active_provider = loaded if isinstance(loaded, tuple) else (loaded, "cpu")
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, np.zeros(16000, dtype=np.float32))
        started = time.perf_counter()
        recognizer.decode_stream(stream)
        print(f"[OK]   STT {active_provider}: 1 s decode in {(time.perf_counter() - started) * 1000:.0f} ms")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] STT: {exc}")
        return False


def check_tts(config) -> bool:
    """Load the voice model and every voice the config names (built-in ones come with the model)."""
    from ecommerce_callcenter_agent.voice.tts import ZeroTTSProvider

    if not configured_zerotts_installed(config.tts):
        print(f"[FAIL] ZeroTTS model missing at {config.tts.model_dir}; run without --check")
        return False
    try:
        provider = ZeroTTSProvider(config.tts)
        asyncio.run(provider.load())
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] ZeroTTS model: {exc}")
        return False
    print(f"[OK]   TTS model: {provider.model_source}")
    for role, voice in config.tts.voices.items():
        print(f"[OK]   TTS voice {role}: {voice}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only verify, do not install")
    parser.add_argument("--stt-only", action="store_true", help="install or check Zipformer without TTS")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="voice config (default configs/voice.yaml)")
    args = parser.parse_args()
    config = load_voice_config(args.config)
    if not args.check:
        if not stt_installed(config.stt.model_dir):
            download_stt(config.stt.source_repo, config.stt.model_dir)
        if not args.stt_only and not configured_zerotts_installed(config.tts):
            download_tts(config.tts.repo_id, config.tts.model_dir)
    if args.stt_only:
        return 0 if check_stt(config) else 1
    ok = check_stt(config) & check_tts(config)
    print("Voice models ready." if ok else "Voice models NOT ready.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
