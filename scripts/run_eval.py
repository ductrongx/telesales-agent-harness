"""Run the scenario set through the agent and grade the result with the BTC script.

The pieces for this already existed and nothing joined them: ``ScenarioRunner`` produces a
trace, ``dataset/btc/eval/reference_eval.py`` turns traces into metrics, and
``docs/MEMORY.md`` claimed a ``run_eval.py`` that was never written. This is that file, and
deliberately thin -- every number it reports is computed by the organisers' script, not here.

Two configurations run by default, because a single number says nothing. ``baseline`` is the
agent with ``memory=None``: the same graph, the same tools, the same prompts, no memory. It is
the only honest comparison for a memory feature, and it is the comparison the brief asks for.

What this cannot report is also the point. The grader derives repeat-question and
hallucination rates from fields ``AgentResponse`` does not carry, so those come back empty
rather than estimated; see §9 of docs/MEMORY.md.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from ecommerce_callcenter_agent.evaluation.runner import (  # noqa: E402
    RunConfig, ScenarioRunner,
)
from ecommerce_callcenter_agent.llm.client import LLMClient  # noqa: E402
from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH  # noqa: E402
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient  # noqa: E402

DEFAULT_SCENARIOS = ROOT / "dataset" / "btc" / "test_set" / "public_sample"
GRADER = ROOT / "dataset" / "btc" / "eval" / "reference_eval.py"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenarios", default=str(DEFAULT_SCENARIOS),
                        help="thư mục kịch bản (mặc định: public_sample)")
    parser.add_argument("--out", default=str(ROOT / "runs"),
                        help="nơi ghi trace và report")
    parser.add_argument("--label", default=None,
                        help="tên lần chạy; mặc định là dấu thời gian UTC")
    parser.add_argument("--configs", default="baseline,memory",
                        help="cấu hình cần chạy, phân tách bằng dấu phẩy")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--turn-timeout", type=float, default=60.0)
    parser.add_argument("--no-grade", action="store_true",
                        help="chỉ sinh trace, không gọi script chấm của BTC")
    return parser.parse_args(argv)


async def run_config(name: str, args, crm, out_dir: Path) -> dict:
    """One configuration over every scenario, into its own trace file."""
    trace = out_dir / f"{name}.jsonl"
    config = RunConfig(
        name=name,
        # A callable, not an instance: a model that remembered the previous scenario would be
        # a second memory, and the comparison would be measuring that too.
        client_factory=LLMClient,
        crm_factory=lambda: crm,
        model=args.model,
        with_memory=(name != "baseline"),
        db_dir=out_dir / f"{name}-memory",
        turn_timeout=args.turn_timeout,
    )
    report = await ScenarioRunner(config, run_id=name).run(args.scenarios, trace)
    return {"config": name, "trace": str(trace), "scenarios": report.scenarios,
            "rows": report.rows, "turns_failed": report.turns_failed,
            "failures": report.failures[:10]}


def grade(scenarios: str, traces: dict[str, Path], out_dir: Path) -> Path | None:
    """Hand the traces to the organisers' script and keep its report.

    Run as a subprocess on purpose. Importing it would let this file's state leak into a
    number that has to be reproducible by anyone with the same traces and that script.
    """
    full = traces.get("memory") or next(iter(traces.values()), None)
    if full is None:
        return None
    report = out_dir / "report.json"
    command = [sys.executable, str(GRADER), "--scenarios", scenarios,
               "--trace", str(full), "--out", str(report)]
    if "baseline" in traces and traces["baseline"] != full:
        command += ["--baseline", str(traces["baseline"])]
    print("\n$ " + " ".join(command), flush=True)
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    print(result.stdout)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        return None
    return report if report.exists() else None


async def main(argv=None) -> int:
    args = parse_args(argv)
    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    label = args.label or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out) / label
    out_dir.mkdir(parents=True, exist_ok=True)

    names = [name.strip() for name in args.configs.split(",") if name.strip()]
    try:
        LLMClient()
    except KeyError as error:
        # The router names the variable it wants. Saying which one beats a raw KeyError
        # standing in for "you have no .env".
        print(f"Thiếu biến môi trường: {error.args[0]}\n"
              f"File .env được đọc từ: {DEFAULT_CONFIG_PATH.parents[1] / '.env'}",
              file=sys.stderr)
        return 2

    summaries = []
    async with AsyncExitStack() as resources:
        crm = CommerceMCPClient.from_config(DEFAULT_CONFIG_PATH.parent / "mcp.json")
        await resources.enter_async_context(crm)
        for name in names:
            print(f"\n=== {name} ===", flush=True)
            summaries.append(await run_config(name, args, crm, out_dir))
            last = summaries[-1]
            print(f"{last['scenarios']} kịch bản, {last['rows']} dòng trace, "
                  f"{last['turns_failed']} lượt lỗi")

    traces = {s["config"]: Path(s["trace"]) for s in summaries}
    report = None if args.no_grade else grade(args.scenarios, traces, out_dir)
    (out_dir / "run.json").write_text(json.dumps({
        "label": label, "scenarios": args.scenarios, "model": args.model,
        "configs": summaries, "report": str(report) if report else None,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nKết quả: {out_dir}")
    # A failed turn is a result, not a crash: the trace and the report still describe what
    # happened, and hiding it behind a non-zero exit would lose them.
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
