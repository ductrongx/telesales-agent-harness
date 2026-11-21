# 05 · API & Integration Contracts

← [04_DATA_AND_WORKFLOWS.md](04_DATA_AND_WORKFLOWS.md) · Tiếp: [06_WEB_PRODUCT_REQUIREMENTS.md](06_WEB_PRODUCT_REQUIREMENTS.md)

> **Luật:** mỗi interface mang đúng một nhãn — **EXISTING** (kiểm chứng trong source, có
> file:line) · **PROPOSED** (chưa tồn tại) · **UNVERIFIED** (cần điều tra).
>
> Mọi ví dụ là **(minh họa)** — giá trị giả, không phải log của một lần chạy.

---

## 0. Nguồn chân lý tuyệt đối

FastAPI tự sinh **`GET /openapi.json`** và **`GET /docs`** từ chính các model Pydantic.

> **Agent 2 BẮT BUỘC** sinh typed client từ `/openapi.json` của backend đang chạy, thay vì gõ
> tay type từ tài liệu này. Tài liệu này để *hiểu ngữ nghĩa và cạm bẫy*; OpenAPI để *đúng kiểu*.

```bash
./.venv/Scripts/python.exe -m ecommerce_callcenter_agent.main   # cần API_CHAT_DB + API_MEMORY_DB
curl -s http://127.0.0.1:8000/openapi.json -o web/openapi.json
npx openapi-typescript web/openapi.json -o web/src/api/schema.d.ts
```

### Hành vi toàn cục

| Hành vi | Chi tiết | Evidence |
|---|---|---|
| **Không có auth** | Không token, cookie, API key | `api/app.py` (app description) |
| CORS | Chỉ bật nếu `API_CORS_ORIGINS` khác rỗng. `allow_methods=["GET","POST"]`, `allow_headers=["Content-Type","Last-Event-ID"]`, `allow_credentials=False`, **wildcard bị từ chối** | `api/app.py`, `api/settings.py` |
| Header | `Cache-Control: no-store` trên **mọi** response | `api/middleware.py` |
| Giới hạn body | 64 KiB; `/perception/audio` thêm 10 MiB. Vượt → **413 `request_too_large`** | `api/middleware.py` |
| Error envelope | `{"error": {"code", "message"}}`, tiếng Việt cố định, **không** chứa diagnostics provider | `api/errors.py` |
| 422 | `validation_error` / "Yêu cầu không hợp lệ." — **không** nói field nào sai | `api/errors.py` |
| 500 | `internal_error` / "Đã xảy ra lỗi nội bộ." | `api/errors.py` |
| 503 | `backend_unavailable` khi services chưa sẵn sàng | `api/dependencies.py` |
| HTTP method | Chỉ `GET` và `POST` trong **toàn** API. Không `PUT`/`PATCH`/`DELETE` | tổng hợp 4 router |

---

## 1. EXISTING — Agent single turn

### `POST /agent/message`

| | |
|---|---|
| **Nhãn** | **EXISTING** · `api/message.py` |
| **Side effects** | Gọi LLM (tốn tiền), commerce/rag MCP, ghi memory nếu bật, đổi checkpoint RAM |
| **Performance** | tới **120 s**. Không streaming |

```json
// request (minh họa)
{"session_id": "demo-session-01", "turn_id": "demo-turn-01",
 "message": "Cho em hỏi máy lọc không khí cho phòng 25m2 giá bao nhiêu?",
 "channel": "web_chat", "call_date": "2026-11-19",
 "identifiers": {"phone": "09xxxxxxxx"},
 "input_mode": "text"}
```

✨ `input_mode` là field **mới**, optional: `"text"` | `"speech"` | bỏ qua (`null`).
`null` → mặc định theo kênh (`hotline` = speech, còn lại = text).

```json
// response 200 (minh họa)
{"session_id": "demo-session-01", "turn_id": "demo-turn-01",
 "status": "completed", "reply": "Dạ với phòng 25m2 em gợi ý ...",
 "identity_status": "resolved", "stop_reason": "final",
 "tool_calls": [
   {"name": "catalog_search", "args": {"query": "may loc khong khi"},
    "result": {"total": 3, "items": ["..."]}},
   {"name": "pricing_get_quote", "args": {"sku": "SKU-XX-0000", "on": "2026-11-19", "qty": 1},
    "result": {"final_price_vnd": 1234000, "applied_promos": []}}],
 "error": null}
```

