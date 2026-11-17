"""Latency of a trace the way BTC's guide asks for it: without the warm-up turns.

    uv run python scripts/eval/trace_latency.py runs/public/<run>/full.jsonl [--skip 3]

BTC's latency guide (``dataset/btc/eval/huong-dan-do-latency.md``, rule 2) drops the first
three turns of the run as warm-up (model load, connections). ``evals/reference_eval.py``
computes p95 over every turn, so this prints both, using the grader's own ``p95``: the
numbers a report should quote are the ones with the warm-up turns removed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _grader_p95():
    spec = importlib.util.spec_from_file_location("reference_eval", REPO_ROOT / "evals" / "reference_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.p95


def _stats(values, p95) -> str:
    if not values:
        return "n=0"
    return (f"n={len(values)} p50={statistics.median(values) / 1000:.1f} s "
            f"p95={p95(values) / 1000:.1f} s max={max(values) / 1000:.1f} s")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("trace", type=Path)
    parser.add_argument("--skip", type=int, default=3, help="warm-up turns to drop (BTC: 3)")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.trace.read_text(encoding="utf-8").splitlines() if line.strip()]
    p95 = _grader_p95()
    for label, field in (("TTFT ", "ttft_ms"), ("Total", "total_ms")):
        every = [r["latency"][field] for r in rows if r.get("latency", {}).get(field) is not None]
        kept = every[args.skip:]
        print(f"{label} mọi lượt           : {_stats(every, p95)}")
        print(f"{label} bỏ {args.skip} lượt đầu    : {_stats(kept, p95)}")
    brief = [r["call_brief_latency_ms"] for r in rows if r.get("call_brief_latency_ms") is not None]
    print(f"Call brief (ms)          : n={len(brief)} p95={p95(brief) if brief else None} max={max(brief) if brief else None}")
    if len(rows) < 100 + args.skip:
        print("(cần >= 100 lượt sau khi bỏ warm-up để p95 có ý nghĩa)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
