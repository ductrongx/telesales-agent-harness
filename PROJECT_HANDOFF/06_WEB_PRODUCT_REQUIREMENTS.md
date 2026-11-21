# 06 · Web Product Requirements

← [05_API_INTEGRATION_SPEC.md](05_API_INTEGRATION_SPEC.md) · Tiếp: [07_UI_UX_SPECIFICATION.md](07_UI_UX_SPECIFICATION.md)

> Mọi persona, module và acceptance criteria là **PROPOSED**. "Backed by" chỉ rõ endpoint
> EXISTING nào đỡ nó, hoặc ghi **NEW**.
>
> Nguyên tắc chi phối: **không dựng trang cho tính năng mà source không đỡ.**

---

## 1. Personas

### P1 · Nhân viên telesale (**proposed, suy từ code**)

| | |
|---|---|
| Căn cứ | `staff_id` mặc định `"sale-01"`; filter "Của tôi"; luồng accept handoff; `apps/contact_center/telesale.py` |
| Mục tiêu | Biết AI đang xử lý gì; tiếp nhận đúng phiên cần người; **không phải hỏi lại khách những gì AI đã biết** |
| Môi trường | Desktop, nhiều phiên song song, mạng nội bộ |
| Không có | Đăng nhập. Danh tính chỉ là chuỗi tự khai |

### P2 · Khách hàng / người diễn vai khách (**proposed**)

| | |
|---|---|
| Căn cứ | `apps/contact_center/customer.py`; `README.md §4` kịch bản demo 3 cuộc |
| Mục tiêu | Được tư vấn đúng nhu cầu; không phải kể lại từ đầu khi liên hệ lần hai |
| Cần biết rõ | Đang nói với **AI** hay **người** |
| Không được thấy | Call Brief, profile, ghi chú nội bộ, raw CRM, trace, tool call, proposal |

### P3 · Người trình diễn / giảng viên đánh giá (**proposed**)

| | |
|---|---|
| Căn cứ | `apps/contact_center/presenter.py`; `README.md §4`; `docs/EVALUATION_REPORT.md` |
| Mục tiêu | Chứng minh bằng **bằng chứng**: baseline vs hệ thống trên cùng bộ test |
| Cần | Số vận hành thật + report đã chấm + mô hình giả định — **ba nguồn tách biệt** |

### P4 · ✨ Người duyệt cải tiến C.5 (**proposed**)

| | |
|---|---|
| Căn cứ | `api/improvement.py`; `ProposalReview{reviewer_id, reason}`; `docs/C5_IMPROVEMENT.md` |
| Mục tiêu | Đọc đề xuất do LLM rút ra, quyết định approve/reject **có ghi lý do** |
| Cần | Thấy draft + rationale + feedback gốc trước khi quyết |
| Lưu ý | `reviewer_id` **không được xác thực** — là nhãn, không phải chữ ký |

### P5 · Kỹ sư vận hành (**proposed, thứ yếu**)

Dùng `/recordings`; cần lỗi phân biệt rõ (ASR chưa sẵn sàng ≠ file hỏng ≠ quá dài).

> **Persona KHÔNG tồn tại:** admin (không có auth/role), quản lý doanh thu (không có dữ liệu
> outcome/revenue), khách gọi điện realtime (không có telephony).

---

## 2. Sitemap

