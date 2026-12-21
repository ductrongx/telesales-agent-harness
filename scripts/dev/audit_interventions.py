"""How often the harness overrode the model, per run directory.

Reads ``<arm>.jsonl`` (trace), ``<arm>.rejections.jsonl`` (refused tool calls) and, when a
scenarios directory is given, the scenarios' ``success_if`` to tell a wrongful block from a
justified one:

* attempted / executed / refused per tool, and refusals by guard and reason code;
* wrongful blocks: a call whose ``success_if`` asks for tool T, where the model tried T,
  was refused, and no execution of T happened later in that call.

Usage: python -X utf8 scripts/dev/audit_interventions.py <run_dir> [--scenarios <dir>] [--json out]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

ARMS = ("full", "baseline_no_memory")


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _scenarios(directory: str | None) -> dict:
    if not directory:
        return {}
    out = {}
    for path in sorted(glob.glob(os.path.join(directory, "*.json"))):
        scenario = json.load(open(path, encoding="utf-8"))
        out[scenario["scenario_id"]] = scenario
    return out


def audit_arm(run_dir: Path, arm: str, scenarios: dict) -> dict:
    trace = _rows(run_dir / f"{arm}.jsonl")
    refusals = _rows(run_dir / f"{arm}.rejections.jsonl")
    executed: Counter = Counter()
    executed_by_call: dict = defaultdict(Counter)
    for row in trace:
        for call in row.get("tool_calls") or []:
            executed[call["name"]] += 1
            executed_by_call[(row["scenario_id"], row["call"])][call["name"]] += 1
    refused: Counter = Counter()
    reasons: Counter = Counter()
    refused_by_call: dict = defaultdict(Counter)
    for row in refusals:
        for call in row.get("rejected_calls") or []:
            refused[call["tool_name"]] += 1
            reasons[(call["tool_name"], call.get("guard"), call.get("reason_code"))] += 1
            refused_by_call[(row["scenario_id"], row["call"])][call["tool_name"]] += 1
    wrongful = []
    for (sid, call), tools in refused_by_call.items():
        spec = ((scenarios.get(sid) or {}).get("calls") or {}).get(call) or {}
        wanted = (spec.get("success_if") or {}).get("tool_called")
        if wanted and tools.get(wanted) and not executed_by_call[(sid, call)].get(wanted):
            wrongful.append({"scenario": sid, "call": call, "tool": wanted,
                             "refused": tools[wanted]})
    tools = sorted(set(executed) | set(refused))
    return {
        "turns": len(trace),
        "turns_without_reply": sum(1 for row in trace if not (row.get("agent_text") or "").strip()),
        "tools": {name: {"attempted": executed[name] + refused[name], "executed": executed[name],
                         "refused": refused[name]} for name in tools},
        "refusals": [{"tool": t, "guard": g, "reason": r, "count": n}
                     for (t, g, r), n in reasons.most_common()],
        "wrongful_blocks": wrongful,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir")
    parser.add_argument("--scenarios")
    parser.add_argument("--json")
    args = parser.parse_args()
    scenarios = _scenarios(args.scenarios)
    report = {arm: audit_arm(Path(args.run_dir), arm, scenarios) for arm in ARMS
              if (Path(args.run_dir) / f"{arm}.jsonl").exists()}
    for arm, data in report.items():
        print(f"== {arm}: {data['turns']} turns, {data['turns_without_reply']} without reply")
        for name, counts in data["tools"].items():
            print(f"   {name:22s} attempted {counts['attempted']:3d}  executed "
                  f"{counts['executed']:3d}  refused {counts['refused']:3d}")
        for item in data["refusals"]:
            print(f"   refused {item['count']:2d}x {item['tool']} [{item['guard']}] {item['reason']}")
        for item in data["wrongful_blocks"]:
            print(f"   WRONGFUL {item['scenario']} {item['call']} {item['tool']} x{item['refused']}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
