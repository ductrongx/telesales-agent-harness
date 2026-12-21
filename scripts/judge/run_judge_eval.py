#!/usr/bin/env python
"""Semantic LLM-as-a-judge over an existing trace, offline, with optional C.5 publishing.

    .\\.venv\\Scripts\\python.exe scripts/judge/run_judge_eval.py --run-dir runs/simulator-test
    .\\.venv\\Scripts\\python.exe scripts/judge/run_judge_eval.py --run-dir runs/sim-01 --dry-run
    .\\.venv\\Scripts\\python.exe scripts/judge/run_judge_eval.py --trace runs/sim-01/seed_1/full.jsonl \\
        --scenarios runs/sim-01/scenarios
    .\\.venv\\Scripts\\python.exe scripts/judge/run_judge_eval.py --run-dir runs/dev-01 --publish-feedback

By default it only evaluates and writes a report. ``--publish-feedback`` is the one switch
that lets a finding reach C.5, and even then nothing is approved or applied: the feedback
arrives pending, a gap arrives open, a lesson still has to pass promotion review and a human.

Reads only artifacts that already exist. It never re-runs the simulator, never touches the
organisers' reference evaluator, and adds no model call to the agent runtime.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def _utf8_console() -> None:
    # Windows consoles default to cp1252 and cannot print the report's Vietnamese.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run-dir", help="run directory of a simulator or evaluation run")
    source.add_argument("--trace", help="one trace file (needs --scenarios)")
    parser.add_argument("--scenarios", help="scenario directory, if not recorded in the run")
    parser.add_argument("--variant", default="full",
                        help="full (default) or baseline_no_memory")
    parser.add_argument("--seeds", type=int, nargs="+", help="only these simulator seeds")
    parser.add_argument("--scenario-ids", nargs="+", help="only these scenarios")
    parser.add_argument("--criteria", nargs="+", help="only these criteria, e.g. J02 J04")
    parser.add_argument("--model", help="judge model alias (default: from the rubric config)")
    parser.add_argument("--rubric", help="path to a rubric config other than the default")
    parser.add_argument("--limit", type=int, help="judge at most this many journeys")
    parser.add_argument("--concurrency", type=int, help="criteria judged in parallel")
    parser.add_argument("--max-attempts", type=int, help="attempts per model call")
    parser.add_argument("--timeout", type=float, help="per-call timeout in seconds")
    parser.add_argument("--no-cache", action="store_true",
                        help="ignore and do not write the on-disk answer cache")
    parser.add_argument("--resume", action="store_true",
                        help="keep journeys already in judge_results.jsonl, judge the rest")
    parser.add_argument("--dry-run", action="store_true",
                        help="gate decisions and call count only; never reaches a provider")
    parser.add_argument("--publish-feedback", action="store_true",
                        help="send validated findings to the existing C.5 loops")
    parser.add_argument("--c5-synthetic", action="store_true",
                        help="explicit opt-in required with --publish-feedback for synthetic traces")
    parser.add_argument("--verified-only", action="store_true",
                        help="with --publish-feedback: only rule-verified findings")
    parser.add_argument("--improvement-db",
                        help="improvement store path (default: the store's own default)")
    parser.add_argument("--out-dir",
                        help="write artifacts here instead of <run-dir>/semantic_judge")
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    args = build_parser().parse_args(argv)

    from ecommerce_callcenter_agent.evaluation.semantic_judge import evaluator as EV
    from ecommerce_callcenter_agent.evaluation.semantic_judge import report as RP
    from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA
    from ecommerce_callcenter_agent.evaluation.semantic_judge.rubric import load_rubric

    rubric = load_rubric(args.rubric) if args.rubric else load_rubric()
    options = EV.JudgeOptions.from_rubric(
        rubric, model=args.model, concurrency=args.concurrency,
        max_attempts=args.max_attempts, timeout=args.timeout)
    options = EV.JudgeOptions(
        **{**options.__dict__,
           "criteria": tuple(item.upper() for item in args.criteria) if args.criteria else None,
           "use_cache": not args.no_cache})

    if args.trace:
        if not args.scenarios:
            print("--trace needs --scenarios", file=sys.stderr)
            return 2
        journeys = TA.load_single_trace(args.trace, scenarios=args.scenarios)
        out_root = Path(args.out_dir) if args.out_dir else Path(args.trace).parent
        scenarios_dir = Path(args.scenarios)
        manifest_run = {"trace": str(args.trace), "scenarios_dir": str(args.scenarios)}
    else:
        layout = TA.describe_run(args.run_dir, variant=args.variant,
                                 scenarios=args.scenarios)
        journeys = TA.load_journeys(args.run_dir, variant=args.variant,
                                    scenarios=args.scenarios,
                                    scenario_ids=args.scenario_ids, seeds=args.seeds)
        out_root = Path(args.out_dir) if args.out_dir else Path(args.run_dir)
        scenarios_dir = layout.scenarios_dir
        manifest_run = TA.run_manifest(layout)

    if args.scenario_ids:
        wanted = set(args.scenario_ids)
        journeys = [journey for journey in journeys if journey.scenario_id in wanted]
    if args.limit:
        journeys = journeys[: args.limit]
    if not journeys:
        print("no journey matched the selection", file=sys.stderr)
        return 1

    if args.dry_run:
        plan = EV.plan(journeys, rubric, options)
        plan["run"] = manifest_run
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    if args.publish_feedback:
        from ecommerce_callcenter_agent.improvement.governance import check_synthetic_opt_in

        try:
            check_synthetic_opt_in(
                synthetic_authorized=args.c5_synthetic,
                scenarios_dir=scenarios_dir,
            )
        except ValueError as error:
            print(f"KHÔNG publish: {error}", file=sys.stderr)
            return 3

    existing = {row["journey_id"]: row for row in RP.load_results(out_root)} if args.resume else {}
    cache = EV.ResultCache(RP.cache_dir(out_root), enabled=options.use_cache)
    client = EV.default_client()

    results: list[dict] = []
    for journey in journeys:
        if journey.journey_id in existing:
            previous = existing[journey.journey_id]
            if previous.get("trace_hash") == journey.trace_hash:
                print(f"[resume] {journey.journey_id}: giữ kết quả cũ", file=sys.stderr)
                results.append(previous)
                continue
            print(f"[resume] {journey.journey_id}: trace đã đổi, chấm lại", file=sys.stderr)
        print(f"[judge] {journey.journey_id} ...", file=sys.stderr)
        results.append(EV.judge_journey(client=client, rubric=rubric, journey=journey,
                                        options=options, cache=cache))
    for journey_id, previous in existing.items():
        if journey_id not in {row["journey_id"] for row in results}:
            results.append(previous)

    RP.write_results(out_root, results)
    RP.write_findings(out_root, results)
    path, summary = RP.write_summary(out_root, results, rubric, manifest_run)
    RP.write_report(out_root, results, rubric, summary)
    RP.write_manifest(out_root, {
        **manifest_run, "rubric_version": rubric.version,
        "rubric_hash": rubric.source_hash, "prompt_version": EV.PROMPT_VERSION,
        "judge_model": options.model, "judge_parameters": options.parameters,
        "variant": args.variant, "journeys": [journey.journey_id for journey in journeys]})

    from ecommerce_callcenter_agent.improvement import judge_feedback as JF

    findings = JF.findings_from_results(results)
    diagnostics = [finding for finding in findings
                   if finding.get("cause") in JF.DIAGNOSTICS_ONLY]
    JF.write_diagnostics(RP.judge_dir(out_root) / "diagnostics.jsonl", diagnostics)

    print(f"Hành trình: {summary['journeys']}  finding: {summary['findings_total']}  "
          f"bị loại: {summary['rejected_findings']}  lỗi: {summary['errors']}")
    print(f"Nguyên nhân: {summary['findings_by_cause']}")
    print(f"Report: {RP.judge_dir(out_root) / 'judge_report.md'}")
    print(f"Summary: {path}")

    if args.publish_feedback:
        from ecommerce_callcenter_agent.improvement.store import ImprovementStore

        manifest = {"judge_model": options.model, "rubric_version": rubric.version,
                    "rubric_hash": rubric.source_hash,
                    "prompt_version": EV.PROMPT_VERSION,
                    "judged_at": results[0].get("judged_at") if results else None}
        with ImprovementStore(args.improvement_db) as store:
            store.migrate()
            publish = JF.publish_findings(
                store, findings, run_manifest=manifest, scenarios_dir=scenarios_dir,
                ledger_path=RP.judge_dir(out_root) / "published_feedback.jsonl",
                allow_unverified=not args.verified_only,
                synthetic_authorized=args.c5_synthetic,
                require_opt_in=True)
        (RP.judge_dir(out_root) / "publish_report.json").write_text(
            json.dumps(publish.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
        if publish.blocked:
            print(f"KHÔNG publish: {publish.blocked}", file=sys.stderr)
            return 3
        print(f"C.5: published={publish.published} duplicates={publish.duplicates} "
              f"diagnostics_only={publish.skipped_diagnostics} "
              f"gaps={sorted(set(publish.gaps))} lessons={sorted(set(publish.lessons))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
