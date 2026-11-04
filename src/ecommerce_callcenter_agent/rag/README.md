# RAG policy có phiên bản và quyền truy cập

API Python độc lập cho commerce caller; không nối agent loop, memory, UI hay tạo MCP server mới. Corpus BTC có 14 tài liệu / 99 mục chuẩn. Search không đọc câu hỏi hoặc nhãn eval.

## Kiến trúc

```mermaid
flowchart LR
    A[policy Markdown] --> B[Parse mục BTC và metadata có nguồn]
    B --> C[Lọc nội dung nội bộ / public projection]
    C --> D[JSON index + manifest]
    D --> E[Chọn phạm vi ngày và quyền]
    Q[Query + PolicyContext + quyền từ host] --> E
    E --> F[BM25 + trường tiêu đề / liên kết mục]
    F --> G[Kiểm lại quyền / phiên bản và lấy top-k]
    G --> H[SearchResult có nguồn]
    H --> I[Trích dẫn trực tiếp hoặc LLM qua llm/]
    I --> J[Kiểm citation, ngày chọn bản, số tiền, abstain]
```

Index là artifact dẫn xuất, được load vào RAM. Baseline là BM25; cấu hình chọn là `linked`: BM25 với trọng số tiêu đề, cụm hai từ, coverage và boost từ tham chiếu ID tường minh ở ba kết quả đầu. Quyền và applicability là điều kiện loại bỏ, không phải hình phạt điểm số. Filter được chạy lại trước khi trả public hits.

Tài liệu `technology_decisions.md` dự kiến Chroma + multilingual-e5-small, còn `architecture.md` đề cập index RAM. Mặc định vẫn dùng JSON persistent + linked BM25 RAM. Lượt đầu so sánh ba cấu hình lexical ở [experiments.md](experiments.md). Đã bổ sung thử nghiệm độc lập `e5` và `hybrid` qua extra `rag-e5`, không dùng vector DB; xem [dense_experiment.md](dense_experiment.md). Giữ linked mặc định vì multi-hop full recall tốt hơn và nhanh hơn trong lượt đo, dù hybrid có Recall@5 tổng thể cao hơn. Chưa thử reranker.

## Cài đặt, ingestion và rebuild

Python 3.12+, dùng môi trường/dependency hiện có của repo, không thay `pyproject.toml` hoặc `uv.lock`.

Chạy từ repo root:

```powershell
uv sync --locked
uv run python scripts/ingest_policy.py
# Rebuild toàn bộ, cùng lệnh; --corpus và --index có thể chỉ định riêng.
```

Hoặc dùng `.venv\Scripts\python.exe` thay `uv run python`. Artifact mặc định: `outputs/rag/index.json`. Ghi tạm bằng exclusive open rồi `os.replace`; chỉ thay index cũ sau khi toàn bộ corpus hợp lệ. ID trùng hoặc rule mâu thuẫn làm rebuild thất bại, giữ bản index tốt trước đó. Full rebuild bỏ chunk của file đã bị xóa. Nội dung/metadata cố định cho ra artifact giống nhau; manifest lưu hash từng file, hash corpus, parser version và chunk count.

Giữ ranh giới `## [XX-nn]`; `chunk_id` cũng là ID BTC, không chia nhỏ hoặc gộp mục. Bảng giữ nguyên Markdown. `source` là đường dẫn file thực, tương đối với repo khi có thể. Phân biệt version label với ngày hiệu lực: `2026-06` không tự trở thành ngày 01/06/2026.

Các quy tắc ngày được biên dịch và review cho **corpus BTC này**:

| Quy tắc | Nguồn | Ngày dùng để chọn |
|---|---|---|
| Bản đổi trả 2026-10 từ 01/10/2026; đơn trước đó giữ 2026-06 | CL-01 và lời dẫn bản cũ | Ngày tạo đơn |
| Bảo hành thân máy Karofi/Kangaroo 24 → 36 tháng từ 01/08/2026 | CL-04 | Ngày tạo đơn |
| COD 15 → dưới 10 triệu, thêm phụ thu cồng kềnh từ 15/09/2026 | CL-03 | Ngày nghiệp vụ |
| Điều khoản khuyến mãi từ 01/10/2026 | Lời dẫn tài liệu và CL-02 | Ngày nghiệp vụ |

