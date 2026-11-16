"""Evaluate lexically corrected ASR before business ITN, with a raw-ASR baseline."""
from __future__ import annotations

import argparse
import asyncio
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from dataset.btc.eval.reference_eval import wer_cer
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
    call_date = args.call_date or reference.get("reference_date", "2026-10-15")
    if not isinstance(call_date, str) or date.fromisoformat(call_date).isoformat() != call_date:
        raise ValueError("Call date must use YYYY-MM-DD")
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
    if any(turn.get("speaker_id") for item in hypotheses.values()
           for turn in item.get("turns", [])):
        # Predicted turn boundaries/IDs are independent of the reference turns.
        # The bundled scorer's idx/role comparison cannot score these alignments.
        result["entity_accuracy_per_turn"] = None
        result["n_entities_per_turn"] = 0
        result["diarization_turn_accuracy"] = None
        result["turn_scoring"] = (
            "Predicted diarization turns retained; reference idx and A/C roles are "
            "not inferred. Per-turn scoring requires explicit reference alignment."
        )
    return result


async def run(args: argparse.Namespace) -> dict:
    reference, audio_files, call_date = load_inputs(args)
    settings = Settings.from_env()
    overrides = {
        name: getattr(args, name) for name in (
            "diarization_backend", "diarization_model_dir", "diarization_device",
            "diarization_num_speakers", "extraction_batch_size",
        ) if getattr(args, name, None) is not None
    }
    if overrides:
        settings = Settings.model_validate({**settings.model_dump(), **overrides})
    workers = max(1, int(getattr(args, "workers", 1) or 1))
    device = args.device or settings.asr_device
    # Give each concurrent recognizer a slice of the CPU so N models don't thrash.
    cpu_threads = max(1, (os.cpu_count() or 1) // workers) if (device or "cpu") == "cpu" and workers > 1 else 0
    asr_model = args.asr_model or settings.asr_model
    compute_type = args.compute_type or settings.asr_compute_type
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
        "asr_model": asr_model, "device": device,
        "compute_type": compute_type, "model": args.model or settings.model,
        "workers": workers, "cpu_threads": cpu_threads,
        "completed": 0, "asr_completed": 0, "failed": 0, "errors": [],
        "diarization": {
            "backend": settings.diarization_backend,
            "model_dir": str(settings.audio_diarization_config().resolved_model_dir()),
            "device": settings.diarization_device,
            "num_speakers": settings.diarization_num_speakers,
        },
        "extraction_batch_size": settings.extraction_batch_size,
    }
    raw, postprocessed, hypotheses, baseline, perceptions = {}, {}, {}, {}, {}
    recognizers: list[LocalRecognizer] = []
    try:
        client = LLMClient(args.model_config or settings.model_config_path)
        model = args.model or settings.model
        # One recognizer + pipeline per worker so transcription runs in parallel.
        pipelines = []
        for _ in range(workers):
            recognizer = LocalRecognizer(
                model=asr_model, device=device, compute_type=compute_type,
                max_duration_seconds=settings.audio_max_duration_seconds,
                cpu_threads=cpu_threads,
            )
            recognizers.append(recognizer)
            pipelines.append(AudioPipeline(
                recognizer, client=client, model=model,
                corrections_path=settings.asr_corrections_path,
                diarization_config=settings.audio_diarization_config(),
                extraction_batch_size=settings.extraction_batch_size,
            ))

        semaphore = asyncio.Semaphore(workers)

        async def process_one(row, pipeline):
            async with semaphore:
                dialogue_id = row["id"]
                prediction = {"text": "", "entities": {}, "turns": []}
                raw_prediction = {"text": "", "entities": {}, "turns": []}
                perception_dump = None
                asr_done = False
                stage = "recognition"
                error = None
                try:
                    if dialogue_id not in audio_files:
                        raise FileNotFoundError("Missing audio")
                    metadata = AudioMetadata(recording_id=dialogue_id, channel="hotline", call_date=call_date)
                    # Whisper crashes are transient; retry once before giving up.
                    for attempt in range(2):
                        try:
                            with audio_files[dialogue_id].open("rb") as stream:
                                transcript = await pipeline.transcribe(stream, metadata)
                            break
                        except Exception as exc:
                            if getattr(exc, "code", None) == "asr_unavailable" and attempt == 0:
                                continue
                            raise
                    raw_prediction["text"] = transcript.recognition.text
                    prediction["text"] = transcript.text
                    asr_done = True
                    stage = "perception"
                    result = await pipeline.perceive(transcript, metadata)
                    perception_dump = result.response.model_dump(mode="json")
                    prediction = result.hypothesis.model_dump(mode="json")
                    print(f"{dialogue_id}: completed", flush=True)
                except Exception as exc:
                    # Exception messages can contain provider payloads/PII. Save only a safe code.
                    code = getattr(exc, "code", type(exc).__name__)
                    if str(code).startswith(("diarization_", "alignment_")):
                        stage = "diarization"
                    error = {"id": dialogue_id, "stage": stage, "code": code}
                    print(f"{dialogue_id}: failed ({code})", file=sys.stderr, flush=True)
                return dialogue_id, raw_prediction, prediction, perception_dump, asr_done, error

        # gather preserves input order, so results stay deterministic.
        results = await asyncio.gather(*[
            process_one(row, pipelines[index % workers])
            for index, row in enumerate(reference["dialogues"])
        ])

        for dialogue_id, raw_prediction, prediction, perception_dump, asr_done, error in results:
            if error is not None:
                manifest["failed"] += 1
                manifest["errors"].append(error)
            if asr_done:
                manifest["asr_completed"] += 1
            if error is None:
                manifest["completed"] += 1
            if perception_dump is not None:
                perceptions[dialogue_id] = perception_dump
            raw[dialogue_id] = raw_prediction
            postprocessed[dialogue_id] = prediction
            hypotheses[dialogue_id] = {
                **prediction, "text": normalize_asr_text(prediction["text"]),
                "turns": [
                    {**turn, "text": normalize_asr_text(turn["text"])}
                    for turn in prediction["turns"]
                ],
            }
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
        for recognizer in recognizers:
            recognizer.close()
        write_json(args.out / "run.json", manifest)
        write_json(args.out / "perception.json", perceptions)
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
    parser.add_argument("--call-date", help="Business date YYYY-MM-DD; defaults to reference_date, then BTC date 2026-10-15")
    parser.add_argument("--asr-model", help="Whisper model name or local model directory")
    parser.add_argument("--workers", type=int, default=1,
                        help="Concurrent ASR/diarization workers; each loads its own model (default: 1)")
    parser.add_argument("--device", help="Whisper device (default: API_ASR_DEVICE or cpu)")
    parser.add_argument("--compute-type", help="Whisper compute type (default: API_ASR_COMPUTE_TYPE or int8)")
    parser.add_argument("--model", help="Extraction model alias (default: API_MODEL or fast)")
    parser.add_argument("--model-config", type=Path, help="Extraction model configuration YAML")
    parser.add_argument("--diarization-backend", choices=("sherpa-onnx", "pyannote"))
    parser.add_argument("--diarization-model-dir", type=Path, help="Prepared local model directory")
    parser.add_argument("--diarization-device", help="Diarization device, e.g. cpu or cuda")
    parser.add_argument("--diarization-num-speakers", type=int, help="Known speaker count; omit to infer")
    parser.add_argument("--extraction-batch-size", type=int, help="Target turns per extraction request")
    args = parser.parse_args()
    try:
        return 0 if asyncio.run(run(args))["status"] == "completed" else 1
    except Exception as exc:
        print(f"ASR evaluation failed ({type(exc).__name__}). Check inputs, configuration and run.json if created.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
