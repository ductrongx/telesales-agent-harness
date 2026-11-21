# 11 · Source Evidence Map

← [10_RISKS_GAPS_AND_ASSUMPTIONS.md](10_RISKS_GAPS_AND_ASSUMPTIONS.md) · Tiếp: [12_AGENT_2_IMPLEMENTATION_PROMPT.md](12_AGENT_2_IMPLEMENTATION_PROMPT.md)

> Bảng truy vết: mỗi claim → file, symbol, dòng.
> Số dòng đúng tại **HEAD `5289f1b`, 2026-11-19**. Nếu code đổi, số dòng có thể lệch — symbol thì không.
>
> `SRC/` = `src/ecommerce_callcenter_agent/`. ✨ = mới kể từ `46b37d3`.

---

## 1. HTTP API

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| Uvicorn 1 worker, access log tắt | `SRC/main.py` | `main()` | — |
| `create_app` + lifespan + **4 router** | `SRC/api/app.py` | `create_app` | 18-67 |
| ✨ `improvement_router` được include | `SRC/api/app.py` | — | 11, 57 |
| ✨ `app.state.c5_demo_running` khởi tạo | `SRC/api/app.py` | — | 52 |
| App description "no authentication" | `SRC/api/app.py` | — | 42-46 |
| LangSmith tracing tắt quanh lifespan | `SRC/api/app.py` | `lifespan` | 28 |
| Lỗi lifespan không publish credential | `SRC/api/app.py` | `lifespan` | 35-37 |
| CORS: GET/POST, 2 header, no credentials | `SRC/api/app.py` | `create_app` | 59-66 |
| 5 exception handler | `SRC/api/errors.py` | `install_error_handlers` | — |
| `Cache-Control: no-store` mọi response | `SRC/api/middleware.py` | `track_send` | — |
| Bound body trước multipart parse | `SRC/api/middleware.py` | `SafetyMiddleware.__call__` | — |
| `POST /agent/message` | `SRC/api/message.py` | `post_message` | — |
| 409 nếu session do chat quản lý | `SRC/api/message.py` | `post_message` | — |
| `POST /perception/audio` | `SRC/api/audio.py` | `post_audio` | 15-64 |
| Form phải đúng `{file, metadata}` | `SRC/api/audio.py` | `post_audio` | 35-36 |
| ✨ 11 mã lỗi recognition → HTTP (thêm 3 diarization) | `SRC/api/audio.py` | `post_audio` | 47-57 |
| 12 route chat | `SRC/api/chat.py` | `router` | 102-206 |
| 503 nếu chat chưa cấu hình | `SRC/api/chat.py` | `_service` | 64-69 |
| Bảng mã lỗi chat → HTTP | `SRC/api/chat.py` | `_raise_chat` | 72-92 |
| 5 hình dạng receipt → 200/202/502/409 | `SRC/api/chat.py` | `send_message` | 133-140 |
| SSE + `Last-Event-ID` + heartbeat 15 s | `SRC/api/chat.py` | `events` | 172-206 |
| SSE validate cursor trước khi mở stream | `SRC/api/chat.py` | `events` | 177-185 |

### ✨ 1.1. Improvement router

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| Router prefix `/improvement` | `SRC/api/improvement.py` | `router` | 22 |
| Scene cố định `C5OK-007` | `SRC/api/improvement.py` | `SCENE_ID`, `SCENARIOS` | 23-26 |
| `ProposalReview` 3 field + trim | `SRC/api/improvement.py` | `ProposalReview` | 29-37 |
| 503 nếu thiếu `improvement_db` | `SRC/api/improvement.py` | `_store` | 44-49 |
| `GET /status` — không cần DB | `SRC/api/improvement.py` | `status` | 52-69 |
| `default_reviewer` = `getpass.getuser()` **của server** | `SRC/api/improvement.py` | `status` | 60 |
| `GET /proposals` + validate `status` | `SRC/api/improvement.py` | `proposals` | 72-77 |
| `proposal_id` qua `safe_source_id` → 404 | `SRC/api/improvement.py` | `proposal` | 80-90 |
| Review → 409 `proposal_review_conflict` | `SRC/api/improvement.py` | `review_proposal` | 93-109 |
| **`POST /c5-demo` spawn 4 subprocess** | `SRC/api/improvement.py` | `run_c5_demo` | 151-214 |
| Timeout 300 s mỗi bước | `SRC/api/improvement.py` | `_run_step` | 112-122 |
| Gate `c5_demo_enabled` → 403 | `SRC/api/improvement.py` | `run_c5_demo` | 154-156 |
| Lock `c5_demo_running` → 409 | `SRC/api/improvement.py` | `run_c5_demo` | 162-165, 213-214 |
| 4 lệnh chạy tuần tự | `SRC/api/improvement.py` | `run_c5_demo` | 173-186 |

