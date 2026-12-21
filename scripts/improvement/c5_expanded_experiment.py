"""Freeze an expanded suite and run isolated, balanced C5 evaluation shards."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from scripts.improvement.run_c5_eval import sha256_files
from ecommerce_callcenter_agent import process_guard
from ecommerce_callcenter_agent.evaluation.validation import validate_evaluation
from evals.reference_eval import evaluate, load_scenarios, load_trace


SOURCES = (
    "dataset/btc/test_set/public_sample",
    "dataset/generated/test_set/public",
    "dataset/btc/scenarios_extended",
)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prepare(root: Path, shards: int):
    if root.exists():
        raise ValueError("Experiment root already exists; use a new name")
    suite = root / "test_set/scenarios"
    suite.mkdir(parents=True)
    entries = []
    seen = set()
    for folder in SOURCES:
        for path in sorted((ROOT / folder).glob("*.json")):
            data = read(path)
            sid = data.get("scenario_id")
            if not sid:
                continue
            if sid in seen:
                raise ValueError(f"Duplicate scenario: {sid}")
            seen.add(sid)
            raw = path.read_bytes()
            (suite / path.name).write_bytes(raw)
            entries.append({"id": sid, "file": path.name, "source": path.relative_to(ROOT).as_posix(),
                            "sha256": hashlib.sha256(raw).hexdigest(),
                            "calls": len(data["calls"]),
                            "rows": sum(len(c["customer_turns"]) + 1 for c in data["calls"].values())})
    loads = [0] * shards
    for entry in sorted(entries, key=lambda item: (-item["rows"], item["id"])):
        index = min(range(shards), key=lambda i: (loads[i], i))
        target = root / f"test_set/shard-{index:02d}" / entry["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((suite / entry["file"]).read_bytes())
        entry["shard"] = index
        loads[index] += entry["rows"]
    manifest = {"sources": SOURCES, "scenarios": len(entries),
                "calls": sum(e["calls"] for e in entries), "rows": sum(loads),
                "dataset_sha256": sha256_files(list(suite.glob("*.json"))),
                "shards": shards, "shard_rows": loads, "entries": entries}
    write(root / "suite.json", manifest)
    return manifest


def run_shard(root, name, release, db, index, timeout):
    out = root / name / f"shard-{index:02d}"
    command = [sys.executable, "-X", "utf8", str(ROOT / "scripts/improvement/run_c5_eval.py"),
               "--scenarios", str(root / f"test_set/shard-{index:02d}"),
               "--release", release, "--db", str(db), "--run-id", root.name + "-" + name,
               "--out", str(out), "--turn-timeout", str(timeout)]
    log = root / name / f"shard-{index:02d}.log"
    with log.open("w", encoding="utf-8") as stream:
        process = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
    return {"shard": index, "exit_code": process.returncode,
            "run": read(out / "run.json") if (out / "run.json").exists() else None}


def aggregate(root, name, suite, results, workers):
    if any(r["exit_code"] or not r["run"] or r["run"]["status"] != "completed" for r in results):
        raise ValueError("One or more shards failed; retain all artifacts and inspect progress.json")
    runs = [r["run"] for r in results]
    for field in ("implementation_sha256", "model_config_sha256", "mcp_config_sha256",
                  "scorer_sha256", "runtime_settings", "release_hash", "model_alias", "turn_timeout"):
        if any(run[field] != runs[0][field] for run in runs):
            raise ValueError(f"Shard condition differs: {field}")
    out = root / name
    for suffix in ("jsonl", "improvement.jsonl"):
        rows = []
        for result in results:
            path = out / f"shard-{result['shard']:02d}" / ("full." + suffix)
            rows += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        rows.sort(key=lambda row: (row["scenario_id"], row["call"], row["turn"]))
        (out / ("full." + suffix)).write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    errors = validate_evaluation(root / "test_set/scenarios", out / "full.jsonl", config="full")
    if errors:
        raise ValueError("Aggregate validation: " + "; ".join(errors[:5]))
    manifest = dict(runs[0])
    manifest.update(scenarios=str(root / "test_set/scenarios"), dataset_sha256=suite["dataset_sha256"],
                    n_scenarios=suite["scenarios"], execution_settings={"workers": workers, "shards": suite["shards"]},
                    shard_runs=[r["run"] for r in results],
                    run={"trace": "full.jsonl", "rows": suite["rows"], "scenarios": suite["scenarios"],
                         "turns_failed": 0, "failures": [], "validation_errors": errors})
    usage = {key: sum(run["llm_usage"][key] for run in runs)
             for key in ("calls", "input_tokens", "output_tokens", "estimated_cost_usd", "priced_calls")}
    usage["by_model"] = {}
    for run in runs:
        for model, values in run["llm_usage"]["by_model"].items():
            counts = usage["by_model"].setdefault(model, {key: 0 for key in values})
            for key, value in values.items():
                counts[key] += value
    manifest["llm_usage"] = usage
    write(out / "run.json", manifest)
    scenarios = load_scenarios(str(root / "test_set/scenarios"))
    write(out / "report.json", {"n_scenarios": len(scenarios), "system": evaluate(scenarios, load_trace(str(out / "full.jsonl")))})
    return {"run": manifest["run"], "usage": usage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--shards", type=int, default=6)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--turn-timeout", type=float, default=180.0)
    parser.add_argument("--name", choices=["round0", "round1"])
    parser.add_argument("--release")
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    # Each run below is a full evaluation process; none may outlive a stopped experiment.
    process_guard.install()
    root = args.root.resolve()
    if args.prepare:
        print(json.dumps(prepare(root, args.shards), ensure_ascii=True), flush=True)
        return
    if not args.name or not args.release or not args.db or not 1 <= args.workers <= 4:
        parser.error("Round requires name, release, db, and 1..4 workers")
    suite = read(root / "suite.json")
    if sha256_files(list((root / "test_set/scenarios").glob("*.json"))) != suite["dataset_sha256"]:
        raise ValueError("Frozen suite changed")
    for entry in suite["entries"]:
        path = root / f"test_set/shard-{entry['shard']:02d}" / entry["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Frozen shard changed")
    out = root / args.name
    out.mkdir(exist_ok=False)
    results = []
    write(out / "progress.json", {"completed": results, "total": suite["shards"]})
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(run_shard, root, args.name, args.release, args.db.resolve(), index, args.turn_timeout)
                   for index in range(suite["shards"])]
        for future in as_completed(futures):
            results.append(future.result())
            write(out / "progress.json", {"completed": results, "total": suite["shards"]})
            print(f"{args.name}: {len(results)}/{suite['shards']} shards completed", flush=True)
    print(json.dumps(aggregate(root, args.name, suite, results, args.workers), ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
