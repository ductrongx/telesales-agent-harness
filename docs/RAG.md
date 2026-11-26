# Policy RAG: cài đặt, tích hợp và kết quả BTC

> Kết quả và cấu hình hiện tại ngày 26/11/2026: [RAG_BTC_CURRENT_REPORT.md](RAG_BTC_CURRENT_REPORT.md).
> Các bảng R9/generalization bên dưới là kết quả lịch sử; xem báo cáo hiện tại trước khi chọn cấu hình.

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
python -X utf8 scripts/run_rag_eval.py
```

Mặc định: Jina v3 Hybrid, `call_date=2026-10-15`, bộ 60 câu `rag/qa_labeled.json` ngang hàng `evals/`, top 5. Không cần LLM/API key. Runner tự ingest toàn bộ `dataset/btc/policy/` vào `outputs/rag/index.json` (kể cả khi index đã tồn tại), nạp model một lần trên CPU từ package offline/cache hoặc Hugging Face, chuẩn bị các passage variant theo context của tất cả câu hỏi, warm-up một query, rồi chạy toàn bộ QA trong cùng tiến trình. Không tự cài dependencies; lượt tải weights đầu tiên cần mạng nếu chưa có model/cache đầy đủ. Các biến `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` và `SUDO_RAG_OFFLINE_MODELS` vẫn được tôn trọng.

Không truyền nhãn `type`, `relevant_chunk_ids` hoặc `expected_answer` vào retrieval/generation. Context dùng ngày CLI cố định; ngày đơn hàng rõ ràng trong câu hỏi được xử lý bởi logic runtime hiện có. Không tự bổ sung ngày dựa trên đáp án.

Có thể chọn model/mode và thư mục kết quả:

```powershell
python -X utf8 scripts/run_rag_eval.py --model bge-m3 --mode hybrid --out outputs/rag/eval/bge-hybrid-01
python -X utf8 scripts/run_rag_eval.py --model jina-v3 --mode dense --call-date 2026-10-15 --out outputs/rag/eval/jina-dense-01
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
python -X utf8 scripts/run_rag_eval.py --out outputs/rag/eval/jina-export-01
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

BTC `recall@k` là tỷ lệ câu có ít nhất một relevant ID trong top-k, không phải tỷ lệ số relevant chunks lấy được. Full-recall multi-hop yêu cầu đủ tất cả relevant IDs. Scorer đọc cờ từ chối từ pipeline; điểm này chưa chứng minh chất lượng câu trả lời LLM, version accuracy hay khả năng chống hallucination của agent.

`run_eval.py` ở root vẫn dành cho eval hội thoại baseline/full và xuất trace; nó không có cờ `--rag-*` dư. Kết nối `rag_client_factory` được giữ vì agent cần policy MCP trong lúc chạy hội thoại, không phải để tạo file kết quả QA này.

### Kiểm chứng export

Đã chạy Jina Hybrid với public ranking, ngày 2026-10-15, ingest 99 chunks và hoàn tất 60/60 QA không lỗi tại `outputs/rag/eval/jina-console-scores/` (ignored). Runner in điểm reference ra terminal: Recall@5 91,5%, multi-hop full@5 83,3%, restricted abstain 100%. Đã kiểm tra output chỉ chứa labels, results, run manifest; không có report điểm hoặc trường metrics trong manifest. Labels giữ nguyên byte so với `rag/qa_labeled.json`. Bộ 4 regression test về completeness, từ chối/lỗi, duplicate QID và audit IDs đã qua; file `evals/reference_eval.py` không bị chỉnh sửa.

## BTC eval CPU local, lần chạy 07/11/2026

## B7/B8 generalization audit (26/11/2026)

The R9 BTC gains and independent generalization results are documented in [RAG_GENERALIZATION_REPORT.md](RAG_GENERALIZATION_REPORT.md). The audit generated 100 source-grounded questions, split 40/60 with no family overlap, and ran all five ablations on BTC/development before freezing metadata-only for held-out evaluation. Outputs are under `outputs/rag/generalization/`.

R9 query expansion raises BTC restricted Recall@5 from 20% to 100%, but does not improve independent development retrieval over metadata-only. The evidence sufficiency gate improves unanswerable abstention on BTC but not on development and increases development false-abstention from 4.5% to 9.1%. Therefore expansions are removed from the default audit path and the gate is opt-in, disabled by default. The selected metadata-only configuration has held-out restricted Recall@5 75%, restricted abstention 16.7%, unanswerable abstention 40% and false-abstention 12.1%; B7 and B8 remain unresolved.

The original R9 evaluation is preserved in [RAG_B7_B8_REPORT.md](RAG_B7_B8_REPORT.md) as a benchmark result. Its 100% BTC metrics do not establish generalization or answer correctness. The independent-run security scan found no restricted body in the index, public evidence IDs or saved answers. All runs use extractive mode with zero LLM calls, so actual agent answer correctness remains unmeasured.

The audit synonym expansion operates only on sanitized audit metadata and is independent of public ranking; Jina v3 Hybrid remains unchanged. B7 retrieval target is met for this benchmark. B8 meets the benchmark abstention metric, while broad generalization remains a follow-up. See [the full report](RAG_B7_B8_REPORT.md) and [BTC gap list](BTC_GAP_LIST.md).

## BTC eval CPU local, lần chạy 07/11/2026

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
- `scripts/run_rag_eval.py`: ingest, chạy bộ QA với một model CPU và xuất labels/results/manifest để chấm BTC riêng.
