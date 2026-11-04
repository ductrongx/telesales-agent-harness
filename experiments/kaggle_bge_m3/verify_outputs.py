"""Verify downloaded artifacts and re-score both BGE runs with the original BTC scorer."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import zipfile


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(out, qa, scorer):
    import numpy as np
    required = ("bge_dense_rag_results.json", "bge_hybrid_rag_results.json", "metrics_comparison.csv",
        "per_question_analysis.csv", "benchmark_report.json", "embeddings.npy", "embedding_metadata.json",
        "experiment_config.json", "README.md", "bge_m3_outputs.zip", "artifact_manifest.json")
    for name in required:
        if not (out / name).is_file():
            raise ValueError(f"Missing artifact: {name}")
    spec = importlib.util.spec_from_file_location("btc_original", scorer)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config, report = read(out / "experiment_config.json"), read(out / "benchmark_report.json")
    for name, path in (("qa", qa), ("scorer", scorer)):
        if config[name+"_sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"Wrong {name} hash")
    expected = {q["qid"] for q in read(qa)["questions"]}
    canonical = {c["chunk_id"] for c in read(out / "cache/index.json")["chunks"]}
    if len(expected) != 60 or len(canonical) != 99:
        raise ValueError("Wrong BTC coverage")
    if hashlib.sha256((out / "cache/index.json").read_bytes()).hexdigest() != config["index_sha256"]:
        raise ValueError("Index hash differs")
    for method in ("bge_dense", "bge_hybrid"):
        result_path = out / (method+"_rag_results.json")
        outputs = read(result_path)
        if set(outputs) != expected:
            raise ValueError("Incomplete questions")
        for result in outputs.values():
            ids = result["retrieved_chunk_ids"]
            if len(ids) != len(set(ids)) or not set(ids) <= canonical:
                raise ValueError("Invalid canonical IDs")
        for facing, path in (("audit", result_path), ("model_facing", out / method / "public_results.json")):
            measured = module.rag_eval(str(qa), str(path))
            for key, value in report["methods"][method][facing].items():
                if key != "note" and measured[key] != value:
                    raise ValueError(f"Metric mismatch: {method}/{facing}/{key}")
        if report["methods"][method]["version_accuracy"] is not None:
            raise ValueError("Unreviewed version accuracy claim")
    vectors = np.load(out / "embeddings.npy", allow_pickle=False)
    metadata = read(out / "embedding_metadata.json")
    if vectors.shape != (metadata["rows"], metadata["config"]["encoder"]["dimension"]):
        raise ValueError("Vector shape differs")
    if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4):
        raise ValueError("Invalid vectors")
    rows = []
    for entry in metadata["entries"].values():
        if entry["canonical_chunk_id"] not in canonical:
            raise ValueError("Unknown vector chunk ID")
        a, b = entry["rows"]
        if not 0 <= a < b <= len(vectors) or b-a != entry["window_count"]:
            raise ValueError("Invalid vector mapping")
        rows.extend(range(a, b))
    if sorted(rows) != list(range(len(vectors))):
        raise ValueError("Duplicate/missing vector rows")
    for name, digest in read(out / "artifact_manifest.json").items():
        path = (out / name).resolve()
        if not path.is_relative_to(out.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Artifact hash mismatch")
    with zipfile.ZipFile(out / "bge_m3_outputs.zip") as archive:
        if archive.testzip() is not None:
            raise ValueError("Corrupt ZIP")
    print("Verified BGE artifacts: 60 questions/method, original BTC scores, hashes and normalized canonical vector mapping")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--qa", type=Path, default=root / "dataset/btc/rag/qa_labeled.json")
    parser.add_argument("--scorer", type=Path, default=root / "dataset/btc/eval/reference_eval.py")
    args = parser.parse_args()
    verify(args.out.resolve(), args.qa, args.scorer)
