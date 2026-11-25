"""Compare original PhoWhisper-small Transformers inference on fixed regression IDs."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text
from asr_v2_phoasr import FIXED_IDS, load_audio, score

MODEL_REVISION = "a86b604c346caf7148c37512eafe783a16420adb"
DIAGNOSTIC_IDS = ["S006-1", "S024-1", "S011-1"]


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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="+", default=DIAGNOSTIC_IDS)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if not args.ids or len(set(args.ids)) != len(args.ids) or any(i not in FIXED_IDS for i in args.ids):
        ap.error("IDs must be unique members of the fixed screening set")

    model_path = ROOT / "models/asr/phowhisper-small-source"
    gt_path = ROOT / "dataset/generated/asr/ground_truth.json"
    audio_dir = ROOT / "dataset/generated/audio_zerotts/cloned"
    refs = {d["id"]: d for d in json.loads(gt_path.read_text(encoding="utf-8"))["dialogues"]}
    audio_paths = {i: audio_dir / f"{i}.wav" for i in args.ids}
    config = {"model": "vinai/PhoWhisper-small", "revision": MODEL_REVISION,
              "backend": "HuggingFace Transformers ASR pipeline", "device": "cpu",
              "precision": "float32", "language": "vi", "chunk_length_s": 30,
              "vad_filter": False, "diagnostic_purpose": "CT2 conversion vs source checkpoint"}
    manifest = {"ids": args.ids, "reference_sha256": digest(gt_path),
                "audio_sha256": {i: digest(path) for i, path in audio_paths.items()},
                "model_revision": MODEL_REVISION,
                "model_sha256": digest(model_path / "pytorch_model.bin"),
                "git_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()}
    args.out.mkdir(parents=True, exist_ok=False)
    write(args.out / "config.json", config)
    write(args.out / "manifest.json", manifest)

    import psutil
    import torch
    from transformers import pipeline
    packages = {name: importlib.metadata.version(name)
                for name in ["torch", "transformers", "tokenizers", "safetensors", "numpy", "psutil"]}
    write(args.out / "environment.json", {"python": sys.version,
          "platform": platform.platform(), "cpu_count": os.cpu_count(), "packages": packages})
    torch.set_num_threads(4)
    load_started = time.perf_counter()
    recognizer = pipeline("automatic-speech-recognition", model=str(model_path),
                          tokenizer=str(model_path), feature_extractor=str(model_path),
                          chunk_length_s=30, device=-1, torch_dtype=torch.float32)
    load_seconds = time.perf_counter() - load_started
    process = psutil.Process()
    records = {}
    try:
        for identity in args.ids:
            started = time.perf_counter()
            try:
                samples, sr = load_audio(audio_paths[identity])
                result = recognizer({"raw": samples, "sampling_rate": sr},
                                    generate_kwargs={"language": "vi", "task": "transcribe"})
                with __import__("av").open(str(audio_paths[identity])) as container:
                    duration = float(container.duration / 1_000_000)
                records[identity] = {"status": "ok", "text": result["text"].strip(),
                                     "chunks": result.get("chunks", []), "duration": duration}
            except Exception as exc:
                records[identity] = {"status": "failed", "text": "", "chunks": [],
                                     "error": type(exc).__name__, "reason": str(exc)}
            records[identity]["total_seconds"] = time.perf_counter() - started
            records[identity]["rss_bytes"] = process.memory_info().rss
            write(args.out / "checkpoint.json", records)
            print(identity, records[identity]["status"], flush=True)
    finally:
        del recognizer

    hypotheses = {i: records[i]["text"] for i in args.ids}
    per = {i: {"normalized": score(normalize_asr_text(refs[i]["full_text"]),
                                    normalize_asr_text(hypotheses[i])),
               "status": records[i]["status"]} for i in args.ids}
    totals = {k: sum(per[i]["normalized"][k] for i in args.ids)
              for k in ("word_errors", "words", "char_errors", "chars")}
    metrics = {"completed": sum(records[i]["status"] == "ok" for i in args.ids),
               "total": len(args.ids), "model_load_seconds": load_seconds,
               "normalized": {**totals,
                   "wer": totals["word_errors"] / totals["words"] if totals["words"] else None,
                   "cer": totals["char_errors"] / totals["chars"] if totals["chars"] else None}}
    total_audio = sum(records[i].get("duration", 0) for i in args.ids)
    metrics["rtf_total"] = (sum(records[i]["total_seconds"] for i in args.ids) / total_audio
                            if total_audio else None)
    metrics["rss_max_sampled_bytes"] = max(records[i]["rss_bytes"] for i in args.ids)
    for filename, data in [("metrics.json", metrics), ("per_audio_metrics.json", per),
                           ("raw_transcripts.json", hypotheses),
                           ("normalized_transcripts.json", {i: normalize_asr_text(hypotheses[i])
                                                             for i in args.ids}),
                           ("segments.json", {i: records[i]["chunks"] for i in args.ids}),
                           ("errors.json", {i: records[i].get("reason") for i in args.ids
                                             if records[i]["status"] != "ok"})]:
        write(args.out / filename, data)
    (args.out / "report.md").write_text(
        "# PhoWhisper-small source-checkpoint diagnostic\n\n```json\n"
        + json.dumps(metrics, indent=2) + "\n```\n", encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
