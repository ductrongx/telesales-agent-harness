"""Run the agent against BTC's standard customer simulator, over several seeds.

    python run_simulator.py --scenarios dataset/btc/test_set/public_sample --out runs/sim-01
    python run_simulator.py --scenarios <dir> --scenario-ids SAMPLE-01 SAMPLE-05 --seeds 1 2 3 --out runs/sim-02

Spec: dataset/btc/simulator/customer_simulator_spec.md. Per seed it writes a BTC trace
(gradable by evals/reference_eval.py) and, for the whole run:

    <out>/simulator_log.jsonl     spec §4 log, one line per call per seed (mandatory fields only)
    <out>/simulator_debug.jsonl   the same calls with transcript and the rules that fired
    <out>/simulator_report.json   TSR per seed, mean ± stdev, spread (≤ 10 points), outcomes
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
_SRC = str(REPO_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from ecommerce_callcenter_agent.evaluation.runner import BASELINE, FULL, RunConfig
from ecommerce_callcenter_agent.simulator.report import seed_tsr, summarize
from ecommerce_callcenter_agent.simulator.runner import SimulationRunner
from ecommerce_callcenter_agent.simulator.speaker import (
    DEFAULT_TEMPERATURE,
    CustomerSpeaker,
)

#: Spec §4: three seeds per scenario.
DEFAULT_SEEDS = (1, 2, 3)


def select_scenarios(source: Path, ids: list[str] | None, out: Path) -> Path:
    """Copy the scenarios this run uses next to its output, so the run is reproducible."""
    target = out / "scenarios"
    target.mkdir(parents=True, exist_ok=True)
    wanted = set(ids or ())
    found = set()
    for path in sorted(source.glob("*.json")):
        if path.name.startswith("_"):
            continue
        scenario_id = json.loads(path.read_text(encoding="utf-8"))["scenario_id"]
        if wanted and scenario_id not in wanted:
            continue
        found.add(scenario_id)
        shutil.copy2(path, target / path.name)
    missing = wanted - found
    if missing:
        raise SystemExit(f"Scenario ids not found in {source}: {sorted(missing)}")
    if not found:
        raise SystemExit(f"No scenarios in {source}")
    return target


async def run_seed(args, scenarios: Path, seed: int, nonce: str):
    from ecommerce_callcenter_agent.llm.client import LLMClient
    from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

    seed_dir = Path(args.out) / f"seed_{seed}"
    seed_dir.mkdir(parents=True, exist_ok=True)
    trace = seed_dir / f"{args.config}.jsonl"
    async with AsyncExitStack() as stack:
        pool = [await stack.enter_async_context(CommerceMCPClient.from_config(
            args.mcp_config, evaluation_mode=True)) for _ in range(max(1, args.workers))]
        rag = await stack.enter_async_context(CommerceMCPClient.from_config(
            args.mcp_config, server="rag"))
        commerce = pool[0]
        config = RunConfig(
            name=args.config, client_factory=LLMClient, crm_factory=lambda: commerce,
            rag_client_factory=lambda: rag, model=args.model,
            with_memory=args.config == FULL, db_dir=seed_dir / "memory",
            turn_timeout=args.turn_timeout, crm_fixtures=True,
            crm_pool=pool if len(pool) > 1 else None)
        speaker = CustomerSpeaker(LLMClient(), model=args.sim_model,
                                  temperature=args.temperature)
        runner = SimulationRunner(config, speaker=speaker, seed=seed,
                                  run_id=f"{args.run_id}-seed{seed}", run_nonce=nonce)
        result = await runner.run(scenarios, trace)
    return trace, result, runner


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", default="dataset/btc/test_set/public_sample")
    parser.add_argument("--scenario-ids", nargs="+",
                        help="only these scenarios (BTC re-runs 5 of its choosing)")
    parser.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
    parser.add_argument("--config", choices=[FULL, BASELINE], default=FULL)
    parser.add_argument("--out", default="runs/sim-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--run-id", default="sim")
    parser.add_argument("--model", default="fast", help="agent model alias")
    parser.add_argument("--sim-model", default="fast",
                        help="customer model alias (spec: same model as the agent)")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--mcp-config", type=Path, default=REPO_ROOT / "configs/mcp.json")
    parser.add_argument("--turn-timeout", type=float, default=120.0)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args(argv)

    out = Path(args.out)
    if (out / "simulator_report.json").exists():
        parser.error(f"{out} already holds a simulator run; choose a new --out")
    out.mkdir(parents=True, exist_ok=True)

    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")
    from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index
    ensure_policy_index()

    scenarios = select_scenarios(Path(args.scenarios), args.scenario_ids, out)
    nonce = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    seeds: dict[int, dict] = {}
    logs: list[dict] = []
    runs: dict[str, dict] = {}
    with (out / "simulator_log.jsonl").open("w", encoding="utf-8") as log_file, \
            (out / "simulator_debug.jsonl").open("w", encoding="utf-8") as debug_file:
        for seed in args.seeds:
            print(f"[seed {seed}] running {args.config} ...", file=sys.stderr)
            trace, result, runner = asyncio.run(run_seed(args, scenarios, seed, nonce))
            for call_log in runner.call_logs:
                logs.append(call_log.to_json())
                log_file.write(json.dumps(call_log.to_json(), ensure_ascii=False) + "\n")
            for entry in runner.debug_logs:
                debug_file.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log_file.flush()
            debug_file.flush()
            seeds[seed] = seed_tsr(scenarios, trace)
            runs[str(seed)] = {"trace": str(trace), "rows": result.rows,
                               "turns_failed": result.turns_failed, "failures": result.failures}
            print(f"[seed {seed}] TSR = {seeds[seed]['tsr']}", file=sys.stderr)

    report = {
        "spec": "dataset/btc/simulator/customer_simulator_spec.md",
        "config": args.config, "agent_model": args.model, "simulator_model": args.sim_model,
        "temperature": args.temperature, "seeds": args.seeds,
        "scenarios": sorted(p.stem for p in scenarios.glob("*.json")),
        **summarize(seeds, logs),
        "per_seed": {str(s): {k: v for k, v in r.items() if k != "failures"} | {"failures": r["failures"][:20]}
                     for s, r in seeds.items()},
        "runs": runs,
    }
    (out / "simulator_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tsr = report["tsr"]
    print(f"TSR per seed: {tsr['per_seed']}  mean={tsr['mean']}  stdev={tsr['stdev']}  "
          f"spread={tsr['spread']}  (≤10: {tsr['meets_spread_le_10']})")
    print(f"Outcomes: {report['simulator']['outcome']}  ended_by: {report['simulator']['ended_by']}")
    print(f"Report: {out / 'simulator_report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
