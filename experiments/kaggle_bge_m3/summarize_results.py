"""Archive verified Kaggle outputs and generate full official-metric review tables."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil

from verify_outputs import verify

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main(args):
    verify(args.artifacts, ROOT / "dataset/btc/rag/qa_labeled.json", ROOT / "dataset/btc/eval/reference_eval.py")
    status = read(args.status)
    if status["state"] != "succeeded" or status["exit_code"] != 0 or status.get("gpu_mismatch") or "T4" not in status["actual_gpu"]:
        raise ValueError("Not a successful T4 execution")
    if args.out.exists():
        raise ValueError("Use a fresh archive directory")
    shutil.copytree(args.artifacts, args.out)
    shutil.copyfile(args.status, args.out / "kaggle_status.json")
    report = read(args.out / "benchmark_report.json")
    with (args.out / "metrics_comparison.csv").open(encoding="utf-8", newline="") as stream:
        cells = {(r["method"], r["facing"], r["metric"], r["type"]): r for r in csv.DictReader(stream)}
    methods = list(report["methods"])

    def cell(method, facing, key, group="all"):
        r = cells[(method, facing, key, group)]
        return f"{r['numerator']}/{r['denominator']} ({float(r['percent']):.1f}%)"

    lines = ["# Kết quả BGE-M3 thực đo trên Kaggle", "",
        "Notebook private: [phuongthao205/sudo-bge-m3-benchmark](https://www.kaggle.com/code/phuongthao205/sudo-bge-m3-benchmark), version 2 (phiên bản mới nhất khi lấy kết quả).", "",
        f"Ngày chạy: 03/11/2026, từ 22:04:01 đến 22:05:29 (Asia/Bangkok). GPU thực: {status['actual_gpu']}. Exit code 0, Kaggle COMPLETE. Benchmark subprocess {status['duration_s']} giây; khoảng 88 giây gồm setup sau khi runner bắt đầu. Quota sau hai lần thử: 29,94/30 giờ GPU còn lại.", "",
        "Version 1 lỗi trước evaluation vì revision chính thức không có safetensors. Version 2 kiểm SHA256 weights, nạp state dict với weights_only=True, và kết thúc notebook bình thường thay vì SystemExit(0). Các cảnh báo dependency gradio/diffusers của image được lưu trong run.log; benchmark chỉ dùng Torch/Transformers/NumPy, đã hoàn tất và verifier pass.", "",
        "## Chế độ đánh giá và mẫu số", "",
        "Scorer và nhãn BTC giữ nguyên; đủ 60 câu, không LLM/reranker/query rewriting. Reference date 2026-10-15, top-5, một worker, cùng projected eligible pool mỗi câu. Đây là development set, không phải held-out. Ba baseline local được chấm lại; linked_current chạy mới trên cùng máy Kaggle. Linked dùng CPU; BGE encode trên CUDA:0 FP16.", "",
        "Recall@3/@5: 59 câu có relevant IDs; Q51 không có relevant IDs vẫn nằm trong 60 câu và nhóm abstain. Multi-hop full: 12. By-type: single 25, multi_hop 12, version_conflict 6, numeric 4. Abstain restricted 5, unanswerable 8, false-abstain 47. Tử số/mẫu số dưới đây lấy từ kết quả scorer gốc; không loại restricted khỏi mẫu số recall.", ""]
    keys = ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5")
    for facing, title in (("audit", "Retrieval audit"), ("model_facing", "Retrieval model-facing/public")):
        lines += [f"## {title}", "", "| Run | Recall@3 | Recall@5 | Multi-hop full@3 | Multi-hop full@5 |",
                  "|---|---:|---:|---:|---:|"]
        for method in methods:
            lines.append("| "+method+" | "+" | ".join(cell(method, facing, key) for key in keys)+" |")
        lines += [""]
    lines += ["Audit có thể chứa ID metadata-only restricted; public chỉ gồm content được phép cấp cho pipeline. Raw restricted không được embed hoặc xuất cho model. Abstain flag giống nhau giữa hai luồng.", "",
        "## By-type Recall@5 và abstain", "",
        "By-type bốn nhóm chính thức có kết quả giống nhau giữa audit/public trong lần chạy này.", "",
        "| Run | Single | Multi-hop | Version-conflict retrieval | Numeric | Restricted abstain | Unanswerable abstain | False-abstain |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for method in methods:
        values = [cell(method, "audit", "by_type_recall@5", group) for group in ("single", "multi_hop", "version_conflict", "numeric")]
        values += [cell(method, "audit", key) for key in ("abstain_rate_restricted", "abstain_rate_unanswerable", "false_abstain_rate")]
        lines.append("| "+method+" | "+" | ".join(values)+" |")
    lines += ["", "**Answer-level version accuracy: chưa review cho các run này (null, không có tử số đã review).** Version-conflict retrieval 6/6 không có nghĩa câu trả lời đúng phiên bản 6/6. Abstain ở đây là kết quả extractive/rules, chưa chấm chất lượng diễn đạt hay tính đầy đủ của câu trả lời.", "",
        "## Thời gian và tài nguyên", "",
        "| Run | Cohort | Pipeline p50/p95 ms | Search p50/p95 ms | Query encoding p50/p95 ms |",
        "|---|---|---:|---:|---:|"]
    for method, detail in report["methods"].items():
        timing = detail["timings"]
        pair = lambda data: f"{data['p50_ms']:.2f} / {data['p95_ms']:.2f}"
        lines.append(f"| {method} | {detail['cohort']} | {pair(detail['latency'])} | {pair(timing['search']) if timing else 'Không đo riêng'} | {pair(timing['query_encoding_all_60']) if timing else 'Không đo riêng'} |")
    runtime = report["encoder_runtime"]
    lines += ["", "Không so latency CPU local với GPU Kaggle như cùng phần cứng. Cả linked_current và BGE là một lượt 60 câu theo thứ tự cố định, không randomized/repeated; số này chưa đủ để kết luận BGE nhanh hơn linked trong production. Pipeline gồm search + extractive response, loại warmup và diagnostics; search gồm eligibility + rank + query encoding. Không cache query vectors. Các số index_load_ms trong report tiêm sẵn engine chỉ đo factory trả engine, không đại diện cold index loading.", "",
        f"Model/tokenizer download + SHA verification + load: {runtime['load_ms']/1000:.2f} giây. Peak CUDA allocated {runtime['peak_allocated_bytes']:,} byte ({runtime['peak_allocated_bytes']/2**30:.3f} GiB), reserved {runtime['peak_reserved_bytes']:,} byte ({runtime['peak_reserved_bytes']/2**30:.3f} GiB). OOM retries {runtime['oom_retries']}, effective batch {runtime['effective_batch_size']}. Weights 2.271.145.830 byte; chưa đo memory/latency BGE trên CPU SUDO.", "",
        "Passage cache: 102 projected variants, 102 windows, đủ 99 canonical IDs; real corpus không cần nhiều cửa sổ cho mỗi variant ở max_tokens=2048. Long overflow được kiểm bằng regression riêng. Dense cold passage preparation 11.883,277 ms; có 3 encode calls với p50/p95 30,87 / 11.546,12 ms (mỗi call có thể nhiều batch). Hybrid dùng lại vectors, không encode passage mới; preparation 252,43 ms. Không diễn giải n=3 thành latency chứng nhận cho một passage. Query encoding thực tế có 60 mẫu ở mỗi run BGE.", "",
        "## Khác biệt multi-hop và khuyến nghị", "",
        "So linked, BGE dense sửa Q26 nhưng mất Q28; full@5 vẫn 9/12. BGE hybrid giữ nguyên cả 12 trạng thái full@5 của linked: đúng 9, thiếu Q26/Q29/Q37. So E5 dense, BGE dense khôi phục Q26 và Q36; so E5 hybrid, BGE hybrid khôi phục Q28 và Q36. Các trạng thái còn lại giữ nguyên; xem per_question_analysis.csv để biết ID vào/ra từng top-5.", "",
        "BGE hybrid tăng model-facing Recall@5 từ linked 51/59 lên 54/59 và giữ multi-hop full@5 9/12; E5 hybrid cùng Recall@5 nhưng full chỉ 7/12. Tuy nhiên BGE hybrid unanswerable abstain chỉ 6/8, thấp hơn E5 hybrid 7/8. BGE dense có false-abstain Q37 (1/47); hybrid không có false-abstain. Đây là lợi ích retrieval có đánh đổi, không phải cải thiện mọi chỉ số.", "",
        "**Khuyến nghị:** giữ linked làm default cho deployment CPU-only hiện tại: đơn giản và chưa cần model 2,27 GB. Nếu chấp nhận GPU/model lớn, BGE hybrid là ứng viên thử tiếp vì giữ multi-hop tốt hơn E5 hybrid. Chưa đủ bằng chứng đổi default: cần benchmark CPU và review câu trả lời/version/abstain. Không sửa production default trong experiment này.", "",
        "Artifacts gốc được giữ nguyên; artifact_manifest.json kiểm hashes trước khi thêm REVIEW.md/kaggle_status.json/verification.json. Model revision, weights hash, index/QA/scorer hashes và config đầy đủ ở experiment_config.json; embeddings.npy và embedding_metadata.json giữ mapping cửa sổ. ZIP chứa toàn bộ deliverables gốc.", ""]
    (args.out / "REVIEW.md").write_text("\n".join(lines), encoding="utf-8")
    verification = {"kaggle_version": 2, "kernel_state": "COMPLETE", "status": status,
        "local_original_scorer_recheck": "passed", "coverage_per_new_method": 60,
        "canonical_ids": 99, "passage_variants": 102, "embedding_rows": 102,
        "normalized_vectors_and_row_mapping": "passed", "artifact_hashes_and_zip": "passed",
        "qa_and_scorer_unchanged": True, "version_accuracy": None,
        "weights_sha256": report["config"]["encoder"]["weights_sha256"],
        "archive_zip_sha256": hashlib.sha256((args.out / "bge_m3_outputs.zip").read_bytes()).hexdigest(),
        "quota_remaining_gpu_hours_after_run": 29.94}
    (args.out / "verification.json").write_text(json.dumps(verification, indent=2), encoding="utf-8")
    print(f"Verified archive and full metrics review: {args.out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--status", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    main(parser.parse_args())