**Bảng status code — cạm bẫy lớn nhất:**

| HTTP | Body schema | Khi nào |
|---|---|---|
| 200 | `AgentResponse` | `status ∈ {completed, staff_owned}` |
| **409** | **`AgentResponse`** | `error.code="turn_conflict"` — `turn_id` đã dùng với nội dung khác |
| **409** | `ErrorResponse` | `managed_conversation_requires_chat_api` |
| **502** | **`AgentResponse`** | `error.code="execution_error"` |
| **502** | `ErrorResponse` | `backend_error` |
| **504** | **`AgentResponse`** | `error.code="turn_timeout"` |
| **504** | `ErrorResponse` | `backend_timeout` |
| 503 / 413 / 422 | `ErrorResponse` | `backend_unavailable` / `request_too_large` / `validation_error` |

> ⚠️ **409/502/504 trả HAI schema khác nhau.** Client phải kiểm field `status`/`message` trước
> khi parse. `apps/contact_center/client.py` chỉ giữ body làm receipt khi
> `body["status"] ∈ _RECEIPT_STATUSES` **và** `body["message"]` là dict.

> ⚠️ **Website KHÔNG dùng endpoint này.** Nó trả 409 ngay nếu `session_id` là conversation của
> chat API. Dùng §2.

---

## 2. EXISTING — Chat vận hành (12 route)

Tiền đề: **`API_CHAT_DB` phải được đặt**, nếu không **mọi** route trả **503 `chat_not_configured`**.

| # | Method | Path | Mục đích | File:line |
|---|---|---|---|---|
| 1 | `POST` | `/conversations` | Tạo phiên (201) | `api/chat.py:115` |
| 2 | `GET` | `/conversations` | Liệt kê, filter + phân trang | `api/chat.py:102` |
| 3 | `GET` | `/conversations/{id}` | Một phiên (có refresh owner) | `api/chat.py:121` |
| 4 | `GET` | `/conversations/{id}/messages` | Lịch sử, cursor `after_sequence` | `api/chat.py:126` |
| 5 | `POST` | `/conversations/{id}/messages` | **Khách gửi tin → chạy agent** | `api/chat.py:133` |
| 6 | `POST` | `/conversations/{id}/close` | Đóng phiên | `api/chat.py:149` |
| 7 | `GET` | `/conversations/{id}/events` | **SSE** | `api/chat.py:172` |
| 8 | `GET` | `/staff/conversations/{id}/context` | **Brief + identity + memory** | `api/chat.py:110` |
| 9 | `POST` | `/staff/conversations/{id}/messages` | Nhân viên gửi tin | `api/chat.py:143` |
| 10 | `GET` | `/staff/handoffs` | Hàng chờ bàn giao | `api/chat.py:154` |
| 11 | `GET` | `/staff/handoffs/{id}` | Một case | `api/chat.py:162` |
| 12 | `POST` | `/staff/handoffs/{id}/accept` | **Nhận phiên (nguyên tử)** | `api/chat.py:167` |

### 2.1. `POST /conversations` → 201

```json
// request (minh họa)
{"channel": "web_chat", "call_date": "2026-11-19", "identifiers": {"phone": "09xxxxxxxx"}}
// response 201
{"conversation": { /* public projection 13 field — xem 04 §2.1 */ }}
```

`identifiers` có thể là `{}`. **Side effect:** chỉ insert DB; **không** chạy agent, **không**
resolve identity.

### 2.2. `GET /conversations`

| Query | Type | Default |
|---|---|---|
| `owner_type` | `agent`\|`queue`\|`staff` | — |
| `status` | `active`\|`closed` | — |
| `staff_id` | StaffId | — |
| `before_id` | OpaqueId — **cursor pagination** | — |
| `limit` | 1–100 | 50 |

> Danh sách này **không** phải toàn bộ DB. **Không có endpoint `count`/`total`.** Streamlit nói
> rõ *"N phiên trong danh sách đã tải"* — website phải giữ sự trung thực đó.

### 2.3. `GET /conversations/{id}/messages`

| Query | Default |
|---|---|
| `after_sequence` | 0 (≥0) |
| `limit` | 50 (1–100) |

Thuật toán fetch đúng (port từ `apps/contact_center/state.py`):

