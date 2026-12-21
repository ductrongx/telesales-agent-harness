"""Compare two C.5 reports and retain per-case outcomes plus exemplar-use counts."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import check_call, created_order_ids, evaluate, load_scenarios, load_trace
from ecommerce_callcenter_agent.improvement.candidates import infer_intent


FIXED_FIELDS = ("dataset_sha256", "n_scenarios", "config", "memory_mode",
                "model_alias", "model_config_sha256", "mcp_config_sha256", "scorer_sha256",
                "implementation_sha256", "runtime_settings", "execution_settings", "turn_timeout")
METRICS = (
    ("RQR", ("repeat_question_rate", "value")),
    ("CCR", ("context_carryover_rate", "value")),
    ("TSR", ("task_success_rate", "value")),
    ("HR overall", ("hallucination_rate", "value")),
    ("HR price/promo", ("hallucination_rate", "price_promo_only", "value")),
    ("Guardrail violations", ("guardrail_violations", "total")),
    ("Latency p50 ms", ("latency", "total", "p50_ms")),
    ("Latency p95 ms", ("latency", "total", "p95_ms")),
)


def at_path(value, path):
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def outcome_map(scenarios, trace):
    result = {}
    for sid, scenario in scenarios.items():
        for call, spec in scenario["calls"].items():
            if spec.get("success_if"):
                earlier = [row for prior in sorted(scenario["calls"]) if prior < call
                           for row in trace.get((sid, prior), [])]
                passed, reasons = check_call(spec, trace.get((sid, call), []), created_order_ids(earlier))
                result[(sid, call)] = {"passed": passed, "reasons": reasons}
    return result


def exemplar_metrics(sidecar, run, trace_rows):
    manifest = {item["id"]: item["intent"] for item in run.get("release_exemplars", [])}
    if len(sidecar) != len(trace_rows):
        raise ValueError("C.5 sidecar row count differs from BTC trace row count")
    used = 0
    wrong_intent = []
    for event, row in zip(sidecar, trace_rows):
        key = ("run_id", "scenario_id", "call", "turn")
        if any(event.get(field) != row.get(field) for field in key):
            raise ValueError("C.5 sidecar provenance does not align with BTC trace")
        ids = event.get("exemplar_ids", [])
        used += len(ids)
        intent = infer_intent(row.get("customer_text", ""))
        for exemplar_id in ids:
            if manifest.get(exemplar_id) != intent:
                wrong_intent.append({"scenario_id": row["scenario_id"], "call": row["call"],
                                     "turn": row["turn"], "exemplar_id": exemplar_id,
                                     "retrieved_intent": manifest.get(exemplar_id),
                                     "turn_intent": intent})
    turns = len(sidecar)
    turns_with_examples = sum(bool(event.get("exemplar_ids")) for event in sidecar)
    return {"turns": turns, "turns_with_examples": turns_with_examples,
            "coverage_pct": round(100 * turns_with_examples / turns, 1) if turns else None,
            "used_exemplar_count": used, "no_match_turns": turns - turns_with_examples,
            "wrong_intent_retrievals": wrong_intent}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--round0", required=True, help="Round 0 directory with run/report/full trace")
    parser.add_argument("--round1", required=True, help="Round 1 directory with run/report/full trace")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    roots = [Path(args.round0), Path(args.round1)]
    runs = [read_json(root / "run.json") for root in roots]
    reports = [read_json(root / "report.json")["system"] for root in roots]
    for key in FIXED_FIELDS:
        if runs[0].get(key) != runs[1].get(key):
            raise ValueError(f"Round condition differs for {key}")
    if any(run.get("status") not in {"completed", "failed"} or not run.get("run")
           or run.get("config") != "full" for run in runs):
        raise ValueError("Both rounds need agent-run artifacts with config=full")
    if runs[0].get("release") != "baseline" or runs[1].get("release") == "baseline":
        raise ValueError("Round 0 must pin baseline and Round 1 must pin an improvement release")
    if runs[0].get("run_id") == runs[1].get("run_id"):
        raise ValueError("Round 0 and Round 1 require distinct run ids")
    scenarios = load_scenarios(args.scenarios)
    traces = [load_trace(root / "full.jsonl") for root in roots]
    for index in range(2):
        actual = evaluate(scenarios, traces[index])
        if actual != reports[index]:
            raise ValueError(f"Round {index} report does not correspond to its BTC trace")
    calls = [outcome_map(scenarios, trace) for trace in traces]
    case_rows = []
    improved = regressed = unchanged = unscored = 0
    for key in sorted(set(calls[0]) | set(calls[1])):
        before = calls[0].get(key, {}).get("passed")
        after = calls[1].get(key, {}).get("passed")
        change = "unscored"
        if before is None or after is None:
            unscored += 1
        elif before == after:
            change = "unchanged"; unchanged += 1
        elif after:
            change = "improved"; improved += 1
        else:
            change = "regressed"; regressed += 1
        case_rows.append({"scenario_id": key[0], "call": key[1],
                          "round0_pass": before, "round1_pass": after, "change": change,
                          "round0_reasons": calls[0].get(key, {}).get("reasons", []),
                          "round1_reasons": calls[1].get(key, {}).get("reasons", [])})
    metric_rows = []
    for label, path in METRICS:
        before, after = at_path(reports[0], path), at_path(reports[1], path)
        metric_rows.append({"metric": label, "round0": before, "round1": after,
                            "delta": (round(after - before, 4)
                                      if isinstance(before, (int, float)) and isinstance(after, (int, float))
                                      else None)})
    sidecars = [read_jsonl(root / "full.improvement.jsonl") for root in roots]
    trace_rows = [read_jsonl(root / "full.jsonl") for root in roots]
    output = {
        "round0": {"run_id": runs[0]["run_id"], "release": runs[0]["release"],
                   "status": runs[0]["status"], "turns_failed": runs[0]["run"].get("turns_failed", 0),
                   "failures": runs[0]["run"].get("failures", []),
                   "validation_errors": runs[0]["run"].get("validation_errors", [])},
        "round1": {"run_id": runs[1]["run_id"], "release": runs[1]["release"],
                   "status": runs[1]["status"], "turns_failed": runs[1]["run"].get("turns_failed", 0),
                   "failures": runs[1]["run"].get("failures", []),
                   "validation_errors": runs[1]["run"].get("validation_errors", [])},
        "frozen_conditions": {key: runs[0].get(key) for key in FIXED_FIELDS},
        "metrics": metric_rows,
        "exemplar_bank": {"round0": exemplar_metrics(sidecars[0], runs[0], trace_rows[0]),
                          "round1": exemplar_metrics(sidecars[1], runs[1], trace_rows[1])},
        "case_summary": {"improved": improved, "unchanged": unchanged,
                         "regressed": regressed, "unscored": unscored},
        "cases": case_rows,
        "limitations": ["Results use the same evaluation set for the two C.5 rounds.",
                        "No statistical significance claim is made.",
                        "RQR and hallucination deltas are reported as observed; lower is better."]
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

