"""Run one C.5 round with the production agent, full memory mode, and a pinned release."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from ecommerce_callcenter_agent.evaluation.runner import FULL, RunConfig, ScenarioRunner
from ecommerce_callcenter_agent.evaluation.scenarios import load_scenarios
from ecommerce_callcenter_agent.evaluation.validation import validate_evaluation
from ecommerce_callcenter_agent.improvement.service import ImprovementService
from ecommerce_callcenter_agent.improvement.store import ImprovementStore, content_hash
from ecommerce_callcenter_agent.llm.usage import METER


def sha256_files(paths) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.name.encode("utf-8")); digest.update(b"\0")
        digest.update(path.read_bytes()); digest.update(b"\0")
    return digest.hexdigest()


def implementation_hash() -> str:
    paths = sorted((ROOT / "src").rglob("*.py")) + sorted(
        (ROOT / "src/ecommerce_callcenter_agent/skills").rglob("*.md"))
    paths += [Path(__file__).resolve(), ROOT / "evals/reference_eval.py"]
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


async def run(args, output: Path, manifest: dict) -> dict:
    from ecommerce_callcenter_agent.llm.client import LLMClient
    from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

    with ImprovementStore(args.db) as store:
        service = ImprovementService(store, args.release)
        manifest["release_id"] = service.release_id
        pinned, _ = store._release(args.release)
        manifest["release_hash"] = content_hash(pinned) if pinned else None
        if service.manifest:
            manifest["release_exemplars"] = [
                {"id": item["id"], "intent": item["intent"]}
                for item in service.manifest["exemplars"]]
        async with CommerceMCPClient.from_config(
                args.mcp_config, evaluation_mode=True) as commerce, \
                CommerceMCPClient.from_config(args.mcp_config, server="rag") as rag:
            config = RunConfig(
                name=FULL, client_factory=LLMClient, crm_factory=lambda: commerce,
                rag_client_factory=lambda: rag, model=args.model, with_memory=True,
                db_dir=output / "memory", turn_timeout=args.turn_timeout,
                crm_fixtures=True, improvement_release=args.release,
                improvement_service=service)
            report = await ScenarioRunner(config, run_id=args.run_id).run(
                args.scenarios, output / "full.jsonl")
        return {"trace": "full.jsonl", "rows": report.rows,
                "scenarios": report.scenarios, "turns_failed": report.turns_failed,
                "failures": report.failures}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--release", required=True, help="baseline or an immutable release id/version")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--db", default=os.environ.get("C5_DB_PATH", "data/improvement.sqlite3"))
    parser.add_argument("--model", default="fast")
    parser.add_argument("--mcp-config", type=Path, default=ROOT / "configs/mcp.json")
    parser.add_argument("--turn-timeout", type=float, default=120.0)
    args = parser.parse_args(argv)
    load_dotenv(ROOT / ".env", override=False)
    METER.reset()
    scenarios_path = Path(args.scenarios).resolve()
    plans = load_scenarios(scenarios_path)
    if not plans:
        parser.error("No scenarios found")
    files = [path for path in scenarios_path.glob("*.json") if not path.name.startswith("_")]
    output = Path(args.out)
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error(f"Refusing non-empty output directory: {output}")
    manifest = {
        "run_id": args.run_id, "scenarios": str(scenarios_path),
        "dataset_sha256": sha256_files(files), "n_scenarios": len(plans),
        "config": FULL, "memory_mode": "full", "release": args.release,
        "model_alias": args.model, "mcp_config_sha256": hashlib.sha256(
            args.mcp_config.read_bytes()).hexdigest(),
        "model_config_sha256": hashlib.sha256((ROOT / "configs/model.yaml").read_bytes()).hexdigest(),
        "scorer_sha256": hashlib.sha256((ROOT / "evals/reference_eval.py").read_bytes()).hexdigest(),
        "status": "failed",
        "turn_timeout": args.turn_timeout,
        "implementation_sha256": implementation_hash(),
        "git_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "runtime_settings": {key: os.environ.get(key, default) for key, default in (
            ("SUDO_SKILL_RUNTIME", "off"), ("SUDO_MEM0_RUNTIME", "0"),
            ("SUDO_MEM0_OPTIONAL", "0"), ("SUDO_MEM0_TRANSPORT", "auto"))},
    }
    try:
        report = asyncio.run(run(args, output, manifest))
        trace = output / "full.jsonl"
        errors = validate_evaluation(scenarios_path, trace, config=FULL)
        if report["turns_failed"]:
            errors.append(f"{report['turns_failed']} agent turns failed")
        report["validation_errors"] = errors
        manifest["run"] = report
        if errors:
            raise ValueError("; ".join(errors))
        manifest["status"] = "completed"
    except Exception as error:
        manifest["error"] = f"{type(error).__name__}: {error}"
    manifest["llm_usage"] = METER.snapshot()
    (output / "run.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if manifest["status"] != "completed":
        print("C.5 run failed: " + manifest["error"])
        print(f"Diagnostic artifacts: {output}")
        return 1
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    print("BTC trace: " + str(output / "full.jsonl"))
    print("Score separately with evals/reference_eval.py; C.4 run_eval.py was not used.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