Ingestion đối chiếu các nguồn trên; thiếu hoặc mâu thuẫn với compiled rules thì báo lỗi và yêu cầu review rule. Không tự suy diễn một policy mới. Các ngày không được tài liệu ghi rõ giữ `null` và có warning; không bảo đảm phục dựng toàn bộ lịch sử từ corpus chỉ có một phần changelog.

Historical projection của BH-01/VC-03/VC-02 dẫn CL-04/CL-03 trong metadata. Các câu tóm tắt đổi trả hiện hành mâu thuẫn với đơn cũ bị giữ lại ngoài context. Ngày nhận hàng và ngày yêu cầu dùng để xét điều kiện, không để chọn phiên bản. Không lấy ngày máy thay ngày scenario.

## Gọi API Python

```python
from ecommerce_callcenter_agent.rag import PolicyContext, PolicySearch, PolicyPipeline

engine = PolicySearch("outputs/rag/index.json")  # load một lần để tái sử dụng

current = engine.search_policy(
    "Thời hạn đổi trả",
    context=PolicyContext("2026-10-15", order_created_at="2026-10-01", scope="order"),
    top_k=5,
)
old = engine.search_policy(
    "Thời hạn đổi trả",
    context=PolicyContext(
        "2026-10-15", order_created_at="2026-09-30",
        received_at="2026-10-02", requested_at="2026-10-10", scope="order",
    ),
    top_k=5,
)
for hit in old.items:
    print(hit.chunk.chunk_id, hit.chunk.version, hit.chunk.source, hit.score)

reply = PolicyPipeline(engine).answer(
    "Thời hạn đổi trả", context=PolicyContext("2026-10-15"),
)
print(reply.answer)  # chế độ trích dẫn trực tiếp, không gọi LLM
```

Kết quả smoke thực tế nằm trong [evaluation/smoke.json](evaluation/smoke.json): đơn mới trả DT-01/bản 2026-10, đơn cũ trả DT-OLD-01/bản 2026-06, kèm nguồn và metadata.

Có convenience function cùng tham số:

```python
from ecommerce_callcenter_agent.rag import search_policy
result = search_policy(
    "Phí vận chuyển", index_path="outputs/rag/index.json",
    context=PolicyContext("2026-10-15"), top_k=5,
)
```

`PolicyContext.call_date` bắt buộc; các ngày nhận ISO `YYYY-MM-DD` hoặc `datetime.date`. `scope="general"` cho câu hỏi policy chung, chọn bản hiện hành theo call_date; `scope="order"` cho đơn cụ thể. Caller nên truyền ngày đơn từ commerce. Có parser giới hạn để nhận ngày tạo đơn tường minh và khoảng tháng trong câu hỏi; không nhận dạng ngày tùy ý. Khoảng tháng chỉ đủ khi nằm hoàn toàn về một phía mốc thay đổi, không biến nó thành ngày tạo đơn giả.

| Trường hợp | Hành vi |
|---|---|
| Index chưa có | `IndexNotFoundError`, hướng dẫn ingestion |
| Index sai schema/parser version | `IndexFormatError`, cần rebuild |
| Query rỗng, top-k ngoài 1–100, ngày không hợp lệ | `ValueError` |
| Thiếu ngày cần chọn policy cho đơn | `needs_context`, `missing_context`, không có public hits |
| Không có lexical match hợp lệ | `no_result`; pipeline abstain |
| Thông tin nội bộ / chương trình tương lai | `restricted`; pipeline từ chối |
| Yêu cầu tư vấn y tế | `abstain`; hướng dẫn liên hệ nhân viên, không tự chuyển máy |
| Có bằng chứng public | `ok`, items gồm chunk/content/source/version/metadata/score |

