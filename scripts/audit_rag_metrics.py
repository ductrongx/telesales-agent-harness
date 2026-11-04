"""Re-score saved outputs with the unchanged BTC scorer and document exact counts.

This is evaluation-only: labels never enter retrieval. Saved answers/rankings are
read without regenerating them, and no model is called. Pending version reviews
remain pending; Recall on version_conflict is never called version accuracy.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / "dataset/btc/rag/qa_labeled.json"
SCORER = ROOT / "dataset/btc/eval/reference_eval.py"
OFFICIAL = ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5",
            "by_type_recall@5", "abstain_rate_restricted", "abstain_rate_unanswerable", "false_abstain_rate")
TYPES = ("single", "multi_hop", "version_conflict", "numeric")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def counts(questions, results):
    def top(q, k):
        # Exact BTC rule: take k results first, then map suffixes back to IDs.
        return {c.split("#")[0] for c in results[q["qid"]]["retrieved_chunk_ids"][:k]}
    relevant = [q for q in questions if q["relevant_chunk_ids"]]
    multi = [q for q in relevant if q["type"] == "multi_hop"]
    output = {}
    def record(name, subset, predicate):
        hit = [q["qid"] for q in subset if predicate(q)]
        output[name] = {"numerator": len(hit), "denominator": len(subset),
                        "value": round(100*len(hit)/len(subset), 1) if subset else None,
                        "matching_qids": hit}
    for k in (3, 5):
        record(f"recall@{k}", relevant, lambda q: bool(set(q["relevant_chunk_ids"]) & top(q, k)))
        record(f"multi_hop_full_recall@{k}", multi, lambda q: set(q["relevant_chunk_ids"]) <= top(q, k))
    for group in TYPES:
        record(f"by_type_recall@5/{group}", [q for q in relevant if q["type"] == group],
               lambda q: bool(set(q["relevant_chunk_ids"]) & top(q, 5)))
    for group in ("restricted", "unanswerable"):
        record("abstain_rate_"+group, [q for q in questions if q["type"] == group],
               lambda q: results[q["qid"]]["abstained"])
    record("false_abstain_rate", [q for q in questions if q["type"] not in ("restricted", "unanswerable")],
           lambda q: results[q["qid"]]["abstained"])
    return output


def verify_counts(counted, official):
    for key, item in counted.items():
        if "/" in key:
            parent, child = key.split("/", 1)
            value = official[parent][child]
        else:
            value = official[key]
        if value != item["value"]:
            raise ValueError(f"Independent count disagrees with BTC scorer for {key}")


def review_status(directory, questions, results):
    expected = {q["qid"]: q for q in questions if q["type"] == "version_conflict"}
    path = directory / "version_review.json"
    if not path.exists():
        return {"status": "not_reviewed", "eligible_questions": len(expected), "accuracy": None}
    rows = read(path)
    if len(rows) != len(expected) or {r["qid"] for r in rows} != set(expected):
        raise ValueError(f"Incomplete version review: {path}")
    for row in rows:
        if row["answer"] != results[row["qid"]]["answer"]:
            raise ValueError(f"Review is for a different answer: {path}/{row['qid']}")
        if row.get("expected_answer") != expected[row["qid"]]["expected_answer"]:
            raise ValueError(f"Review expected answer does not match unchanged BTC labels: {path}")
    completed = [r for r in rows if r["verdict"] in ("correct_version", "incorrect_version")]
    if len(completed) != len(expected):
        return {"status": "pending_manual_review", "eligible_questions": len(expected),
                "reviewed": len(completed), "accuracy": None}
    correct = sum(r["verdict"] == "correct_version" for r in completed)
    accuracy = round(100*correct/len(expected), 1)
    summary_path = directory / "version_summary.json"
    if summary_path.exists():
        summary = read(summary_path)
        if (summary["correct"], summary["total"], summary["version_accuracy"]) != (correct, len(expected), accuracy):
            raise ValueError(f"Version summary disagrees with completed review: {summary_path}")
    return {"status": "separately_reviewed", "correct": correct, "total": len(expected),
            "accuracy": accuracy, "review_path": str(path.relative_to(ROOT)),
            "method": "Existing Codex source-based semantic review, not independent blind review or BTC automated scoring",
            "scope": "Version/rule selection only; Q38 unnecessary clarification and Q43 missing-receipt-date caveat retained"}


def audit(root):
    questions = read(QA)["questions"]
    qids = {q["qid"] for q in questions}
    if len(qids) != 60 or len(questions) != 60:
        raise ValueError("Expected 60 distinct BTC questions")
    spec = importlib.util.spec_from_file_location("btc_audit_scorer", SCORER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    qa_hash = hashlib.sha256(QA.read_bytes()).hexdigest()
    scorer_hash = hashlib.sha256(SCORER.read_bytes()).hexdigest()
    scratch = ROOT / "outputs/rag/metrics-audit"
    scratch.mkdir(parents=True, exist_ok=True)
    audits = {}
    for path in sorted(root.rglob("report.json")):
        report = read(path)
        results_path = path.parent / "rag_results.json"
        results = read(results_path)
        if set(results) != qids:
            raise ValueError(f"Missing/extra qids in {results_path}; BTC Recall could otherwise silently skip missing results")
        for qid, result in results.items():
            if type(result.get("abstained")) is not bool or not isinstance(result.get("answer"), str):
                raise ValueError(f"Invalid real pipeline output: {results_path}/{qid}")
        config = report["config"]
        if config["qa_sha256"] != qa_hash or config["scorer_sha256"] != scorer_hash:
            raise ValueError(f"Saved report used a different scorer/QA: {path}")
        rescored = module.rag_eval(str(QA), str(results_path))
        for key in OFFICIAL:
            if report[key] != rescored[key]:
                raise ValueError(f"Stored official metric disagrees with BTC: {path}/{key}")
        counted = counts(questions, results)
        verify_counts(counted, rescored)
        diagnostics = read(path.parent / "diagnostics.json")
        if set(diagnostics) != qids:
            raise ValueError(f"Incomplete diagnostics: {path.parent}")
        public = {qid: dict(result, retrieved_chunk_ids=[h["chunk_id"] for h in diagnostics[qid]["public_hits"]])
                  for qid, result in results.items()}
        public_path = scratch / (hashlib.sha256(str(path).encode()).hexdigest()+".json")
        public_path.write_text(json.dumps(public, ensure_ascii=False), encoding="utf-8")
        public_score = module.rag_eval(str(QA), str(public_path))
        public_counts = counts(questions, public)
        verify_counts(public_counts, public_score)
        if "model_facing" in report:
            for key in OFFICIAL:
                if report["model_facing"][key] != public_score[key]:
                    raise ValueError(f"Model-facing metric disagrees with BTC: {path}/{key}")
        for k in (3, 5):
            for group in ("all", "single", "multi_hop", "version_conflict", "numeric", "restricted", "unanswerable"):
                qs = [q for q in questions if q["relevant_chunk_ids"] and (group == "all" or q["type"] == group)]
                n = sum(bool(set(q["relevant_chunk_ids"]) & {c.split("#")[0] for c in public[q["qid"]]["retrieved_chunk_ids"][:k]}) for q in qs)
                value = round(100*n/len(qs), 1) if qs else None
                if report["public_only"][f"{group}_recall@{k}"] != value:
                    raise ValueError(f"Stored public-only metric mismatch: {path}/{group}/@{k}")
        label = path.parent.relative_to(root).as_posix()
        audits[label] = {"status": "verified_against_original_btc_scorer", "coverage": "60/60",
                         "mode": config["generator"], "method": config["method"],
                         "model_calls": report["usage"]["model_calls"] if "model_calls" in report["usage"] else
                             sum("model" in d["usage"] for d in diagnostics.values()),
                         "call_date": config["call_date"], "report_path": path.relative_to(ROOT).as_posix(),
                         "audit_metrics": counted, "model_facing_metrics": public_counts,
                         "version_review": review_status(path.parent, questions, results)}
    return {"qa_sha256": qa_hash, "scorer_sha256": scorer_hash, "reports_verified": len(audits),
            "question_counts": dict(Counter(q["type"] for q in questions)),
            "excluded_from_recall_only": [q["qid"] for q in questions if not q["relevant_chunk_ids"]],
            "runs": audits}


def metric(item):
    return f"{item['numerator']}/{item['denominator']} ({str(item['value']).replace('.', ',')}%)"


def markdown(audited):
    runs = audited["runs"]
    lines = ["## Kiểm chứng đầy đủ metrics BTC", "",
             f"Đã tính lại **{len(runs)} báo cáo** từ `rag_results.json` đã lưu bằng `rag_eval()` trong BTC scorer nguyên bản; không chạy lại LLM và không sửa câu trả lời, scorer hoặc nhãn. Tất cả khớp metrics chính thức và có đủ **60/60 qid**. Các bảng ghi **tử số/mẫu số (phần trăm)**.", "",
             "### Định nghĩa và mẫu số", "",
             "- Recall@3/@5: có ít nhất một ID liên quan trong top-k; mẫu số **59**, gồm cả restricted/unanswerable có nhãn nguồn. **Q51** không có relevant IDs nên chỉ bị loại khỏi Recall, vẫn được chạy và được tính vào abstain unanswerable.",
             "- Multi-hop full recall@3/@5: phải có tất cả ID liên quan trong top-k; mẫu số **12**.",
             "- `by_type_recall@5` chính thức: single **25**, multi_hop **12**, version_conflict **6**, numeric **4**. Scorer không xuất by-type Recall cho hai nhóm còn lại; bảng 6 nhóm trong báo cáo thử nghiệm là chỉ số bổ sung.",
             "- Abstain restricted: **5** câu; abstain unanswerable: **8** câu, có Q51. False-abstain: **47** câu thuộc single/multi_hop/version_conflict/numeric.",
             "- BTC lấy đúng top-k rồi ánh xạ `id.split('#')[0]`; không bỏ ID trước khi tính vị trí. Script kiểm đủ qid trước khi chấm vì scorer có thể bỏ câu thiếu khỏi mẫu số Recall.",
             "- Abstain được chấm từ cờ `abstained`, không phải scorer tự đánh giá đúng/sai nội dung trả lời. Recall của version_conflict không phải version accuracy.", "",
             "### Chế độ đánh giá", "", "| Run | Retrieval | Trả lời | LLM calls | Ngày nghiệp vụ | Coverage |", "|---|---|---|---:|---|---|"]
    for name, run in runs.items():
        mode = "LLM qua gateway + rules/guards" if run["mode"] == "llm" else "Trích dẫn trực tiếp, không LLM"
        lines.append(f"| {name} | {run['method']} | {mode} | {run['model_calls']} | {run['call_date']} | {run['coverage']} |")
    lines += ["", "Các run `retrieval_experiment/*` là thử nghiệm mới, cùng index và candidate pool, CPU, 1 worker, top-k=5. Các run còn lại được tái chấm từ kết quả lịch sử; không so độ trễ khác chế độ tải như cùng một benchmark. Toàn bộ là tập BTC phát triển đã được dùng để phân tích/tune, chưa phải held-out.", "",
              "### Retrieval chính thức — ranking audit", "", "| Run | Recall@3 | Recall@5 | Multi-hop full@3 | Multi-hop full@5 |", "|---|---:|---:|---:|---:|"]
    for name, run in runs.items():
        lines.append(f"| {name} | " + " | ".join(metric(run["audit_metrics"][k]) for k in
                     ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5")) + " |")
    lines += ["", "### `by_type_recall@5` chính thức — ranking audit", "", "| Run | Single | Multi-hop | Version conflict | Numeric |", "|---|---:|---:|---:|---:|"]
    for name, run in runs.items():
        lines.append(f"| {name} | " + " | ".join(metric(run["audit_metrics"]["by_type_recall@5/"+t]) for t in TYPES) + " |")
    lines += ["", "### Abstain chính thức và version accuracy review riêng", "", "| Run | Restricted abstain | Unanswerable abstain | False-abstain | Version accuracy |", "|---|---:|---:|---:|---|"]
    for name, run in runs.items():
        review = run["version_review"]
        version = (f"{review['correct']}/{review['total']} ({review['accuracy']}%), review riêng" if review["status"] == "separately_reviewed"
                   else "Chưa review riêng (6 câu)")
        lines.append(f"| {name} | " + " | ".join(metric(run["audit_metrics"][k]) for k in
                     ("abstain_rate_restricted", "abstain_rate_unanswerable", "false_abstain_rate")) + f" | {version} |")
    lines += ["", "**Version accuracy 6/6 chỉ áp dụng cho `selected_llm` đã có review nguồn riêng.** Audit xác nhận review có đủ 6 qid, đúng câu trả lời đã lưu, expected answer khớp nhãn gốc và summary khớp verdict. Codex đã đối chiếu rule/version; đây không phải review mù độc lập hay metric do BTC tự chấm. Q38/Q39 hỏi thêm ngày không cần thiết; Q43 chọn đúng bản cũ 14 ngày nhưng còn điều kiện ngày nhận. Kết quả này không chứng minh toàn bộ câu trả lời hoặc quyết định eligibility đúng. Không gán 100% version accuracy cho E5/hybrid chỉ vì Recall nhóm version_conflict là 100%. Xem [đối chiếu từng câu và nguồn](evaluation/version_review_audit.md).", "",
              "### Retrieval model-facing — tính lại bằng cùng scorer", "", "| Run | Public Recall@3 | Public Recall@5 | Public multi-hop full@3 | Public multi-hop full@5 |", "|---|---:|---:|---:|---:|"]
    for name, run in runs.items():
        lines.append(f"| {name} | " + " | ".join(metric(run["model_facing_metrics"][k]) for k in
                     ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5")) + " |")
    lines += ["", "Ranking audit có thể có ID restricted từ metadata-only; context model-facing chỉ có public hits đã lọc. Hai ranking giữ đúng thứ tự thực của từng luồng. Mẫu số vẫn theo cùng QA/scorer, không loại restricted khỏi mẫu số để làm đẹp điểm. Abstain flags giữ nguyên giữa hai luồng.", "",
              "Bằng chứng máy đọc được, tử số, mẫu số, qid đóng góp và trạng thái review: [metrics_audit.json](evaluation/metrics_audit.json). Chạy lại từ repo root:", "", "```powershell", ".venv\\Scripts\\python.exe scripts/audit_rag_metrics.py --update-readme", "```"]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "src/ecommerce_callcenter_agent/rag/evaluation")
    parser.add_argument("--update-readme", action="store_true")
    args = parser.parse_args()
    audited = audit(args.root.resolve())
    (args.root / "metrics_audit.json").write_text(json.dumps(audited, ensure_ascii=False, indent=2), encoding="utf-8")
    section = markdown(audited)
    (args.root / "metrics_audit.md").write_text(section.replace("(evaluation/", "(")+"\n", encoding="utf-8")
    if args.update_readme:
        readme = ROOT / "src/ecommerce_callcenter_agent/rag/README.md"
        start, end = "<!-- BTC_METRICS_AUDIT_START -->", "<!-- BTC_METRICS_AUDIT_END -->"
        text = readme.read_text(encoding="utf-8")
        block = start + "\n" + section + "\n" + end
        if start in text and end in text:
            text = text[:text.index(start)] + block + text[text.index(end)+len(end):]
        else:
            text = text.rstrip() + "\n\n" + block + "\n"
        readme.write_text(text, encoding="utf-8")
    print(json.dumps({"reports_verified": audited["reports_verified"], "status": "all official metrics match BTC",
                      "version_accuracy": "Only the existing selected_llm review is completed; pending reviews are not inferred from Recall"}))
