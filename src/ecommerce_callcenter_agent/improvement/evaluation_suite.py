"""Freeze the public BTC seed and runnable regression cases for a paired A/B run."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ecommerce_callcenter_agent.evaluation.scenarios import plan_for
from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement
from ecommerce_callcenter_agent.improvement.knowledge_publish import assert_no_raw_pii
from ecommerce_callcenter_agent.improvement.store import ImprovementStore, content_hash

REPO_ROOT = Path(__file__).resolve().parents[3]
PUBLIC_CASES = REPO_ROOT / "dataset/btc/test_set/public_sample"
DEVELOPMENT_CASES = REPO_ROOT / "dataset/generated/dev_scenarios"


def _write(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8")


def _replay_cases(directory: Path, ids: set[str]) -> dict[str, dict]:
    """Only replay checked-in synthetic development fixtures with an unambiguous ID."""
    if not ids:
        return {}
    by_id: dict[str, dict] = {}
    ambiguous: set[str] = set()
    root = directory.resolve()
    for file in sorted(directory.glob("*/scenarios/*.json")):
        if file.stem not in ids or not file.resolve().is_relative_to(root):
            continue
        case = json.loads(file.read_text(encoding="utf-8"))
        if case.get("scenario_id") != file.stem or not any(
                spec.get("success_if") or spec.get("must_not_ask")
                for spec in case.get("calls", {}).values()):
            continue
        if file.stem in by_id and case != by_id[file.stem]:
            ambiguous.add(file.stem)
        by_id[file.stem] = case
    return {key: case for key, case in by_id.items() if key not in ambiguous}


def _repeat_case(lesson_id: str) -> dict:
    """A synthetic follow-up with known facts, without copying manual feedback text."""
    return {
        "scenario_id": "REG-REPEAT-" + content_hash(lesson_id)[:12],
        "customer_phone": "0900000001",
        "calls": {
            "call_1": {"customer_turns": [
                "Chị muốn tư vấn máy lọc không khí cho phòng 25 mét vuông, nhà có bé nhỏ, ngân sách 5 triệu.",
                "Chị suy nghĩ thêm rồi gọi lại nhé.",
            ]},
            "call_2": {"days_later": 1, "customer_turns": [
                "Hôm qua chị hỏi máy lọc không khí cho phòng ngủ. Em tư vấn tiếp giúp chị nhé.",
            ], "must_not_ask": ["room_area_m2", "budget_vnd", "has_children"]},
        },
    }


def freeze_suite(store: ImprovementStore, release_id: str, output: Path, *,
                 public_cases: Path = PUBLIC_CASES, development_cases: Path = DEVELOPMENT_CASES) -> dict:
    """Write one immutable snapshot that both arms and every scorer will read."""
    scenarios = output / "scenarios"
    knowledge = output / "knowledge"
    scenarios.mkdir()
    knowledge.mkdir()
    _, release = store.pinned_release(release_id)
    cases: dict[str, dict] = {}
    for file in sorted(public_cases.glob("*.json")):
        if file.name.startswith("_"):
            continue
        case = json.loads(file.read_text(encoding="utf-8"))
        cases[case["scenario_id"]] = case
    if not cases:
        raise ValueError("The public BTC seed has no cases")
    seed_count = len(cases)
    policy_date = datetime.now(timezone(timedelta(hours=7))).date().isoformat()
    tracked: dict[str, dict] = {}
    missing: list[str] = []
    skill_replays = []
    for skill in (release or {}).get("skills", []):
        lesson = store.lesson(skill["lesson_id"])
        ids: set[str] = set()
        for evidence in lesson["evidence"]:
            if evidence["source_kind"] != "operator_feedback":
                continue
            try:
                event = store.one_operator_feedback(evidence["source_id"])
            except KeyError:
                continue
            if event["reporter_id"] != "llm_judge":
                continue
            provenance = event.get("payload", {}).get("judge_provenance") or {}
            scenario_id = provenance.get("scenario_id")
            if isinstance(scenario_id, str):
                ids.add(scenario_id)
        skill_replays.append((skill, lesson, ids))
    exemplar_replays = [
        (item, {ref["scenario_id"] for ref in item["source_refs"]})
        for item in (release or {}).get("exemplars", [])
    ]
    replay_ids = set().union(*(r[-1] for r in skill_replays + exemplar_replays))
    replays = _replay_cases(development_cases, replay_ids)

    def include_replays(ids: set[str], label: str) -> bool:
        added = False
        for sid in sorted(ids & replays.keys()):
            case = replays[sid]
            if sid in cases and cases[sid] != case:
                continue
            cases[sid] = case
            detail = tracked.setdefault(sid, {"kind": "replay", "labels": []})
            if label not in detail["labels"]:
                detail["labels"].append(label)
            added = True
        return added

    for skill, lesson, ids in skill_replays:
        if include_replays(ids, skill["name"]):
            continue
        if lesson["trigger_kind"] == "repeat_question":
            case = _repeat_case(lesson["id"])
            sid = case["scenario_id"]
            cases[sid] = case
            tracked[sid] = {"kind": "replay", "labels": [skill["name"]]}
        else:
            missing.append(skill["name"])
    for example, ids in exemplar_replays:
        if not include_replays(ids, example["situation"]):
            missing.append(example["situation"])

    offset = 0
    while gaps := store.gaps(status="resolved", limit=200, offset=offset):
        offset += len(gaps)
        for gap in gaps:
            case = gap.get("regression_case") or {}
            question = mask_for_improvement(case.get("question")) or ""
            if not question.strip() or not (case.get("expect") or {}).get("policy_source_refs"):
                continue
            try:
                assert_no_raw_pii(question, field_name="regression question")
            except ValueError:
                continue
            sid = "REG-KNOWLEDGE-" + content_hash(gap["id"])[:12]
            cases[sid] = {"scenario_id": sid, "customer_phone": "0900000001", "calls": {
                "call_1": {"call_date": policy_date, "customer_turns": [question]},
            }}
            tracked[sid] = {"kind": "knowledge", "labels": [question]}
            _write(knowledge / f"{sid}.json", {**case, "question": question, "scenario_id": sid,
                                               "call": "call_1", "turn": 1})
    for sid, case in sorted(cases.items()):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid) or not plan_for(case).calls:
            raise ValueError("Invalid scenario in evaluation suite")
        _write(scenarios / f"{sid}.json", case)
    suite = {"btc_cases": seed_count, "regression_cases": len(tracked),
             "total": len(cases), "targeted": tracked, "uncovered_items": missing}
    _write(output / "suite.json", suite)
    return suite


def score_suite(output: Path, suite: dict, trace_path: Path) -> dict[str, dict[str, Any]]:
    """Apply the same targeted checks to each arm, alongside the aggregate scores."""
    from evals.reference_eval import check_call, created_order_ids, load_trace, repeat_question_rate
    from ecommerce_callcenter_agent.improvement.knowledge_publish import run_answer_regression

    trace = load_trace(trace_path)
    results = {}
    if any(case["kind"] == "knowledge" for case in suite["targeted"].values()):
        report = run_answer_regression(output / "knowledge", trace_path=trace_path)
        results.update({item["matched_turn"]["scenario_id"]: {
            "passed": item["passed"], "reasons": item["failures"],
        } for item in report["cases"] if item["matched_turn"] and item["matched_turn"].get("scenario_id")})
    for sid, detail in suite["targeted"].items():
        if detail["kind"] == "knowledge":
            results.setdefault(sid, {"passed": False, "reasons": ["no_matching_trace_turn"]})
            continue
        scenario = json.loads((output / "scenarios" / f"{sid}.json").read_text(encoding="utf-8"))
        reasons = []
        earlier = []
        for call, spec in sorted(scenario["calls"].items()):
            rows = trace.get((sid, call), [])
            if not rows:
                reasons.append("no_matching_trace_turn")
            passed, failures = check_call(spec, rows, created_order_ids(earlier))
            if passed is False:
                reasons.extend(failures)
            earlier.extend(rows)
        if repeat_question_rate({sid: scenario}, trace)["redundant"]:
            reasons.append("repeated_question")
        results[sid] = {"passed": not reasons, "reasons": reasons}
    return results
