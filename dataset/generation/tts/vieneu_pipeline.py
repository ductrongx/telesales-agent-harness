"""CPU-only VieNeu v3 Turbo dialogue synthesis from existing ground truth."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import yaml

from .load_data import Dialogue, load_data

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = Path(__file__).with_name("vieneu_config.yml")
REPORT_DIR = ROOT / "reports" / "tts_vieneu"
_DLL_DIRECTORY_HANDLES = []
_CLIPPED_SAMPLES = 0
VOICE_TEST_TEXT = (
    "Dạ, rứa chị lấy đôi giày Run Lai Một sai bốn mươi ba, giá một triệu "
    "ba trăm bốn mươi nghìn đồng nha. Em xác nhận số điện thoại không chín "
    "một hai, ba bốn năm, sáu bảy tám chín. Chị cần thêm chi nữa không ạ?"
)


def resolve_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--dialogue-id", action="append", help="Select one or more dialogue IDs")
    parser.add_argument("--output-dir", type=str)
    parser.add_argument("--agent-voice", help="Exact configured Southern female preset name")
    parser.add_argument("--allow-proxy-accent", action="store_true", help="Use the configured Central customer presets for explicitly selected non-Central dialogues")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--voices-only", action="store_true", help="Generate the four voice check WAVs only")
    parser.add_argument("--dialogues-only", action="store_true", help="Generate dialogue WAVs only")
    return parser.parse_args(argv)


def load_vieneu(model_config: dict[str, Any]):
    """Force the v3 Turbo ONNX engine; never allow automatic GPU or remote selection."""
    if sys.platform == "win32":
        # The environment's msvc-runtime wheel installs its DLLs under Scripts.
        # Python 3.8+ does not search PATH for extension-module dependencies.
        _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(str(Path(sys.prefix) / "Scripts")))
    from vieneu import Vieneu

    if model_config.get("repo_id") != "pnnbao-ump/VieNeu-TTS-v3-Turbo":
        raise ValueError("Only the official VieNeu-TTS-v3-Turbo repository is supported")
    model = Vieneu(
        mode="v3turbo",
        backend="onnx",
        device="cpu",
        backbone_repo=model_config["repo_id"],
        precision=model_config.get("precision", "fp32"),
        threads=int(model_config.get("threads", 4)),
    )
    if int(model.sample_rate) != 48000:
        raise RuntimeError(f"Expected native VieNeu Turbo 48 kHz output, got {model.sample_rate}")
    return model


def voice_ids(model, voices: dict[str, str]) -> dict[str, str]:
    available = {str(voice_id): str(voice_id) for _label, voice_id in model.list_preset_voices()}
    # Resolve by exact canonical ID or exact display label, with no substitutions.
    labels = {str(label).split(" (", 1)[0]: str(voice_id) for label, voice_id in model.list_preset_voices()}
    resolved = {}
    for key, requested in voices.items():
        if requested in available:
            resolved[key] = available[requested]
        elif requested in labels:
            resolved[key] = labels[requested]
        else:
            raise RuntimeError(
                f"Required VieNeu preset {requested!r} for {key} is unavailable. "
                f"Available IDs: {sorted(available)}"
            )
    return resolved


def synthesize_wave(model, text: str, voice_id: str) -> np.ndarray:
    global _CLIPPED_SAMPLES
    audio = np.asarray(model.infer(text, voice=voice_id), dtype=np.float32)
    if audio.ndim != 1 or audio.size == 0 or not np.isfinite(audio).all():
        raise ValueError(f"VieNeu returned invalid mono waveform for voice {voice_id!r}")
    if not np.any(audio):
        raise ValueError(f"VieNeu returned silence for voice {voice_id!r}")
    peak = float(np.max(np.abs(audio)))
    if peak > 1.0:
        clipped = int(np.count_nonzero(np.abs(audio) > 1.0))
        _CLIPPED_SAMPLES += clipped
        print(f"Warning: clipped {clipped} samples at peak {peak:.3f} for voice {voice_id}", flush=True)
        audio = np.clip(audio, -1.0, 1.0)
    return audio


def atomic_write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".wav", dir=path.parent)
    os.close(fd)
    temporary = Path(temp_name)
    try:
        sf.write(str(temporary), samples, sample_rate, format="WAV", subtype="PCM_16")
        info = sf.info(str(temporary))
        readback, read_sr = sf.read(str(temporary), dtype="float32")
        if info.channels != 1 or read_sr != sample_rate or info.subtype != "PCM_16":
            raise ValueError(f"Invalid generated WAV: {info}")
        if readback.ndim != 1 or not readback.size or not np.isfinite(readback).all() or not np.any(readback):
            raise ValueError(f"Generated WAV failed audio validation: {temporary}")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def generate_voice_samples(model, resolved: dict[str, str], sample_rate: int, overwrite: bool) -> list[dict[str, Any]]:
    samples_dir = REPORT_DIR / "pilot" / "voices"
    results = []
    for key, filename in (
        ("customer_trung_male", "quang_son.wav"),
        ("customer_trung_female", "ngoc_tran.wav"),
        ("agent_nam_female", "thuc_doan.wav"),
    ):
        # The task requested four individual voice samples; Thùy Dung is also
        # rendered here for an auditable comparison even though Thục Đoan is
        # the selected production agent preset in this unattended run.
        required_key = key
        voice_id = resolved[required_key]
        path = samples_dir / filename
        if overwrite or not path.is_file():
            start = time.perf_counter()
            audio = synthesize_wave(model, VOICE_TEST_TEXT, voice_id)
            atomic_write_wav(path, audio, sample_rate)
            elapsed = time.perf_counter() - start
        else:
            elapsed = 0.0
        info = sf.info(str(path))
        results.append({"file": str(path.relative_to(ROOT)).replace("\\", "/"), "voice_key": key,
                        "voice_id": voice_id, "sample_rate": info.samplerate,
                        "duration_seconds": round(info.duration, 3), "inference_seconds": round(elapsed, 3),
                        "rtf": round(elapsed / info.duration, 4) if elapsed else None,
                        "text": VOICE_TEST_TEXT})
    # Fourth required preset comparison sample.
    thuy_dung_id = next((voice_id for label, voice_id in model.list_preset_voices()
                         if str(label).split(" (", 1)[0] == "Thùy Dung" or str(voice_id) == "Thùy Dung"), None)
    if thuy_dung_id is None:
        raise RuntimeError("Required VieNeu preset 'Thùy Dung' is unavailable; no voice fallback was used")
    path = samples_dir / "thuy_dung.wav"
    if overwrite or not path.is_file():
        start = time.perf_counter()
        audio = synthesize_wave(model, VOICE_TEST_TEXT, str(thuy_dung_id))
        atomic_write_wav(path, audio, sample_rate)
        elapsed = time.perf_counter() - start
    else:
        elapsed = 0.0
    info = sf.info(str(path))
    results.append({"file": str(path.relative_to(ROOT)).replace("\\", "/"), "voice_key": "agent_nam_female_candidate",
                    "voice_id": str(thuy_dung_id), "sample_rate": info.samplerate,
                    "duration_seconds": round(info.duration, 3), "inference_seconds": round(elapsed, 3),
                    "rtf": round(elapsed / info.duration, 4) if elapsed else None,
                    "text": VOICE_TEST_TEXT})
    return results


def is_central(dialogue: Dialogue) -> bool:
    return dialogue.customer_region == "trung" and dialogue.customer_gender in ("m", "f")


def generate_dialogue(model, dialogue: Dialogue, output: Path, resolved: dict[str, str],
                      pause_ms: int, sample_rate: int, agent_voice: str, customer_voice: str | None = None) -> dict[str, Any]:
    clipped_before = _CLIPPED_SAMPLES
    started = time.perf_counter()
    pieces: list[np.ndarray] = []
    segments: list[dict[str, Any]] = []
    offset = 0
    silence = np.zeros(round(sample_rate * pause_ms / 1000), dtype=np.float32)
    if customer_voice is None:
        gender = "male" if dialogue.customer_gender == "m" else "female"
        customer_voice = resolved[f"customer_trung_{gender}"]
    for index, turn in enumerate(dialogue.turns):
        voice_id = customer_voice if turn.speaker == "C" else agent_voice
        audio = synthesize_wave(model, turn.text, voice_id)
        start_seconds = offset / sample_rate
        pieces.append(audio)
        offset += audio.size
        segments.append({"idx": turn.idx, "speaker": turn.speaker, "voice_id": voice_id,
                         "text": turn.text, "start": round(start_seconds, 4),
                         "end": round(offset / sample_rate, 4)})
        if index < len(dialogue.turns) - 1 and silence.size:
            pieces.append(silence)
            offset += silence.size
    waveform = np.concatenate(pieces)
    atomic_write_wav(output, waveform, sample_rate)
    elapsed = time.perf_counter() - started
    info = sf.info(str(output))
    result = {"dialogue_id": dialogue.id,
              "customer_voice": customer_voice,
              "agent_voice": agent_voice, "model_version": "VieNeu-TTS-v3-Turbo / vieneu 3.8.5",
              "sample_rate": info.samplerate, "channels": info.channels, "subtype": info.subtype,
              "turn_count": len(dialogue.turns), "duration_seconds": round(info.duration, 3),
              "inference_seconds": round(elapsed, 3),
              "rtf": round(elapsed / info.duration, 4) if info.duration else None,
              "clipped_samples": _CLIPPED_SAMPLES - clipped_before,
              "peak_ram_mb": None, "errors": [],
              "wav": str(output.relative_to(ROOT)).replace("\\", "/")}
    sidecar = output.with_suffix(".segments.json")
    sidecar.write_text(json.dumps({"dialogue_id": dialogue.id, "sample_rate": sample_rate,
                                   "segments": segments}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result["segments"] = str(sidecar.relative_to(ROOT)).replace("\\", "/")
    return result


def append_progress(result: dict[str, Any]) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), **result}
    with (REPORT_DIR / "05_generation_progress.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = yaml.safe_load(args.config.read_text(encoding="utf-8-sig"))
    model_config = config["model"]
    dataset = config["dataset"]
    generation = config.get("generation", {})
    voices = config["voices"]
    sample_rate = int(generation.get("target_sample_rate", 48000))
    if sample_rate != 48000:
        raise ValueError("VieNeu v3 Turbo output is fixed at 48 kHz in this pipeline")
    pause_ms = int(generation.get("pause_ms", 300))
    if pause_ms < 0:
        raise ValueError("pause_ms must be nonnegative")
    all_dialogues = load_data(resolve_path(dataset["input_file"]), args.dialogue_id)
    if args.allow_proxy_accent and not args.dialogue_id:
        raise ValueError("--allow-proxy-accent requires explicit dialogue IDs")
    selected = all_dialogues if args.allow_proxy_accent else [d for d in all_dialogues if is_central(d) or d.id in config.get("dialogue_voices", {})]
    if args.dialogue_id and len(selected) != len(all_dialogues):
        wrong = sorted(d.id for d in all_dialogues if not is_central(d))
        raise ValueError(f"Selected dialogue(s) outside Central customer set: {', '.join(wrong)}")
    counts = {gender: sum(d.customer_gender == gender for d in selected) for gender in ("m", "f")}
    print(f"Selected {len(selected)} dialogues: {counts['m']} male, {counts['f']} female", flush=True)
    model = load_vieneu(model_config)
    resolved = voice_ids(model, voices)
    resolved["agent_nam_female_candidate"] = next(
        (str(voice_id) for label, voice_id in model.list_preset_voices()
         if str(label).split(" (", 1)[0] == "Thùy Dung" or str(voice_id) == "Thùy Dung"), "")
    if not resolved["agent_nam_female_candidate"]:
        raise RuntimeError("Required VieNeu preset 'Thùy Dung' is unavailable; no voice fallback was used")
    requested_agent = args.agent_voice or voices["agent_nam_female"]
    agent_matches = [voice_id for key, voice_id in resolved.items()
                     if voices.get(key) == requested_agent]
    if not agent_matches:
        raise ValueError(f"Agent preset {requested_agent!r} is not an exact configured voice")
    active_agent_voice = agent_matches[0]
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "03_voice_mapping.json").write_text(json.dumps({
        "sdk": "vieneu==3.8.5", "model": model_config["repo_id"], "backend": "onnx",
        "device": "cpu", "voices": resolved,
        "production_agent_selection": "Thục Đoan (first requested production candidate; user requested generation without waiting)"
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    results: list[dict[str, Any]] = []
    if not args.dialogues_only:
        results.extend(generate_voice_samples(model, resolved, sample_rate, args.overwrite))
    if not args.voices_only:
        output_dir = resolve_path(args.output_dir or dataset["output_dir"])
        for dialogue in selected:
            target = output_dir / f"{dialogue.id}.wav"
            if target.is_file() and generation.get("resume", True) and not args.overwrite:
                print(f"Resume skip: {dialogue.id}", flush=True)
                continue
            print(f"Generating {dialogue.id}: {len(dialogue.turns)} turns", flush=True)
            try:
                voice_override = config.get("dialogue_voices", {}).get(dialogue.id)
                result = generate_dialogue(model, dialogue, target, resolved, pause_ms,
                                           sample_rate,
                                           resolved[voice_override["agent"]] if voice_override else active_agent_voice,
                                           resolved[voice_override["customer"]] if voice_override else None)
            except Exception as exc:
                append_progress({"dialogue_id": dialogue.id, "status": "failed", "error": repr(exc)})
                raise
            append_progress({"status": "generated", **result})
            results.append(result)
            print(f"Saved {result['wav']} ({result['duration_seconds']}s, RTF {result['rtf']})", flush=True)
    result_file = REPORT_DIR / "04_pilot_results.json"
    previous = json.loads(result_file.read_text(encoding="utf-8")) if result_file.is_file() else {}
    previous.update({"voice_samples": results if not args.dialogues_only else previous.get("voice_samples", []),
                     "dialogues": [r for r in results if "dialogue_id" in r]})
    result_file.write_text(json.dumps(previous, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if hasattr(model, "close"):
        model.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
