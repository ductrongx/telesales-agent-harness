"""Repeatability report (spec §4–§5b): TSR per seed, mean ± deviation, and the call logs.

TSR is computed by BTC's own ``evals/reference_eval.py`` on each seed's simulated trace,
so the figure means exactly what it means on the scripted set. The simulator's outcome is
reported beside it, never in place of it.
"""
from __future__ import annotations

import importlib.util
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from ecommerce_callcenter_agent.simulator.personas import REPO_ROOT

#: Spec §5(b): the TSR spread across the three seeds must stay within 10 points.
MAX_TSR_SPREAD = 10.0


def reference_eval():
    path = REPO_ROOT / "evals" / "reference_eval.py"
    spec = importlib.util.spec_from_file_location("btc_reference_eval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def seed_tsr(scenarios_dir: Path, trace: Path) -> dict[str, Any]:
    ref = reference_eval()
    scenarios = ref.load_scenarios(str(scenarios_dir))
    tsr = ref.task_success_rate(scenarios, ref.load_trace(str(trace)))
    failed = {f["scenario"] for f in tsr["failures"]}
    graded = [sid for sid, s in scenarios.items()
              if any(c.get("success_if") for c in s["calls"].values())]
    return {"tsr": tsr["value"], "passed": tsr["passed"], "total": tsr["total"],
            "per_scenario": {sid: sid not in failed for sid in graded},
            "failures": tsr["failures"]}


def summarize(seeds: dict[int, dict[str, Any]], logs: list[dict]) -> dict[str, Any]:
    values = [r["tsr"] for r in seeds.values() if r["tsr"] is not None]
    spread = (max(values) - min(values)) if values else None
    unstable = sorted({sid for r in seeds.values() for sid in r["per_scenario"]
                       if len({s["per_scenario"].get(sid) for s in seeds.values()}) > 1})
    deductions = [max(0, log["patience_trace"][0] - min(log["patience_trace"]))
                  for log in logs if log["patience_trace"]]
    return {
        "tsr": {
            "per_seed": {str(seed): r["tsr"] for seed, r in seeds.items()},
            "mean": round(statistics.fmean(values), 1) if values else None,
            # Sample standard deviation, plus the max-min spread BTC's ≤10-point bar is
            # checked against (the stricter of the two readings of "độ lệch").
            "stdev": round(statistics.stdev(values), 1) if len(values) > 1 else 0.0,
            "spread": round(spread, 1) if spread is not None else None,
            "meets_spread_le_10": spread is not None and spread <= MAX_TSR_SPREAD,
            "scenarios_flipping_between_seeds": unstable,
        },
        "simulator": {
            "calls": len(logs),
            "outcome": dict(Counter(log["outcome"] for log in logs)),
            "ended_by": dict(Counter(log["ended_by"] for log in logs)),
            "customer_gave_up_rate": _rate(sum(1 for log in logs if log["outcome"] == "tu_choi"
                                               and log["patience_trace"]
                                               and log["patience_trace"][-1] <= 0), len(logs)),
            "timeout_rate": _rate(sum(1 for log in logs if log["outcome"] == "timeout"), len(logs)),
            "avg_customer_turns": round(statistics.fmean(l["n_turns"] for l in logs), 2) if logs else None,
            "avg_patience_lost": round(statistics.fmean(deductions), 2) if deductions else None,
        },
    }


def _rate(n: int, d: int) -> float | None:
    return round(100.0 * n / d, 1) if d else None
