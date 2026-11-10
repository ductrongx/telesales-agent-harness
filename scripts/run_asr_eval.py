"""Evaluate lexically corrected ASR before business ITN, with a raw-ASR baseline."""
from __future__ import annotations

import argparse
import asyncio
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import wer_cer
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline
from ecommerce_callcenter_agent.audio.postprocess import POSTPROCESSING_POLICY
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer
from ecommerce_callcenter_agent.evaluation.asr_normalize import NORMALIZATION_POLICY, normalize_asr_text
from ecommerce_callcenter_agent.llm.client import LLMClient

AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm", ".mp4", ".aac"}


def write_json(path: Path, value: object) -> None:
    with path.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def load_inputs(args: argparse.Namespace) -> tuple[dict, dict[str, Path], str]:
    reference = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    dialogues = reference["dialogues"]
    ids = [row["id"] for row in dialogues]
    if not ids or any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("Ground truth must have nonempty, unique dialogue IDs")
    if args.ids is not None:
        if len(set(args.ids)) != len(args.ids) or not set(args.ids) <= set(ids):
            raise ValueError("--ids must contain unique IDs present in ground truth")
        dialogues = [row for row in dialogues if row["id"] in args.ids]
    call_date = args.call_date or reference.get("reference_date")
    if not isinstance(call_date, str) or date.fromisoformat(call_date).isoformat() != call_date:
        raise ValueError("Supply --call-date YYYY-MM-DD when ground truth has no reference_date")
    reference = deepcopy(reference)
    reference["dialogues"] = deepcopy(dialogues)
    selected = {row["id"] for row in dialogues}
    if not args.audio_dir.is_dir():
        raise ValueError("--audio-dir must be an existing directory")
    files = {}
    for path in args.audio_dir.iterdir():
        if path.is_file() and path.suffix.lower() in AUDIO_SUFFIXES and path.stem in selected:
            if path.stem in files:
                raise ValueError(f"Ambiguous audio files for dialogue {path.stem}")
            files[path.stem] = path
    # Missing audio is recorded as a failed prediction, never silently skipped.
    sample_size = getattr(args, "sample_size", None)
    if sample_size is not None:
        if args.ids is not None:
            raise ValueError("--sample-size cannot be combined with --ids")
        if sample_size <= 0 or sample_size > len(files):
            raise ValueError("--sample-size must be between 1 and the number of available audio files")
        sampled = set(random.sample(sorted(files), sample_size))
        reference["dialogues"] = [row for row in reference["dialogues"] if row["id"] in sampled]
        files = {identity: path for identity, path in files.items() if identity in sampled}
    return reference, files, call_date


def score(out: Path, reference: dict, hypotheses: dict) -> dict:
    result = wer_cer(str(out))
    if result is None:
        raise RuntimeError("Reference scorer did not produce a result")
    # BTC allows any distinct conversation-level occurrence. The bundled scorer
    # handles reference lists but compares predicted lists as string literals.
    correct = total = 0
    for row in reference["dialogues"]:
        predicted = hypotheses[row["id"]]["entities"]
        for name, expected in row.get("entities", {}).items():
            total += 1
            if name not in predicted:
                continue
            values = predicted[name] if isinstance(predicted[name], list) else [predicted[name]]
            targets = expected if isinstance(expected, list) else [expected]
            correct += int(any(str(value) == str(target) for value in values for target in targets))
    result["entity_accuracy"] = round(100 * correct / total, 1) if total else 0.0
    result["n_entities"] = total
    result["normalization"] = NORMALIZATION_POLICY
    result["entity_matching"] = "Exact-match after ITN; any predicted occurrence against any reference occurrence"
    return result


