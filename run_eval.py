"""Evaluation entry point: run the scenarios twice and grade both traces.

    python run_eval.py --scenarios dataset/btc/test_set/public_sample --out runs

Writes ``runs/full.jsonl`` and ``runs/baseline_no_memory.jsonl`` in the organisers' trace
format, then grades them with ``evals/reference_eval.py`` — their script, loaded by path, not a
reimplementation, so the numbers are reproducible by whoever checks them.

Two metrics come back as ``null`` and the report says why rather than printing a figure:
``repeat_question_rate`` and ``hallucination_rate`` both need a per-turn classification of the
agent's own Vietnamese that the agent does not emit. Filling them with pattern matching would
not be conservative in a harmless direction — RQR counts redundant questions against total
questions, so a detector that misses questions reports a better score than the run earned.

Running this needs model credentials. Without them every turn fails and the report says so in
``turns_failed`` instead of quietly producing a trace of empty replies.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path
from typing import Any

from ecommerce_callcenter_agent.evaluation.runner import (
    BASELINE, FULL, RunConfig, ScenarioRunner,
)
from ecommerce_callcenter_agent.evaluation.trace import unmeasured_metrics

REPO_ROOT = Path(__file__).resolve().parent


def load_reference_eval():
    """Load the organisers' grading script by path.

    It is a script rather than a package, and it is deliberately not vendored: the numbers
    have to be reproducible with the file the organisers ship, so this reads that file.
    """
    path = REPO_ROOT / "evals" / "reference_eval.py"
    spec = importlib.util.spec_from_file_location("reference_eval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def run_both(args) -> dict[str, Any]:
    """Run both configurations over one entered commerce client.

    The imports are here rather than at module scope so ``--help`` works without a model
    configured, and so a credential problem surfaces when a run starts rather than when this
    file is read.
    """
    from ecommerce_callcenter_agent.llm.client import LLMClient
    from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

    out = Path(args.out)
    reports: dict[str, Any] = {}
    # Entered once for the whole run: the client manages a subprocess, and a fresh unentered
    # one per scenario would fail on its first tool call.
    async with CommerceMCPClient.from_config(args.mcp_config) as crm, \
            CommerceMCPClient.from_config(args.mcp_config, server="rag") as rag:
        for name, with_memory in ((FULL, True), (BASELINE, False)):
            config = RunConfig(
                name=name, client_factory=LLMClient, crm_factory=lambda: crm,
                rag_client_factory=lambda: rag,
                model=args.model, with_memory=with_memory,
                db_dir=out / "memory" / name, turn_timeout=args.turn_timeout)
            report = await ScenarioRunner(config, run_id=args.run_id).run(
                args.scenarios, out / f"{name}.jsonl")
            reports[name] = {
                "trace": str(report.trace_path), "rows": report.rows,
                "scenarios": report.scenarios, "turns_failed": report.turns_failed,
                "failures": report.failures[:20],
            }
    return reports


def grade(scenarios_dir: str, traces: dict[str, Any]) -> dict[str, Any]:
    module = load_reference_eval()
    scenarios = module.load_scenarios(scenarios_dir)
    graded: dict[str, Any] = {}
    for name, info in traces.items():
        trace = module.load_trace(info["trace"])
        graded[name] = {
            "context_carryover_rate": module.context_carryover_rate(scenarios, trace),
            "task_success_rate": module.task_success_rate(scenarios, trace),
            "guardrail_violations": module.guardrail_violations(scenarios, trace),
            "memory_checks": module.memory_checks(scenarios, trace),
            "latency": module.latency(trace),
            # Reported as null with a reason, not as a number nobody can defend.
            "repeat_question_rate": None,
            "hallucination_rate": None,
        }
    return graded


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios",
                        default="dataset/btc/test_set/public_sample",
                        help="directory of scenario JSON files")
    parser.add_argument("--out", default="runs", help="where traces and the report go")
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--mcp-config", type=Path, default=REPO_ROOT / "configs/mcp.json")
    parser.add_argument("--turn-timeout", type=float, default=120.0)
    args = parser.parse_args()

    traces = asyncio.run(run_both(args))
    report = {
        "run_id": args.run_id,
        "scenarios": args.scenarios,
        "runs": traces,
        "metrics": grade(args.scenarios, traces),
        "unmeasured": unmeasured_metrics(),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for name, metrics in report["metrics"].items():
        carry = metrics["context_carryover_rate"]
        print(f"{name:22} CCR={carry['value']}% ({carry['used']}/{carry['required']}) "
              f"TSR={metrics['task_success_rate']['value']}% "
              f"guardrail={metrics['guardrail_violations']['total']} "
              f"failed_turns={traces[name]['turns_failed']}")
    for metric, reason in report["unmeasured"].items():
        print(f"not measured: {metric} — {reason}")
    print(f"report -> {out / 'report.json'}")


if __name__ == "__main__":
    main()
