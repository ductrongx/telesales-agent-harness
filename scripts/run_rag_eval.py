"""Ingest policy, export QA labels/results and print reference scores without saving them.

    python -X utf8 scripts/run_rag_eval.py --model jina-v3 --mode hybrid

No LLM/API credentials are needed. The first run may download pinned model files.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
from time import perf_counter
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from dataset.btc.eval.reference_eval import rag_eval
from ecommerce_callcenter_agent.rag import AccessContext, PolicyContext, PolicyPipeline, ingest_policy
from ecommerce_callcenter_agent.rag.model_encoders import MODELS
from ecommerce_callcenter_agent.rag.selected import EmbeddingPolicySearch


def _write_json(path: Path, value: object) -> None:
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _questions(path: Path) -> list[dict]:
    questions = json.loads(path.read_text(encoding="utf-8"))["questions"]
    if not isinstance(questions, list) or not questions:
        raise ValueError("QA must contain a nonempty questions list")
    seen = set()
    types = {"single", "multi_hop", "version_conflict", "numeric", "unanswerable", "restricted"}
    for row in questions:
        qid = row.get("qid")
        if not isinstance(qid, str) or not qid.strip() or qid in seen:
            raise ValueError(f"Missing or duplicate QA qid: {qid!r}")
        seen.add(qid)
        if not isinstance(row.get("question"), str) or not row["question"].strip():
            raise ValueError(f"Missing question text: {qid}")
        relevant = row.get("relevant_chunk_ids")
        if not isinstance(relevant, list) or any(not isinstance(cid, str) or not cid for cid in relevant):
            raise ValueError(f"Invalid relevant_chunk_ids: {qid}")
        if row.get("type") not in types:
            raise ValueError(f"Unknown QA type: {qid}")
    return questions


def run(args: argparse.Namespace) -> dict:
    """Export separate labels/results and a run manifest, including partial failures."""
    labels_path = args.out / "labels" / "qa_labeled.json"
    results_path = args.out / "results" / "rag_results.json"
    manifest_path = args.out / "run.json"
    report = {
        "status": "failed",
        "config": {
            "qa": str(args.qa), "corpus": str(args.corpus), "index": str(args.index),
            "data_dir": str(args.data_dir), "model": args.model, **MODELS[args.model],
            "mode": args.mode, "call_date": args.call_date, "top_k": 5,
            "answer_mode": "extractive", "llm_calls": 0,
            "ranking": "audit_metadata_only" if args.audit_evidence else "public",
        },
        "environment": {
            "python": sys.version, "executable": sys.executable,
            "platform": platform.platform(), "logical_cpus": os.cpu_count(),
        },
        "counts": {"total": 0, "completed": 0, "failed": 0},
        "timing": {}, "errors": [], "queries": [],
        "limitations": [
            "Scores are printed only; run the reference CLI separately to save a grading report.",
            "Extractive pipeline abstentions are not LLM/agent answer-quality evaluation.",
            "Version accuracy and answer correctness need separate human/LLM judging.",
            "Per-query timings exclude ingestion, model load, passage preparation and one warm-up query.",
            "Development QA set, not held-out validation.",
        ],
    }
    results = {}
    stage = "qa"
    started = perf_counter()
    try:
        questions = _questions(args.qa)
        report["counts"]["total"] = len(questions)
        report["config"]["qa_sha256"] = hashlib.sha256(args.qa.read_bytes()).hexdigest()
        labels_path.write_bytes(args.qa.read_bytes())
        context = PolicyContext(args.call_date)
        access = AccessContext(audit_evidence=args.audit_evidence)

        stage = "ingestion"
        print(f"Ingesting policy: {args.corpus}", flush=True)
        step = perf_counter()
        manifest = ingest_policy(args.corpus, args.index)
        report["timing"]["ingestion_ms"] = (perf_counter() - step) * 1000
        report["corpus"] = manifest
        report["config"]["index_sha256"] = hashlib.sha256(args.index.read_bytes()).hexdigest()

        stage = "model_load"
        print(f"Loading {args.model} on CPU (cache or Hugging Face)...", flush=True)
        step = perf_counter()
        search = EmbeddingPolicySearch(args.index, model=args.model, mode=args.mode, data_dir=args.data_dir)
        report["timing"]["model_and_index_load_ms"] = (perf_counter() - step) * 1000
        report["embedding_before"] = search.retrieval_diagnostics()["embedding"]
        pipeline = PolicyPipeline(search)

        stage = "warmup"
        print("Preparing passage variants for all QA contexts; warming one query...", flush=True)
        step = perf_counter()
        for row in questions:
            search.prepare_embeddings(row["question"], context=context, access_context=access)
        # Only runtime input enters retrieval, never labels, types or expected answers.
        warmed = pipeline.answer(questions[0]["question"], context=context, top_k=5, access_context=access)
        if warmed.error:
            raise RuntimeError(f"Warm-up pipeline failed: {warmed.error}")
        report["timing"]["warmup_ms"] = (perf_counter() - step) * 1000
        report["embedding_after_warmup"] = search.retrieval_diagnostics()["embedding"]

        stage = "queries"
        for number, row in enumerate(questions, 1):
            qid = row["qid"]
            step = perf_counter()
            try:
                result = pipeline.answer(row["question"], context=context, top_k=5, access_context=access)
                if result.error:
                    raise RuntimeError(f"Pipeline failed: {result.error}")
                elapsed = (perf_counter() - step) * 1000
                public_ids = [hit.chunk.chunk_id for hit in result.search.items]
                ids = list(result.search.evidence_ids) if args.audit_evidence else public_ids
                results[qid] = {
                    "retrieved_chunk_ids": ids, "abstained": result.abstained, "answer": result.answer,
                }
                report["queries"].append({
                    "qid": qid, "status": result.search.status, "elapsed_ms": elapsed,
                    "public_chunk_ids": public_ids,
                })
                print(f"[{number}/{len(questions)}] {qid}: {result.search.status} ({elapsed:.1f} ms)", flush=True)
            except Exception as error:
                report["errors"].append({
                    "stage": stage, "qid": qid, "type": type(error).__name__, "message": str(error),
                })
                print(f"[{number}/{len(questions)}] {qid}: ERROR {type(error).__name__}", flush=True)
        report["embedding_after"] = search.retrieval_diagnostics()["embedding"]
        stage = "completeness"
        expected = {row["qid"] for row in questions}
        if report["errors"] or set(results) != expected:
            raise ValueError("Incomplete QA export; do not grade partial results")
        report["status"] = "completed"
    except Exception as error:
        report["errors"].append({"stage": stage, "type": type(error).__name__, "message": str(error)})
    finally:
        report["counts"]["completed"] = len(results)
        report["counts"]["failed"] = report["counts"]["total"] - len(results)
        report["timing"]["total_ms"] = (perf_counter() - started) * 1000
        _write_json(results_path, results)
        _write_json(manifest_path, report)
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa", type=Path, default=ROOT / "dataset/btc/rag/qa_labeled.json")
    parser.add_argument("--corpus", type=Path, default=ROOT / "dataset/btc/policy")
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/index.json")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data/rag")
    parser.add_argument("--model", choices=tuple(MODELS), default="jina-v3")
    parser.add_argument("--mode", choices=("dense", "hybrid"), default="hybrid")
    parser.add_argument("--call-date", default="2026-10-15")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--audit-evidence", action="store_true",
                        help="Export metadata-only audit ranking (including restricted IDs), not public ranking")
    args = parser.parse_args(argv)
    try:
        date.fromisoformat(args.call_date)
    except ValueError:
        parser.error("--call-date must be an ISO date (YYYY-MM-DD)")
    if args.out is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        args.out = ROOT / "outputs/rag/eval" / f"{args.model}-{args.mode}-{timestamp}"
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error(f"Output must be a new or empty directory: {args.out}")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "labels").mkdir()
    (args.out / "results").mkdir()
    report = run(args)
    print(f"\nStatus: {report['status']} | {report['counts']}")
    if report["status"] != "completed":
        for error in report["errors"]:
            print(f"ERROR {error.get('qid', error['stage'])}: {error['type']}: {error['message']}")
        print(f"Diagnostic manifest: {args.out / 'run.json'}")
        return 1
    print(f"Labels:  {args.out / 'labels/qa_labeled.json'}")
    print(f"Results: {args.out / 'results/rag_results.json'}")
    print(f"Manifest: {args.out / 'run.json'}")
    metrics = rag_eval(str(args.out / "labels/qa_labeled.json"),
                       str(args.out / "results/rag_results.json"))
    print("\nReference metric                         Value (%)")
    for metric, value in metrics.items():
        if isinstance(value, dict):
            for group, score in value.items():
                print(f"{metric + '/' + group:<40} {score if score is not None else 'n/a'}")
        elif not isinstance(value, str):
            print(f"{metric:<40} {value if value is not None else 'n/a'}")
    print("Scores shown only; no grading report or metrics were written to artifacts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
