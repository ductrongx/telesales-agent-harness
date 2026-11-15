# Mem0 — tích hợp với memory nghiệp vụ

## Nguồn dữ liệu chuẩn

SQLite giữ Profile, Episode/Event, Journey, Quote History, evidence, revision, TTL và
operation ledger. Mem0 là lớp tìm lại theo ngữ nghĩa, không thay thế dữ liệu nghiệp vụ
và không được dùng làm bằng chứng giá/tồn kho/khuyến mãi hiện hành.

Migration 006 thay `mem0_queue`/`mem0_memory_link` bằng:

| Bảng | Trách nhiệm |
|---|---|
| `mem0_sync_outbox` | Job từ write đã commit, identity subject, version, payload an toàn, lease/retry |
| `mem0_sync_ref` | Subject/customer → remote memory ID và trạng thái đồng bộ |
| `deletion_marker` | Chặn capture, worker và recall của khách đã yêu cầu xóa |

`WriteEngine` ghi domain data và outbox trên **cùng connection/transaction**.
Replay dùng operation ledger/fingerprint, không queue lại một write đã commit.
Worker dựng nội dung từ record có cấu trúc và gọi Mem0 với `infer=False`;
không có bước LLM extraction trong worker. Embedding vẫn cần backend/model.

## Bật ở ứng dụng

Memory dài hạn cần DB: `API_MEMORY_DB` ở API, `--memory-db` ở CLI, hoặc `--db`
ở `scripts/chat_memory.py`. Không cấu hình DB thì runtime không có memory dài hạn.
Eval `full` luôn tạo DB riêng theo scenario; `baseline_no_memory` không gắn memory.

API, CLI, terminal chat và eval cùng dùng `MemoryServices.with_mem0`.
Semantic mặc định tắt; SQLite vẫn hoạt động độc lập.

```powershell
# Local SDK; giữ các extra khác mà ứng dụng của bạn đang dùng.
uv sync --extra rag-e5 --extra mem0
$env:SUDO_MEM0_RUNTIME = "1"
$env:SUDO_MEM0_TRANSPORT = "local"
```

Local cần `OPENAI_API_KEY`, dùng embedding mặc định `text-embedding-3-small`.
`MEM0_EMBED_MODEL`, `MEM0_LLM_MODEL` và `MEM0_COLLECTION` là các override.
LLM model được cấu hình cho SDK nhưng structured writes không gọi extraction LLM.

HTTP dùng service trong `docker/mem0_service/`:

```powershell
$env:SUDO_MEM0_RUNTIME = "1"
$env:SUDO_MEM0_TRANSPORT = "http"
$env:MEM0_SERVICE_URL = "http://127.0.0.1:8077"
# Đặt MEM0_SERVICE_TOKEN và OPENAI_API_KEY trong môi trường; không ghi token vào repo.
docker compose -f docker/mem0_service/docker-compose.yml up -d --build
```

`auto` chọn HTTP khi có service token, local nếu không có.
`http` thiếu token hoặc backend được yêu cầu nhưng không khởi tạo được sẽ fail,
không tự đổi sang backend khác. Chỉ dùng `SUDO_MEM0_OPTIONAL=1` khi chủ động
chấp nhận semantic không hoạt động; không dùng tùy chọn đó để nghiệm thu benchmark.

## Worker vận hành

Worker không nằm trên reply path. Chạy định kỳ ở host với **cùng DB, transport và
collection** của ứng dụng. CLI đọc biến môi trường của tiến trình; có thể nạp `.env`
vào shell trước khi chạy.

```powershell
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3 --status
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3 --once --customer C-EXAMPLE
```

`--collection` chọn namespace khác mặc định. Local và HTTP cùng nhận namespace đó;
eval tách namespace theo run/arm/scenario, không dùng chung vector store giữa các lần chạy.
Worker có lease, retry giới hạn và giữ job `needs_reconcile` khi chưa xác nhận remote write.
Không coi queue còn pending/retry/dead-letter/unverified là đã đồng bộ xong.

## Xóa dữ liệu

`AgentRuntime.erase_customer` là đường trusted, không cho model gọi. SQL ghi tombstone,
xóa dữ liệu nghiệp vụ, scrub nội dung outbox và đánh dấu remote refs `deleted` trước
khi gọi remote. Recall bị chặn ngay cả khi Mem0 chưa xóa được.

Kết quả trả `store_is_clear` cho SQL và `semantic.complete` cho remote.
Lỗi remote giữ refs để retry và xuất hiện trong `unreachable`, không báo quên hoàn toàn.
MCP trusted `memory.erase` dùng cùng logic; không thể xóa checkpoint/vault ở tiến trình gọi.

```powershell
# Chỉ chạy cho yêu cầu xóa đã được xác minh; cũng xóa memory nghiệp vụ trong DB.
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3 --erase C-EXAMPLE
```

WAL, backups, trace xuất ra ngoài và CRM không tự biến mất. Không có backfill/rebuild
tự động cho các record cũ chưa được queue; bật semantic không đồng nghĩa dữ liệu cũ
đã được đồng bộ. Telemetry Mem0 bị tắt trước import; embedding có thể gửi nội dung
an toàn ra provider nên đây không phải hệ thống hoàn toàn offline.

## Eval

Runner drain worker sau mỗi call, trước call tiếp nối, và ghi preflight/postflight,
queue counts, unresolved refs cùng freshness vào `run.json`. Chỉ nhận một run semantic
khi manifest `completed`; `incomplete_semantic_sync` là diagnostic, không phải nghiệm thu.
Trace BTC giữ nguyên schema, `memory_writes` báo write nghiệp vụ, không coi enqueue
là remote write thành công. Lệnh xuất trace và chấm riêng: [run-eval.md](run-eval.md).
