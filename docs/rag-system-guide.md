# Tổng hợp RAG: hoạt động, kết quả và cách chạy

## 1. Hệ thống hoạt động như thế nào?

```mermaid
flowchart LR
  A[14 file policy BTC] --> B[Ingestion và public projection]
  B --> C[Index JSON: 99 canonical chunk ID]
  Q[Question + ngày nghiệp vụ] --> D[Lọc quyền và phiên bản]
  C --> D
  D --> E[Linked / E5 / BGE / Hybrid RRF]
  E --> F[Top-5 và kiểm applicability lần cuối]
  F --> G[Extractive hoặc LLM tùy chọn]
```

1. **Ingestion:** mỗi mục `## [XX-nn]` giữ một canonical ID BTC. Index JSON có hash corpus/source, parser version và metadata ngày; rebuild atomic, không trộn index cũ/mới. Giữ đủ 99 ID để scorer so đúng evidence.
2. **Public projection:** loại body nội bộ trước khi tạo index/embedding. Ví dụ NB-02 chỉ giữ sản phẩm/ngày hàng về được phép công bố, bỏ số lượng/nhà cung cấp. Audit chỉ cấp ID/title an toàn, không cấp raw restricted body.
3. **Ngày/phiên bản:** `call_date` là thời điểm tư vấn; `order_created_at` chọn chính sách cho đơn cũ. Thiếu ngày cần thiết thì hỏi bổ sung. Mốc đổi trả 01/10/2026, bảo hành 01/08/2026 và COD 15/09/2026 được xử lý bằng code.
4. **Cùng candidate pool:** mọi phương pháp chỉ nhận passage đã project/lọc đúng quyền/ngày. Query không phù hợp giữ hành vi no-result. Labels/expected answers BTC chỉ dùng trong scorer/phân tích sau inference.
5. **Rank:** linked BM25 có trọng số heading/phrase và liên kết tham chiếu; dense dùng cosine NumPy. Hybrid fuse toàn bộ ranking linked+dense bằng RRF `k=60`, rồi mới lấy top-5. Không dùng vector database.
6. **Trả lời:** mặc định CLI dùng extractive/rules, trích nội dung/ID nguồn, không gọi LLM. Có contract từ chối nội bộ/y tế, thiếu context/no-result. `--live-model` là chế độ eval riêng có gọi LLM và cần key/cấu hình hiện có.

| Cấu hình | Model/thuật toán | Encode |
|---|---|---|
| `linked` | BM25 + fields/phrases + links | Không embedding/Torch |
| `e5` | `intfloat/multilingual-e5-small`, 384 chiều | `passage: ` / `query: `, mean pooling, normalize, cửa sổ 512 token |
| `hybrid` | Linked + E5 | RRF k=60 |
| `bge` | `BAAI/bge-m3`, 1024 chiều | CLS, không prefix, normalize, cửa sổ 2048 token; CUDA FP16 hoặc CPU FP32 |
| `bge-hybrid` | Linked + BGE | RRF k=60 |

Dense cache gắn với hash **bytes index + corpus + parser + model revision/config**. Một variant là canonical ID + projected text. Cửa sổ giữ nguyên ID, lấy max-window cosine; E5 overlap 64, BGE overlap 128 token. Query vectors không cache. BGE kiểm SHA256 weights và nạp bằng `weights_only=True`; OOM giảm batch, không bỏ evidence.

## 2. Kết quả thực đo

Scorer nguyên bản: `dataset/btc/eval/reference_eval.py`; labels không sửa. Đủ **60 câu**, không LLM, reference date **2026-10-15**, top-5, một worker. Đây là development set, không phải held-out. Recall có mẫu số **59** vì Q51 không có relevant IDs; Q51 vẫn chạy/chấm abstain. Multi-hop full: **12** câu.

| Phương pháp | Audit R@3 | Audit R@5 | Public R@5 | Multi-hop full@3 | Multi-hop full@5 |
|---|---:|---:|---:|---:|---:|
| Linked | 48/59 (81,4%) | 52/59 (88,1%) | 51/59 (86,4%) | 5/12 (41,7%) | 9/12 (75,0%) |
| E5 | 49/59 (83,1%) | 52/59 (88,1%) | 52/59 (88,1%) | 2/12 (16,7%) | 7/12 (58,3%) |
| E5 hybrid | 49/59 (83,1%) | 54/59 (91,5%) | 54/59 (91,5%) | 4/12 (33,3%) | 7/12 (58,3%) |
| BGE | 51/59 (86,4%) | 52/59 (88,1%) | 52/59 (88,1%) | 7/12 (58,3%) | 9/12 (75,0%) |
| BGE hybrid | 50/59 (84,7%) | 54/59 (91,5%) | 54/59 (91,5%) | 6/12 (50,0%) | 9/12 (75,0%) |

