# 10 · Risks, Gaps & Assumptions

← [09_IMPLEMENTATION_ROADMAP.md](09_IMPLEMENTATION_ROADMAP.md) · Tiếp: [11_SOURCE_EVIDENCE_MAP.md](11_SOURCE_EVIDENCE_MAP.md)

> **Đọc tài liệu này trước khi viết dòng code đầu tiên.**

---

## 0. Tin tốt trước: ba blocker cũ đã được gỡ

| Blocker của bản 2026-11-17 | Hiện trạng 2026-11-19 |
|---|---|
| 🔴 Merge đang dở, `.git/MERGE_HEAD` tồn tại, 14 file conflict | ✅ **Đã commit.** Working tree sạch, `compileall` OK |
| 🔴 Không có producer handoff → hàng chờ luôn rỗng | ✅ **Đã sửa.** `agent/nodes/tool.py::_handoff_notice`; `tests/test_handoff_flow.py` |
| 🟡 `improvement/` rỗng 0 LOC | ✅ **Đã triển khai.** 1.387 LOC + 5 endpoint + 8 bảng + CLI + 6 test module |
| 🟡 `evals/runs/report.json` không có baseline | ✅ **Có baseline.** RQR 100→0, CCR 4.8→100, HR 38.5→0 |
| 🟠 README sai ≥3 chỗ, 1125 dòng | ✅ **Viết lại, 282 dòng, chính xác.** Có `docs/ARCHITECTURE.md` 438 dòng |

Bản roadmap này vì thế **ngắn hơn** và **ít rủi ro hơn** bản trước.

---

## 1. Blockers còn lại

<a id="r-01"></a>

### R-01 · Không có authentication — 🔴 **Cao**

