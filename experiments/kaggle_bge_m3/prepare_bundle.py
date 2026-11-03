"""Build an allowlisted local bundle. This script NEVER uploads anything."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ecommerce_callcenter_agent.rag import PolicySearch


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(out, index):
    engine = PolicySearch(index)
    if len(engine.chunks) != 99:
        raise ValueError("Expected exactly 99 canonical BTC chunks")
    if out.exists():
        raise ValueError("Use a fresh output directory to avoid accidental extra files")
    out.mkdir(parents=True)
    sources = [*sorted((ROOT / "src/ecommerce_callcenter_agent/rag").glob("*.py")),
               ROOT / "scripts/eval_rag.py", ROOT / "dataset/btc/eval/reference_eval.py",
               ROOT / "dataset/btc/rag/qa_labeled.json",
               *[ROOT / "experiments/kaggle_bge_m3" / name for name in
                 ("bge_encoder.py", "run_benchmark.py", "verify_outputs.py", "requirements.txt")]]
    baseline = ROOT / "src/ecommerce_callcenter_agent/rag/evaluation/retrieval_experiment"
    for method in ("linked", "e5", "hybrid"):
        for name in ("report.json", "rag_results.json", "diagnostics.json", "public_results.json"):
            sources.append(baseline / method / name)
    for source in sources:
        target = out / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    target = out / "input/index.json"
    target.parent.mkdir(parents=True)
    shutil.copyfile(index, target)
    manifest = {"upload_approved": False, "purpose": "Private BTC BGE-M3 benchmark; local preparation only",
                "chunk_count": 99, "index_sha256": sha(target),
                "files": {p.relative_to(out).as_posix(): {"sha256": sha(p), "bytes": p.stat().st_size}
                          for p in sorted(out.rglob("*")) if p.is_file()}}
    (out / "bundle_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"bundle": str(out), "file_count": len(manifest["files"]) + 1,
                      "bytes": sum(v["bytes"] for v in manifest["files"].values()),
                      "index_sha256": manifest["index_sha256"], "uploaded": False}, indent=2))
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/retrieval-experiment/index.json")
    args = parser.parse_args()
    prepare(args.out.resolve(), args.index.resolve())
