# 04 · Data Models & Workflows

← [03_FEATURE_CATALOG.md](03_FEATURE_CATALOG.md) · Tiếp: [05_API_INTEGRATION_SPEC.md](05_API_INTEGRATION_SPEC.md)

> Mọi ví dụ JSON là **(minh họa)** với giá trị giả. Không có mẫu dữ liệu khách hàng thật nào
> được sao vào đây.

---

## 1. Tổng quan các store — ✨ nay là 3 DB

```mermaid
graph LR
    subgraph durable["Bền qua restart"]
        C[("chat.sqlite3<br/>5 bảng · 2 migration")]
        M[("memory.sqlite3<br/>14 bảng · 6 migration · STRICT")]
        I[("improvement.sqlite3<br/>8 bảng · 1 migration<br/>TRIGGER bất biến")]
        R[("outputs/rag/index.json")]
    end
    subgraph volatile["MẤT khi restart"]
        CK["LangGraph checkpoint<br/>InMemorySaver"]
        V["PII vault<br/>SessionTrust"]
        O["Commerce state<br/>_ORDERS / tickets / callbacks"]
    end
    subgraph readonly["Chỉ đọc"]
        B[("dataset/btc/catalog/<br/>products · promotions<br/>inventory_timeline · crm_seed")]
        P[("dataset/btc/policy/<br/>13 file markdown")]
    end
    C -.->|conversations.id = session_id| CK
    M -.->|outbox| X["Mem0 optional"]
    I -.->|release ghim lúc khởi động| CK
    B --> O
    P --> R
```

| Store | File | Cấu hình bởi | Bật mặc định? |
|---|---|---|---|
| Chat vận hành | `data/chat.sqlite3` | `API_CHAT_DB` | **Không** → route chat trả 503 |
| Memory dài hạn | `data/memory.sqlite3` | `API_MEMORY_DB` | **Không** → baseline không-memory |
| **C.5 Improvement** ✨ | tuỳ chọn | `API_IMPROVEMENT_DB` / `C5_DB_PATH` | **Không** → route `/improvement/*` trả 503 |
| RAG index | `outputs/rag/index.json` | — | Không → phải chạy `scripts/setup.py` |

**Ba file phải khác nhau.** `Settings.separate_databases()` so từng cặp bằng `resolve()` và
`samefile()`; trùng → `ValueError` → process exit 2.

> Trên máy này, thư mục `data/` **chưa tồn tại** và `models/` **rỗng** — môi trường chưa setup.

---

## 2. Chat schema (`chat/migrations/`) — không đổi

### 2.1. `conversations`

| Cột | Ràng buộc / ghi chú |
|---|---|
| `id` TEXT PK | **UUID. CHÍNH LÀ `session_id` của agent.** Không có ID phiên thứ hai |
| `channel` | `hotline` \| `chat_fanpage` \| `zalo_oa` \| `web_chat` \| `other` |
| `call_date` | ISO `YYYY-MM-DD`, **ngày nghiệp vụ**, không phải ngày máy |
| `identifiers` | JSON; **chứa identifier thô** → **không** ra HTTP, không lên URL |
| `status` | CHECK `active` \| `closed` |
| `owner_type` | CHECK `agent` \| `queue` \| `staff` |
| `assigned_staff_id` | nullable |
| `version` | optimistic concurrency |
| `created_at`, `updated_at` | ISO datetime |
| `identity_status` | migration 002, CHECK 5 giá trị, default `unresolved` |
| `customer_ref` | migration 002, nullable |

Index `conversations_created_cursor (created_at DESC, id DESC)` → phân trang `before_id`.

**Public projection ra HTTP** = 11 cột trên **trừ `identifiers`**, cộng `handoff_status` và
`handoff_id` (+ `last_message` khi list).

```json
// (minh họa) GET /conversations/{id}
{
  "id": "0f9d3c21-0000-4000-8000-000000000001",
  "channel": "web_chat", "call_date": "2026-11-19",
  "status": "active", "owner_type": "queue", "assigned_staff_id": null,
  "version": 7, "created_at": "2026-11-19T09:12:04+00:00",
  "updated_at": "2026-11-19T09:21:33+00:00",
  "identity_status": "resolved", "customer_ref": "C0XX",
  "handoff_status": "queued", "handoff_id": "hd-0001"
}
```

### 2.2. `messages`

