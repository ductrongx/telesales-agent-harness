"""Latency of one run, reported the way BTC's latency guide asks.

``dataset/btc/eval/huong-dan-do-latency.md``: measure at the backend boundary, run at least
100 turns, drop the first three as warm-up, TTFT is the first *generated* token (equal to
Total without streaming), and state the hardware, model, provider and time. BTC's own
``reference_eval.py`` drops nothing, so it is left untouched and this script reports both.

    uv run python scripts/eval/latency_report.py runs/x/full.jsonl [more.jsonl ...]

The trace is read in file order, which is the order turns finished: "the first three" are
the first three to complete. ``run.json`` and the audit file are found next to the trace
(``<name>.run/`` for ``--out <name>.jsonl``, or the trace's own directory).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "evals"))
from reference_eval import p95  # noqa: E402  -- the grader's own percentile

WARMUP_TURNS = 3
MIN_TURNS = 100
#: BTC M1 targets (DIEU-CHINH-DE.md, section 1).
TARGET_TTFT_P95_MS = 3000
TARGET_TOTAL_P95_MS = 8000


def _run_dir(trace: Path) -> Path:
    sibling = trace.with_suffix(".run")
    return sibling if sibling.is_dir() else trace.parent


def _stats(values: list[int]) -> dict | None:
    if not values:
        return None
    return {"n": len(values), "p50_ms": int(statistics.median(values)),
            "p95_ms": int(p95(values)), "max_ms": max(values)}


def report(trace: Path) -> dict:
    rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    run_dir = _run_dir(trace)
    manifest_path = run_dir / "run.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    conditions = manifest.get("conditions") or {}
    audit_path = next(iter(sorted(run_dir.glob("*.annotations.jsonl"))), None)
    generated = []
    if audit_path is not None:
        for line in audit_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                value = json.loads(line).get("ttft_gen_ms")
                if isinstance(value, int):
                    generated.append(value)
    total = [row["latency"]["total_ms"] for row in rows]
    ttft = [row["latency"]["ttft_ms"] for row in rows]
    kept = slice(WARMUP_TURNS, None)
    streamed = any(row["latency"]["ttft_ms"] < row["latency"]["total_ms"] for row in rows)
    warnings = []
    if len(rows) - WARMUP_TURNS < MIN_TURNS:
        warnings.append(f"{len(rows) - WARMUP_TURNS} lượt sau warm-up, BTC cần ≥ {MIN_TURNS}: "
                        "p95 chưa có ý nghĩa")
    workers = conditions.get("workers")
    if workers not in (None, 1):
        warnings.append(f"đo với {workers} phiên đồng thời; M1 của BTC là 1 phiên, latency "
                        "đọc ra cao hơn mức BTC đo")
    if not manifest:
        warnings.append("không thấy run.json: không biết số worker và môi trường")
    result = {
        "trace": str(trace), "turns": len(rows),
        "workers": workers, "environment": conditions.get("environment"),
        "streaming": streamed,
        "btc_rule_drop_first_3": {"total": _stats(total[kept]), "ttft": _stats(ttft[kept])},
        "reference_eval_all_turns": {"total": _stats(total), "ttft": _stats(ttft)},
        "warnings": warnings,
    }
    if streamed and generated:
        # BTC's TTFT is the first generated token; the trace's ttft_ms is the first sentence
        # that passed the guards, which is later.
        result["btc_rule_drop_first_3"]["ttft_first_token"] = _stats(generated[kept])
    btc = result["btc_rule_drop_first_3"]
    ttft_key = "ttft_first_token" if "ttft_first_token" in btc else "ttft"
    result["meets_m1_targets"] = {
        "ttft_p95": bool(btc[ttft_key]) and btc[ttft_key]["p95_ms"] <= TARGET_TTFT_P95_MS,
        "total_p95": bool(btc["total"]) and btc["total"]["p95_ms"] <= TARGET_TOTAL_P95_MS,
    }
    return result


def _line(name: str, stats: dict | None) -> str:
    if not stats:
        return f"  {name:28} -"
    return (f"  {name:28} p50 {stats['p50_ms'] / 1000:5.2f} s   p95 {stats['p95_ms'] / 1000:5.2f} s"
            f"   max {stats['max_ms'] / 1000:5.1f} s   (n={stats['n']})")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", nargs="+", type=Path)
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args(argv)
    for trace in args.traces:
        result = report(trace)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            continue
        env = result["environment"] or {}
        print(f"\n{trace}  ({result['turns']} lượt, workers={result['workers']}, "
              f"stream={'có' if result['streaming'] else 'không'})")
        if env:
            print(f"  môi trường: {env.get('cpu')}, {env.get('logical_cpus')} CPU, "
                  f"{env.get('ram_gb')} GB RAM, {env.get('model')} ({env.get('provider')}), "
                  f"{env.get('started_at_utc')}")
        btc = result["btc_rule_drop_first_3"]
        print("  Theo quy tắc BTC (bỏ 3 lượt đầu):")
        print(_line("Total", btc["total"]))
        if "ttft_first_token" in btc:
            print(_line("TTFT (token đầu)", btc["ttft_first_token"]))
            print(_line("TTFT (câu đầu tới khách)", btc["ttft"]))
        else:
            print(_line("TTFT (= Total, không stream)", btc["ttft"]))
        print("  Như reference_eval.py (mọi lượt):")
        print(_line("Total", result["reference_eval_all_turns"]["total"]))
        targets = result["meets_m1_targets"]
        print(f"  Mục tiêu M1: TTFT p95 ≤ 3 s {'ĐẠT' if targets['ttft_p95'] else 'CHƯA ĐẠT'}, "
              f"Total p95 ≤ 8 s {'ĐẠT' if targets['total_p95'] else 'CHƯA ĐẠT'}")
        for warning in result["warnings"]:
            print(f"  ! {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
