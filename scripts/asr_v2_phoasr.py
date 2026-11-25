"""Evaluate official PhoASR-whisper-small on the frozen ASR v2 screening IDs."""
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

MODEL_REVISION = "da2d9ae0ac0a6a6faba20add61c2e980ccd85037"
MODEL_SHA256 = "06fb9b6f5cfceba06c20edeea15fccb7e96c3912af0c5f90791efcff7cad8013"
FIXED_IDS = ["S004-1", "S028-1", "S081-1", "S006-1", "S062-1",
             "S011-1", "S024-1", "S082-1", "S014-1", "S020-1"]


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


def load_audio(path: Path):
    import av
    import numpy as np
    chunks = []
    with av.open(str(path)) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("Audio stream not found")
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
        for frame in container.decode(stream):
            for converted in resampler.resample(frame):
                chunks.append(converted.to_ndarray().reshape(-1).astype(np.float32, copy=False))
        for converted in resampler.resample(None):
            chunks.append(converted.to_ndarray().reshape(-1).astype(np.float32, copy=False))
    if not chunks:
        raise ValueError("Audio contains no samples")
    return np.concatenate(chunks), 16000


def transcribe_long_audio(model, processor, audio, sampling_rate: int):
    """Decode overlapping 30-second windows and keep each word from one window only."""
    import torch
    chunk_samples = 30 * sampling_rate
    step_samples = 25 * sampling_rate  # 5 s overlap, matching Whisper pipeline default stride.
    window_specs = []
    start = 0
    while start < len(audio):
        end = min(start + chunk_samples, len(audio))
        window_specs.append((start, end))
        if end == len(audio):
            break
        start += step_samples

    collected = []
    for index, (start, end) in enumerate(window_specs):
        window = audio[start:end]
        inputs = processor(window, sampling_rate=sampling_rate,
                           return_tensors="pt", return_attention_mask=True)
        outputs = model.generate(
            input_features=inputs.input_features,
            attention_mask=inputs.attention_mask,
            language="vi", task="transcribe", return_timestamps="word",
            return_token_timestamps=True, return_dict_in_generate=True)
        if not outputs.get("segments") or not outputs["segments"][0]:
            continue
        token_timestamps = torch.cat(
            [segment["token_timestamps"] for segment in outputs["segments"][0]]
        ).unsqueeze(0)
        model_outputs = [{"tokens": outputs["sequences"],
                          "token_timestamps": token_timestamps,
                          "stride": (len(window) / sampling_rate, 0.0, 0.0)}]
        precision = processor.feature_extractor.chunk_length / model.config.max_source_positions
        _, decoded = processor.tokenizer._decode_asr(
            model_outputs, return_timestamps="word", return_language=False,
            time_precision=precision)

        prev_end = window_specs[index - 1][1] if index else start
        next_start = window_specs[index + 1][0] if index + 1 < len(window_specs) else end
        keep_from = 0.0 if index == 0 else (start + prev_end) / (2 * sampling_rate) - start / sampling_rate
        keep_to = len(audio) / sampling_rate - start / sampling_rate if index + 1 == len(window_specs) \
            else (end + next_start) / (2 * sampling_rate) - start / sampling_rate
        for chunk in decoded.get("chunks", []):
            timestamp = chunk.get("timestamp") or (None, None)
            word_start, word_end = timestamp
            if word_start is None or word_end is None:
                continue
            center = (word_start + word_end) / 2
            if keep_from <= center < keep_to:
                collected.append({"text": chunk["text"],
                                  "timestamp": [word_start + start / sampling_rate,
                                                word_end + start / sampling_rate]})
    text = "".join(chunk["text"] for chunk in collected).strip()
    return text, collected


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="+", default=FIXED_IDS,
                    help="Subset of the fixed 10 IDs; use one ID for smoke test")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--official-pipeline", action="store_true",
                    help="Use pipeline interface from PhoASR model card")
    args = ap.parse_args()
    if not args.ids or len(set(args.ids)) != len(args.ids) or any(i not in FIXED_IDS for i in args.ids):
        ap.error("IDs must be unique members of the fixed screening set")

    model_path = ROOT / "models/asr/phoasr-whisper-small-da2d9ae"
    if digest(model_path / "model.safetensors") != MODEL_SHA256:
        raise ValueError("PhoASR checkpoint hash differs from the pinned revision")
    gt_path = ROOT / "dataset/generated/asr/ground_truth.json"
    audio_dir = ROOT / "dataset/generated/audio_zerotts/cloned"
    dialogues = json.loads(gt_path.read_text(encoding="utf-8"))["dialogues"]
    refs = {d["id"]: d for d in dialogues}
    audio = {i: audio_dir / f"{i}.wav" for i in args.ids}
    if any(not path.is_file() for path in audio.values()):
        raise FileNotFoundError("A fixed screening WAV is missing")

    config = {"model": "Qualcomm-AI-Research/PhoASR-whisper-small",
              "revision": MODEL_REVISION, "model_sha256": MODEL_SHA256,
              "backend": ("Transformers model-card pipeline" if args.official_pipeline
                          else "Transformers official low-level generate"),
              "device": "cpu", "precision": "float32",
              "language": "vi", "task": "transcribe", "chunk_length_s": 30,
              "chunk_overlap_s": None if args.official_pipeline else 5,
              "return_timestamps": "word", "batch_size": 1,
              "cpu_threads": 4,
              "transformers_version_recommended_by_model_card": "4.48.0",
              "inference_reference": ("PhoASR model-card pipeline example" if args.official_pipeline
                                      else "PhoASR model card inference.py (attention_mask path for Transformers >=4.54)"),
              "normalizer": "normalize_asr_text on both reference and hypothesis"}
    manifest = {"ids": args.ids, "reference_sha256": digest(gt_path),
                "audio_sha256": {i: digest(path) for i, path in audio.items()},
                "model_revision": MODEL_REVISION, "model_sha256": MODEL_SHA256,
                "git_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()}
    import transformers, tokenizers
    packages = {name: importlib.metadata.version(name)
                for name in ["torch", "safetensors", "numpy", "psutil"]}
    packages.update({"transformers": transformers.__version__, "tokenizers": tokenizers.__version__})
    environment = {"python": sys.version, "platform": platform.platform(),
                   "cpu_count": os.cpu_count(), "packages": packages}
    if args.resume:
        for filename, expected in [("config.json", config), ("manifest.json", manifest)]:
            if json.loads((args.out / filename).read_text(encoding="utf-8")) != expected:
                raise ValueError(f"Cannot resume: {filename} differs from this run")
        saved_environment = json.loads((args.out / "environment.json").read_text(encoding="utf-8"))
        if saved_environment.get("packages") != packages:
            raise ValueError("Cannot resume: package versions have changed")
        records = json.loads((args.out / "checkpoint.json").read_text(encoding="utf-8"))
    else:
        args.out.mkdir(parents=True, exist_ok=False)
        write(args.out / "config.json", config)
        write(args.out / "manifest.json", manifest)
        write(args.out / "environment.json", environment)
        records = {}

    import psutil
    import torch
    if args.official_pipeline:
        from transformers import pipeline
    else:
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    load_started = time.perf_counter()
    if args.official_pipeline:
        recognizer = pipeline("automatic-speech-recognition", model=str(model_path),
                              chunk_length_s=30, device=-1, torch_dtype=torch.float32,
                              return_timestamps="word")
        processor = None
    else:
        processor = AutoProcessor.from_pretrained(str(model_path), local_files_only=True)
        recognizer = AutoModelForSpeechSeq2Seq.from_pretrained(
            str(model_path), dtype=torch.float32, local_files_only=True).to("cpu")
    model_load_seconds = time.perf_counter() - load_started
    process = psutil.Process()
    try:
        for identity in args.ids:
            if identity in records:
                continue
            start = time.perf_counter()
            try:
                samples = load_audio(audio[identity])
                if args.official_pipeline:
                    result = recognizer({"raw": samples[0], "sampling_rate": samples[1]},
                                        generate_kwargs={"language": "vi"})
                    text, chunks = result["text"].strip(), result.get("chunks", [])
                else:
                    text, chunks = transcribe_long_audio(recognizer, processor, samples[0], samples[1])
                records[identity] = {"status": "ok", "text": text, "chunks": chunks}
                import av
                with av.open(str(audio[identity])) as container:
                    records[identity]["duration"] = float(container.duration / 1_000_000)
            except Exception as exc:
                records[identity] = {"status": "failed", "text": "",
                                     "error": type(exc).__name__, "reason": str(exc)}
            records[identity]["total_seconds"] = time.perf_counter() - start
            records[identity]["rss_bytes"] = process.memory_info().rss
            write(args.out / "checkpoint.json", records)
            print(identity, records[identity]["status"], flush=True)
    finally:
        del recognizer, processor

    predictions = {i: records[i]["text"] for i in args.ids}
    per = {i: {"raw": score(refs[i]["full_text"], predictions[i]),
               "basic": score(basic(refs[i]["full_text"]), basic(predictions[i])),
               "normalized": score(normalize_asr_text(refs[i]["full_text"]),
                                   normalize_asr_text(predictions[i])),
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
    metrics["model_load_seconds"] = model_load_seconds
    metrics["rtf_total"] = (sum(records[i]["total_seconds"] for i in args.ids) / total_audio
                            if total_audio else None)
    metrics["rss_max_sampled_bytes"] = max(records[i]["rss_bytes"] for i in args.ids)
    for filename, data in [("metrics.json", metrics), ("per_audio_metrics.json", per),
                           ("hypotheses.json", {i: {"text": predictions[i], "entities": {}}
                                                 for i in args.ids}),
                           ("raw_transcripts.json", predictions),
                           ("normalized_transcripts.json", {i: normalize_asr_text(predictions[i])
                                                             for i in args.ids}),
                           ("segments.json", {i: records[i].get("chunks", []) for i in args.ids}),
                           ("latency.json", {i: {"total_seconds": records[i]["total_seconds"]}
                                              for i in args.ids}),
                           ("errors.json", {i: records[i].get("reason") for i in args.ids
                                             if records[i]["status"] != "ok"})]:
        write(args.out / filename, data)
    report = "# PhoASR-whisper-small\n\n```json\n" + json.dumps(metrics, indent=2) + "\n```\n"
    (args.out / "report.md").write_text(report, encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
