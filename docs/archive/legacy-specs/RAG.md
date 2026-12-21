# Policy RAG: cài đặt, tích hợp và kết quả BTC

> Đây là tài liệu nguồn chính cho cài đặt, kiến trúc, hướng dẫn đánh giá và kết quả RAG. Các số dưới đây có ngày chạy và giới hạn kiểm chứng ghi rõ.

## Trạng thái hiện tại (27/11/2026)

Audit BTC chạy lại ngày 27/11/2026 trên Jina v3 Hybrid, CPU, top-k 5, `call_date=2026-10-15`; BTC 60/60 câu hoàn tất. Recall@5 là 100%, `by_type_recall@5` là 100% cho cả sáu loại, abstain accuracy là 13/13, false abstain 0%, version accuracy rà tay là 6/6. Multi-hop full Recall@5 còn 10/12 = 83,3%. Restricted Recall được tính từ ID trong audit ranking phía host, gồm metadata đã làm sạch; các ID restricted này không phải public evidence hay nội dung đưa vào câu trả lời. Đây là benchmark extractive, không phải đánh giá câu trả lời production của agent/LLM. Dev không chạy được trong lượt audit này vì thiếu `outputs/rag/generalization/development.json`; các metric dev ghi ở báo cáo cũ không phải kết quả chạy lại.

Raw artifact của lượt BTC mới có trong `outputs/rag/eval/btc-audit-20261126T170320Z/btc/`. Kết quả dev của lượt cũ không được xác nhận lại; wrapper audit dừng ở dev do thiếu file dev input. Xem bảng metric và giới hạn ở cuối tài liệu này.

### Luồng RAG hiện tại

```mermaid
flowchart LR
  A[Policy files] --> B[Ingest and derive governance metadata]
  B --> C[Index: public text plus restricted metadata only]
  Q[Query and trusted dates] --> D[Resolve context and disclosure request]
  C --> D
  D --> E[Applicability and access filters]
  E --> F[Public ranking: original query, Jina Hybrid]
  E --> G[Optional audit ranking: expanded query, sanitized metadata]
  F --> H[Evidence sufficiency checks]
  H --> I{Eligible to answer?}
  I -->|No| J[Ask for context, no result, or policy refusal]
  I -->|Yes| K[Extractive answer or grounded LLM with public evidence]
  G --> L[Host/evaluator retrieved IDs only]
```

Agent retrieval supplies public access and top 5; audit evidence is a separate evaluator/host channel. Restricted bodies are blank in the index. Audit concept expansion never changes public ranking and its identifiers/metadata are not model evidence. Applicability and evidence checks still run after ranking; unsupported or missing entities cause a no-result/context request. `PolicyPipeline.answerability_gate` is an optional additional pipeline gate (default off), distinct from the evidence-sufficiency check applied by search. For implementation details see `rag/search.py`, `rag/ingestion.py`, `rag/answerability.py`, and `rag/pipeline.py`.

## Bắt đầu: tải ZIP và chạy trên Windows CPU

1. Nếu lấy được từ Drive của nhóm, tải `sudo-jina-v3-cpu.zip` và `sudo-bge-m3-cpu.zip`. Repo hiện không có link Drive công khai để ghi vào tài liệu. Không cần tải `SHA256SUMS.txt`.
2. Chép ZIP tải được vào thư mục gốc repo, cạnh `README.md` và `pyproject.toml`. Giữ nguyên tên file; **không giải nén thủ công**. Nếu không tải được một hoặc cả hai ZIP, bỏ qua bước đó: setup sẽ lấy model thiếu từ Hugging Face qua Internet.
3. Cài `uv` nếu máy chưa có (`uv --version` để kiểm tra). Mở PowerShell tại thư mục gốc repo và chạy setup:

```powershell
cd C:\sudo\ecommerce-callcenter-agent
.\scripts\setup_offline_rag_models.ps1 -JinaZip .\sudo-jina-v3-cpu.zip -BgeZip .\sudo-bge-m3-cpu.zip
```