```ts
// PROPOSED TypeScript port của refresh_messages()
async function refreshMessages(cid: string, existing: Msg[]): Promise<[Msg[], string|null]> {
  let rows = [...existing];
  let cursor = Math.max(0, ...rows.map(r => r.sequence));
  for (;;) {
    const res = await api.messages(cid, { after_sequence: cursor, limit: 100 });
    if (!res.ok) return [rows, res.errorMessage ?? "Chưa cập nhật được lịch sử."]; // GIỮ rows
    const page = res.data.messages;
    if (page.length === 0) return [rows, null];
    const next = Math.max(...page.map(r => r.sequence));
    if (next <= cursor) return [rows, "Lịch sử chưa đúng thứ tự. Dữ liệu đã tải vẫn được giữ lại."];
    rows = mergeMessages(rows, page);
    cursor = next;
    if (page.length < 100) return [rows, null];
  }
}
```

**Ba luật:** (1) poll lỗi **không** xoá row đã tải; (2) cursor không tiến → dừng và báo, không
loop vô hạn; (3) merge theo `id`, sort theo `sequence`.

### 2.4. `POST /conversations/{id}/messages` — endpoint phức tạp nhất

```json
{"client_message_id": "8b1f2c40-0000-4000-8000-00000000abcd",
 "content": "Mình cần máy lọc cho phòng 25m2, ngân sách 5 triệu."}
```

**5 hình dạng response:**

| `status` | HTTP | Nghĩa | Hành động của website |
|---|---|---|---|
| `completed` | **200** | Có `agent_message` | Render reply. Giải phóng pending |
| `processing` | **202** | Lượt chưa xong | Giữ pending + **giữ nguyên ID**. Poll/SSE lấy reply |
| `failed` | **502** | Thất bại dứt điểm. **Tin khách VẪN được lưu** | Hiện lỗi. Giải phóng pending. **KHÔNG** auto-retry |
| `interrupted` | **409** | Process bị cắt giữa lượt | "đã gián đoạn, không tự chạy lại giao dịch" |
| `staff_owned` / `closed` | **200** | Phiên đã bị nhân viên nhận / đã đóng | Cập nhật trạng thái |

```json
// response 200 status=completed (minh họa)
{"status": "completed",
 "message": {"id":"...-a1","conversation_id":"0f9d...001","sequence":5,
             "sender_type":"customer","content":"Mình cần máy lọc ...",
             "client_message_id":"8b1f2c40-...-abcd","in_reply_to":null,"created_at":"..."},
 "agent_message": {"id":"...-a2","conversation_id":"0f9d...001","sequence":6,
                   "sender_type":"agent","content":"Dạ ...",
                   "client_message_id":null,"in_reply_to":"...-a1","created_at":"..."},
 "error": null}
```

**Ba cạm bẫy bắt buộc xử lý:**

1. **Idempotency.** Gửi lại cùng ID cùng nội dung → receipt cũ. Khác nội dung/người gửi →
   **409 `message_conflict`**. Website **phải** persist `client_message_id` (localStorage).
   Luật giải phóng pending (`state.py`):

   ```
   receipt_final = có data.message dict AND
     (status ∈ {completed, queued, staff_owned, closed} AND 2xx)
     OR (status == failed      AND code == 502)
     OR (status == interrupted AND code == 409)
   ```

   Timeout/network → **KHÔNG** final → giữ pending, cho "Kiểm tra lại tin đã gửi" với **cùng** ID.

2. **`runtime_session_unavailable`.** Phiên có history nhưng checkpoint RAM đã mất. Thông điệp:
   *"Backend đã khởi động lại và mất ngữ cảnh AI của phiên. Kết thúc phiên này và tạo phiên mới."*
   **Không** retry.

3. **Takeover giữa lượt.** Nhân viên nhận khi LLM đang chạy → response `staff_owned`, AIMessage
   vừa sinh **bị xoá**. Website không được cache reply đó.

### 2.5. `POST /staff/conversations/{id}/messages`

```json
{"staff_id": "sale-01", "client_message_id": "…uuid…", "content": "Em là Lan, em tiếp tục hỗ trợ anh ạ."}
```

| Lỗi | HTTP |
|---|---|
| `staff_not_assigned` (chưa accept) | 409 |
| `conversation_closed` | 409 |
| `message_conflict` | 409 |
| `conversation_not_found` | 404 |

Endpoint này **không** chạy agent.

### 2.6. `GET /staff/conversations/{id}/context` — endpoint giá trị nhất

