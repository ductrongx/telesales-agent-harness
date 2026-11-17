"""How many model calls each turn took, and why turns were rewritten.

    uv run python scripts/eval/turn_stats_summary.py runs/<split>/<run>/full.turn_stats.jsonl

Reads the sidecar ``run_eval.py`` writes next to the trace. Latency here is roughly two
seconds per sequential model call, so the number of calls explains a slow turn.
"""
from __future__ import annotations

import argparse
import collections
import json
import statistics
import sys
from pathlib import Path


def summarize(rows: list[dict]) -> list[str]:
    if not rows:
        return ["Không có lượt nào."]
    rounds = [row.get("llm_rounds", 0) for row in rows]
    dist = collections.Counter("5+" if value >= 5 else str(value) for value in rounds)
    rewritten = [row for row in rows if row.get("rewrites")]
    codes = collections.Counter(code for row in rows for rewrite in row.get("rewrites", [])
                                for code in rewrite["codes"])
    lines = [
        f"Lượt: {len(rows)}",
        f"Vòng LLM của orchestrator: trung bình {statistics.mean(rounds):.2f}, "
        f"trung vị {statistics.median(rounds)}, tối đa {max(rounds)}",
        "Phân bố số vòng: " + ", ".join(f"{k}={dist[k]}" for k in ("0", "1", "2", "3", "4", "5+") if dist[k]),
        f"Lượt có viết lại: {len(rewritten)} ({100 * len(rewritten) / len(rows):.1f}%)",
    ]
    if codes:
        lines.append("Lý do viết lại: " + ", ".join(f"{code}={n}" for code, n in codes.most_common()))
    prefetched = [row for row in rows if row.get("prefetch")]
    if prefetched:
        tools = sum(len(row["prefetch"]) for row in prefetched)
        lines.append(f"Lượt có prefetch: {len(prefetched)} ({tools} lời gọi tool tra trước)")
    extract = collections.Counter(str(row["extract"]).split(":")[0] for row in rows if row.get("extract"))
    if extract:
        lines.append("Extract chạy song song: " + ", ".join(f"{k}={n}" for k, n in extract.items()))
    by_rounds = collections.defaultdict(list)
    for row in rows:
        by_rounds["5+" if row.get("llm_rounds", 0) >= 5 else str(row.get("llm_rounds", 0))].append(row["total_ms"])
    lines.append("Thời gian theo số vòng (p50 s): " + ", ".join(
        f"{k} vòng={statistics.median(v) / 1000:.1f}" for k, v in sorted(by_rounds.items())))
    return lines


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sidecar", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.sidecar.read_text(encoding="utf-8").splitlines() if line.strip()]
    print("\n".join(summarize(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
