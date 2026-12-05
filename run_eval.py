"""Run baseline/full and export validated BTC traces. This command does not grade them.

    uv run python run_eval.py --scenarios dataset/btc/test_set/public_sample --out runs/new-run

Run dataset/btc/eval/reference_eval.py separately to grade the exported JSONL files.
Extraction uses rules only; model credentials are needed for the agent itself.
"""
from __future__ import annotations

import argparse
import os
import asyncio
from datetime import datetime, timezone
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from rich.console import Console
from rich.progress import (
    BarColumn, Progress, SpinnerColumn, TaskProgressColumn,
    TextColumn, TimeElapsedColumn, TimeRemainingColumn,
)
from rich.table import Column
from rich.text import Text

REPO_ROOT = Path(__file__).resolve().parent

# This checkout's own source, ahead of anything installed. The venv holds an editable
# install pointing at one working tree, so a second checkout -- a git worktree, a
# reviewer's clone -- silently ran the *other* tree's code while reporting its own
# revision. An evaluation that measures a different checkout than it names is worse than
# one that fails to start.
_SRC = str(REPO_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from ecommerce_callcenter_agent.evaluation.runner import (
    BASELINE, FULL, RunConfig, ScenarioRunner, TurnProgress,
)
from ecommerce_callcenter_agent.evaluation.scenarios import load_scenarios
from ecommerce_callcenter_agent.evaluation.speech_rules import extractor_fingerprint
from ecommerce_callcenter_agent.evaluation.validation import commerce_receipt_summary, validate_evaluation



#: One per invocation, recorded in the manifest so a report can name the run it describes.
_RUN_NONCE = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


async def _warm_up(rag, model: str, console) -> None:
    """Load what the first scenario would otherwise pay for, before any turn is timed.

    The first policy search loads the embedding model (20-50 s), which showed up as one
    50-second turn in a trace and as a maximum nobody could use. BTC's latency guide drops
    the first three turns as warm-up; the grader here does not, so the loading happens first,
    outside the trace.
    """
    import time

    from ecommerce_callcenter_agent.llm.client import LLMClient

    started = time.perf_counter()
    result = await rag.call_tool(
        "policy_search",
        {"query": "chính sách đổi trả", "source_query": "chính sách đổi trả",
         "call_date": "2026-10-15"},
        timeout=180)
    rag_s = time.perf_counter() - started
    started = time.perf_counter()
    await LLMClient().acompletion(model=model, messages=[{"role": "user", "content": "ping"}])
    llm_s = time.perf_counter() - started
    console.print(Text(f"warm-up: rag {rag_s:.1f} s (ok={result.ok}), llm {llm_s:.1f} s"))


async def run_both(args) -> dict[str, Any]:
    from ecommerce_callcenter_agent.llm.client import LLMClient
    from ecommerce_callcenter_agent.llm.usage import METER
    from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

    out = Path(args.out)
    runs = {}
    wanted = set(getattr(args, "configs", None) or (FULL, BASELINE))
    arms = [(name, memory) for name, memory in ((FULL, True), (BASELINE, False))
            if name in wanted]
    total = len(arms) * sum(len(call.turns) + 1
                            for plan in load_scenarios(args.scenarios)
                            for call in plan.calls)
    console = Console(stderr=True)
    completed = {FULL: 0, BASELINE: 0}
    failed = {FULL: 0, BASELINE: 0}
    with Progress(
        SpinnerColumn(),
        TextColumn("{task.fields[location]}", markup=False,
                   table_column=Column(max_width=48, overflow="ellipsis")),
        BarColumn(bar_width=None), TaskProgressColumn(),
        TextColumn("{task.completed:.0f}/{task.total:.0f} turn"),
        TimeElapsedColumn(), TimeRemainingColumn(),
        TextColumn("lỗi={task.fields[failed]}"),
        console=console, disable=not console.is_terminal, refresh_per_second=4,
    ) as progress:
        task = progress.add_task("Xuất trace", total=total, location="Đang khởi tạo", failed=0)

        def on_progress(event: TurnProgress) -> None:
            completed[event.config] = event.completed
            failed[event.config] = event.turns_failed
            location = f"{event.config} | {event.scenario_id}/{event.call} | turn {event.turn}"
            progress.update(task, completed=sum(completed.values()),
                            location=location, failed=sum(failed.values()))
            if not console.is_terminal and event.status == "written":
                console.print(Text(
                    f"[{sum(completed.values())}/{total}] {location} | lỗi={sum(failed.values())}"))

        # Separate commerce state per configuration. Both use the same model and prompts.
        for name, with_memory in arms:
            # Per configuration, so the two arms' costs are separable. The meter counts
            # the provider's own usage figures, not a tokenizer's estimate of them.
            METER.reset()
            location = f"{name} | đang kết nối commerce"
            progress.update(task, location=location)
            if not console.is_terminal:
                console.print(Text(location))
            from contextlib import AsyncExitStack

            async with AsyncExitStack() as stack:
                # One commerce server per concurrent scenario (its fixture state is reset per
                # scenario); one policy server for all, since it is stateless and holds the
                # embedding model, the only large thing in memory.
                pool = [await stack.enter_async_context(CommerceMCPClient.from_config(
                    args.mcp_config, evaluation_mode=True))
                    for _ in range(max(1, args.workers))]
                rag = await stack.enter_async_context(CommerceMCPClient.from_config(
                    args.mcp_config, server="rag"))
                if not getattr(args, "no_warmup", False):
                    await _warm_up(rag, args.model, console)
                commerce = pool[0]
                config = RunConfig(
                    name=name, client_factory=LLMClient, crm_factory=lambda: commerce,
                    rag_client_factory=lambda: rag,
                    model=args.model, with_memory=with_memory,
                    db_dir=out / "memory" / name, turn_timeout=args.turn_timeout,
                    on_progress=on_progress, crm_fixtures=True,
                    crm_pool=pool if len(pool) > 1 else None)
                runner = ScenarioRunner(config, run_id=args.run_id,
                                        run_nonce=_RUN_NONCE)
                result = await runner.run(args.scenarios, out / f"{name}.jsonl")
            runs[name] = {
                "trace": str(result.trace_path), "rows": result.rows,
                "scenarios": result.scenarios, "turns_failed": result.turns_failed,
                "failures": result.failures,
                "commerce_receipts": commerce_receipt_summary(result.trace_path),
                "usage": METER.snapshot(),
            }
    return runs


def _conditions(args) -> dict:
    """The experiment's fixed conditions, read from the artifacts themselves.

    Read rather than declared: a manifest that states the policy index hash by repeating
    a constant proves nothing about which index the run actually used.
    """
    import os

    from ecommerce_callcenter_agent.agent.brief import (
        BRIEF_BUDGET_TOKENS, deployed_model,
    )
    from ecommerce_callcenter_agent.agent.policy_budget import POLICY_BUDGET_TOKENS
    from ecommerce_callcenter_agent.agent.nodes.retrieval import (
        DEFAULT_POLICY_MODE, POLICY_MODE_ENV, _POLICY_INDEX,
    )

    index = {"path": str(_POLICY_INDEX), "exists": _POLICY_INDEX.exists()}
    if _POLICY_INDEX.exists():
        payload = json.loads(_POLICY_INDEX.read_text(encoding="utf-8"))
        built = payload.get("manifest") or payload
        index["corpus_sha256"] = built.get("corpus_sha256")
        index["chunk_count"] = built.get("chunk_count")
        index["parser_version"] = built.get("parser_version")
    return {
        "model_alias": args.model,
        "workers": getattr(args, "workers", 1),
        "langsmith_tracing": getattr(args, "langsmith", False),
        "model_resolved": deployed_model(),
        "policy_mode": os.environ.get(POLICY_MODE_ENV, DEFAULT_POLICY_MODE),
        "policy_top_k": 5,
        "policy_budget_tokens": POLICY_BUDGET_TOKENS,
        "brief_budget_tokens": BRIEF_BUDGET_TOKENS,
        "policy_index": index,
        # The checkout actually imported, which an editable install in a shared venv can
        # quietly make wrong. Via a submodule: the top-level package is a namespace package.
        "source": str(Path(
            __import__("ecommerce_callcenter_agent.agent.runtime",
                       fromlist=["runtime"]).__file__).parents[3]),
        "differs_between_arms": ["with_memory"],
        # BTC's latency guide (dataset/btc/eval/huong-dan-do-latency.md, rule 4) asks for
        # the hardware, model, API provider and time of each run.
        "environment": _environment(deployed_model()),
        # M1 runs one session at a time. With more workers the scenarios share the API and
        # the CPU, so latency reads higher than BTC would measure; the quality metrics are
        # not affected.
        "latency_comparable_to_btc_m1": getattr(args, "workers", 1) == 1,
    }


def _environment(model: str) -> dict:
    """Hardware, OS, model and provider of this run, and when it started (UTC)."""
    import os
    import platform

    return {
        "started_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or None,
        "logical_cpus": os.cpu_count(),
        "ram_gb": _ram_gb(),
        "model": model,
        "provider": model.split("/", 1)[0] if model and "/" in model else None,
    }


def _ram_gb() -> float | None:
    """Physical memory in GB, or None where it cannot be read without extra packages."""
    try:
        import psutil  # type: ignore[import-not-found]

        return round(psutil.virtual_memory().total / 2**30, 1)
    except Exception:  # noqa: BLE001 - optional dependency
        pass
    try:
        import ctypes

        class _Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                        ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                        ("page_total", ctypes.c_ulonglong), ("page_avail", ctypes.c_ulonglong),
                        ("virtual_total", ctypes.c_ulonglong), ("virtual_avail", ctypes.c_ulonglong),
                        ("extended", ctypes.c_ulonglong)]

        status = _Status()
        status.length = ctypes.sizeof(_Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return round(status.total / 2**30, 1)
    except Exception:  # noqa: BLE001 - not Windows, or the call failed
        pass
    try:
        import os

        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except Exception:  # noqa: BLE001
        return None


def _draw_sample(source: Path, n: int, seed: int, target: Path) -> dict:
    """Copy ``n`` scenarios chosen at random (with ``seed``) from ``source`` to ``target``.

    Files starting with "_" are not scenarios (the reference grader skips them too). Asking
    for more than there are takes them all. The chosen files are copied, not linked, so the
    sample stays gradeable with ``evals/reference_eval.py --scenarios <target>``.
    """
    import random

    pool = sorted(path for path in source.glob("*.json") if not path.name.startswith("_"))
    if not pool:
        raise SystemExit(f"--sample: no scenario files in {source}")
    chosen = sorted(random.Random(seed).sample(pool, min(n, len(pool))))
    target.mkdir(parents=True, exist_ok=True)
    for path in chosen:
        shutil.copy2(path, target / path.name)
    return {"source": str(source), "requested": n, "seed": seed, "pool_size": len(pool),
            "chosen": [path.stem for path in chosen]}


def main(argv=None) -> int:
    # Windows consoles default to cp1252: Vietnamese progress lines would print as escapes.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", default="dataset/btc/test_set/public_sample")
    parser.add_argument("--out", default="runs/btc-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
                        help="output directory, or a .jsonl file for a single BTC trace")
    parser.add_argument("--keep-run-artifacts", action="store_true",
                        help="with --out <file>.jsonl, also save diagnostics in <file>.run/")
    parser.add_argument("--langsmith", action="store_true",
                        help="enable LangSmith tracing (requires LANGSMITH_API_KEY)")
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--mcp-config", type=Path, default=REPO_ROOT / "configs/mcp.json")
    parser.add_argument("--turn-timeout", type=float, default=120.0)
    parser.add_argument("--no-warmup", action="store_true",
                        help="do not load the RAG model and warm the LLM before timing (old behaviour)")
    # A diagnostic ablation compares one arm against an earlier run of the same arm, and
    # paying for the other arm again would buy nothing.
    arms = parser.add_mutually_exclusive_group()
    arms.add_argument("--configs", nargs="+", choices=[FULL, BASELINE],
                      default=[FULL, BASELINE],
                      help="which arms to run (default: both)")
    # The form BTC's cross-grading runs (dataset/btc/README.md): one arm, and --out names
    # the trace file itself rather than a directory.
    arms.add_argument("--config", choices=[FULL, BASELINE],
                      help="run one arm; with --out <file>.jsonl the trace is written there")
    parser.add_argument("--workers", type=int, default=1,
                        help="scenarios run concurrently per arm, each with its own commerce "
                             "server (default 1: one after another)")
    parser.add_argument("--sample", type=int, default=None,
                        help="run N scenarios drawn at random from --scenarios; the chosen "
                             "files are saved with the run artifacts for grading")
    parser.add_argument("--seed", type=int, default=0,
                        help="random seed for --sample, so a sample can be drawn again")
    args = parser.parse_args(argv)
    if args.sample is not None and args.sample <= 0:
        parser.error("--sample must be a positive number")
    if args.config:
        args.configs = [args.config]
    out = Path(args.out)
    if not args.out.endswith(".jsonl"):
        return _evaluate(args, parser, out)
    if len(args.configs) != 1:
        parser.error("--out <file>.jsonl needs exactly one arm: pass --config")
    if out.exists():
        parser.error(f"Output trace already exists: {out}; choose a new file")
    if args.keep_run_artifacts or args.sample is not None:
        return _evaluate(args, parser, out.with_suffix(".run"), trace_file=out)

    # Keep temporary files on the same filesystem so the validated trace can be
    # moved into place in one operation, including on Windows.
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".btc-eval-") as scratch:
        return _evaluate(args, parser, Path(scratch), trace_file=out, keep_artifacts=False)