```json
// response 200 (minh họa)
{
  "conversation": { /* public projection */ },
  "handoff": {
    "id": "hd-0001", "conversation_id": "0f9d...001",
    "turn_id": "…", "call_id": "state",
    "provider": "agent-state", "external_ticket_id": "TCK-0000",
    "provider_status": "queued", "status": "queued",
    "brief_snapshot": {
      "escalation_reason": "khach_yeu_cau_gap_nguoi",
      "conversation_summary": "Khách hỏi máy lọc cho phòng 25m2, ngân sách 5 triệu.",
      "product_advised": "Máy lọc XX", "price_quoted_vnd": 4290000,
      "open_questions": ["Khách cần xác nhận với gia đình"],
      "next_action": "Gọi lại sau 18h", "generated_at": "2026-11-19T09:20:00+00:00"
    },
    "assigned_staff_id": null, "error_code": null, "cursor": 7
  },
  "identity": {"status": "resolved", "customer_ref": "C0XX"},
  "memory": {
    "status": "available",
    "data": {
      "profile": {
        "data": {
          "room_area_m2": {"value": 25, "status": "usable", "confirmation": "confirmed",
                           "source": "phiên 2026-11-10, khách nói ..."},
          "budget_vnd":   {"value": 5000000, "status": "stale", "confirmation": "stated",
                           "source": "phiên 2026-10-20, khách nói ..."}
        },
        "stale_warnings": ["Ngân sách ghi nhận cách đây hơn 30 ngày"],
        "must_not_ask": ["room_area_m2"]
      },
      "episodic": {"items": [{"date": "2026-11-10", "channel": "zalo_oa",
                              "summary": "Tư vấn máy lọc, khách hẹn hỏi gia đình."}]},
      "commerce": {
        "quotes_history": [{"sku": "SKU-XX-0000", "price_quoted_vnd": 4290000,
                            "quoted_on": "2026-11-10"}],
        "orders": [],
        "journeys": [{"pending_action": "Gọi lại xác nhận lựa chọn"}]
      }
    }
  }
}
```

**`memory.status` 4 giá trị, phải hiển thị KHÁC NHAU:**

| status | `data` | Thông điệp đúng |
|---|---|---|
| `disabled` | `null` | "Memory chưa được bật cho backend này." |
| `identity_unresolved` | `null` | "Chưa xác định được khách. Không mở hồ sơ để đoán danh tính." |
| `error` | `null` | "Chưa tải được bộ nhớ khách; **không coi là khách chưa có lịch sử**." |
| `available` | object | render profile / history |

> ❗ `error` **≠** "khách mới". Gộp hai cái là lỗi nghiệp vụ nghiêm trọng.
> ❗ `handoff` có thể là `null` → "Chưa có brief được công bố từ agent. **Không tự dựng lại từ trace.**"

### 2.7. `GET /staff/handoffs` · `POST /staff/handoffs/{id}/accept`

| Query (list) | Default |
|---|---|
| `staff_id` | — |
| `status` | `queued` · regex `^(queued\|unknown\|accepted\|all)$` |
| `after` | 0 |
| `limit` | 50 (1–100) |

Accept: `{"staff_id": "sale-01"}`

| Kết quả | HTTP |
|---|---|
| Thành công | 200 |
| **Cùng staff accept lại** | **200 idempotent** |
| Người khác đã nhận | **409 `handoff_already_assigned`** |
| Trạng thái đã đổi | 409 `handoff_conflict` |
| Không tồn tại | 404 |

Nguyên tử bằng `BEGIN IMMEDIATE` + compare-and-set.

> ✨ **Hàng chờ nay có nguồn thật.** Agent công bố case qua `_handoff_notice()`. Phân biệt:
> `queued` = ticket đã xác nhận · `unknown` = timeout/transport, **ticket có thể đã tới provider
> hoặc chưa**, cần người kiểm.

### 2.8. `POST /conversations/{id}/close`

Body `{}`. Đây là tín hiệu **duy nhất** chốt episode memory. **Không tự bật lại AI** sau đóng.

### 2.9. `GET /conversations/{id}/events` — SSE

```http
GET /conversations/0f9d.../events
Accept: text/event-stream
Last-Event-ID: 42
```

Hoặc `?after_id=42`. Cả hai ≥0; sai → **422** (validate **trước** khi mở stream).

```text
id: 43
event: message
data: {"type":"message","message":{...}}

: heartbeat
```

