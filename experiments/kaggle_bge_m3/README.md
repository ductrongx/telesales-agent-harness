# BGE-M3 trên Kaggle GPU

Bộ thử nghiệm độc lập; default production vẫn là linked BM25. **Đã chạy thành công trên Kaggle T4 ngày 03/11/2026, version 2, COMPLETE/exit code 0; đã tải kết quả và chấm lại bằng scorer BTC gốc.** [Bảng metrics đầy đủ và đánh giá](results/REVIEW.md), [xác minh](results/verification.json), [metadata notebook đã gửi](submitted/kernel-metadata.json). Tài khoản: `phuongthao205`; chủ dữ liệu đã xác nhận được phép upload BTC private.

Tài liệu tổng hợp/cách hỏi từng method/commit/Drive: [H??ng d?n h? th?ng RAG](../../docs/rag-system-guide.md). Full vectors/cache/ZIP/logs/notebook nhúng BTC được giữ trong [Drive ZIP](../../outputs/rag-release/sudo-rag-artifacts.zip); các bản trùng/tạm/relocated đã dọn khỏi ổ đĩa sau khi kiểm backup. Git giữ report/diagnostics/CSV/JSON và notebook template sạch. Muốn chạy `verify_outputs.py` cho full artifact, restore Drive ZIP vào `outputs/rag-restore` và truyền `--out outputs/rag-restore/experiments/kaggle_bge_m3/results`; `verify_comparison.py` vẫn chạy từ các report Git giữ lại.

Notebook nguồn: [bge_m3_benchmark.ipynb](bge_m3_benchmark.ipynb). `launch_notebook.py` tạo notebook tự chứa trong `outputs/kaggle-bge-m3/notebook` khi cần gửi lại; thư mục generated cũ đã được dọn. Bản tự chứa nhúng đúng bundle đã duyệt, không cần dataset riêng hoặc gán giấy phép cho BTC. Metadata notebook nguồn minh họa lựa chọn gắn private dataset; bản tự chứa có `dataset_sources: []`. Cả hai gọi cùng `run_benchmark.py`, không chép lại quy tắc retrieval.

## Thiết kế

