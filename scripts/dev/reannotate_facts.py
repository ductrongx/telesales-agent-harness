"""Recompute ``facts_used`` of a finished trace with the current annotator.

    python -X utf8 scripts/dev/reannotate_facts.py <trace.jsonl> [--suffix .ccr]

The trace row keeps no prior-fact values, but the run's ``<trace>.annotations.jsonl``
does: per turn, the frozen prior-call facts, the history, both texts and the tool calls the
annotator saw. This replays :class:`RuleAnnotator` on exactly those inputs and writes
``<trace><suffix>.jsonl`` with only ``facts_used`` replaced; the original is not modified.
Each changed turn is printed with its evidence, so new credits can be read by a person.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.evaluation.annotation import RuleAnnotator  # noqa: E402


def _annotations_for(trace: Path) -> Path:
    # A rescored copy ("full.v24.jsonl") replays the run's own annotations ("full.…").
    stem = trace.name.split(".")[0]
    for candidate in (trace.parent / f"{stem}.annotations.jsonl",
                      trace.parent / f"{stem}.run" / f"{stem}.annotations.jsonl"):
        if candidate.exists():
            return candidate
    found = sorted(trace.parent.glob(f"**/{stem}.annotations.jsonl"))
    if not found:
        raise FileNotFoundError(f"no annotations file for {trace}")
    return found[0]


async def reannotate(trace: Path, suffix: str, show: bool) -> Path:
    annotator = RuleAnnotator()
    inputs = {}
    for line in _annotations_for(trace).read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            inputs[(entry["scenario_id"], entry["call"], entry["turn"])] = entry
    rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        entry = inputs.get((row["scenario_id"], row["call"], row["turn"]))
        if entry is None:
            continue
        result = await annotator.annotate(
            agent_text=entry["agent_text"], customer_text=entry["customer_text"],
            history=entry.get("history") or [], prior_facts=entry.get("prior_facts") or [],
            tool_calls=entry.get("tool_calls") or [])
        before, after = set(row.get("facts_used") or []), set(result.facts_used)
        if show and before != after:
            print(f"{row['scenario_id']} {row['call']} t{row['turn']}: "
                  f"+{sorted(after - before)} -{sorted(before - after)}")
            for item in result.evidence:
                if item.key in after - before:
                    print(f"    {item.key}: {item.purpose} | {item.text[:150]}")
        row["facts_used"] = list(result.facts_used)
    target = trace.with_name(trace.stem + suffix + trace.suffix)
    target.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                      encoding="utf-8")
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("traces", nargs="+")
    parser.add_argument("--suffix", default=".ccr")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    for trace in args.traces:
        print(f"{trace} -> {asyncio.run(reannotate(Path(trace), args.suffix, not args.quiet))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
