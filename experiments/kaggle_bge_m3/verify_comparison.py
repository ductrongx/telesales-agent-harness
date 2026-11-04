"""Independent local check of every CSV numerator/denominator and all six runs."""
import csv
import hashlib
import importlib.util
import json
from pathlib import Path

root = Path(__file__).resolve().parents[2]
out = root / "experiments/kaggle_bge_m3/results"
read = lambda p: json.loads(p.read_text(encoding="utf-8"))
qa = root / "dataset/btc/rag/qa_labeled.json"
questions = read(qa)["questions"]
scorer = root / "dataset/btc/eval/reference_eval.py"
spec = importlib.util.spec_from_file_location("btc_reference", scorer)
btc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(btc)
report = read(out / "benchmark_report.json")
baseline = root / "src/ecommerce_callcenter_agent/rag/evaluation/retrieval_experiment"
outputs = {}
for method, detail in report["methods"].items():
    directory = baseline / method.removesuffix("_local") if method.endswith("_local") else out / method
    for facing, filename in (("audit", "rag_results.json"), ("model_facing", "public_results.json")):
        path = directory / filename
        result = read(path)
        assert set(result) == {q["qid"] for q in questions}
        measured = btc.rag_eval(str(qa), str(path))
        assert all(measured[k] == v for k, v in detail[facing].items() if k != "note")
        outputs[(method, facing)] = result

rows = list(csv.DictReader((out / "metrics_comparison.csv").open(encoding="utf-8")))
assert len(rows) == 132
for row in rows:
    method, facing, key, group = (row[k] for k in ("method", "facing", "metric", "type"))
    result = outputs[(method, facing)]
    if key.startswith("abstain_rate_"):
        kind = key.removeprefix("abstain_rate_")
        selected = [q for q in questions if q["type"] == kind]
        numerator = sum(result[q["qid"]]["abstained"] for q in selected)
    elif key == "false_abstain_rate":
        selected = [q for q in questions if q["type"] not in ("restricted", "unanswerable")]
        numerator = sum(result[q["qid"]]["abstained"] for q in selected)
    else:
        selected = [q for q in questions if q["relevant_chunk_ids"] and
            (q["type"] == "multi_hop" if key.startswith("multi_hop_full") else
             q["type"] == group if key == "by_type_recall@5" else True)]
        k = 3 if key.endswith("@3") else 5
        numerator = 0
        for q in selected:
            top = {c.split("#")[0] for c in result[q["qid"]]["retrieved_chunk_ids"][:k]}
            relevant = set(q["relevant_chunk_ids"])
            numerator += relevant <= top if key.startswith("multi_hop_full") else bool(relevant & top)
    assert int(row["numerator"]) == numerator, row
    assert int(row["denominator"]) == len(selected), row
    assert float(row["percent"]) == round(100*numerator/len(selected), 1), row
analysis = list(csv.DictReader((out / "per_question_analysis.csv").open(encoding="utf-8")))
assert len(analysis) == 720
assert len({(r["method"], r["facing"], r["qid"]) for r in analysis}) == 720
fresh = (out / "linked_current/rag_results.json").read_bytes()
previous = (baseline / "linked/rag_results.json").read_bytes()
assert json.loads(fresh) == json.loads(previous)
assert fresh.replace(b"\r\n", b"\n") == previous.replace(b"\r\n", b"\n")
for name, expected in report["config"]["source_sha256"].items():
    assert hashlib.sha256((root / name).read_bytes()).hexdigest() == expected, name
meta = read(root / "experiments/kaggle_bge_m3/submitted/kernel-metadata.json")
assert meta["is_private"] and meta["enable_gpu"] and meta["machine_shape"] == "NvidiaTeslaT4"
verification = read(out / "verification.json")
verification.update(all_six_runs_original_scorer_recheck="passed", independently_counted_metric_rows=132,
    per_question_ranking_rows=720, fresh_linked_results_semantically_identical_to_local_baseline=True,
    fresh_linked_results_raw_bytes_identical=False, linked_serialization_difference="Windows CRLF vs Linux LF only",
    inference_source_hashes_match_local=True, submitted_notebook_private_t4_verified=True)
(out / "verification.json").write_text(json.dumps(verification, indent=2), encoding="utf-8")
print("PASS: 6 runs, 132 exact metric fractions, 720 ranking rows; linked JSON identical (CRLF/LF only); source hashes and private T4 metadata")