Có thể chạy ngắn gọn `.\scripts\setup_offline_rag_models.ps1`; hai tên ZIP trên là mặc định. Với model có ZIP, script giải nén và xác minh manifest/cache. Với model thiếu ZIP, script tạo index nếu cần, tải **revision pin** qua Hugging Face và chạy một truy vấn smoke trên CPU. Máy cần kết nối Hugging Face trong lúc tải và đủ dung lượng/RAM cho model. ZIP có mặt nhưng hỏng manifest hoặc sai hash sẽ báo lỗi; xóa/đổi tên ZIP hỏng rồi chạy lại để dùng fallback.

4. Chạy một câu tìm kiếm để kiểm tra. Nếu đã cài Jina bằng ZIP, dùng lệnh offline:

```powershell
.\scripts\dev\search_offline_rag.ps1 -Model jina-v3 -Query "Điều kiện đổi trả là gì?" -Mode hybrid
```

Nếu Jina được tải từ Hugging Face, dùng lệnh sau (để mạng hoạt động trong lượt đầu):

```powershell
$env:HF_HUB_OFFLINE = "0"
$env:TRANSFORMERS_OFFLINE = "0"
.\.venv-rag-cpu\Scripts\python.exe -X utf8 scripts\dev\search_rag.py "Điều kiện đổi trả là gì?" --model jina-v3 --mode hybrid
```

Đổi `jina-v3` thành `bge-m3` trong lệnh search để kiểm tra BGE-M3. Setup tạo `.venv-rag-cpu` với PyTorch CPU. Model cài từ ZIP nằm dưới `data/rag/models-offline/` và có passage cache đã đóng gói; model tải từ Hugging Face nằm trong `data/rag/models/` và tạo passage cache theo nhu cầu. Lần setup đầu tiên có thể cần Internet để `uv` cài Python/dependencies. Chỉ đường ZIP đã được smoke với HF cache sạch và mạng bị chặn; đường Hugging Face chưa có xác minh offline tương đương.

Nếu setup báo không tìm được `uv`, cài `uv` rồi chạy lại. Nếu Hugging Face bị chặn hoặc tải model lỗi, setup sẽ dừng với lỗi thay vì chuyển sang model khác; dùng ZIP từ Drive hoặc mở kết nối tới Hugging Face rồi chạy lại. Nếu `search_rag.py` báo index thiếu, chạy `.\.venv-rag-cpu\Scripts\python.exe scripts\ingest_policy.py`. Khi query đầu tiên chậm, xem thêm thời gian model load: mỗi tiến trình mới nạp weights vào RAM một lần.

## Hệ thống đang chạy

Policy được ingest từ `dataset/btc/policy/` thành `outputs/rag/index.json` (99 chunks trong benchmark). Search lọc ngày hiệu lực, phiên bản, điều kiện áp dụng và quyền truy cập trước khi xếp hạng. `PolicySearch()` vẫn là API Linked BM25; `search_rag()` và retrieval tự động trong agent mặc định **Jina v3 Hybrid** (Linked + Dense, RRF `k=60`). BGE-M3 là lựa chọn CPU khác. Không dùng ChromaDB.

Model và passage cache nằm dưới `data/rag/`, index dưới `outputs/rag/`; các thư mục này được Git ignore. Jina v3 có giấy phép **CC-BY-NC-4.0**; kiểm tra điều kiện giấy phép trước khi triển khai thương mại.

| Model | Revision pin | Encoder |
|---|---|---|
| Jina v3 | `b9fed2067a3fa4b079d81676cae638cf33b65c8a` | query task `retrieval.query`, passage task `retrieval.passage` |
| BGE-M3 | `5617a9f61b028005a4858fdac845db406aefb181` | CLS pooling |

Encoder, pooling, cache signature và CPU settings nằm trong `src/ecommerce_callcenter_agent/rag/model_encoders.py`. Passage cache chỉ dùng khi model revision, encoder signature và index hash khớp; đổi corpus/index sẽ rebuild. Query mới luôn được encode lúc tìm kiếm.