```mermaid
graph TD
    ROOT["/"] --> RED{"redirect"}
    RED -->|mặc định| WS

    subgraph staff["KHÔNG GIAN NHÂN VIÊN — có header nội bộ"]
        WS["/workspace<br/>P0 · Trung tâm hội thoại"]
        WSD["/workspace/:conversationId<br/>P0 · deep link"]
        REC["/recordings<br/>P0 · Ghi âm offline"]
        INS["/insights<br/>P0 · Hiệu quả & trình diễn"]
        PROP["/insights/proposals<br/>P1 · Duyệt C.5"]
        POL["/policies<br/>P2 · Tra chính sách<br/>⚠️ cần adapter"]
    end

    subgraph cust["KHÔNG GIAN KHÁCH — thương hiệu riêng"]
        CH["/chat<br/>P0 · Bắt đầu tư vấn"]
        CHD["/chat/:conversationId<br/>P0 · Phiên đang diễn ra"]
    end

    WS --> WSD
    WSD -.->|'Mở phiên ở trang khách'| CHD
    CH --> CHD
    INS --> PROP
    INS -.->|link| CH

    ERR["/404 · error boundary<br/>P1"]

    classDef p0 fill:#e8f4ff,stroke:#2563EB
    classDef p1 fill:#fff8e8,stroke:#96540d
    classDef p2 fill:#f5f5f5,stroke-dasharray: 4 4
    class WS,WSD,REC,INS,CH,CHD p0
    class PROP p1
    class POL p2
```

**Luật điều hướng bắt buộc:**

1. **Hai không gian không chia layout.** `/chat*` không có header nhân viên, không link sang workspace.
2. **URL chỉ chứa UUID conversation / `proposal_id`.** Không SĐT, email, `customer_ref`.
3. `/workspace/:id` và `/chat/:id` dùng **cùng** `conversation_id` — hai vai nhìn cùng hội thoại,
   đồng bộ qua backend chứ không qua browser session.
4. UUID không hợp lệ → *"Liên kết phiên chưa hợp lệ. Không dùng số điện thoại hoặc email làm mã phiên."*

---

## 3. Module đặc tả

### M-01 · Customer Chat — `/chat`, `/chat/:id` — **P0 MVP**

| Field | Nội dung |
|---|---|
| **Persona** | P2 |
| **Goal** | Mở phiên và trao đổi liên tục với AI hoặc nhân viên |
| **Backed by** | `POST /conversations` · `GET /conversations/{id}` · `GET/POST /conversations/{id}/messages` · `POST /close` · `GET /events` — **tất cả EXISTING** |
| **Permissions** | Không có. Ai có UUID là vào được |

**Form fields**

| Control | Kiểu | Validation |
|---|---|---|
| Kênh liên hệ | select: Web chat (`web_chat`) / Facebook (`chat_fanpage`) / Zalo (`zalo_oa`) | enum backend |
| Định danh (tuỳ chọn) | text **type=password**, label đổi theo kênh | ≤64 (phone) / ≤128; trống → `identifiers: {}` |
| Ngày nghiệp vụ | date, default hôm nay, trong vùng thu gọn | ISO `YYYY-MM-DD` |
| Ô soạn tin | textarea | 1–16.000 ký tự sau trim; disabled khi closed/pending |
| 3 gợi ý mở đầu | button, **chỉ điền vào bản nháp** | chỉ hiện khi chưa có tin & không pending |
| "Kiểm tra lại tin đã gửi" | button | dùng **cùng** `client_message_id` |
| "Bắt đầu cuộc trò chuyện mới" | button | đóng phiên cũ qua API **trước** khi bỏ chọn local |

**Frontend states**

| State | Hiển thị |
|---|---|
| Empty (chưa có phiên) | Form tạo phiên + 3 nhãn hành trình |
| Empty (chưa có tin) | "Cuộc trò chuyện bắt đầu từ bạn…" |
| Loading | spinner "Đang mở phiên tư vấn…" |
| **Long-running** | receipt `processing` (202) → "Đang gửi và chờ phản hồi…" + **khoá ô soạn** + giữ ID |
| Success | reply xuất hiện, mở lại ô soạn |
| Partial | tin khách đã lưu, chưa có reply → giữ tin + banner chờ |
| Failure dứt điểm | `failed` (502) → lỗi an toàn + "Tin khách vẫn được lưu" |
| Failure không dứt điểm | timeout/network → **giữ pending**, cho kiểm tra lại cùng ID |
| Interrupted | 409 → "Lượt xử lý đã bị gián đoạn. Không tự chạy lại giao dịch." |
| Mất ngữ cảnh | `runtime_session_unavailable` → "Backend đã khởi động lại… Kết thúc phiên này và tạo phiên mới." |
| Owner = queue | "Yêu cầu đang chờ nhân viên tiếp nhận. Bạn vẫn có thể nhắn thêm." |
| Owner = staff | "Nhân viên đã tiếp nhận và đang hỗ trợ bạn trong chính cuộc trò chuyện này." |
| Closed | "Cuộc trò chuyện đã kết thúc. Nội dung vẫn được lưu để bạn xem lại." + khoá ô gửi |
| Backend chưa cấu hình | 503 → lỗi rõ, **không** thay bằng hội thoại minh họa |