### 1.2. Settings

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| ✨ `improvement_db` | `SRC/api/settings.py` | `Settings` | 29 |
| ✨ `c5_demo_enabled` default `False` | `SRC/api/settings.py` | `Settings` | 30 |
| ✨ **3 DB phải khác nhau** | `SRC/api/settings.py` | `separate_databases` | 55-58 |
| CORS wildcard bị từ chối | `SRC/api/settings.py` | `validate_origins` | 99 |
| Mapping biến môi trường | `SRC/api/settings.py` | `from_env` | 113-146 |
| ✨ `API_IMPROVEMENT_DB` / `API_C5_DEMO_ENABLED` | `SRC/api/settings.py` | `from_env` | 121-122 |
| ✨ `C5_DB_PATH` là fallback | `SRC/api/settings.py` | `from_env` | 145-146 |
| ✨ `audio_diarization_config()` | `SRC/api/settings.py` | — | — |

### 1.3. Lifespan

| Claim | File | Symbol |
|---|---|---|
| Thứ tự khởi tạo trong `AsyncExitStack` | `SRC/api/services.py` | `open_services` |
| Tắt 5 logger provider | `SRC/api/services.py` | `open_services` |
| MCP đăng ký close **trước** `__aenter__` | `SRC/api/services.py` | `open_services` |
| ✨ `MemoryServices.with_mem0(store)` | `SRC/api/services.py` | `open_services` |
| ✨ `_improvement_service(resources, settings)` | `SRC/api/services.py` | `_improvement_service` |
| `recover_interrupted()` khi startup | `SRC/api/services.py` | `open_services` |

---

## 2. Contract

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| `Channel` 5 giá trị | `SRC/agent/contracts.py` | `Channel` | 22 |
| `IdentityStatus` 5 giá trị | `SRC/agent/contracts.py` | `IdentityStatus` | 23 |
| ✨ **`InputMode`** | `SRC/agent/contracts.py` | `InputMode` | 27 |
| `BusinessDate` chỉ nhận đúng `YYYY-MM-DD` | `SRC/agent/contracts.py` | `_validate_date` | 30-36 |
| `AgentRequest` + ✨ `input_mode` | `SRC/agent/contracts.py` | `AgentRequest` | 54-70 |
| ✨ **`spoken()`** — hotline mặc định speech | `SRC/agent/contracts.py` | `AgentRequest.spoken` | 67-71 |
| ✨ **`self_identified`** là reason mới | `SRC/agent/contracts.py` | `IdentityResult` | 118 |
| ✨ `resolved` chấp nhận 2 reason | `SRC/agent/contracts.py` | `validate_resolution` | 130 |
| `AgentResponse` 3-trạng-thái validator | `SRC/agent/contracts.py` | `validate_completion` | 170+ |
| `ContractModel`: forbid + strict + no inf/nan | `SRC/agent/contracts.py` | `ContractModel` | — |
| `ToolCall.result` là `NotRequired` | `SRC/agent/contracts.py` | `ToolCall` | — |
| `AudioResponse` 9 field | `SRC/audio/contracts.py` | `AudioResponse` | — |
| `ASRHypothesis` **không** qua HTTP | `SRC/audio/contracts.py` | `ASRHypothesis` docstring | — |

---

## 3. Chat vận hành