| Cột | Ràng buộc |
|---|---|
| `id` TEXT PK | UUID — **khoá lưu trữ, KHÔNG phải session ID** |
| `sequence` | `UNIQUE(conversation_id, sequence)` → phân trang `after_sequence` |
| `sender_type` | `customer` \| `agent` \| `staff` |
| `content` | 1–16.000 ký tự |
| `client_message_id` | **`UNIQUE(conversation_id, client_message_id)`** → idempotency. Cũng là `turn_id` của agent |
| `in_reply_to` | **`UNIQUE INDEX one_agent_reply … WHERE sender_type='agent'`** → đúng 1 reply AI / 1 tin khách |
| `receipt`, `processing_status`, `owner_version` | metadata receipt |

### 2.3. `handoffs`

| Cột | Ghi chú |
|---|---|
| `turn_id`, `call_id` | **`UNIQUE (conversation_id, turn_id, call_id)`** |
| `provider`, `external_ticket_id`, `provider_status` | kết quả ticket ngoài |
| `brief_snapshot` | **TEXT NOT NULL (JSON)** — brief tại thời điểm công bố, **immutable** |
| `status`, `assigned_staff_id`, `error_code`, `cursor` | vòng đời nội bộ |

**`UNIQUE INDEX one_active_handoff (conversation_id) WHERE status IN ('submitting','queued','unknown','accepted')`**
→ một phiên chỉ có **một** case hoạt động.

### 2.4. `events`

`events(id INTEGER PK AUTOINCREMENT, conversation_id, type, data TEXT, created_at)`.
`id` chính là SSE `Last-Event-ID`.

---

## 3. Memory schema — không đổi

Triết lý ghi trong `001_initial.sql`: *migration là định nghĩa duy nhất của schema*.
Mọi bảng **STRICT** → cột `INTEGER` từ chối chuỗi `"22"`, vì *một giá đã báo lưu dạng text sẽ
bị chấm là claim sai*.

| Bảng | Invariant đáng chú ý |
|---|---|
| `evidence_ref` | `quote` chỉ lưu khi qua bộ lọc PII |
| **`profile_fact`** | 4 mốc thời gian riêng; `recorded_at` **chỉ audit**, mọi câu hỏi hiệu lực so với `call_date`. `UNIQUE ux_profile_write_key` = idempotency nội dung. **`UNIQUE ux_profile_current (customer_ref, canonical_key) WHERE lifecycle_status IN ('active','stale')`**. `superseded_by_fact_id` DEFERRABLE |
| `journey` | CHECK status ∈ `consulting`/`waiting_decision`/`callback_scheduled`/`ordering`/`ordered`/`declined`/`stale` |
| `episode` | `customer_ref` **nullable** khi identity chưa resolve. CHECK `outcome ∈ hen_goi_lai`/`chot_don`/`tu_choi`/`chuyen_may`/`khac`. `summary_text` **20–800** ký tự |
| `episode_event` | `UNIQUE dedup_key`, `UNIQUE (episode_id, seq)`. CHECK `tool_confirmed ⇒ committed` — *"a timeout proves nothing"* |
| **`quote_history`** | `delivery_evidence_json` **NOT NULL** — *"calling the pricing tool is not quoting"* |
| `commerce_reference` | `result_state ∈ committed`/**`unknown`**/`failed` — timeout **không** gộp thành thành công/thất bại |
| `operation_ledger` | `op ∈ create/promote/supersede/delete`; `btc_call_ref` + `btc_turn_ordinal` lưu **tách** |
| `admission_audit` | **Không** chứa value — *"a candidate refused for containing forbidden data must not be stored in order to say so"*. ⚠️ Có **1 test FAIL** cho bảng này → [R-07](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-07) |
| `deletion_marker` | Ghi **cái đã chứng minh được**, không phải cái mong muốn |
| `mem0_queue` / `mem0_memory_link` | Mem0 là **recall aid**, không phải business record; dedupe enforce ở DB |

**Enum website sẽ hiển thị:**

| Enum | Giá trị | Nhãn tiếng Việt đang dùng |
|---|---|---|
| `confirmation_status` | `stated`/`confirmed`/`disputed` | "Thông tin đã ghi nhận" / "Đã xác nhận" / — |
| `ProfileView.status` | `usable`/`stale`/`disputed` | "Còn hiệu lực" / "Cần xác nhận lại" / "Khách đã phủ nhận" |
| `episode.outcome` | 5 giá trị | "Hẹn lại"/"Chốt đơn"/"Từ chối"/"Chuyển máy"/"Khác" |

