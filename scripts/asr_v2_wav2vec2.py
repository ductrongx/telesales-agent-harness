"""Evaluate a Vietnamese Wav2Vec2 CTC checkpoint on the frozen ASR v2 IDs."""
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
from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text
from asr_v2_phoasr import FIXED_IDS, load_audio

MODEL_REVISION = "2d658ec1a90820fee04e9d2edc3cf31ededa4886"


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
    args = ap.parse_args()
    if not args.ids or len(set(args.ids)) != len(args.ids) or any(i not in FIXED_IDS for i in args.ids):
        ap.error("IDs must be unique members of the fixed screening set")

    model_path = ROOT / "models/asr/wav2vec2-base-vietnamese-2d658ec"
    model_hash = digest(model_path / "model.safetensors")
    gt_path = ROOT / "dataset/generated/asr/ground_truth.json"
    audio_dir = ROOT / "dataset/generated/audio_zerotts/cloned"
    refs = {d["id"]: d for d in json.loads(gt_path.read_text(encoding="utf-8"))["dialogues"]}
    audio_paths = {i: audio_dir / f"{i}.wav" for i in args.ids}
    if any(not path.is_file() for path in audio_paths.values()):
        raise FileNotFoundError("A fixed screening WAV is missing")

    config = {"model": "dragonSwing/wav2vec2-base-vietnamese",
              "revision": MODEL_REVISION, "model_sha256": model_hash,
              "backend": "Transformers AutoModelForCTC", "device": "cpu",
              "precision": "float32", "sample_rate": 16000,
              "cpu_threads": 4, "decoder": "greedy CTC argmax", "language_model": None,
              "normalizer": "normalize_asr_text on both reference and hypothesis"}
    manifest = {"ids": args.ids, "reference_sha256": digest(gt_path),
                "audio_sha256": {i: digest(path) for i, path in audio_paths.items()},
                "model_revision": MODEL_REVISION, "model_sha256": model_hash,
                "git_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()}
    packages = {name: importlib.metadata.version(name)
                for name in ["torch", "transformers", "tokenizers", "safetensors", "numpy", "psutil"]}
    args.out.mkdir(parents=True, exist_ok=False)
    write(args.out / "config.json", config)
    write(args.out / "manifest.json", manifest)
    write(args.out / "environment.json", {"python": sys.version,
          "platform": platform.platform(), "cpu_count": os.cpu_count(), "packages": packages})

    import psutil
    import torch
    from transformers import AutoModelForCTC, AutoProcessor
    torch.set_num_threads(4)
    load_started = time.perf_counter()
    processor = AutoProcessor.from_pretrained(str(model_path), local_files_only=True)
    model = AutoModelForCTC.from_pretrained(str(model_path), local_files_only=True).to("cpu").eval()
    model_load_seconds = time.perf_counter() - load_started
    proc = psutil.Process()
    records = {}
    try:
        for identity in args.ids:
            start = time.perf_counter()
            try:
                samples, sr = load_audio(audio_paths[identity])
                inputs = processor(samples, sampling_rate=sr, return_tensors="pt",
                                   padding=True, return_attention_mask=True)
                with torch.inference_mode():
                    logits = model(inputs.input_values,
                                   attention_mask=inputs.attention_mask).logits
                predicted_ids = torch.argmax(logits, dim=-1)
                transcript = processor.batch_decode(predicted_ids)[0].strip()
                with __import__("av").open(str(audio_paths[identity])) as container:
                    duration = float(container.duration / 1_000_000)
                records[identity] = {"status": "ok", "text": transcript,
                                     "duration": duration}
            except Exception as exc:
                records[identity] = {"status": "failed", "text": "",
                                     "error": type(exc).__name__, "reason": str(exc)}
            records[identity]["total_seconds"] = time.perf_counter() - start
            records[identity]["rss_bytes"] = proc.memory_info().rss
            write(args.out / "checkpoint.json", records)
            print(identity, records[identity]["status"], flush=True)
    finally:
        del model, processor

    hypotheses = {i: records[i]["text"] for i in args.ids}
    per = {i: {"raw": score(refs[i]["full_text"], hypotheses[i]),
               "basic": score(basic(refs[i]["full_text"]), basic(hypotheses[i])),
               "normalized": score(normalize_asr_text(refs[i]["full_text"]),
                                   normalize_asr_text(hypotheses[i])),
               "status": records[i]["status"]} for i in args.ids}
    metrics = {"completed": sum(records[i]["status"] == "ok" for i in args.ids),
               "total": len(args.ids), "entity_accuracy": "not_evaluated",
               "diarization": "not_evaluated", "model_load_seconds": model_load_seconds}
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
                           ("segments.json", {i: [] for i in args.ids}),
                           ("latency.json", {i: {"total_seconds": records[i]["total_seconds"]}
                                              for i in args.ids}),
                           ("errors.json", {i: records[i].get("reason") for i in args.ids
                                             if records[i]["status"] != "ok"})]:
        write(args.out / filename, data)
    report = "# Vietnamese Wav2Vec2 base\n\n```json\n" + json.dumps(metrics, indent=2) + "\n```\n"
    (args.out / "report.md").write_text(report, encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