Nếu policy source thay đổi, tạo lại index bằng `scripts/ingest_policy.py`. Index mới có hash khác sẽ không dùng cache cũ.

## Search và agent

API import được:

```python
from ecommerce_callcenter_agent.rag import PolicyContext, search_rag

result = search_rag("Điều kiện đổi trả là gì?", context=PolicyContext("2026-10-15"))
for hit in result.items:
    print(hit.chunk.chunk_id, hit.chunk.source, hit.chunk.content)
```

Agent dùng `search_rag()` trong retrieval node. Luồng chính: `AgentRuntime.run` → `perceive` → `working` → `summarise` → `orchestrator` → `retrieval` → `orchestrator` → `respond`/tool. Query được rút phần lời chào, đuôi câu xã giao; follow-up mơ hồ có thể ghép tối đa hai user turns hợp lệ. Node lấy `call_date` từ host, chỉ dùng ngày đơn hàng đã có nguồn trong turn hiện tại, rồi gọi RAG với public access và top 5. Kết quả được lưu vào `retrieval_context.policy.items/sources`; trạng thái nằm tại `retrieval_context.status`. Câu xác nhận đặt hàng ngắn như “OK, lên đơn” ghi `skipped_non_policy`, xóa policy cũ và không chạy embedding; khi cần tra lại thì dùng tool `policy_search` với query cụ thể. Memory cá nhân là nhánh riêng, chỉ dùng sau khi identity được xác minh.

MCP `policy_search` cũng mặc định Jina Hybrid. Có thể đặt `SUDO_RAG_MCP_MODEL=bge-m3|jina-v3|linked` và `SUDO_RAG_MCP_MODE=dense|hybrid` trước khi mở agent; các biến này chỉ cấu hình MCP, không đổi retrieval tự động. MCP client trực tiếp còn có thể truyền `model`/`mode` theo từng call. Agent chỉ thấy tham số `query`; host bổ sung câu hỏi gốc và ngày đáng tin cậy.