Public R@3 bằng audit R@3 trong cả năm run; multi-hop full@3/@5 cũng bằng nhau giữa audit/public. Audit có thể chứa ID restricted metadata-only; public là context thực cấp cho pipeline. Không loại restricted khỏi mẫu số recall để tăng điểm.

| Phương pháp | Single R@5 /25 | Multi-hop R@5 /12 | Version retrieval R@5 /6 | Numeric R@5 /4 | Restricted abstain /5 | Unanswerable abstain /8 | False-abstain /47 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Linked | 23/25 | 11/12 | 6/6 | 3/4 | 5/5 | 6/8 | 0/47 |
| E5 | 25/25 | 10/12 | 6/6 | 4/4 | 5/5 | 6/8 | 1/47 |
| E5 hybrid | 25/25 | 11/12 | 6/6 | 4/4 | 5/5 | 7/8 | 0/47 |
| BGE | 25/25 | 10/12 | 6/6 | 4/4 | 5/5 | 7/8 | 1/47 |
| BGE hybrid | 25/25 | 11/12 | 6/6 | 4/4 | 5/5 | 6/8 | 0/47 |

By-type và abstain trong bảng giống nhau giữa audit/public. **Answer-level version accuracy chưa review cho các run extractive trên**; retrieval 6/6 không chứng minh câu trả lời đúng phiên bản 6/6. Lượt `selected_llm` lịch sử có review riêng với giới hạn tại [version_review_audit.md](../src/ecommerce_callcenter_agent/rag/evaluation/version_review_audit.md); không gán review đó cho E5/BGE.

| Run/phần cứng | Pipeline p50 / p95 (ms) |
|---|---:|
| Linked, CPU local cũ | 13,76 / 17,24 |
| E5, CPU local cũ | 58,48 / 109,44 |
| E5 hybrid, CPU local cũ | 81,68 / 105,40 |
| Linked, CPU trên máy Kaggle | 47,12 / 88,42 |
| BGE, Kaggle Tesla T4 | 20,05 / 21,30 |
| BGE hybrid, Kaggle Tesla T4 | 37,65 / 42,80 |

Số đo loại passage warmup, bao gồm query encoding. Không so CPU local với GPU Kaggle như cùng phần cứng; một lượt 60 câu, thứ tự cố định cũng chưa chứng minh BGE nhanh hơn linked trong production. BGE peak GPU allocated **1,106 GiB**, reserved **1,139 GiB**; weights khoảng **2,27 GB**. Download/checksum/load **31,61 giây**, cold passage preparation **11,88 giây**. Cache thực: 102 projected variants/windows, đủ 99 canonical IDs, không OOM.

**Khuyến nghị:** giữ linked cho SUDO CPU-only vì đơn giản. BGE hybrid là ứng viên thử tiếp nếu chấp nhận model/GPU lớn: khôi phục Q28/Q36 so với E5 hybrid, giữ full@5 9/12, nhưng unanswerable abstain giảm 7/8 → 6/8. BGE dense sửa Q26 và mất Q28 so với linked. Cần đo BGE CPU/review câu trả lời trước khi đổi default.

Bằng chứng: [BGE review đầy đủ](../experiments/kaggle_bge_m3/results/REVIEW.md), [metrics CSV](../experiments/kaggle_bge_m3/results/metrics_comparison.csv), [ranking từng câu](../experiments/kaggle_bge_m3/results/per_question_analysis.csv), [verification](../experiments/kaggle_bge_m3/results/verification.json), [audit 7 run lịch sử](../src/ecommerce_callcenter_agent/rag/evaluation/metrics_audit.md).

## 3. Cài đặt và tạo index

Chạy từ repository root, PowerShell:

```powershell
uv sync --locked
uv run python scripts/ingest_policy.py
# Với E5/BGE:
uv sync --locked --extra rag-e5
```

Index mặc định: `outputs/rag/index.json`. Extra tên `rag-e5` chứa NumPy/Torch/Transformers và dùng được cho cả BGE. Model public tự tải lần đầu; cần internet/dung lượng đĩa. E5 hiện chạy CPU; BGE tự chọn CUDA nếu có. Với các lệnh mặc định, index/model/vector cache nằm trong `outputs/`. Không cần dữ liệu Drive để chạy mới từ corpus.

