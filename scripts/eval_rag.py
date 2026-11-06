"""Run every BTC question through the delivered pipeline, then the original scorer."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

from ecommerce_callcenter_agent.rag import AccessContext, PolicyContext, PolicyPipeline, PolicySearch
from ecommerce_callcenter_agent.rag.selected import DEFAULT_DATA, EmbeddingPolicySearch


def original_scorer(qa_path, results_path):
    path = ROOT / "dataset/btc/eval/reference_eval.py"
    spec = importlib.util.spec_from_file_location("btc_reference_eval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.rag_eval(str(qa_path), str(results_path))


def run(args):
    qa = json.loads(args.qa.read_text(encoding="utf-8"))["questions"]
    qids = [q["qid"] for q in qa]
    if len(qids) != 60 or len(set(qids)) != 60:
        raise ValueError("BTC eval must have exactly 60 distinct qids")
    loading_started = time.perf_counter()
    search = (EmbeddingPolicySearch(args.index, model=args.embedding_model,
                                   mode=args.embedding_mode, data_dir=args.data_dir)
              if getattr(args, "embedding_model", None)
              else PolicySearch(args.index, method=args.method))
    index_load_ms = (time.perf_counter() - loading_started) * 1000
    client = None
    if args.live_model:
        from dotenv import load_dotenv
        from ecommerce_callcenter_agent.llm.client import LLMClient
        load_dotenv(ROOT / ".env")
        client = LLMClient()
    pipeline = PolicyPipeline(search, client=client, model=args.model)
    context = PolicyContext(args.call_date)
    args.out.mkdir(parents=True, exist_ok=True)
    preparation_started = time.perf_counter()
    if args.warmup:
        # Prepare only actual, already-filtered passage variants. Query vectors
        # are never cached or precomputed; query encoding stays in the timer.
        for q in qa:
            search.prepare_embeddings(q["question"], context=context,
                                      access_context=AccessContext(audit_evidence=True))
    preparation_ms = (time.perf_counter() - preparation_started) * 1000

    def evaluate(q):
        started = time.perf_counter()
        # Explicit boundary: neither labels, type, expected answer nor qid are
        # passed to search/answer. Only the actual question and scenario date.
        result = pipeline.answer(q["question"], context=context,
                                 access_context=AccessContext(audit_evidence=True))
        elapsed = (time.perf_counter() - started) * 1000
        pool = search.candidate_pool(q["question"], context=context,
                                     access_context=AccessContext(audit_evidence=True))
        pool_hash = hashlib.sha256(json.dumps(
            [[c.chunk_id, c.title, c.content, c.classification] for c in pool],
            ensure_ascii=False).encode("utf-8")).hexdigest()
        ordered_ids = result.search.evidence_ids or [h.chunk.chunk_id for h in result.search.items]
        return q["qid"], {"retrieved_chunk_ids": ordered_ids,
                           "abstained": result.abstained, "answer": result.answer}, {
            "status": result.search.status, "reason": result.search.reason,
            "missing_context": result.search.missing_context,
            "public_hits": [{"chunk_id": h.chunk.chunk_id, "score": h.score,
                             "source": h.chunk.source, "version": h.chunk.version,
                             "metadata": h.chunk.metadata} for h in result.search.items],
            "audit_evidence_ids": result.search.evidence_ids,
            "eligible_candidate_ids": [c.chunk_id for c in pool],
            "eligible_pool_sha256": pool_hash,
            "latency_ms": round(elapsed, 3), "usage": result.usage, "error": result.error}

    results, diagnostics = {}, {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for qid, result, detail in pool.map(evaluate, qa):
            results[qid], diagnostics[qid] = result, detail
            print(f"{qid}: {detail['status']} abstained={result['abstained']} error={detail['error']}", flush=True)
    if set(results) != set(qids):
        raise ValueError("Missing/extra qids: refusing to score a partial run")
    results_path = args.out / "rag_results.json"
    write_json(results_path, results)
    report = original_scorer(args.qa, results_path)
    public_results = {qid: dict(value, retrieved_chunk_ids=[h["chunk_id"] for h in diagnostics[qid]["public_hits"]])
                      for qid, value in results.items()}
    public_results_path = args.out / "public_results.json"
    write_json(public_results_path, public_results)
    report["model_facing"] = original_scorer(args.qa, public_results_path)
    # Additional metrics, never change the official scorer.
    report["public_only"] = public_metrics(qa, diagnostics)
    report["audit_by_type"] = grouped_recall(qa, results)
    report["coverage"] = {"expected": 60, "actual": len(results), "missing": []}
    elapsed = sorted(d["latency_ms"] for d in diagnostics.values())
    report["latency"] = {"n": len(elapsed), "p50_ms": statistics.median(elapsed),
                         "p95_ms": elapsed[min(len(elapsed)-1, int(.95*len(elapsed)))],
                         "note": "60 questions, not a production latency certification; workers recorded in config"}
    report["preparation"] = {"index_load_ms": round(index_load_ms, 3),
                             "passage_preparation_ms": round(preparation_ms, 3),
                             "warmup": args.warmup,
                             "timing_scope": "Pipeline search + extractive response; excludes warm-up and post-run diagnostics. Query encoding is included, never query-cached."}
    report["pipeline_errors"] = {qid: d["error"] for qid, d in diagnostics.items() if d["error"]}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        report.setdefault("usage", {})[key] = sum(d["usage"].get(key, 0) or 0 for d in diagnostics.values())
    costs = [d["usage"].get("reported_response_cost_usd") for d in diagnostics.values() if d["usage"]]
    report["usage"]["reported_cost_usd"] = (0 if not client else
        sum(costs) if costs and all(c is not None for c in costs) else None)
    report["usage"]["model_calls"] = sum("model" in d["usage"] for d in diagnostics.values())
    report["usage"]["note"] = "No LLM in extractive mode; null cost means provider/gateway did not report it"
    report["config"] = {"method": (args.embedding_mode if getattr(args, "embedding_model", None) else args.method),
                        "embedding_model": getattr(args, "embedding_model", None), "generator": "llm" if client else "extractive",
                        "model_alias": args.model if client else None, "call_date": args.call_date,
                        "workers": args.workers, "top_k": 5, "corpus_manifest": search.manifest,
                        "retrieval": search.retrieval_diagnostics(),
                        "warmup": args.warmup,
                        "qa_sha256": hashlib.sha256(args.qa.read_bytes()).hexdigest(),
                        "scorer_sha256": hashlib.sha256((ROOT / "dataset/btc/eval/reference_eval.py").read_bytes()).hexdigest(),
                        "implementation_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                                  for p in sorted((ROOT / "src/ecommerce_callcenter_agent/rag").glob("*.py"))},
                        "command": sys.argv, "created_at": datetime.now(timezone.utc).isoformat(),
                        "evaluation_scope": "BTC development/tuning set, not held-out"}
    write_json(args.out / "diagnostics.json", diagnostics)
    write_json(args.out / "report.json", report)
    review = [{"qid": q["qid"], "question": q["question"], "answer": results[q["qid"]]["answer"],
               "expected_answer": q["expected_answer"], "evidence": diagnostics[q["qid"]]["public_hits"],
               "verdict": "pending_manual_review", "reason": ""}
              for q in qa if q["type"] == "version_conflict"]
    write_json(args.out / "version_review.json", review)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["pipeline_errors"]:
        raise SystemExit("Run contains pipeline errors; artifacts retained, do not claim a successful model run")


def public_metrics(qa, diagnostics):
    report = {}
    for k in (3, 5):
        for group in ("all", "single", "multi_hop", "version_conflict", "numeric", "restricted", "unanswerable"):
            qs = [q for q in qa if q["relevant_chunk_ids"] and (group == "all" or q["type"] == group)]
            hit = sum(bool(set(q["relevant_chunk_ids"]) & {
                h["chunk_id"] for h in diagnostics[q["qid"]]["public_hits"][:k]}) for q in qs)
            report[f"{group}_recall@{k}"] = round(hit * 100 / len(qs), 1) if qs else None
    return report


def grouped_recall(qa, results):
    report = {}
    for group in ("single", "multi_hop", "version_conflict", "numeric", "restricted", "unanswerable"):
        qs = [q for q in qa if q["type"] == group and q["relevant_chunk_ids"]]
        report[group] = {f"recall@{k}": round(100 * sum(bool(set(q["relevant_chunk_ids"]) & set(
            results[q["qid"]]["retrieved_chunk_ids"][:k])) for q in qs) / len(qs), 1) if qs else None
            for k in (3, 5)}
    return report


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/index.json")
    parser.add_argument("--qa", type=Path, default=ROOT / "dataset/btc/rag/qa_labeled.json")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--method", choices=("bm25", "fields", "linked", "e5", "hybrid"), default="linked")
    parser.add_argument("--embedding-model", choices=("jina-v3", "bge-m3"))
    parser.add_argument("--embedding-mode", choices=("dense", "hybrid"), default="hybrid")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--warmup", action="store_true", help="Prepare filtered passage vectors before timing; never cache query embeddings")
    parser.add_argument("--call-date", default="2026-10-15", help="BTC reference_date, never the machine date")
    parser.add_argument("--live-model", action="store_true")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.workers <= 8:
        parser.error("workers must be between 1 and 8")
    run(args)
