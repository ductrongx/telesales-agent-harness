"""Explicit setup-time install and check of the realtime voice models.

    python scripts/voice/setup_models.py            # convert PhoWhisper if missing, then check
    python scripts/voice/setup_models.py --check    # only check: GPU, STT decode, TTS voices

PhoWhisper is published as a Transformers checkpoint; it is converted once to CTranslate2 for
faster-whisper. The server never downloads or converts models (same rule as diarization).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.voice.config import load_voice_config  # noqa: E402
from ecommerce_callcenter_agent.voice.gpu import prepare_cuda  # noqa: E402

CT2_FILES = ("model.bin", "config.json", "tokenizer.json", "preprocessor_config.json", "vocabulary.json")


def stt_installed(model_dir: Path) -> bool:
    return all((model_dir / name).is_file() for name in CT2_FILES)


def convert_stt(source_repo: str, model_dir: Path) -> None:
    converter = shutil.which("ct2-transformers-converter",
                             path=str(Path(sys.executable).parent))
    if converter is None:
        raise RuntimeError("ct2-transformers-converter not found; install the project with `uv sync`")
    model_dir.parent.mkdir(parents=True, exist_ok=True)
    print(f"Converting {source_repo} → {model_dir} (downloads the checkpoint once)")
    subprocess.run([converter, "--model", source_repo, "--output_dir", str(model_dir),
                    "--copy_files", "tokenizer.json", "preprocessor_config.json",
                    "--quantization", "float16", "--force"], check=True)
    if not stt_installed(model_dir):
        raise RuntimeError(f"Conversion finished but {model_dir} is incomplete")


def check_stt(config) -> bool:
    import numpy as np
    from faster_whisper import WhisperModel

    if not stt_installed(config.stt.model_dir):
        print(f"[FAIL] STT model missing at {config.stt.model_dir}; run without --check")
        return False
    ok = True
    devices = [("cpu", config.stt.cpu_compute_type)]
    if config.stt.device == "cuda":
        if prepare_cuda():
            devices.insert(0, ("cuda", config.stt.compute_type))
        else:
            print("[WARN] No usable CUDA device: STT will run on CPU (slower, see design Appendix A)")
    audio = np.zeros(16000, dtype=np.float32)
    for device, compute in devices:
        try:
            model = WhisperModel(str(config.stt.model_dir), device=device, compute_type=compute)
            started = time.perf_counter()
            list(model.transcribe(audio, language="vi", beam_size=1, without_timestamps=True)[0])
            print(f"[OK]   STT {device}/{compute}: 1 s decode in {(time.perf_counter() - started) * 1000:.0f} ms")
        except Exception as exc:
            print(f"[FAIL] STT {device}/{compute}: {exc}")
            ok = False
    return ok


def check_tts(config) -> bool:
    voices_dir = config.tts.voices_dir
    if not config.tts.model_dir.is_dir():
        print(f"[FAIL] ZeroTTS model dir missing: {config.tts.model_dir}")
        return False
    ok = True
    for role, voice in config.tts.voices.items():
        pack = voices_dir / voice
        if (pack / "voice.npz").is_file():
            print(f"[OK]   TTS voice {role}: {voice}")
        else:
            print(f"[FAIL] TTS voice {role}: {pack / 'voice.npz'} not found "
                  "(install the pack zip, see dataset/genaration/tts/config.yml)")
            ok = False
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only verify, do not install")
    args = parser.parse_args()
    config = load_voice_config()
    if not args.check and not stt_installed(config.stt.model_dir):
        convert_stt(config.stt.source_repo, config.stt.model_dir)
    ok = check_stt(config) & check_tts(config)
    print("Voice models ready." if ok else "Voice models NOT ready.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