async def run(args: argparse.Namespace) -> dict:
    reference, audio_files, call_date = load_inputs(args)
    settings = Settings.from_env()
    recognizer = LocalRecognizer(
        model=args.asr_model or settings.asr_model,
        device=args.device or settings.asr_device,
        compute_type=args.compute_type or settings.asr_compute_type,
        max_duration_seconds=settings.audio_max_duration_seconds,
    )
    # Never overwrite a previous run or the source ground truth.
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "raw").mkdir()
    (args.out / "postprocessed").mkdir()
    (args.out / "baseline").mkdir()
    manifest = {
        "status": "failed", "normalization": NORMALIZATION_POLICY,
        "postprocessing": POSTPROCESSING_POLICY, "vad_filter": True,
        "ground_truth": str(args.ground_truth.resolve()), "audio_dir": str(args.audio_dir.resolve()),
        "corrections": str(settings.asr_corrections_path.resolve()),
        "call_date": call_date, "ids": [row["id"] for row in reference["dialogues"]],
        "asr_model": recognizer.model, "device": recognizer.device,
        "compute_type": recognizer.compute_type, "model": args.model or settings.model,
        "completed": 0, "asr_completed": 0, "failed": 0, "errors": [],
        "diarization": False,
    }
    raw, postprocessed, hypotheses, baseline = {}, {}, {}, {}
    try:
        pipeline = AudioPipeline(recognizer, client=LLMClient(args.model_config or settings.model_config_path),
                                 model=args.model or settings.model,
                                 corrections_path=settings.asr_corrections_path)
        for row in reference["dialogues"]:
            dialogue_id = row["id"]
            prediction = {"text": "", "entities": {}, "turns": []}
            raw_prediction = {"text": "", "entities": {}, "turns": []}
            stage = "recognition"
            try:
                if dialogue_id not in audio_files:
                    raise FileNotFoundError("Missing audio")
                metadata = AudioMetadata(recording_id=dialogue_id, channel="hotline", call_date=call_date)
                with audio_files[dialogue_id].open("rb") as stream:
                    transcript = await pipeline.transcribe(stream, metadata)
                raw_prediction["text"] = transcript.recognition.text
                prediction["text"] = transcript.text
                manifest["asr_completed"] += 1
                stage = "perception"
                processed = await pipeline.perceive(transcript, metadata)
                prediction.update(processed.hypothesis.model_dump(mode="json"))
                manifest["completed"] += 1
                print(f"{dialogue_id}: completed", flush=True)
            except Exception as exc:
                manifest["failed"] += 1
                # Exception messages can contain provider payloads/PII. Save only a safe code.
                code = getattr(exc, "code", type(exc).__name__)
                manifest["errors"].append({"id": dialogue_id, "stage": stage, "code": code})
                print(f"{dialogue_id}: failed ({code})", file=sys.stderr, flush=True)
            raw[dialogue_id] = raw_prediction
            postprocessed[dialogue_id] = prediction
            hypotheses[dialogue_id] = {
                **prediction, "text": normalize_asr_text(prediction["text"])}
            baseline[dialogue_id] = {
                **raw_prediction, "text": normalize_asr_text(raw_prediction["text"])}
        write_json(args.out / "raw" / "ground_truth.json", reference)
        write_json(args.out / "raw" / "hypotheses.json", raw)
        write_json(args.out / "postprocessed" / "hypotheses.json", postprocessed)
        normalized_reference = deepcopy(reference)
        normalized_reference["normalization_rule"] = NORMALIZATION_POLICY
        for row in normalized_reference["dialogues"]:
            row["full_text"] = normalize_asr_text(row["full_text"])
            for turn in row.get("turns", []):
                turn["text"] = normalize_asr_text(turn["text"])
        write_json(args.out / "ground_truth.json", normalized_reference)
        write_json(args.out / "hypotheses.json", hypotheses)
        write_json(args.out / "baseline" / "ground_truth.json", normalized_reference)
        write_json(args.out / "baseline" / "hypotheses.json", baseline)
        baseline_report = wer_cer(str(args.out / "baseline"))
        if baseline_report is None:
            raise RuntimeError("Raw ASR baseline scorer did not produce a result")
        # Baseline has no independent extraction; compare transcript metrics only.
        baseline_report = {key: baseline_report[key] for key in
                           ("WER", "CER", "n_dialogues", "wer_noisy", "wer_clean", "per_dialogue")}
        write_json(args.out / "baseline" / "report.json", baseline_report)
        report = score(args.out, normalized_reference, hypotheses)
        report["postprocessing"] = POSTPROCESSING_POLICY
        report["raw_asr_baseline"] = baseline_report
        report["comparison"] = {
            "WER_delta_points": round(report["WER"] - baseline_report["WER"], 1),
            "CER_delta_points": round(report["CER"] - baseline_report["CER"], 1),
            "policy": "Same scoring normalization and ID coverage; negative delta is better.",
        }
        report["coverage"] = {"expected": len(hypotheses), "completed": manifest["completed"],
                              "asr_completed": manifest["asr_completed"], "failed": manifest["failed"]}
        report["status"] = "completed" if not manifest["failed"] else "failed"
        write_json(args.out / "report.json", report)
        manifest["status"] = report["status"]
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        recognizer.close()
        write_json(args.out / "run.json", manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, default=ROOT / "dataset/btc/asr/ground_truth.json")
    parser.add_argument("--audio-dir", type=Path, default=ROOT / "dataset/btc/asr/audio",
                        help="Flat directory of <dialogue_id>.<audio extension> files")
    parser.add_argument("--out", type=Path, required=True, help="New private output directory; must not already exist")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--ids", nargs="+", help="Explicit subset of ground-truth dialogue IDs")
    selection.add_argument("--sample-size", type=int,
                           help="Evaluate N randomly selected available audio files; omitted means full evaluation")
    parser.add_argument("--call-date", help="Business date YYYY-MM-DD; defaults to reference_date")
    parser.add_argument("--asr-model", help="Whisper model name or local model directory")
    parser.add_argument("--device", help="Whisper device (default: API_ASR_DEVICE or cpu)")
    parser.add_argument("--compute-type", help="Whisper compute type (default: API_ASR_COMPUTE_TYPE or int8)")
    parser.add_argument("--model", help="Extraction model alias (default: API_MODEL or fast)")
    parser.add_argument("--model-config", type=Path, help="Extraction model configuration YAML")
    args = parser.parse_args()
    try:
        return 0 if asyncio.run(run(args))["status"] == "completed" else 1
    except Exception as exc:
        print(f"ASR evaluation failed ({type(exc).__name__}). Check inputs, configuration and run.json if created.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
