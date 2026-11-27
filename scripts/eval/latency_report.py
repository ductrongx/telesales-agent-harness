"""Latency of one run, reported the way BTC's latency guide asks.

``dataset/btc/eval/huong-dan-do-latency.md``: measure at the backend boundary, run at least
100 turns, drop the first three as warm-up, TTFT is the first *generated* token (equal to
Total without streaming), and state the hardware, model, provider and time. BTC's own
``reference_eval.py`` drops nothing, so it is left untouched and this script reports both.

    uv run python scripts/eval/latency_report.py runs/x/full.jsonl [more.jsonl ...]

The trace is read in file order, which is the order turns finished: "the first three" are
the first three customer turns to complete. ``run.json`` and the audit file are found next to
the trace (``<name>.run/`` for ``--out <name>.jsonl``, or the trace's own directory).

Only customer turns are measured under the BTC rule: the guide times "request lượt chat đến API
backend", and the host's end-of-call continuation (a row with no customer words, about a
quarter of all rows) is no such request. Counting it pulled p50 down by about a second.
``reference_eval.py`` still counts every row, and that view is reported too.

TTFT under the BTC rule is the first generated token of the turn, joined to its own row; a turn
that streamed no token has TTFT = Total (guide rule 7). The trace's own ``ttft_ms`` is the first
sentence that passed the guards and reached the customer, which is later; both are reported.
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
    audit_path = run_dir / f"{trace.stem}.annotations.jsonl"
    if not audit_path.is_file():
        candidates = list(run_dir.glob("*.annotations.jsonl"))
        audit_path = candidates[0] if len(candidates) == 1 else None
    first_token: dict[tuple, int] = {}
    if audit_path is not None:
        for line in audit_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entry = json.loads(line)
                if isinstance(entry.get("ttft_gen_ms"), int):
                    first_token[(entry["scenario_id"], entry["call"], entry["turn"])] = \
                        entry["ttft_gen_ms"]
    # Customer turns only, in the order they finished; the first three are warm-up.
    turns = [row for row in rows if (row.get("customer_text") or "").strip()][WARMUP_TURNS:]
    total = [row["latency"]["total_ms"] for row in turns]
    ttft = [row["latency"]["ttft_ms"] for row in turns]
    # A turn that streamed no token has TTFT = Total.
    generated = [min(first_token.get((row["scenario_id"], row["call"], row["turn"]),
                                     row["latency"]["total_ms"]), row["latency"]["total_ms"])
                 for row in turns]
    streamed = bool(first_token) or any(
        row["latency"]["ttft_ms"] < row["latency"]["total_ms"] for row in rows)
    warnings = []
    if len(turns) < MIN_TURNS:
        warnings.append(f"{len(turns)} lượt khách sau warm-up, BTC cần ≥ {MIN_TURNS}: "
                        "p95 chưa có ý nghĩa")
    workers = conditions.get("workers")
    if workers not in (None, 1):
        warnings.append(f"đo với {workers} phiên đồng thời; M1 của BTC là 1 phiên, latency "
                        "đọc ra cao hơn mức BTC đo")
    if not manifest:
        warnings.append("không thấy run.json: không biết số worker và môi trường")
    result = {
        "trace": str(trace), "turns": len(rows), "customer_turns_measured": len(turns),
        "continuation_rows_excluded": sum(1 for row in rows
                                          if not (row.get("customer_text") or "").strip()),
        "workers": workers, "environment": conditions.get("environment"),
        "streaming": streamed,
        "btc_rule_drop_first_3": {"total": _stats(total), "ttft": _stats(ttft)},
        "reference_eval_all_turns": {
            "total": _stats([row["latency"]["total_ms"] for row in rows]),
            "ttft": _stats([row["latency"]["ttft_ms"] for row in rows])},
        "warnings": warnings,
    }
    if first_token:
        # BTC's TTFT is the first generated token; the trace's ttft_ms is the first sentence
        # that passed the guards, which is later.
        result["btc_rule_drop_first_3"]["ttft_first_token"] = _stats(generated)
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
        print(f"\n{trace}  ({result['turns']} dòng; đo {result['customer_turns_measured']} lượt "
              f"khách, bỏ {result['continuation_rows_excluded']} lượt kết thúc của host; "
              f"workers={result['workers']}, stream={'có' if result['streaming'] else 'không'})")
        if env:
            print(f"  môi trường: {env.get('cpu')}, {env.get('logical_cpus')} CPU, "
                  f"{env.get('ram_gb')} GB RAM, {env.get('model')} ({env.get('provider')}), "
                  f"{env.get('started_at_utc')}")
        btc = result["btc_rule_drop_first_3"]
        print("  Theo quy tắc BTC (lượt khách, bỏ 3 lượt đầu):")
        print(_line("Total", btc["total"]))
        if "ttft_first_token" in btc:
            print(_line("TTFT (token đầu)", btc["ttft_first_token"]))
            print(_line("TTFT (câu đầu tới khách)", btc["ttft"]))
        else:
            print(_line("TTFT (= Total, không stream)", btc["ttft"]))
        print("  Như reference_eval.py (mọi dòng, kể cả lượt kết thúc của host):")
        print(_line("Total", result["reference_eval_all_turns"]["total"]))
        targets = result["meets_m1_targets"]
        print(f"  Mục tiêu M1: TTFT p95 ≤ 3 s {'ĐẠT' if targets['ttft_p95'] else 'CHƯA ĐẠT'}, "
              f"Total p95 ≤ 8 s {'ĐẠT' if targets['total_p95'] else 'CHƯA ĐẠT'}")
        for warning in result["warnings"]:
            print(f"  ! {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