**Source-backed vs new**

| Phần | Trạng thái |
|---|---|
| Toàn bộ luồng chat, owner, idempotency, SSE | **Backed — EXISTING** |
| Thẻ sản phẩm có ảnh/giá có cấu trúc | ⚠️ **NEW** — `reply` là **plain text**, không structured card. **Không** tự parse text thành thẻ |
| Nút "xác nhận đơn" riêng | ⚠️ **NEW + rủi ro** — đặt đơn xảy ra **trong hội thoại** qua tool; không có endpoint confirm |

**Priority: P0.**

**Acceptance criteria**

- AC-01.1 Tạo phiên kênh `zalo_oa` + ngày hôm qua → 201, URL thành `/chat/<uuid>`, reload giữ đúng phiên.
- AC-01.2 Gửi 1 tin → nhận reply AI; `agent_message.in_reply_to == message.id`.
- AC-01.3 Gửi tin, **ngắt mạng trước response**, bấm "Kiểm tra lại" → request thứ hai dùng **đúng** ID cũ; `GET /messages` chỉ có **1** tin khách.
- AC-01.4 Reload khi đang pending → pending **vẫn còn** (localStorage), ô soạn vẫn khoá.
- AC-01.5 Backend trả `owner_type="staff"` → đổi tiêu đề "Nhân viên tư vấn" **và** success banner; **không** hiện trước khi backend xác nhận.
- AC-01.6 Nhập URL `/chat/<10 chữ số dạng SĐT>` → lỗi "Liên kết phiên chưa hợp lệ", **không** gọi API.
- AC-01.7 `API_CHAT_DB` không đặt → lỗi rõ, **không** render hội thoại giả.
- AC-01.8 Tin 16.001 ký tự → chặn ở client, không gửi.
- AC-01.9 Nội dung `<img src=x onerror=alert(1)>` → render thành text, không thực thi.
- AC-01.10 "Bắt đầu cuộc trò chuyện mới" khi phiên chưa đóng → gọi `POST /close` **trước**, chỉ clear local khi 2xx.

---

### M-02 · Staff Workspace — `/workspace`, `/workspace/:id` — **P0 MVP**

| Field | Nội dung |
|---|---|
| **Persona** | P1 |
| **Goal** | Giám sát AI, tìm phiên, đọc ngữ cảnh tiếp nối, tiếp nhận, nhắn, đóng |
| **Backed by** | 9 endpoint chat — **tất cả EXISTING** |
| **Permissions** | Chỉ nghiệp vụ: `assigned_staff_id == staff_id` mới gửi được tin |

**Interactions**

| Control | Chi tiết |
|---|---|
| 5 filter | Tất cả · AI đang tư vấn `(agent,active)` · Chờ tiếp nhận `(queue,active)` · Của tôi `(staff,active)`+staff_id · Đã kết thúc `(—,closed)` |
| Tìm kiếm | **Lọc cục bộ** trong danh sách đã tải, **không** search toàn DB |
| "Tải thêm" | chỉ khi trang đủ 50 dòng; dùng `before_id` |
| Chọn phiên | cập nhật URL; tải lại **toàn bộ** hội thoại/brief/profile |
| "Nhận phiên" | chỉ khi `handoff.status ∈ {queued, unknown}` và phiên chưa đóng |
| Ô soạn nhân viên | chỉ khi `!closed && owner_type=="staff" && assigned==staff_id` |
| "Kết thúc phiên" | vùng thu gọn, **bắt buộc tick checkbox**; disabled khi có pending |
| Mã nhân viên | popover, validate `safe_source_id` + không khoảng trắng + ≤128; caption nói rõ **không phải đăng nhập** |

