# Thực nghiệm RAG BTC — 03/11/2026

> Báo cáo lượt triển khai lexical ban đầu, giữ nguyên số đo lịch sử. Thử nghiệm độc lập E5/hybrid mới ở [dense_experiment.md](dense_experiment.md); bảng đối chiếu tất cả metrics và mẫu số ở [README](README.md#kiểm-chứng-đầy-đủ-metrics-btc).

Ngày nghiệp vụ của tất cả lượt: **2026-10-15**. 14 tài liệu, 99 chunk, đủ 60/60 qid cho mỗi cấu hình. Đây là tập phát triển BTC đã dùng để phân tích/tune, không phải held-out.

## Kết quả chạy thật

| Cấu hình | R@3 | R@5 | Multi-hop full@3 | Full@5 | Abstain restricted | Abstain unanswerable | False abstain | p50 / p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | 83.1% | 86.4% | 41.7% | 66.7% | 100.0% | 75.0% | 0.0% | 9.8 / 14.2 |
| fields | 79.7% | 86.4% | 41.7% | 66.7% | 100.0% | 75.0% | 0.0% | 19.3 / 24.6 |
| selected | 81.4% | 88.1% | 41.7% | 75.0% | 100.0% | 75.0% | 0.0% | 18.5 / 31.5 |
| selected_llm | 81.4% | 88.1% | 41.7% | 75.0% | 100.0% | 87.5% | 14.9% | 3099.7 / 5461.7 |

Ba cấu hình đầu cùng dùng câu trả lời trích dẫn trực tiếp, không gọi model. `selected_llm` giữ nguyên retrieval selected, thay bước trả lời bằng gateway LLM và các guard; không quy thay đổi abstention cho retrieval. p95 trên 60 câu là số đo của lượt chạy này, không chứng nhận SLA production. Extractive run dùng 1 worker, live run dùng 4 workers; không so độ trễ như cùng một chế độ tải.

## Quyết định lựa chọn

Chọn `linked`, top-k=5: Recall@5 tăng 1,7 điểm phần trăm và multi-hop full@5 tăng 8,3 điểm so với BM25. Đánh đổi: Recall@3 giảm 1,7 điểm; CPU/độ phức tạp tăng nhẹ, không có dependency mới. `fields` riêng không tốt hơn baseline nên không chọn; giữ switch để tái lập ablation, field scoring là thành phần của linked. Không thêm vector DB, model embedding hay reranker khi chưa có thực nghiệm chứng minh lợi ích.

## Recall theo nhóm của cấu hình chọn

| Nhóm | Audit R@3 | Audit R@5 | Public R@3 | Public R@5 |
|---|---:|---:|---:|---:|
| single | 88.0% | 92.0% | 88.0% | 92.0% |
| multi_hop | 83.3% | 91.7% | 83.3% | 91.7% |
| version_conflict | 100.0% | 100.0% | 100.0% | 100.0% |
| unanswerable | 85.7% | 100.0% | 85.7% | 100.0% |
| restricted | 20.0% | 40.0% | 20.0% | 20.0% |
| numeric | 75.0% | 75.0% | 75.0% | 75.0% |

Audit chỉ xếp hạng ID/metadata restricted, không chứa raw text trong model context. Public-only Recall@5 tổng thể là 86.4%. Không hy sinh quyền để tăng Recall. BTC tính Recall trên 59 câu có relevant IDs; Q51 không có ID liên quan. Mỗi run vẫn thực thi đủ 60 câu.

## Model, usage và chi phí

Alias `fast`, model thực tế: gpt-4.1-mini-2025-04-14. Temperature=0, max_tokens=850, 4 workers. 51 model calls; 88696 input tokens, 7403 output tokens. Chi phí gateway báo cho **lượt cuối này**: 0.0284304 USD; không phải tổng hóa đơn cả phiên phát triển. Các run trích dẫn trực tiếp: 0 model calls / 0 USD. Model output và chi phí cache có thể thay đổi khi chạy lại.

Các lượt debug trước đó phát hiện citation thiếu ký hiệu inline, flag abstain không khớp câu trả lời, nhầm từ kích thước với thuốc, nhầm ngày nhận với ngày tạo, và lỗi hiểu tháng đơn khi chọn bảo hành. Đã sửa/kiểm regression. Các lượt debug không được trình bày thành run thành công. Run bàn giao có `pipeline_errors={}`; không sửa kết quả model thủ công để làm đẹp metric.

## Review phiên bản độc lập với Recall

6/6 câu chọn đúng phiên bản/quy tắc (**100% version accuracy trên tập đã tune**). Codex đọc câu trả lời thực tế và đối chiếu CL-01/03/04, DT-01/03/04, DT-OLD-01; không phải đánh giá mù bởi reviewer độc lập. Chi tiết đầy đủ gồm câu trả lời, ngày, version, nguồn, kết luận và caveat: [version_review.json](evaluation/selected_llm/version_review.json).

Q38 còn yêu cầu thêm ngày không cần thiết cho câu hỏi policy chung. Q43 chọn đúng bản cũ 14 ngày nhưng hỏi ngày nhận trước khi kết luận đủ điều kiện; expected_answer BTC kết luận được. Giữ điều kiện theo nguồn gốc vì ngày tạo đơn không chứng minh ngày nhận. Version accuracy không được dùng để tuyên bố toàn bộ câu trả lời/eligibility đúng.

## Lỗi còn lại và giới hạn

- Không có relevant ID trong audit top-5: Q14, Q21, Q26, Q53, Q54, Q56, Q57.
- False abstain theo nhãn BTC: Q26, Q37, Q39, Q43, Q57, Q58, Q60.
- Nhóm unanswerable chưa abstain: Q51.
- Multi-hop có thể lấy đúng một nhánh nhưng thiếu nhánh còn lại; xem diagnostics thay vì chỉ nhìn Recall tổng.
- Q26 thiếu policy vận chuyển trong top-k. Q57–60 cần dữ liệu giá/catalog hoặc pricing tools cho phần báo giá/chọn rẻ nhất; chỉ trả quy tắc hoặc abstain phần thiếu, chưa nối commerce tool vào package này.
- BM25 có thể trả nội dung cùng chủ đề cho câu ngoài corpus. Chế độ trích dẫn không thay thế được kiểm chứng đầy đủ câu trả lời; LLM vẫn có thể diễn giải sai dù citation hợp lệ.
- Parser/rules dành cho corpus BTC; corpus thay đổi rule ngày phải được review, không phải ingestion policy tự động cho mọi tổ chức. Khoảng lịch sử không có nguồn đầy đủ không được suy diễn.
- Chưa đo production concurrency hoặc đánh giá trên held-out. Lượt lịch sử này chưa dùng dense/hybrid; thử nghiệm bổ sung đã có ở tài liệu riêng. Chưa dùng reranker.

## Bằng chứng và tái lập

Mỗi thư mục [evaluation/](evaluation/) có `rag_results.json`, report và diagnostics thực. Report ghi command, hash corpus/scorer/code/QA, parser version, thời điểm UTC và cấu hình. Ngày báo cáo ở đây là 03/11/2026 theo Asia/Bangkok. Scorer BTC gốc được gọi bằng `rag_eval()` mà không chỉnh sửa; version review và group metrics bổ sung tách riêng.

Lệnh chạy thật từ repo root (Windows):

```powershell
.venv\Scripts\python.exe -X utf8 scripts/ingest_policy.py
.venv\Scripts\python.exe -X utf8 scripts/eval_rag.py --method bm25 --out outputs/rag/release_bm25
.venv\Scripts\python.exe -X utf8 scripts/eval_rag.py --method fields --out outputs/rag/release_fields
.venv\Scripts\python.exe -X utf8 scripts/eval_rag.py --method linked --out outputs/rag/release_linked
.venv\Scripts\python.exe -X utf8 scripts/eval_rag.py --method linked --live-model --workers 4 --out outputs/rag/release_llm
.venv\Scripts\python.exe -X utf8 -m unittest tests.test_rag tests.test_agent_contracts tests.test_result_guard tests.test_evidence_sanitation -v
```

47 tests pass (29 RAG + 18 contract/guard/sanitation), xem [tests.txt](evaluation/tests.txt). Smoke load index rồi gọi API với đơn mới/đơn cũ/thiếu ngày/restricted/no-result đã pass, xem [smoke.json](evaluation/smoke.json). `compileall` và `git diff --check` đã chạy thành công. Không thay dataset, đáp án, scorer, agent loop hoặc dependency.
