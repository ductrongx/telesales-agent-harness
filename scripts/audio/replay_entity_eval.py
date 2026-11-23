"""Replay frozen ASR turns through entity extraction without transcribing audio again."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import wer_cer
from ecommerce_callcenter_agent.audio.entities import aggregate_entities, project_entities
from ecommerce_callcenter_agent.audio.extract import _checked_result, _draft_entities
from ecommerce_callcenter_agent.audio.recording import RecordingTurn, prepare_recording
from ecommerce_callcenter_agent.evaluation.entity_metrics import score_entities
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text
from ecommerce_callcenter_agent.perception.entity_schema import catalog_candidates


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _date_for(row: dict, dates: dict[str, str]) -> str:
    return dates.get(row["id"]) or row.get("call_date") or row.get("reference_date") or "2026-10-15"


def _provenance(entities) -> list[dict]:
    return [{"field": entity.name, "value": entity.value,
             "source_turn_id": entity.source_turn_id, "source_text": entity.source_text}
            for entity in entities]


def replay_regex(reference: dict, frozen: dict, dates: dict[str, str]) -> tuple[dict, dict]:
    """Run deterministic rules only.  Catalog retrieval is context, never evidence."""
    output = {}
    for row in reference["dialogues"]:
        identity = row["id"]
        item = frozen[identity]
        vault = PIIVault()
        projected = []
        turns_out = []
        provenance = []
        for index, turn in enumerate(item.get("turns", [])):
            turn_id = turn.get("turn_id") or f"{identity}-turn-{index + 1}"
            source, canonical = prepare_audio_text(turn["text"], vault, _date_for(row, dates))
            candidates = catalog_candidates(canonical)
            entities = _draft_entities(
                source, turn_id, _date_for(row, dates), True, candidates, canonical=canonical)
            projected_entities = project_entities(entities, vault)
            projected.append(projected_entities)
            provenance.extend(_provenance(entities))
            turns_out.append({**turn, "turn_id": turn_id, "text": turn["text"],
                              "normalized_text": canonical, "entities": projected_entities})
        output[identity] = {"text": item.get("text", ""),
                            "entities": aggregate_entities(projected),
                            "turns": turns_out, "entity_provenance": provenance}
    coverage = {"mode": "regex-only", "expected": len(reference["dialogues"]),
                "completed": len(output), "llm_success_count": 0,
                "fallback_count": 0, "provider_failure_reasons": {},
                "per_stage": {"normalization": {"completed": len(output)},
                              "extraction": {"regex_only": len(output)},
                              "scoring": {"completed": len(output)}}}
    return output, coverage


def replay_frozen_rules(reference: dict, frozen: dict, perception: dict,
                        dates: dict[str, str]) -> tuple[dict, dict]:
    """Revalidate the saved provider/fallback entities with current evidence rules."""
    output = {}
    failure_reasons = Counter()
    fallback_count = llm_success = 0
    for row in reference["dialogues"]:
        identity = row["id"]
        item = frozen[identity]
        saved = perception[identity]
        saved_turns = {turn["turn_id"]: turn for turn in saved.get("turns", [])}
        vault = PIIVault()
        projected = []
        turns_out = []
        provenance = []
        dialogue_fallback = False
        for index, turn in enumerate(item.get("turns", [])):
            turn_id = turn.get("turn_id") or f"{identity}-turn-{index + 1}"
            old = saved_turns.get(turn_id)
            if old is None:
                raise ValueError(f"Missing saved perception turn for {identity}/{turn_id}")
            source, canonical = prepare_audio_text(old["text"], vault, _date_for(row, dates))
            old_perception = old.get("perception", {})
            old_notes = old_perception.get("uncertainties", [])
            reasons = [note.removeprefix("regex fallback: ") for note in old_notes
                       if note.startswith("regex fallback:")]
            if reasons:
                dialogue_fallback = True
                failure_reasons.update(reasons)
            candidates = catalog_candidates(canonical)
            raw = {"intent": old_perception.get("intent", "recording"),
                   "entities": old_perception.get("entities", []), "uncertainties": []}
            result = _checked_result(
                raw, {turn_id: [(source, old.get("role", "unknown"))]}, turn_id,
                source, _date_for(row, dates), recording_context=True,
                catalog_candidates=candidates)
            entities = result.entities
            projected_entities = project_entities(entities, vault)
            projected.append(projected_entities)
            provenance.extend(_provenance(entities))
            turns_out.append({**turn, "turn_id": turn_id, "text": old["text"],
                              "normalized_text": canonical, "entities": projected_entities})
        fallback_count += int(dialogue_fallback)
        llm_success += int(not dialogue_fallback)
        output[identity] = {"text": item.get("text", ""),
                            "entities": aggregate_entities(projected),
                            "turns": turns_out, "entity_provenance": provenance,
                            "extraction_status": ("saved_fallback_revalidated" if dialogue_fallback
                                                  else "saved_llm_revalidated")}
    coverage = {"mode": "frozen-provider-rules", "expected": len(reference["dialogues"]),
                "completed": len(output), "llm_success_count": llm_success,
                "fallback_count": fallback_count,
                "provider_failure_reasons": dict(failure_reasons),
                "per_stage": {"normalization": {"completed": len(output)},
                              "extraction": {"saved_llm_revalidated": llm_success,
                                             "saved_fallback_revalidated": fallback_count},
                              "scoring": {"completed": len(output)}}}
    return output, coverage


async def replay_llm(reference: dict, frozen: dict, dates: dict[str, str], *,
                     model: str, model_config: Path, batch_size: int) -> tuple[dict, dict]:
    client = LLMClient(model_config)
    output = {}
    failures = Counter()
    fallback_count = 0
    llm_success = 0
    for row in reference["dialogues"]:
        identity = row["id"]
        item = frozen[identity]
        vault = PIIVault()
        recording_turns = [RecordingTurn(
            turn_id=turn.get("turn_id") or f"{identity}-turn-{index + 1}",
            text=turn["text"], speaker_id=turn.get("speaker_id", "unknown"),
            role=turn.get("role", "unknown"))
            for index, turn in enumerate(item.get("turns", []))]
        prepared = await prepare_recording(
            recording_turns, identity, _date_for(row, dates), client=client,
            model=model, vault=vault, batch_size=batch_size)
        projected = []
        turns_out = []
        provenance = []
        notes = []
        for turn in recording_turns:
            result = prepared.turns[turn.turn_id]
            entities = result.perception.entities
            projected_entities = project_entities(entities, vault)
            projected.append(projected_entities)
            provenance.extend(_provenance(entities))
            notes.extend(result.perception.uncertainties)
            turns_out.append({"turn_id": turn.turn_id, "speaker_id": turn.speaker_id,
                              "role": turn.role, "text": turn.text,
                              "normalized_text": result.canonical_text,
                              "entities": projected_entities})
        reasons = [note for note in notes if note.startswith("regex fallback:")]
        if reasons:
            fallback_count += 1
            for reason in reasons:
                failures[reason.removeprefix("regex fallback: ")] += 1
        else:
            llm_success += 1
        output[identity] = {"text": item.get("text", ""),
                            "entities": aggregate_entities(projected),
                            "turns": turns_out, "entity_provenance": provenance,
                            "extraction_status": "fallback" if reasons else "llm_success"}
    coverage = {"mode": "llm-rules", "expected": len(reference["dialogues"]),
                "completed": len(output), "llm_success_count": llm_success,
                "fallback_count": fallback_count,
                "provider_failure_reasons": dict(failures),
                "per_stage": {"normalization": {"completed": len(output)},
                              "extraction": {"llm_success": llm_success,
                                             "fallback": fallback_count},
                              "scoring": {"completed": len(output)}}}
    return output, coverage


def _score_dir(path: Path, reference: dict, hypotheses: dict) -> dict:
    _write(path / "ground_truth.json", reference)
    _write(path / "hypotheses.json", hypotheses)
    official = wer_cer(str(path))
    if official is None:
        raise RuntimeError("BTC reference scorer did not produce a report")
    strict = score_entities(reference, hypotheses)
    return {"btc_official": official, "strict_internal": strict}


async def run(args) -> dict:
    if args.out.exists():
        raise FileExistsError(args.out)
    reference = _load(args.ground_truth)
    frozen = _load(args.hypotheses)
    dates = _load(args.call_dates) if args.call_dates else {}
    ids = {row["id"] for row in reference["dialogues"]}
    if set(frozen) != ids:
        raise ValueError("Frozen hypotheses and ground truth must contain identical IDs")
    args.out.mkdir(parents=True)
    if args.mode == "regex-only":
        replayed, coverage = replay_regex(reference, frozen, dates)
    elif args.mode == "frozen-provider-rules":
        if not args.perception:
            raise ValueError("--perception is required for frozen-provider-rules")
        replayed, coverage = replay_frozen_rules(
            reference, frozen, _load(args.perception), dates)
    else:
        replayed, coverage = await replay_llm(
            reference, frozen, dates, model=args.model,
            model_config=args.model_config, batch_size=args.batch_size)
    _write(args.out / "hypotheses.json", replayed)
    _write(args.out / "ground_truth.json", reference)
    before = _score_dir(args.out / "before", reference, frozen)
    after = _score_dir(args.out / "after", reference, replayed)
    report = {"input_policy": "same frozen transcript IDs; no ASR rerun; ground truth not used by extraction",
              "coverage": coverage, "before": before, "after": after,
              "comparison": {
                  "btc_entity_accuracy_delta_points": round(
                      after["btc_official"]["entity_accuracy"]
                      - before["btc_official"]["entity_accuracy"], 1),
                  "strict_micro_f1_delta": round(
                      after["strict_internal"]["micro"]["f1"]
                      - before["strict_internal"]["micro"]["f1"], 4),
              }}
    _write(args.out / "report.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--hypotheses", type=Path, required=True,
                        help="Frozen full-pipeline hypotheses containing turns")
    parser.add_argument("--call-dates", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("regex-only", "frozen-provider-rules", "llm-rules"),
                        required=True)
    parser.add_argument("--perception", type=Path,
                        help="Saved perception.json required by frozen-provider-rules")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--model-config", type=Path, default=ROOT / "configs/model.yaml")
    parser.add_argument("--batch-size", type=int, default=12)
    args = parser.parse_args()
    try:
        report = asyncio.run(run(args))
    except Exception as exc:
        print(f"Replay failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(json.dumps({"coverage": report["coverage"],
                      "comparison": report["comparison"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
