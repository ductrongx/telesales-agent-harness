# `memory/` — DESIGN ONLY, chưa có implementation

**Package này không có runtime.** `__init__.py` rỗng và cố tình để rỗng. Không có bảng, không migration,
không `mcp-memory` server, không dependency mới nào được thêm cho memory.

Thiết kế Profile / Episodic / Journey ở trạng thái **`DESIGNED / PROPOSED`** — chờ mentor duyệt.
Năm mức không được đánh đồng: `DESIGNED` → `PROPOSED` → `APPROVED` → `IMPLEMENTED` → `MEASURED`.

| Tài liệu | Nội dung |
|---|---|
| [docs/DESIGN_MEMORY.md](../../../docs/DESIGN_MEMORY.md) | Ranh giới memory, 4 pipeline (D/A/B/C), 5 trách nhiệm ghi L1–L5, WHEN/EXTRACT/HOW, read path cho Call Brief / Handoff Brief / Timeline / `facts_used`, mô hình tin cậy, security, 18 walkthrough, contract delta, decision log + ADR-01..08 |
| [docs/DESIGN_MEMORY_STORE.md](../../../docs/DESIGN_MEMORY_STORE.md) | ADR SQLite vs Mem0 OSS/managed theo 15 tiêu chí, nguồn chính thức, trade-off, điều kiện xem lại |
| [docs/DESIGN_MEMORY_SCHEMA.md](../../../docs/DESIGN_MEMORY_SCHEMA.md) | Schema logic `ProfileFact`, `Episode`/`EpisodeEvent`, `Journey`, `QuoteHistory`, `CommerceReference`, `KeyRegistry` 15 key, `MemoryCandidate`, projection BTC, contract `mcp-memory` |

## Mười quyết định nền

1. **SQLite là system of record**; không dùng Mem0 ở M1 — Mem0 để LLM quyết `ADD/UPDATE/DELETE`, trái
   tiền đề "code quyết định ghi nhớ" của dự án.
2. **Ba tầng** Working / Profile / Episodic; **Journey là entity nghiệp vụ**, không phải tầng thứ tư.
3. **Ghi real-time theo lượt là đường chính**; background consolidation là tối ưu hoá và **tắt quyền
   commit trong mọi cấu hình chấm**.
4. **Episode = một phiên tương tác logic**; `btc_call_ref` là locator riêng, không đồng nghĩa phiên.
5. **Bốn pipeline**: D (CRM federation) · A (real-time) · B (consolidation) · C (recall có quyền).
6. **Ghi/đọc memory riêng chỉ khi `identity.status == "resolved"`**; ambiguous thì defer, không gán cho ai.
7. **Không lưu định danh trực tiếp, không lưu token `[[...]]`** — `PIIVault` là session-local.
8. **TTL theo `call_date` nghiệp vụ**; `recorded_at` chỉ để audit.
9. **Một công tắc baseline duy nhất ở biên CRM** — `baseline_no_memory` strip `sessions[]`/`orders[]`
   ngay tại biên, vẫn chạy identity + commerce như `full`.
10. **Nguyên tử trong một transaction SQLite trên một host; effectively-once theo `write_key`;
    không exactly-once qua crash.**
11. **Hai trục trạng thái tách biệt:** `confirmation_status` (`stated`/`confirmed`/**`disputed`**) và
    `lifecycle_status` (`active`/`stale`/`superseded`/`expired`/`deleted`). Một fact `confirmed` vẫn có thể
    `stale`; `stated → confirmed` là **confirmation promotion** có revision, **không** phải `no-op`.

## Hai việc phải xử lý trước khi implement

- ⚠️ **P0 bảo mật đang tồn tại, chưa vá.** Lịch sử của ứng viên ambiguous đi vào system prompt trước khi
  xác minh danh tính: `identity/resolver.py:58–59` → `agent/nodes/identity.py:63–76` →
  `agent/nodes/orchestrator.py:81,93`. Đây là **dependency của Identity/Security**, không phải việc của
  memory layer — lọc ở read path là quá muộn. Bản vá đề xuất và acceptance:
  [DESIGN_MEMORY.md §10.1](../../../docs/DESIGN_MEMORY.md).
- **CD-01 đã chốt phương án B:** M1 dùng **một lớp authorization ở harness**. `mcp-memory` thực thi
  contract nhưng không tự xác thực caller. Gọi đúng tên là *single-layer trust boundary*, không gọi là
  "hai lớp". Threat model và trigger nâng cấp: [DESIGN_MEMORY.md §7.1](../../../docs/DESIGN_MEMORY.md).

## Thứ tự implement đề xuất (mỗi bước một task riêng)

1. `KeyRegistry` + `ProfileFact` + điền `mcp_servers/memory_server.py` (0 byte) với `memory.read` /
   `memory.write`, cả hai `trusted`; thêm entry `memory` vào `configs/mcp.json`.
2. `retrieval_node` thật, thay `not_configured`.
3. `Episode` / `EpisodeEvent` / `Journey` / `QuoteHistory` + Call Brief.
4. Công tắc `baseline_no_memory` tại CRM history disclosure gate.
5. Chuyển checkpoint sang `langgraph-checkpoint-sqlite` (nhớ `LANGGRAPH_STRICT_MSGPACK=true`).

Tám quyết định Q1–Q8 và **ADR-01..ADR-08** đang ở trạng thái `PROPOSED`, chờ mentor duyệt. **CD-02..CD-07**
là dependency cần owner xác nhận khi mở task triển khai — [DESIGN_MEMORY.md §12–13](../../../docs/DESIGN_MEMORY.md).

**Ba dependency ngoài memory nhưng chặn giá trị của nó:** `confirmed_slots` hiện **không node nào ghi**;
`stage` luôn là `"S1"`; checkpoint là `InMemorySaver` nên `defer` không bền qua restart.