**Vùng ngữ cảnh** — dải tiến trình **AI tư vấn → Chờ nhận → Nhân viên** + 3 tab:

| Tab | Nội dung | Nguồn |
|---|---|---|
| **Bàn giao** | Handoff brief 7 field ưu tiên + "Chi tiết bàn giao" + ticket & status | `staff_context.handoff.brief_snapshot` |
| **Hồ sơ** | Fact + giá trị format (₫ / m² / Có-Không) + hiệu lực `usable`/`stale`/`disputed` + nguồn + `stale_warnings` | `…memory.data.profile` |
| **Lịch sử** | Episode theo ngày/kênh + tóm tắt; giá đã báo gắn nhãn **"không phải giá hiện hành"**; việc cần tiếp nối | `…memory.data.{episodic,commerce}` |

**Frontend states**

| State | Hiển thị |
|---|---|
| Empty inbox | "Chưa có phiên phù hợp" + nút mở trang khách |
| Chưa chọn phiên | "Tiếp nhận đúng ngữ cảnh — Chọn một hội thoại…" |
| Lỗi tải danh sách | **giữ cache cùng filter+staff_id** + "Danh sách đã tải trước đó; trạng thái có thể đã cũ." |
| Memory 4 trạng thái | 4 thông điệp khác nhau |
| Chỉ quan sát | "Đang quan sát AI tư vấn. Xem phiên không đồng nghĩa nhận quyền trả lời." |
| Người khác phụ trách | "Phiên do nhân viên khác phụ trách; bạn đang xem lịch sử." |
| Handoff `unknown` | **warning** "Kết quả ticket bên ngoài chưa chắc chắn. Nhận phiên chỉ chuyển quyền hỗ trợ trong hệ thống này." |
| Accept thất bại 409 | "Một nhân viên khác đã nhận phiên này." + refresh |
| Staff send pending | "Tin đang chờ xác nhận. Không tạo mã gửi mới khi kiểm tra lại." |

**Source-backed vs new**

