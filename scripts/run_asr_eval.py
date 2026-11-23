"""Evaluate lexically corrected ASR before business ITN, with a raw-ASR baseline."""
from __future__ import annotations

import argparse
import asyncio
from copy import deepcopy
from collections import Counter
from datetime import date
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import wer_cer
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline
from ecommerce_callcenter_agent.audio.postprocess import POSTPROCESSING_POLICY
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer
from ecommerce_callcenter_agent.audio.rules_v2 import format_normalized_money_v2
from ecommerce_callcenter_agent.evaluation.asr_normalize import NORMALIZATION_POLICY, normalize_asr_text
from ecommerce_callcenter_agent.evaluation.entity_metrics import score_entities, score_aligned_turn_entities
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.perception.audio_text import postprocess_audio_text
from scripts.audio.score_turns import build_reference as build_turn_reference, score as score_turns

AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm", ".mp4", ".aac"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_sha() -> str | None:
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def model_artifact_info(model: str, revision: str | None = None) -> tuple[str | None, Path | None]:
    local = (ROOT / "models/asr/phowhisper-small-ct2" if model == "phowhisper-small"
             else Path(model))
    if local.is_dir() and (local / "model.bin").is_file():
        return revision, local / "model.bin"
    if model in {"tiny", "base", "small", "medium", "large-v2", "large-v3"}:
        cache = Path(os.environ.get("HF_HUB_CACHE", str(
            Path.home() / ".cache/huggingface/hub")))
        snapshots = cache / f"models--Systran--faster-whisper-{model}" / "snapshots"
        matches = [path for path in snapshots.glob("*/model.bin") if path.is_file()]
        if revision:
            matches = [path for path in matches if path.parent.name == revision]
        if len(matches) == 1:
            return matches[0].parent.name, matches[0]
    return revision, None


def valid_date(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must use YYYY-MM-DD")
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        raise ValueError(f"{label} must use YYYY-MM-DD") from None
    return value


def dialogue_call_dates(reference: dict, fallback: str, mapping_path: Path | None = None) -> dict[str, str]:
    mapping = json.loads(mapping_path.read_text(encoding="utf-8")) if mapping_path else {}
    if not isinstance(mapping, dict):
        raise ValueError("Call dates must be an ID-to-date JSON object")
    ids = {row["id"] for row in reference["dialogues"]}
    return {row["id"]: valid_date(mapping.get(row["id"], row.get("call_date", fallback)),
                                  f"call_date for {row['id']}") for row in reference["dialogues"]}


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, max(0, int((len(ordered) - 1) * quantile + 0.5)))], 3)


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
        seed = getattr(args, "sample_seed", None)
        if seed is None:
            seed = random.SystemRandom().randrange(2**32)
            args.sample_seed = seed
        sampled = set(random.Random(seed).sample(sorted(files), sample_size))
        reference["dialogues"] = [row for row in reference["dialogues"] if row["id"] in sampled]
        files = {identity: path for identity, path in files.items() if identity in sampled}
    return reference, files, call_date