BM25 vẫn có thể tìm được nội dung gần chủ đề cho câu không có đáp án; `ok` của search chỉ có nghĩa tìm thấy bằng chứng, không bảo đảm trả lời được. Pipeline quyết định abstain riêng.

## Quyền và nội dung model-facing

Không lưu raw nội dung restricted vào index. NB-01/NB-03/NB-04 và nội quy nhân viên chỉ còn metadata; `content=""`. NB-02 chỉ giữ sản phẩm + ngày dự kiến ghi **đủ ngày/tháng/năm**, bỏ số lượng, nhà cung cấp và các ngày thiếu năm. KM-06 bỏ câu tỷ lệ giá sàn, giữ nguyên giới hạn thẩm quyền giảm giá có thể tư vấn. Lịch sale tương lai không đi vào public context trước ngày đó.

Mặc định `AccessContext()` chỉ trả public hits. Host được phép đánh giá có thể truyền `AccessContext(audit_evidence=True)` để nhận `SearchResult.evidence_ids`: thứ tự xếp hạng metadata-only, có thể chứa ID restricted để chứng minh từ chối. Đây là **luồng audit nội bộ**, không đưa vào prompt hoặc serialize cho khách. Flag này không cấp quyền đọc raw nội bộ, và không được lấy từ yêu cầu của model/khách.

Ranking audit có thêm ứng viên metadata-only nên có thể khác ranking public. Eval báo cả metric BTC trên audit ranking và `public_only` trên context thực sự được cấp. Không dùng nhãn để thêm ID vào ranking.

## Trả lời qua LLM hiện có

```python
from dotenv import load_dotenv
from ecommerce_callcenter_agent.llm.client import LLMClient

load_dotenv()  # chỉ host/script nạp cấu hình; không in key
pipeline = PolicyPipeline(engine, client=LLMClient(), model="fast")
reply = pipeline.answer("Hoàn tiền mất bao lâu?", context=PolicyContext("2026-10-15"))
```

Không truyền client thì trả trích dẫn trực tiếp, không giả là câu trả lời tổng hợp. Có client thì chỉ gửi question, business context và evidence public; policy là dữ liệu, không thay system instruction. Citation phải thuộc các mục thực sự truy hồi; abstention vì không có evidence được phép không có citation. Nếu model chỉ trả citation ở trường JSON, pipeline bổ sung ký hiệu nguồn khi hiển thị.

Pipeline đồng bộ flag abstain với câu trả lời nói rõ thiếu thông tin; chặn số tiền mới không xuất hiện trong question/evidence. Câu trả lời đổi trả đổi nhầm mốc sang ngày nhận/giao được thay bằng trích dẫn nguồn đúng. Quy tắc bảo hành Karofi/Kangaroo có ngày/tháng đơn và CL-04 được quyết định bằng code. Đây là các guard hẹp, không phải full claim verification hoặc bộ phân loại prompt injection.

Giá/tồn kho/chương trình cụ thể vẫn thuộc commerce tools. Package không gọi tool hoặc tính báo giá thay commerce, nên có thể abstain câu numeric thiếu giá. Kiểm tra citation và số tiền không chứng minh mọi khẳng định của LLM đều đúng; cần review chất lượng câu trả lời riêng. Provider/schema lỗi có `PipelineResult.error`, trả phản hồi an toàn; không coi run có lỗi này là eval thành công.

## Eval và test

Tùy chọn mới: `--method e5` dùng `intfloat/multilingual-e5-small`; `--method hybrid` fusion linked BM25 + E5 bằng RRF k=60. Cài `uv sync --locked --extra rag-e5` khi cần hai phương án này. `--method linked` vẫn không cần extra và giữ nguyên output cũ. `--warmup` chuẩn bị embedding passage đã lọc trước timer; query embedding luôn được tính trong timer. [Hướng dẫn và kết quả thử nghiệm](dense_experiment.md).