| Claim | File | Symbol |
|---|---|---|
| `chat/` chỉ FastAPI dùng | `SRC/chat/service.py` | docstring |
| Public projection 11 field (bỏ `identifiers`) | `SRC/chat/service.py` | `_PUBLIC_CONVERSATION` |
| `handoff_status`/`handoff_id` thêm vào | `SRC/chat/service.py` | `_public` |
| **Gate memory theo identity** | `SRC/chat/service.py` | `get_staff_context` |
| 4 trạng thái memory | `SRC/chat/service.py` | `get_staff_context` |
| `turn_id` = `client_message_id` | `SRC/chat/service.py` | `send_message` |
| ✨ **`input_mode="text"`** đặt cứng + lý do | `SRC/chat/service.py` | `send_message` |
| `runtime_session_unavailable` | `SRC/chat/service.py` | `send_message` |
| `conversations` schema | `SRC/chat/migrations/001_initial.sql` | — |
| `messages` + 2 unique constraint | `001_initial.sql` | — |
| `one_agent_reply` partial unique index | `001_initial.sql` | — |
| `handoffs` + `handoff_turn` unique | `001_initial.sql` | — |
| `one_active_handoff` partial unique | `001_initial.sql` | — |
| `identity_status` + `customer_ref` | `002_conversation_identity.sql` | — |
| SQLite WAL + `synchronous=FULL` | `SRC/chat/store.py` | `ChatStore.__init__` |
| Accept nguyên tử (BEGIN IMMEDIATE + CAS) | `SRC/chat/store.py` | `accept_handoff` |
| `recover_interrupted` | `SRC/chat/store.py` | `recover_interrupted` |
| **`_HandoffNotice` validate ngặt** | `SRC/chat/coordinator.py` | `confirmed_transfer` |
| Notice immutable cho 1 turn | `SRC/chat/coordinator.py` | `_consume_notice` |
| Đồng bộ owner DB ↔ RAM | `SRC/chat/coordinator.py` | `_write_ram` |

---

## 4. Agent core

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| Graph 11 node — **không đổi** | `SRC/agent/harness.py` | `build_graph` | — |
| Action+Result guard bọc mọi node | `SRC/agent/harness.py` | `_guarded_node` | — |
| **`InMemorySaver`** | `SRC/agent/runtime.py` | `AgentRuntime.__init__` | **42** |
| `_trust` dict PII vault | `SRC/agent/runtime.py` | `AgentRuntime.__init__` | 53 |
| `set_owner` ngoài checkpoint branch | `SRC/agent/runtime.py` | `set_owner` | 62 |
| `run(request, *, perceive_only)` | `SRC/agent/runtime.py` | `run` | 93 |
| `continue_session` | `SRC/agent/runtime.py` | `continue_session` | 121 |
| `recursion_limit = 64` | `SRC/agent/runtime.py` | `_run_turn` | 152 |
| `close_session` phải do host gọi | `SRC/agent/runtime.py` | `close_session` | 447 |
| `erase_customer` **không** reachable từ hội thoại | `SRC/agent/runtime.py` | `erase_customer` | 460 |
| `session_state` | `SRC/agent/runtime.py` | `session_state` | 500 |
| `AgentState` đầy đủ | `SRC/agent/state.py` | `AgentState` | — |
| `handoff_*` field khai báo | `SRC/agent/state.py` | — | 239 |
| `rejected_calls` cố ý ngoài trace | `SRC/agent/state.py` | comment | — |

### ✨ 4.1. Handoff producer — thay đổi lớn nhất

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| **`_handoff_notice()` — producer** | `SRC/agent/nodes/tool.py` | `_handoff_notice` | **301-318** |
| `ok` + `ticket_id` → `queued` | `SRC/agent/nodes/tool.py` | `_handoff_notice` | 311-312 |
| `timeout`/`transport` → `unknown` | `SRC/agent/nodes/tool.py` | `_handoff_notice` | 313-314 |
| Refused/invalid → **không công bố gì** | `SRC/agent/nodes/tool.py` | `_handoff_notice` | 315-316 |
| Trả 4 field vào state | `SRC/agent/nodes/tool.py` | `_handoff_notice` | 317-318 |
| **Call site sau `handoff_transfer`** | `SRC/agent/nodes/tool.py` | — | **756** |
| Chặn ticket trùng | `SRC/agent/nodes/tool.py` | `_handoff_already_sent` | 296-298 |
| Brief thiếu field → `handoff_brief_incomplete` | `SRC/agent/nodes/tool.py` | — | 682-684 |
| Tự điền `conversation_summary` ≥20 ký tự | `SRC/agent/nodes/tool.py` | — | 285-292 |
| `handoff_verdict(state)` | `SRC/agent/handoff_rules.py` | `handoff_verdict` | 182 |
| `asks_for_person` regex | `SRC/agent/handoff_rules.py` | `asks_for_person` | 167 |
| `allowed_reasons` | `SRC/agent/handoff_rules.py` | `allowed_reasons` | 177 |

