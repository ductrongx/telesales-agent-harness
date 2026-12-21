#!/usr/bin/env python
"""Repeated A/A + A/B summary for a C.5 release: is a difference bigger than run-to-run noise?

    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_rep_summary.py --scenarios <dir> \\
        --control <base_r1> <base_r2> <base_r3> --candidate <cand_r1> <cand_r2> <cand_r3> \\
        --out summary.json --md summary.md

One A/B pair cannot tell a real change from noise: the P02v2 holdout arm injected the skill on
0/74 turns and CCR still moved 5.5 points. With repeated runs of the SAME release, the spread
of the control runs is a measured A/A band. A metric is reported as changed only when the
candidate mean is outside the control range by more than that band.

Zero LLM calls: every number is read from runs that already exist, through the per-arm
functions of ``scripts/improvement/c5_ab_report.py``. The quality gate is applied to the MEANS, with its
thresholds unchanged.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

_spec = importlib.util.spec_from_file_location("c5_ab_report", ROOT / "scripts" / "improvement" / "c5_ab_report.py")
AB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(AB)

#: (label, getter, better direction: +1 higher is better, -1 lower is better)
METRICS: list[tuple[str, Any, int]] = [
    ("TSR", lambda a: a["btc"]["TSR"], +1),
    ("CCR", lambda a: a["btc"]["CCR"], +1),
    ("RQR", lambda a: a["btc"]["RQR"], -1),
    ("HR", lambda a: a["btc"]["HR"], -1),
    ("guardrail_violations", lambda a: a["btc"]["guardrail_violations"], -1),
    ("deadline_unsupported_numerator", lambda a: a["target_failure"]["unsupported_rate"]["numerator"], -1),
    ("deadline_conclusions", lambda a: a["target_failure"]["unsupported_rate"]["denominator"], 0),
    ("reversals", lambda a: a["target_failure"]["reversals_without_new_evidence"], -1),
    ("total_tokens", lambda a: a["cost"]["total_tokens"], -1),
    ("llm_calls", lambda a: a["cost"]["llm_calls"], -1),
    ("latency_p95_ms", lambda a: a["cost"]["latency_total_ms"]["p95_ms"], -1),
    ("latency_mean_ms", lambda a: a["cost"]["latency_total_ms"]["mean_ms"], -1),
    ("trigger_rate", lambda a: a["skill_injection"]["trigger_rate"], 0),
]


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) else None


def stats(values: list[float]) -> dict[str, Any]:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0, "mean": None, "min": None, "max": None, "spread": None, "values": values}
    return {"n": len(vals), "mean": round(statistics.fmean(vals), 4), "min": min(vals),
            "max": max(vals), "spread": round(max(vals) - min(vals), 4), "values": vals}


def verdict(control: dict, candidate: dict, direction: int) -> str:
    """Changed only if the candidate mean leaves the control range by more than its A/A spread."""
    if control["mean"] is None or candidate["mean"] is None:
        return "không đủ số liệu"
    band = control["spread"] or 0.0
    delta = candidate["mean"] - control["mean"]
    if abs(delta) <= band:
        return "trong dải A/A"
    if direction == 0:
        return "khác (chỉ để biết)"
    return "tốt lên" if delta * direction > 0 else "xấu đi"


def summarise(control_dirs: list[Path], candidate_dirs: list[Path], scenarios: Path,
              variant: str = "full") -> dict[str, Any]:
    arms = {"control": [AB.build_arm(d, scenarios, variant) for d in control_dirs],
            "candidate": [AB.build_arm(d, scenarios, variant) for d in candidate_dirs]}
    table: dict[str, Any] = {}
    for label, get, direction in METRICS:
        c = stats([_num(_safe(get, a)) for a in arms["control"]])
        k = stats([_num(_safe(get, a)) for a in arms["candidate"]])
        table[label] = {"control": c, "candidate": k,
                        "delta_mean": (round(k["mean"] - c["mean"], 4)
                                       if c["mean"] is not None and k["mean"] is not None else None),
                        "verdict": verdict(c, k, direction)}
    pooled = {side: {"numerator": sum(_safe(lambda a: a["target_failure"]["unsupported_rate"]["numerator"], a) or 0 for a in arms[side]),
                     "denominator": sum(_safe(lambda a: a["target_failure"]["unsupported_rate"]["denominator"], a) or 0 for a in arms[side]),
                     "reversals": sum(_safe(lambda a: a["target_failure"]["reversals_without_new_evidence"], a) or 0 for a in arms[side])}
              for side in arms}

    from ecommerce_callcenter_agent.improvement.quality_gate import evaluate
    def mean_metrics(side: str) -> dict[str, float]:
        per = [AB.gate_metrics(a) for a in arms[side]]
        keys = set.intersection(*(set(p) for p in per)) if per else set()
        return {k: statistics.fmean(p[k] for p in per) for k in keys}
    cm, km = mean_metrics("control"), mean_metrics("candidate")
    gate = evaluate(cm, km)
    # The same gate, applied control-vs-control: what the gate says when NOTHING changed.
    aa_gate = (evaluate(AB.gate_metrics(arms["control"][0]), AB.gate_metrics(arms["control"][1])).as_dict()
               if len(arms["control"]) >= 2 else None)
    return {"scenarios": str(scenarios), "runs": {"control": [str(d) for d in control_dirs],
                                                  "candidate": [str(d) for d in candidate_dirs]},
            "metrics": table, "target_failure_pooled": pooled,
            "gate_on_means": gate.as_dict(), "gate_on_aa_pair_r1_vs_r2": aa_gate,
            "llm_calls_made_by_summary": 0}


def _safe(get, arm):
    try:
        return get(arm)
    except (KeyError, TypeError):
        return None


def to_markdown(rep: dict) -> str:
    lines = ["# Tổng hợp A/A + A/B lặp lại", "",
             f"- Kịch bản: `{rep['scenarios']}`",
             f"- Số lần chạy: control {len(rep['runs']['control'])}, candidate {len(rep['runs']['candidate'])}", "",
             "| Chỉ số | Control (trung bình, min–max) | Candidate (trung bình, min–max) | Δ trung bình | Kết luận |",
             "|---|---|---|---:|---|"]
    for label, row in rep["metrics"].items():
        c, k = row["control"], row["candidate"]
        fmt = lambda s: "—" if s["mean"] is None else f"{s['mean']:,.4g} ({s['min']:,.4g}–{s['max']:,.4g})"
        lines.append(f"| {label} | {fmt(c)} | {fmt(k)} | {row['delta_mean'] if row['delta_mean'] is not None else '—'} | {row['verdict']} |")
    p = rep["target_failure_pooled"]
    lines += ["", "## Lỗi mục tiêu gộp mọi lần chạy", "",
              f"- Control: {p['control']['numerator']}/{p['control']['denominator']} kết luận về đơn thiếu căn cứ, "
              f"{p['control']['reversals']} lần đảo kết luận",
              f"- Candidate: {p['candidate']['numerator']}/{p['candidate']['denominator']}, "
              f"{p['candidate']['reversals']} lần đảo kết luận",
              "", "## Cổng chất lượng (ngưỡng giữ nguyên)", "",
              f"- Trên trung bình các lần chạy: **{rep['gate_on_means']['status']}** "
              f"— {'; '.join(rep['gate_on_means']['reasons']) or 'không có lý do trượt'}"]
    if rep.get("gate_on_aa_pair_r1_vs_r2"):
        aa = rep["gate_on_aa_pair_r1_vs_r2"]
        lines.append(f"- Cùng cổng, áp lên hai lần chạy **control y nguyên** (A/A): **{aa['status']}** "
                     f"— {'; '.join(aa['reasons']) or 'không có lý do trượt'}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", required=True, type=Path)
    parser.add_argument("--control", nargs="+", required=True, type=Path)
    parser.add_argument("--candidate", nargs="+", required=True, type=Path)
    parser.add_argument("--variant", default="full")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--md", type=Path)
    args = parser.parse_args(argv)
    rep = summarise(args.control, args.candidate, args.scenarios, args.variant)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.md:
        args.md.write_text(to_markdown(rep), encoding="utf-8")
    print(to_markdown(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