| Thuộc tính | Giá trị |
|---|---|
| Header | `Cache-Control: no-cache`, `X-Accel-Buffering: no` |
| Heartbeat | `: heartbeat` mỗi **15 s** |
| Poll nội bộ | 0,5 s · batch ≤100 event |
| `data` | luôn qua `render_chat_payload()` |

> `event:` type lấy từ cột `events.type`. Danh sách đầy đủ là **UNVERIFIED** — Agent 1 chưa đọc
> hết call site của `_event_add`. Website nên: *"type lạ thì bỏ qua, nhưng vẫn cập nhật `Last-Event-ID`"*.

### 2.10. Bảng mã lỗi chat → HTTP

| code | HTTP | Message |
|---|---|---|
| `*_not_found` | **404** | "Không tìm thấy cuộc trò chuyện." / "…yêu cầu hỗ trợ." |
| `chat_not_configured` | **503** | "Dịch vụ trò chuyện chưa được cấu hình." |
| `backend_unavailable` | **503** | "Dịch vụ trò chuyện hiện không khả dụng." |
| `backend_timeout` | **504** | "Dịch vụ trò chuyện đã hết thời gian phản hồi." |
| `backend_error` | **502** | "Không thể xử lý tin nhắn lúc này." |
| `staff_not_assigned` | 409 | "Sale chưa nhận cuộc trò chuyện này." |
| `conversation_closed` | 409 | "Phiên chat đã kết thúc." |
| `handoff_already_assigned` | 409 | "Yêu cầu đã được một sale khác tiếp nhận." |
| `message_conflict` | 409 | "ID tin nhắn đã được dùng với nội dung hoặc người gửi khác." |
| `invalid_handoff_state` | 409 | "Dữ liệu bàn giao từ agent chưa hợp lệ." |
| `handoff_conflict` | 409 | "Kết quả bàn giao không khớp với case đã được ghi nhận." |

Thêm 2 mã sinh ở tầng khác: `runtime_session_unavailable`, `turn_interrupted`.

Website nên dùng **nguyên văn** bộ thông điệp trong `apps/contact_center/client.py`
(**nay 37 mã**, đã viết cẩn thận để không lộ diagnostics).

---

## 3. ✨ EXISTING — Improvement / C.5 (5 route)

Tiền đề: **`API_IMPROVEMENT_DB`** phải đặt → thiếu thì **503 `improvement_not_configured`**
("Cần cấu hình API_IMPROVEMENT_DB để xem và lưu proposal C5.").

### 3.1. `GET /improvement/status`

```json
// response 200 (minh họa)
{"proposal_store_configured": true,
 "demo_enabled": false,
 "default_reviewer": "<tên user của SERVER>",
 "scene_id": "C5OK-007",
 "scene_turns": ["…câu khách nói…", "…"],
 "source_material": ["dataset/btc/catalog/products.json",
                     "dataset/btc/catalog/promotions.json",
                     "dataset/btc/schemas/tools.schema.json",
                     "runs/c5/c5-order-confirm-20261116-02/full.jsonl"]}
```

> ✅ **Đây là endpoint rẻ nhất để biết backend còn sống**: nó **không** cần DB nào, chỉ đọc
> settings + một file scene. Dùng tạm thay cho `/healthz` chưa có.
> ⚠️ `default_reviewer` = `getpass.getuser()` **trên máy backend**, **không phải** người dùng web.

### 3.2. `GET /improvement/proposals`

| Query | Giá trị hợp lệ |
|---|---|
| `status` | `pending` \| `approved` \| `rejected` \| bỏ qua. Khác → **422 `validation_error`** |

```json
{"proposals": [
  {"id": "prop-0001", "mechanism": "exemplar_bank", "status": "pending",
   "intent": "order_confirm", "situation": "khách xác nhận đặt hàng sau khi nghe giá",
   "rationale": "…", "created_at": "2026-11-19T10:02:11+00:00"}]}
```

### 3.3. `GET /improvement/proposals/{proposal_id}`

`proposal_id` qua `safe_source_id()`; ID không hợp lệ → **404 `proposal_not_found`** (không phải 422).
Trả `{"proposal": {…, "feedback": [{…, "run_id": "…"}]}}`.

### 3.4. `POST /improvement/proposals/{proposal_id}/review`

```json
{"decision": "approve", "reviewer_id": "lan.nguyen", "reason": "Ví dụ đúng playbook, không lộ PII."}
```