### 4.2. Order ownership

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| **`ORDER_TOOLS`** | `SRC/agent/nodes/tool.py` | `ORDER_TOOLS` | **114** |
| `PRIVATE_TOOLS` | `SRC/agent/nodes/tool.py` | `PRIVATE_TOOLS` | 117 |
| `_identity_record` đòi resolved + 1 match | `SRC/agent/nodes/tool.py` | `_identity_record` | 120 |
| **`_order_owned`** | `SRC/agent/nodes/tool.py` | `_order_owned` | **339** |
| Kiểm owner trước khi gọi tool | `SRC/agent/nodes/tool.py` | — | 482, 500-504 |
| Thông điệp `order_not_owned` cho model | `SRC/agent/nodes/tool.py` | — | 31, 61 |

### ✨ 4.3. Module nghiệp vụ mới

| Module | File | LOC |
|---|---|---|
| Luồng chốt đơn | `SRC/agent/checkout.py` | 803 |
| Working memory | `SRC/agent/working.py` | 911 |
| Kiểm chứng claim | `SRC/agent/verifier.py` | 379 |
| Quyết định chuyển người | `SRC/agent/handoff_rules.py` | 357 |
| Persona | `SRC/agent/persona.py` | 223 |
| Phân loại lượt | `SRC/agent/turn_kind.py` | 217 |
| Tư vấn sản phẩm | `SRC/agent/advisor.py` | 136 |
| Nối tên → SKU | `SRC/agent/catalog_resolver.py` · `catalog_adapter.py` | 127 · 125 |
| Hiệu lực promo | `SRC/agent/promotions.py` (`with_validity`) | — |
| Chặn hỏi lại | `SRC/agent/ask_guard.py` | — |
| Nhận diện tự xưng tên | `SRC/identity/self_identification.py` | — |

---

## 5. Guardrails

| Claim | File | Symbol |
|---|---|---|
| `PIIVault` · `safe_source_id` | `SRC/guardrails/pii.py` | `PIIVault`, `safe_source_id` |
| `prepare_request` + fingerprint | `SRC/guardrails/input.py` | `prepare_request` |
| `admit_turn` 3 kết quả | `SRC/guardrails/input.py` | `admit_turn` |
| **`check_order_quote`** | `SRC/guardrails/action.py` | `check_order_quote` |
| `execution_allowed` · `remaining_time` | `SRC/guardrails/action.py` | — |
| `check_result` mọi node update | `SRC/guardrails/result.py` | `check_result` |
| `mask_crm` | `SRC/guardrails/result.py` | `mask_crm` |
| `render_chat_payload` redact cho HTTP | `SRC/guardrails/output.py` | `render_chat_payload` |
| **`grounded_output`** | `SRC/guardrails/output.py` | `grounded_output` |
| `render_output` · `owner_decision` | `SRC/guardrails/output.py` | — |

---

## 6. Memory

| Claim | File |
|---|---|
| Migration là định nghĩa duy nhất của schema | `SRC/memory/migrations/001_initial.sql` |
| Mọi bảng STRICT + lý do | `001_initial.sql` |
| `profile_fact` 4 mốc thời gian | `001_initial.sql` |
| **`ux_profile_current`** 1 row/khoá | `001_initial.sql` |
| `episode.customer_ref` nullable + lý do | `001_initial.sql` |
| **`quote_history.delivery_evidence_json` NOT NULL** | `001_initial.sql` |
| `commerce_reference.result_state` có `unknown` | `001_initial.sql` |
| `admission_audit` **không** lưu value | `001_initial.sql` |
| `mem0_queue` + lease | `004_mem0_semantic.sql` |
| `MemoryServices` · `recall_patch` · `remember_turn` | `SRC/agent/memory.py` |
| `RecallEngine` · `handoff_brief` | `SRC/memory/recall.py` |
| ✨ `memory/gate.py` **đã bị xoá** | — |
| ✨ `memory/identity.py` · `polarity.py` thêm vào | `SRC/memory/` |

---

## 7. ✨ Improvement / C.5

