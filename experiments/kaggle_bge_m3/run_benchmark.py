"""Run unchanged BTC evaluation with an isolated, injected BGE dense backend."""
import argparse
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time
from types import SimpleNamespace
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ecommerce_callcenter_agent.rag import PolicySearch
from ecommerce_callcenter_agent.rag.embeddings import EmbeddingIndex
from bge_encoder import BGEEncoder

OFFICIAL = ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5",
            "by_type_recall@5", "abstain_rate_restricted", "abstain_rate_unanswerable", "false_abstain_rate")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def stats(values):
    if not values:
        return {"n": 0, "p50_ms": None, "p95_ms": None}
    values = sorted(values)
    return {"n": len(values), "p50_ms": statistics.median(values),
            "p95_ms": values[min(len(values)-1, int(.95*len(values)))]}


class TimedSearch(PolicySearch):
    def __init__(self, index, *, method, backend=None):
        # Keep parent ranking, OOV gate, filters, contracts and RRF untouched.
        super().__init__(index, method=method)
        self._embedding_index = backend
        self.search_ms, self.rank_ms, self.query_ms, self.passage_ms = [], [], [], []

    def prepare_embeddings(self, *args, **kwargs):
        encoder = self._embedding_index.encoder if self._embedding_index else None
        before = len(encoder.encoding_ms) if encoder else 0
        result = super().prepare_embeddings(*args, **kwargs)
        if encoder:
            self.passage_ms.extend(encoder.encoding_ms[before:])
        return result

    def search_policy(self, *args, **kwargs):
        started = time.perf_counter()
        result = super().search_policy(*args, **kwargs)
        self.search_ms.append((time.perf_counter()-started)*1000)
        return result

    def _rank(self, *args, **kwargs):
        encoder = self._embedding_index.encoder if self._embedding_index else None
        before = len(encoder.query_encoding_ms) if encoder else 0
        started = time.perf_counter()
        result = super()._rank(*args, **kwargs)
        self.rank_ms.append((time.perf_counter()-started)*1000)
        self.query_ms.append(sum(encoder.query_encoding_ms[before:]) if encoder else 0.0)
        return result