| Phần | Trạng thái |
|---|---|
| Inbox, lịch sử, staff context, accept, staff send, close | **Backed — EXISTING** |
| ✨ **Hàng chờ có case thật** | **Backed** — agent nay tự công bố case (`_handoff_notice`) |
| **Call Brief riêng** (khác Handoff Brief) | ⚠️ **NEW** — cần [P-02](05_API_INTEGRATION_SPEC.md#p-02) |
| Ghi outcome khi đóng | ⚠️ **NEW** — cần [P-04](05_API_INTEGRATION_SPEC.md#p-04) |
| Phân biệt `resolved` vs `self_identified` | ⚠️ **BLOCKED** — API không phơi `reason` → [R-07](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-07) |
| Feedback gắn vào lượt | ⚠️ **NEW** — không có backend. **Không dựng** |

**Priority: P0** — màn chính để demo.

**Acceptance criteria**

- AC-02.1 Mở `/workspace` khi DB rỗng → empty state, không crash, **không** dữ liệu minh họa.
- AC-02.2 Tạo phiên ở `/chat` (tab khác) → trong ≤5 s, phiên xuất hiện trong inbox.
- AC-02.3 Chọn phiên → hội thoại + 3 tab đổi **đồng thời**; không giữ panel khách trước.
- AC-02.4 `owner_type="agent"` → **không có** ô soạn tin trong DOM, có caption "chỉ quan sát".
- AC-02.5 ✨ Chạy kịch bản khách nói *"cho em gặp nhân viên"* → sau khi agent gọi `handoff_transfer` thành công, phiên xuất hiện trong filter "Chờ tiếp nhận" với `handoff_status="queued"`.
- AC-02.6 Accept → `owner_type` thành `staff`, ô soạn xuất hiện.
- AC-02.7 Hai tab browser cùng accept một handoff → một 200, một 409 + refresh.
- AC-02.8 Accept lại bằng **cùng** `staff_id` → 200 idempotent, không báo lỗi.
- AC-02.9 Gửi tin khi chưa accept → "Bạn chưa được phân công phiên này…" (409).
- AC-02.10 `memory.status="error"` → **"không coi là khách chưa có lịch sử"**, không hiện hồ sơ rỗng.
- AC-02.11 `identity_status="ambiguous"` → **không** render hồ sơ/lịch sử ứng viên nào.
- AC-02.12 Fact `status="stale"` → "Cần xác nhận lại"; `disputed` → "Khách đã phủ nhận".
- AC-02.13 `quotes_history` → nhãn "không phải giá hiện hành" trong cùng khối hiển thị.
- AC-02.14 `handoff_status="unknown"` → warning khác hẳn `queued`.
- AC-02.15 "Kết thúc phiên" không tick checkbox → nút disabled.
- AC-02.16 Ngắt backend → danh sách đã tải **vẫn hiện** + caption dữ liệu cũ; không trắng trang.
- AC-02.17 `staff_id = "nguyen van a"` (có khoảng trắng) → bị từ chối với thông điệp rõ.

---

### M-03 · Offline Recordings — `/recordings` — **P0 MVP**

| Field | Nội dung |
|---|---|
| **Persona** | P1 / P5 |
| **Backed by** | `POST /perception/audio` — **EXISTING** |

| Control | Validation |
|---|---|
| Chọn file | ≤**10 MiB** (chặn ở client **và** server); chỉ gửi khi bấm nút |
| "Cho phép nghe lại tệp" | checkbox **opt-in** + cảnh báo PII |
| Ngày nghiệp vụ / Kênh | date / Hotline·Web chat·Facebook·Zalo |
| Mã recording | tự sinh `audio-<hex>`, sửa được, qua `safe_source_id` |
| "Xử lý ghi âm" | disabled nếu chưa chọn file / quá lớn / backend chưa cấu hình |

**Outputs:** 5 tab — Transcript · Lượt thoại · Chuẩn hoá/ITN · Thực thể · Điểm chưa rõ.
Thành công hiện 3 mốc timing.

**Luật nội dung bắt buộc**

- Tab Lượt thoại: *"Vai trò chưa xác minh được giữ là `unknown`; **không suy ra từ thứ tự nói**."*
- Transcript: *"Speaker ID không xác minh vai trò khách/nhân viên."*
- **Không** hiển thị WER/CER/exact-match cho file upload thường.
- **Không** fabricate timestamp/confidence nếu backend không trả.

**Acceptance criteria**

- AC-03.1 Upload WAV hợp lệ → 200, 5 tab có dữ liệu, timing hiện 3 mốc.
- AC-03.2 Upload file 11 MiB → chặn ở client, **không** gửi request.
- AC-03.3 File text đổi tên `.wav` → 422 `invalid_audio` → thông điệp riêng.
- AC-03.4 Backend thiếu extra `audio` → 503 `asr_unavailable` → thông điệp riêng, **không** phải "lỗi mạng".
- AC-03.5 Không bật checkbox nghe lại → **không** render `<audio>`.
- AC-03.6 DevTools xác nhận `filename="uploaded-audio"`, không có tên gốc.
- AC-03.7 Đổi file sau khi có kết quả → panel kết quả reset về empty.
- AC-03.8 Mọi `turn.role == "unknown"` hiển thị nguyên trạng, không đổi thành "Khách"/"Nhân viên".

---

### M-04 · Insights & Demo — `/insights` — **P0 MVP**

| Field | Nội dung |
|---|---|
| **Persona** | P3 |
| **Goal** | Trình bày **ba nguồn tách biệt**: vận hành thật · báo cáo đã chấm · giả định kinh doanh |
| **Backed by** | `GET /conversations?limit=100` — EXISTING; report là **client-side thuần** |

| Tab | Nội dung |
|---|---|
| **Vận hành** | 4 thẻ: AI đang tư vấn / Chờ tiếp nhận / Nhân viên đang xử lý / Phiên đã kết thúc. Refresh 5 s. Caption bắt buộc: *"N phiên mới nhất đã tải… **Không phải số liệu toàn doanh nghiệp**"* + *"Kết thúc phiên không đồng nghĩa chốt đơn."* |
| **Báo cáo BTC** | Upload JSON ≤**2 MiB** do `evals/reference_eval.py` sinh. Bảng 5 chỉ số whitelist + Δ. Thiếu `baseline` → warning |
| **Tác động kinh doanh** | 6 input giả định + bảng giờ + độ nhạy ±10 điểm % / ∓1 phút. Nhãn **"MÔ HÌNH ƯỚC LƯỢNG"** |
| **Kịch bản demo** | 4 bước hướng dẫn thao tác (không phải kết quả hệ thống) |

**Công thức phải port nguyên văn** (`apps/contact_center/insights.py`):

```ts
// Validate: mọi giá trị finite, ≥0, không phải boolean; autonomous_pct ≤ 100
before   = monthly_volume * baseline_minutes / 60
after    = monthly_volume * (1 - autonomous_pct / 100) * assisted_minutes / 60
capacity = before - after
net      = capacity * hourly_cost - monthly_ai_cost
```

**Whitelist metric** — **chỉ** 5 dòng, mỗi giá trị finite, ≥0, ≤100 nếu phần trăm:

| Nhãn | Key | Hướng tốt |
|---|---|---|
| Hỏi lại không cần thiết · RQR (%) | `repeat_question_rate` | ↓ |
| Tiếp nối ngữ cảnh · CCR (%) | `context_carryover_rate` | ↑ |
| Hoàn thành nhiệm vụ · TSR (%) | `task_success_rate` | ↑ |
| Sai giá / ưu đãi · HR (%) | `hallucination_rate.price_promo_only` | ↓ |
| Lượt thoại trung bình / cuộc | `avg_turns_per_call` | (giá trị) |

> ❗ **Không render text tự do từ file upload.** `examples` và `failures[].reasons` chứa nội
> dung hội thoại — Streamlit **không** render chúng. Website cũng không.

**Acceptance criteria**

- AC-04.1 Chưa upload → empty state, **không** số liệu minh họa.
- AC-04.2 Upload `evals/runs/report.json` thật → bảng hiện **system** RQR 0.0 · CCR 100.0 · TSR 85.7 · HR 0.0 · 3 lượt, **và baseline** RQR 100.0 · CCR 4.8 · TSR 85.7 · HR 38.5.
- AC-04.3 Cột "Chênh lệch" tính đúng: RQR −100.0, CCR +95.2, TSR 0.0, HR −38.5.
- AC-04.4 Upload JSON không có `baseline` → cột Baseline rỗng + warning về không-memory.
- AC-04.5 Upload JSON có `task_success_rate.value = 150` → từ chối (>100).
- AC-04.6 Upload JSON có `Infinity`/`NaN` → từ chối.
- AC-04.7 File 3 MiB → "Báo cáo vượt giới hạn 2 MiB".
- AC-04.8 `autonomous_pct = 101` → input chặn ở max 100.
- AC-04.9 `net_capacity_value < 0` → hiện số âm + "Số âm cho thấy giả định hiện tại chưa tạo giá trị ròng."
- AC-04.10 4 thẻ vận hành cập nhật trong ≤6 s sau khi tạo phiên mới.

---

### M-05 · ✨ Duyệt proposal C.5 — `/insights/proposals` — **P1**

| Field | Nội dung |
|---|---|
| **Persona** | P4 |
| **Goal** | Đọc đề xuất LLM rút ra, approve/reject **có ghi lý do** |
| **Backed by** | `GET /improvement/status` · `GET /proposals` · `GET /proposals/{id}` · `POST /proposals/{id}/review` — **EXISTING** |
| **Permissions** | Không có. `reviewer_id` là nhãn tự khai |

| Control | Validation |
|---|---|
| Filter trạng thái | `pending` / `approved` / `rejected` / tất cả |
| Danh sách proposal | id, intent, situation, status, created_at |
| Chi tiết | draft + rationale + feedback gốc (có `run_id`) |
| `reviewer_id` | 1–80 ký tự, **điền sẵn** từ `status.default_reviewer` nhưng **sửa được** |
| `reason` | 1–1000 ký tự, **bắt buộc** |
| Approve / Reject | 2 nút riêng, cần `reason` |

**Frontend states**

| State | Hiển thị |
|---|---|
| `improvement_not_configured` (503) | "Backend chưa cấu hình kho proposal C5." — **không** hiện danh sách giả |
| Danh sách rỗng | "Chưa có proposal nào chờ duyệt." |
| `proposal_review_conflict` (409) | "Proposal đã được xử lý ở nơi khác. Tải lại danh sách rồi thử lại." + auto refresh |
| `proposal_not_found` (404) | "Không tìm thấy proposal." |
| Sau approve | proposal chuyển `approved`; **phải nói rõ**: *"Exemplar chỉ có hiệu lực sau khi được gom vào release và backend khởi động lại."* |

**Luật nội dung bắt buộc**

- `default_reviewer` đến từ **tài khoản OS của server**, không phải người dùng web → UI **không** được trình bày như danh tính đã xác thực.
- **Không** có nút "sửa release" hay "xoá release" — DB trigger chặn.
- Rollback = **activate release khác**, không phải sửa release cũ. Hiện chỉ làm được qua CLI → website **không** dựng nút rollback trong P1.
- **Phải** hiện cảnh báo trung thực: *"Thí nghiệm 65 kịch bản chưa cho thấy cải thiện TSR"* (nguồn: `docs/ARCHITECTURE.md §11`).

**Source-backed vs new**

| Phần | Trạng thái |
|---|---|
| Xem + duyệt proposal | **Backed — EXISTING** |
| Tạo release / activate / rollback | ⚠️ **NEW** — chỉ có CLI, không có HTTP route |
| Nút chạy `POST /c5-demo` | **Backed nhưng rủi ro** → [Q-04](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-04) |

**Priority: P1** — backend đã đủ, nhưng không cần cho demo cốt lõi.

**Acceptance criteria**

- AC-05.1 `API_IMPROVEMENT_DB` không đặt → 503, thông điệp rõ, **không** danh sách giả.
- AC-05.2 `GET /proposals?status=pending` → chỉ proposal pending.
- AC-05.3 `?status=xyz` → 422, UI hiện lỗi validation.
- AC-05.4 Approve không điền `reason` → nút disabled.
- AC-05.5 Approve một proposal đã approved ở tab khác → 409 + refresh danh sách.
- AC-05.6 `proposal_id` dạng SĐT → 404 (không phải 422).
- AC-05.7 Sau approve → hiện dòng giải thích phải gom release + restart mới có hiệu lực.
- AC-05.8 **Không** có nút sửa/xoá release ở bất kỳ đâu.

---

### M-06 · Những module KHÔNG làm

| Đề xuất | Lý do loại |
|---|---|
| Realtime voice / dialer / barge-in | `docs/ARCHITECTURE.md §11`: "chưa làm". Không telephony, không streaming |
| Trang catalog / đơn hàng / khách hàng | Commerce là mock; MCP không kiểm owner phía server |
| Dashboard doanh thu / tỷ lệ chốt | **Không có dữ liệu outcome/revenue** |
| Nút chạy `run_eval.py` / `run_simulator.py` | Tốn LLM thật, chạy phút–giờ |
| Trang quản lý user/role | Không có auth |
| Hiển thị `rejected_calls` như lịch sử tool | Cố ý ngoài trace; grader BTC sẽ đọc sai |
| Typewriter effect | Không có streaming |
| Nút sửa/xoá release C.5 | DB trigger chặn |

---

## 4. Use cases ưu tiên

| ID | Use case | Module | Priority | Rationale |
|---|---|---|---|---|
| UC-01 | Khách liên hệ lần đầu, được tư vấn theo diện tích + ngân sách | M-01 | **P0** | Luồng cốt lõi |
| UC-02 | Khách liên hệ **lần hai**, đổi kênh, agent tiếp nối không hỏi lại | M-01 + M-02 | **P0** | **Giá trị cốt lõi.** Đo được: RQR 100→0, CCR 4.8→100 |
| UC-03 | Nhân viên giám sát AI mà không can thiệp | M-02 | **P0** | `owner_type="agent"` |
| UC-04 | Nhân viên đọc hồ sơ + lịch sử + giá đã báo | M-02 | **P0** | `staff_context` giàu dữ liệu |
| UC-05 | ✨ Khách xin gặp người → agent bàn giao → nhân viên nhận và nhắn tiếp | M-02 + M-01 | **P0** | **Nay chạy thật end-to-end** |
| UC-06 | Phân tích ghi âm offline | M-03 | **P0** | Backend đủ |
| UC-07 | Trình bày baseline vs hệ thống | M-04 | **P0** | Report có baseline |
| UC-08 | Đóng phiên có xác nhận, lịch sử giữ nguyên | M-01 + M-02 | **P0** | `POST /close` |
| UC-09 | Phục hồi an toàn sau khi backend restart | M-01 + M-02 | **P0** | **Bắt buộc** vì `InMemorySaver` |
| UC-10 | Hai nhân viên tranh nhau một handoff | M-02 | **P1** | Accept nguyên tử |
| UC-11 | ✨ Duyệt proposal C.5 | M-05 | **P1** | 5 endpoint đã có |
| UC-12 | Nhân viên xem Call Brief trước lượt đầu | M-02 | **P1** | Cần [P-02](05_API_INTEGRATION_SPEC.md#p-02) |
| UC-13 | Ghi outcome khi đóng phiên | M-02 | **P2** | Cần [P-04](05_API_INTEGRATION_SPEC.md#p-04) |
| UC-14 | Tra chính sách thủ công | — | **P2** | Cần adapter + kiểm lọc access |

---

## 5. Phạm vi MVP vs mở rộng

### P0 MVP

```
/chat + /chat/:id        → M-01
/workspace + /:id        → M-02
/recordings              → M-03
/insights                → M-04
404 / error boundary
```

**Definition of done của MVP:** một người có thể, **không cần Streamlit**, chạy trọn kịch bản
3 cuộc của `README.md §4`:

1. Cuộc 1: khách hỏi lần đầu → được tư vấn, báo giá + KM → hẹn "để hỏi người nhà" → đóng phiên
2. Cuộc 2 (cùng SĐT): hệ thống nhận diện → agent **mở đầu bằng xác nhận tiếp nối, không hỏi lại** → chốt đơn
3. Cuộc 3: khách đổi size / hỏi vận đơn → hệ thống biết đơn nào

Cộng: workspace thấy hồ sơ + lịch sử + giá đã báo; upload một ghi âm; nạp một report.

### P1

| # | Việc | Lý do |
|---|---|---|
| 1 | M-05 duyệt proposal C.5 | 5 endpoint đã có |
| 2 | `GET /healthz` + banner trạng thái backend | Hiện không phân biệt "chết" vs "chưa cấu hình" |
| 3 | Call Brief riêng ([P-02](05_API_INTEGRATION_SPEC.md#p-02)) | `README.md` coi là yêu cầu cốt lõi |
| 4 | Đổi polling → SSE toàn phần | Giảm tải cho 1 worker |
| 5 | A11y pass đầy đủ | — |

### P2

Ghi outcome · memory observability · tra chính sách · i18n · dark mode · tắt/xoá Streamlit.

### Không bao giờ (trừ khi phạm vi đổi hẳn)

Voice realtime · catalog/order HTTP API · dashboard doanh thu · trigger eval từ web ·
tự chấm metric trong browser · sửa release C.5.
