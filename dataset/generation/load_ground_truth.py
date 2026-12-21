"""Export hotline conversations to BTC-compatible spoken-text ASR ground truth."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from hashlib import sha256
import tempfile
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from entity_contract import aggregate_entities
import ground_truth_rubric as rubric
from llm import ROOT, JsonLLM, get_agent_voice_metadata, get_llm_config
from schemas import GroundTruthDialogue, GroundTruthDocument, Turn
from conversation_store import read_conversations
from seed_data import INPUT_DIR
from catalog_metadata import check_output_profile, record_output_profile
from ecommerce_callcenter_agent.catalog.provider import active_catalog

DEFAULT_PRODUCTS = INPUT_DIR / "Products.jsonl"
PRONUNCIATION_VOCABULARY = ROOT / "configs/asr_product_patterns.json"
REVIEW_LOG = "judge_reviews.jsonl"
REVIEW_SUMMARY = "judge_summary.json"
REFERENCE_FORMAT = 'asr/hypotheses.json = {"D01":{"text":"...","entities":{},"turns":[{"idx":1,"speaker":"A|C","start":0.0,"end":3.2,"text":"...","entities":{}}]}}'
ENTITIES_RULE = ("Conversation-level entities are the UNION of every entity mentioned. A field mentioned more than once "
                  "with DIFFERENT values is one LIST in order of mention, and its name is listed (sorted) in entities_multi. "
                  "Entity Accuracy: matching any value in the list is correct; a hypothesis with turns[] is also scored strictly "
                  "per turn (turns[].entities). Do not infer which product the customer chose from entities.")
NORMALIZATION = ("Before WER/CER: lowercase, NFC, remove punctuation, and collapse whitespace. Ground truth writes numbers as spoken Vietnamese words; normalize ASR text to the same form before WER. Compare entities by exact match after ITN; multi-valued fields retain distinct values in first-mention order and are listed in entities_multi.")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _SpokenTurn(Turn):
    model_config = ConfigDict(extra="forbid", strict=True)

    entities: dict[str, Any]

    @field_validator("text")
    @classmethod
    def no_digits(cls, text: str) -> str:
        if re.search(r"\d", text):
            raise ValueError("spoken text contains decimal digit")
        # Capitalized vowel syllables (E pia, Y, A...) are already pronounceable.
        # Consonant model letters and intact uppercase acronyms still need spelling.
        if re.search(r"(?<!\w)[A-Z]{2,}(?!\w)|(?<!\w)[BCDFGHJKLMNPQRSTVWXZ](?!\w)", text):
            raise ValueError("spoken text contains an unspoken acronym or model letter")
        return text


class _TurnResponse(_Strict):
    turns: list[_SpokenTurn]


class _Fidelity(_Strict):
    faithful: bool
    issues: list[str]
    score: int = Field(ge=1, le=5, strict=True)
    summary: str = Field(min_length=1)


def _atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()

def _products(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return [{k: row[k] for k in ("sku", "name", "aliases") if k in row}
                for line in stream if line.strip() for row in [json.loads(line)]]


def _foreign_spellings() -> re.Pattern[str]:
    """Reject known foreign spellings from the existing product-name vocabulary."""
    names = json.loads(PRONUNCIATION_VOCABULARY.read_text(encoding="utf-8"))
    words = {
        word for name in names for word in re.findall(r"[^\W\d_]+", name)
        if word.isascii() and len(word) > 1
    }
    words.update(("COD", "HEPA", "wifi", "app"))
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(word) for word in sorted(words)) + r")(?!\w)",
                      re.IGNORECASE)


class ExportFailed(ValueError):
    """Requested calls failed; their reviews and successful checkpoints are saved."""


def _passed(review: dict[str, Any], min_score: int) -> bool:
    score = review.get("score")
    return (review.get("faithful") is True and not review.get("issues")
            and isinstance(score, int) and score >= min_score)


def _append_review(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            if path.exists():
                with path.open("rb") as previous:
                    shutil.copyfileobj(previous, stream)
            stream.write((json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _document(dialogues, sessions) -> GroundTruthDocument:
    dates = {sessions[sid].call_date for sid in dialogues if sid in sessions}
    return GroundTruthDocument(
        description="Synthetic hotline conversation ASR ground truth.",
        normalization_rule=NORMALIZATION, hypotheses_format=REFERENCE_FORMAT, entities_rule=ENTITIES_RULE,
        reference_date=next(iter(dates)) if len(dates) == 1 and set(dialogues) <= sessions.keys() else None,
        dialogues=list(dialogues.values()))


def _summary(sessions, exported, latest, fingerprints, min_score):
    passed, failed, unreviewed, stale, missing = [], [], [], [], []
    for sid in sessions:
        review = latest.get(sid)
        if sid not in exported:
            missing.append(sid)
        if review is None:
            unreviewed.append(sid)
        elif review.get("source_hash") != fingerprints[sid]:
            stale.append(sid)
        elif not _passed(review, min_score):
            failed.append(sid)
        elif sid in exported:
            passed.append(sid)
    scores = [r["score"] for sid, r in latest.items() if sid in sessions
              and r.get("source_hash") == fingerprints[sid] and isinstance(r.get("score"), int)]
    return {
        "rubric_version": rubric.RUBRIC_VERSION,
        "min_score": min_score, "total_sessions": len(sessions),
        "reviewed_sessions": sum(sid in latest for sid in sessions),
        "passed_sessions": len(passed), "failed_sessions": sorted(failed),
        "unreviewed_sessions": sorted(unreviewed), "stale_sessions": sorted(stale),
        "missing_sessions": sorted(missing),
        "average_score": round(sum(scores) / len(scores), 2) if scores else None,
        "all_passed": bool(sessions) and len(passed) == len(sessions),
    }


def export(dataset: Path, output_dir: Path | None = None, dialogue_ids: list[str] | None = None,
           dry_run: bool = False, overwrite: bool = False, products: Path = DEFAULT_PRODUCTS,
           llm: Any | None = None, retry_failed: bool = False, min_score: int = 4,
           tag: str = "", max_dialogues: int | None = None) -> GroundTruthDocument | None:
    if retry_failed and overwrite:
        raise ValueError("--retry-failed cannot be combined with --overwrite")
    if not 1 <= min_score <= 5:
        raise ValueError("min_score must be between 1 and 5")
    if max_dialogues is not None and max_dialogues < 1:
        raise ValueError("max_dialogues must be positive")
    dataset = Path(dataset)
    catalog_snapshot = active_catalog()
    check_output_profile(dataset, catalog_snapshot)
    output_dir = Path(output_dir) if output_dir else dataset / "asr"
    check_output_profile(output_dir, catalog_snapshot)
    destination = output_dir / "ground_truth.json"
    sessions, scenario_keys = {}, {}
    for conversation in read_conversations(dataset):
        for session in conversation.sessions:
            sessions[session.session_id] = session
            scenario_keys[session.session_id] = (conversation.customer_id, conversation.journey_id)
    requested = set(dialogue_ids or [])
    unknown = requested - sessions.keys()
    if unknown:
        raise ValueError(f"Unknown dialogue IDs: {', '.join(sorted(unknown))}")
    non_hotline = {sid for sid in requested if sessions[sid].channel != "hotline"}
    if non_hotline:
        raise ValueError(f"Selected dialogues are not hotline: {', '.join(sorted(non_hotline))}")
    sessions = {sid: session for sid, session in sessions.items() if session.channel == "hotline"}
    if not sessions:
        raise ValueError("No hotline dialogues selected")
    if max_dialogues is not None:
        if len(sessions) < max_dialogues:
            raise ValueError(f"Requested {max_dialogues} dialogues but only {len(sessions)} hotline sessions exist")
        # Bound the dataset before resume/retry, not the number of pending calls.
        sessions = dict(list(sessions.items())[:max_dialogues])
        outside = requested - sessions.keys()
        if outside:
            raise ValueError(f"Dialogue IDs outside --max-dialogues selection: {', '.join(sorted(outside))}")
    exported = {}
    if destination.exists():
        previous = GroundTruthDocument.model_validate_json(destination.read_text(encoding="utf-8"))
        exported = {dialogue.id: dialogue for dialogue in previous.dialogues}
        if max_dialogues is not None and exported.keys() - sessions.keys():
            raise ValueError("Existing ground truth exceeds the selected set; remove old ASR artifacts before changing the limit")
    latest = {}
    review_path = output_dir / REVIEW_LOG
    if review_path.exists():
        with review_path.open(encoding="utf-8") as stream:
            for line in stream:
                record = json.loads(line)
                latest[record["session_id"]] = record
    agent_gender, agent_region = get_agent_voice_metadata()
    fingerprints = {
        sid: sha256(json.dumps({
            "session": session.model_dump(), "scenario": scenario_keys[sid],
            "agent_voice": [agent_gender, agent_region],
            **(catalog_snapshot.metadata() if catalog_snapshot.mode == "extended" else {}),
        }, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        for sid, session in sessions.items()
    }
    selected = []
    for sid, session in sessions.items():
        if requested and sid not in requested:
            continue
        review = latest.get(sid)
        if retry_failed:
            needs_work = review is not None and not _passed(review, min_score)
        else:
            needs_work = (overwrite or sid not in exported or review is None
                          or review.get("source_hash") != fingerprints[sid]
                          or not _passed(review, min_score))
        if needs_work:
            selected.append(session)
    print(f"Selected {len(selected)} hotline dialogue(s): {', '.join(s.session_id for s in selected)}; output {destination}")
    if dry_run:
        return None
    if not selected:
        print("No matching work; existing ground truth and reviews unchanged.")
        return _document(exported, sessions)
    if catalog_snapshot.mode == "extended" and Path(products) == DEFAULT_PRODUCTS:
        catalog = [{k: p[k] for k in ("sku", "name")} for p in catalog_snapshot.products()]
    else:
        catalog = _products(Path(products))
    record_output_profile(output_dir, catalog_snapshot)
    allowed_skus = {p["sku"] for p in catalog}
    foreign_spellings = _foreign_spellings()
    client = llm or JsonLLM(get_llm_config("JUDGE"))
    failures = []
    try:
        for session in selected:
            sid = session.session_id
            original = [{"idx": t.idx, "speaker": t.speaker, "text": t.text} for t in session.turns]
            record = {
                "session_id": sid, "customer_id": scenario_keys[sid][0],
                "journey_id": scenario_keys[sid][1], "source_hash": fingerprints[sid],
                "min_score": min_score, "tag": tag,
                "mode": "retry_failed" if retry_failed else "overwrite" if overwrite else "generated",
                "judge_model": getattr(getattr(client, "config", None), "model", None),
                "rubric_version": rubric.RUBRIC_VERSION,
                "score": None, "faithful": None, "summary": "", "issues": [],
                "passed": False,
            }
            stage, turns = "conversion", None
            try:
                converted = client.complete_json(rubric.CONVERT_PROMPT, {
                    "call_date": session.call_date, "turns": original, "products": catalog}, _TurnResponse)
                turns = converted.turns
                stage = "validation"
                if [(t.idx, t.speaker) for t in turns] != [(t["idx"], t["speaker"]) for t in original]:
                    raise ValueError("returned turns are misaligned")
                for turn in turns:
                    retained = foreign_spellings.search(turn.text)
                    if retained:
                        raise ValueError(f"turn {turn.idx} retains unspoken foreign spelling {retained.group()!r}")
                    skus = turn.entities.get("sku", [])
                    for sku in skus if isinstance(skus, list) else [skus]:
                        if sku not in allowed_skus:
                            raise ValueError(f"turn {turn.idx}: unknown SKU label {sku!r}")
                stage = "review"
                fidelity = client.complete_json(rubric.REVIEW_PROMPT, {
                    "original": original, "rewritten": [t.model_dump() for t in turns],
                    "products": catalog, "call_date": session.call_date}, _Fidelity)
                record.update(fidelity.model_dump())
                record["passed"] = _passed(record, min_score)
                if not record["passed"]:
                    raise ValueError(f"ground truth review rejected: score={fidelity.score}, issues={fidelity.issues}")
                aggregate, multi = aggregate_entities(turns)
                dialogue = GroundTruthDialogue(
                    id=sid, customer_region=session.customer_region,
                    customer_gender=session.customer_gender, agent_gender=agent_gender, agent_region=agent_region,
                    scenario_ref=f"{'/'.join(scenario_keys[sid])} call_{session.session_index}", noisy=False,
                    note="Synthetic source conversation.", turns=turns, full_text=" ".join(t.text for t in turns),
                    entities=aggregate, entities_multi=multi, n_turns=len(turns))
            except (ValueError, RuntimeError) as error:
                failures.append(sid)
                record.update(passed=False, stage=stage, error=str(error))
                if not record["summary"]:
                    record["summary"] = f"Không tạo được ground truth ở bước {stage}."
                if record["faithful"] is None and not record["issues"]:
                    record["issues"] = [str(error)]
                if turns is not None:
                    record["candidate_turns"] = [t.model_dump() for t in turns]
                print(f"Failed {sid} [{stage}]: {error}")
            else:
                exported[sid] = dialogue
                _atomic_json(destination, _document(exported, sessions).model_dump(mode="json", exclude_none=True))
                record["stage"] = "review"
                print(f"Converted {sid}; judge {record['score']}/5; saved")
            record["reviewed_at"] = datetime.now(timezone.utc).isoformat()
            _append_review(review_path, record)
            latest[sid] = record
            _atomic_json(output_dir / REVIEW_SUMMARY,
                         _summary(sessions, exported, latest, fingerprints, min_score))
        if failures:
            raise ExportFailed(f"Ground truth failed for {len(failures)} dialogue(s): {', '.join(failures)}. "
                               f"See {output_dir / REVIEW_SUMMARY}; use --retry-failed.")
        print(f"Wrote {destination}; reviews: {review_path}")
        return _document(exported, sessions)
    finally:
        if hasattr(client, "close"):
            client.close()
