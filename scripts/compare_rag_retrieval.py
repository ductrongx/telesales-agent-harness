"""Isolated linked / E5 / RRF experiment. Every run uses the original BTC scorer.

No LLM, tuning, labels at inference, or changes to the agent graph. Each method
runs sequentially in its own process with one worker and the exact same index.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("linked", "e5", "hybrid")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def command(args, log):
    with log.open("w", encoding="utf-8") as stream:
        result = subprocess.run([sys.executable, "-X", "utf8", *map(str, args)], cwd=ROOT,
                                stdout=stream, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"Experiment command failed ({result.returncode}); see {log}")


def compare(out: Path, qa_path: Path):
    reports = {m: read(out / m / "report.json") for m in METHODS}
    results = {m: read(out / m / "rag_results.json") for m in METHODS}
    public = {m: read(out / m / "public_results.json") for m in METHODS}
    diagnostics = {m: read(out / m / "diagnostics.json") for m in METHODS}
    questions = read(qa_path)["questions"]
    expected = {q["qid"] for q in questions}
    for method in METHODS:
        if set(results[method]) != expected or len(expected) != 60:
            raise ValueError("Refusing to compare incomplete evaluation")
        config = reports[method]["config"]
        reference = reports["linked"]["config"]
        for key in ("qa_sha256", "scorer_sha256", "corpus_manifest", "call_date", "top_k"):
            if config[key] != reference[key]:
                raise ValueError(f"Methods differ in {key}")
        if config["generator"] != "extractive" or reports[method]["usage"]["model_calls"]:
            raise ValueError("This comparison must not use an LLM")
        for qid in expected:
            if diagnostics[method][qid]["eligible_pool_sha256"] != diagnostics["linked"][qid]["eligible_pool_sha256"]:
                raise ValueError(f"Candidate pool or projected text differs for {method}/{qid}")
    differences = {}
    for q in questions:
        qid = q["qid"]
        record = {"question": q["question"], "type": q["type"], "relevant_chunk_ids": q["relevant_chunk_ids"],
                  "eligible_pool_sha256": diagnostics["linked"][qid]["eligible_pool_sha256"],
                  "eligible_candidate_count": len(diagnostics["linked"][qid]["eligible_candidate_ids"])}
        for facing, outputs in (("audit", results), ("model_facing", public)):
            ranks = {m: outputs[m][qid]["retrieved_chunk_ids"][:5] for m in METHODS}
            record[facing] = {"top5": ranks, "changes_vs_linked": {}}
            for method in ("e5", "hybrid"):
                before, after = ranks["linked"], ranks[method]
                relevant = set(q["relevant_chunk_ids"])
                record[facing]["changes_vs_linked"][method] = {
                    "changed": before != after,
                    "entered_top5": [c for c in after if c not in before],
                    "left_top5": [c for c in before if c not in after],
                    "rank_positions": {c: {"linked": before.index(c)+1 if c in before else None,
                                            method: after.index(c)+1 if c in after else None}
                                       for c in sorted(set(before) | set(after))},
                    "hit_at_3": {"linked": bool(relevant & set(before[:3])), method: bool(relevant & set(after[:3]))},
                    "hit_at_5": {"linked": bool(relevant & set(before)), method: bool(relevant & set(after))},
                    "full_recall_at_5": {"linked": relevant <= set(before), method: relevant <= set(after)} if relevant else None}
        differences[qid] = record
    (out / "ranking_differences.json").write_text(json.dumps(differences, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {m: {"audit": {key: reports[m][key] for key in ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5")},
                   "model_facing": reports[m]["model_facing"], "audit_by_type": reports[m]["audit_by_type"],
                   "public_by_type": reports[m]["public_only"], "latency": reports[m]["latency"],
                   "preparation": reports[m]["preparation"], "retrieval": reports[m]["config"]["retrieval"]}
               for m in METHODS}
    (out / "comparison.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Linked BM25 / E5 / hybrid RRF — measured experiment", "",
             "60 BTC questions, no LLM, same projected/eligible pool for each question, original BTC scorer. This is the existing BTC development set, not held-out.", "",
             "Hybrid = equal-weight RRF of the existing linked BM25 branch and E5, k=60 with 1-based ranks. No per-question tuning.", "",
             "## Metrics", "", "| Method | Audit R@3 | Audit R@5 | Audit full@3 | Audit full@5 | Public R@3 | Public R@5 | Public full@3 | Public full@5 | p50 / p95 ms |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    keys = ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5")
    for method in METHODS:
        r = reports[method]
        values = [r[k] for k in keys] + [r["model_facing"][k] for k in keys]
        lines.append(f"| {method} | " + " | ".join(str(v) for v in values) + f" | {r['latency']['p50_ms']:.2f} / {r['latency']['p95_ms']:.2f} |")
    lines += ["", "Recall values are percentages. Audit results may include metadata-only restricted IDs; public results are exactly the hits available to the answer pipeline. Raw restricted text is never embedded or sent to a model.", "", "## Type-wise Recall@3 / Recall@5", "", "| Type | Linked audit | E5 audit | Hybrid audit | Linked public | E5 public | Hybrid public |", "|---|---:|---:|---:|---:|---:|---:|"]
    for group in ("single", "multi_hop", "version_conflict", "unanswerable", "restricted", "numeric"):
        audit = [f"{reports[m]['audit_by_type'][group]['recall@3']} / {reports[m]['audit_by_type'][group]['recall@5']}" for m in METHODS]
        pub = [f"{reports[m]['public_only'][group+'_recall@3']} / {reports[m]['public_only'][group+'_recall@5']}" for m in METHODS]
        lines.append(f"| {group} | " + " | ".join(audit+pub) + " |")
    lines += ["", "## Preparation and timing", "", "| Method | Index load ms | Passage preparation ms | Persistent-cache hit |", "|---|---:|---:|---|"]
    for method in METHODS:
        r = reports[method]
        embedding = r["config"]["retrieval"]["embedding"]
        lines.append(f"| {method} | {r['preparation']['index_load_ms']:.2f} | {r['preparation']['passage_preparation_ms']:.2f} | {embedding['loaded_from_cache'] if embedding else 'N/A'} |")
    lines += ["", "Each method runs sequentially in a fresh process, workers=1. Passage preparation/model loading is outside the per-question timer and reported separately. Query embedding is included and not cached. Timing includes search plus the unchanged extractive response, not just a matrix multiplication. 60 questions do not certify a production SLA.", "", "## Per-question top-5 model-facing rankings", "", "Audit/public top-5 positions, entered/left IDs and hit/full-recall differences are in [ranking_differences.json](ranking_differences.json).", "", "| QID | Type | Linked | E5 | Hybrid |", "|---|---|---|---|---|"]
    for q in questions:
        ranks = differences[q["qid"]]["model_facing"]["top5"]
        lines.append(f"| {q['qid']} | {q['type']} | " + " | ".join(", ".join(ranks[m]) for m in METHODS) + " |")
    (out / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/rag/retrieval-experiment")
    parser.add_argument("--index", type=Path, help="Use an existing index instead of ingesting an isolated one")
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    index = args.index.resolve() if args.index else args.out / "index.json"
    qa_path = ROOT / "dataset/btc/rag/qa_labeled.json"
    if not args.summarize_only:
        if args.index is None:
            command([ROOT / "scripts/ingest_policy.py", "--index", index], args.out / "ingest.log")
        for method in METHODS:
            print(f"Evaluating {method}: 60 questions, no LLM", flush=True)
            command([ROOT / "scripts/eval_rag.py", "--index", index, "--qa", qa_path,
                     "--method", method, "--warmup", "--workers", "1", "--out", args.out / method], args.out / (method+".log"))
    print(json.dumps(compare(args.out, qa_path), ensure_ascii=False, indent=2))