## 4. Hỏi thử từng cấu hình

**Dùng `--method`, không có cờ `--bge`.** CLI mới chạy một câu, không LLM và không sửa cấu hình agent:

```powershell
uv run python scripts/query_policy.py "Thời hạn đổi trả là bao lâu?" --method linked
uv run --extra rag-e5 python scripts/query_policy.py "Thời hạn đổi trả là bao lâu?" --method e5
uv run --extra rag-e5 python scripts/query_policy.py "Thời hạn đổi trả là bao lâu?" --method hybrid
uv run --extra rag-e5 python scripts/query_policy.py "Thời hạn đổi trả là bao lâu?" --method bge
uv run --extra rag-e5 python scripts/query_policy.py "Thời hạn đổi trả là bao lâu?" --method bge-hybrid
```

Ví dụ đơn cũ:

```powershell
uv run python scripts/query_policy.py "Đơn này áp dụng đổi trả bao lâu?" --method linked --call-date 2026-10-15 --order-created-at 2026-09-20 --top-k 5
```

JSON trả status, answer, abstained, public hits, score, version/metadata. Ngày mặc định là **2026-10-15** để tái hiện benchmark; khi dùng cho cuộc gọi thực, truyền `--call-date` đúng ngày nghiệp vụ. `--audit` chỉ dành cho người đánh giá tin cậy: thêm ID metadata-only, không trả raw restricted body. BGE là adapter experiment được inject từ CLI; public `PolicySearch(method=...)` không thêm method mới vào contract production.

## 5. Eval 60 câu và Kaggle

`eval_rag.py` nhận `bm25`, `fields`, `linked`, `e5`, `hybrid`; **không nhận `--method bge`**. `bm25`/`fields` là ablation lịch sử.

```powershell
uv run python scripts/eval_rag.py --method linked --out outputs/rag/eval-linked
uv run --extra rag-e5 python scripts/eval_rag.py --method e5 --warmup --out outputs/rag/eval-e5
uv run --extra rag-e5 python scripts/eval_rag.py --method hybrid --warmup --out outputs/rag/eval-hybrid
uv run --extra rag-e5 python scripts/compare_rag_retrieval.py
```

Eval BGE dùng runner riêng: tái sử dụng baseline local đã xác minh và chạy linked mới + BGE dense/hybrid. Runner không tự upload:

```powershell
uv run --extra rag-e5 python experiments/kaggle_bge_m3/run_benchmark.py --index outputs/rag/index.json --out outputs/rag/bge-benchmark
```

