"""Run, grade and summarise a benchmark several times, with one command.

One run of a 7-scenario set moves TSR by 14 points when a single scenario flips, and the
model does not answer the same way twice. A number worth comparing is therefore a mean over
several runs with its range, graded by one fixed grader on both sides of the comparison.

    uv run python -X utf8 scripts/eval/bench.py --set btc --runs 3
    uv run python -X utf8 scripts/eval/bench.py --set public --set private --runs 2
    uv run python -X utf8 scripts/eval/bench.py --model handover --with-baseline --runs 1 \
        --set btc --set public --set private --set private_v2

``--with-baseline`` runs the memory-free arm first, grades it on its own, then grades the
full arm against it, so both rows of a set come from the same code, model and grader.

For each set and run: ``run_eval.py`` (one arm, one worker, as BTC's M1 rule asks), then
``evals/reference_eval.py`` against the set's baseline trace, then
``scripts/eval/latency_report.py``. Everything lands in ``<out>/<set>/run-<n>/``; the summary
(``<out>/summary.json`` and a printed table) names the git commit, whether the tree was dirty,
and the claim extractor's version, so two summaries are comparable only when those match.
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETS = {
    "btc": ROOT / "dataset" / "btc" / "test_set" / "public_sample",
    "public": ROOT / "dataset" / "generated" / "test_set" / "public",
    "private": ROOT / "dataset" / "generated" / "test_set" / "private",
    "private_v2": ROOT / "dataset" / "generated" / "test_set" / "private_v2",
}
#: (label, path in report["system"]) — the A.6 metrics, read from the grader's own report.
METRICS = (
    ("TSR", ("task_success_rate", "value")),
    ("TSR_hard", ("task_success_rate", "hard_cases", "value")),
    ("RQR", ("repeat_question_rate", "value")),
    ("CCR", ("context_carryover_rate", "value")),
    ("HR_price", ("hallucination_rate", "price_promo_only", "value")),
    ("HR_all", ("hallucination_rate", "value")),
    ("guardrail", ("guardrail_violations", "total")),
)
LATENCY = (("total_p50", ("total", "p50_ms")), ("total_p95", ("total", "p95_ms")),
           ("ttft_p95", ("ttft_first_token", "p95_ms")))


def _dig(data, path):
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def _python(*args: str, log: Path | None = None) -> subprocess.CompletedProcess:
    command = [sys.executable, "-X", "utf8", *args]
    if log is None:
        return subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    with log.open("w", encoding="utf-8") as stream:
        return subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)


def _usage(trace: Path, config: str) -> dict:
    """Tokens, cache and the price-table cost the run recorded for this arm."""
    manifest = trace.with_suffix(".run") / "run.json"
    try:
        usage = json.loads(manifest.read_text(encoding="utf-8"))["runs"][config]["usage"]
    except (OSError, KeyError, ValueError):
        return {}
    return {"calls": usage.get("calls"), "input_tokens": usage.get("input_tokens"),
            "cached_ratio": usage.get("cached_ratio"), "output_tokens": usage.get("output_tokens"),
            "cost_usd": usage.get("estimated_cost_usd"), "models": sorted(usage.get("by_model") or {})}


def run_once(name: str, scenarios: Path, baseline: Path, out: Path, config: str,
             model: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    trace = out / f"{config}.jsonl"
    done = _python("run_eval.py", "--scenarios", str(scenarios), "--config", config,
                   "--model", model, "--workers", "1", "--run-id", f"bench-{name}-{out.name}",
                   "--out", str(trace), "--keep-run-artifacts", log=out / f"{config}.log")
    if done.returncode != 0:
        return {"error": f"run_eval exited {done.returncode}; see {out / (config + '.log')}"}
    report_path = out / f"{config}.report.json"
    grade = ["evals/reference_eval.py", "--scenarios", str(scenarios), "--trace", str(trace),
             "--out", str(report_path)]
    if baseline.is_file() and baseline != trace:
        grade += ["--baseline", str(baseline)]
    graded = _python(*grade)
    (out / f"{config}.reference.log").write_text(graded.stdout + graded.stderr, encoding="utf-8")
    if graded.returncode != 0 or not report_path.is_file():
        return {"error": f"reference_eval exited {graded.returncode}"}
    system = json.loads(report_path.read_text(encoding="utf-8"))["system"]
    row = {label: _dig(system, path) for label, path in METRICS}
    latency = _python("scripts/eval/latency_report.py", str(trace), "--json")
    if latency.returncode == 0:
        rule = json.loads(latency.stdout).get("btc_rule_drop_first_3") or {}
        rule.setdefault("ttft_first_token", rule.get("ttft"))
        (out / f"{config}.latency.json").write_text(latency.stdout, encoding="utf-8")
        row.update({label: _dig(rule, path) for label, path in LATENCY})
    row["usage"] = _usage(trace, config)
    row["failures"] = [f"{f['scenario']}/{f['call']}" for f in
                       _dig(system, ("task_success_rate", "failures")) or []]
    return row


def _summary(rows: list[dict]) -> dict:
    out = {}
    for label in [m[0] for m in METRICS] + [m[0] for m in LATENCY]:
        values = [row[label] for row in rows if isinstance(row.get(label), (int, float))]
        if values:
            out[label] = {"mean": round(statistics.fmean(values), 1),
                          "min": min(values), "max": max(values), "n": len(values)}
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", dest="sets", action="append", choices=sorted(SETS),
                        required=True, help="repeatable")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--config", default="full", choices=["full", "baseline_no_memory"])
    parser.add_argument("--model", default="fast",
                        help="model alias from configs/model.yaml, used for every call of the run")
    parser.add_argument("--with-baseline", action="store_true",
                        help="run baseline_no_memory first and grade the full arm against it")
    parser.add_argument("--baseline-dir", type=Path, default=ROOT / "runs" / "bench",
                        help="holds <set>/base.jsonl, the baseline trace every run is graded against")
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / (
        "bench-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be at least 1")

    from ecommerce_callcenter_agent.evaluation.speech_rules import extractor_fingerprint

    manifest = {"commit": _git("rev-parse", "--short", "HEAD"),
                "dirty": bool(_git("status", "--porcelain")),
                "extractor": extractor_fingerprint().get("version"),
                "config": args.config, "model": args.model, "runs": args.runs, "sets": {}}
    arms = ["baseline_no_memory", "full"] if args.with_baseline else [args.config]
    for name in args.sets:
        result = {}
        for arm in arms:
            rows = []
            for index in range(1, args.runs + 1):
                out = args.out / name / f"run-{index}"
                baseline = (out / "baseline_no_memory.jsonl" if args.with_baseline
                            else args.baseline_dir / name / "base.jsonl")
                print(f"[{name}] {arm} run {index}/{args.runs} ...", flush=True)
                row = run_once(name, SETS[name], baseline, out, arm, args.model)
                print(f"[{name}] {arm} run {index}: {json.dumps(row, ensure_ascii=False)}",
                      flush=True)
                rows.append(row)
            result[arm] = {"runs": rows, "summary": _summary(rows)}
        manifest["sets"][name] = result
        # Written after every set, so a long run that stops keeps what it finished.
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "summary.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\ncommit {manifest['commit']}{' (dirty)' if manifest['dirty'] else ''}, "
          f"extractor {manifest['extractor']}, model {args.model}, {args.runs} run(s)")
    for name, result in manifest["sets"].items():
        for arm, arm_result in result.items():
            print(f"\n{name} / {arm}")
            for label, stats in arm_result["summary"].items():
                spread = ("" if stats["min"] == stats["max"]
                          else f"  [{stats['min']} .. {stats['max']}]")
                print(f"  {label:10} {stats['mean']:>8}{spread}")
    print(f"\n-> {args.out / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
