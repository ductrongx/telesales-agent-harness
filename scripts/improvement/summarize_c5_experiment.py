"""Report a completed frozen C5 comparison with cohorts and paired uncertainty."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.reference_eval import evaluate, load_scenarios, load_trace
from scripts.improvement.compare_c5_runs import main as compare


def operation_counts(trace, directory):
    rows = [row for group in trace.values() for row in group]
    creates = [(row["scenario_id"], call) for row in rows for call in row.get("tool_calls", [])
               if call.get("name") == "order.create"]
    successful = {(sid, call["result"]["order_id"]) for sid, call in creates
                  if isinstance(call.get("result"), dict) and call["result"].get("order_id")
                  and not call["result"].get("error")}
    refused = Counter()
    for path in directory.glob("shard-*/full.rejections.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            for attempt in json.loads(line).get("rejected_calls", []):
                if attempt.get("tool_name") in {"order.create", "order_create"}:
                    refused[str(attempt.get("reason_code") or "unknown")] += 1
    sidecar = [json.loads(line) for line in (directory / "full.improvement.jsonl").read_text(
        encoding="utf-8").splitlines() if line.strip()]
    return {"order_create_tool_calls": len(creates),
            "trace_rows": len(rows),
            "customer_input_rows": sum(bool(row.get("customer_text", "").strip()) for row in rows),
            "created_orders_scoped_by_scenario": len(successful),
            "order_guard_refusals_by_code": dict(refused),
            "distinct_exemplar_ids_used": sorted({ex for event in sidecar for ex in event.get("exemplar_ids", [])}),
            "note": "Order IDs repeat after scenario reset; unique orders are scoped by scenario, not globally."}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def paired_cluster_interval(cases, *, samples=5000, seed=20261116):
    """Resample scenarios together, retaining their correlated scored calls."""
    groups = defaultdict(list)
    for case in cases:
        if type(case["round0_pass"]) is bool and type(case["round1_pass"]) is bool:
            groups[case["scenario_id"]].append((int(case["round0_pass"]), int(case["round1_pass"])))
    if not groups:
        return None
    # Official TSR requires every scored call of a scenario to pass. Resampling
    # individual call successes would estimate a different, inflated metric.
    clusters = [(int(all(a for a, _ in calls)), int(all(b for _, b in calls)))
                for calls in groups.values()]
    rng = random.Random(seed)
    deltas = []
    for _ in range(samples):
        selected = [rng.choice(clusters) for _ in clusters]
        deltas.append(100 * sum(b - a for a, b in selected) / len(selected))
    deltas.sort()
    return {"method": "paired scenario-cluster bootstrap", "samples": samples, "seed": seed,
            "clusters": len(clusters), "scored_scenarios": len(clusters),
            "scored_calls": sum(map(len, groups.values())),
            "round0_passed": sum(a for a, _ in clusters), "round1_passed": sum(b for _, b in clusters),
            "tsr_delta_95pct_interval_points": [round(deltas[int(samples * q)], 2) for q in (.025, .975)],
            "limitation": "Conditional on one fixed-suite run pair; does not measure repeat-run model variance"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root
    comparison = root / "comparison.json"
    compare(["--scenarios", str(root / "test_set/scenarios"), "--round0", str(root / "round0"),
             "--round1", str(root / "round1"), "--out", str(comparison)])
    summary = read(comparison)
    suite = read(root / "suite.json")
    scenarios = load_scenarios(str(root / "test_set/scenarios"))
    traces = [load_trace(str(root / name / "full.jsonl")) for name in ("round0", "round1")]
    summary["paired_uncertainty"] = paired_cluster_interval(summary["cases"])
    grouped_cases = defaultdict(list)
    for case in summary["cases"]:
        if type(case["round0_pass"]) is bool and type(case["round1_pass"]) is bool:
            grouped_cases[case["scenario_id"]].append(case)
    summary["scenario_outcomes"] = []
    for sid, cases in sorted(grouped_cases.items()):
        before = all(case["round0_pass"] for case in cases)
        after = all(case["round1_pass"] for case in cases)
        change = "unchanged" if before == after else "improved" if after else "regressed"
        summary["scenario_outcomes"].append({"scenario_id": sid, "round0_pass": before,
                                              "round1_pass": after, "change": change})
    summary["scenario_change_summary"] = dict(Counter(case["change"] for case in summary["scenario_outcomes"]))
    summary["scored_call_change_summary"] = summary["case_summary"]
    for name in ("round0", "round1"):
        official = read(root / name / "report.json")["system"]["task_success_rate"]
        if (summary["paired_uncertainty"][name + "_passed"] != official["passed"]
                or summary["paired_uncertainty"]["scored_scenarios"] != official["total"]):
            raise ValueError("Paired scenario outcomes do not reproduce official TSR")
    summary["cohorts"] = {}
    for source in suite["sources"]:
        ids = {entry["id"] for entry in suite["entries"] if entry["source"].rsplit("/", 1)[0] == source}
        subset = {sid: data for sid, data in scenarios.items() if sid in ids}
        summary["cohorts"][source] = {
            "scenarios": len(ids),
            "round0": evaluate(subset, {key: rows for key, rows in traces[0].items() if key[0] in ids}),
            "round1": evaluate(subset, {key: rows for key, rows in traces[1].items() if key[0] in ids})}
    summary["usage"] = {name: read(root / name / "run.json")["llm_usage"] for name in ("round0", "round1")}
    summary["operations"] = {name: operation_counts(traces[index], root / name)
                             for index, name in enumerate(("round0", "round1"))}
    summary["suite"] = {key: suite[key] for key in ("scenarios", "calls", "rows", "dataset_sha256", "shards")}
    summary["limitations"] += [
        "The suite includes previously inspected cases and is not an unseen generalization test.",
        "Scenario-cluster intervals account for within-scenario calls, not model sampling across reruns.",
        "An earlier diagnostic run overlapped development and failed setup; it is retained separately, not mixed into this comparison.",
        "Every official case remains included; cross-call order aliases follow the actual reference scorer, without relabeling or reachability-based exclusions.",
        "Approval is delegated automated review at the user's request; not individual independent human review."]
    (root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Expanded C5 experiment", "", f"{suite['scenarios']} scenarios, {suite['calls']} calls, {suite['rows']} trace rows per round.",
             "", "| Metric | Baseline | Approved release | Delta |", "| --- | ---: | ---: | ---: |"]
    for item in summary["metrics"]:
        lines.append(f"| {item['metric']} | {item['round0']} | {item['round1']} | {item['delta']} |")
    lines += ["", "## Cohorts", "", "| Source | Scenarios | Baseline TSR | Release TSR |", "| --- | ---: | ---: | ---: |"]
    for source, item in summary["cohorts"].items():
        values = [item[name]["task_success_rate"]["value"] for name in ("round0", "round1")]
        lines.append(f"| {source} | {item['scenarios']} | {values[0]} | {values[1]} |")
    lines += ["", "## Mechanism usage", "", "```json", json.dumps(summary["exemplar_bank"], indent=2), "```",
              "", "## Outcome units", "", "Scenario changes (official TSR unit):",
              "```json", json.dumps(summary["scenario_change_summary"], indent=2), "```",
              "Scored-call changes (diagnostic, not the TSR denominator):",
              "```json", json.dumps(summary["scored_call_change_summary"], indent=2), "```",
              "", "## Orders and guards", "", "```json", json.dumps(summary["operations"], indent=2), "```",
              "", "## Paired uncertainty", "", "```json", json.dumps(summary["paired_uncertainty"], indent=2), "```",
              "", "## Limitations", ""] + ["- " + item for item in summary["limitations"]]
    (root / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"suite": summary["suite"], "case_summary": summary["case_summary"],
                      "paired_uncertainty": summary["paired_uncertainty"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