| Claim | File | Symbol | Dòng |
|---|---|---|---|
| `ImprovementStore` 21 method | `SRC/improvement/store.py` | `ImprovementStore` | 26 |
| `ingest_feedback` (dedupe) | `SRC/improvement/store.py` | `ingest_feedback` | 56 |
| `create_proposal` | `SRC/improvement/store.py` | `create_proposal` | 76 |
| `review` (approve/reject) | `SRC/improvement/store.py` | `review` | 126 |
| `create_release` | `SRC/improvement/store.py` | `create_release` | 161 |
| `active_release_id` · `activate` | `SRC/improvement/store.py` | — | 185, 189 |
| `supersede_legacy` | `SRC/improvement/store.py` | `supersede_legacy` | 108 |
| `feedback_events` + `dedupe_key UNIQUE` | `SRC/improvement/migrations/001_initial.sql` | — |
| `proposals` CHECK `mechanism='exemplar_bank'` | `001_initial.sql` | — |
| `exemplars` `content_hash` UNIQUE | `001_initial.sql` | — |
| **4 TRIGGER bất biến cho release** | `001_initial.sql` | `releases_no_update`, `releases_no_delete`, `release_exemplars_no_*` |
| `active_release` singleton | `001_initial.sql` | — |
| CLI | `SRC/improvement/cli.py` | — | 126 LOC |
| Sinh ứng viên | `SRC/improvement/candidates.py` | — | 472 LOC |
| Rút exemplar bằng LLM | `SRC/improvement/extraction.py` | — | 222 LOC |

---

## 8. MCP & tools

| Claim | File | Ghi chú |
|---|---|---|
| 3 server, 19 tool, mapping + visibility | `configs/mcp.json` | — |
| **memory server không authenticate caller (CD-01B)** | `configs/mcp.json` | `memory.notes` |
| BTC module nạp theo path, 1 lần/process | `SRC/mcp_servers/commerce_server.py` | `load_btc` |
| 10 tool commerce | `SRC/mcp_servers/commerce_server.py` | — |
| **`owner` không xuất hiện trong server** | `SRC/mcp_servers/commerce_server.py` | `grep -c "owner"` = **0** |
| `TrustedContext` | `SRC/tools/mcp_client.py` | `TrustedContext` |

---

## 9. UI hiện tại (tham chiếu để port)

| Claim | File | Ghi chú |
|---|---|---|
| 4 `st.Page` — **không đổi** | `apps/streamlit_app.py` | — |
| `UI_API_BASE_URL` default **8001** | `apps/streamlit_app.py` | ⚠️ [R-06](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-06) |
| **37 mã lỗi → thông điệp** | `apps/contact_center/client.py` | `_SAFE_MESSAGES` |
| ✨ 6 mã lỗi C.5 | `apps/contact_center/client.py` | `_SAFE_MESSAGES` |
| Phân loại retryable | `apps/contact_center/client.py` | `_request` |
| **Validate cross-field response** | `apps/contact_center/client.py` | `_send`, `messages` |
| ✨ 5 method C.5 | `apps/contact_center/client.py` | `c5_demo_status` 216 · `run_c5_demo` 223 · `improvement_proposals` 231 · `improvement_proposal` 238 · `review_proposal` 244 |
| **`receipt_final` 6 nhánh** — **không đổi** | `apps/contact_center/state.py` | `receipt_final` |
| `merge_messages` · `refresh_messages` | `apps/contact_center/state.py` | — |
| `status_label` / `status_badge` — **không đổi** | `apps/contact_center/components.py` | — |
| `BRIEF_LABELS` + `REASONS` | `apps/contact_center/components.py` | — |
| 5 filter · cache khi lỗi · 3 tab ngữ cảnh | `apps/contact_center/telesale.py` | — |
| Form tạo phiên · validate UUID · 4 banner | `apps/contact_center/customer.py` | — |
| ✨ 13 mã lỗi audio (thêm 3 diarization) | `apps/contact_center/audio.py` | `AUDIO_ERRORS` |
| ✨ 5 tab resultpanel | `apps/contact_center/audio.py` | `_result_panel` |
| ✨ **5 tab** (thêm "Proposal") | `apps/contact_center/presenter.py` | `render` 298-300 |
| ✨ `_c5` + `_c5_proposals` | `apps/contact_center/presenter.py` | 113, 160 |
| **`estimate_impact`** · **`report_rows`** | `apps/contact_center/insights.py` | — |
| **Design token** — **không đổi** | `apps/contact_center/theme.py` | `:root` 7-12 |

---

## 10. Evaluation & docs

