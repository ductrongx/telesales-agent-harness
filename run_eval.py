"""Run baseline/full and export validated BTC traces. This command does not grade them.

    uv run python run_eval.py --scenarios dataset/btc/test_set/public_sample --out runs/new-run

Run evals/reference_eval.py separately to grade the exported JSONL files.
Extraction uses rules only; model credentials are needed for the agent itself.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import sys
from pathlib import Path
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
from ecommerce_callcenter_agent.evaluation.semantic_invariant import (
    INCOMPLETE, PRECONDITION_FAILED, SemanticPreconditionError, SemanticReport,
    postflight,
    preflight, provenance, semantic_required, verdict,
)
from ecommerce_callcenter_agent.evaluation.scenarios import load_scenarios
from ecommerce_callcenter_agent.evaluation.speech_rules import extractor_fingerprint
from ecommerce_callcenter_agent.evaluation.validation import validate_evaluation



#: Every scenario store the run opened, so postflight can count what its semantic queues
#: ended up holding. Module level because the manifest is assembled outside ``run_both``.
_RUNNER_STORES: list = []

#: Continuity calls that ran before their memory had synced. A freshness failure, not
#: an agent failure, and reported as its own thing so the two are never merged.
_FRESHNESS: list = []
_SEMANTIC_REFS: list = []

#: One per invocation. Recorded in the manifest, and part of every Mem0 namespace, so a
#: report can prove the memories it found belong to the run it is describing.
_RUN_NONCE = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _probe_services(args):
    """Build services the way the run will, to prove the gateway before any turn.

    A throwaway in-memory store: the point is the gateway, and creating one of the real
    scenario databases here would make the run refuse its own output directory.
    """
    from ecommerce_callcenter_agent.agent.memory import MemoryServices
    from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

    store = SqliteMemoryStore(":memory:")
    store.migrate()
    return MemoryServices.with_mem0(store, collection=f"preflight_{_RUN_NONCE}")


async def _warm_up(rag, model: str, console) -> None:
    """Load what the first scenario would otherwise pay for, before any turn is timed.

    The first policy search loads the embedding model (20-50 s), which showed up as one
    50-second turn in a trace and as a maximum nobody could use. BTC's latency guide drops
    the first three turns as warm-up; the grader here does not, so the loading happens first,
    outside the trace. Shared with the API (``agent.warmup``).
    """
    from ecommerce_callcenter_agent.agent.warmup import warm_up
    from ecommerce_callcenter_agent.llm.client import LLMClient

    report = await warm_up(rag, LLMClient(), model)
    console.print(Text(f"warm-up: rag {report['rag_s']:.1f} s (ok={report.get('rag_ok')}), "
                       f"llm {report['llm_s']:.1f} s"))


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
                    model=args.model, with_memory=with_memory, stream_ttft=args.stream,
                    db_dir=out / "memory" / name, turn_timeout=args.turn_timeout,
                    on_progress=on_progress, crm_fixtures=True,
                    crm_pool=pool if len(pool) > 1 else None)
                runner = ScenarioRunner(config, run_id=args.run_id,
                                        run_nonce=_RUN_NONCE)
                result = await runner.run(args.scenarios, out / f"{name}.jsonl")
                runner_stores = runner._stores
                _FRESHNESS.extend(runner.semantic_freshness)
                _SEMANTIC_REFS.extend(runner.semantic_refs)
            _RUNNER_STORES.extend(runner_stores)
            runs[name] = {
                "trace": str(result.trace_path), "rows": result.rows,
                "scenarios": result.scenarios, "turns_failed": result.turns_failed,
                "failures": result.failures,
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
        "model_resolved": deployed_model(),
        "policy_mode": os.environ.get(POLICY_MODE_ENV, DEFAULT_POLICY_MODE),
        "policy_top_k": 5,
        "policy_budget_tokens": POLICY_BUDGET_TOKENS,
        "brief_budget_tokens": BRIEF_BUDGET_TOKENS,
        "policy_index": index,
        # Which v2 latency switches this run used, so two runs can be compared knowingly.
        "flags": {name: os.environ.get(name) for name in (
            "SUDO_REWRITE_POLICY", "SUDO_PREFETCH", "SUDO_EXTRACT_CONCURRENT")},
        # Recorded because a run that silently lacked semantic memory produced numbers
        # indistinguishable from one that had it. ``source`` is the checkout actually
        # imported, which an editable install in a shared venv can quietly make wrong.
        "semantic_memory": {
            "runtime": os.environ.get("SUDO_MEM0_RUNTIME", "0"),
            "transport": os.environ.get("SUDO_MEM0_TRANSPORT", "auto"),
            "service_token_present": bool(os.environ.get("MEM0_SERVICE_TOKEN")),
        },
        # Via a submodule: the top-level package is a namespace package, whose
        # ``__file__`` is None, so asking it where it lives answers nothing.
        "source": str(Path(
            __import__("ecommerce_callcenter_agent.memory.outbox",
                       fromlist=["outbox"]).__file__).parents[3]),
        "differs_between_arms": ["with_memory"],
    }


def main(argv=None) -> int:
    # Windows consoles default to cp1252: Vietnamese progress lines would print as escapes.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", default="dataset/btc/test_set/public_sample")
    parser.add_argument("--out", default="runs/btc-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--mcp-config", type=Path, default=REPO_ROOT / "configs/mcp.json")
    parser.add_argument("--turn-timeout", type=float, default=120.0)
    parser.add_argument("--stream", action=argparse.BooleanOptionalAction, default=False,
                        help="stream the orchestrator call to time the first word (TTFT); default off")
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
    args = parser.parse_args(argv)
    if args.config:
        args.configs = [args.config]
    # BTC form: `--out trace.jsonl`. The trace lands at that path; the manifest, memory
    # databases and annotations go to a sibling `<name>.run/` directory.
    trace_file = Path(args.out) if args.out.endswith(".jsonl") else None
    if trace_file is not None:
        if len(args.configs) != 1:
            parser.error("--out <file>.jsonl needs exactly one arm: pass --config")
        args.out = str(trace_file.with_suffix(".run"))
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")
    # Before the manifest reads the index hash, so a fresh clone records the index it ran on.
    from ecommerce_callcenter_agent.rag.ingestion import ensure_policy_index
    ensure_policy_index()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "run.json").exists():
        parser.error(f"Output already contains run.json: {out}; choose a new directory")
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
            "Non-streaming: ttft_ms equals measured total_ms; ttfa_ms is not measured.",
            "Call brief timing measures separate brief construction, not full identity-to-UI latency.",
        ],
    }
    # Declared before the try so a precondition failure still reports a semantic block,
    # rather than crashing while assembling the manifest that explains it.
    semantic = SemanticReport(required=semantic_required())
    try:
        # Before the first turn: the code is the code, and the gateway authenticates.
        # Both are checked by building them, because the switch being set is exactly
        # what the run that measured nothing already had.
        manifest["conditions"].update(provenance())
        semantic = preflight(lambda: _probe_services(args),
                             arms=list(args.configs))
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
    except SemanticPreconditionError as error:
        # Distinct from a crash: the turns never ran, and the reason is a precondition
        # this run could not honour rather than a failure inside it.
        manifest["status"] = PRECONDITION_FAILED
        manifest["error"] = str(error)
    except Exception as error:
        manifest["error"] = f"{type(error).__name__}: {error}"
    manifest["conditions"]["semantic_memory"].update(
        postflight(_RUNNER_STORES, semantic).as_dict())
    manifest["conditions"]["semantic_memory"]["freshness_failures"] = _FRESHNESS[:20]
    # Per call, so a reader can follow one memory id across the supersedes rather than
    # taking the end state on trust: an update and a delete-and-add end identically.
    manifest["conditions"]["semantic_memory"]["ref_timeline"] = _SEMANTIC_REFS[:40]
    if _FRESHNESS and manifest["status"] == "completed":
        # A call that was supposed to remember ran before its memory existed. The trace
        # still diagnoses, but its carry-over cannot be read as the agent's doing.
        manifest["status"] = INCOMPLETE
    manifest["status"] = verdict(semantic, manifest["status"])
    if manifest["status"] != "completed":
        # Semantic verdicts can downgrade an otherwise clean export after postflight;
        # preserve an underlying failure when present, otherwise explain the downgrade.
        manifest.setdefault(
            "error",
            f"Run status: {manifest['status']}; see conditions.semantic_memory "
            "and validation_errors for diagnostics.",
        )
    (out / "run.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    if manifest["status"] != "completed":
        print("Trace export failed: " + manifest["error"])
        print(f"Diagnostic artifacts: {out}")
        return 1
    for name, info in manifest["runs"].items():
        if trace_file is not None:
            import shutil

            trace_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(info["trace"], trace_file)
            info["trace"] = str(trace_file)
        print(f"{name}: {info['scenarios']} scenarios, {info['rows']} turns -> {info['trace']}")
    print(f"Run manifest (not a grading report): {out / 'run.json'}")
    print("Grade separately with evals/reference_eval.py.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