Chạy CLI và xem state/trace:

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
.\.venv-rag-cpu\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.agent.cli --turn-timeout 120
```

Nếu Jina chỉ được lấy qua Hugging Face, đặt hai biến offline thành `"0"` khi mở CLI cho đến khi tự xác minh cache của máy đủ để chạy không mạng. Trong chat, hỏi một câu policy rồi nhập `/state retrieval_context`, `/state orchestration`, `/tools`; `/state` hiển thị toàn bộ checkpoint. CLI cần `.env` cấu hình LLM. Model được load một lần trong mỗi tiến trình; chạy lại một CLI mới sẽ load lại weights vào RAM nhưng passage cache không encode lại 99 chunks đã có cache hợp lệ.

API từ `main` cũng mở commerce MCP và policy RAG MCP trong cùng lifespan. Mặc định `API_AGENT_TIMEOUT=120` và UI chờ 150 giây để lượt đầu có thời gian load Jina trên CPU; có thể điều chỉnh qua `.env` theo máy triển khai.

## Xuất labels và results RAG bằng một lệnh

Sau khi `uv sync` (PyTorch CPU và encoder đã là dependency mặc định), activate `.venv` rồi chạy tại thư mục gốc:

```powershell
python -X utf8 scripts/eval/run_rag_eval.py
```

Mặc định: Jina v3 Hybrid, `call_date=2026-10-15`, bộ 60 câu `rag/qa_labeled.json` ngang hàng `evals/`, top 5. Không cần LLM/API key. Runner tự ingest toàn bộ `dataset/btc/policy/` vào `outputs/rag/index.json` (kể cả khi index đã tồn tại), nạp model một lần trên CPU từ package offline/cache hoặc Hugging Face, chuẩn bị các passage variant theo context của tất cả câu hỏi, warm-up một query, rồi chạy toàn bộ QA trong cùng tiến trình. Không tự cài dependencies; lượt tải weights đầu tiên cần mạng nếu chưa có model/cache đầy đủ. Các biến `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` và `SUDO_RAG_OFFLINE_MODELS` vẫn được tôn trọng.

Không truyền nhãn `type`, `relevant_chunk_ids` hoặc `expected_answer` vào retrieval/generation. Context dùng ngày CLI cố định; ngày đơn hàng rõ ràng trong câu hỏi được xử lý bởi logic runtime hiện có. Không tự bổ sung ngày dựa trên đáp án.

Có thể chọn model/mode và thư mục kết quả:

```powershell
python -X utf8 scripts/eval/run_rag_eval.py --model bge-m3 --mode hybrid --out outputs/rag/eval/bge-hybrid-01
python -X utf8 scripts/eval/run_rag_eval.py --model jina-v3 --mode dense --call-date 2026-10-15 --out outputs/rag/eval/jina-dense-01
```

Các đường dẫn có thể đổi bằng `--qa`, `--corpus`, `--index`, `--data-dir`. Khi bỏ `--out`, runner tạo thư mục có timestamp dưới `outputs/rag/eval/`; khi chỉ định `--out`, chọn thư mục mới hoặc rỗng để tránh ghi đè/trộn kết quả của lần chạy cũ.

### Artifacts và điểm hiển thị terminal

```text
outputs/rag/eval/<run>/
├── labels/
│   └── qa_labeled.json
├── results/
│   └── rag_results.json
└── run.json
```

- `labels/qa_labeled.json`: bản sao nguyên vẹn bộ QA đầu vào, gồm câu hỏi, loại câu, relevant IDs và expected answer, giữ đúng dữ liệu để chấm riêng. Nhãn không được dùng để quyết định retrieval hoặc câu trả lời.
- `results/rag_results.json`: mapping `qid → {retrieved_chunk_ids, abstained, answer}`, đọc trực tiếp được bằng scorer BTC. `answer` là câu trả lời trích xuất hoặc từ chối của `PolicyPipeline`, không phải đáp án chuẩn hay câu trả lời LLM.
- `run.json`: manifest vận hành gồm trạng thái, số câu thành công/lỗi, cấu hình model/revision/ngày, hash QA/index/corpus, môi trường, thời gian mỗi query và diagnostics cache embedding. Không có điểm hay p50/p95 tổng hợp, không có `report.json` do runner sinh.
- Sau khi export đủ mọi `qid` và không có lỗi, runner gọi đúng `rag_eval()` trong `evals/reference_eval.py` với labels/results vừa xuất và in điểm ra terminal. Không sửa reference, không lưu metrics vào `run.json` và không tạo report điểm; muốn lưu report thì chạy CLI reference riêng như bên dưới.
- Lỗi model/ingest/warm-up/query làm exit code 1 và `status=failed`; partial results vẫn được lưu để chẩn đoán nhưng không chấm. Không coi lỗi kỹ thuật là một câu từ chối hợp lệ. Định dạng CLI sai hoặc thư mục output không rỗng trả exit code 2. Chỉ đem run hoàn chỉnh đi chấm.

Mặc định xuất **public ranking**, giống các chunk có thể đưa cho khách. Thêm `--audit-evidence` để xuất thứ hạng metadata-only gồm cả ID tài liệu restricted. Chế độ audit áp dụng nhất quán cho mọi câu, không chọn theo nhãn; nội dung restricted không vào index hay answer. `run.config.ranking` phân biệt hai chế độ, và `queries[].public_chunk_ids` luôn ghi các ID public thực sự trả ra. Không so trực tiếp điểm của hai chế độ như cùng một phép đo.

### Chấm bằng reference trong `evals/`

Ví dụ xuất một run có đường dẫn cố định:

```powershell
python -X utf8 scripts/eval/run_rag_eval.py --out outputs/rag/eval/jina-export-01
```

Sau khi `run.json` báo `status=completed`, dùng `evals/reference_eval.py` nguyên trạng; bản trong `dataset/btc/` chỉ giữ làm tham khảo. Đặt bộ labels chuẩn ở `rag/qa_labeled.json` ngang hàng `evals/`, đúng đường dẫn tương đối reference gốc sử dụng. CLI hiện chấm hội thoại và RAG chung, nên cần trace thật và scenario tương ứng. Ví dụ dùng run hội thoại hoàn chỉnh `test-03`:

```powershell
python -X utf8 evals/reference_eval.py `
  --scenarios dataset/btc/test_set/public_sample `
  --trace runs/test-03/full.jsonl `
  --baseline runs/test-03/baseline_no_memory.jsonl `
  --rag outputs/rag/eval/jina-export-01/results/rag_results.json `
  --out outputs/rag/eval/jina-export-01/report-evals.json
```

