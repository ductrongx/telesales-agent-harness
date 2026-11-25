"""Benchmark VietASR int8 ONNX through sherpa-onnx on frozen ASR v2 IDs."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text
from asr_v2_phoasr import FIXED_IDS, load_audio

MODEL_REVISION = "46adacf22d379e3d6b860d5d08e9fb02cbc122ea"
MODEL_HASHES = {
    "encoder.int8.onnx": "571b7801b887b1ec65630ef3adcf6c3fed610ccdaf4b8c4f8af9d2bbe558331d",
    "decoder.int8.onnx": "7158b5a057fc56a03df5a95ebc5307d5a58bd67c3180b80c4068056104a9d41c",
    "joiner.int8.onnx": "857ed7495ac0d7b109fe881a45ed56e0b54de279adc35c9364bfc721358f599a",
    "tokens.txt": "bcf511255ff5a63c6572885accac84265203fba0be304b7243cb912c3975d1e4",
}


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write(path: Path, value) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        nxt = [i]
        for j, y in enumerate(b, 1):
            nxt.append(min(nxt[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = nxt
    return row[-1]


def score(ref: str, hyp: str) -> dict:
    return {"word_errors": distance(ref.split(), hyp.split()), "words": len(ref.split()),
            "char_errors": distance(ref.replace(" ", ""), hyp.replace(" ", "")),
            "chars": len(ref.replace(" ", ""))}


def basic(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ",
                    unicodedata.normalize("NFC", text.lower()))).strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="+", default=FIXED_IDS)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    if not args.ids or len(set(args.ids)) != len(args.ids) or any(i not in FIXED_IDS for i in args.ids):
        ap.error("IDs must be unique members of the fixed screening set")

    model_dir = ROOT / "models/asr/viet-asr-46adacf/int8"
    paths = {name: model_dir / name for name in MODEL_HASHES}
    for name, expected in MODEL_HASHES.items():
        if digest(paths[name]) != expected:
            raise ValueError(f"VietASR checkpoint hash mismatch: {name}")
    gt_path = ROOT / "dataset/generated/asr/ground_truth.json"
    audio_dir = ROOT / "dataset/generated/audio_zerotts/cloned"
    refs = {d["id"]: d for d in json.loads(gt_path.read_text(encoding="utf-8"))["dialogues"]}
    audio_paths = {i: audio_dir / f"{i}.wav" for i in args.ids}
    if any(not path.is_file() for path in audio_paths.values()):
        raise FileNotFoundError("A fixed screening WAV is missing")

    config = {"model": "dangvansam/viet-asr", "revision": MODEL_REVISION,
              "backend": "sherpa-onnx OfflineRecognizer / ONNX Runtime CPU",
              "precision": "int8", "sample_rate": 16000, "feature_dim": 80,
              "cpu_threads": 4, "decoding_method": "modified_beam_search",
              "max_active_paths": 4, "modeling_unit": "cjkchar",
              "vad": {"implementation": "faster-whisper Silero VAD v6",
                      "threshold": 0.5, "min_silence_duration_ms": 500,
                      "speech_pad_ms": 200, "max_speech_duration_s": 25,
                      "min_speech_duration_ms": 100},
              "normalizer": "normalize_asr_text on both reference and hypothesis"}
    manifest = {"ids": args.ids, "reference_sha256": digest(gt_path),
                "audio_sha256": {i: digest(path) for i, path in audio_paths.items()},
                "model_revision": MODEL_REVISION,
                "model_sha256": {n: digest(p) for n, p in paths.items()},
                "git_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()}
    packages = {name: importlib.metadata.version(name)
                for name in ["sherpa-onnx", "onnxruntime", "faster-whisper", "ctranslate2",
                             "av", "numpy", "psutil"]}
    if args.resume:
        for filename, expected in [("config.json", config), ("manifest.json", manifest)]:
            if json.loads((args.out / filename).read_text(encoding="utf-8")) != expected:
                raise ValueError(f"Cannot resume: {filename} differs from this run")
        saved = json.loads((args.out / "environment.json").read_text(encoding="utf-8"))
        if saved.get("packages") != packages:
            raise ValueError("Cannot resume: package versions have changed")
        records = json.loads((args.out / "checkpoint.json").read_text(encoding="utf-8"))
    else:
        args.out.mkdir(parents=True, exist_ok=False)
        write(args.out / "config.json", config)
        write(args.out / "manifest.json", manifest)
        write(args.out / "environment.json", {"python": sys.version,
              "platform": platform.platform(), "cpu_count": os.cpu_count(), "packages": packages})
        records = {}

    import psutil
    import sherpa_onnx
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(paths["encoder.int8.onnx"]), decoder=str(paths["decoder.int8.onnx"]),
        joiner=str(paths["joiner.int8.onnx"]), tokens=str(paths["tokens.txt"]),
        num_threads=4, sample_rate=16000, feature_dim=80,
        decoding_method="modified_beam_search", max_active_paths=4,
        modeling_unit="cjkchar", provider="cpu")
    vad_options = VadOptions(threshold=0.5, min_speech_duration_ms=100,
                             min_silence_duration_ms=500, speech_pad_ms=200,
                             max_speech_duration_s=25)
    proc = psutil.Process()
    for identity in args.ids:
        if identity in records:
            continue
        start = time.perf_counter()
        try:
            samples, sr = load_audio(audio_paths[identity])
            chunks = get_speech_timestamps(samples, vad_options, sampling_rate=sr)
            outputs, segments = [], []
            for chunk in chunks:
                stream = recognizer.create_stream()
                stream.accept_waveform(sr, samples[chunk["start"]:chunk["end"]])
                recognizer.decode_stream(stream)
                result = stream.result
                outputs.append(result.text.strip())
                segments.append({"start": chunk["start"] / sr, "end": chunk["end"] / sr,
                                 "text": result.text})
            with __import__("av").open(str(audio_paths[identity])) as container:
                duration = float(container.duration / 1_000_000)
            records[identity] = {"status": "ok", "text": " ".join(t for t in outputs if t),
                                 "segments": segments, "duration": duration,
                                 "vad_segment_count": len(chunks)}
        except Exception as exc:
            records[identity] = {"status": "failed", "text": "", "segments": [],
                                 "error": type(exc).__name__, "reason": str(exc)}
        records[identity]["total_seconds"] = time.perf_counter() - start
        records[identity]["rss_bytes"] = proc.memory_info().rss
        write(args.out / "checkpoint.json", records)
        print(identity, records[identity]["status"], flush=True)

    hypotheses = {i: records[i]["text"] for i in args.ids}
    per = {i: {"raw": score(refs[i]["full_text"], hypotheses[i]),
               "basic": score(basic(refs[i]["full_text"]), basic(hypotheses[i])),
               "normalized": score(normalize_asr_text(refs[i]["full_text"]),
                                   normalize_asr_text(hypotheses[i])),
               "status": records[i]["status"]} for i in args.ids}
    metrics = {"completed": sum(records[i]["status"] == "ok" for i in args.ids),
               "total": len(args.ids), "entity_accuracy": "not_evaluated",
               "diarization": "not_evaluated"}
    for kind in ("raw", "basic", "normalized"):
        totals = {k: sum(per[i][kind][k] for i in args.ids)
                  for k in ("word_errors", "words", "char_errors", "chars")}
        metrics[kind] = {**totals,
                         "wer": totals["word_errors"] / totals["words"] if totals["words"] else None,
                         "cer": totals["char_errors"] / totals["chars"] if totals["chars"] else None}
    total_audio = sum(records[i].get("duration", 0) for i in args.ids)
    metrics["rtf_total"] = (sum(records[i]["total_seconds"] for i in args.ids) / total_audio
                            if total_audio else None)
    metrics["rss_max_sampled_bytes"] = max(records[i]["rss_bytes"] for i in args.ids)
    for filename, data in [("metrics.json", metrics), ("per_audio_metrics.json", per),
                           ("hypotheses.json", {i: {"text": hypotheses[i], "entities": {}}
                                                 for i in args.ids}),
                           ("raw_transcripts.json", hypotheses),
                           ("normalized_transcripts.json", {i: normalize_asr_text(hypotheses[i])
                                                             for i in args.ids}),
                           ("segments.json", {i: records[i]["segments"] for i in args.ids}),
                           ("latency.json", {i: {"total_seconds": records[i]["total_seconds"]}
                                              for i in args.ids}),
                           ("errors.json", {i: records[i].get("reason") for i in args.ids
                                             if records[i]["status"] != "ok"})]:
        write(args.out / filename, data)
    report = "# VietASR ONNX/sherpa-onnx\n\n```json\n" + json.dumps(metrics, indent=2) + "\n```\n"
    (args.out / "report.md").write_text(report, encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
