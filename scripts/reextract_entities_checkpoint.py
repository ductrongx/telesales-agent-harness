"""Re-run the entity extractor on a completed ASR/diarization checkpoint."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
from shutil import copyfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv

from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.audio.entities import aggregate_entities, project_entities
from ecommerce_callcenter_agent.audio.recording import RecordingTurn, prepare_recording
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from scripts.run_asr_eval import score, write_json


def _entity_list(value):
    return value if isinstance(value, list) else [value]


async def run(args: argparse.Namespace) -> dict:
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    settings = Settings.from_env()
    if args.sku_reading_mode:
        settings = Settings.model_validate({
            **settings.model_dump(), "asr_sku_reading_mode": args.sku_reading_mode,
        })
    reference = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    old_hypotheses = json.loads((args.source_run / "hypotheses.json").read_text(encoding="utf-8"))
    old_run = json.loads((args.source_run / "run.json").read_text(encoding="utf-8"))
    ids = [row["id"] for row in reference.get("dialogues", [])]
    if not ids or set(ids) != set(old_hypotheses):
        raise ValueError("Ground truth and checkpoint IDs do not match")
    if old_run.get("status") != "completed" or old_run.get("completed") != len(ids):
        raise ValueError("Source checkpoint is not a completed full run")
    if args.out.exists():
        raise ValueError("Output directory already exists")
    args.out.mkdir(parents=True)
    (args.out / "predictions").mkdir()
    (args.out / "baseline").mkdir()
    write_json(args.out / "ground_truth.json", reference)
    client = None
    if not args.local_only:
        from ecommerce_callcenter_agent.llm.client import LLMClient

        client = LLMClient(args.model_config or settings.model_config_path)
    hypotheses: dict[str, dict] = {}
    perceptions: dict[str, dict] = {}
    manifest = {
        "extraction_mode": "deterministic" if args.local_only else "hybrid",
        "status": "running",
        "model": None if args.local_only else (args.model or settings.model), "source_run": str(args.source_run.resolve()),
        "ground_truth": str(args.ground_truth.resolve()),
        "sku_reading_mode": settings.asr_sku_reading_mode,
        "asr_reused": True, "diarization_reused": True,
        "completed": 0, "failed": 0, "errors": [],
        "hybrid_fallback_recordings": [],
    }
    retry_ids = set(ids)
    if args.retry_from:
        previous = json.loads((args.retry_from / "run.json").read_text(encoding="utf-8"))
        if (args.local_only or previous.get("status") != "degraded"
                or previous.get("extraction_mode") != "hybrid"
                or previous.get("completed") != len(ids)
                or previous.get("source_run") != manifest["source_run"]
                or previous.get("ground_truth") != manifest["ground_truth"]
                or previous.get("sku_reading_mode") != manifest["sku_reading_mode"]
                or previous.get("model", manifest["model"]) != manifest["model"]):
            raise ValueError("Retry needs a compatible degraded hybrid replay")
        retry_ids = set(previous["hybrid_fallback_recordings"])
        if not retry_ids or not retry_ids <= set(ids):
            raise ValueError("Invalid fallback IDs in previous replay")
        hypotheses = json.loads((args.retry_from / "hypotheses.json").read_text(encoding="utf-8"))
        perceptions = json.loads((args.retry_from / "perception.json").read_text(encoding="utf-8"))
        if set(hypotheses) != set(ids) or set(perceptions) != set(ids):
            raise ValueError("Prior replay does not cover the same IDs")
        for recording_id in set(ids) - retry_ids:
            path = Path("predictions") / f"{recording_id}.json"
            copyfile(args.retry_from / path, args.out / path)
        manifest["completed"] = len(ids) - len(retry_ids)
        manifest["retry_from"] = str(args.retry_from.resolve())
    write_json(args.out / "run.json", manifest)
    call_date = args.call_date or old_run.get("call_date", "2026-10-15")
    try:
        for row in reference["dialogues"]:
            recording_id = row["id"]
            if recording_id not in retry_ids:
                continue
            old = old_hypotheses[recording_id]
            checkpoint_path = args.source_run / "predictions" / f"{recording_id}.json"
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            source_turns = old.get("turns", [])
            if not source_turns:
                raise ValueError(f"Missing stored diarized turns for {recording_id}")
            turns = [RecordingTurn(
                turn_id=item["turn_id"], text=item["text"],
                speaker_id=item.get("speaker_id", "unknown"),
                role=item.get("role", "unknown"),
            ) for item in source_turns]
            vault = PIIVault()
            if args.delay_seconds:
                await asyncio.sleep(args.delay_seconds)
            prepared = await prepare_recording(
                turns, recording_id, call_date, client=client,
                model=args.model or settings.model, vault=vault,
                batch_size=settings.extraction_batch_size,
                sku_reading_mode=settings.asr_sku_reading_mode,
            )
            if not args.local_only and any(
                note.startswith(("regex fallback: model/JSON failure",
                                 "regex fallback: invalid flat envelope",
                                 "regex fallback: invalid entity list"))
                for note in prepared.perception.uncertainties
            ):
                manifest["hybrid_fallback_recordings"].append(recording_id)
            turn_entities = []
            new_turns = []
            for item in source_turns:
                result = prepared.turns[item["turn_id"]]
                projected = project_entities(result.perception.entities, vault)
                turn_entities.append(projected)
                new_turns.append({
                    **item, "normalized_text": result.canonical_text,
                    "entities": projected,
                })
            entities = aggregate_entities(turn_entities)
            hypotheses[recording_id] = {
                "text": old["text"], "entities": entities, "turns": new_turns,
            }
            perceptions[recording_id] = {
                "intent": prepared.perception.intent,
                "entities": [item.model_dump(mode="json")
                             for item in prepared.perception.entities],
                "uncertainties": prepared.perception.uncertainties,
            }
            write_json(args.out / "predictions" / f"{recording_id}.json", {
                "prediction": hypotheses[recording_id],
                "source_asr_sha256": checkpoint.get("audio_sha256"),
                "asr_reused": True, "diarization_reused": True,
            })
            manifest["completed"] += 1
            write_json(args.out / "run.json", manifest)
            print(f"{recording_id}: entities complete", flush=True)
    except Exception as exc:
        manifest["status"] = "failed"
        manifest["failed"] += 1
        manifest["errors"].append({"stage": "extraction", "code": type(exc).__name__})
        write_json(args.out / "run.json", manifest)
        raise
    write_json(args.out / "hypotheses.json", hypotheses)
    write_json(args.out / "perception.json", perceptions)
    old_baseline = args.source_run / "baseline" / "report.json"
    if old_baseline.is_file():
        (args.out / "baseline" / "report.json").write_bytes(old_baseline.read_bytes())
    result = score(args.out, reference, hypotheses, args.audio_dir,
                   settings.asr_sku_reading_mode)
    result["extraction_mode"] = manifest["extraction_mode"]
    result["model"] = manifest["model"]
    result["postprocessing"] = old_run.get("postprocessing")
    result["source_asr_run"] = str(args.source_run.resolve())
    result["asr_reused"] = True
    result["diarization_reused"] = True
    old_report = json.loads((args.source_run / "report.json").read_text(encoding="utf-8"))
    result["asr_timing"] = old_report.get("asr_timing", old_run.get("asr_timing"))
    result["raw_asr_baseline"] = old_report.get("raw_asr_baseline")
    result["comparison"] = old_report.get("comparison")
    result["coverage"] = {
        "expected": len(ids), "completed": manifest["completed"],
        "asr_completed": old_run.get("asr_completed"), "failed": 0,
    }
    result["hybrid_fallback_recordings"] = manifest["hybrid_fallback_recordings"]
    manifest["status"] = (
        "degraded" if manifest["hybrid_fallback_recordings"] else "completed"
    )
    result["status"] = manifest["status"]
    manifest["asr_completed"] = old_run.get("asr_completed")
    manifest["asr_timing"] = old_run.get("asr_timing", {})
    write_json(args.out / "report.json", result)
    write_json(args.out / "run.json", manifest)
    print(json.dumps({key: value for key, value in result.items()
                      if key not in ("per_dialogue", "entity_fields", "role_scoring")},
                     ensure_ascii=False, indent=2))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-run", required=True, type=Path)
    parser.add_argument("--ground-truth", required=True, type=Path)
    parser.add_argument("--audio-dir", required=True, type=Path,
                        help="Directory containing local BTC role sidecars")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--delay-seconds", type=float, default=0,
                        help="Pause before each extraction to respect provider limits")
    parser.add_argument("--retry-from", type=Path, help="Retry only fallback IDs from a degraded hybrid replay")
    parser.add_argument("--local-only", action="store_true",
                        help="Run deterministic extraction without a provider")
    parser.add_argument("--model")
    parser.add_argument("--model-config", type=Path)
    parser.add_argument("--call-date")
    parser.add_argument("--sku-reading-mode", choices=("both", "spelled", "joined"))
    args = parser.parse_args()
    if not 0 <= args.delay_seconds <= 60:
        parser.error("--delay-seconds must be between 0 and 60")
    result = asyncio.run(run(args))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
