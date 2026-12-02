"""Explicit setup-time install and check of the realtime voice models: one command, everything the hotline needs.

    python scripts/voice/setup_models.py            # install the selected STT and ZeroTTS, then check
    python scripts/voice/setup_models.py --check    # only check: STT decode, TTS model and voices
    python scripts/voice/setup_models.py --config path/to/voice.yaml   # another config (other model folders)

* STT: Whisper or Zipformer, as selected in the YAML. Use --stt-only --backend zipformer for file ASR.
* TTS: zeroweight-ai/ZeroTTS, with the built-in voices the config names (``kimoanh``, ``quangminh``).
* Silero VAD, Smart Turn v3 and RNNoise come with the Python packages (``uv sync --extra tts --extra voice``).

Run this script with the project's .venv. Downloads happen here, not during calls.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import replace
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.voice.config import DEFAULT_CONFIG_PATH, SttConfig, load_voice_config  # noqa: E402
from ecommerce_callcenter_agent.voice.dependencies import check_onnx_runtime  # noqa: E402
from ecommerce_callcenter_agent.voice.stt import (  # noqa: E402
    MODEL_FILES, ZipformerSTT, resolve_whisper_model, stt_model_present,
)
from ecommerce_callcenter_agent.voice.tts import configured_zerotts_installed, zerotts_installed  # noqa: E402


def prepare_stt(config: SttConfig) -> None:
    if stt_model_present(config):
        return
    if config.backend.lower() == "whisper":
        _copy_instead_of_symlink()
        print(f"Downloading Whisper {config.whisper_model}")
        resolve_whisper_model(config, local_only=False)
        return

    from huggingface_hub import snapshot_download

    config.model_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading STT {config.source_repo} -> {config.model_dir} (about 100 MB, once)")
    snapshot_download(repo_id=config.source_repo, local_dir=str(config.model_dir), allow_patterns=list(MODEL_FILES))
    if not stt_model_present(config):
        raise RuntimeError(f"Download finished but {config.model_dir} is incomplete")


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
    if not zerotts_installed(model_dir, repo_id):
        raise RuntimeError(f"Download finished but {model_dir} has no ZeroTTS model")


def check_stt(config: SttConfig) -> bool:
    import numpy as np

    async def decode():
        stt = ZipformerSTT(config)
        try:
            await stt.load()
            result = await stt.transcribe(np.zeros(16000, dtype=np.float32), call_id="setup", final=True)
            print(f"[OK]   STT {config.backend} ({stt.active_provider}): 1 s decode in {result.decode_ms} ms")
        finally:
            stt.close()

    try:
        if not stt_model_present(config):
            raise FileNotFoundError(f"{config.backend} model missing or incomplete; run without --check")
        asyncio.run(decode())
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
    if config.tts.checkpoint_dir and provider.model_source != config.tts.checkpoint_dir:
        print(f"[INFO] INT8 checkpoint missing or incomplete at {config.tts.checkpoint_dir}; using cached ZeroTTS")
    for role, voice in config.tts.voices.items():
        print(f"[OK]   TTS voice {role}: {voice}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only verify, do not install")
    parser.add_argument("--stt-only", action="store_true", help="install or check STT without TTS")
    parser.add_argument("--backend", choices=("whisper", "zipformer"), help="override STT for this command only")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="voice config (default configs/voice.yaml)")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", override=False)
    config = load_voice_config(args.config)
    if args.backend:
        config = replace(config, stt=replace(config.stt, backend=args.backend))
    try:
        if not args.stt_only:
            check_onnx_runtime()
        if not args.check:
            prepare_stt(config.stt)
            if not args.stt_only and not configured_zerotts_installed(config.tts):
                download_tts(config.tts.repo_id, config.tts.model_dir)
    except Exception as exc:  # CLI error carries exactly which dependency or asset failed.
        print(f"[FAIL] {exc}")
        return 1
    if args.stt_only:
        return 0 if check_stt(config.stt) else 1
    ok = check_stt(config.stt) & check_tts(config)
    print("Voice models ready." if ok else "Voice models NOT ready.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