def _evaluate(args: argparse.Namespace, parser: argparse.ArgumentParser, out: Path, *,
              trace_file: Path | None = None, keep_artifacts: bool = True) -> int:
    args.out = str(out)
    from dotenv import load_dotenv
    from langsmith import tracing_context

    load_dotenv(REPO_ROOT / ".env")
    if args.langsmith and not os.environ.get("LANGSMITH_API_KEY", "").strip():
        parser.error("--langsmith requires LANGSMITH_API_KEY")
    # The brief's token budget is counted with the tokenizer of the model the run uses.
    os.environ["AGENT_MODEL_ALIAS"] = args.model
    # Before the manifest reads the index hash, so a fresh clone records the index it ran on.
    from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index
    ensure_policy_index()
    out.mkdir(parents=True, exist_ok=True)
    if (out / "run.json").exists():
        parser.error(f"Output already contains run.json: {out}; choose a new directory")
    sample = None
    if args.sample is not None:
        sample = _draw_sample(Path(args.scenarios), args.sample, args.seed, out / "sample_scenarios")
        args.scenarios = str(out / "sample_scenarios")
    manifest = {
        "run_id": args.run_id, "run_nonce": _RUN_NONCE,
        "scenarios": str(args.scenarios), "model": args.model,
        "status": "failed", "runs": {},
        # Version and content hash of the question/claim extractor, so a grader can check
        # that both arms -- and any rescoring -- used exactly the same rules.
        "extraction": {**extractor_fingerprint(),
                       "extra_llm_calls": 0, "evidence": "*.annotations.jsonl"},
        # Everything that must be identical between the two arms, recorded so a later run
        # can be shown to be comparable rather than assumed to be. The arms differ in
        # exactly one field: with_memory.
        "conditions": _conditions(args),
        "limitations": [
            "Rule extraction is not exhaustive natural-language understanding; audit evidence manually.",
            "TTFT measures the first generated token or equals total_ms without streaming.",
            "TTFA is not measured.",
            "Call brief timing measures the runtime from identity resolution to a constructed brief; UI rendering is excluded.",
        ],
    }
    if sample is not None:
        # Which scenarios a sampled run used, so the same draw can be graded and repeated.
        manifest["sample"] = sample
    if args.workers > 1:
        manifest["limitations"].append(
            f"Latency measured with {args.workers} concurrent sessions; BTC M1 is one. Report "
            "latency from a --workers 1 run (scripts/eval/latency_report.py).")
    try:
        with tracing_context(enabled=args.langsmith):
            manifest["runs"] = asyncio.run(run_both(args))
        errors = []
        for name, info in manifest["runs"].items():
            issues = validate_evaluation(args.scenarios, info["trace"], config=name)
            if info["turns_failed"]:
                issues.append(f"{info['turns_failed']} agent turns failed")
            info["validation_errors"] = issues
            errors.extend(f"{name}: {issue}" for issue in issues)
        if errors:
            raise ValueError("; ".join(errors))
        manifest["status"] = "completed"
    except Exception as error:
        manifest["error"] = f"{type(error).__name__}: {error}"
    if keep_artifacts:
        (out / "run.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    if manifest["status"] != "completed":
        print("Trace export failed: " + manifest["error"])
        if keep_artifacts:
            print(f"Diagnostic artifacts: {out}")
        else:
            print("Use --keep-run-artifacts to save diagnostics on retry.")
        return 1
    for name, info in manifest["runs"].items():
        if trace_file is not None:
            if keep_artifacts:
                shutil.copyfile(info["trace"], trace_file)
            else:
                Path(info["trace"]).replace(trace_file)
            info["trace"] = str(trace_file)
        print(f"{name}: {info['scenarios']} scenarios, {info['rows']} turns -> {info['trace']}")
    if keep_artifacts:
        print(f"Run manifest: {out / 'run.json'}")
    print("Grade separately with python -X utf8 dataset/btc/eval/reference_eval.py.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