def load_eval():
    spec = importlib.util.spec_from_file_location("bge_btc_eval", ROOT / "scripts/eval_rag.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_baseline(module, directory, qa, index_hash):
    report = read(directory / "report.json")
    metrics = module.original_scorer(qa, directory / "rag_results.json")
    public = module.original_scorer(qa, directory / "public_results.json")
    expected = {q["qid"] for q in read(qa)["questions"]}
    if len(expected) != 60 or set(read(directory / "rag_results.json")) != expected:
        raise ValueError("Incomplete baseline")
    for key in OFFICIAL:
        if report[key] != metrics[key] or report["model_facing"][key] != public[key]:
            raise ValueError(f"Baseline metric mismatch: {key}")
    config = report["config"]
    for name, digest in config["implementation_sha256"].items():
        current = ROOT / "src/ecommerce_callcenter_agent/rag" / name
        if hashlib.sha256(current.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Baseline RAG implementation changed: {name}")
    if (config["qa_sha256"] != hashlib.sha256(qa.read_bytes()).hexdigest()
        or config["scorer_sha256"] != hashlib.sha256((ROOT / "dataset/btc/eval/reference_eval.py").read_bytes()).hexdigest()
        or config["retrieval"]["index_sha256"] != index_hash
        or config["generator"] != "extractive" or report["usage"]["model_calls"]
        or config["call_date"] != "2026-10-15" or config["top_k"] != 5):
        raise ValueError("Baseline configuration differs")
    return report


def export(out, qa, records, backend, encoder, config):
    import numpy as np
    questions = read(qa)["questions"]
    comparison, analysis, summary = [], [], {}
    base = records["linked_local"][1]
    for name, (directory, report, cohort) in records.items():
        outputs = read(directory / "rag_results.json")
        public = read(directory / "public_results.json")
        diagnostics = read(directory / "diagnostics.json")
        reference_diagnostics = read(records["linked_local"][0] / "diagnostics.json")
        if set(outputs) != {q["qid"] for q in questions}:
            raise ValueError("Incomplete results")
        for q in questions:
            qid = q["qid"]
            if diagnostics[qid]["eligible_pool_sha256"] != reference_diagnostics[qid]["eligible_pool_sha256"]:
                raise ValueError(f"Candidate pool differs: {name}/{qid}")
        summary[name] = {"cohort": cohort, "audit": {k: report[k] for k in OFFICIAL},
                         "model_facing": report["model_facing"], "latency": report["latency"],
                         "timings": report.get("benchmark_timings"), "version_accuracy": None,
                         "version_review": "not reviewed; retrieval recall is not answer accuracy"}
        for facing, metrics in (("audit", report), ("model_facing", report["model_facing"])):
            for key in OFFICIAL:
                values = metrics[key] if isinstance(metrics[key], dict) else {"all": metrics[key]}
                for group, value in values.items():
                    denominator = ({"single": 25, "multi_hop": 12, "version_conflict": 6, "numeric": 4}[group]
                        if group != "all" else 12 if "multi_hop_full" in key else
                        5 if key == "abstain_rate_restricted" else 8 if key == "abstain_rate_unanswerable"
                        else 47 if key == "false_abstain_rate" else 59)
                    comparison.append({"method": name, "cohort": cohort, "facing": facing,
                        "metric": key, "type": group, "percent": value,
                        "numerator": round(value*denominator/100), "denominator": denominator})
        for q in questions:
            qid, relevant = q["qid"], set(q["relevant_chunk_ids"])
            for facing, result_file, data in (("audit", "rag_results.json", outputs),
                                             ("model_facing", "public_results.json", public)):
                before = read(records["linked_local"][0] / result_file)[qid]["retrieved_chunk_ids"][:5]
                after = data[qid]["retrieved_chunk_ids"][:5]
                before_full = relevant <= set(before) if relevant else None
                after_full = relevant <= set(after) if relevant else None
                analysis.append({"qid": qid, "type": q["type"], "method": name, "cohort": cohort,
                    "facing": facing, "linked_top5": json.dumps(before), "top5": json.dumps(after),
                    "entered": json.dumps([c for c in after if c not in before]),
                    "left": json.dumps([c for c in before if c not in after]),
                    "hit3": bool(relevant & set(after[:3])), "hit5": bool(relevant & set(after)),
                    "full3": relevant <= set(after[:3]) if relevant else None, "full5": after_full,
                    "multi_hop_change": ("fixed" if after_full and not before_full else
                        "lost" if before_full and not after_full else "unchanged") if q["type"] == "multi_hop" else ""})
    for filename, rows in (("metrics_comparison.csv", comparison), ("per_question_analysis.csv", analysis)):
        with (out / filename).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    np.save(out / "embeddings.npy", backend.vectors, allow_pickle=False)
    write(out / "embedding_metadata.json", {"config": backend.config, "cache_key": backend.cache_key,
        "entries": backend.entries, "rows": len(backend.vectors), "canonical_ids": sorted({
            e["canonical_chunk_id"] for e in backend.entries.values()})})
    write(out / "experiment_config.json", config)
    report = {"methods": summary, "config": config, "encoder_runtime": encoder.runtime(),
        "denominators": {"questions": 60, "recall": 59, "multi_hop_full": 12,
            "by_type": {"single": 25, "multi_hop": 12, "version_conflict": 6, "numeric": 4},
            "restricted_abstain": 5, "unanswerable_abstain": 8, "false_abstain": 47},
        "mode": "No LLM; unchanged BTC retrieval + extractive abstain; BTC development set, not held-out",
        "timing_note": "Local CPU and Kaggle GPU are separate cohorts. Warm passage cache; uncached queries. No throughput claim from 60 questions.",
        "multi_hop_changes": {m: {f: {state: [r["qid"] for r in analysis if r["method"] == m
            and r["facing"] == f and r["multi_hop_change"] == state]
            for state in ("fixed", "lost", "unchanged")} for f in ("audit", "model_facing")}
            for m in ("bge_dense", "bge_hybrid")}}
    write(out / "benchmark_report.json", report)
    lines = ["# Measured BGE-M3 benchmark", "", report["mode"], "", report["timing_note"], "",
        "| Method | Cohort | Audit R@5 | Audit full@5 | Public R@5 | Public full@5 | Pipeline p95 ms |",
        "|---|---|---:|---:|---:|---:|---:|"]
    for name, item in summary.items():
        lines.append(f"| {name} | {item['cohort']} | {item['audit']['recall@5']} | {item['audit']['multi_hop_full_recall@5']} | {item['model_facing']['recall@5']} | {item['model_facing']['multi_hop_full_recall@5']} | {item['latency']['p95_ms']:.2f} |")
    lines += ["", "Version accuracy: not reviewed for these runs. See metrics_comparison.csv for all official metrics and exact denominators.",
        "", "Keep linked as the CPU deployment default pending CPU BGE measurements and answer review. GPU timing cannot establish CPU suitability.",
        "", "Multi-hop changes versus local linked:", "```json", json.dumps(report["multi_hop_changes"], indent=2), "```"]
    (out / "README.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    write(out / "artifact_manifest.json", {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(out.rglob("*")) if p.is_file() and p.name not in ("artifact_manifest.json", "bge_m3_outputs.zip")})
    with zipfile.ZipFile(out / "bge_m3_outputs.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(out.rglob("*")):
            if path.is_file() and path.suffix != ".zip":
                archive.write(path, path.relative_to(out))


def main(args):
    import torch
    if args.require_gpu and not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU required; refusing a silent CPU fallback")
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    module = load_eval()
    args.out.mkdir(parents=True, exist_ok=True)
    # Writable cache/index copy: Kaggle input mounts are read-only.
    index = args.out / "cache/index.json"
    index.parent.mkdir(exist_ok=True)
    index.write_bytes(args.index.read_bytes())
    index_hash = hashlib.sha256(index.read_bytes()).hexdigest()
    baseline_root = ROOT / "src/ecommerce_callcenter_agent/rag/evaluation/retrieval_experiment"
    records = {}
    for method in ("linked", "e5", "hybrid"):
        directory = baseline_root / method
        records[method+"_local"] = (directory, validate_baseline(module, directory, args.qa, index_hash), "previous_local_cpu")
    model_cache = Path("/tmp/sudo-bge-model-cache") if Path("/kaggle").exists() else args.out.parent / "bge-model-cache"
    encoder = BGEEncoder(model_cache, max_tokens=args.max_tokens)
    search = PolicySearch(index)
    backend = EmbeddingIndex(index, search.manifest, encoder=encoder, index_sha256=index_hash)
    cohort = "kaggle_gpu" if os.environ.get("KAGGLE_KERNEL_RUN_TYPE") or Path("/kaggle").exists() else "local"
    cohort += "_cuda" if torch.cuda.is_available() else "_cpu"
    for name, method, embedding in (("linked_current", "linked", None),
        ("bge_dense", "e5", backend), ("bge_hybrid", "hybrid", backend)):
        engine = TimedSearch(index, method=method, backend=embedding)
        module.PolicySearch = lambda *a, _engine=engine, **kw: _engine
        start_query = len(encoder.query_encoding_ms)
        directory = args.out / name
        module.run(SimpleNamespace(qa=args.qa, index=index, method=method, out=directory,
            live_model=False, model="fast", call_date="2026-10-15", warmup=True, workers=1))
        report = read(directory / "report.json")
        report["config"]["method"] = name
        report["benchmark_timings"] = {"search": stats(engine.search_ms), "rank": stats(engine.rank_ms),
            "passage_encoding_calls": stats(engine.passage_ms),
            "query_encoding_all_60": stats(engine.query_ms),
            "query_encoding_executed": stats(encoder.query_encoding_ms[start_query:]),
            "note": "Encoding samples exclude queries stopped by missing-date/OOV gates; all-60 includes zeros. Search includes filtering/encoding/ranking; excludes extractive answer."}
        write(directory / "report.json", report)
        records[name] = (directory, report, cohort)
        if name.startswith("bge_"):
            (args.out / (name+"_rag_results.json")).write_bytes((directory / "rag_results.json").read_bytes())
    config = {"encoder": encoder.signature, "index_sha256": index_hash,
        "qa_sha256": hashlib.sha256(args.qa.read_bytes()).hexdigest(),
        "scorer_sha256": hashlib.sha256((ROOT / "dataset/btc/eval/reference_eval.py").read_bytes()).hexdigest(),
        "python": platform.python_version(), "platform": platform.platform(), "cuda": torch.version.cuda,
        "cohort": cohort, "call_date": "2026-10-15", "top_k": 5, "rrf_k": 60,
        "baseline_mode": "verified saved local CPU linked/E5/hybrid; fresh linked same hardware as BGE",
        "source_sha256": {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in (ROOT / "src/ecommerce_callcenter_agent/rag", Path(__file__).parent)
            for p in sorted(folder.glob("*.py"))},
        "query_vectors_cached": False, "labels_at_inference": False, "model_instances": 1}
    export(args.out, args.qa, records, backend, encoder, config)
    from verify_outputs import verify
    verify(args.out, args.qa, ROOT / "dataset/btc/eval/reference_eval.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=ROOT / "input/index.json")
    parser.add_argument("--qa", type=Path, default=ROOT / "dataset/btc/rag/qa_labeled.json")
    parser.add_argument("--out", type=Path, default=Path(os.environ.get("OUTPUT_DIR", "/kaggle/working")) / "bge_m3_outputs")
    parser.add_argument("--max-tokens", type=int, choices=(512, 1024, 2048, 4096, 8192), default=2048)
    parser.add_argument("--require-gpu", action="store_true")
    main(parser.parse_args())