Đây là bước độc lập, không chạy trong export runner và không nạp lại model. Reference gốc tự đọc `rag/qa_labeled.json` tại root; labels này phải khớp bộ QA dùng để sinh results (có thể truyền `--qa rag/qa_labeled.json` khi export). Không sửa file reference hoặc thêm tham số labels. `--scenarios` và `--trace` vẫn bắt buộc, `--baseline` tùy chọn. Trong report, `rag` chấm results RAG mới; `system` và `baseline` chấm trace hội thoại được truyền, không phải agent được chạy lại.

BTC `recall@k` là tỷ lệ câu có ít nhất một relevant ID trong top-k, không phải tỷ lệ số relevant chunks lấy được. Full-recall multi-hop yêu cầu đủ tất cả relevant IDs. Scorer đọc cờ từ chối từ pipeline; riêng điểm retrieval/abstain không đánh giá chất lượng câu trả lời LLM hay khả năng chống hallucination của agent. Version accuracy cần chấm riêng; lượt BTC hiện tại đã rà tay sáu câu version-conflict như ghi trong bảng metric.

`run_eval.py` ở root vẫn dành cho eval hội thoại baseline/full và xuất trace; nó không có cờ `--rag-*` dư. Kết nối `rag_client_factory` được giữ vì agent cần policy MCP trong lúc chạy hội thoại, không phải để tạo file kết quả QA này.

### Kiểm chứng export (lần chạy cũ; không phải kết quả hiện tại)

Đã chạy Jina Hybrid với public ranking, ngày 2026-10-15, ingest 99 chunks và hoàn tất 60/60 QA không lỗi tại `outputs/rag/eval/jina-console-scores/` (ignored). Runner in điểm reference ra terminal: Recall@5 91,5%, multi-hop full@5 83,3%, restricted abstain 100%. Đã kiểm tra output chỉ chứa labels, results, run manifest; không có report điểm hoặc trường metrics trong manifest. Labels giữ nguyên byte so với `rag/qa_labeled.json`. Bộ 4 regression test về completeness, từ chối/lỗi, duplicate QID và audit IDs đã qua; file `evals/reference_eval.py` không bị chỉnh sửa.

## Generalization độc lập (26/11/2026; cấu hình lịch sử)

Đợt generalization trước đó so sánh 5 cấu hình trên BTC/dev và một held-out độc lập 60 câu. Cấu hình metadata-only được chọn dựa trên dev rồi đóng băng trước khi chạy held-out. Kết quả held-out metadata-only: Recall@5 89,3%; multi-hop full Recall@5 88,9%; restricted Recall@5 75%; unanswerable abstention 40%; restricted abstention 16,7%; false abstention 12,1%; extractive source coverage 81,8%; latency p50/p95 270/311 ms. Đây là bằng chứng của cấu hình và code tại thời điểm đó, không xác nhận code hiện tại.