- Dùng nguyên `PolicySearch`, `PolicyPipeline`, public projection, access/date/version filters, OOV/no-result gate và scorer BTC. Subclass chỉ thêm đo thời gian, inject `EmbeddingIndex` với encoder BGE. Không sửa agent graph, API, nhãn hay scorer.
- BGE dense dùng `AutoModel`, CLS pooling, L2 normalization, cosine NumPy; model `BAAI/bge-m3`, revision cố định `5617a9f61b028005a4858fdac845db406aefb181`. Theo [model card chính thức](https://huggingface.co/BAAI/bge-m3), BGE-M3 không cần instruction query; không dùng prefix E5 cho BGE.
- Một model instance trên CUDA:0, FP16 trên GPU, FP32 nếu chạy CPU chủ động. Job Kaggle bắt buộc CUDA, kiểm tra T4 qua skill. Batch ban đầu 4, cửa sổ 2048 token, lặp title tối đa 128 token, overlap 128. Bao phủ đến hết passage; mỗi canonical ID lấy max cosine các cửa sổ. Query dài cũng được window và mean-normalize. Không bỏ đuôi âm thầm.
- OOM giảm batch đến 1 và thử lại đúng các hàng chưa encode. Nếu vẫn lỗi, dừng rõ ràng; chạy lại `--max-tokens 1024` hoặc `512`, tạo cache namespace mới. Không bỏ evidence để tiếp tục.
- Tái dùng cache atomic có hash index/corpus/parser/revision/config và mapping canonical ID + projected text. Không embed raw restricted; audit chỉ có title an toàn. Cache tên thư mục `e5-cache` vì tái dùng nguyên lớp cache, nhưng khóa BGE tách hoàn toàn theo signature model.
- Hybrid dùng nguyên linked ranking + BGE dense, RRF k=60 trên toàn bộ pool đủ điều kiện rồi mới top-5. Không reranker, sparse, multivector, LLM hay labels trong inference.
- Tái sử dụng 3 baseline local, chấm lại bằng scorer gốc và kiểm hash QA/scorer/index. Chạy thêm linked mới trên cùng máy Kaggle để có đối chiếu latency cùng phần cứng. Báo cáo có 6 dòng run cho 5 phương pháp; local CPU và Kaggle GPU thuộc cohort riêng.

## Chuẩn bị và kiểm tra cục bộ

Chạy tại repository root trên PowerShell:

```powershell
.venv\Scripts\python.exe experiments\kaggle_bge_m3\create_notebook.py
.venv\Scripts\python.exe experiments\kaggle_bge_m3\prepare_bundle.py --out outputs\kaggle-bge-m3\bundle-v4
.venv\Scripts\python.exe experiments\kaggle_bge_m3\launch_notebook.py --bundle outputs\kaggle-bge-m3\bundle-v4 --owner phuongthao205
```

`prepare_bundle.py` yêu cầu thư mục đích mới; nếu đã tồn tại, dùng tên mới. Hai lệnh cuối **chỉ chuẩn bị cục bộ**, không cần đăng nhập và không upload. Bộ đã chạy: 28 file, 1.937.941 byte trước nén, khoảng 0,20 MB nén. [Manifest đã giữ lại](results/input_bundle_manifest.json) liệt kê hash/size từng file; các bundle generated cũ đã xóa:

- 7 module Python RAG hiện có và script eval hiện có.
- Index đã public-project với 99 ID; không có raw policy files.
- QA BTC và scorer gốc, cùng 12 file baseline đã có (report/results/public results/diagnostics cho 3 phương pháp).
- Encoder, runner, verifier và requirements của experiment.
- Không có `.env`, credentials, token, CRM/customer data, model cache hay repo khác. QA chứa nhãn/expected answers để scorer sử dụng; ranh giới inference chỉ nhận question + context date như eval hiện tại.

Index SHA256: `987d633af27983936e937e3a1884473464d5ce0490de9893167369a7d84ab414`.

## Đăng nhập, duyệt upload, chạy

Skill sử dụng: [kaggle-gpu/SKILL.md](../../../gpu-skills/skills/kaggle-gpu/SKILL.md). `launch_notebook.py` gọi đúng `kgpu.py`, chỉ đổi script phát ra thành notebook và dùng thư mục tạm có ACL tương thích workspace Windows. Không sửa skill gốc. Vì bundle nhỏ hơn giới hạn 20 MB, dùng private notebook payload; không gọi `kgpu data` (wrapper đó tự gán CC0 cho dataset).

Đăng nhập trong terminal trên máy này; không gửi token vào chat:

```powershell
$env:PATH = (Join-Path (Get-Location) 'outputs\kaggle-cli\venv\Scripts') + ';' + $env:PATH
$env:KAGGLE_CONFIG_DIR = Join-Path (Get-Location) 'outputs\kaggle-cli\config'
kaggle auth login
outputs\kaggle-cli\venv\Scripts\python.exe C:\sudo\gpu-skills\skills\kaggle-gpu\scripts\kgpu.py check
```

CLI cài riêng bằng `uv pip install --python outputs/kaggle-cli/venv/Scripts/python.exe 'kaggle>=2,<3' six`. `six` cần bổ sung vì CLI 2.2.5 thiếu khai báo dependency này. Config nằm dưới `outputs/`, ngoài bundle allowlist. Tài khoản Kaggle cần quyền GPU/internet; quota sau hai lần thử là 29,94/30 giờ GPU còn lại.

**Chỉ sau khi chủ dữ liệu xác nhận BTC được phép dùng trên Kaggle và duyệt upload bundle nêu trên**, chạy:

```powershell
.venv\Scripts\python.exe experiments\kaggle_bge_m3\launch_notebook.py --bundle outputs\kaggle-bge-m3\bundle-v4 --owner phuongthao205 --approve-btc-upload
```

Job private `phuongthao205/sudo-bge-m3-benchmark`, GPU T4, internet bật để tải model/pip, không competition, timeout 1.800 giây. Một GPU được dùng trong máy T4×2; không chạy distributed. Dự trù 5–25 phút phụ thuộc tải model, không bảo đảm thời lượng/quota. `--no-wait` trả quyền điều khiển ngay; kernel đang chạy chỉ hủy được trên Kaggle web.

Theo dõi và lấy output bằng skill:

```powershell
outputs\kaggle-cli\venv\Scripts\python.exe C:\sudo\gpu-skills\skills\kaggle-gpu\scripts\kgpu.py status phuongthao205/sudo-bge-m3-benchmark
.venv\Scripts\python.exe experiments\kaggle_bge_m3\collect_outputs.py --out outputs\kaggle-bge-m3\downloaded-v2
outputs\rag\retrieval-experiment\venv\Scripts\python.exe experiments\kaggle_bge_m3\verify_outputs.py --out outputs\kaggle-bge-m3\downloaded-v2\verified_artifacts
```

Chỉ tải kết quả sau trạng thái COMPLETE. Kiểm tra `status.json` có state hoàn tất, exit_code=0, `gpu_mismatch` không true và `actual_gpu` là T4; sau đó verifier chấm lại kết quả, kiểm hashes, mapping và ZIP. Chưa có output tải về thì không tuyên bố benchmark thành công.

## Metrics và artifacts

Scorer gốc giữ nguyên: 60 câu, reference date 2026-10-15, top-k=5, một worker, không LLM. Recall@3/@5 có mẫu số 59 (Q51 không có relevant IDs); multi-hop full@3/@5: 12; by-type R@5: single 25, multi-hop 12, version-conflict 6, numeric 4. Abstain restricted: 5, unanswerable: 8, false-abstain: 47. CSV ghi tử số/mẫu số và tỷ lệ. Audit và model-facing chấm riêng; abstain là kết quả extractive/rules, không chứng minh chất lượng câu trả lời. Answer-level version accuracy để null/chưa review. Đây là BTC development set, không phải held-out.

`/kaggle/working/bge_m3_outputs/` chứa đủ results BGE dense/hybrid, `metrics_comparison.csv`, `per_question_analysis.csv` (top-5 vào/ra và multi-hop fixed/lost/unchanged), `benchmark_report.json`, `embeddings.npy`, `embedding_metadata.json`, `experiment_config.json`, `README.md`, manifest hash, các report/diagnostics theo run và ZIP. Query encoding không cache; đo riêng search/rank/encoding p50/p95, passage preparation, model load, GPU allocated/reserved peak và effective batch/OOM retries. Câu bị date/OOV gate có query encoding 0 trong phân phối đủ 60; phân phối các lần thực sự encode cũng được ghi riêng. Passage encoding có thể n=0 nếu cache hit; không gọi đó là cold-build latency.

Baseline thực đo đã có:

| Phương pháp / phần cứng | Audit R@5 | Multi-hop full@5 | Pipeline p95 ms |
|---|---:|---:|---:|
| Linked (local CPU) | 88,1% | 75,0% | 17,24 |
| E5-small (local CPU) | 88,1% | 58,3% | 109,44 |
| Linked + E5 (local CPU) | 91,5% | 58,3% | 105,40 |
| BGE-M3 (Kaggle GPU) | 88,1% | 75,0% | 21,30 |
| Linked + BGE-M3 (Kaggle GPU) | 91,5% | 75,0% | 42,80 |

Hai dòng BGE thuộc cohort Kaggle GPU, khác ba dòng CPU local. Không dùng bảng này để kết luận tốc độ giữa hai loại phần cứng. Model-facing Recall@5 của linked là 86,4%; của BGE dense/hybrid là 88,1%/91,5%.

Giữ linked cho SUDO CPU-only theo bằng chứng hiện có. BGE hybrid giữ multi-hop full@5 9/12 so với E5 hybrid 7/12, nhưng unanswerable abstain giảm từ 7/8 xuống 6/8. Cần benchmark BGE CPU và review câu trả lời trước khi đổi default. Xem [REVIEW.md](results/REVIEW.md) cho mọi metric, mẫu số, QID, latency và memory.

## Kiểm thử

```powershell
outputs\rag\retrieval-experiment\venv\Scripts\python.exe -X utf8 -W ignore::ResourceWarning -m unittest tests.test_kaggle_bge_m3 tests.test_rag tests.test_rag_retrieval tests.test_rag_metrics_audit -v
```

7 test mới gồm mapping/coverage cửa sổ dài, restricted, date/version/pool/no-result, cache invalidation, deterministic RRF, OOM batch retry, allowlist và end-to-end 60 câu với scorer BTC thật. Test end-to-end dùng **vector giả**, chỉ kiểm plumbing/export và phát hiện output thiếu câu; không dùng số từ test làm metric BGE. Các test E5 integration thật vẫn cần model cache và biến môi trường như README RAG hiện có.

Lượt local trước đây có 51 test pass, 4 E5 integration skip; sau khi sửa weights, cả 7 test BGE pass lại. Raw logs được giữ trong ZIP Drive. Sau khi bổ sung CLI/dọn file, bộ hiện tại có 54 test pass, 4 skip. Kiểm tra độc lập kết quả thực đo bằng `outputs\rag\retrieval-experiment\venv\Scripts\python.exe experiments\kaggle_bge_m3\verify_comparison.py`: chấm lại cả 6 run, đếm trực tiếp tử số/mẫu số cho 132 dòng CSV, kiểm 720 dòng ranking, source hashes và private T4 metadata. Output linked mới khớp toàn bộ giá trị JSON của baseline; bytes chỉ khác CRLF Windows với LF Linux.
