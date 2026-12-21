"""Evaluate lexically corrected ASR before business ITN, with a raw-ASR baseline."""
from __future__ import annotations

import argparse
import asyncio
from copy import deepcopy
from dataclasses import asdict, fields
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import random
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import wer_cer
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata, AudioTranscription
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline
from ecommerce_callcenter_agent.audio.postprocess import POSTPROCESSING_POLICY
from ecommerce_callcenter_agent.audio.postprocess import postprocess_transcript
from ecommerce_callcenter_agent.audio.recognition import (
    RecognitionResult, RecognitionSegment, RecognitionWord, ZipformerRecognizer,
)
from ecommerce_callcenter_agent.catalog.provider import active_catalog
from ecommerce_callcenter_agent.evaluation.asr_normalize import NORMALIZATION_POLICY, normalize_asr_text
from ecommerce_callcenter_agent.perception.sku_reading import SKU_READING_MODES, normalize_sku_value
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.llm.usage import METER
from ecommerce_callcenter_agent.voice.config import load_voice_config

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


def score_roles(turns: list[dict], segments: list[dict]) -> dict:
    # Diarizers return arbitrary speaker IDs (speaker_0/speaker_1), not semantic
    # agent/customer roles. Resolve the label permutation using interval overlap,
    # as standard speaker scoring does, then score each reference turn midpoint.
    overlap_by_speaker: dict[str, dict[str, float]] = {}
    references = []
    for segment in segments:
        expected = {"A": "agent", "C": "customer"}.get(segment.get("speaker"))
        if expected is None:
            continue
        references.append((segment, expected))
        for turn in turns:
            speaker_id = turn.get("speaker_id")
            if not speaker_id or speaker_id == "unknown":
                continue
            overlap = max(0.0, min(float(segment["end"]), float(turn["end"]))
                          - max(float(segment["start"]), float(turn["start"])))
            if overlap:
                bucket = overlap_by_speaker.setdefault(str(speaker_id), {"agent": 0.0, "customer": 0.0})
                bucket[expected] += overlap
    role_map = {}
    speakers = sorted(overlap_by_speaker)
    if len(speakers) == 1:
        speaker = speakers[0]
        role_map[speaker] = max(("agent", "customer"), key=lambda role: overlap_by_speaker[speaker][role])
    elif speakers:
        # There are two semantic roles; choose a one-to-one permutation with
        # maximum duration overlap (extra clusters remain unassigned).
        from itertools import permutations

        role_map = max(
            (dict(zip(pair, ("agent", "customer"))) for pair in permutations(speakers, 2)),
            key=lambda mapping: sum(overlap_by_speaker[speaker][role]
                                    for speaker, role in mapping.items()),
        )
    correct = assigned = 0
    for segment, expected in references:
        midpoint = (float(segment["start"]) + float(segment["end"])) / 2
        candidates = [turn for turn in turns
                      if float(turn["start"]) <= midpoint <= float(turn["end"])]
        candidate_roles = {role_map.get(str(turn.get("speaker_id"))) for turn in candidates}
        candidate_roles.update(turn.get("role") for turn in candidates
                               if turn.get("role") in ("agent", "customer"))
        candidate_roles.discard(None)
        if candidate_roles in ({"agent"}, {"customer"}):
            assigned += 1
            correct += int(expected in candidate_roles)
    total = len(references)
    return {"correct": correct, "assigned": assigned, "total": total}


def _normalize_entity_value(name, value, sku_reading_mode):
    if name != "sku":
        return str(value).casefold()
    values = value if isinstance(value, list) else [value]
    normalized = [normalize_sku_value(item, sku_reading_mode) or str(item).upper()
                  for item in values]
    return normalized


