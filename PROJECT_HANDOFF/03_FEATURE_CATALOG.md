# 03 · Feature Catalog

← [02_SYSTEM_ARCHITECTURE.md](02_SYSTEM_ARCHITECTURE.md) · Tiếp: [04_DATA_AND_WORKFLOWS.md](04_DATA_AND_WORKFLOWS.md)

> Phạm vi: **tính năng liên quan tới website**. Lane dataset/TTS/ASR-benchmark gộp vào §F.
>
> Nhãn: `[OK]` `[IMPL]` `[PART]` `[PLAN]` `[?]` — xem [README §3](README.md#3-mức-độ-kiểm-chứng).
> Web suitability: **Expose now** · **Adapter required** · **Internal only** · **Blocked**.
> ✨ = mới kể từ bản phân tích 2026-11-17.

---

## A. HTTP API layer

### A1 · Agent single-turn

| Field | Nội dung |
|---|---|
| **Feature** | `POST /agent/message` — một lượt agent, không lưu hội thoại |
| **Inputs** | `AgentRequest`, `extra="forbid"`: `session_id`, `turn_id` (qua `safe_source_id`), `message`, `channel` ∈ 5, `call_date` ISO, `identifiers` ⊆ {`phone`,`zalo_id`,`fb_id`}, ✨ `input_mode` ∈ `text`/`speech`/`null` |
| **Processing** | `services.runtime.run()` → Input Guard → perception → graph → Output Guard |
| **Outputs** | `AgentResponse`: `status`, `reply`, `identity_status`, `stop_reason` ∈ 7, `tool_calls[]`, `error` |
| **Evidence** | `api/message.py`; contract `agent/contracts.py` |
| **Status** | `[OK]` — `tests/test_api_message.py` |
| **Web suitability** | **Internal only.** Trả **409 `managed_conversation_requires_chat_api`** nếu session do chat quản lý → website phải dùng chat API |
| **Risks** | Không auth; 120 s/lượt; `status="failed"` vẫn trả HTTP 502/504/409 kèm body `AgentResponse` — client phải phân biệt với `ErrorResponse` |

✨ **`input_mode`**: `None` giữ mặc định theo kênh (hotline = speech, còn lại = text).
`AgentRequest.spoken()` quyết định dùng ITN số-nói hay quy tắc chính tả chat.
ChatService **luôn** gửi `input_mode="text"` vì tin được gõ vào ô chat.

### A2 · Chat vận hành (12 route)

| Field | Nội dung |
|---|---|
| **Feature** | CRUD conversation + messages + handoff queue + SSE |
| **Inputs** | Pydantic `StrictModel`; `OpaqueId` ≤128 qua `safe_source_id`; `Text` 1–16.000; `StaffId` regex `^\S+$` |
| **Processing** | `ChatService` → `ConversationCoordinator` (lock theo conversation) → `ChatStore` (SQLite tx) |
| **Outputs** | Mọi payload qua `render_chat_payload()` — redact PII |
| **Evidence** | `api/chat.py:102-206`; `chat/service.py`; `chat/store.py` |
| **Status** | `[OK]` — `tests/test_api_chat.py`, `test_chat_store.py` |
| **Web suitability** | **Expose now** — xương sống của website |
| **Risks** | Không auth; `staff_id` tự khai nên **bất kỳ ai** cũng nhận được phiên của người khác; SSE giữ kết nối trên 1 worker |

> **Chat API không đổi** so với bản phân tích trước — diff chỉ có 1 dòng (`input_mode="text"`).

### A3 · ✨ Improvement / C.5 (5 route)

| Field | Nội dung |
|---|---|
| **Feature** | `GET /improvement/status`, `GET /proposals`, `GET /proposals/{id}`, `POST /proposals/{id}/review`, `POST /c5-demo` |
| **Inputs** | `ProposalReview{decision ∈ approve/reject, reviewer_id 1–80, reason 1–1000}` (trim trước validate); `status` ∈ `pending`/`approved`/`rejected`/`null` |
| **Processing** | `ImprovementStore` mở theo request (`with _store(request)`), không giữ connection |
| **Outputs** | `{proposals: […]}` / `{proposal: {…, feedback: […]}}` / kết quả demo |
| **Evidence** | `api/improvement.py` (214 dòng) |
| **Dependencies** | `API_IMPROVEMENT_DB` bắt buộc → thiếu thì **503 `improvement_not_configured`** |
| **Status** | `[OK]` — `tests/improvement/` (6 module) |
| **Web suitability** | **Expose now** cho 4 route đọc/duyệt (P1). ⚠️ `POST /c5-demo` cần cân nhắc — xem dưới |
| **Risks** | `default_reviewer` lấy từ **`getpass.getuser()` của server**, không phải người dùng web — website **phải** cho sửa và không coi đó là danh tính xác thực |

⚠️ **`POST /improvement/c5-demo` là ngoại lệ nguy hiểm nhất trong API**:

| Thuộc tính | Chi tiết |
|---|---|
| Làm gì | Spawn **4 subprocess** tuần tự: `run_c5_eval.py` → `reference_eval.py` → `cli feedback ingest` → `cli proposal generate` |
| Tốn gì | **Gọi LLM thật** (cả eval lẫn LLM rút exemplar). Ghi vào `runs/c5/ui-demo/<run_id>/` |
| Timeout | **300 s mỗi bước** (tổng tới 20 phút) |
| Gate | `API_C5_DEMO_ENABLED` (mặc định `false`) → **403 `c5_demo_disabled`**; thêm `API_IMPROVEMENT_DB` → 503 |
| Chống chạy chồng | `app.state.c5_demo_running` → **409 `c5_demo_running`** |
| Rủi ro | Trên backend 1 worker, nó chiếm process hàng phút. Không có cách huỷ. Scene cố định `C5OK-007` |

### A4 · Offline audio

| Field | Nội dung |
|---|---|
| **Feature** | `POST /perception/audio` — ASR local + diarization + extraction |
| **Inputs** | multipart **đúng 2 phần**: `file` + `metadata` (JSON `AudioMetadata`). Phần lạ → 422 |
| **Outputs** | `AudioResponse`: `text`, `normalized_text`, `perception`, `segments[]`, `turns[]`, `asr`, `timing` (6 mốc) |
| **Evidence** | `api/audio.py`; `audio/contracts.py` |
| **Status** | `[OK]` — `tests/test_audio_pipeline.py`, `test_diarization.py` |
| **Web suitability** | **Expose now** |
| **Risks** | **13 mã lỗi riêng** phải map đúng; `role` của speaker **luôn `unknown` nếu không xác minh được** |

### A5 · SafetyMiddleware

| Field | Nội dung |
|---|---|
| **Feature** | Chặn request quá lớn **trước** multipart parse; `Cache-Control: no-store`; tắt tracing quanh việc đọc body |
| **Evidence** | `api/middleware.py` |
| **Status** | `[OK]` |
| **Risks** | Toàn bộ body buffer trong RAM. 1 worker + 10 MiB upload → chịu được rất ít request đồng thời |

### A6 · Health endpoint

| Field | Nội dung |
|---|---|
| **Status** | `[PLAN]` — grep `/health`, `/healthz`, `/readyz` trong `src/` → **rỗng** |
| **Web suitability** | **Adapter required**. ✨ Tạm thời `GET /improvement/status` là endpoint rẻ nhất để biết backend sống (nó **không** yêu cầu DB nào, chỉ đọc settings + file scene) |

---

## B. Chat & handoff

### B1 · Conversation lifecycle

| Field | Nội dung |
|---|---|
| **Feature** | Tạo/đọc/liệt kê/đóng phiên; `conversations.id` **chính là** `session_id` của agent |
| **Outputs** | 11 field public + `handoff_status` + `handoff_id` (+ `last_message` khi list) |
| **Evidence** | `chat/service.py`; `chat/migrations/001_initial.sql` + `002` |
| **Status** | `[OK]` |
| **Web suitability** | **Expose now** |
| **Risks** | `identifiers` thô lưu trong DB nhưng **không** ra HTTP. Website không được đưa chúng lên URL |

### B2 · Idempotent messaging

| Field | Nội dung |
|---|---|
| **Feature** | `client_message_id`; gửi lại cùng ID cùng nội dung → receipt cũ; khác nội dung → `message_conflict` |
| **Processing** | `UNIQUE(conversation_id, client_message_id)` + `begin_message`/`finish_message` 2 pha |
| **Outputs** | HTTP 200 / **202 processing** / **502 failed** / **409 interrupted** |
| **Status** | `[OK]` — `tests/test_chat_store.py`, `test_frontend_state.py` |
| **Web suitability** | **Expose now** |
| **Risks** | Website **phải** giữ `client_message_id` bền qua reload. `UNIQUE INDEX one_agent_reply` đảm bảo 1 reply/1 tin khách |

### B3 · ✨ Handoff queue — nay hoàn chỉnh

| Field | Nội dung |
|---|---|
| **Feature** | Agent tự công bố case → hàng chờ → nhân viên nhận |
| **Producer** ✨ | `agent/nodes/tool.py:756` gọi `_handoff_notice(state, brief, result)` sau mỗi `handoff_transfer`. Quy tắc: `ok` + có `ticket_id` → **`queued`**; lỗi `timeout`/`transport` → **`unknown`**; bị từ chối hoặc brief không hợp lệ → **không công bố gì** |
| **Quyết định chuyển** | `agent/handoff_rules.py` (357 dòng): regex tiếng Việt cho "xin gặp người", từ chối gặp người, câu hỏi an toàn, hàng trẻ em, nhiều lần chưa giải quyết; `handoff_verdict(state)` |
| **Chống trùng** | `_handoff_already_sent(state)` chặn gửi ticket thứ hai trong một cuộc |
| **Brief** | 9 field bắt buộc; thiếu → `handoff_brief_incomplete`; host **ghi đè** `customer_phone`+`customer_name` |
| **Consumer** | `chat/coordinator.py::_consume_notice` → `_HandoffNotice` validate ngặt → `start_handoff` + `settle_handoff` |
| **Accept** | `BEGIN IMMEDIATE` + compare-and-set; người thứ 2 → **409**; cùng người → **idempotent 200** |
| **Evidence** | `agent/nodes/tool.py:301-318,756`; `agent/handoff_rules.py`; `chat/coordinator.py`; `api/chat.py:154-169` |
| **Status** | **`[OK]`** — `tests/test_handoff_flow.py`, `test_handoff_rules.py`, `test_handoff_brief_history.py` |
| **Web suitability** | **Expose now** |
| **Risks** | `_HandoffNotice` rất ngặt: `queued` **bắt buộc** có ticket xác nhận **và** brief khác rỗng, ngược lại → `invalid_handoff_state` (409). Website phải hiển thị `unknown` khác `queued` |

### B4 · Staff context (brief + identity + memory)

| Field | Nội dung |
|---|---|
| **Feature** | `GET /staff/conversations/{id}/context` — một lần gọi lấy đủ ngữ cảnh |
| **Outputs** | `{conversation, handoff, identity{status, customer_ref}, memory{status, data}}`; `memory.status` ∈ `disabled`/`identity_unresolved`/`available`/`error` |
| **Evidence** | `chat/service.py::get_staff_context` — **không đổi** |
| **Status** | `[OK]` — `tests/test_api_memory.py` |
| **Web suitability** | **Expose now** — endpoint giàu giá trị nhất cho workspace |
| **Risks** | **4 trạng thái memory phải hiển thị khác nhau.** `error` ≠ "khách chưa có lịch sử" |

### B5 · Staff messaging + owner enforcement

| Field | Nội dung |
|---|---|
| **Feature** | `POST /staff/conversations/{id}/messages`; AI dừng khi `owner_type=staff` |
| **Processing** | Coordinator đẩy owner vào RAM qua `runtime.set_owner()` — hiệu lực **kể cả khi một LLM call đang bay** |
| **Status** | `[OK]` |
| **Risks** | Chưa accept → `staff_not_assigned` (409). Takeover giữa lượt **xoá** AIMessage vừa sinh |

### B6 · SSE event stream

| Field | Nội dung |
|---|---|
| **Feature** | `GET /conversations/{id}/events` — `text/event-stream` |
| **Inputs** | `Last-Event-ID` header **hoặc** `?after_id=`; sai → 422 |
| **Processing** | Validate cursor trước khi mở stream; poll DB 0,5 s; heartbeat 15 s; dừng khi disconnect |
| **Status** | `[OK]` |
| **Web suitability** | **Expose now** — nên dùng thay polling 3 s của Streamlit |
| **Risks** | 1 worker: mỗi SSE là một coroutine sống lâu. CORS chỉ allow `Content-Type` + `Last-Event-ID` |

---

## C. Agent core

### C1 · LangGraph orchestration

| Field | Nội dung |
|---|---|
| **Feature** | 11 node, điều phối bằng code (không phải ReAct prompt) |
| **Processing** | `START → working → orchestrator`; rẽ theo `next_action`; `retrieval → brief → capability_result`; `dispatch → tool → quote → observe → orchestrator`; `respond → END` |
| **Evidence** | `agent/harness.py::build_graph` — **không đổi** |
| **Status** | `[OK]` — `tests/test_orchestration.py`, `test_harness.py`, `test_agent_loop.py` |
| **Web suitability** | **Internal only** |

### C2 · Respond node — không gọi LLM thêm

`respond` chỉ chốt `AIMessage` đã có vào `final_response`. **Hệ quả: không có streaming token.**
Website **không được** dựng typewriter effect. `[OK]`.

### C3 · Session checkpoint & PII vault

| Field | Nội dung |
|---|---|
| **Processing** | `InMemorySaver()`; `_trust: dict[str, SessionTrust]`; `_session_locks` theo session |
| **Evidence** | `agent/runtime.py:42` |
| **Status** | **`[PART]`** — hoạt động đúng nhưng **không bền** |
| **Web suitability** | **Blocked** cho feature cần state sống qua restart |
| **Risks** | **Blocker.** `docs/ARCHITECTURE.md §11` tự ghi: *"Checkpoint phiên nằm trong RAM: restart backend làm mất phiên đang mở."* ChatService phát hiện và trả `runtime_session_unavailable` → [R-03](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-03) |

### C4 · ✨ Identity resolution — thêm `self_identified`

| Field | Nội dung |
|---|---|
| **Feature** | Resolve phone/zalo_id/fb_id → CRM; phát hiện đổi người nói; ✨ **resolve SĐT dùng chung khi khách tự giới thiệu tên** |
| **Outputs** | `IdentityResult` 5 status × 7 reason. ✨ `resolved` nay chấp nhận reason `self_identified` — *"One of several candidates sharing an identifier, chosen because the caller introduced themselves by name. **Weaker than an identifier match.**"* |
| **Evidence** | `agent/contracts.py`; `identity/self_identification.py` ✨ |
| **Status** | `[IMPL]` — ⚠️ `tests/memory/e2e/test_acceptance.py::A2SharedPhoneTests` có **1 ca FAIL** liên quan |
| **Web suitability** | **Expose now** (qua `identity_status`) |
| **Risks** | `self_identified` là bằng chứng **yếu hơn**. Website nên cân nhắc hiển thị khác với `resolved` thường — nhưng API **không** phơi `reason` ra, chỉ `status`. → [R-07](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-07) |

### C5 · Call Brief

| Field | Nội dung |
|---|---|
| **Feature** | Brief tiếp nối trước lượt đầu: đã liên hệ mấy lần, sản phẩm/giá đã tư vấn (nhãn **lịch sử**), nhu cầu còn hợp lệ, việc cần làm tiếp |
| **Processing** | `recall.call_brief()` + `agent/brief.py::_assemble()` → token budget + `_shed_plan()` |
| **Status** | **`[PART]`** — logic `[OK]`, nhưng **chỉ là Python function + MCP tool**. **Không có HTTP endpoint** |
| **Web suitability** | **Adapter required** |
| **Risks** | Website tạm thời chỉ thấy **Handoff Brief** qua `staff_context.handoff.brief_snapshot` — đó là **thứ khác** ([04 §5](04_DATA_AND_WORKFLOWS.md#5-hai-loại-brief-đừng-nhầm)) |

### C6 · ✨ Module nghiệp vụ mới trong `agent/`

| Module | LOC | Vai trò (suy từ tên + điểm nối) | Status |
|---|---|---|---|
| `checkout.py` | 803 | Luồng chốt đơn | `[IMPL]` `[?]` chi tiết |
| `working.py` | 911 | Working memory / slot | `[IMPL]` |
| `verifier.py` | 379 | Kiểm chứng claim trước khi trả lời | `[IMPL]` |
| `handoff_rules.py` | 357 | Quyết định chuyển người | `[OK]` |
| `persona.py` | 223 | Giọng điệu, chặn "hệ thống/nội bộ" | `[IMPL]` |
| `turn_kind.py` | 217 | Phân loại lượt | `[IMPL]` |
| `advisor.py` | 136 | Tư vấn sản phẩm | `[IMPL]` |
| `catalog_resolver.py` / `catalog_adapter.py` | 127 / 125 | Nối tên khách nói → SKU | `[IMPL]` |
| `promotions.py` | — | `with_validity()` — gắn hiệu lực promo vào kết quả pricing | `[IMPL]` |
| `ask_guard.py` | — | Chặn hỏi lại thứ đã biết | `[IMPL]` |

Tất cả **Internal only**. Agent 1 chỉ đọc điểm nối, không đọc thân → chi tiết là `[?]`.

---

## D. Guardrails (4 lớp) — tất cả `[OK]`, tất cả **Internal only**

| ID | Lớp | Làm gì | Evidence |
|---|---|---|---|
| D1 | **Input** | `prepare_request` + fingerprint SHA-256; `turn_conflicts`; `admit_turn` → `admit`/`replay`/`staff_owned`; `mask_input` → `[[PHONE_1]]` | `guardrails/input.py`, `pii.py` |
| D2 | **Action** | `check_tool_call`; **`check_order_quote`** (so digest cart/lines với `quote_snapshot`); **order ownership** (`ORDER_TOOLS`, `_order_owned`); `execution_allowed`; `remaining_time` | `guardrails/action.py`; `agent/nodes/tool.py:114,339,482-504` |
| D3 | **Result** | `check_result` trên **mọi** node update; `mask_crm`; `safe_tool_trace` | `guardrails/result.py`; `agent/harness.py` |
| D4 | **Output** | `validate_output`; **`grounded_output`** (chặn claim hoàn thành không có bằng chứng); `render_output`; `render_chat_payload`; `owner_decision` | `guardrails/output.py` |

`rejected_calls` (tool bị guard từ chối) **cố ý không** vào `tool_calls` và **cố ý không** vào
BTC trace, vì grader khớp `order.create` theo argument và sẽ đọc một lần bị từ chối thành một
đơn đã tạo. Đừng dựng UI hiển thị chúng như lịch sử tool.

---

## E. Năng lực nền

### E1 · Long-term memory

| Field | Nội dung |
|---|---|
| **Feature** | Profile fact (bi-temporal, supersede), Episodic, Journey, Quote history, Commerce reference, Operation ledger, Admission audit, Deletion marker |
| **Outputs** | `recall_patch()` → `{profile{data,stale_warnings,must_not_ask}, episodic{items}, commerce{quotes_history,orders,journeys}, semantic{…}}` |
| **Evidence** | `memory/` (5.681 LOC); 6 migration |
| **Status** | `[OK]` — 35 test module trong `tests/memory/`, ⚠️ **1 ca FAIL** (A2SharedPhone) |
| **Web suitability** | **Expose now** qua `staff_context.memory.data` |
| **Risks** | Website **phải** phân biệt `usable`/`stale`/`disputed` và **không** trình bày giá lịch sử thành giá hiện hành |
| ✨ Thay đổi | `memory/gate.py` **đã bị xoá**; `memory/identity.py` + `polarity.py` thêm vào. `MemoryServices.with_mem0(store)` nay là cách khởi tạo mặc định (Mem0 vẫn cần `SUDO_MEM0_RUNTIME=1`) |

### E2 · Memory erasure

`AgentRuntime.erase_customer(customer_ref, reason)`. `[IMPL]`.
**Web suitability: Blocked** — docstring: *"Not reachable from a conversation… wiring it to
anything a model can trigger would make an erasure something a prompt could cause."*

### E3 · Policy RAG

| Field | Nội dung |
|---|---|
| **Feature** | Tìm chính sách có lọc hiệu lực ngày / phiên bản / điều kiện / quyền truy cập **trước** khi xếp hạng |
| **Processing** | `dataset/btc/policy/` → `outputs/rag/index.json`; default Jina v3 Hybrid; ✨ `SUDO_POLICY_MODE` (`linked`/`hybrid`/`dense`/`off`) điều khiển truy hồi tự động mỗi lượt |
| **Status** | `[OK]` — ⚠️ `tests/test_rag_eval.py` pass, nhưng xem [R-05](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-05) |
| **Web suitability** | **Internal only** trong MVP |
| **Risks** | **`models/` rỗng** — phải chạy `scripts/setup.py`. **Jina v3 license CC-BY-NC-4.0**. Corpus chứa file **hết hiệu lực** và file **NỘI BỘ** |

### E4 · Commerce tools (10 tool qua MCP)

| Tool | business_name | visibility |
|---|---|---|
| `crm_get_customer` | `crm.get_customer` | **trusted** — CRM thô, không vào model context |
| `catalog_search` | `catalog.search` | model_safe — token-AND substring, **không fold dấu**, màu/size **không** searchable |
| `inventory_check` | `inventory.check` | model_safe — `on` **bắt buộc** = `call_date` |
| `pricing_get_quote` | `pricing.get_quote` | model_safe — giá **1 đơn vị**; 4 danh sách promo riêng |
| `pricing_quote_order` | `pricing.quote_order` | model_safe — per-unit, **không merge** |
| `order_create` | `order.create` | model_safe |
| `order_status` | `order.status` | model_safe — BTC **OR** selector |
| `order_update` | `order.update` | model_safe — `update_address` **chỉ tạo ticket** |
| `schedule_callback` | `schedule.callback` | model_safe — trả `callback_at` + `moved_from` |
| `handoff_transfer` | `handoff.transfer` | model_safe — 9 field bắt buộc |

| Field | Nội dung |
|---|---|
| **Status** | `[OK]` — 6 test module |
| **Web suitability** | **BLOCKED** cho HTTP exposure — xem E5 |
| **Risks** | **Mọi đơn/ticket/callback là mock process-local.** `order_create` **không có idempotency key** → *không blind retry khi timeout* |

<a id="e5-order-ownership"></a>

### E5 · Order ownership — tình trạng thật sự (không đổi)

| Tầng | Có kiểm owner? | Evidence |
|---|---|---|
| **Host (agent)** | **CÓ** — `ORDER_TOOLS = {"order_status","order_update"}`; `order_id` phải thuộc record CRM đã resolve hoặc `trust.created_orders[customer_ref]`; `_identity_record()` đòi `resolved` + đúng 1 match | `agent/nodes/tool.py:114,339,482-504` |
| **Commerce MCP server** | **KHÔNG** — `grep -c "owner"` = **0** | `mcp_servers/commerce_server.py` |

> ❌ **Không** xây `GET /api/orders/{id}` hay `POST /api/orders/{id}/actions`. Nếu cần sau này,
> **phải** thêm kiểm owner **trong** commerce server. → [R-02](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-02)

### E6 · ✨ C.5 Exemplar Bank

| Field | Nội dung |
|---|---|
| **Feature** | Vòng cải tiến có người kiểm soát: feedback → proposal → review → exemplar → release bất biến → activation |
| **Inputs** | Trace `full.jsonl` + `report.json` của một run; điều kiện ứng viên: **chốt đơn có `order_id` thật** *và* **đạt bộ chấm** |
| **Processing** | `improvement/{feedback,candidates,extraction,exemplars,corpus,service,store}.py` (1.387 LOC); LLM rút ví dụ **đã che PII** |
| **Outputs** | 8 bảng SQLite; `proposals.status ∈ pending/approved/rejected/superseded`; release có **TRIGGER chặn UPDATE/DELETE** |
| **Evidence** | `improvement/migrations/001_initial.sql`; `api/improvement.py`; `docs/C5_IMPROVEMENT.md` |
| **Status** | `[OK]` — `tests/improvement/` (6 module) |
| **Web suitability** | **Expose now** (P1) cho 4 route đọc/duyệt |
| **Risks** | **Mặc định tắt.** Agent chỉ đọc exemplar của release ghim **lúc khởi động** — duyệt xong phải restart. `docs/ARCHITECTURE.md §11` tự ghi: *"Thí nghiệm 65 kịch bản **chưa cho thấy cải thiện TSR**"* → website **không được** trình bày đây là cải tiến đã chứng minh |

### E7 · Perception pipeline

`PerceptionResult{intent, entities[Entity{…, polarity}], uncertainties}`.
`Entity.value=None` bị **từ chối** — *"Unknown values belong in uncertainties, not null entities"*.
`[OK]`. **Expose now** chỉ qua `AudioResponse.perception`.
✨ `+1.123 dòng` so với bản trước (`extract.py` +746, `entity_schema.py` +321, `fallback.py` +196).

### E8 · ✨ Customer simulator

| Field | Nội dung |
|---|---|
| **Feature** | Chạy agent với simulator khách chuẩn BTC qua nhiều seed; đo TSR mean ± stdev, spread ≤10 điểm |
| **Outputs** | `simulator_log.jsonl` (spec §4), `simulator_debug.jsonl`, `simulator_report.json` |
| **Evidence** | `run_simulator.py`; `src/…/simulator/` (1.099 LOC); `dataset/btc/simulator/customer_simulator_spec.md` |
| **Status** | `[IMPL]` — `tests/simulator/test_rules.py` |
| **Web suitability** | **Blocked** — tốn LLM thật, chạy lâu |

### E9 · Skills (progressive disclosure)

Registry đọc `SKILL.md`, selector chọn theo state, render vào prompt. 1 skill: `order-completion`.
✨ `SUDO_SKILL_RUNTIME` ∈ `off`/`shadow`/`active` (mặc định `off`). `[OK]` — `tests/skills/`.
**Internal only.**

---

## F. Lane đánh giá & dataset (*ngoài phạm vi website*)

| ID | Feature | Status | Web suitability |
|---|---|---|---|
| F1 | `run_eval.py` — ✨ `--config` (1 arm) hoặc `--configs`, `--workers`, `--no-warmup`, warm-up trước khi đo | `[OK]` | **Blocked** |
| F2 | `evals/reference_eval.py` — chấm, gộp được Agent + RAG + ASR vào một report | `[OK]` | **Blocked** — website chỉ **upload report đã chấm** |
| F3 | ASR eval (WER/CER/entity) | `[OK]` | Internal only |
| F4 | RAG eval (Recall@3/@5, từ chối đúng) | `[OK]` | Internal only |
| F5 | Excel → BTC scenario import | `[OK]` | Internal only |
| F6 | Dataset generation + judge | `[OK]` | Internal only |
| F7 | TTS sinh audio | **`[PART]`** — `zerotts` chưa cài → 1 test error | Internal only |
| F8 | ✨ `scripts/setup.py` một lệnh | `[IMPL]` | Internal only |
| F9 | ✨ `scripts/dev/check_test_leak.py` | **`[PART]`** — **đang lỗi** `AttributeError` → cơ chế chống rò bộ test không chạy | Internal only → [R-05](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-05) |

---

## G. UI Streamlit hiện tại (tham chiếu để port)

| ID | Trang | URL | Status | Vai trò với Agent 2 |
|---|---|---|---|---|
| G1 | Trung tâm hội thoại | `/` | `[IMPL]` | **Spec chi tiết nhất** cho `/workspace` |
| G2 | Hiệu quả & demo | `/hieu-qua` | `[IMPL]` | Spec cho `/insights`. ✨ **5 tab** (thêm "Proposal") |
| G3 | Mô phỏng khách hàng | `/khach-hang` | `[IMPL]` | Spec cho `/chat` |
| G4 | Ghi âm offline | `/ghi-am` | `[IMPL]` | Spec cho `/recordings` |
| G5 | `ApiClient` (265 dòng) | — | `[IMPL]` | **Validate response rất kỹ** — port sang TS, ✨ nay có 5 method C.5 |
| G6 | `state.py` helpers | — | `[OK]` — `tests/test_frontend_state.py` | `new_message`, `merge_messages`, `receipt_final`, `refresh_messages` — **port nguyên văn** |
| G7 | `components.py` | — | `[IMPL]` | `status_label`/`chat_bubble`/`render_brief` + nhãn tiếng Việt |
| G8 | `insights.py` | — | `[IMPL]` | `estimate_impact()` + `report_rows()` whitelist |
| G9 | `theme.py` | — | `[IMPL]` | Nguồn design token |

> Các trang Streamlit **không có test UI**. Chỉ `state.py` (G6) được phủ.
> ⚠️ Agent 1 **chưa đọc thân** 189 dòng tab C.5 mới trong `presenter.py`.