| Field | Ràng buộc |
|---|---|
| `decision` | `Literal["approve","reject"]` |
| `reviewer_id` | 1–80 ký tự, **trim trước validate** |
| `reason` | 1–1000 ký tự, **trim trước validate** |

| Kết quả | HTTP | Code |
|---|---|---|
| Thành công | 200 | trả `{"proposal": {…}}` đã cập nhật |
| Proposal không còn `pending` | **409** | `proposal_review_conflict` — "Proposal đã được xử lý; tải lại danh sách trước khi duyệt." |
| Không đủ điều kiện | 422 | `validation_error` |
| Không tồn tại | 404 | `proposal_not_found` |

### 3.5. ⚠️ `POST /improvement/c5-demo` — dùng rất thận trọng

| | |
|---|---|
| **Nhãn** | **EXISTING** · `api/improvement.py:151-214` |
| **Body** | `{}` |
| **Gate** | `API_C5_DEMO_ENABLED` phải `true` → ngược lại **403 `c5_demo_disabled`** |
| **Side effects** | Spawn **4 subprocess** tuần tự: `scripts/run_c5_eval.py` → `evals/reference_eval.py` → `improvement.cli feedback ingest` → `improvement.cli proposal generate`. **Gọi LLM thật.** Ghi `runs/c5/ui-demo/<run_id>/` |
| **Performance** | **300 s timeout mỗi bước** → tối đa ~20 phút. Chiếm process 1-worker |
| **Chống chạy chồng** | `app.state.c5_demo_running` → **409 `c5_demo_running`** |

```json
// response 200 (minh họa)
{"run_id": "c5-ui-0a1b2c3d4e5f", "scene_id": "C5OK-007",
 "task_success_rate": 100.0, "order_count": 1,
 "orders": [{"scenario_id": "C5OK-007", "order_id": "OD900001",
             "status": "confirmed", "total_vnd": 4290000}],
 "proposal_ids": ["prop-0001"], "proposal_count": 1, "feedback_count": 3,
 "order_rejections": {}, "scenario_failures": [],
 "report_path": "runs/c5/ui-demo/c5-ui-0a1b2c3d4e5f/report.json"}
```

| Lỗi | HTTP | Code |
|---|---|---|
| Demo tắt | 403 | `c5_demo_disabled` |
| DB chưa cấu hình | 503 | `improvement_not_configured` |
| Thiếu file scene | 503 | `c5_demo_scene_missing` |
| Đang chạy | 409 | `c5_demo_running` |
| Một bước thất bại | **502** | `c5_demo_failed` — message nêu bước số mấy + đường dẫn artifact |

> ⚠️ **Khuyến nghị của Agent 1: KHÔNG phơi nút này trong MVP.** Nó tốn tiền thật, chạy hàng
> phút, và không có cách huỷ. Nếu user muốn → xem [Q-04](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-04),
> và UI **phải** hiện cảnh báo rõ trước khi bấm.

### 3.6. Mã lỗi C.5 → thông điệp (từ `client.py`)

| code | Message tiếng Việt |
|---|---|
| `improvement_not_configured` | "Backend chưa cấu hình kho proposal C5." |
| `c5_demo_disabled` | "Backend chưa bật chạy scene C5 demo." |
| `c5_demo_running` | "Một scene C5 demo đang chạy." |
| `c5_demo_failed` | "C5 demo chưa hoàn tất; xem artifact run trên backend." |
| `proposal_not_found` | "Không tìm thấy proposal." |
| `proposal_review_conflict` | "Proposal đã được xử lý ở nơi khác. Tải lại danh sách rồi thử lại." |

---

## 4. EXISTING — Offline audio

### `POST /perception/audio`

**Request:** multipart đúng **2** phần.

```http
POST /perception/audio
Content-Type: multipart/form-data; boundary=---X

-----X
Content-Disposition: form-data; name="file"; filename="uploaded-audio"
Content-Type: application/octet-stream
<bytes>
-----X
Content-Disposition: form-data; name="metadata"
{"recording_id":"audio-0000demo","channel":"hotline","call_date":"2026-11-19"}
-----X--
```

> ❗ Form có phần lạ, hoặc `file`/`metadata` xuất hiện nhiều lần → **422**.
> ❗ Website **không** gửi tên file gốc — gửi `"uploaded-audio"` cố định (tên file có thể chứa PII).
> ❗ `recording_id` qua `safe_source_id()`.

