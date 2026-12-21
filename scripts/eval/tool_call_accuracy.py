#!/usr/bin/env python3
"""Score scenario-labeled tool calls offline from BTC JSONL traces."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dataset.btc.eval.reference_eval import (
    args_match,
    created_order_ids,
    load_scenarios,
    load_trace,
    order_lines,
    pct,
)


def score(scenarios, trace):
    counts = Counter()
    by_tool = {}
    failures = []
    for scenario_id, scenario in sorted(scenarios.items()):
        order_aliases = set()
        for call, spec in sorted(scenario["calls"].items()):
            rows = trace[scenario_id, call]
            label = spec.get("success_if") or {}
            tool = label.get("tool_called")
            if tool:
                calls = [entry for row in rows for entry in row["tool_calls"] if entry["name"] == tool]
                candidates = order_lines(calls) if tool == "order.create" else [entry["args"] for entry in calls]
                if not calls:
                    status = "missing_tool"
                elif not candidates:
                    status = "order_failed"
                elif any(args_match(label.get("args_match"), args, order_aliases) for args in candidates):
                    status = "passed"
                else:
                    status = "args_mismatch"
                counts[status] += 1
                by_tool.setdefault(tool, Counter())[status] += 1
                if status != "passed":
                    failures.append({"scenario_id": scenario_id, "call": call, "tool": tool, "reason": status})
            order_aliases.update(created_order_ids(rows))

    return {
        "trace_rows": sum(map(len, trace.values())),
        "calls_without_tool_label": len(trace) - counts.total(),
        **summarize(counts),
        "by_tool": {tool: summarize(results) for tool, results in sorted(by_tool.items())},
        "failures": failures,
    }


def summarize(counts):
    total = counts.total()
    return {
        "accuracy_pct": pct(counts["passed"], total),
        "matched_calls": counts["passed"],
        "labeled_calls": total,
        "missing_tool": counts["missing_tool"],
        "args_mismatch": counts["args_mismatch"],
        "order_failed": counts["order_failed"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, required=True, help="Directory of scenario JSON files")
    parser.add_argument("--trace", type=Path, required=True, help="Full BTC JSONL trace")
    parser.add_argument("--baseline", type=Path, required=True, help="Baseline BTC JSONL trace")
    parser.add_argument("--out", type=Path, required=True, help="Output JSON report")
    args = parser.parse_args()
    output = args.out.resolve()
    if output in {args.trace.resolve(), args.baseline.resolve()} or output.is_relative_to(args.scenarios.resolve()):
        parser.error("--out must be outside the scenario directory and must not overwrite either trace")

    try:
        scenarios = load_scenarios(args.scenarios)
        expected_calls = {(sid, call) for sid, scenario in scenarios.items() for call in scenario["calls"]}
        if not expected_calls:
            raise ValueError("no scenario calls found")
        report = {
            "metric": "scenario_labeled_tool_call_accuracy",
            "scenario_path": args.scenarios.as_posix(),
            "scenario_sha256": hashlib.sha256(json.dumps(scenarios, sort_keys=True).encode()).hexdigest(),
            "scenarios": len(scenarios),
            "calls": len(expected_calls),
        }
        for arm, path in (("full", args.trace), ("baseline_no_memory", args.baseline)):
            trace = load_trace(path)
            missing = expected_calls - trace.keys()
            extra = trace.keys() - expected_calls
            if missing or extra:
                raise ValueError(
                    f"{arm}: trace coverage differs from the scenario set "
                    f"({len(missing)} missing, {len(extra)} unexpected calls)"
                )
            configs = {row["config"] for rows in trace.values() for row in rows}
            if configs != {arm}:
                raise ValueError(f"{arm}: wrong trace config {sorted(configs)}")
            report[arm] = {
                "trace_path": path.as_posix(),
                "trace_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                **score(scenarios, trace),
            }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))

    for arm in ("full", "baseline_no_memory"):
        result = report[arm]
        value = "N/A" if result["accuracy_pct"] is None else f"{result['accuracy_pct']}%"
        print(f"{arm}: {value} ({result['matched_calls']}/{result['labeled_calls']} labeled calls)")
    print(f"Report: {args.out}")


if __name__ == "__main__":
    main()
