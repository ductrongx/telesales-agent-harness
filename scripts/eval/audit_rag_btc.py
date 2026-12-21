"""Run matched BTC/dev RAG checks with the unchanged BTC scorer.

python -X utf8 scripts/eval/audit_rag_btc.py
"""
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from scripts.eval.run_rag_eval import main as evaluate
from evals.reference_eval import rag_eval


def main():
    root = ROOT / "outputs/rag/eval" / ("btc-audit-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    sources = list((ROOT / "src/ecommerce_callcenter_agent/rag").glob("*.py"))
    sources += [ROOT / "scripts/eval/run_rag_eval.py", ROOT / "evals/reference_eval.py", Path(__file__)]
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    summary = {"source_sha256": hashes, "runs": {}}
    jobs = [("btc", ROOT / "dataset/btc/rag/qa_labeled.json", True),
            ("dev", ROOT / "outputs/rag/generalization/development.json", True),
            ("dev_without_expansion", ROOT / "outputs/rag/generalization/development.json", False)]
    for name, qa, expansion in jobs:
        out = root / name
        context = nullcontext() if expansion else patch(
            "ecommerce_callcenter_agent.rag.search._audit_query", lambda query: query)
        with context:
            code = evaluate(["--qa", str(qa), "--audit-evidence", "--out", str(out)])
        if code:
            return code
        metrics = rag_eval(str(out / "labels/qa_labeled.json"), str(out / "results/rag_results.json"))
        (out / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        labels = json.loads((out / "labels/qa_labeled.json").read_text(encoding="utf-8"))["questions"]
        results = json.loads((out / "results/rag_results.json").read_text(encoding="utf-8"))
        failures = []
        for q in labels:
            result = results[q["qid"]]
            relevant = set(q["relevant_chunk_ids"])
            retrieved = set(result["retrieved_chunk_ids"][:5])
            wrong_abstention = result["abstained"] != (q["type"] in ("restricted", "unanswerable"))
            if wrong_abstention or (relevant and not relevant & retrieved):
                failures.append({"qid": q["qid"], "question": q["question"], "type": q["type"],
                                 "wrong_abstention": wrong_abstention, "expected_ids": sorted(relevant),
                                 "result": result})
        (out / "failures.json").write_text(json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")
        summary["runs"][name] = {"audit_expansion": expansion, "metrics": metrics, "failures": len(failures)}
        print("SAVED", out, flush=True)
    if any(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest for name, digest in hashes.items()):
        raise RuntimeError("Source changed during evaluation; rerun on a stable worktree")
    (root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("AUDIT SUMMARY", root / "summary.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