| Claim | File | Ghi chú |
|---|---|---|
| ✨ `--config` (1 arm) vs `--configs` (2 arm) | `run_eval.py` | 254, 259 |
| ✨ `--workers` · `--no-warmup` | `run_eval.py` | 249, 261 |
| ✨ `run_simulator.py` nhiều seed | `run_simulator.py` | docstring |
| Report có **cả baseline** | `evals/runs/report.json` | `system` + `baseline` + `comparison` |
| ✨ `scripts/setup.py` một lệnh | `scripts/setup.py` | — |
| ⚠️ `check_test_leak.py` **đang lỗi** | `scripts/dev/check_test_leak.py` | dòng 56 `AttributeError` |
| **Hạn chế đã biết** (checkpoint RAM, mock process-local, identity không phải auth, C.5 chưa cải thiện TSR, voice chưa làm) | `docs/ARCHITECTURE.md §11` | — |
| Khi nào chuyển người + bàn giao gì | `docs/ARCHITECTURE.md §7.4` | — |
| Mở rộng & chi phí — **2 ô "(điền sau)"** | `docs/ARCHITECTURE.md §10` | — |
| ⚠️ **Bảng số liệu toàn ô `…`** | `docs/EVALUATION_REPORT.md` | → [R-08](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-08) |
| Bảng env + model + extras | `docs/SETUP.md` | — |
| C.5 vận hành | `docs/C5_IMPROVEMENT.md` · `ISSUE_23_HANDOFF.md` | **chưa đọc** |

---

## 11. Truy vết ngược: yêu cầu website → bằng chứng

| Yêu cầu | Backed by | Evidence chính |
|---|---|---|
| M-01 tạo phiên | `POST /conversations` | `api/chat.py:115` |
| M-01 gửi tin + 5 receipt | `POST /conversations/{id}/messages` | `api/chat.py:133-140`, `chat/service.py` |
| M-01 idempotency | `UNIQUE(conversation_id, client_message_id)` | `chat/migrations/001` |
| M-01 realtime | SSE | `api/chat.py:172-206` |
| M-01 banner theo owner | `owner_type` | `chat/migrations/001`, `customer.py` |
| M-02 inbox + filter + phân trang | `GET /conversations` | `api/chat.py:102`, `migrations/002` |
| M-02 tab Bàn giao | `staff_context.handoff.brief_snapshot` | `chat/service.py` |
| M-02 tab Hồ sơ / Lịch sử | `…memory.data.*` | `agent/memory.py::recall_patch` |
| **M-02 hàng chờ có case thật** ✨ | `_handoff_notice` → coordinator | `agent/nodes/tool.py:301-318,756` |
| M-02 quyết định chuyển người ✨ | `handoff_verdict` | `agent/handoff_rules.py:182` |
| M-02 nhận phiên nguyên tử | `POST /staff/handoffs/{id}/accept` | `api/chat.py:167`, `chat/store.py` |
| M-02 dừng AI khi staff | `owner_type='staff'` + `execution_allowed` | `guardrails/action.py`, `api/message.py` |
| M-02 **Call Brief riêng** | ⚠️ **không có HTTP** | `agent/brief.py` (chỉ Python) |
| M-02 phân biệt `self_identified` | ⚠️ **API không phơi `reason`** | `agent/contracts.py:118,130` |
| M-03 upload audio + 5 tab | `POST /perception/audio` | `api/audio.py:15`, `audio/contracts.py` |
| M-03 13 lỗi | `RecognitionError` map | `api/audio.py:47-57` |
| M-04 4 thẻ vận hành | `GET /conversations?limit=100` | `presenter.py` |
| M-04 bảng report + Δ | `report_rows()` client-side | `insights.py` |
| M-04 mô hình năng lực | `estimate_impact()` client-side | `insights.py` |
| **M-05 duyệt proposal** ✨ | 4 route `/improvement/*` | `api/improvement.py:52-109` |
| M-05 release bất biến | 4 TRIGGER | `improvement/migrations/001` |
| M-05 cảnh báo chưa cải thiện TSR | `docs/ARCHITECTURE.md §11` | — |
| Xử lý mất checkpoint | `runtime_session_unavailable` | `chat/service.py` |
| Hiển thị PII an toàn | `render_chat_payload` | `guardrails/output.py` |
| Không bịa trạng thái | `_HandoffNotice` validate | `chat/coordinator.py` |
