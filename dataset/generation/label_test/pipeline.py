"""Immutable source -> constrained labels/field repairs -> validation -> independent review."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile

from llm import JsonLLM, get_llm_config, get_label_retry_config
from schemas import ScenarioConversation
from seed_data import INPUT_DIR, SeedData
from catalog_metadata import check_output_profile, record_output_profile
from .context import build_context, digest, resolve_oracle_requests, prompt_context
from .contracts import load_contracts
from .models import LabelProposal, OracleRequest, Review, SuccessCondition, proposal_schema
from .rubric import LABEL_PROMPT, REPAIR_PROMPT, REVIEW_PROMPT, RUBRIC_VERSION
from .validation import assemble, validate_candidate

REVIEW_LOG = "judge_reviews.jsonl"
REVIEW_SUMMARY = "judge_summary.json"


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _write(path, value):
    _atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def _append(path, value):
    previous = path.read_text(encoding="utf-8") if path.exists() else ""
    _atomic_text(path, previous + json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")


def _repair_targets(feedback, calls):
    # JSON pointers and dotted validator paths both identify a semantic container.
    text = "\n".join(feedback.get("validation_errors", []) + feedback.get("issues", []))
    targets = set(re.findall(r"/calls/(call_\d+)/([a-z_]+)", text))
    targets.update(re.findall(r"\b(call_\d+)\.([a-z_]+)", text))
    targets = {(call, "success_if" if field in SuccessCondition.model_fields else field)
               for call, field in targets}
    for issue in feedback.get("validation_errors", []) + feedback.get("issues", []):
        if any(field in issue for field in SuccessCondition.model_fields):
            targets.update((call, "success_if") for call in re.findall(r"\b(call_\d+):", issue))
    fields = set(type(next(iter(calls.values()))).model_fields) if calls else set()
    targets = {(call, field) for call, field in targets if call in calls and field in fields}
    return targets or {(call, field) for call in calls for field in fields}


def _apply_patch(proposal, patch, targets):
    data = proposal.model_dump(exclude_none=True)
    changed = set()
    for name, labels in patch.calls.items():
        if name not in data["calls"]:
            raise ValueError(f"Patch names unknown call {name}")
        for field, value in labels.model_dump(exclude_unset=True).items():
            if (name, field) not in targets:
                raise ValueError(f"/calls/{name}/{field}: repair cannot modify an unreported field")
            changed.add((name, field))
            if field == "success_if" and value is not None:
                # A changed tool predicate must not erase an existing safety predicate.
                previous = data["calls"][name].get(field, {})
                data["calls"][name][field] = {k: v for k, v in {**previous, **value}.items() if v is not None}
            elif value is None:
                data["calls"][name].pop(field, None)
            else:
                data["calls"][name][field] = value
    for evidence in patch.evidence:
        parts = evidence.path.split("/")
        if len(parts) < 4 or parts[1] != "calls" or (parts[2], parts[3]) not in targets:
            raise ValueError(f"{evidence.path}: repair evidence must target a reported field")
        changed.add((parts[2], parts[3]))
    # Replace citations only for fields that include replacement evidence. A label-only
    # patch can retain existing valid citations; clearing a field removes stale citations.
    replacement = {tuple(e.path.split("/")[2:4]) for e in patch.evidence}
    retained = []
    for evidence in data["evidence"]:
        parts = evidence["path"].split("/")
        field = tuple(parts[2:4])
        if field in replacement:
            continue
        if field in changed and not data["calls"].get(parts[2], {}).get(parts[3]):
            continue
        retained.append(evidence)
    data["evidence"] = retained
    data["evidence"].extend(e.model_dump() for e in patch.evidence)
    if "proposed_keys" in patch.model_fields_set:
        data["proposed_keys"] = [key.model_dump() for key in patch.proposed_keys]
    data["oracle_requests"] = []
    return LabelProposal.model_validate(data)


def _feedback(record):
    result = {key: record.get(key) for key in ("candidate", "issues", "validation_errors", "score", "error")}
    result["proposal"] = {key: value for key, value in (record.get("proposal") or {}).items() if key != "calls"}
    result["issues"] = result["issues"] or []
    result["validation_errors"] = result["validation_errors"] or []
    return result


def _passed(record, min_score):
    return (record.get("passed") is True and isinstance(record.get("score"), int)
            and record["score"] >= min_score and not record.get("issues")
            and not record.get("validation_errors"))


def read_sources(references: Path, split=None):
    known = {"testset.json": "public", "private_test.json": "private"}
    inferred = known.get(references.name)
    if split is not None and inferred is not None and split != inferred:
        raise ValueError(f"{references.name} belongs to {inferred}, not {split}")
    split = split or inferred
    if split not in {"public", "private"}:
        raise ValueError("Custom reference filename requires --split public|private")
    manifest = _read(references)
    source = (references.parent / manifest["conversation_source"]).resolve()
    refs = manifest["scenarios"]
    if not isinstance(refs, list) or not refs:
        raise ValueError("Manifest must contain a nonempty scenarios reference list")
    keys = []
    for ref in refs:
        key = (ref["customer_id"], ref["journey_id"])
        if any(not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", v) for v in key):
            raise ValueError("Manifest customer/journey IDs must be filename-safe strings")
        if ref.get("level") not in ("M1", "M2"):
            raise ValueError(f"{key[0]}/{key[1]}: explicit BTC level M1 or M2 is required")
        keys.append(key)
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate manifest customer/journey reference")
    rows, scenarios, session_ids = [], set(), set()
    with source.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            row = ScenarioConversation.model_validate(json.loads(line)).model_dump()
            key = row["customer_id"], row["journey_id"]
            if key in scenarios:
                raise ValueError(f"{source}:{number}: duplicate scenario identity")
            scenarios.add(key)
            for session in row["sessions"]:
                if session["session_id"] in session_ids:
                    raise ValueError(f"{source}:{number}: duplicate session ID")
                session_ids.add(session["session_id"])
            rows.append(row)
    missing = set(keys) - scenarios
    if missing:
        raise ValueError(f"Manifest references absent from conversations: {sorted(missing)}")
    return split, refs, rows


def _state(context, record, directory, min_score):
    path = directory / (context["scenario_id"] + ".json")
    if record is None:
        return "unreviewed"
    if record.get("source_hash") != context["source_hash"]:
        return "stale"
    if not _passed(record, min_score):
        return "failed"
    if not path.exists():
        return "missing"
    try:
        if digest(_read(path)) != record.get("artifact_hash"):
            return "stale"
    except (ValueError, OSError):
        return "stale"
    return "passed"


def _summary(contexts, latest, directory, min_score, references, split):
    states = {sid: _state(ctx, latest.get(sid), directory, min_score) for sid, ctx in contexts.items()}
    scores = [r["score"] for sid, r in latest.items() if sid in contexts
              and r.get("source_hash") == contexts[sid]["source_hash"] and isinstance(r.get("score"), int)]
    return {
        "rubric_version": RUBRIC_VERSION, "references": str(references), "split": split,
        "min_score": min_score, "total_scenarios": len(contexts),
        "reviewed_scenarios": sum(sid in latest for sid in contexts),
        "passed_scenarios": sum(s == "passed" for s in states.values()),
        **{state + "_scenarios": sorted(sid for sid, s in states.items() if s == state)
           for state in ("failed", "unreviewed", "stale", "missing")},
        "average_score": round(sum(scores) / len(scores), 2) if scores else None,
        "all_passed": bool(states) and all(s == "passed" for s in states.values()),
    }


def run(references: Path, output_dir: Path | None = None, split=None, input_dir: Path = INPUT_DIR,
        scenario_ids=(), sample=None, dry_run=False, overwrite=False, retry_failed=False,
        min_score=4, tag="", labeler=None, reviewer=None, retry_model=None,
        retry_reasoning_effort=None, max_repairs=2) -> int:
    if overwrite and retry_failed:
        raise ValueError("--retry-failed cannot be combined with --overwrite")
    if not 1 <= min_score <= 5 or (sample is not None and sample < 1):
        raise ValueError("min_score must be 1..5 and sample must be positive")
    if max_repairs < 0:
        raise ValueError("max_repairs must be nonnegative")
    references = Path(references).resolve()
    contracts, seed = load_contracts(), SeedData.load(Path(input_dir))
    check_output_profile(references.parent, seed.catalog)
    split, refs, rows = read_sources(references, split)
    directory = (Path(output_dir) if output_dir is not None else references.parent / "test_set") / split
    review_dir = directory.parent / "_reviews" / split
    legacy_review_dir = directory / "_reviews"
    if legacy_review_dir.exists() and review_dir.exists():
        raise ValueError(f"Review history exists in both {legacy_review_dir} and {review_dir}")
    existing_reviews = legacy_review_dir if legacy_review_dir.exists() else review_dir
    check_output_profile(directory, seed.catalog, metadata_dir=existing_reviews)
    log_path = existing_reviews / REVIEW_LOG
    latest, requests_by_scenario = {}, {}
    if log_path.exists():
        for line in log_path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            latest[record["scenario_id"]] = record
            for request in record.get("oracle_requests", []):
                key = digest({"call": request["call"], "lines": request["lines"]})
                requests_by_scenario.setdefault(record["scenario_id"], {})[key] = request
    contexts = {}
    for ref in refs:
        sid = f"LBL-{ref['customer_id']}-{ref['journey_id']}"
        try:
            contexts[sid] = build_context(ref, rows, seed, contracts)
        except Exception as error:
            contexts[sid] = {"scenario_id": sid, **ref, "context_error": str(error),
                             "source_hash": digest({"reference": ref, "rows": rows, "contracts": contracts, "error": str(error)})}
    unknown = set(scenario_ids) - contexts.keys()
    if unknown:
        raise ValueError(f"Unknown scenario IDs in manifest: {sorted(unknown)}")
    orphans = {p.stem for p in directory.glob("LBL-*.json")} - contexts.keys()
    if orphans:
        raise ValueError(f"Output contains scenarios outside this manifest; use another output root: {sorted(orphans)}")
    selected = []
    for sid, ctx in contexts.items():
        if scenario_ids and sid not in scenario_ids:
            continue
        record = latest.get(sid)
        if retry_failed:
            needs_work = record is not None and not _passed(record, min_score)
        else:
            needs_work = overwrite or _state(ctx, record, directory, min_score) != "passed"
        if needs_work:
            selected.append(sid)
    if sample is not None:
        selected = selected[:sample]
    print(f"{split}: selected {len(selected)}/{len(contexts)} scenario(s); output {directory}")
    for sid in selected:
        print(sid + (f" [context blocked: {contexts[sid]['context_error']}]" if "context_error" in contexts[sid] else ""))
    if dry_run:
        return 0
    if existing_reviews == legacy_review_dir:
        review_dir.parent.mkdir(parents=True, exist_ok=True)
        legacy_review_dir.rename(review_dir)
        log_path = review_dir / REVIEW_LOG
    if not selected:
        return 0
    record_output_profile(directory, seed.catalog, metadata_dir=review_dir)
    owned = []
    full_schema = proposal_schema(contracts)
    patch_schema = proposal_schema(contracts, patch=True)
    repairer = labeler
    failures = []
    try:
        for sid in selected:
            ctx = contexts[sid]
            record = {"scenario_id": sid, "customer_id": ctx["customer_id"], "journey_id": ctx["journey_id"],
                      "source_hash": ctx["source_hash"], "rubric_version": RUBRIC_VERSION,
                      "split": split, "tag": tag, "min_score": min_score,
                      "mode": "retry_failed" if retry_failed else "overwrite" if overwrite else "generated",
                      "score": None, "summary": "", "issues": [], "validation_errors": [], "passed": False}
            proposal, candidate, stage = None, None, "context"
            try:
                if "context_error" in ctx:
                    raise ValueError(ctx["context_error"])
                if labeler is None:
                    config = (get_label_retry_config(retry_model, retry_reasoning_effort)
                              if retry_failed else get_llm_config("JUDGE"))
                    labeler = JsonLLM(config)
                    owned.append(labeler)
                if retry_failed:
                    repairer = labeler
                if reviewer is None:
                    config = (get_label_retry_config(retry_model, retry_reasoning_effort)
                              if retry_failed else get_llm_config("JUDGE"))
                    reviewer = JsonLLM(config)
                    owned.append(reviewer)
                record["label_model"] = getattr(getattr(labeler, "config", None), "model", None)
                record["judge_model"] = getattr(getattr(reviewer, "config", None), "model", None)
                record["reasoning_effort"] = getattr(getattr(labeler, "config", None), "reasoning_effort", None)
                old = latest.get(sid)
                feedback = _feedback(old) if old else None
                record["feedback_from_reviewed_at"] = old.get("reviewed_at") if old else None
                record["oracle_requests"] = list(requests_by_scenario.get(sid, {}).values())
                if record["oracle_requests"]:
                    resolve_oracle_requests(ctx, [OracleRequest.model_validate(r) for r in record["oracle_requests"]],
                                            catalog=seed.catalog)
                if retry_failed and old and old.get("proposal") and old.get("candidate"):
                    previous = {**old["proposal"], "oracle_requests": []}
                    proposal = LabelProposal.model_validate(previous)
                    feedback["validation_errors"] = validate_candidate(ctx, proposal, assemble(ctx, proposal))
                    record["proposal"] = proposal.model_dump(exclude_none=True)
                    record["candidate"] = assemble(ctx, proposal)
                record["attempts"] = []
                for attempt in range(max_repairs + 1):
                    stage = "repair" if proposal is not None else "label"
                    if proposal is not None:
                        if repairer is None:
                            repairer = JsonLLM(get_label_retry_config(retry_model, retry_reasoning_effort))
                            owned.append(repairer)
                        targets = _repair_targets(feedback, proposal.calls)
                        payload = {**prompt_context(ctx["payload"]), "previous_feedback": feedback,
                                   "repair_fields": [f"/calls/{call}/{field}" for call, field in sorted(targets)]}
                        response = repairer.complete_json(REPAIR_PROMPT, payload, patch_schema)
                        record["repair_model"] = getattr(getattr(repairer, "config", None), "model", None)
                        record["repair_reasoning_effort"] = getattr(
                            getattr(repairer, "config", None), "reasoning_effort", None)
                    else:
                        response = labeler.complete_json(LABEL_PROMPT, {
                            **prompt_context(ctx["payload"]), "previous_feedback": feedback}, full_schema)
                    if response.oracle_requests:
                        stage = "oracle"
                        resolve_oracle_requests(ctx, response.oracle_requests, catalog=seed.catalog)
                        requests = {digest({"call": r["call"], "lines": r["lines"]}): r
                                    for r in record["oracle_requests"]}
                        requests.update({digest({"call": r.call, "lines": [line.model_dump() for line in r.lines]}):
                                         r.model_dump() for r in response.oracle_requests})
                        record["oracle_requests"] = list(requests.values())
                        # Requests enrich the context; ask again without discarding the
                        # current proposal or regenerating unaffected labels.
                        if proposal is not None:
                            response = repairer.complete_json(REPAIR_PROMPT, {
                                **prompt_context(ctx["payload"]), "previous_feedback": feedback,
                                "repair_fields": payload["repair_fields"],
                                "resolved_oracle_requests": record["oracle_requests"]}, patch_schema)
                        else:
                            response = labeler.complete_json(LABEL_PROMPT, {
                                **prompt_context(ctx["payload"]), "previous_feedback": feedback,
                                "resolved_oracle_requests": record["oracle_requests"]}, full_schema)
                    if response.oracle_requests:
                        raise ValueError("Unresolved oracle_requests after the quote-resolution step")
                    proposal = (_apply_patch(proposal, response, targets) if proposal is not None
                                else LabelProposal.model_validate(response.model_dump()))
                    record["proposal"] = proposal.model_dump(exclude_none=True)
                    stage = "validation"
                    candidate = assemble(ctx, proposal)
                    record["candidate"] = candidate
                    record["validation_errors"] = validate_candidate(ctx, proposal, candidate)
                    record.update(score=None, issues=[], summary="")
                    if not record["validation_errors"]:
                        stage = "review"
                        review = reviewer.complete_json(REVIEW_PROMPT, {
                            "context": prompt_context(ctx["payload"]), "candidate": candidate,
                            "proposal": {key: value for key, value in record["proposal"].items() if key != "calls"},
                            "validation_errors": []}, Review)
                        record.update(review.model_dump())
                        record["passed"] = review.score >= min_score and not review.issues
                    else:
                        record["summary"] = "Nhãn chưa qua validation; chưa gửi judge."
                    record["attempts"].append({
                        "stage": stage, "score": record["score"], "issues": record["issues"],
                        "validation_errors": record["validation_errors"],
                    })
                    if record["passed"] or attempt == max_repairs:
                        break
                    feedback = _feedback(record)
            except (ValueError, RuntimeError) as error:
                record["error"] = str(error)
                if not record["issues"]:
                    record["issues"] = [str(error)]
                if not record["summary"]:
                    record["summary"] = f"Không tạo được nhãn BTC ở bước {stage}."
            record["stage"] = stage
            record["reviewed_at"] = datetime.now(timezone.utc).isoformat()
            if record["passed"]:
                _write(directory / (sid + ".json"), candidate)
                record["artifact_hash"] = digest(candidate)
                print(f"Saved {sid}; judge {record['score']}/5")
            else:
                failures.append(sid)
                print(f"Failed {sid} [{stage}]; judge {record['score']}: {record['issues'] + record['validation_errors']}")
            if proposal is not None:
                cited = {source_id for evidence in proposal.evidence for source_id in evidence.source_ids}
                _append(review_dir / "provenance.jsonl", {
                    "scenario_id": sid, "source_hash": ctx["source_hash"], "reviewed_at": record["reviewed_at"],
                    "rubric_version": RUBRIC_VERSION, "evidence": [e.model_dump() for e in proposal.evidence],
                    "sources": {key: value for key, value in ctx["payload"]["evidence_sources"].items() if key in cited},
                    "session_map": {f"call_{i}": s["session_id"] for i, s in enumerate(ctx["payload"]["source_sessions"], 1)},
                })
            _append(log_path, record)
            latest[sid] = record
            _write(review_dir / REVIEW_SUMMARY, _summary(contexts, latest, directory, min_score, references, split))
    finally:
        for client in owned:
            client.close()
    print(f"{split}: {len(selected) - len(failures)} saved, {len(failures)} failed; review {review_dir / REVIEW_SUMMARY}")
    return int(bool(failures))