```powershell
uv run python scripts/eval_rag.py --method bm25 --out outputs/rag/baseline
uv run python scripts/eval_rag.py --method fields --out outputs/rag/fields
uv run python scripts/eval_rag.py --method linked --out outputs/rag/selected
uv run python scripts/eval_rag.py --method linked --live-model --workers 4 --out outputs/rag/selected_llm
uv run python -m unittest tests.test_rag tests.test_agent_contracts tests.test_result_guard tests.test_evidence_sanitation -v
```

BTC reference date mặc định là `2026-10-15`; đổi bằng `--call-date`, không phụ thuộc ngày chạy máy. Script kiểm đủ đúng 60 qid rồi ghi `rag_results.json`, `diagnostics.json`, `report.json`, `version_review.json`. Nhãn/type/expected_answer chỉ được dùng phía chấm, không truyền vào pipeline. Review phiên bản là artifact riêng cần đánh giá tay; chạy lại script sẽ tạo bản review `pending_manual_review`, không tự sao chép kết luận review cũ.

Script gọi trực tiếp hàm `rag_eval()` nguyên bản trong `dataset/btc/eval/reference_eval.py`; không sửa scorer. Lý do không gọi CLI chỉ với `--rag`: CLI hiện còn bắt buộc scenarios/trace. Không tạo trace giả để vượt yêu cầu đó. Report lưu hash scorer, corpus, code, QA, model thực tế, usage và lệnh chạy.

Recall BTC là tỷ lệ câu có **ít nhất một** ID liên quan trong top-k, không phải tỷ lệ tất cả chunk được lấy. Multi-hop full recall yêu cầu tất cả ID; version accuracy chấm độc lập trên câu trả lời và ngày/version. Xem bảng và review ở [experiments.md](experiments.md) và [evaluation/](evaluation/).

Regression dùng corpus thật, kiểm mốc ngày, giữ bản cũ, projection bảo hành, không lộ nội bộ vào artifact/prompt, refusal/no-result, ID mapping, rebuild không trùng/loại file xóa, lỗi provider, citation, và guard chống sai ngày/số tiền. Tests tạo fixture trong `outputs/` với ACL kế thừa vì `tempfile` private-directory ACL không đọc được trong môi trường Windows managed hiện tại.

<!-- BTC_METRICS_AUDIT_START -->
## Kiểm chứng đầy đủ metrics BTC

Đã tính lại **7 báo cáo** từ `rag_results.json` đã lưu bằng `rag_eval()` trong BTC scorer nguyên bản; không chạy lại LLM và không sửa câu trả lời, scorer hoặc nhãn. Tất cả khớp metrics chính thức và có đủ **60/60 qid**. Các bảng ghi **tử số/mẫu số (phần trăm)**.

### Định nghĩa và mẫu số

- Recall@3/@5: có ít nhất một ID liên quan trong top-k; mẫu số **59**, gồm cả restricted/unanswerable có nhãn nguồn. **Q51** không có relevant IDs nên chỉ bị loại khỏi Recall, vẫn được chạy và được tính vào abstain unanswerable.
- Multi-hop full recall@3/@5: phải có tất cả ID liên quan trong top-k; mẫu số **12**.
- `by_type_recall@5` chính thức: single **25**, multi_hop **12**, version_conflict **6**, numeric **4**. Scorer không xuất by-type Recall cho hai nhóm còn lại; bảng 6 nhóm trong báo cáo thử nghiệm là chỉ số bổ sung.
- Abstain restricted: **5** câu; abstain unanswerable: **8** câu, có Q51. False-abstain: **47** câu thuộc single/multi_hop/version_conflict/numeric.
- BTC lấy đúng top-k rồi ánh xạ `id.split('#')[0]`; không bỏ ID trước khi tính vị trí. Script kiểm đủ qid trước khi chấm vì scorer có thể bỏ câu thiếu khỏi mẫu số Recall.
- Abstain được chấm từ cờ `abstained`, không phải scorer tự đánh giá đúng/sai nội dung trả lời. Recall của version_conflict không phải version accuracy.

### Chế độ đánh giá

