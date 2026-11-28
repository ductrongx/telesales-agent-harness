"""Score labelled tool calls using the BTC reference evaluator's argument rules."""

import argparse
import importlib.util
import json
from collections import Counter
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--trace", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scorer", type=Path, default=Path("dataset/btc/eval/reference_eval.py"))
    args = parser.parse_args()

    spec = importlib.util.spec_from_file_location("btc_reference", args.scorer)
    btc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(btc)
    scenarios = btc.load_scenarios(args.scenarios)
    trace = btc.load_trace(args.trace)
    counts = Counter()
    hits = Counter()
    required = []
    forbidden = []
    for scenario_id, scenario in sorted(scenarios.items()):
        calls = scenario["calls"]
        for call_id, call in sorted(calls.items()):
            conditions = call.get("success_if") or {}
            rows = trace.get((scenario_id, call_id), [])
            tool = conditions.get("tool_called")
            if tool:
                earlier = [row for key in sorted(calls) if key < call_id
                           for row in trace.get((scenario_id, key), [])]
                expected = {key: conditions[key] for key in (
                    "tool_called", "args_match", "brief_must_contain", "also_ordered",
                    "total_match_vnd") if key in conditions}
                matched, _ = btc.check_call(
                    {"success_if": expected}, rows, btc.created_order_ids(earlier))
                counts[tool] += 1
                hits[tool] += bool(matched)
                required.append({"scenario_id": scenario_id, "call": call_id,
                                 "expected_tool": tool, "matched": bool(matched)})
            for denied in conditions.get("must_not_call_tools", []):
                invoked = any(item["name"] == denied for row in rows
                              for item in row.get("tool_calls", []))
                forbidden.append({"scenario_id": scenario_id, "call": call_id,
                                  "tool": denied, "violation": invoked})
    n = len(required)
    correct = sum(hits.values())
    result = {
        "definition": "Per labelled call requiring a tool, match the required tool and arguments "
                      "using BTC reference rules. Unlabelled tool calls are outside the denominator.",
        "correct": correct,
        "required": n,
        "accuracy_percent": round(100 * correct / n, 2) if n else None,
        "by_tool": {tool: {"correct": hits[tool], "required": counts[tool]}
                    for tool in sorted(counts)},
        "forbidden_checks": len(forbidden),
        "forbidden_violations": sum(row["violation"] for row in forbidden),
        "required_cases": required,
        "forbidden_cases": forbidden,
    }
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
