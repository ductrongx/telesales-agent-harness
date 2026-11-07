# Policy RAG: cài đặt, tích hợp và kết quả BTC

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
.\scripts\search_offline_rag.ps1 -Model jina-v3 -Query "Điều kiện đổi trả là gì?" -Mode hybrid
```

Nếu Jina được tải từ Hugging Face, dùng lệnh sau (để mạng hoạt động trong lượt đầu):

```powershell
$env:HF_HUB_OFFLINE = "0"
$env:TRANSFORMERS_OFFLINE = "0"
.\.venv-rag-cpu\Scripts\python.exe -X utf8 scripts\search_rag.py "Điều kiện đổi trả là gì?" --model jina-v3 --mode hybrid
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

Agent dùng `search_rag()` trong retrieval node. Luồng chính: `AgentRuntime.run` → `perceive` → `working` → `summarise` → `orchestrator` → `retrieval` → `orchestrator` → `respond`/tool. Query được rút phần lời chào, đuôi câu xã giao; follow-up mơ hồ có thể ghép tối đa hai user turns hợp lệ. Node lấy `call_date` từ host, chỉ dùng ngày đơn hàng đã có nguồn trong turn hiện tại, rồi gọi RAG với public access và top 5. Kết quả được lưu vào `retrieval_context.policy.items/sources`; trạng thái nằm tại `retrieval_context.status`. Câu xác nhận đặt hàng ngắn như “OK, lên đơn” ghi `skipped_non_policy`, xóa policy cũ và không chạy embedding. `route_retrieval` tường minh vẫn tìm. Memory cá nhân là nhánh riêng, chỉ dùng sau khi identity được xác minh.

MCP `policy_search` cũng mặc định Jina Hybrid. Có thể đặt `SUDO_RAG_MCP_MODEL=bge-m3|jina-v3|linked` và `SUDO_RAG_MCP_MODE=dense|hybrid` trước khi mở agent; các biến này chỉ cấu hình MCP, không đổi retrieval tự động. MCP client trực tiếp còn có thể truyền `model`/`mode` theo từng call. Agent chỉ thấy tham số `query`; host bổ sung câu hỏi gốc và ngày đáng tin cậy.

Chạy CLI và xem state/trace:

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
.\.venv-rag-cpu\Scripts\python.exe -X utf8 -m ecommerce_callcenter_agent.agent.cli --turn-timeout 120
```

Nếu Jina chỉ được lấy qua Hugging Face, đặt hai biến offline thành `"0"` khi mở CLI cho đến khi tự xác minh cache của máy đủ để chạy không mạng. Trong chat, hỏi một câu policy rồi nhập `/state retrieval_context`, `/state orchestration`, `/tools`; `/state` hiển thị toàn bộ checkpoint. CLI cần `.env` cấu hình LLM. Model được load một lần trong mỗi tiến trình; chạy lại một CLI mới sẽ load lại weights vào RAM nhưng passage cache không encode lại 99 chunks đã có cache hợp lệ.

API từ `main` cũng mở commerce MCP và policy RAG MCP trong cùng lifespan. Mặc định `API_AGENT_TIMEOUT=120` và UI chờ 150 giây để lượt đầu có thời gian load Jina trên CPU; có thể điều chỉnh qua `.env` theo máy triển khai.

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

Jina Hybrid được chọn vì đồng hạng Recall@5 cao nhất và đạt multi-hop full@5 cao nhất. BGE Hybrid có p95 thấp hơn nhưng multi-hop full@5 chỉ 8/12. Đây là BTC development set, không phải held-out validation; kết quả retrieval không chứng minh chất lượng câu trả lời của agent. Kết quả gốc local còn ở `data/rag/evaluations/full-2026-11-07/` (ignored); scorer gốc vẫn ở `dataset/btc/eval/reference_eval.py`.

## File cần giữ

- `src/ecommerce_callcenter_agent/rag/`: ingestion, filtering, ranking, encoder và passage cache.
- `src/ecommerce_callcenter_agent/agent/nodes/retrieval.py`: query và ghép policy/memory vào graph.
- `src/ecommerce_callcenter_agent/mcp_servers/rag_server.py`: tìm policy theo yêu cầu của agent/MCP client.
- `scripts/setup_offline_rag_models.ps1`, `scripts/install_offline_rag_models.ps1`, `scripts/verify_offline_rag_models.py`: cài và xác minh ZIP offline.
- `scripts/search_rag.py`, `scripts/search_offline_rag.ps1`, `scripts/ingest_policy.py`: search và rebuild index.