Kết quả này giải thích vì sao trước đây expansion audit được tắt mặc định: expansion cải thiện restricted recall trên BTC nhưng không thêm retrieval gain trên dev; answerability gate tăng false abstention trên dev. Audit BTC sau đó khôi phục expansion **chỉ trong host-side audit ranking**, độc lập với public ranking, và cập nhật các kiểm tra governance/evidence. Không gộp số held-out cũ với số BTC hiện tại. Dataset generalization có 100 câu (40 dev, 60 held-out), split theo family; raw artifacts lịch sử có thể không còn trong checkout này.

## Kết quả audit BTC hiện tại (27/11/2026)

Chạy Jina v3 Hybrid trên CPU, top-k 5, `call_date=2026-10-15`, scorer không đổi `evals/reference_eval.py::rag_eval`. BTC: 60/60 câu hoàn tất, 0 lỗi pipeline, 0 câu trong `failures.json`. Run folder: `outputs/rag/eval/btc-audit-20261126T170320Z/btc/` (tên timestamp UTC; chạy lúc 27/11 theo giờ Việt Nam). Manifest ghi index SHA256 `6934e78dc1d089862ca9e15c76ac3b408683c7e58afb253e646820e17f82f8e8`.

Lệnh chạy riêng BTC (không phụ thuộc bộ dev):

```powershell
.venv-rag-cpu/Scripts/python.exe -X utf8 scripts/eval/run_rag_eval.py --qa dataset/btc/rag/qa_labeled.json --audit-evidence
```

Runner tự ingest policy và tạo/dùng embedding cache theo index/model signature; không cần tự embed trước. Nếu chưa có model/cache, lần đầu cần tải model và dependencies theo hướng dẫn cài ở trên. Mỗi lần chạy ghi một thư mục timestamp mới trong `outputs/rag/eval/`. `scripts/eval/audit_rag_btc.py` còn chạy dev và dev-no-expansion; trong checkout này nó đã hoàn tất BTC nhưng dừng ở dev vì file `outputs/rag/generalization/development.json` không tồn tại.

| Metric theo bộ BTC | BTC mới chạy | Dev cũ (26/11, không chạy lại) |
|---|---:|---:|
| Recall@3 / Recall@5 (59 câu có relevant IDs) | 93,2% / 100% | 97,1% / 97,1% |
| Multi-hop full Recall@3 / @5 | 58,3% / 83,3% | 83,3% / 100% |
| `by_type_recall@5`: single / multi-hop / version / numeric / unanswerable / restricted | 100% / 100% / 100% / 100% / 100% / 100% | Không đo lại |
| Abstain accuracy (restricted + unanswerable) | 13/13 = 100% | Báo cáo cũ: 100% |
| Unanswerable abstention / restricted abstention | 8/8 = 100% / 5/5 = 100% | Báo cáo cũ: 100% / 100% |
| False abstention (câu trả lời được) | 0/47 = 0% | Báo cáo cũ: 0% |
| Version accuracy (6 câu, rà tay trên answer trích xuất) | 6/6 = 100% | Không đo lại |
| p50 / p95 search mỗi câu sau warm-up (nearest-rank p95) | 344,8 / 635,3 ms | Báo cáo cũ: 270 / 311 ms |
| Nạp model/index; warm-up passage/query | 121,3 s; 45,5 s | Không đối chiếu |

BTC `rag_eval()` tính Recall@3/@5 trên 59 câu có relevant IDs, multi-hop full recall trên 12 câu, abstention riêng cho unanswerable/restricted, false abstain, và `by_type_recall@5` cho sáu loại (25 single, 12 multi-hop, 6 version-conflict, 4 numeric, 8 unanswerable, 5 restricted). Abstain accuracy gộp được tính từ nhãn và kết quả: cả 8 unanswerable và 5 restricted đều abstain. Reference scorer không tự tính `version_accuracy`; mình đã rà thủ công 6 câu Q38–Q43 bằng `expected_answer` và phần trả lời trích xuất, kết quả 6/6 theo đúng ngày/phiên bản áp dụng. Chấm này chỉ đánh giá output extractive của benchmark, không phải câu trả lời LLM/agent production. Lượt này không chạy agent hội thoại để chấm phần `agent_text`.