---

## 4. ✨ Improvement schema (`improvement/migrations/001_initial.sql`)

8 bảng + 4 trigger. Đây là bảng dữ liệu thứ ba mà website có thể đọc.

| Bảng | Vai trò | Ràng buộc đáng chú ý |
|---|---|---|
| `feedback_events` | Tín hiệu từ một run | `source_type ∈ call_outcome`/`auto_eval`; **`dedupe_key UNIQUE`**; có `evidence_ref` + `evidence_hash` |
| `proposals` | Đề xuất chờ duyệt | `mechanism` CHECK **chỉ** `'exemplar_bank'`; `status ∈ pending/approved/rejected/superseded`; `content_hash` |
| `proposal_feedback` | n–n proposal ↔ feedback | PK kép |
| `review_decisions` | Quyết định của người duyệt | `decision ∈ approve/reject`, có `reviewer_id` + `reason` + `reviewed_at` |
| `exemplars` | Ví dụ đã duyệt | `proposal_id` **UNIQUE**, `content_hash` **UNIQUE** → không trùng ví dụ |
| **`releases`** | Gói exemplar | `version` UNIQUE, `manifest_hash` UNIQUE, `parent_release_id` → chuỗi phiên bản |
| `release_exemplars` | n–n release ↔ exemplar | |
| `activation_log` | Lịch sử bật/tắt | `from_release_id` → `to_release_id`, có `actor_id` + `reason` |
| `active_release` | Release đang ghim | **singleton** `CHECK(singleton=1)` |

**4 TRIGGER bất biến** — đây là điểm thiết kế đáng chú ý nhất:

```sql
CREATE TRIGGER releases_no_update BEFORE UPDATE ON releases
  BEGIN SELECT RAISE(ABORT, 'release manifests are immutable'); END;
CREATE TRIGGER releases_no_delete BEFORE DELETE ON releases …
CREATE TRIGGER release_exemplars_no_update BEFORE UPDATE ON release_exemplars …
CREATE TRIGGER release_exemplars_no_delete BEFORE DELETE ON release_exemplars …
```

→ Một release đã tạo **không thể sửa hay xoá**. Rollback là **activate release khác**, không
phải sửa release cũ. Website phải phản ánh đúng mô hình này: **không** có nút "sửa release".

```json
// (minh họa) GET /improvement/proposals?status=pending
{"proposals": [
  {"id": "prop-0001", "mechanism": "exemplar_bank", "status": "pending",
   "intent": "order_confirm", "situation": "khách xác nhận đặt hàng sau khi nghe giá",
   "rationale": "Cuộc gọi chốt đơn thành công, đạt bộ chấm; cách xác nhận ngắn gọn hơn mẫu hiện có.",
   "created_at": "2026-11-19T10:02:11+00:00"}
]}
```

```json
// (minh họa) GET /improvement/status
{"proposal_store_configured": true, "demo_enabled": false,
 "default_reviewer": "<tên user của SERVER, không phải người dùng web>",
 "scene_id": "C5OK-007",
 "scene_turns": ["…", "…"],
 "source_material": ["dataset/btc/catalog/products.json", "…"]}
```

> ⚠️ `default_reviewer` = `getpass.getuser()` **trên máy chạy backend**. Website **phải** coi
> đây là gợi ý điền sẵn, **không** phải danh tính đã xác thực, và phải cho sửa.

---

## 5. Contract Pydantic

### 5.1. `ContractModel` — nền của mọi contract

```python
model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
```

→ **từ chối coercion** (`"3"` không thành `3`), **từ chối field lạ**, **từ chối `inf`/`nan`**.

### 5.2. Type dùng chung

| Type | Định nghĩa |
|---|---|
| `NonBlankString` | `str` min_length=1 + pattern `\S` |
| `Channel` | `Literal["hotline","chat_fanpage","zalo_oa","web_chat","other"]` |
| **`InputMode`** ✨ | `Literal["text","speech"]` |
| `IdentityStatus` | `Literal["unresolved","not_found","ambiguous","resolved","error"]` |
| `BusinessDate` | validator `date.fromisoformat(v).isoformat() == v` → **chỉ** `YYYY-MM-DD`, không nhận `2026-1-5` |
| `Identifiers` | TypedDict total=False ⊆ {`phone`,`zalo_id`,`fb_id`}, `extra="forbid"`. *"**not authentication credentials**"* |
| `OpaqueId` / `Text` / `StaffId` (chat) | ≤128 + `safe_source_id` / 1–16.000 + `\S` / `^\S+$` |