def entity_matches(expected, predicted, sku_reading_mode="both", name=None) -> bool:
    targets = expected if isinstance(expected, list) else [expected]
    values = predicted if isinstance(predicted, list) else [predicted]
    if name == "sku":
        targets = _normalize_entity_value(name, targets, sku_reading_mode)
        values = _normalize_entity_value(name, values, sku_reading_mode)
        return any(value == target for value in values for target in targets)
    if name == "order_id":
        def normalize_order_id(value):
            text = str(value).strip().upper()
            return text[2:] if re.fullmatch(r"OD\d+", text) else text

        targets = [normalize_order_id(value) for value in targets]
        values = [normalize_order_id(value) for value in values]
    def equal(value, target):
        if isinstance(value, bool) or isinstance(target, bool):
            return type(value) is type(target) and value == target
        if isinstance(value, (int, float)) and isinstance(target, (int, float)):
            return math.isfinite(value) and math.isfinite(target) and value == target
        return str(value) == str(target)

    return any(equal(value, target) for value in values for target in targets)


def btc_hypothesis(prediction: dict) -> dict:
    """Adapt trusted pipeline turns to the exact public BTC hypothesis contract."""
    roles = {"agent": "A", "customer": "C"}
    turns = []
    for index, turn in enumerate(prediction.get("turns") or [], start=1):
        turns.append({
            "idx": index,
            "speaker": roles.get(str(turn.get("role", "")).casefold(), "unknown"),
            "role": turn.get("role", "unknown"),
            "speaker_id": turn.get("speaker_id", "unknown"),
            "start": turn.get("start"),
            "end": turn.get("end"),
            "text": normalize_asr_text(str(turn.get("text") or "")),
            "entities": turn.get("entities") or {},
        })
    return {"text": normalize_asr_text(str(prediction.get("text") or "")),
            "entities": prediction.get("entities") or {}, "turns": turns}


def score(out: Path, reference: dict, hypotheses: dict, segments_dir: Path | None = None,
          sku_reading_mode="both") -> dict:
    result = wer_cer(str(out))
    if result is None:
        raise RuntimeError("Reference scorer did not produce a result")
    # Match the BTC reference evaluator exactly: a list of references is accepted,
    # but a predicted list is compared as its serialized value.
    correct = total = 0
    entity_fields = {}
    for row in reference["dialogues"]:
        predicted = hypotheses[row["id"]]["entities"]
        expected_fields = row.get("entities", {})
        for name in predicted.keys() - expected_fields.keys():
            counts = entity_fields.setdefault(name, dict(matched=0, wrong=0, missing=0, unscored=0))
            counts["unscored"] += 1
        for name, expected in expected_fields.items():
            counts = entity_fields.setdefault(name, dict(matched=0, wrong=0, missing=0, unscored=0))
            total += 1
            if name not in predicted:
                counts["missing"] += 1
                continue
            predicted_value = predicted[name]
            expected_values = expected if isinstance(expected, list) else [expected]
            matched = any(str(predicted_value) == str(value) for value in expected_values)
            counts["matched" if matched else "wrong"] += 1
            correct += matched
    result["entity_accuracy"] = round(100 * correct / total, 1) if total else 0.0
    result["n_entities"] = total
    result["entity_fields"] = dict(sorted(entity_fields.items()))
    result["normalization"] = NORMALIZATION_POLICY
    result["entity_matching"] = ("BTC exact-match after ITN; reference lists accept any listed value; "
                                  f"predicted values are compared as serialized; SKU reading={sku_reading_mode}")
    result["sku_reading_mode"] = sku_reading_mode
    if segments_dir is not None:
        per_file = {}
        for row in reference["dialogues"]:
            path = segments_dir / f"{row['id']}.segments.json"
            if path.is_file():
                segments = json.loads(path.read_text(encoding="utf-8"))["segments"]
                turns = hypotheses[row["id"]]["turns"]
                per_file[row["id"]] = score_roles(turns, segments)
        counts = {key: sum(item[key] for item in per_file.values())
                  for key in ("correct", "assigned", "total")}
        result["role_scoring_diagnostic"] = {
            **{key: value for key, value in counts.items()},
            "method": "pipeline speaker-role overlap diagnostic; official BTC value remains diarization_turn_accuracy",
            "files": len(per_file), "per_file": per_file}
        result["turn_scoring"] = "Official BTC reference scorer: speaker label at segment midpoint; per-turn entities matched by turns[].idx."
    return result