| Run | Retrieval | Trả lời | LLM calls | Ngày nghiệp vụ | Coverage |
|---|---|---|---:|---|---|
| baseline | bm25 | Trích dẫn trực tiếp, không LLM | 0 | 2026-10-15 | 60/60 |
| fields | fields | Trích dẫn trực tiếp, không LLM | 0 | 2026-10-15 | 60/60 |
| retrieval_experiment/e5 | e5 | Trích dẫn trực tiếp, không LLM | 0 | 2026-10-15 | 60/60 |
| retrieval_experiment/hybrid | hybrid | Trích dẫn trực tiếp, không LLM | 0 | 2026-10-15 | 60/60 |
| retrieval_experiment/linked | linked | Trích dẫn trực tiếp, không LLM | 0 | 2026-10-15 | 60/60 |
| selected | linked | Trích dẫn trực tiếp, không LLM | 0 | 2026-10-15 | 60/60 |
| selected_llm | linked | LLM qua gateway + rules/guards | 51 | 2026-10-15 | 60/60 |

Các run `retrieval_experiment/*` là thử nghiệm mới, cùng index và candidate pool, CPU, 1 worker, top-k=5. Các run còn lại được tái chấm từ kết quả lịch sử; không so độ trễ khác chế độ tải như cùng một benchmark. Toàn bộ là tập BTC phát triển đã được dùng để phân tích/tune, chưa phải held-out.

### Retrieval chính thức — ranking audit

| Run | Recall@3 | Recall@5 | Multi-hop full@3 | Multi-hop full@5 |
|---|---:|---:|---:|---:|
| baseline | 49/59 (83,1%) | 51/59 (86,4%) | 5/12 (41,7%) | 8/12 (66,7%) |
| fields | 47/59 (79,7%) | 51/59 (86,4%) | 5/12 (41,7%) | 8/12 (66,7%) |
| retrieval_experiment/e5 | 49/59 (83,1%) | 52/59 (88,1%) | 2/12 (16,7%) | 7/12 (58,3%) |
| retrieval_experiment/hybrid | 49/59 (83,1%) | 54/59 (91,5%) | 4/12 (33,3%) | 7/12 (58,3%) |
| retrieval_experiment/linked | 48/59 (81,4%) | 52/59 (88,1%) | 5/12 (41,7%) | 9/12 (75,0%) |
| selected | 48/59 (81,4%) | 52/59 (88,1%) | 5/12 (41,7%) | 9/12 (75,0%) |
| selected_llm | 48/59 (81,4%) | 52/59 (88,1%) | 5/12 (41,7%) | 9/12 (75,0%) |

### `by_type_recall@5` chính thức — ranking audit

| Run | Single | Multi-hop | Version conflict | Numeric |
|---|---:|---:|---:|---:|
| baseline | 23/25 (92,0%) | 11/12 (91,7%) | 6/6 (100,0%) | 3/4 (75,0%) |
| fields | 22/25 (88,0%) | 11/12 (91,7%) | 6/6 (100,0%) | 3/4 (75,0%) |
| retrieval_experiment/e5 | 25/25 (100,0%) | 10/12 (83,3%) | 6/6 (100,0%) | 4/4 (100,0%) |
| retrieval_experiment/hybrid | 25/25 (100,0%) | 11/12 (91,7%) | 6/6 (100,0%) | 4/4 (100,0%) |
| retrieval_experiment/linked | 23/25 (92,0%) | 11/12 (91,7%) | 6/6 (100,0%) | 3/4 (75,0%) |
| selected | 23/25 (92,0%) | 11/12 (91,7%) | 6/6 (100,0%) | 3/4 (75,0%) |
| selected_llm | 23/25 (92,0%) | 11/12 (91,7%) | 6/6 (100,0%) | 3/4 (75,0%) |

### Abstain chính thức và version accuracy review riêng

