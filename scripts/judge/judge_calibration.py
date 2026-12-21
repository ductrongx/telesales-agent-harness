#!/usr/bin/env python
"""Calibrate the semantic judge: what can be measured without a human labeller, and what cannot.

    .\\.venv\\Scripts\\python.exe scripts/judge/judge_calibration.py --results runs/x/semantic_judge/judge_results.jsonl
    .\\.venv\\Scripts\\python.exe scripts/judge/judge_calibration.py --results A B --repeat-run-dir runs/x --repeat 2

Three things this measures from artifacts alone:

* **Evidence validity** -- the share of model findings whose citations exist in the trace.
  Validation already drops the rest, so this is a measurement of the model, not of a leak.
* **Status discipline** -- how often a criterion is scored, gated as not applicable, or
  declared short of evidence, per criterion. A judge that never says
  ``insufficient_evidence`` is a judge that guesses.
* **Self-consistency** -- the same journey judged twice with the cache off: do the scores
  and the attributed causes come out the same? Disagreement with itself bounds how much
  weight any single score can carry.

What it deliberately does **not** claim: finding precision and attribution accuracy. Both
need a human-labelled trace set, and reporting a number for them from the judge's own output
would be the judge grading itself. Those stay unmeasured until labels exist.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def _load(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]


def evidence_validity(results: list[dict]) -> dict[str, Any]:
    kept = sum(len(row.get("findings") or []) for row in results)
    rejected = sum(len(row.get("rejected") or []) for row in results)
    rule = sum(1 for row in results for finding in row.get("findings") or []
               if str(finding.get("finding_id", "")).startswith("sjr_"))
    model_kept = kept - rule
    total = model_kept + rejected
    return {
        "model_findings_offered": total,
        "model_findings_with_valid_evidence": model_kept,
        "model_findings_rejected": rejected,
        "evidence_validity": round(model_kept / total, 4) if total else None,
        "rule_findings": rule,
        "findings_kept_total": kept,
    }


def status_discipline(results: list[dict]) -> dict[str, Any]:
    per_criterion: dict[str, Counter] = defaultdict(Counter)
    for row in results:
        for entry in row.get("criteria") or []:
            per_criterion[entry["criterion_id"]][entry["status"]] += 1
    overall: Counter = Counter()
    for counts in per_criterion.values():
        overall.update(counts)
    return {"per_criterion": {key: dict(value) for key, value in sorted(per_criterion.items())},
            "overall": dict(overall)}


def attribution_mix(results: list[dict]) -> dict[str, Any]:
    causes: Counter = Counter()
    confirmation: Counter = Counter()
    harness = 0
    for row in results:
        for finding in row.get("findings") or []:
            causes[finding["cause"]] += 1
            confirmation[finding["confirmation"]] += 1
            if finding["routing"] == "diagnostics":
                harness += 1
    total = sum(causes.values())
    return {"causes": dict(causes), "confirmation": dict(confirmation),
            "harness_share": round(harness / total, 4) if total else None}


def self_consistency(run_dir: str | Path, *, variant: str, repeat: int,
                     scenarios: str | None = None, limit: int | None = None,
                     temperature: float | None = None,
                     vary_seed: bool = False) -> dict[str, Any]:
    """Judge the same journeys ``repeat`` times with the cache off and compare.

    At the production setting (temperature 0, fixed seed) this mostly measures that the
    provider is deterministic, which is worth knowing but bounds nothing about robustness.
    Pass ``temperature`` and ``vary_seed`` to measure how much the verdict actually moves
    when the sampling does.
    """
    from ecommerce_callcenter_agent.evaluation.semantic_judge import evaluator as EV
    from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA
    from ecommerce_callcenter_agent.evaluation.semantic_judge.rubric import load_rubric

    rubric = load_rubric()
    base = EV.JudgeOptions.from_rubric(rubric)
    overrides: dict[str, Any] = {"use_cache": False}
    if temperature is not None:
        overrides["temperature"] = temperature
    journeys = TA.load_journeys(run_dir, variant=variant, scenarios=scenarios)
    if limit:
        journeys = journeys[:limit]
    client = EV.default_client()
    cache = EV.ResultCache(Path(run_dir) / "semantic_judge" / "cache", enabled=False)
    passes: list[list[dict]] = []
    for attempt in range(repeat):
        print(f"[consistency] pass {attempt + 1}/{repeat}", file=sys.stderr)
        pass_overrides = dict(overrides)
        if vary_seed:
            pass_overrides["seed"] = 1000 + attempt
        options = EV.JudgeOptions(**{**base.__dict__, **pass_overrides})
        passes.append([EV.judge_journey(client=client, rubric=rubric, journey=journey,
                                        options=options, cache=cache)
                       for journey in journeys])

    scores: dict[tuple[str, str], list[int | None]] = defaultdict(list)
    statuses: dict[tuple[str, str], list[str]] = defaultdict(list)
    for run in passes:
        for row in run:
            for entry in row.get("criteria") or []:
                key = (row["journey_id"], entry["criterion_id"])
                scores[key].append(entry["score"])
                statuses[key].append(entry["status"])
    exact = [key for key, values in scores.items() if len(set(values)) == 1]
    within_one = [key for key, values in scores.items()
                  if all(value is not None for value in values)
                  and max(values) - min(values) <= 1]
    scored = [key for key, values in scores.items()
              if all(value is not None for value in values)]
    deltas = [max(values) - min(values) for key, values in scores.items() if key in scored]
    return {
        "passes": repeat,
        "temperature": temperature if temperature is not None else base.temperature,
        "seed_varied": vary_seed,
        "pairs": len(scores),
        "status_agreement": round(
            sum(1 for values in statuses.values() if len(set(values)) == 1) / len(statuses), 4)
        if statuses else None,
        "exact_score_agreement": round(len(exact) / len(scores), 4) if scores else None,
        "within_one_point": round(len(within_one) / len(scored), 4) if scored else None,
        "mean_abs_spread": round(statistics.mean(deltas), 3) if deltas else None,
        "scored_pairs": len(scored),
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", nargs="+", required=True,
                        help="judge_results.jsonl files to measure")
    parser.add_argument("--repeat-run-dir", help="also measure self-consistency on this run")
    parser.add_argument("--variant", default="full")
    parser.add_argument("--scenarios")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--consistency-temperature", type=float,
                        help="sample the consistency passes at this temperature instead "
                             "of the production one")
    parser.add_argument("--vary-seed", action="store_true",
                        help="use a different seed per consistency pass")
    parser.add_argument("--out", help="write the report here as JSON")
    args = parser.parse_args(argv)

    results: list[dict] = []
    for path in args.results:
        results.extend(_load(path))
    report: dict[str, Any] = {
        "sources": list(args.results),
        "journeys": len(results),
        "evidence": evidence_validity(results),
        "status": status_discipline(results),
        "attribution": attribution_mix(results),
        "not_measured": {
            "finding_precision": "cần trace có nhãn của người chấm độc lập",
            "attribution_accuracy": "cần nhãn nguyên nhân do người xác minh",
        },
    }
    if args.repeat_run_dir:
        report["self_consistency"] = self_consistency(
            args.repeat_run_dir, variant=args.variant, repeat=args.repeat,
            scenarios=args.scenarios, limit=args.limit,
            temperature=args.consistency_temperature, vary_seed=args.vary_seed)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
