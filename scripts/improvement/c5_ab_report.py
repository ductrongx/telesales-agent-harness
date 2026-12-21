"""Deterministic before/after report for a C.5 A/B run (0 LLM calls).

    python scripts/improvement/c5_ab_report.py --control <dir> --candidate <dir> --scenarios <dir> \
        --out report.json [--md report.md] [--variant full]

Each arm dir holds ``<variant>.jsonl`` (BTC trace), ``run.json`` (``llm_usage``) and optionally
``<variant>.improvement.jsonl`` (per-turn ``exemplar_ids``).
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (REPO_ROOT, REPO_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _key(row: dict) -> tuple:
    return (row.get("scenario_id"), row.get("call"), int(row.get("turn") or 0))


# ------------------------------------------------------------------ isolated external calls
def run_reference_eval(trace_path: Path, scenarios_dir: Path) -> dict:
    """Official BTC evaluator (read-only import). Monkeypatch in tests."""
    from evals.reference_eval import evaluate, load_scenarios, load_trace
    return evaluate(load_scenarios(str(scenarios_dir)), load_trace(str(trace_path)))


def run_target_failure(arm_dir: Path, scenarios_dir: Path, variant: str) -> dict:
    """Deadline-conclusion detector from scripts/judge/judge_target_failure.py. Monkeypatch in tests."""
    from scripts.judge.judge_target_failure import check_journey
    from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA
    journeys = [check_journey(j) for j in TA.load_journeys(arm_dir, variant=variant,
                                                           scenarios=scenarios_dir)]
    num = sum(j["unsupported_conclusions"] for j in journeys)
    den = sum(j["deadline_conclusions"] for j in journeys)
    return {"journeys_checked": len(journeys),
            "journeys_with_failure": sum(1 for j in journeys if j["target_failure_present"]),
            "unsupported_rate": {"numerator": num, "denominator": den,
                                 "rate": round(num / den, 4) if den else None},
            "reversals_without_new_evidence": sum(j["reversals_without_new_evidence"] for j in journeys)}


# ------------------------------------------------------------------ pure computations
def percentile(xs: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, min(len(s) - 1, math.ceil(q * len(s)) - 1))]


def latency_stats(values: list[float]) -> dict:
    n = len(values)
    return {"n": n,
            "p50_ms": percentile(values, 0.50),
            "p95_ms": percentile(values, 0.95),
            "mean_ms": round(statistics.mean(values), 1) if values else None,
            "max_ms": max(values) if values else None,
            "p95_reliable": n >= 30}


def _total_ms(row: dict) -> float | None:
    value = (row.get("latency") or {}).get("total_ms")
    return float(value) if isinstance(value, (int, float)) else None


def cost_stats(run_json: dict, rows: list[dict]) -> dict:
    usage = run_json.get("llm_usage") or {}
    inp = int(usage.get("input_tokens") or 0)
    out = int(usage.get("output_tokens") or 0)
    cached = int(usage.get("cached_input_tokens") or 0)
    return {"llm_calls": usage.get("calls"),
            "input_tokens": inp, "output_tokens": out, "total_tokens": inp + out,
            "cached_input_tokens": cached,
            "cached_ratio": round(cached / inp, 4) if inp else None,
            "estimated_cost_usd": usage.get("estimated_cost_usd"),
            "latency_total_ms": latency_stats([v for v in map(_total_ms, rows) if v is not None])}


def injection_stats(rows: list[dict], sidecar: list[dict]) -> dict:
    by_key = {_key(r): r for r in sidecar}
    injected, latency_inj, latency_not = [], [], []
    for row in rows:
        side = by_key.get(_key(row)) or {}
        ids = side.get("exemplar_ids") or []
        ms = _total_ms(row)
        if ids:
            injected.append({"scenario_id": row.get("scenario_id"), "call": row.get("call"),
                             "turn": row.get("turn"), "exemplar_ids": list(ids),
                             "customer_text": (row.get("customer_text") or "")[:100]})
            if ms is not None:
                latency_inj.append(ms)
        elif ms is not None:
            latency_not.append(ms)
    total = len(rows)
    return {"sidecar_present": bool(sidecar),
            "release_ids": sorted({r.get("release_id") for r in sidecar if r.get("release_id")}),
            "injected_turns": len(injected), "total_turns": total,
            "trigger_rate": round(len(injected) / total, 4) if total else None,
            "injected": injected,
            "latency_split": {
                "injected": {"n": len(latency_inj),
                             "mean_total_ms": round(statistics.mean(latency_inj), 1) if latency_inj else None},
                "not_injected": {"n": len(latency_not),
                                 "mean_total_ms": round(statistics.mean(latency_not), 1) if latency_not else None}}}


def _value(metric: Any) -> float | None:
    if isinstance(metric, dict):
        metric = metric.get("value")
    return float(metric) if isinstance(metric, (int, float)) else None


def btc_summary(ref: dict, n_turns: int) -> dict:
    guard = ref.get("guardrail_violations") or {}
    total_viol = guard.get("total") if isinstance(guard, dict) else None
    return {"TSR": _value(ref.get("task_success_rate")),
            "CCR": _value(ref.get("context_carryover_rate")),
            "RQR": _value(ref.get("repeat_question_rate")),
            "HR": _value(ref.get("hallucination_rate")),
            "guardrail_violations": total_viol,
            "guardrail_violation_rate": (round(total_viol / n_turns, 4)
                                         if isinstance(total_viol, int) and n_turns else None),
            "unit": "TSR/CCR/RQR/HR are percent (0-100) as returned by reference_eval; "
                    "guardrail_violation_rate = violations / turns"}


def gate_metrics(arm: dict) -> dict[str, float]:
    """Map arm values onto quality_gate keys. Percent rates -> fractions (gate tolerances are fractions)."""
    out: dict[str, float] = {}
    btc, tf, cost = arm["btc"], arm["target_failure"], arm["cost"]
    for key, src in (("task_success_rate", "TSR"), ("context_carryover_rate", "CCR"),
                     ("repeat_question_rate", "RQR"), ("hallucination_rate", "HR")):
        if btc.get(src) is not None:
            out[key] = round(btc[src] / 100.0, 6)
    if btc.get("guardrail_violation_rate") is not None:
        out["guardrail_violation_rate"] = btc["guardrail_violation_rate"]
    unsupported = tf.get("unsupported_rate") or {}
    if unsupported.get("rate") is not None:
        out["deadline_unsupported_rate"] = unsupported["rate"]
    elif unsupported.get("denominator") == 0:
        out["deadline_unsupported_rate"] = 0.0
    if cost["latency_total_ms"]["p95_ms"] is not None:
        out["latency_p95_ms"] = cost["latency_total_ms"]["p95_ms"]
    if cost.get("total_tokens"):
        out["token_usage"] = cost["total_tokens"]
    if cost.get("llm_calls") is not None:
        out["llm_calls"] = cost["llm_calls"]
    return out


def build_arm(arm_dir: Path, scenarios_dir: Path, variant: str) -> dict:
    trace_path = arm_dir / f"{variant}.jsonl"
    rows = _read_jsonl(trace_path)
    run_json_path = arm_dir / "run.json"
    run_json = json.loads(run_json_path.read_text(encoding="utf-8")) if run_json_path.exists() else {}
    sidecar = _read_jsonl(arm_dir / f"{variant}.improvement.jsonl")
    ref = run_reference_eval(trace_path, scenarios_dir)
    return {"dir": str(arm_dir), "turns": len(rows),
            "btc": btc_summary(ref, len(rows)),
            "target_failure": run_target_failure(arm_dir, scenarios_dir, variant),
            "cost": cost_stats(run_json, rows),
            "skill_injection": injection_stats(rows, sidecar),
            "reference_eval_raw": ref}


def _delta(a: Any, b: Any) -> Any:
    if isinstance(a, bool) or isinstance(b, bool):
        return None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return round(b - a, 6)
    return None


def build_report(control_dir: Path, candidate_dir: Path, scenarios_dir: Path,
                 variant: str = "full") -> dict:
    from ecommerce_callcenter_agent.improvement import quality_gate
    control = build_arm(control_dir, scenarios_dir, variant)
    candidate = build_arm(candidate_dir, scenarios_dir, variant)
    c_lat, k_lat = control["cost"]["latency_total_ms"], candidate["cost"]["latency_total_ms"]
    deltas = {
        **{k: _delta(control["btc"][k], candidate["btc"][k])
           for k in ("TSR", "CCR", "RQR", "HR", "guardrail_violations", "guardrail_violation_rate")},
        "unsupported_rate": _delta(control["target_failure"]["unsupported_rate"]["rate"],
                                   candidate["target_failure"]["unsupported_rate"]["rate"]),
        "reversals_without_new_evidence": _delta(control["target_failure"]["reversals_without_new_evidence"],
                                                 candidate["target_failure"]["reversals_without_new_evidence"]),
        **{k: _delta(control["cost"][k], candidate["cost"][k])
           for k in ("total_tokens", "input_tokens", "output_tokens", "cached_ratio",
                     "llm_calls", "estimated_cost_usd")},
        **{f"latency_{k}": _delta(c_lat[k], k_lat[k]) for k in ("p50_ms", "p95_ms", "mean_ms", "max_ms")},
        "trigger_rate": _delta(control["skill_injection"]["trigger_rate"],
                               candidate["skill_injection"]["trigger_rate"]),
    }
    gc, gk = gate_metrics(control), gate_metrics(candidate)
    result = quality_gate.evaluate(gc, gk)
    return {"variant": variant, "scenarios": str(scenarios_dir), "llm_calls_made_by_report": 0,
            "control": control, "candidate": candidate, "deltas": deltas,
            "gate": {"control_metrics": gc, "candidate_metrics": gk,
                     "keys_used": sorted(set(gc) & set(gk)), "result": result.as_dict()}}


def _fmt(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def to_markdown(rep: dict) -> str:
    c, k, d = rep["control"], rep["candidate"], rep["deltas"]
    lines = ["# Báo cáo A/B C.5", "", f"- Control: `{c['dir']}`", f"- Candidate: `{k['dir']}`", "",
             "## Chỉ số", "", "| Chỉ số | Control | Candidate | Δ |", "|---|---|---|---|"]

    def row(name, a, b, delta):
        lines.append(f"| {name} | {_fmt(a)} | {_fmt(b)} | {_fmt(delta)} |")
    for m in ("TSR", "CCR", "RQR", "HR", "guardrail_violations"):
        row(m, c["btc"][m], k["btc"][m], d[m])
    ct, kt = c["target_failure"], k["target_failure"]
    row("Kết luận hạn không căn cứ",
        f"{ct['unsupported_rate']['numerator']}/{ct['unsupported_rate']['denominator']}",
        f"{kt['unsupported_rate']['numerator']}/{kt['unsupported_rate']['denominator']}",
        d["unsupported_rate"])
    row("Đảo kết luận không bằng chứng mới", ct["reversals_without_new_evidence"],
        kt["reversals_without_new_evidence"], d["reversals_without_new_evidence"])
    for m in ("total_tokens", "cached_ratio", "llm_calls", "estimated_cost_usd"):
        row(m, c["cost"][m], k["cost"][m], d[m])
    cl, kl = c["cost"]["latency_total_ms"], k["cost"]["latency_total_ms"]
    for m in ("p50_ms", "p95_ms", "mean_ms", "max_ms"):
        row(f"latency {m}", cl[m], kl[m], d[f"latency_{m}"])
    row("n lượt (p95 tin cậy khi ≥30)", f"{cl['n']} ({cl['p95_reliable']})",
        f"{kl['n']} ({kl['p95_reliable']})", None)
    ks = k["skill_injection"]
    row("trigger_rate", c["skill_injection"]["trigger_rate"], ks["trigger_rate"], d["trigger_rate"])
    ls = ks["latency_split"]
    lines += ["", "## Chèn skill (candidate)", "",
              f"- {ks['injected_turns']}/{ks['total_turns']} lượt; mean total_ms có chèn "
              f"{_fmt(ls['injected']['mean_total_ms'])} (n={ls['injected']['n']}) vs không chèn "
              f"{_fmt(ls['not_injected']['mean_total_ms'])} (n={ls['not_injected']['n']})"]
    for t in ks["injected"]:
        lines.append(f"- `{t['scenario_id']}#{t['call']}#turn{t['turn']}` {t['customer_text']}")
    g = rep["gate"]["result"]
    lines += ["", "## Cổng chất lượng", "", f"- Trạng thái: **{g['status']}**"]
    lines += [f"- {r}" for r in g["reasons"]]
    lines += [f"- Cải thiện: {', '.join(g['improvements']) or '—'}",
              f"- Xấu đi: {', '.join(g['regressions']) or '—'}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--control", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--md")
    ap.add_argument("--variant", default="full")
    a = ap.parse_args(argv)
    rep = build_report(Path(a.control), Path(a.candidate), Path(a.scenarios), a.variant)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = to_markdown(rep)
    if a.md:
        Path(a.md).parent.mkdir(parents=True, exist_ok=True)
        Path(a.md).write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