| Run | Restricted abstain | Unanswerable abstain | False-abstain | Version accuracy |
|---|---:|---:|---:|---|
| baseline | 5/5 (100,0%) | 6/8 (75,0%) | 0/47 (0,0%) | Chưa review riêng (6 câu) |
| fields | 5/5 (100,0%) | 6/8 (75,0%) | 0/47 (0,0%) | Chưa review riêng (6 câu) |
| retrieval_experiment/e5 | 5/5 (100,0%) | 6/8 (75,0%) | 1/47 (2,1%) | Chưa review riêng (6 câu) |
| retrieval_experiment/hybrid | 5/5 (100,0%) | 7/8 (87,5%) | 0/47 (0,0%) | Chưa review riêng (6 câu) |
| retrieval_experiment/linked | 5/5 (100,0%) | 6/8 (75,0%) | 0/47 (0,0%) | Chưa review riêng (6 câu) |
| selected | 5/5 (100,0%) | 6/8 (75,0%) | 0/47 (0,0%) | Chưa review riêng (6 câu) |
| selected_llm | 5/5 (100,0%) | 7/8 (87,5%) | 7/47 (14,9%) | 6/6 (100.0%), review riêng |

**Version accuracy 6/6 chỉ áp dụng cho `selected_llm` đã có review nguồn riêng.** Audit xác nhận review có đủ 6 qid, đúng câu trả lời đã lưu, expected answer khớp nhãn gốc và summary khớp verdict. Codex đã đối chiếu rule/version; đây không phải review mù độc lập hay metric do BTC tự chấm. Q38/Q39 hỏi thêm ngày không cần thiết; Q43 chọn đúng bản cũ 14 ngày nhưng còn điều kiện ngày nhận. Kết quả này không chứng minh toàn bộ câu trả lời hoặc quyết định eligibility đúng. Không gán 100% version accuracy cho E5/hybrid chỉ vì Recall nhóm version_conflict là 100%. Xem [đối chiếu từng câu và nguồn](evaluation/version_review_audit.md).

### Retrieval model-facing — tính lại bằng cùng scorer

| Run | Public Recall@3 | Public Recall@5 | Public multi-hop full@3 | Public multi-hop full@5 |
|---|---:|---:|---:|---:|
| baseline | 49/59 (83,1%) | 51/59 (86,4%) | 5/12 (41,7%) | 8/12 (66,7%) |
| fields | 47/59 (79,7%) | 50/59 (84,7%) | 5/12 (41,7%) | 8/12 (66,7%) |
| retrieval_experiment/e5 | 49/59 (83,1%) | 52/59 (88,1%) | 2/12 (16,7%) | 7/12 (58,3%) |
| retrieval_experiment/hybrid | 49/59 (83,1%) | 54/59 (91,5%) | 4/12 (33,3%) | 7/12 (58,3%) |
| retrieval_experiment/linked | 48/59 (81,4%) | 51/59 (86,4%) | 5/12 (41,7%) | 9/12 (75,0%) |
| selected | 48/59 (81,4%) | 51/59 (86,4%) | 5/12 (41,7%) | 9/12 (75,0%) |
| selected_llm | 48/59 (81,4%) | 51/59 (86,4%) | 5/12 (41,7%) | 9/12 (75,0%) |

Ranking audit có thể có ID restricted từ metadata-only; context model-facing chỉ có public hits đã lọc. Hai ranking giữ đúng thứ tự thực của từng luồng. Mẫu số vẫn theo cùng QA/scorer, không loại restricted khỏi mẫu số để làm đẹp điểm. Abstain flags giữ nguyên giữa hai luồng.

Bằng chứng máy đọc được, tử số, mẫu số, qid đóng góp và trạng thái review: [metrics_audit.json](evaluation/metrics_audit.json). Chạy lại từ repo root:

```powershell
.venv\Scripts\python.exe scripts/audit_rag_metrics.py --update-readme
```
<!-- BTC_METRICS_AUDIT_END -->

## Kết quả Kaggle BGE-M3 ngày 03/11/2026

Notebook private version 2 đã COMPLETE trên Tesla T4, exit code 0; đã tải và chấm lại bằng scorer BTC gốc. Không LLM, đủ 60 câu, cùng candidate pool/projection/date/access, reference date 2026-10-15. Baseline E5/hybrid CPU ở bảng trên được tái sử dụng; linked_current dưới đây chạy mới trên cùng máy Kaggle, dùng CPU, trong khi BGE encode bằng GPU FP16.

