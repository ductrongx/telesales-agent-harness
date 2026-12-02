"""Explicit setup-time install and check of the realtime voice models: one command, everything the hotline needs.

    python scripts/voice/setup_models.py            # install the selected STT and ZeroTTS, then check
    python scripts/voice/setup_models.py --check    # only check: STT decode, TTS model and voices
    python scripts/voice/setup_models.py --config path/to/voice.yaml   # another config (other model folders)

* STT: Whisper or Zipformer, as selected in the YAML. Use --stt-only --backend zipformer for file ASR.
* TTS: zeroweight-ai/ZeroTTS, with the built-in voices the config names (``baotrang``, ``quangminh``).
* Silero VAD, Smart Turn v3 and RNNoise come with the Python packages (``uv sync --extra tts --extra voice``).

Run this script with the project's .venv. Downloads happen here, not during calls.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import shutil
import subprocess
import sys
import sysconfig
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.voice.config import (  # noqa: E402
    DEFAULT_CONFIG_PATH, SttConfig, TtsConfig, load_voice_config, zerotts_checkpoint_present,
)
from ecommerce_callcenter_agent.voice.dependencies import check_onnx_runtime  # noqa: E402
from ecommerce_callcenter_agent.voice.gpu import nvidia_bin_dirs  # noqa: E402
from ecommerce_callcenter_agent.voice.stt import (  # noqa: E402
    MODEL_FILES, ZipformerSTT, resolve_whisper_model, stt_model_present,
)
from ecommerce_callcenter_agent.voice.tts import cached_zerotts_checkpoint  # noqa: E402

_INT8_GRAPHS = ("text_encoder.onnx", "prefix_step.onnx", "local_frame_decode.onnx")
_WINDOWS_CUDA_PACKAGES = (
    "nvidia-cublas-cu12==12.6.4.1",
    "nvidia-cudnn-cu12==9.6.0.74",
    "nvidia-cuda-runtime-cu12==12.6.77",
    "nvidia-cuda-nvrtc-cu12==12.6.85",
)


@contextmanager
def staging_directory(parent: Path):
    # Windows can give TemporaryDirectory an owner-only ACL. Renaming its
    # contents into place preserves that ACL, so inherit permissions from parent.
    staging = parent / f".zerotts-int8-{uuid4().hex}"
    staging.mkdir()
    try:
        yield staging
    finally:
        shutil.rmtree(staging)


def _prepare_windows_whisper_cuda(config: SttConfig) -> None:
    """Install the tested CUDA libraries in the setup interpreter on NVIDIA Windows hosts."""
    if sysconfig.get_platform() != "win-amd64" or config.provider.lower() not in {"auto", "cuda"}:
        return
    import ctranslate2

    try:
        if ctranslate2.get_cuda_device_count() == 0:
            return
    except (OSError, RuntimeError):
        return  # The runtime STT check reports the CPU fallback if the driver is unavailable.
    dirs = [*nvidia_bin_dirs(), *(Path(p) for p in os.get_exec_path() if p)]
    if all(any((directory / dll).is_file() for directory in dirs)
           for dll in ("cublas64_12.dll", "cudnn64_9.dll", "cudart64_12.dll")):
        return
    uv = shutil.which("uv")
    if uv is None:
        print("[WARN] CUDA libraries missing. Run setup through uv to install them.", flush=True)
        return
    print("Installing NVIDIA CUDA libraries for Whisper (about 1 GB, once)", flush=True)
    try:
        subprocess.run(
            [uv, "pip", "install", "--python", sys.executable, "--index-url",
             "https://pypi.org/simple", *_WINDOWS_CUDA_PACKAGES], check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"[WARN] CUDA library installation failed ({exc}); checking Whisper with CPU fallback.", flush=True)
    finally:
        importlib.invalidate_caches()


def prepare_stt(config: SttConfig) -> None:
    if config.backend.lower() == "whisper":
        _prepare_windows_whisper_cuda(config)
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


def prepare_tts(config: TtsConfig) -> None:
    checkpoint = config.checkpoint_dir
    if checkpoint is not None and zerotts_checkpoint_present(checkpoint):
        return

    source = cached_zerotts_checkpoint(config.model_dir, config.repo_id)
    if source is None:
        download_tts(config.repo_id, config.model_dir)
        source = cached_zerotts_checkpoint(config.model_dir, config.repo_id)
        if source is None:
            raise RuntimeError(f"Download finished but {config.model_dir} has no complete ZeroTTS model")
    if checkpoint is None:
        return
    destination, original = checkpoint.resolve(), source.resolve()
    if destination.is_relative_to(original) or original.is_relative_to(destination):
        raise ValueError(f"ZeroTTS INT8 destination must be separate from the source checkpoint: {source}")

    try:
        from onnxruntime import GraphOptimizationLevel, InferenceSession, SessionOptions
        from onnxruntime.quantization import QuantType, quantize_dynamic
    except ImportError as exc:
        raise RuntimeError("ZeroTTS INT8 build requires ONNX. Run uv sync --locked --extra tts --extra voice.") from exc

    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with staging_directory(checkpoint.parent) as temporary:
        staging = temporary / "model"
        graphs = source / "onnx"
        shutil.copytree(source, staging, copy_function=shutil.copyfile,
                        ignore=lambda directory, _: _INT8_GRAPHS if Path(directory) == graphs else ())
        options = SessionOptions()
        options.graph_optimization_level = GraphOptimizationLevel.ORT_ENABLE_BASIC
        options.intra_op_num_threads = config.num_threads
        # ZeroTTS folds Identity nodes before quantizing constant MatMul weights.
        # https://github.com/zeroweight-ai/ZeroTTS/blob/main/tools/quantize_onnx_int8.py
        for graph in _INT8_GRAPHS:
            print(f"Building ZeroTTS INT8: {graph}", flush=True)
            folded = temporary / graph
            options.optimized_model_filepath = str(folded)
            InferenceSession(str(graphs / graph), options, providers=["CPUExecutionProvider"])
            quantize_dynamic(folded, staging / "onnx" / graph, weight_type=QuantType.QInt8,
                             op_types_to_quantize=["MatMul"])
            folded.unlink()
        if not check_tts(replace(config, checkpoint_dir=staging)):
            raise RuntimeError("Generated ZeroTTS INT8 checkpoint failed verification")
        if zerotts_checkpoint_present(checkpoint):
            return
        backup = None
        if checkpoint.exists():
            backup = checkpoint.with_name(f".zerotts-incomplete-{uuid4().hex}")
            checkpoint.rename(backup)
        try:
            staging.rename(checkpoint)
        except OSError:
            if backup is not None and not checkpoint.exists():
                backup.rename(checkpoint)
            if not zerotts_checkpoint_present(checkpoint):
                raise
        if backup is not None and backup.exists():
            print(f"Previous incomplete checkpoint saved at {backup}")
        print(f"Installed ZeroTTS INT8 at {checkpoint}")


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


def tts_model_present(config: TtsConfig) -> bool:
    if config.checkpoint_dir is not None:
        return zerotts_checkpoint_present(config.checkpoint_dir)
    return cached_zerotts_checkpoint(config.model_dir, config.repo_id) is not None


def check_tts(config: TtsConfig) -> bool:
    """Load the voice model and every voice the config names (built-in ones come with the model)."""
    from ecommerce_callcenter_agent.voice.tts import ZeroTTSProvider

    try:
        if not tts_model_present(config):
            location = config.checkpoint_dir or config.model_dir
            print(f"[FAIL] Configured ZeroTTS checkpoint missing or incomplete at {location}; run without --check")
            return False
        provider = ZeroTTSProvider(config)
        asyncio.run(provider.load())
    except PermissionError as exc:
        print(f"[FAIL] ZeroTTS checkpoint access denied. Check folder permissions: {exc}")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] ZeroTTS model: {exc}")
        return False
    print(f"[OK]   TTS model: {provider.model_source}")
    for role, voice in config.voices.items():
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
            if not args.stt_only:
                prepare_tts(config.tts)
    except Exception as exc:  # CLI error carries exactly which dependency or asset failed.
        print(f"[FAIL] {exc}")
        return 1
    if args.stt_only:
        return 0 if check_stt(config.stt) else 1
    ok = check_stt(config.stt) & check_tts(config.tts)
    print("Voice models ready." if ok else "Voice models NOT ready.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