Restricted Recall dùng ID trong host-only audit ranking, theo yêu cầu ghi nhận retrieved IDs kể cả khi abstain. Ranking đó có thể chứa ID restricted được biểu diễn bằng metadata đã làm sạch; đây không phải public answer evidence. Public ranking dùng query gốc, restricted body bị bỏ khỏi index, và chỉ chunk public có thể đi vào câu trả lời. Hai câu BTC còn thiếu một trong các chunk multi-hop ở top 5: Q26 thiếu `VC-02`, Q37 thiếu `FAQ-18`; vì vậy Recall@5 tổng thể 100% không đồng nghĩa multi-hop full recall hoàn hảo.

So với phép đo BTC trước đó cùng audit mode nhưng không expansion (Recall@5 93,2%, restricted Recall@5 20%, unanswerable abstention 87,5%, false abstention 6,4%), BTC mới chạy cải thiện các chỉ số nêu trên. Kết quả mới có 60 retrieved-ID lists kể cả abstain, 8/8 mục restricted trong index có body rỗng, không có restricted ID trong public chunk IDs và 0 miss theo tiêu chí failure list của runner. Phần dev expansion/no-expansion bằng nhau là số từ báo cáo cũ, chưa tái chạy do thiếu dev dataset.

Thay đổi trong lượt RAG này: khôi phục expansion khái niệm cho audit-only, sửa false entity detection (category/conversation/duration/gift), nhận ra entity sản phẩm không hỗ trợ kể cả khi diễn đạt gián tiếp, yêu cầu bằng chứng cho integration/delivery/certification/color/lifetime/silence claims, xử lý “không kinh doanh” như abstention ở extractive mode, từ chối yêu cầu nội bộ thuộc recording/compensation/performance, và yêu cầu đúng category sản phẩm trong bằng chứng bảo hành.

Lần chạy mới ghi metrics và raw results tại `outputs/rag/eval/btc-audit-20261126T170320Z/btc/`; p50/p95 đo trên 60 câu sau warm-up, không gồm ingest/model load/warm-up. Dev và dev-no-expansion không có raw artifact trong lượt này vì dataset dev vắng mặt. Các lượt eval dùng extractive answer, không gọi generation LLM; chưa đánh giá chất lượng ngữ nghĩa câu trả lời production hoặc tổng quát hóa sang policy families mới.

## Benchmark retriever CPU, lần chạy 07/11/2026 (lịch sử)

Cùng 99 policy chunks, 60 câu hỏi BTC, scorer gốc, `call_date=2026-10-15`, một worker, không sinh câu trả lời bằng LLM. Có 59 câu có relevant chunks và 12 câu multi-hop. Cả 7 cấu hình hoàn tất 60/60 câu không có pipeline error. Môi trường: Windows 11 x64, 12 logical CPUs, RAM 15.67 GiB, Python trong `.venv-rag-cpu`, PyTorch `2.6.0+cpu`, 2 Torch threads. Index SHA256: `5f63cd051e8e96e4ac9b8f1bd1256ea581a7ab9da4517c3aeaa39ba51e861026`.

| Retriever | Recall@3 (59) | Recall@5 (59) | Multi-hop full@3 (12) | Multi-hop full@5 (12) | p50/p95 ms (60) | Load/index s |
|---|---:|---:|---:|---:|---:|---:|
| Linked BM25 | 48/59 (81.4%) | 52/59 (88.1%) | 5/12 (41.7%) | 9/12 (75.0%) | 22.0 / 35.8 | 0.002 |
| E5-small Dense | 49/59 (83.1%) | 52/59 (88.1%) | 2/12 (16.7%) | 7/12 (58.3%) | 35.7 / 98.2 | 0.002* |
| E5-small Hybrid | 49/59 (83.1%) | 54/59 (91.5%) | 4/12 (33.3%) | 7/12 (58.3%) | 58.5 / 113.5 | 0.042* |
| BGE-M3 Dense | 51/59 (86.4%) | 53/59 (89.8%) | 6/12 (50.0%) | 9/12 (75.0%) | 206.2 / 459.6 | 19.827 |
| BGE-M3 Hybrid | 50/59 (84.7%) | 54/59 (91.5%) | 6/12 (50.0%) | 8/12 (66.7%) | 222.7 / 397.1 | 15.549 |
| Jina v3 Dense | 53/59 (89.8%) | 55/59 (93.2%) | 5/12 (41.7%) | 9/12 (75.0%) | 228.0 / 336.0 | 20.032 |
| **Jina v3 Hybrid** | 52/59 (88.1%) | **55/59 (93.2%)** | 6/12 (50.0%) | **10/12 (83.3%)** | 299.7 / 598.8 | 38.270 |