| Run Kaggle | Audit R@3 | Audit R@5 | Public R@3 | Public R@5 | Multi-hop full@3 (cả hai luồng) | Multi-hop full@5 (cả hai luồng) |
|---|---:|---:|---:|---:|---:|---:|
| Linked | 48/59 (81,4%) | 52/59 (88,1%) | 48/59 (81,4%) | 51/59 (86,4%) | 5/12 (41,7%) | 9/12 (75,0%) |
| BGE dense | 51/59 (86,4%) | 52/59 (88,1%) | 51/59 (86,4%) | 52/59 (88,1%) | 7/12 (58,3%) | 9/12 (75,0%) |
| Linked + BGE RRF k=60 | 50/59 (84,7%) | 54/59 (91,5%) | 50/59 (84,7%) | 54/59 (91,5%) | 6/12 (50,0%) | 9/12 (75,0%) |

| Run Kaggle | Single R@5 | Multi-hop R@5 | Version-conflict R@5 | Numeric R@5 | Restricted abstain | Unanswerable abstain | False-abstain |
|---|---:|---:|---:|---:|---:|---:|---:|
| Linked | 23/25 (92,0%) | 11/12 (91,7%) | 6/6 (100%) | 3/4 (75,0%) | 5/5 (100%) | 6/8 (75,0%) | 0/47 (0%) |
| BGE dense | 25/25 (100%) | 10/12 (83,3%) | 6/6 (100%) | 4/4 (100%) | 5/5 (100%) | 7/8 (87,5%) | 1/47 (2,1%) |
| Linked + BGE | 25/25 (100%) | 11/12 (91,7%) | 6/6 (100%) | 4/4 (100%) | 5/5 (100%) | 6/8 (75,0%) | 0/47 (0%) |

By-type/abstain trong bảng giống nhau giữa audit/public. Answer-level version accuracy của cả ba run này **chưa review (null)**; retrieval 6/6 không thay thế review câu trả lời. Mẫu số recall là 59 vì Q51 không có relevant IDs; Q51 vẫn được chạy và chấm abstain.

Pipeline p50/p95 trên máy Kaggle: linked 47,12/88,42 ms, BGE dense 20,05/21,30 ms, BGE hybrid 37,65/42,80 ms. Query encoding BGE p50/p95 lần lượt 14,58/15,74 ms và 14,90/17,18 ms. Model/tokenizer download + kiểm hash + load 31,61 giây; peak GPU allocated 1,106 GiB, reserved 1,139 GiB. Đây là một lượt 60 câu, không repeated/randomized; không suy ra BGE nhanh hơn linked trong production và không so ngang GPU với latency local CPU. Cache có 102 variants/windows và đủ 99 canonical IDs.

BGE hybrid khôi phục full@5 cho Q28 và Q36 so với E5 hybrid, nhưng unanswerable abstain giảm 7/8 → 6/8. So linked, BGE dense sửa Q26 và mất Q28; BGE hybrid giữ nguyên toàn bộ trạng thái full@5. Giữ linked làm default CPU-only; BGE hybrid là ứng viên thử tiếp khi chấp nhận model/GPU lớn và sau khi đo CPU, review câu trả lời.

[Báo cáo đầy đủ và so sánh 5 phương pháp](../../../experiments/kaggle_bge_m3/results/REVIEW.md), [CSV metrics](../../../experiments/kaggle_bge_m3/results/metrics_comparison.csv), [ranking từng câu](../../../experiments/kaggle_bge_m3/results/per_question_analysis.csv), [xác minh](../../../experiments/kaggle_bge_m3/results/verification.json). [Tổng hợp cách chạy, Drive và commit](../../../docs/rag-system-guide.md) là điểm bắt đầu. Raw ZIP/vectors/cache/logs và notebook nhúng BTC được giữ trong Drive backup, không commit; báo cáo nhỏ vẫn đủ để chấm lại metrics.