### 5.3. ✨ `AgentRequest.spoken()`

```python
def spoken(self) -> bool:
    if self.input_mode is not None:
        return self.input_mode == "speech"
    return self.channel == "hotline"
```

`None` giữ mặc định theo kênh — *"The BTC scenarios rely on that default for their hotline calls."*
ChatService **luôn** gửi `"text"` vì tin được gõ, kể cả khi mô phỏng hotline.

### 5.4. `AgentResponse` — validator website phải hiểu (không đổi)

```
completed    ⇒ reply ≠ None  ∧ error = None ∧ stop_reason ∉ {staff_owned, error}
failed       ⇒ reply = None  ∧ error ≠ None ∧ stop_reason = "error"
staff_owned  ⇒ reply = None  ∧ error = None ∧ stop_reason = "staff_owned"
```

`stop_reason ∈ {final, need_input, tool_error, loop_limit, deadline, staff_owned, error}`.
`Error.source ∈ {adapter, perception, identity, llm, guard, mcp, harness}`.
`ToolCall.result` là **`NotRequired`** — *"absence of result differs from JSON null"*.

### 5.5. ✨ `IdentityResult` — thêm reason `self_identified`

```
reasons = {
  "unresolved": {"no_identifier"},
  "not_found":  {"not_found", "conflicting_identifiers"},
  "ambiguous":  {"multiple_candidates"},
  "resolved":   {"resolved", "self_identified"},   ← MỚI
  "error":      {"lookup_failed"},
}
```

`self_identified` = một trong nhiều ứng viên dùng chung identifier, được chọn vì **khách tự
giới thiệu tên**. Comment trong code: *"**Weaker than an identifier match.**"*

> ⚠️ API **không** phơi `reason` ra HTTP — `conversation.identity_status` chỉ có `"resolved"`.
> Website **không phân biệt được** hai loại resolve này. → [R-07](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-07)

### 5.6. `AudioResponse`

```json
// (minh họa) POST /perception/audio → 200
{
  "recording_id": "audio-0000demo", "status": "completed",
  "text": "cho em hỏi máy lọc cho phòng hai mươi lăm mét vuông",
  "normalized_text": "cho em hỏi máy lọc cho phòng 25 m2",
  "perception": {
    "intent": "tu_van_san_pham",
    "entities": [{"name":"room_area_m2","value":25,
                  "source_turn_id":"audio-0000demo-t1",
                  "source_text":"phòng hai mươi lăm mét vuông","polarity":"assert"}],
    "uncertainties": ["ngân sách chưa được nêu"]
  },
  "segments": [{"start":0.0,"end":4.2,"speaker_id":"spk_0","role":"unknown"}],
  "turns": [{"turn_id":"audio-0000demo-t1","start":0.0,"end":4.2,
             "speaker_id":"spk_0","role":"unknown",
             "text":"…","normalized_text":"…",
             "perception":{"intent":"tu_van_san_pham","entities":[],"uncertainties":[]}}],
  "asr": {"model":"small","language":"vi","duration_seconds":4.2,"sample_rate":16000},
  "timing": {"decode_seconds":0.31,"asr_seconds":5.02,"diarization_seconds":1.8,
             "alignment_seconds":0.09,"preparation_extraction_seconds":2.4,
             "total_seconds":9.62}
}
```

---

<a id="5-hai-loại-brief-đừng-nhầm"></a>

## 6. Hai loại brief — đừng nhầm

| | **Call Brief** | **Handoff Brief** |
|---|---|---|
| Mục đích | Giúp **AI** tiếp nối ở đầu phiên | Giúp **nhân viên** tiếp nhận khi bàn giao |
| Sinh bởi | node `brief` sau `retrieval` | tool `handoff_transfer` → `_handoff_notice()` → coordinator |
| Đi vào | prompt của model (token budget + shed plan) | cột `handoffs.brief_snapshot` (JSON, immutable) |
| Ra HTTP? | **KHÔNG** (`[PART]`, cần adapter) | **CÓ** — `staff_context.handoff.brief_snapshot` |
| Schema | `dataset/btc/schemas/call_brief.schema.json` | `dataset/btc/schemas/handoff_brief.schema.json` |