Thêm `--require-gpu` để dừng nếu không có CUDA; `--max-tokens 1024` để giảm memory khi OOM. Kaggle đã chạy thành công private [phuongthao205/sudo-bge-m3-benchmark](https://www.kaggle.com/code/phuongthao205/sudo-bge-m3-benchmark), version 2, exit code 0. [Hướng dẫn Kaggle](../experiments/kaggle_bge_m3/README.md) giải thích bundle/đăng nhập/gửi lại; chỉ upload bundle allowlist, không upload cả repo.

LLM eval tùy chọn, có chi phí và khác các bảng no-LLM:

```powershell
uv run python scripts/eval_rag.py --method linked --live-model --out outputs/rag/eval-llm
```

## 6. Test và verify

```powershell
uv run --extra rag-e5 python -W ignore::ResourceWarning -m unittest tests.test_rag tests.test_rag_retrieval tests.test_rag_metrics_audit tests.test_kaggle_bge_m3 tests.test_query_policy -v
uv run python scripts/audit_rag_metrics.py
uv run --extra rag-e5 python experiments/kaggle_bge_m3/verify_comparison.py
```

E5 integration thật cần cache và `RAG_E5_INTEGRATION_INDEX` theo [dense_experiment.md](../src/ecommerce_callcenter_agent/rag/dense_experiment.md); không bật thì skip. Vector giả trong tests chỉ kiểm plumbing; metrics BGE ở mục 2 lấy từ model thật trên T4.

Kiểm tra trước commit lần này: **54 test pass, 4 integration skip**, smoke CLI linked thật pass, `uv lock --check`/`git diff --check` pass. Đã chấm lại 6 run, đếm 132 dòng metrics và 720 dòng ranking; restore thử Drive backup và kiểm hash đủ 83 artifacts thành công.

## 7. Git giữ gì, Drive cần gì?

**Git:** code RAG/CLI, notebook template sạch, tests, lock/dependencies, tài liệu, report/diagnostics/CSV/JSON nhỏ để review và metadata notebook private. Corpus/labels/scorer BTC hiện đã được Git theo dõi (47 file), không sửa/nhân bản chúng trong thay đổi này. Không cần upload BTC thêm lên Drive để chạy.

**Drive private:** upload đúng hai file đã chuẩn bị:

1. [sudo-rag-artifacts.zip](../outputs/rag-release/sudo-rag-artifacts.zip), **2.695.954 byte, 83 artifacts**: index đã project, E5 vector cache, BGE vectors/mapping/cache/index, ZIP output gốc, logs, reports và notebook Kaggle nhúng BTC. Snapshot dùng giữ đầy đủ bằng chứng/khôi phục artifact; không bắt buộc cho lần chạy mới.
2. [sudo-rag-artifacts.sha256](../outputs/rag-release/sudo-rag-artifacts.sha256). SHA256 ZIP: `bc00f7fb79b57e8f28845450c8d23294bcb9f36498e8c1b0e75816e96c400126`.

Gợi ý thư mục Drive: `SUDO/RAG/2026-11-03/`, quyền private vì notebook nhúng câu hỏi/labels BTC. Không upload `.env`, Kaggle config/token, venv, CRM/customer data, weights hoặc toàn bộ `outputs/`. Model public tải lại được. Chưa upload Drive trong lần dọn này.

`.gitignore` chặn `outputs/`, caches, weights, `.npy/.npz/.zip`, credentials Kaggle, notebook nhúng BTC, logs và các JSON BGE trùng ở root. Đã xóa các bản bundle/download/eval trùng, installer cache, weights tải dở, logs tạm, bản restore thử và thư mục `relocated/` sau khi xác minh full snapshot nằm trong ZIP Drive. Source giữ summaries/per-method reports. Model E5 hoàn chỉnh, vector cache, index và môi trường đang dùng vẫn giữ để chạy lại.

Đóng gói snapshot mới sau này, dùng đích mới để không ghi đè backup. Nếu full artifact đã được dọn, restore Drive ZIP vào `outputs/rag-restore` trước; packager tự lấy các raw artifacts cần thiết từ đó:

```powershell
uv run python scripts/package_rag_artifacts.py --out outputs/rag-release-next
```

Khôi phục ZIP từ Drive vào thư mục riêng, không giải nén đè source:

```powershell
Get-FileHash outputs/rag-release/sudo-rag-artifacts.zip -Algorithm SHA256
Expand-Archive -LiteralPath outputs/rag-release/sudo-rag-artifacts.zip -DestinationPath outputs/rag-restore
uv run --extra rag-e5 python experiments/kaggle_bge_m3/verify_outputs.py --out outputs/rag-restore/experiments/kaggle_bge_m3/results
```

Fresh clone cần restore Drive cho raw vectors/ZIP/logs. `artifact_manifest.json` mô tả full artifact gốc, không có nghĩa mọi artifact được commit. Báo cáo nhỏ đủ để `verify_comparison.py` chấm lại metrics từ Git.

## 8. Lệnh commit — bạn tự chạy

Tôi **chưa stage, commit hoặc push**. Các thay đổi dependency/lock là extra retrieval và pin tương thích Transformers 4.x; không đổi agent graph. `.gitattributes` giữ line ending đúng như bytes đã benchmark để source/QA/scorer hashes không đổi khi checkout trên máy khác; không sửa logic scorer hoặc nội dung labels.

```powershell
git status --short
git add -- .gitattributes .gitignore README.md docs/rag-system-guide.md pyproject.toml uv.lock src/ecommerce_callcenter_agent/rag scripts/ingest_policy.py scripts/eval_rag.py scripts/compare_rag_retrieval.py scripts/audit_rag_metrics.py scripts/query_policy.py scripts/package_rag_artifacts.py tests/test_rag.py tests/test_rag_retrieval.py tests/test_rag_metrics_audit.py tests/test_kaggle_bge_m3.py tests/test_query_policy.py experiments/kaggle_bge_m3
git diff --cached --check
git diff --cached --stat
git diff --cached --name-only
git commit -m "feat(rag): add policy retrieval and verified dense benchmarks"
```

Không `git add -f` artifact bị ignore. Kiểm staged không có `.env`, Kaggle credentials, weights, ZIP, vectors hay `submitted/*.ipynb` nhúng BTC. Có thể tách implementation/tests và docs/benchmark evidence thành các commit riêng sau khi review.
