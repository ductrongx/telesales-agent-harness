"""Evidence-backed adapters from BTC traces and the existing reference scorer."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from ecommerce_callcenter_agent.improvement.models import FeedbackEvent
from ecommerce_callcenter_agent.improvement.corpus import validate_development_scenarios
from ecommerce_callcenter_agent.improvement.store import ImprovementStore, now_iso


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _event_id(source: str, run: str, scenario: str, call: str, signal: str) -> tuple[str, str]:
    key = "|".join((source, run, scenario, call, signal))
    return "fb_" + hashlib.sha256(key.encode()).hexdigest()[:20], key


def load_trace(path: str | Path) -> tuple[list[dict], dict[tuple[str, str], list[dict]]]:
    raw = Path(path).read_bytes()
    rows = []
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for number, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        required = ("run_id", "config", "scenario_id", "call", "turn", "tool_calls")
        if any(key not in row for key in required):
            raise ValueError(f"Trace line {number} is missing BTC evidence fields")
        rows.append(row)
        grouped[(row["scenario_id"], row["call"])].append(row)
    if not rows:
        raise ValueError("Trace contains no rows")
    return rows, grouped


def ingest_feedback(store: ImprovementStore, trace_path: str | Path,
                    scenarios_path: str | Path, report_path: str | Path,
                    *, run_id: str | None = None) -> dict:
    """Ingest business outcomes and per-call grades without changing scorer formulas."""
    trace_path, scenarios_path, report_path = map(Path, (trace_path, scenarios_path, report_path))
    if not all(path.is_file() for path in (trace_path, report_path)) or not scenarios_path.is_dir():
        raise ValueError("Trace, evaluator report, and scenario directory must exist")
    validate_development_scenarios(scenarios_path)
    from ecommerce_callcenter_agent.evaluation.validation import validate_evaluation
    trace_errors = validate_evaluation(scenarios_path, trace_path, config="full")
    if trace_errors:
        raise ValueError("BTC trace validation failed: " + "; ".join(trace_errors[:5]))
    _, calls = load_trace(trace_path)
    trace_run_ids = {row["run_id"] for rows in calls.values() for row in rows}
    if run_id is not None and trace_run_ids != {run_id}:
        raise ValueError("Requested run id does not exactly match the trace")
    scenarios = {}
    for file in sorted(scenarios_path.glob("*.json")):
        if not file.name.startswith("_"):
            scenario = json.loads(file.read_text(encoding="utf-8"))
            scenarios[scenario["scenario_id"]] = scenario
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    if not report.get("system") or not isinstance(report.get("n_scenarios"), int):
        raise ValueError("Evaluator report is missing the reference evaluator output")
    if report["n_scenarios"] != len(scenarios):
        raise ValueError("Evaluator report scenario count does not match the supplied scenario set")
    # The reference scorer's per-call predicate is the evaluator adapter. It is reused as-is.
    from evals.reference_eval import (
        check_call, evaluate, load_scenarios as load_scored_scenarios,
        load_trace as load_scored_trace,
    )
    scored_system = evaluate(load_scored_scenarios(str(scenarios_path)),
                             load_scored_trace(str(trace_path)))
    if report["system"] != scored_system:
        raise ValueError("Evaluator report does not match the supplied trace and scenario set")

    inserted = {"call_outcome": 0, "auto_eval": 0, "duplicates": 0}
    report_hash = _digest(report_bytes)
    report_ref = str(report_path.resolve())
    for (scenario_id, call), rows in sorted(calls.items()):
        rows.sort(key=lambda row: row["turn"])
        run_ids = {row["run_id"] for row in rows}
        configs = {row["config"] for row in rows}
        if len(run_ids) != 1 or len(configs) != 1:
            raise ValueError(f"Inconsistent trace provenance for {scenario_id}/{call}")
        run_id = next(iter(run_ids))
        orders = [
            (row, tc) for row in rows for tc in row.get("tool_calls", [])
            if tc.get("name") == "order.create"
        ]
        callbacks = [
            (row, tc) for row in rows for tc in row.get("tool_calls", [])
            if tc.get("name") == "schedule.callback"
        ]
        outcomes = []
        for row, tool in orders:
            result = tool.get("result")
            if isinstance(result, dict) and result.get("error"):
                value = "failed"
            elif (isinstance(result, dict) and isinstance(result.get("order_id"), str)
                  and result["order_id"].strip()):
                value = "confirmed"
            else:
                value = "unknown"
            # Only store the outcome; never persist raw arguments or business results.
            outcomes.append((row, "order_placed", value))
        for row, tool in callbacks:
            result = tool.get("result")
            if isinstance(result, dict) and result.get("error"):
                value = "failed"
            elif (isinstance(result, dict) and isinstance(result.get("callback_id"), str)
                  and result["callback_id"].strip()):
                value = "confirmed"
            else:
                value = "unknown"
            outcomes.append((row, "callback_scheduled", value))
        for row, signal, value in outcomes:
            event_id, dedupe = _event_id("call_outcome", run_id, scenario_id, call,
                                         f"{signal}:{value}:{row['turn']}")
            event = FeedbackEvent(
                id=event_id, source_type="call_outcome", run_id=run_id,
                scenario_id=scenario_id, call=call, turn=row["turn"],
                signal_name=signal, signal_value=value,
                evidence_ref=f"{trace_path.resolve()}#{scenario_id}/{call}/turn/{row['turn']}",
                evidence_hash=_digest(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()),
                payload={"tool": "order.create" if signal == "order_placed" else "schedule.callback",
                         "config": next(iter(configs))},
                dedupe_key=dedupe, created_at=now_iso())
            added = store.ingest_feedback(event)
            inserted["call_outcome"] += int(added)
            inserted["duplicates"] += int(not added)
        scenario = scenarios.get(scenario_id)
        spec = (scenario or {}).get("calls", {}).get(call)
        if spec is None or not spec.get("success_if"):
            continue
        passed, reasons = check_call(spec, rows)
        if passed is None:
            continue
        event_id, dedupe = _event_id("auto_eval", run_id, scenario_id, call,
                                     f"task_success:{bool(passed)}")
        event = FeedbackEvent(
            id=event_id, source_type="auto_eval", run_id=run_id,
            scenario_id=scenario_id, call=call, turn=None,
            signal_name="task_success", signal_value="pass" if passed else "fail",
            evidence_ref=(f"{trace_path.resolve()}#{scenario_id}/{call}/all-turns"
                          f";report={report_ref}"),
            evidence_hash=report_hash,
            payload={"reasons": [re.sub(r"\s+", " ", str(reason))[:180] for reason in reasons],
                     "config": next(iter(configs)),
                     "scorer": "evals.reference_eval.check_call"},
            dedupe_key=dedupe, created_at=now_iso())
        added = store.ingest_feedback(event)
        inserted["auto_eval"] += int(added)
        inserted["duplicates"] += int(not added)
    return {**inserted, "run_ids": sorted(trace_run_ids),
            "scenario_calls": len(calls), "feedback_total": inserted["call_outcome"] + inserted["auto_eval"]}