async def run(args: argparse.Namespace) -> dict:
    reference, audio_files, call_date = load_inputs(args)
    METER.reset()
    settings = Settings.from_env()
    catalog = active_catalog()
    overrides = {
        name: getattr(args, name) for name in (
            "diarization_backend", "diarization_model_dir", "diarization_device",
            "diarization_num_speakers", "diarization_role_model", "extraction_batch_size", "asr_sku_reading_mode",
        ) if getattr(args, name, None) is not None
    }
    if getattr(args, "sku_reading_mode", None) is not None:
        overrides["asr_sku_reading_mode"] = args.sku_reading_mode
    if overrides:
        settings = Settings.model_validate({**settings.model_dump(), **overrides})
    workers = max(1, int(getattr(args, "workers", 1) or 1))
    voice_config = load_voice_config(args.voice_config) if args.voice_config else load_voice_config()
    asr_only = args.mode == "asr-only"
    local_extractor = getattr(args, "local_extractor", False)
    if workers != 1:
        raise ValueError("Use one worker for the frozen benchmark")
    # Never overwrite a previous run or the source ground truth.
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "raw").mkdir()
    (args.out / "postprocessed").mkdir()
    (args.out / "baseline").mkdir()
    manifest = {
        **catalog.metadata(),
        "status": "failed", "normalization": NORMALIZATION_POLICY,
        "postprocessing": POSTPROCESSING_POLICY,
        "vad_filter": "local RMS gate (Silero bypassed to avoid Windows ONNX Runtime DLL collision)",
        "ground_truth": str(args.ground_truth.resolve()), "audio_dir": str(args.audio_dir.resolve()),
        "corrections": str(settings.asr_corrections_path.resolve()),
        "call_date": call_date, "ids": [row["id"] for row in reference["dialogues"]],
        "mode": args.mode, "asr_model": voice_config.stt.source_repo,
        "device": voice_config.stt.provider,
        "workers": workers,
        "model": None if asr_only or local_extractor else args.model or settings.model,
        "extractor": None if asr_only else "local-rules" if local_extractor else "llm",
        "asr_timing": {},
        "completed": 0, "asr_completed": 0, "failed": 0, "errors": [],
        "extractor_fallback_ids": [],
        "asr_reused_ids": [], "asr_inferred_ids": [],
        "diarization": {
            "backend": settings.diarization_backend,
            "model_dir": str(settings.audio_diarization_config().resolved_model_dir()),
            "device": settings.diarization_device,
            "num_speakers": settings.diarization_num_speakers,
            "role_model": str(settings.diarization_role_model) if settings.diarization_role_model else None,
        },
        "extraction_batch_size": settings.extraction_batch_size,
        "llm_attempt_timeout": getattr(args, "llm_attempt_timeout", None),
        "sku_reading_mode": settings.asr_sku_reading_mode,
    }
    raw, postprocessed, hypotheses, baseline, perceptions = {}, {}, {}, {}, {}
    recognizer = ZipformerRecognizer(
        voice_config, max_duration_seconds=settings.audio_max_duration_seconds)
    client = None
    try:
        timeout = manifest["llm_attempt_timeout"]
        client = None if asr_only or local_extractor else LLMClient(
            args.model_config or settings.model_config_path,
            **({"attempt_timeout": timeout} if timeout is not None else {}),
        )
        pipeline = AudioPipeline(
            recognizer, client=client, model=args.model or settings.model,
            corrections_path=settings.asr_corrections_path,
            diarization_config=settings.audio_diarization_config(),
            extraction_batch_size=settings.extraction_batch_size,
            sku_reading_mode=settings.asr_sku_reading_mode,
        )
        (args.out / "predictions").mkdir()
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
                cached = None
                audio_hash = None
                try:
                    if dialogue_id not in audio_files:
                        raise FileNotFoundError("Missing audio")
                    metadata = AudioMetadata(recording_id=dialogue_id, channel="hotline", call_date=call_date)
                    with audio_files[dialogue_id].open("rb") as stream:
                        audio_hash = hashlib.file_digest(stream, "sha256").hexdigest()
                        stream.seek(0)
                        replayed = False
                        if args.replay_asr:
                            checkpoint_path = args.replay_asr / f"{dialogue_id}.json"
                            prior = (json.loads(checkpoint_path.read_text(encoding="utf-8"))
                                     if checkpoint_path.is_file() else None)
                            cache_matches = (prior is not None
                                             and prior.get("audio_sha256") == audio_hash
                                             and isinstance(prior.get("recognition"), dict))
                            if cache_matches:
                                cached = prior["recognition"]
                                audio, duration, _, _ = recognizer.decode_file(stream)
                                if abs(duration - cached["duration_seconds"]) <= 0.001:
                                    recognition = RecognitionResult(**{
                                        **cached, "audio": audio,
                                        "words": tuple(RecognitionWord(**item) for item in cached["words"]),
                                        "segments": tuple(RecognitionSegment(**item) for item in cached["segments"]),
                                    })
                                    corrected = postprocess_transcript(
                                        recognition.text, corrector=pipeline.corrector)
                                    transcript = AudioTranscription(recognition, corrected, 0.0)
                                    replayed = True
                            if not replayed and not args.replay_asr_if_matching:
                                if prior is None:
                                    raise FileNotFoundError("Missing replay checkpoint")
                                if prior.get("audio_sha256") != audio_hash:
                                    raise ValueError("Replay WAV hash differs from checkpoint")
                                raise ValueError("Missing or incompatible recognition checkpoint")
                        if not replayed:
                            transcript = await pipeline.transcribe(stream, metadata)
                            recognition = transcript.recognition
                            cached = {
                                field.name: getattr(recognition, field.name)
                                for field in fields(recognition) if field.name not in ("audio", "words", "segments")
                            }
                            cached["words"] = [asdict(item) for item in recognition.words]
                            cached["segments"] = [asdict(item) for item in recognition.segments]
                            manifest["asr_inferred_ids"].append(dialogue_id)
                        else:
                            manifest["asr_reused_ids"].append(dialogue_id)
                    write_json(args.out / "predictions" / f"{dialogue_id}.json", {
                        "audio_sha256": audio_hash, "recognition": cached, "asr_text": transcript.text,
                    })
                    recognition = transcript.recognition
                    manifest["asr_timing"][dialogue_id] = {
                        "asr_seconds": recognition.asr_seconds,
                        "audio_seconds": recognition.duration_seconds,
                    }
                    raw_prediction["text"] = transcript.recognition.text
                    prediction["text"] = transcript.text
                    asr_done = True
                    if not asr_only:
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
                write_json(args.out / "predictions" / f"{dialogue_id}.json", {
                    "raw": raw_prediction, "prediction": prediction, "error": error,
                    "audio_sha256": audio_hash, "recognition": cached, "asr_text": prediction["text"],
                    "asr_timing": manifest["asr_timing"].get(dialogue_id),
                })
                return dialogue_id, raw_prediction, prediction, perception_dump, asr_done, error

        # gather preserves input order, so results stay deterministic.
        results = await asyncio.gather(*[
            process_one(row, pipeline)
            for row in reference["dialogues"]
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
                notes = perception_dump.get("perception", {}).get("uncertainties", [])
                if pipeline.client is not None and any(note.startswith((
                    "regex fallback: model/JSON failure",
                    "regex fallback: invalid flat envelope",
                    "regex fallback: invalid entity list",
                )) for note in notes):
                    manifest["extractor_fallback_ids"].append(dialogue_id)
            raw[dialogue_id] = raw_prediction
            postprocessed[dialogue_id] = prediction
            hypotheses[dialogue_id] = btc_hypothesis(prediction)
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
        if not asr_only:
            sidecars = args.out / "audio"
            sidecars.mkdir()
            for row in reference["dialogues"]:
                source = args.audio_dir / f"{row['id']}.segments.json"
                if source.is_file():
                    shutil.copy2(source, sidecars / source.name)
        write_json(args.out / "baseline" / "ground_truth.json", normalized_reference)
        write_json(args.out / "baseline" / "hypotheses.json", baseline)
        baseline_report = wer_cer(str(args.out / "baseline"))
        if baseline_report is None:
            raise RuntimeError("Raw ASR baseline scorer did not produce a result")
        # Baseline has no independent extraction; compare transcript metrics only.
        baseline_report = {key: baseline_report[key] for key in
                           ("WER", "CER", "n_dialogues", "wer_noisy", "wer_clean", "per_dialogue")}
        write_json(args.out / "baseline" / "report.json", baseline_report)
        report = score(args.out, normalized_reference, hypotheses,
                       None if asr_only else args.out / "audio", settings.asr_sku_reading_mode)
        if asr_only:
            report["entity_accuracy"] = None
            report["n_entities"] = 0
            report["entity_scoring"] = "Not run in ASR-only mode."
        report["postprocessing"] = POSTPROCESSING_POLICY
        report["raw_asr_baseline"] = baseline_report
        report["wer_cer_source"] = "Pipeline transcript after product-name correction and before business ITN."
        report["coverage"] = {"expected": len(hypotheses), "completed": manifest["completed"],
                              "asr_completed": manifest["asr_completed"], "failed": manifest["failed"]}
        report["extractor_fallback_ids"] = manifest["extractor_fallback_ids"]
        report["status"] = ("failed" if manifest["failed"] else
                            "degraded" if manifest["extractor_fallback_ids"] else "completed")
        write_json(args.out / "report.json", report)
        manifest["status"] = report["status"]
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        manifest["active_provider"] = recognizer.active_provider
        manifest["llm_usage"] = METER.snapshot()
        aliases = getattr(client, "attempted_aliases", []) if client is not None else []
        manifest["llm_attempted_aliases"] = aliases if isinstance(aliases, list) else []
        recognizer.close()
        write_json(args.out / "run.json", manifest)
        write_json(args.out / "perception.json", perceptions)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, default=ROOT / "dataset/btc/asr/ground_truth.json")
    parser.add_argument("--audio-dir", type=Path, default=ROOT / "dataset/btc/asr/synthetic_audio",
                        help="Flat directory of <dialogue_id>.<audio extension> files")
    parser.add_argument("--out", type=Path, required=True, help="New private output directory; must not already exist")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--ids", nargs="+", help="Explicit subset of ground-truth dialogue IDs")
    selection.add_argument("--sample-size", type=int,
                           help="Evaluate N randomly selected available audio files; omitted means full evaluation")
    parser.add_argument("--call-date", help="Business date YYYY-MM-DD; defaults to reference_date, then BTC date 2026-10-15")
    parser.add_argument("--mode", choices=("full-pipeline", "asr-only"), default="full-pipeline")
    parser.add_argument("--replay-asr", type=Path, help="Read prior predictions and run extraction without ASR inference")
    parser.add_argument("--replay-asr-if-matching", action="store_true",
                        help="Reuse replay checkpoints when their audio hashes match; run ASR for missing/mismatched IDs")
    parser.add_argument("--voice-config", type=Path, help="Voice config (default configs/voice.yaml)")
    parser.add_argument("--workers", type=int, default=1,
                        help="Concurrent ASR/diarization workers; each loads its own model (default: 1)")
    parser.add_argument("--model", help="Extraction model alias (default: API_MODEL or fast)")
    parser.add_argument("--local-extractor", action="store_true",
                        help="Run full pipeline with local extraction rules and no model calls")
    parser.add_argument("--model-config", type=Path, help="Extraction model configuration YAML")
    parser.add_argument("--llm-attempt-timeout", type=float,
                        help="Override the per-attempt timeout in seconds for offline extraction")
    parser.add_argument("--diarization-backend",
                        choices=("sherpa-onnx", "sherpa-onnx-windowed", "sherpa-onnx-adaptive", "pyannote"))
    parser.add_argument("--diarization-model-dir", type=Path, help="Prepared local model directory")
    parser.add_argument("--diarization-role-model", type=Path, help="Optional local role weights")
    parser.add_argument("--diarization-device", help="Diarization device, e.g. cpu or cuda")
    parser.add_argument("--diarization-num-speakers", type=int, help="Known speaker count; omit to infer")
    parser.add_argument("--extraction-batch-size", type=int, help="Target turns per extraction request")
    parser.add_argument("--sku-reading-mode", choices=SKU_READING_MODES,
                        help="Accepted spoken SKU styles: joined, spelled, or both (default)")
    args = parser.parse_args()
    try:
        return 0 if asyncio.run(run(args))["status"] == "completed" else 1
    except Exception as exc:
        print(f"ASR evaluation failed ({type(exc).__name__}). Check inputs, configuration and run.json if created.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