`*` E5 load model lười trong warm-up; E5 Dense warm-up đầu tiên mất 181.204 s do tải/build cache, E5 Hybrid warm-up 17.341 s. Các neural run khác đã load passage cache tương thích; warm-up dưới 0.2 s. Latency trên là search/query sau warm-up, không gồm load model. Đợt chạy này không lấy mẫu peak RSS, nên không có số RAM local để so sánh. Model Jina load với cảnh báo tokenizer Mistral regex và SentenceTransformers tạo mean-pooling mặc định; cần kiểm tra pooling trước khi coi benchmark là kết luận cuối.

| Retriever | Single R@5 (25) | Multi-hop R@5 (12) | Version R@5 (6) | Numeric R@5 (4) | Unanswerable abstain (8) | Restricted abstain (5) | False abstain (47) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Linked | 23/25 | 11/12 | 6/6 | 3/4 | 6/8 | 5/5 | 0/47 |
| E5 Dense | 25/25 | 10/12 | 6/6 | 4/4 | 6/8 | 5/5 | 1/47 |
| E5 Hybrid | 25/25 | 11/12 | 6/6 | 4/4 | 7/8 | 5/5 | 0/47 |
| BGE Dense | 25/25 | 10/12 | 6/6 | 4/4 | 7/8 | 5/5 | 1/47 |
| BGE Hybrid | 25/25 | 11/12 | 6/6 | 4/4 | 6/8 | 5/5 | 0/47 |
| Jina Dense | 24/25 | 12/12 | 6/6 | 4/4 | 6/8 | 5/5 | 0/47 |
| **Jina Hybrid** | **25/25** | **12/12** | **6/6** | **4/4** | 6/8 | 5/5 | 0/47 |

Jina Hybrid được chọn vì đồng hạng Recall@5 cao nhất và đạt multi-hop full@5 cao nhất. BGE Hybrid có p95 thấp hơn nhưng multi-hop full@5 chỉ 8/12. Đây là BTC development set, không phải held-out validation; kết quả retrieval không chứng minh chất lượng câu trả lời của agent. Kết quả gốc local còn ở `data/rag/evaluations/full-2026-11-07/` (ignored); scorer gốc vẫn ở `evals/reference_eval.py`.

## File cần giữ

- `src/ecommerce_callcenter_agent/rag/`: ingestion, filtering, ranking, encoder và passage cache.
- `src/ecommerce_callcenter_agent/agent/nodes/retrieval.py`: query và ghép policy/memory vào graph.
- `src/ecommerce_callcenter_agent/mcp_servers/rag_server.py`: tìm policy theo yêu cầu của agent/MCP client.
- `scripts/setup_offline_rag_models.ps1`, `scripts/install_offline_rag_models.ps1`, `scripts/verify_offline_rag_models.py`: cài và xác minh ZIP offline.
- `scripts/dev/search_rag.py`, `scripts/dev/search_offline_rag.ps1`, `scripts/ingest_policy.py`: search và rebuild index.
- `scripts/eval/run_rag_eval.py`: ingest, chạy bộ QA với một model CPU và xuất labels/results/manifest để chấm BTC riêng.