**Response 200:** `AudioResponse` — xem [04 §5.6](04_DATA_AND_WORKFLOWS.md#56-audioresponse).

**13 mã lỗi:**

| code | HTTP | Message |
|---|---|---|
| `validation_error` | 422 | "Metadata audio không hợp lệ." / "Trường upload không hợp lệ." |
| `upload_too_large` | **413** | "File vượt giới hạn dung lượng." |
| `request_too_large` | **413** | "Yêu cầu vượt giới hạn dung lượng." (middleware) |
| `audio_pipeline_unavailable` | 503 | "Dịch vụ xử lý audio chưa sẵn sàng." |
| `invalid_audio` | **422** | "File hỏng hoặc không chứa audio hợp lệ." |
| `audio_too_long` | **413** | "Audio vượt giới hạn thời lượng." |
| `no_speech` | **422** | "Không nhận dạng được lời nói trong audio." |
| `asr_unavailable` | 503 | "Model ASR local chưa sẵn sàng hoặc nhận dạng thất bại." |
| `diarization_unavailable` | 503 | "Diarization chưa sẵn sàng. Cài extra và chạy `scripts/download_diarization_models.py`." |
| `diarization_failed` | 503 | "Không thể phân tách người nói trong audio." |
| `alignment_failed` | 503 | "Không thể căn chỉnh transcript với người nói." |
| `audio_timeout` | **504** | "Xử lý audio vượt thời gian cho phép." |
| `audio_processing_failed` | **502** | "Không thể hoàn tất xử lý transcript hoặc trích xuất." |

**UNVERIFIED:** định dạng/codec nào được chấp nhận — code không khai, phụ thuộc
faster-whisper/ffmpeg. Website nên để `accept` rộng và dựa vào `invalid_audio`.

---

## 5. EXISTING — Callable Python (không phải HTTP)

Liệt kê để Agent 2 biết cái gì đã có khi cần đề xuất adapter.

| Callable | Vai trò |
|---|---|
| `AgentRuntime.run(request, *, perceive_only=False)` | Một lượt agent |
| `AgentRuntime.continue_session(session_id, turn_id, call_date)` | Lượt tiếp nối **không có input khách** |
| `AgentRuntime.session_state(session_id)` | Checkpoint hiện tại |
| `AgentRuntime.set_owner(session_id, owner)` | Takeover tin cậy |
| `AgentRuntime.close_session(state, **kwargs)` | Chốt episode |
| `AgentRuntime.erase_customer(customer_ref, reason)` | Xoá đã xác thực. **Không reachable từ hội thoại** |
| `recall.call_brief()` / `compact_call_brief()` | **Call Brief** |
| `recall_patch(state, services)` | Profile + episodic + semantic + commerce |
| `search_rag(query, *, context)` | Policy RAG |
| `ImprovementStore` (21 method) | proposal / release / activate / rollback |
| `estimate_impact(**kwargs)` · `report_rows(report)` | Mô hình năng lực · whitelist metric |

### MCP tool (stdio, **không phải HTTP**)

| Server | Tool | visibility |
|---|---|---|
| `commerce` | 10 tool | 1 `trusted` + 9 `model_safe` |
| `rag` | `policy_search` | `model_safe` |
| `memory` | 8 tool | **cả 8 đều `trusted`** |

> ❌ **Không expose MCP qua HTTP.** `configs/mcp.json` ghi rõ với memory server (`CD-01B`):
> *"this server does NOT authenticate its caller at M1. It believes the `customer_ref` it is given."*
> Với commerce server: không có kiểm owner ([03 §E5](03_FEATURE_CATALOG.md#e5-order-ownership)).

---

## 6. PROPOSED — Adapter cho website

> ⚠️ **Không endpoint nào dưới đây tồn tại.** Không bắt buộc cho P0 MVP.

<a id="p-01"></a>

### P-01 · `GET /healthz` — **P1, rẻ nhất**

```json
{"status": "ok", "chat": "configured", "memory": "configured",
 "improvement": "configured", "audio": "available",
 "commerce_mcp": "connected", "rag_mcp": "connected"}
```

| | |
|---|---|
| Lý do | Hiện không phân biệt được "backend chết" với "chat chưa cấu hình" (cả hai là 503) |
| Giảm nhẹ | ✨ `GET /improvement/status` đã làm được một phần — nó trả 200 kể cả khi không DB nào bật |
| Chi phí | rất thấp (~20 dòng) |
| Acceptance | `API_CHAT_DB` trống → `{"chat":"not_configured"}` với HTTP **200** |

<a id="p-02"></a>

### P-02 · `GET /conversations/{id}/brief` — **P1**

Bọc `recall.call_brief()` / `compact_call_brief()`.

```json
{"brief": {"contact_count": 3,
           "last_contact": {"date": "2026-11-10", "channel": "zalo_oa"},
           "products_advised": [{"sku": "SKU-XX-0000", "name": "Máy lọc XX"}],
           "quotes_history": [{"sku": "SKU-XX-0000", "price_quoted_vnd": 4290000,
                               "quoted_on": "2026-11-10", "label": "lịch sử"}],
           "still_valid_needs": ["room_area_m2"],
           "blockers": ["chờ xác nhận với gia đình"],
           "next_action": "Gọi lại sau 18h", "to_confirm": ["ngân sách"]},
 "source": "memory", "identity_status": "resolved"}
```

**Gate bắt buộc** giống `get_staff_context`: `identity_status != "resolved"` →
`{"brief": null, "reason": "identity_unresolved"}`. Memory tắt → `reason: "disabled"`.

<a id="p-03"></a>

### P-03 · `GET /memory/status` — **P2**

`{"enabled": true, "semantic": "mem0", "queue": {"pending": 3, "failed": 0}}`.
**Không** trả nội dung memory của khách nào.

<a id="p-04"></a>

### P-04 · `POST /conversations/{id}/outcome` — **P2**

Enum đã tồn tại trong DB: `episode.outcome ∈ {hen_goi_lai, chot_don, tu_choi, chuyen_may, khac}`.
Hiện `POST /close` **không** nhận outcome.

```json
{"outcome": "hen_goi_lai", "reason": "Khách cần hỏi gia đình"}
```

Phải đi qua `close_session(**kwargs)` của runtime, không ghi thẳng vào DB memory.

<a id="p-05"></a>

### P-05 · Streaming / job queue — **không làm**

`receipt{status:processing}` + SSE **đã đủ**. Backend không streaming (node `respond` không gọi
LLM). Đừng thêm Celery/Redis khi chưa có số đo chứng minh cần.

<a id="p-06"></a>

### P-06 · KHÔNG LÀM — danh sách cấm

| Đề xuất | Lý do từ chối |
|---|---|
| `GET/POST /api/orders*` | Commerce MCP **không kiểm owner phía server** → cross-customer access |
| `GET /api/catalog*`, `/api/pricing*` | Cùng lý do + đây là mock BTC |
| `POST /api/memory/*` (write) | Memory MCP không authenticate caller |
| `POST /api/eval/run`, `/api/simulator/run` | Tốn LLM thật, chạy phút–giờ |
| `DELETE /api/customers/{ref}` | `erase_customer()` cố ý không reachable; cần auth + xác thực |
| `GET /api/reports/summary` | Cách hiện tại (upload report đã chấm) **an toàn hơn** |
| `POST /api/releases/{id}` (sửa release) | **DB trigger chặn UPDATE/DELETE.** Rollback = activate release khác |

---

## 7. Caching, retention, access control

| Chủ đề | Quy tắc |
|---|---|
| **HTTP cache** | Backend gửi `Cache-Control: no-store` trên **mọi** response. Website **không** cache response chat vào `localStorage`/Service Worker |
| **Cache client** | TanStack Query in-memory được. `staleTime` 0–2 s cho conversation/messages |
| **Được lưu local** | **Chỉ** `client_message_id` pending, bản nháp, `staff_id`, filter/tab. **Không** nội dung hội thoại, brief, profile, proposal |
| **URL** | **Chỉ** UUID conversation / `proposal_id`. **Tuyệt đối không** SĐT/email/`customer_ref` |
| **Upload** | ≤10 MiB; không gửi tên file gốc; nghe lại opt-in |
| **Report upload** | ≤2 MiB; parse bằng whitelist; **không** render text tự do từ file |
| **Access control** | Không có. Bắt buộc 1 trong: localhost · VPN · reverse proxy có auth. UI **phải nói rõ** `staff_id` không phải đăng nhập |
| **Rate limit** | Backend **không có**. Đặt ở proxy |
| ✨ **C.5** | `reviewer_id` do người dùng nhập, **không** xác thực. Website không được trình bày như chữ ký có giá trị pháp lý |