def score(out: Path, reference: dict, hypotheses: dict,
          completed_ids: set[str] | None = None) -> dict:
    result = wer_cer(str(out))
    if result is None:
        raise RuntimeError("Reference scorer did not produce a result")
    # BTC allows any distinct conversation-level occurrence. The bundled scorer
    # handles reference lists but compares predicted lists as string literals.
    correct = total = 0
    by_entity: dict[str, dict[str, int]] = {}
    for row in reference["dialogues"]:
        if completed_ids is not None and row["id"] not in completed_ids:
            continue
        predicted = hypotheses[row["id"]]["entities"]
        for name, expected in row.get("entities", {}).items():
            total += 1
            counts = by_entity.setdefault(name, {"correct": 0, "missing": 0, "wrong": 0})
            if name not in predicted:
                counts["missing"] += 1
                continue
            values = predicted[name] if isinstance(predicted[name], list) else [predicted[name]]
            targets = expected if isinstance(expected, list) else [expected]
            matched = any(str(value) == str(target) for value in values for target in targets)
            correct += int(matched)
            counts["correct" if matched else "wrong"] += 1
    result["entity_accuracy"] = round(100 * correct / total, 1) if total else None
    result["n_entities"] = total
    result["entity_errors_by_type"] = by_entity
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
    wall_started = time.perf_counter()
    reference, audio_files, call_date = load_inputs(args)
    if getattr(args, "split", None):
        split_path = getattr(args, "splits_file", None)
        if split_path is None:
            raise ValueError("--split requires --splits-file")
        splits = json.loads(split_path.read_text(encoding="utf-8"))
        expected = (splits["btc_public"] if args.split == "btc-public"
                    else splits["generated"][args.split])
        if set(expected) != {row["id"] for row in reference["dialogues"]}:
            raise ValueError("Selected IDs differ from the frozen split")
    dates = dialogue_call_dates(reference, call_date, getattr(args, "call_dates", None))
    settings = Settings.from_env()
    # Provider failure payloads can be very large and may contain private text.
    for logger_name in ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy", "httpx", "httpcore"):
        logging.getLogger(logger_name).disabled = True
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
    rules_profile = getattr(args, "rules_profile", None) or settings.asr_rules_profile
    mode = getattr(args, "mode", None) or ("asr-only" if getattr(args, "asr_only", False)
                                           else "full-pipeline")
    if getattr(args, "asr_only", False) and mode != "asr-only":
        raise ValueError("--asr-only conflicts with --mode full-pipeline")
    if mode not in {"asr-only", "full-pipeline"}:
        raise ValueError("Unknown evaluation mode")
    asr_only = mode == "asr-only"
    asr_temperature = getattr(args, "asr_temperature", None)
    compute_type = args.compute_type or settings.asr_compute_type
    vad_filter = not getattr(args, "no_vad", False)
    vad_min_silence_duration_ms = getattr(args, "vad_min_silence_duration_ms", None)
    condition_on_previous_text = not getattr(args, "no_condition_on_previous_text", False)
    no_speech_threshold = getattr(args, "no_speech_threshold", None)
    chunk_length = getattr(args, "chunk_length", None)
    # Never overwrite a previous run or the source ground truth.
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "raw").mkdir()
    (args.out / "postprocessed").mkdir()
    (args.out / "normalized").mkdir()
    (args.out / "baseline").mkdir()
    from importlib.metadata import PackageNotFoundError, version
    try:
        faster_whisper_version = version("faster-whisper")
    except PackageNotFoundError:
        faster_whisper_version = None
    rules_paths = [ROOT / "src/ecommerce_callcenter_agent/audio/postprocess.py",
                   ROOT / "src/ecommerce_callcenter_agent/audio/rules_v2.py",
                   settings.asr_corrections_path]
    rules_hashes = {str(path.resolve()): sha256(path) for path in rules_paths if path.is_file()}
    model_revision, model_artifact = model_artifact_info(
        asr_model, getattr(args, "model_revision", None))
    audio_hashes = {identity: {"file": path.name, "sha256": sha256(path), "bytes": path.stat().st_size}
                    for identity, path in sorted(audio_files.items())}
    manifest = {
        "status": "failed", "normalization": NORMALIZATION_POLICY,
        "postprocessing": POSTPROCESSING_POLICY, "vad_filter": vad_filter,
        "mode": mode, "git_commit": git_sha(), "working_tree_dirty": bool(subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
            capture_output=True, text=True, check=False).stdout.strip()),
        "faster_whisper_version": faster_whisper_version,
        "model_checkpoint_revision": model_revision,
        "model_artifact_sha256": sha256(model_artifact) if model_artifact and model_artifact.is_file() else None,
        "rules_sha256": rules_hashes,
        "ground_truth_sha256": sha256(args.ground_truth),
        "call_dates_sha256": sha256(args.call_dates) if getattr(args, "call_dates", None) else None,
        "audio_files": audio_hashes,
        "sample_seed": getattr(args, "sample_seed", None),
        "split": getattr(args, "split", None),
        "splits_file_sha256": sha256(args.splits_file) if getattr(args, "splits_file", None) else None,
        "turn_alignment_sha256": (sha256(args.turn_alignment)
                                  if getattr(args, "turn_alignment", None) else None),
        "decoder": {"language": "vi", "temperature": asr_temperature,
                    "vad_filter": vad_filter, "vad_min_silence_duration_ms": vad_min_silence_duration_ms,
                    "word_timestamps": True,
                    "condition_on_previous_text": condition_on_previous_text,
                    "no_speech_threshold": no_speech_threshold, "chunk_length": chunk_length},
        "ground_truth": str(args.ground_truth.resolve()), "audio_dir": str(args.audio_dir.resolve()),
        "corrections": str(settings.asr_corrections_path.resolve()),
        "call_date": call_date, "call_dates": dates,
        "ids": [row["id"] for row in reference["dialogues"]],
        "asr_model": asr_model, "device": device,
        "rules_profile": rules_profile,
        "asr_only": asr_only,
        "asr_temperature": asr_temperature,
        "compute_type": compute_type, "model": args.model or settings.model,
        "workers": workers, "cpu_threads": cpu_threads,
        "completed": 0, "asr_completed": 0, "failed": 0, "errors": [],
        "stage_status": {},
        "diarization": {
            "backend": settings.diarization_backend,
            "model_dir": str(settings.audio_diarization_config().resolved_model_dir()),
            "device": settings.diarization_device,
            "num_speakers": settings.diarization_num_speakers,
        },
        "extraction_batch_size": settings.extraction_batch_size,
        "extraction_model_config_sha256": (sha256(args.model_config or settings.model_config_path)
                                            if not asr_only and (args.model_config or settings.model_config_path).is_file()
                                            else None),
        "extraction_prompt_sha256": (sha256(ROOT / "src/ecommerce_callcenter_agent/audio/prompts.py")
                                     if not asr_only else None),
    }
    raw, postprocessed, normalized, hypotheses, baseline, perceptions, timings, raw_segments = {}, {}, {}, {}, {}, {}, {}, {}
    recognizers: list[LocalRecognizer] = []
    peak_rss_bytes: int | None = None
    stop_memory_sampling = asyncio.Event()

    async def sample_memory() -> None:
        nonlocal peak_rss_bytes
        try:
            import psutil
        except ImportError:
            return
        process = psutil.Process(os.getpid())
        while not stop_memory_sampling.is_set():
            try:
                processes = [process, *process.children(recursive=True)]
                current = sum(item.memory_info().rss for item in processes if item.is_running())
                peak_rss_bytes = max(peak_rss_bytes or 0, current)
            except psutil.Error:
                pass
            try:
                await asyncio.wait_for(stop_memory_sampling.wait(), 0.25)
            except TimeoutError:
                pass

    memory_task = asyncio.create_task(sample_memory())
    try:
        client = None if asr_only else LLMClient(args.model_config or settings.model_config_path)
        model = args.model or settings.model
        # One recognizer + pipeline per worker so transcription runs in parallel.
        pipelines = []
        for _ in range(workers):
            recognizer = LocalRecognizer(
                model=asr_model, device=device, compute_type=compute_type,
                max_duration_seconds=settings.audio_max_duration_seconds,
                cpu_threads=cpu_threads,
                temperature=asr_temperature,
                vad_filter=vad_filter,
                vad_min_silence_duration_ms=vad_min_silence_duration_ms,
                condition_on_previous_text=condition_on_previous_text,
                no_speech_threshold=no_speech_threshold,
                chunk_length=chunk_length,
            )
            recognizers.append(recognizer)
            pipelines.append(AudioPipeline(
                recognizer, client=client, model=model,
                corrections_path=settings.asr_corrections_path,
                diarization_config=settings.audio_diarization_config(),
                extraction_batch_size=settings.extraction_batch_size,
                rules_profile=rules_profile,
                enable_diarization=not asr_only,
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
                timing = None
                segments_dump = None
                try:
                    if dialogue_id not in audio_files:
                        raise FileNotFoundError("Missing audio")
                    metadata = AudioMetadata(recording_id=dialogue_id, channel="hotline",
                                             call_date=dates[dialogue_id])
                    load_before = pipeline.recognizer.model_load_seconds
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
                    timing = {
                        "audio_seconds": transcript.recognition.duration_seconds,
                        "decode_seconds": transcript.recognition.decode_seconds,
                        "asr_seconds": transcript.recognition.asr_seconds,
                        "model_load_seconds": round(pipeline.recognizer.model_load_seconds - load_before, 3),
                    }
                    asr_done = True
                    segments_dump = {
                        "duration_seconds": transcript.recognition.duration_seconds,
                        "segments": [{"start": segment.start, "end": segment.end, "text": segment.text}
                                     for segment in transcript.recognition.segments],
                        "words": [{"start": word.start, "end": word.end, "text": word.text}
                                  for word in transcript.recognition.words],
                    }
                    if not asr_only:
                        stage = "perception"
                        result = await pipeline.perceive(transcript, metadata)
                        perception_dump = result.response.model_dump(mode="json")
                        timing.update(result.response.timing.model_dump(mode="json"))
                        prediction = result.hypothesis.model_dump(mode="json")
                    print(f"{dialogue_id}: completed", flush=True)
                except Exception as exc:
                    # Exception messages can contain provider payloads/PII. Save only a safe code.
                    code = getattr(exc, "code", type(exc).__name__)
                    if str(code).startswith(("diarization_", "alignment_")):
                        stage = "diarization"
                    error = {"id": dialogue_id, "stage": stage, "code": code}
                    print(f"{dialogue_id}: failed ({code})", file=sys.stderr, flush=True)
                return dialogue_id, raw_prediction, prediction, perception_dump, asr_done, error, timing, segments_dump

        # gather preserves input order, so results stay deterministic.
        results = await asyncio.gather(*[
            process_one(row, pipelines[index % workers])
            for index, row in enumerate(reference["dialogues"])
        ])

        provider_failures = Counter()
        for dialogue_id, raw_prediction, prediction, perception_dump, asr_done, error, timing, segments_dump in results:
            manifest["stage_status"][dialogue_id] = {
                "recognition": "completed" if asr_done else "failed",
                "diarization": ("skipped" if asr_only else "completed" if perception_dump is not None
                                  else "failed" if asr_done and error and error["stage"] == "diarization"
                                  else "not_measured"),
                "extraction": ("skipped" if asr_only else "completed" if perception_dump is not None
                               else "failed" if asr_done and error and error["stage"] != "diarization"
                               else "not_measured"),
            }
            if error is not None:
                manifest["failed"] += 1
                manifest["errors"].append(error)
            if asr_done:
                manifest["asr_completed"] += 1
            if error is None:
                manifest["completed"] += 1
            if perception_dump is not None:
                perceptions[dialogue_id] = perception_dump
                notes = [note for item in [perception_dump.get("perception", {}),
                                            *(turn.get("perception", {}) for turn in perception_dump.get("turns", []))]
                         for note in item.get("uncertainties", [])]
                provider_failures.update(set(
                    note.removeprefix("regex fallback: ") for note in notes
                    if note.startswith("regex fallback: model/JSON failure")))
                if any("fallback" in note.lower() or "model/JSON failure" in note for note in notes):
                    manifest["stage_status"][dialogue_id]["extraction"] = "degraded_fallback"
                normalized[dialogue_id] = {
                    "text": perception_dump["normalized_text"],
                    "turns": [{"turn_id": turn["turn_id"], "text": turn["normalized_text"]}
                              for turn in perception_dump["turns"]],
                }
            else:
                canonical = postprocess_audio_text(prediction["text"], dates[dialogue_id]) if prediction["text"] else ""
                if rules_profile == "v2":
                    canonical = format_normalized_money_v2(canonical)
                normalized[dialogue_id] = {"text": canonical, "turns": []}
            if timing is not None:
                timings[dialogue_id] = timing
            if segments_dump is not None:
                raw_segments[dialogue_id] = segments_dump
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
        write_json(args.out / "raw" / "segments.json", raw_segments)
        write_json(args.out / "postprocessed" / "hypotheses.json", postprocessed)
        write_json(args.out / "normalized" / "hypotheses.json", normalized)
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
        completed_ids = ({identity for identity, status in manifest["stage_status"].items()
                          if status["extraction"] == "completed"}
                         if not asr_only else set())
        report = score(args.out, normalized_reference, hypotheses,
                       completed_ids=completed_ids)
        if asr_only:
            report["entity_accuracy"] = None
            report["n_entities"] = 0
            report["entity_errors_by_type"] = {}
            report["entity_scoring"] = "Not measured: asr-only skips diarization and extraction"
        report["entity_extended"] = score_entities(
            normalized_reference, hypotheses, completed_ids=completed_ids)
        if getattr(args, "turn_alignment", None):
            alignment = json.loads(args.turn_alignment.read_text(encoding="utf-8"))
            report["entity_per_turn"] = score_aligned_turn_entities(
                normalized_reference, hypotheses, alignment)
        else:
            report["entity_per_turn"] = {"status": "not_measured",
                                         "reason": "no explicit complete turn alignment supplied"}
        report["postprocessing"] = POSTPROCESSING_POLICY
        report["raw_asr_baseline"] = baseline_report
        report["comparison"] = {
            "WER_delta_points": round(report["WER"] - baseline_report["WER"], 1),
            "CER_delta_points": round(report["CER"] - baseline_report["CER"], 1),
            "policy": "Same scoring normalization and ID coverage; negative delta is better.",
        }
        report["coverage"] = {"expected": len(hypotheses), "completed": manifest["completed"],
                              "asr_completed": manifest["asr_completed"], "failed": manifest["failed"],
                              "extraction_measured": len(completed_ids),
                              "by_stage": {stage: {state: sum(item[stage] == state for item in manifest["stage_status"].values())
                                                   for state in {item[stage] for item in manifest["stage_status"].values()}}
                                           for stage in ("recognition", "diarization", "extraction")}}
        report["coverage"]["degraded_fallback"] = sum(
            status["extraction"] == "degraded_fallback"
            for status in manifest["stage_status"].values())
        report["coverage"]["llm_success_count"] = sum(
            status["extraction"] == "completed" for status in manifest["stage_status"].values())
        report["coverage"]["fallback_count"] = report["coverage"]["degraded_fallback"]
        report["coverage"]["provider_failure_reasons"] = dict(provider_failures)
        turn_ids = {identity for identity, status in manifest["stage_status"].items()
                    if status["diarization"] == "completed" and
                    next(row for row in reference["dialogues"] if row["id"] == identity).get("turns")}
        if turn_ids:
            turn_reference = build_turn_reference(reference, turn_ids,
                                                  getattr(args, "turn_labels_dir", None))
            turn_predictions = {identity: postprocessed[identity] for identity in turn_ids}
            report["turns"] = score_turns(turn_reference, turn_predictions)
            write_json(args.out / "turn_ground_truth.json", turn_reference)
            write_json(args.out / "turn_report.json", report["turns"])
        else:
            report["turns"] = {"status": "not_measured", "reason": "no successful diarization with turn labels"}
        report["latency"] = {
            "per_dialogue": timings,
            "asr_seconds_total": round(sum(item["asr_seconds"] for item in timings.values()), 3),
            "audio_seconds_total": round(sum(item["audio_seconds"] for item in timings.values()), 3),
        }
        for stage in ("model_load_seconds", "decode_seconds", "asr_seconds", "diarization_seconds", "alignment_seconds",
                      "preparation_extraction_seconds", "total_seconds"):
            measurements = [item[stage] for item in timings.values() if stage in item]
            report["latency"][stage] = {
                "n": len(measurements), "sum": round(sum(measurements), 3),
                "p50": percentile(measurements, 0.5), "p95": percentile(measurements, 0.95)}
        report["latency"]["rtf_asr"] = (round(report["latency"]["asr_seconds_total"] /
                                                 report["latency"]["audio_seconds_total"], 3)
                                           if report["latency"]["audio_seconds_total"] else None)
        report["latency"]["wall_clock_seconds"] = round(time.perf_counter() - wall_started, 3)
        report["latency"]["peak_process_tree_rss_bytes_sampled"] = peak_rss_bytes
        report["latency"]["throughput_audio_seconds_per_wall_second"] = (
            round(report["latency"]["audio_seconds_total"] / report["latency"]["wall_clock_seconds"], 3)
            if report["latency"]["wall_clock_seconds"] else None)
        report["status"] = ("failed" if manifest["failed"] else
                            "degraded" if report["coverage"]["degraded_fallback"] else "completed")
        write_json(args.out / "report.json", report)
        manifest["status"] = report["status"]
        manifest["wall_clock_seconds"] = report["latency"]["wall_clock_seconds"]
        print(json.dumps({"status": report["status"], "WER": report["WER"],
                          "CER": report["CER"], "entity_accuracy": report["entity_accuracy"],
                          "coverage": report["coverage"]}, ensure_ascii=True))
    finally:
        stop_memory_sampling.set()
        await memory_task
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
    parser.add_argument("--call-dates", type=Path,
                        help="Optional ID-to-YYYY-MM-DD JSON metadata; overrides row dates")
    parser.add_argument("--asr-model", help="Whisper model name or local model directory")
    parser.add_argument("--rules-profile", choices=("legacy", "v2"),
                        help="Lexical rules; default API_ASR_RULES_PROFILE or legacy")
    parser.add_argument("--asr-only", action="store_true",
                        help="Deprecated alias for --mode asr-only")
    parser.add_argument("--mode", choices=("asr-only", "full-pipeline"),
                        help="Evaluation stages; default full-pipeline")
    parser.add_argument("--sample-seed", type=int,
                        help="Seed for --sample-size; explicit --ids is preferable for frozen runs")
    parser.add_argument("--split", choices=("dev", "validation", "holdout", "btc-public"),
                        help="Record the predeclared evaluation split in run.json")
    parser.add_argument("--splits-file", type=Path,
                        help="Frozen split JSON; required with --split")
    parser.add_argument("--model-revision", help="Pinned ASR model checkpoint revision/commit")
    parser.add_argument("--turn-labels-dir", type=Path,
                        help="Optional <ID>.turns.json synthesis timestamps for turn scoring")
    parser.add_argument("--turn-alignment", type=Path,
                        help="Optional explicit reference idx to prediction turn_id map for per-turn entity score")
    parser.add_argument("--asr-temperature", type=float,
                        help="Fixed decoding temperature, e.g. 0 for reproducible comparisons")
    parser.add_argument("--no-vad", action="store_true", help="Ablation: disable ASR VAD")
    parser.add_argument("--vad-min-silence-duration-ms", type=int,
                        help="Ablation: faster-whisper VAD minimum silence duration")
    parser.add_argument("--no-condition-on-previous-text", action="store_true",
                        help="Ablation: prevent previous segment text conditioning")
    parser.add_argument("--no-speech-threshold", type=float,
                        help="Ablation: decoder no-speech threshold")
    parser.add_argument("--chunk-length", type=int,
                        help="Ablation: decoder chunk length in seconds; no overlap added")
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