**Handoff Brief — 9 field bắt buộc**: `customer_phone`, `customer_name`, `escalation_reason`,
`conversation_summary`, `product_advised`, `price_quoted_vnd`, `open_questions`, `next_action`,
`generated_at`.

Host **ghi đè** `customer_phone` + `customer_name` từ record CRM đã resolve; model tự đưa 2
field đó vào → `trusted_argument_requires_context`. Thiếu field bắt buộc → tool **từ chối** với
`handoff_brief_incomplete`.

✨ Khi field tuỳ chọn trống, code **tự điền** từ lý do + lời khách
(`conversation_summary` ≥20 ký tự, cắt ở 800; `open_questions`; `next_action` mặc định
*"Liên hệ khách và xử lý yêu cầu nêu trong tóm tắt."*).

Nhãn hiển thị (`components.py`) — website nên tái dùng:

| Key | Nhãn |
|---|---|
| `escalation_reason` | "Lý do chuyển nhân viên" (`khach_yeu_cau_gap_nguoi` → "Khách muốn trao đổi với nhân viên"; `vuot_pham_vi` → "Cần nhân viên xử lý ngoài phạm vi AI") |
| `conversation_summary` | "AI đã trao đổi" |
| `product_advised` | "Sản phẩm đã tư vấn" |
| `price_quoted_vnd` | **"Giá đã báo · lịch sử"** |
| `open_questions` | "Việc cần làm rõ" |
| `next_action` | "Bước tiếp theo" |
| `facts_confirmed` | "Thông tin đã ghi nhận" |

---

## 7. Vòng đời dữ liệu

### 7.1. Một phiên chat — ✨ nhánh `queue` nay đạt tới được

```mermaid
stateDiagram-v2
    [*] --> active_agent: POST /conversations
    state active_agent {
        [*] --> ai_consulting
        ai_consulting --> ai_consulting: tin khách ↔ reply AI
    }
    active_agent --> queue: handoff_transfer thành công<br/>→ _handoff_notice → queued | unknown
    queue --> staff: POST /staff/handoffs/{id}/accept<br/>BEGIN IMMEDIATE + CAS
    active_agent --> closed: POST /close
    queue --> closed: POST /close
    staff --> closed: POST /close
    closed --> [*]

    note right of queue
        owner_type='queue'
        AI dừng trả lời
        khách VẪN nhắn được
        unknown = ticket chưa chắc chắn
    end note
    note right of staff
        owner_type='staff'
        chỉ assigned_staff_id gửi được
        /agent/message → 409
    end note
    note right of closed
        lịch sử giữ nguyên
        KHÔNG tự bật lại AI
        episode được chốt nếu có state
    end note
```

### 7.2. Ghi memory

```mermaid
graph LR
    T["Lượt kết thúc<br/>reply đã validate"] --> RM["_remember()<br/>NGOÀI ngân sách"]
    RM --> CAND["candidates_for_turn()<br/>+ quote_candidates()"]
    CAND --> ADM["admission.py + polarity.py"]
    ADM -->|reject/defer| AUD[("admission_audit<br/>KHÔNG lưu value")]
    ADM -->|admit| WE["WriteEngine"]
    WE --> PF[("profile_fact")]
    WE --> EV[("episode_event")]
    WE --> QH[("quote_history<br/>cần delivery_evidence")]
    WE --> LG[("operation_ledger")]
    WE --> Q[("mem0_queue")]
    Q -->|BatchWorker lease| MEM0["Mem0 extraction (LLM)"]
    CLOSE["close_session()<br/>host gọi, KHÔNG suy từ lượt cuối"] --> EP[("episode closed<br/>+ summary + outcome")]
```

Hai điểm quan trọng:

1. **`close_session()` phải do host gọi.** Docstring: *một cuộc hotline kết thúc khi đường dây
   rớt, một chat sau ba mươi phút im lặng; **không tín hiệu nào trong hai cái đó tới được API
   này**.* → Chỉ `POST /conversations/{id}/close` kích hoạt.
2. **Memory write không raise.** Lỗi tự ghi lại, lần đóng phiên sau retry.

### 7.3. ✨ Vòng đời một proposal C.5