| | |
|---|---|
| **Sự thật** | Không token, cookie, OAuth, API key. `staff_id` và ✨ `reviewer_id` đều là chuỗi tự khai, chỉ qua `safe_source_id()` |
| **Phân quyền duy nhất** | Business-level: `assigned_staff_id == staff_id` mới gửi tin nhân viên; `order_not_owned` cho order tools; memory gate theo `identity_status` |
| **Hệ quả** | Ai có URL là đọc/gửi được mọi hội thoại, nhận phiên của người khác, duyệt proposal dưới tên bất kỳ |
| **Agent 2 phải làm** | (1) UI **nói rõ** `staff_id` không phải đăng nhập. (2) Website **không** mở ra Internet khi chưa có proxy có auth. (3) Không giả vờ có phân quyền |
| **Ai sửa** | User quyết ([Q-02](#q-02)). Giải pháp rẻ nhất: reverse proxy có basic-auth/SSO |

<a id="r-02"></a>

### R-02 · Commerce MCP không kiểm owner ở phía server — 🔴 **Cao**

| | |
|---|---|
| **Sự thật, chính xác** | **Tầng host (agent) CÓ kiểm**: `ORDER_TOOLS = {"order_status","order_update"}`; `order_id` phải thuộc record CRM đã resolve hoặc `trust.created_orders[customer_ref]`; `_identity_record()` còn đòi `identity_status == "resolved"` **và** đúng 1 match. Ngược lại → `ValueError("order_not_owned")`. **Tầng MCP server KHÔNG kiểm**: `grep -c "owner" commerce_server.py` = **0** |
| **Hệ quả** | Agent **không thể** đọc đơn của khách khác. Nhưng **bất kỳ caller nào khác** của MCP server thì có thể |
| **Agent 2 phải làm** | **Không** xây `GET/POST /api/orders*`, `/api/catalog*`, `/api/pricing*` |
| **Điều kiện mở** | Kiểm owner **trong** commerce server, không chỉ ở caller |

<a id="r-03"></a>

### R-03 · `InMemorySaver` — 🔴 **blocker nghiệp vụ, không gỡ được từ frontend**

| | |
|---|---|
| **Sự thật** | `agent/runtime.py:42`: `self.checkpointer = InMemorySaver()`. PII vault (`_trust`) cũng là dict trong process |
| **Xác nhận từ repo** | `docs/ARCHITECTURE.md §11`: *"Checkpoint phiên nằm trong RAM: restart backend làm mất phiên đang mở (bộ nhớ dài hạn vẫn còn)."* §10 cũng ghi: *"Nhiều worker cần checkpoint bền"* |
| **Mất gì khi restart** | `working_slots`, `confirmed_slots`, `cart`, `quote_snapshot`, `resolved_skus`, `known_products`, `messages`, `turn_results`, toàn bộ vault |
| **Giữ được gì** | `messages` trong chat DB (lịch sử hiển thị), `profile_fact`/`episode` trong memory DB |
| **Phát hiện ở đâu** | `chat/service.py` — có history nhưng `runtime.session_state()` rỗng → `runtime_session_unavailable`. **Đây là thiết kế đúng** |
| **Agent 2 phải làm** | (1) **Bắt buộc** xử lý `runtime_session_unavailable` với thông điệp đúng. (2) **Không** đặt load balancer nhiều instance. (3) Demo mà restart backend là mất giỏ hàng |
| **Ai sửa** | Backend: `AsyncSqliteSaver` hoặc tương đương. **Việc giá trị cao nhất backend có thể làm** |

<a id="r-04"></a>

### R-04 · ⚠️ `POST /improvement/c5-demo` chiếm backend tới ~20 phút — 🟠 **TB–Cao**

| | |
|---|---|
| **Sự thật** | Endpoint này spawn **4 subprocess** tuần tự, **timeout 300 s mỗi bước**, gọi **LLM thật** (eval + LLM rút exemplar), ghi `runs/c5/ui-demo/<run_id>/` |
| **Trên 1 worker** | Chiếm process hàng phút. Không có cách huỷ. Có lock `c5_demo_running` chống chạy chồng (409) |
| **Gate** | `API_C5_DEMO_ENABLED` mặc định **`false`** → 403 |
| **Agent 2 phải làm** | **Khuyến nghị: không phơi nút này trong MVP.** Nếu user muốn → [Q-04](#q-04), và UI **phải** cảnh báo trước khi bấm |
| **Mức độ thật** | Không phải lỗi — đây là thiết kế có chủ đích, gate kỹ. Rủi ro là **vận hành**, không phải bảo mật |

<a id="r-05"></a>

### R-05 · Hai cơ chế chống rò PII / rò bộ test đang hỏng — 🟠 **TB**

| | |
|---|---|
| **Sự thật 1** | `test_evidence_sanitation…test_no_crm_identifier_appears_outside_the_dataset` **FAIL**: 3 identifier CRM thô (`0984…`, `zalo…`, `fb.h…`) còn trong `tests/test_generate_dataset.py`. Thông điệp test: *"raw CRM identifier(s) found outside dataset/; mask them."* |
| **Sự thật 2** | `test_no_test_leak…test_src_contains_no_test_set_identifier_or_sentence` **ERROR**: `scripts/dev/check_test_leak.py:56` giả định `calls` là dict, gặp list → `AttributeError`. **Cơ chế chống rò bộ test vào source đang không chạy** |
| **Hệ quả** | Không chặn website. Nhưng: (a) đây là lý do **tuyệt đối không** dán nội dung `tests/`, `dataset/generated/`, `data/*.sqlite3`, `runs/*.jsonl` vào tài liệu/log/prompt; (b) sự thật 2 nghĩa là **không ai đang kiểm** liệu câu/ID của bộ test có lọt vào `src/` hay không — ảnh hưởng tính hợp lệ của kết quả đánh giá |
| **Agent 2 phải làm** | Không sửa (ngoài phạm vi). **Báo user**, đặc biệt sự thật 2 vì nó ảnh hưởng tới bài nộp |

<a id="r-06"></a>

### R-06 · `UI_API_BASE_URL` mặc định lệch — 🟡 Thấp nhưng tốn thời gian debug

| | |
|---|---|
| **Sự thật** | `apps/streamlit_app.py` default **`http://127.0.0.1:8001`**; `README.md` và `api/settings.py` dùng **`8000`** |
| **Agent 2 phải làm** | Default `VITE_API_BASE_URL` phải là **rỗng** (cùng origin) hoặc `http://127.0.0.1:8000`. Ghi rõ trong `web/README.md` |

<a id="r-07"></a>

### R-07 · ✨ `self_identified` không phân biệt được từ HTTP — 🟠 **TB**

| | |
|---|---|
| **Sự thật** | `IdentityResult` nay cho phép `status="resolved"` với `reason="self_identified"` — một trong nhiều ứng viên dùng chung SĐT, chọn vì **khách tự giới thiệu tên**. Comment trong code: *"**Weaker than an identifier match.**"* |
| **Vấn đề** | HTTP chỉ phơi `conversation.identity_status` (`"resolved"`), **không** phơi `reason`. Website **không phân biệt được** một khách đã khớp identifier với một khách chỉ tự xưng tên |
| **Thêm vào đó** | `tests/memory/e2e/test_acceptance.py::A2SharedPhoneTests::test_the_refusal_is_recorded_without_naming_a_customer` **đang FAIL**: kỳ vọng ghi `reason_code="identity_not_resolved"` vào `admission_audit`, thực tế **không ghi gì**. Nghĩa là audit cho luồng SĐT dùng chung chưa hoàn chỉnh |
| **Hệ quả** | Nhân viên nhìn workspace sẽ thấy "đã xác định khách" cho cả hai loại. Với SĐT dùng chung, đó là rủi ro hiển thị nhầm hồ sơ |
| **Agent 2 phải làm** | (1) **Không** tự suy diễn. (2) **Đề xuất** backend phơi `identity.reason` trong `staff_context` ([08 §8](08_TECH_STACK_AND_DEPLOYMENT.md#8-việc-backend-nên-làm-ngoài-phạm-vi-agent-2-để-đề-xuất) #5). (3) Báo user về ca test FAIL |

<a id="r-08"></a>

### R-08 · `docs/EVALUATION_REPORT.md` — tài liệu nộp chính thức **chưa điền số** — 🟠 **TB**

| | |
|---|---|
| **Sự thật** | File này được `README.md` liệt kê là **"Tài liệu nộp"**. Mọi bảng số liệu của nó đang là ô `…`: bảng A.6 (RQR/CCR/TSR/HR), bảng guardrail, bảng per-bộ-test, bảng ca khó. Số scenario của Team public/private cũng `…` |
| **Số duy nhất có thật** | `evals/runs/report.json` — **7 scenario** của BTC public sample, có baseline |
| **Hệ quả cho website** | Trang `/insights` **không được** hiển thị bất kỳ số nào như "kết quả chính thức" ngoài report người dùng tự upload. Và **không được** trình bày 7-scenario như kết quả trên bộ chính 51 scenario |
| **Agent 2 phải làm** | Giữ nguyên thiết kế hiện tại: UI chỉ đọc report upload, có caption trung thực. **Báo user** rằng tài liệu nộp còn trống |

<a id="r-09"></a>

### R-09 · C.5 chưa chứng minh được hiệu quả — 🟡 Thấp (nhưng dễ trình bày sai)

| | |
|---|---|
| **Sự thật** | `docs/ARCHITECTURE.md §11` tự ghi: *"Thí nghiệm 65 kịch bản **chưa cho thấy cải thiện TSR**"* (chi tiết `docs/ISSUE_23_HANDOFF.md`) |
| **Thêm vào** | Agent chỉ đọc exemplar của release ghim **lúc khởi động** → duyệt xong phải restart mới có hiệu lực |
| **Agent 2 phải làm** | Tab Proposal **phải** hiện cả hai sự thật này. **Không** trình bày C.5 như cải tiến đã chứng minh |

---

## 2. Mâu thuẫn giữa các nguồn

| # | Chủ đề | Nguồn A | Nguồn B | Sự thật |
|---|---|---|---|---|
| C-1 | Cổng backend cho UI | `streamlit_app.py`: 8001 | `README.md` + `settings.py`: 8000 | **8000** |
| C-2 | `--app-bg` | `theme.py`: `#f4f7fb` | `.streamlit/config.toml`: `#F6F8FB` | Chọn một; khuyến nghị `#f4f7fb` |
| C-3 | Số scenario team | `README.md §2`: 51 public / 12 private | `docs/EVALUATION_REPORT.md`: `…` chưa điền | README đúng |
| C-4 | DeepSeek còn dùng không? | `model.yaml` có `*-fallback-1` | `docs/SETUP.md`: "vẫn còn cấu hình nhưng **không được nối vào route**" | SETUP đúng — route đang là Gemini |
| C-5 | `docs/ui-product-design.md` | Mô tả UI đích rất chi tiết | Nay nằm trong `docs/archive/` | **Đã archived** — là tài liệu lịch sử, không phải yêu cầu hiện hành |

> **Luật chung:** code thắng tài liệu. Tài liệu mới hơn **không** tự động thắng — phải kiểm lại bằng code.

---

## 3. Gaps — thứ không tồn tại nhưng dễ tưởng là có

| # | Gap | Thực tế |
|---|---|---|
| G-01 | Health endpoint | grep `/health*` trong `src/` → **rỗng**. ✨ Tạm dùng `GET /improvement/status` |
| G-02 | Call Brief qua HTTP | Chỉ Python function + MCP tool |
| G-03 | HTTP API cho commerce/orders | Không route nào; và [R-02](#r-02) chặn |
| G-04 | Authentication | `staff_id`/`reviewer_id` là nhãn tự khai |
| G-05 | Streaming response | `respond` không gọi LLM thêm |
| G-06 | Ghi outcome khi đóng phiên | Enum có trong DB; `POST /close` **không** nhận outcome |
| G-07 | Feedback gắn vào lượt (từ UI) | Không có bảng, không có endpoint. (`feedback_events` của C.5 là **từ trace eval**, không phải từ UI) |
| G-08 | Voice realtime / barge-in | `docs/ARCHITECTURE.md §11`: "chưa làm" |
| G-09 | Simulation / reset API cho demo | Không có `POST /api/simulations` hay `/reset` |
| G-10 | Dữ liệu doanh thu / tỷ lệ chốt | Streamlit nói rõ: *"Chưa có dữ liệu doanh thu/outcome"* |
| G-11 | Metrics / structured log / request ID / rate limit | Không có cái nào. Access log **cố ý tắt** |
| G-12 | Memory retention enforcement | Enum `retention_policy` có; cơ chế thi hành **chưa xác minh** `[?]` |
| G-13 | Structured product card trong reply | `reply` là **plain text** |
| G-14 | Model ASR/RAG trong repo | `models/` **rỗng**, `data/` **chưa tồn tại** → phải chạy `scripts/setup.py` |
| G-15 | HTTP route cho release/activate/rollback C.5 | Chỉ có CLI |
| G-16 | ✨ Phơi `identity.reason` ra HTTP | Không — xem [R-07](#r-07) |

---

## 4. Câu hỏi cần user quyết định

<a id="q-01"></a>

### Q-01 · Website thay thế hay sống song song với Streamlit?

| Phương án | Hệ quả |
|---|---|
| **A. Song song** (khuyến nghị MVP) | Giữ `apps/` nguyên vẹn, đối chiếu từng tính năng. Hai UI dùng cùng backend, cùng DB |
| **B. Thay thế hoàn toàn** | Sau DoD Phase 6, **ai** xoá/tắt 4 trang Streamlit? Agent 2 có được sửa `apps/` không? |
| **C. Thay thế một phần** | **Không khuyến nghị** — hai shell khác nhau cho cùng nhóm người dùng |

**Agent 1 khuyến nghị: A trong MVP, bàn B sau Phase 6.**

<a id="q-02"></a>

### Q-02 · Có triển khai authentication trong phạm vi này không?

| Phương án | Hệ quả |
|---|---|
| **A. Không** (khuyến nghị) | Cam kết **chỉ chạy localhost hoặc mạng tin cậy**. UI hiện banner. Mô hình D-2 |
| **B. Có, ở reverse proxy** | nginx/Caddy + basic-auth/SSO. **Không sửa backend.** Mô hình D-3 |
| **C. Có, trong FastAPI** | **Sửa `src/`** → ngoài phạm vi Agent 2 |

**Agent 1 khuyến nghị: A cho MVP, B khi có người thứ hai dùng.**

<a id="q-03"></a>

### Q-03 · Mô hình triển khai: cùng origin hay hai origin?

| Phương án | Đánh đổi |
|---|---|
| **A. D-2 cùng origin** | Không CORS, 1 process, 1 URL. **Nhưng phải thêm ~5 dòng `StaticFiles` vào `api/app.py`** → là sửa backend |
| **B. D-3 hai origin + proxy** | Không sửa backend. Cần `API_CORS_ORIGINS` hoặc proxy |

**Agent 1 khuyến nghị: B nếu phạm vi cấm sửa `src/`; A nếu được phép ~5 dòng.**

<a id="q-04"></a>

### Q-04 · ✨ Có phơi nút chạy `POST /improvement/c5-demo` trên website không?

| Phương án | Hệ quả |
|---|---|
| **A. Không** (khuyến nghị MVP) | Tab Proposal chỉ đọc + duyệt. Chạy scene qua CLI khi cần |
| **B. Có, với cảnh báo đầy đủ** | Cần: gate `API_C5_DEMO_ENABLED`, cảnh báo trước khi bấm, timeout client ≥25 phút, rate limit riêng ở proxy, hiển thị tiến trình |

**Agent 1 khuyến nghị: A.** Nó gọi LLM thật, chiếm backend 1-worker tới ~20 phút, và không
huỷ được. Giá trị demo không tương xứng rủi ro vận hành.

<a id="q-05"></a>

### Q-05 · Có đầu tư vào backend để gỡ R-03 (checkpoint RAM) không?

Nếu **không**: demo mà restart backend là mất giỏ hàng; không thể chạy nhiều worker.
Nếu **có**: xem [08 §8](08_TECH_STACK_AND_DEPLOYMENT.md#8-việc-backend-nên-làm-ngoài-phạm-vi-agent-2-để-đề-xuất) #2.

---

## 5. Giả định mà Agent 1 đã đưa ra

| # | Giả định | Nếu sai thì sao |
|---|---|---|
| A-01 | "Website" = **web frontend cho hệ thống đang có**, không phải site thương mại điện tử mới | Toàn bộ [06](06_WEB_PRODUCT_REQUIREMENTS.md) và [07](07_UI_UX_SPECIFICATION.md) phải viết lại |
| A-02 | Nhắm **cùng nhóm người dùng** với Streamlit (nhân viên nội bộ + người diễn vai khách + người trình diễn + người duyệt C.5), không phải khách công chúng | Persona và yêu cầu bảo mật đổi hoàn toàn |
| A-03 | Agent 2 **không được sửa** `src/`, `dataset/`, `configs/`, `evals/`, `scripts/`, `tests/` | Nhiều "Adapter required" thành làm được ngay |
| A-04 | Mục tiêu MVP là **demo được**, không phải sản xuất nhiều người dùng | Phải giải quyết R-01 + R-03 trước khi làm frontend |
| A-05 | 4 trang Streamlit là **đặc tả sản phẩm đã chấp nhận**, không phải prototype bỏ đi | [07](07_UI_UX_SPECIFICATION.md) mất nền tảng |
| A-06 | Tiếng Việt là ngôn ngữ duy nhất cần trong MVP | i18n lên P0 |
| A-07 | Backend chạy ở nơi có tài nguyên ≥ máy dev (ASR CPU cần RAM) | Phải tắt audio hoặc dùng ASR từ xa |
| A-08 | `evals/runs/report.json` là report **đại diện** cho chất lượng hiện tại | Số liệu trong [00](00_EXECUTIVE_SUMMARY.md) mất ý nghĩa |
| A-09 | Hai worktree `s4-verification`, `sudo-s4` **ngoài phạm vi** | Phải phân tích thêm 2 checkout |
| A-10 | React chấp nhận được cho team (hiện là team Python) | Xem lại [08 §2](08_TECH_STACK_AND_DEPLOYMENT.md#2-decision-matrix--framework-frontend); HTMX đứng nhì và đáng cân nhắc thật |
| A-11 | `/openapi.json` sẽ khớp với [05](05_API_INTEGRATION_SPEC.md) | Task 0.6 tồn tại chính để bắt sai lệch này |
| A-12 | SSE event type hợp lý và ổn định | **UNVERIFIED** — chưa đọc hết call site của `_event_add` |
| A-13 | Audio chấp nhận wav/mp3/m4a | `[?]`; task 0.9 sẽ xác minh |
| A-14 | ✨ Luồng handoff chạy đúng trên hệ thống thật, không chỉ trong test | Task 0.10 tồn tại để xác minh |
| A-15 | ✨ `docs/archive/ui-product-design.md` **không còn** là yêu cầu hiện hành | Nếu sai, phải đọc lại 131 dòng đó làm spec |

---

## 6. Rủi ro kỹ thuật & vận hành cho website

| # | Rủi ro | Mức | Giảm thiểu |
|---|---|---|---|
| T-01 | Backend 1 worker + lượt 120 s + ✨ C.5 demo 20 phút → nghẽn | 🟠 TB | Giới hạn SSE đồng thời; khoá nút khi pending; rate limit ở proxy; để C.5 demo tắt |
| T-02 | Idempotency làm sai → đơn hàng trùng | 🔴 **Cao** | Port `receiptFinal` **nguyên văn** + persist `client_message_id` + E2E ngắt mạng. `order_create` **không có** idempotency key ở backend |
| T-03 | SSE không hoạt động qua proxy (buffering) | 🟠 TB | `proxy_buffering off`; backend đã gửi `X-Accel-Buffering: no`; **bắt buộc** fallback polling |
| T-04 | Checkpoint RAM mất → người dùng tưởng hệ thống "quên" | 🔴 Cao | Xử lý `runtime_session_unavailable` đúng; **không** retry âm thầm |
| T-05 | Backend đổi schema → frontend vỡ im lặng | 🟠 TB | Zod runtime validate + contract test với `/openapi.json` trong CI |
| T-06 | Timeout client < backend → không bao giờ thấy lỗi thật | 🟠 TB | Client 150 s / audio 660 s / ✨ C.5 1500 s |
| T-07 | Hiển thị giá lịch sử thành giá hiện hành | 🔴 **Cao** (nghiệp vụ) | `QuoteHistoryList` **bắt buộc** có nhãn; test kiểm sự hiện diện |
| T-08 | Gộp `memory.status = error` với "khách mới" | 🔴 **Cao** (nghiệp vụ) | 4 thông điệp riêng; test cả 4 |
| T-09 | ✨ Hiển thị `self_identified` như resolve chắc chắn | 🟠 TB | Không suy diễn; đề xuất backend phơi `reason` → [R-07](#r-07) |
| T-10 | Suy vai speaker từ thứ tự nói trong audio | 🟠 TB | Giữ `role = unknown` nguyên trạng; test |
| T-11 | Trình bày mock BTC như giao dịch thật | 🟠 TB | Không dựng trang order/catalog; giữ các câu cảnh báo |
| T-12 | ✨ Trình bày C.5 như cải tiến đã chứng minh | 🟠 TB | Hiện nguyên văn "chưa cho thấy cải thiện TSR" |
| T-13 | ASR/diarization chưa cài → tưởng lỗi mạng | 🟡 Thấp | 13 thông điệp lỗi riêng biệt |
| T-14 | RAG index/model thiếu → agent trả lời thiếu căn cứ | 🟠 TB | `scripts/setup.py` ở Phase 0; ghi vào `web/README.md` |
| T-15 | Jina v3 license **CC-BY-NC-4.0** | 🟡 Thấp (pháp lý) | `docs/RAG.md` đã cảnh báo. Kiểm trước khi dùng thương mại |
| T-16 | Agent 2 vô tình chạy script tốn LLM | 🟠 TB | Danh sách cấm ở [09](09_IMPLEMENTATION_ROADMAP.md#những-gì-agent-2-không-được-làm) |
| T-17 | PII rò qua localStorage / URL / log | 🟠 TB | Whitelist những gì lưu local; chỉ UUID trong URL |
| T-18 | XSS từ brief / proposal (JSON tự do do LLM sinh) | 🟠 TB | Render như text; **không** `dangerouslySetInnerHTML` |
| T-19 | Build Windows ≠ build CI | 🟡 Thấp | `.gitattributes` đã có; cấu hình `eol` cho `web/` |

---

## 7. Thành thật về giới hạn của bản phân tích này

Bản phân tích này **không** đạt 100 % coverage:

1. **Không chạy backend/UI thật.** Mọi nhãn `[OK]` dựa trên test offline (2083 test), không
   phải smoke HTTP sống. Phase 0 tồn tại chính vì điều này.
2. **Môi trường chưa setup** — `models/` rỗng, `data/` chưa tồn tại → chưa thể chạy backend
   để lấy `/openapi.json` thật.
3. **Chưa đọc hết** `agent/` (7.052 LOC), `memory/` (5.681), `evaluation/` (3.287),
   `improvement/` (1.387, chỉ đọc `store.py` + migration), `simulator/` (1.099, chỉ đọc docstring).
4. **Chưa đọc thân** 10 module mới trong `agent/` (`checkout.py` 803 dòng, `verifier.py` 379,
   `working.py` 911…).
5. **Chưa đọc** 10/16 file `docs/` cấp 1, gồm `MEMORY.md` (1.043), `dataset_generation.md` (952),
   `ASR_AND_EVAL_ARCHITECTURE.md` (702), `run-eval.md` (438), `C5_IMPROVEMENT.md` (219),
   `ISSUE_23_HANDOFF.md` (183) — ba file cuối có thể đổi cách Agent 2 trình bày C.5.
6. **Chưa đọc** toàn bộ `docs/archive/` (17 file).
7. **Chưa đọc thân** 189 dòng tab C.5 mới trong `apps/contact_center/presenter.py` — nó là
   bản tham chiếu tốt nhất cho M-05.
8. **Chưa đọc** `dataset/btc/eval/mock_tools.py` — logic nghiệp vụ thật của 10 commerce tool.
9. **Chưa mở** `dataset/generated/` (120 file), 43 run — **có chủ ý**, vì có thể chứa PII.
10. **Chưa kiểm** Mem0 docker service; **chưa đo** latency, throughput, chi phí token.
11. **SSE event type là UNVERIFIED**; **codec audio là `[?]`**.
12. **Chưa chạy** `POST /improvement/c5-demo` — nó gọi LLM thật.

Coverage ledger đầy đủ: [01 §5](01_REPOSITORY_INVENTORY.md#5-coverage-ledger).