```mermaid
stateDiagram-v2
    [*] --> pending: cli proposal generate<br/>(LLM rút ví dụ, che PII)
    pending --> approved: POST /proposals/{id}/review<br/>decision=approve
    pending --> rejected: decision=reject
    approved --> superseded: supersede_legacy()
    rejected --> [*]
    superseded --> [*]
    approved --> in_release: create_release(version, ids, approved_by)
    in_release --> active: activate(release_id, actor, reason)
    active --> rolled_back: activate(release khác)

    note right of pending
        review lại khi không còn pending
        → 409 proposal_review_conflict
    end note
    note right of in_release
        releases + release_exemplars
        BẤT BIẾN (4 trigger)
        rollback = activate release khác
    end note
    note right of active
        agent đọc exemplar
        LÚC KHỞI ĐỘNG
        → duyệt xong phải restart
    end note
```

### 7.4. Dữ liệu BTC (chỉ đọc)

| Path | Nội dung | Ai đọc |
|---|---|---|
| `dataset/btc/catalog/products.json` + `.csv` | Sản phẩm + variant | `mock_tools.py` qua `catalog_search` |
| `dataset/btc/catalog/promotions.json` | KM có ngày hiệu lực, điều kiện, exclusive | `pricing_*` |
| `dataset/btc/catalog/inventory_timeline.json` | Tồn kho theo mốc | `inventory_check` |
| `dataset/btc/catalog/crm_seed.json` | Khách + đơn + session lịch sử | `crm_get_customer` |
| `dataset/btc/policy/` (13 md) | Chính sách, có bản **hết hiệu lực** và bản **NỘI BỘ** | `ingest_policy.py` → RAG |
| `dataset/btc/schemas/` (5 file) | `call_brief`, `handoff_brief`, `conversations`, `tools`, `trace_log` | validator |
| `dataset/btc/test_set/public_sample/` | 7 scenario | `run_eval.py` |
| `dataset/generated/test_set/public` / `private` | **51 / 12** scenario của team | eval chính / holdout |
| `dataset/btc/scenarios_extended/` | 7 scenario mở rộng (đổi ý, đổi trả) | báo cáo riêng |
| `dataset/btc/simulator/` | `personas.json` + spec | ✨ `run_simulator.py` |
| `dataset/generated/dev_scenarios/c5_order_confirm_single/` | ✨ Scene `C5OK-007` cho C.5 demo | `POST /improvement/c5-demo` |

### 7.5. Retention & xoá

| Dữ liệu | Retention hiện tại |
|---|---|
| `messages`, `conversations`, `handoffs`, `events` | **Vô thời hạn.** Không TTL, không job dọn |
| `profile_fact` | enum `retention_policy` có, **cơ chế thi hành chưa xác minh** `[?]` |
| `episode`/`episode_event` | Vô thời hạn |
| **`releases`, `exemplars`** ✨ | **Vĩnh viễn — trigger chặn xoá** |
| `runs/c5/ui-demo/<run_id>/` ✨ | Mỗi lần chạy demo tạo một thư mục mới, **không có cơ chế dọn** |
| Checkpoint + vault | Mất khi restart |

→ **Website không được hứa gì về retention hay xoá dữ liệu** vượt những điều trên.

---

## 8. Quy ước PII website phải tuân thủ

| Quy tắc | Cơ chế | Hệ quả |
|---|---|---|
| PII không vào model context | `PIIVault` → `[[PHONE_1]]`, `[[ZALO_2]]` | — |
| PII khôi phục cho khách | `render_output(vault, reply)` | Reply khách nhận **có** số thật |
| PII redact cho HTTP | `render_chat_payload()` trên **mọi** response chat + SSE | Website nhận bản đã redact |
| `identifiers` không ra HTTP | public projection bỏ cột đó | Website **không** đọc lại được phone đã gửi |
| ID phải "opaque" | `safe_source_id()` trên mọi ID, gồm ✨ `proposal_id` | **Không** dùng SĐT/email làm ID |
| Audio có thể chứa PII | Nghe lại là **opt-in**; tên file gốc **không** gửi (gửi `"uploaded-audio"`) | Giữ cả hai |
| ✨ Exemplar C.5 | LLM rút ví dụ **đã che PII** trước khi lưu | Website vẫn phải render như text, không HTML |

> ⚠️ Hai test PII đang **FAIL/ERROR**: 3 identifier CRM thô còn trong `tests/test_generate_dataset.py`,
> và `check_test_leak.py` (công cụ chống rò bộ test) đang lỗi `AttributeError`.
> → [R-05](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-05)
