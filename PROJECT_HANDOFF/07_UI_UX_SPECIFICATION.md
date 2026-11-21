# 07 · UI / UX Specification

← [06_WEB_PRODUCT_REQUIREMENTS.md](06_WEB_PRODUCT_REQUIREMENTS.md) · Tiếp: [08_TECH_STACK_AND_DEPLOYMENT.md](08_TECH_STACK_AND_DEPLOYMENT.md)

> Toàn bộ là **PROPOSED**. Nhưng **design token, nhãn tiếng Việt và luật trạng thái đều lấy từ
> code đang chạy** — `apps/contact_center/{theme,components,state,telesale,customer,audio,presenter,insights}.py`
> và `.streamlit/config.toml`. Đừng thiết kế lại từ đầu.
>
> ✅ **`theme.py`, `components.py`, `state.py` KHÔNG đổi** kể từ bản phân tích 2026-11-17 —
> các luật dưới đây đã được kiểm lại và vẫn đúng.

---

## 1. Nguyên tắc thiết kế

1. **Đây là công cụ làm việc, không phải landing page.** Không hero, không gradient quảng cáo,
   không thẻ KPI không phục vụ công việc.
2. **Hai không gian tách biệt tuyệt đối.** Màn khách không có menu nhân viên, không cấu hình
   kỹ thuật, không địa chỉ backend.
3. **Information-dense nhưng đọc được.** Nền trung tính sáng, panel trắng, chữ slate tương phản
   cao, **một** màu nhấn xanh cho hành động chính.
4. **Nhãn nghiệp vụ, không nhãn kỹ thuật.** "Cuộc hội thoại", "Khách quay lại", "Giá đã báo".
   `session_id`, tool call, token map, JSON **không** chiếm giao diện mặc định.
5. **Không bao giờ bịa trạng thái.** Chỉ hiện "Đang chờ tiếp nhận" sau khi backend xác nhận
   `queued`; chỉ hiện "Nhân viên đã tiếp nhận" sau `accepted`.
6. **Không fallback sang dữ liệu minh họa khi backend lỗi.** Thà empty state thật còn hơn số
   liệu giả. Code hiện tại thực thi luật này ở **mọi** trang.

---

## 2. Design tokens (`theme.py` + `.streamlit/config.toml`)

```css
:root {
  /* Nền & bề mặt */
  --app-bg:        #f4f7fb;   /* config.toml ghi #F6F8FB — chọn một, xem ghi chú */
  --surface:       #ffffff;
  --surface-soft:  #eef4ff;
  --border:        #dce4ee;

  /* Chữ */
  --fg:            #172334;
  --muted:         #52627a;
  --muted-2:       #68778c;

  /* Thương hiệu */
  --accent:        #2563eb;   /* primaryColor của Streamlit */
  --accent-strong: #1d4ed8;
  --logo-bg:       #3974f5;
  --navy:          #13233b;   /* header nội bộ */
  --navy-active:   #2b4263;
  --navy-link:     #dce7f6;

  /* Trạng thái */
  --green:  #067647;  --green-bg:  #e8f6ee;  --green-border: #d1eadd;
  --amber:  #96540d;  --amber-bg:  #fff3df;
  --red:    #b42318;  --red-bg:    #feeceb;
  --blue-bg:#eaf1ff;
  --gray-bg:#edf1f6;  --gray-fg:   #46576d;

  /* Hình khối */
  --radius:          14px;
  --radius-sm:       10px;
  --radius-chip:     6px;
  --radius-customer: 20px;
  --shadow-customer: 0 12px 40px #17233408;

  /* Chữ & nhịp */
  --font: 'Segoe UI', Arial, sans-serif;
  --max-width:          1660px;   /* workspace */
  --max-width-customer:  880px;
  --tap-target:           44px;
  --space-unit:            8px;
}
```

| Vai trò | Giá trị |
|---|---|
| h1 | `1.85rem`, weight 750, letter-spacing `-0.045rem` |
| h2 | `1.25rem`, letter-spacing `-0.02rem` |
| h3 | `1.05rem` |
| body | `0.95rem`, line-height 1.6–1.65 |
| caption | `0.85rem`, màu `--muted` |
| eyebrow | `0.72rem`, weight 750, letter-spacing `0.11rem`, UPPERCASE, màu accent |
| section label | `0.73rem`, weight 750, letter-spacing `0.075rem`, màu muted |
| badge | `0.75rem`, weight 650, padding `.3rem .62rem`, radius 6px |
| stat value | `1.65rem`, weight 750, **`font-variant-numeric: tabular-nums`** |
| Nhịp khoảng cách | **8 px** |

> ⚠️ `--app-bg` lệch giữa `theme.py` (`#f4f7fb`) và `.streamlit/config.toml` (`#F6F8FB`).
> Khác biệt nhỏ; chọn **một** và ghi vào token file. Khuyến nghị `#f4f7fb`.

---

## 3. Component inventory

> **"Port"** = dịch logic/nhãn từ file nguồn, không thiết kế lại.

| # | Component | Luật quan trọng | Nguồn |
|---|---|---|---|
| C-01 | `<AppShell>` | Header navy `--navy`, radius 16px. Logo chữ "S" 36×36. Link "Hội thoại", "Hiệu quả & demo". Popover mã nhân viên. **Chỉ** cho không gian nhân viên | `streamlit_app.py`, `theme.py` |
| C-02 | `<CustomerShell>` | Thương hiệu riêng, `max-width: 880px`, **không** header nội bộ, radius 20px + shadow mềm | `customer.py`, `theme.py` |
| C-03 | `<StatusBadge>` | **Tính nhãn từ dữ liệu, không nhận nhãn làm prop.** Logic ở §4.1 | `components.py` |
| C-04 | `<ChatBubble>` | 3 biến thể. Nhãn "Khách hàng"/"Bạn" · "Trợ lý AI" · "Nhân viên tư vấn". Avatar "KH"/"AI"/"NV". `white-space: pre-wrap`, `overflow-wrap: anywhere`. **Escape HTML** | `components.py` |
| C-05 | `<EmptyState>` | Mark chữ "S" 48×48, `max-width: 460px`, căn giữa | `components.py` |
| C-06 | `<PageHeader>` | Badge nguồn mặc định "DỮ LIỆU BACKEND"; trang audio dùng "API"/"CHỈ XEM" | `components.py` |
| C-07 | `<JourneyStrip>` | 3 bước **AI tư vấn → Chờ nhận → Nhân viên**; `done` xanh lá, `active` xanh dương, còn lại xám | `telesale.py`, `theme.py` |
| C-08 | `<BriefPanel>` | 7 key ưu tiên theo **đúng thứ tự**, còn lại vào "Chi tiết bàn giao". Rỗng → "Chưa có brief được công bố từ agent. **Không tự dựng lại từ trace.**" Border-left 3px accent | `components.py` |
| C-09 | `<ProfileFactList>` | Format `*_vnd` → `1.234.000 ₫` (dấu **chấm**); bool → "Có"/"Không"; `room_area_m2` → `25 m²`. 3 nhãn hiệu lực. Nguồn trong expander | `telesale.py` |
| C-10 | `<EpisodeTimeline>` | Card có viền, caption `ngày · kênh`, tóm tắt; rỗng → "Chưa có tóm tắt hoàn thành." | `telesale.py` |
| C-11 | `<QuoteHistoryList>` | **Bắt buộc** heading "Giá đã báo · không phải giá hiện hành" | `telesale.py` |
| C-12 | `<ConversationList>` | Nhãn `Khách {customer_ref}` hoặc `Khách mới · {id[:6]}`. Badge + kênh + giờ `HH:MM · DD/MM` + preview 1 dòng ellipsis | `components.py`, `telesale.py` |
| C-13 | `<Composer>` | Khoá khi closed/pending. **Bản nháp phải giữ qua re-render** | `telesale.py`, `customer.py` |
| C-14 | `<PendingNotice>` | "Tin đang chờ xác nhận. **Không tạo mã gửi mới khi kiểm tra lại.**" + nút "Kiểm tra lại tin đã gửi" | `telesale.py` |
| C-15 | `<ErrorBanner>` | Map **37 mã** → thông điệp tiếng Việt cố định. **Không** hiện message tự do của server | `client.py` |
| C-16 | `<StatGrid>` | Grid 4 cột, `tabular-nums`, caption nguồn + chu kỳ cập nhật | `presenter.py`, `theme.py` |
| C-17 | `<ReportTable>` | 5 dòng whitelist + Δ. Caption: "Chênh lệch = hệ thống − baseline; % có đơn vị **điểm %**" | `presenter.py`, `insights.py` |
| C-18 | `<AssumptionForm>` | 6 input số + nhãn "MÔ HÌNH ƯỚC LƯỢNG" + độ nhạy ±10 điểm % / ∓1 phút | `presenter.py` |
| C-19 | `<AudioUploader>` | Fingerprint SHA-256 của bytes để reset kết quả khi đổi file. Checkbox nghe lại **opt-in**. Gửi `filename="uploaded-audio"` | `audio.py` |
| C-20 | `<PerceptionTabs>` | 5 tab: Transcript · Lượt thoại · Chuẩn hoá/ITN · Thực thể · Điểm chưa rõ | `audio.py` |
| C-21 | `<TurnCard>` | Caption `start–end s · speaker_id · role · turn_id`; perception trong expander | `audio.py` |
| C-22 | `<ConfirmCollapse>` | **Checkbox xác nhận bắt buộc** trước khi nút enable | `telesale.py` |
| C-23 | `<StaffIdPopover>` | Validate `safe_source_id` + không khoảng trắng + ≤128. Caption: *"Mã ghi nhận người nhận/gửi tin, **không phải đăng nhập**. Hệ thống chưa có auth."* | `streamlit_app.py` |
| C-24 | `<ScrollableHistory>` | Workspace 430 px, khách 420 px. Hiện 80 tin cuối; nút "Xem lịch sử trước đó" +80 | `telesale.py`, `customer.py` |
| **C-25** ✨ | `<ProposalList>` | id · intent · situation · status badge · created_at. Filter theo `status`. Rỗng → "Chưa có proposal nào chờ duyệt." | `presenter.py` (tab Proposal) |
| **C-26** ✨ | `<ProposalReviewForm>` | `reviewer_id` **điền sẵn từ `status.default_reviewer` nhưng sửa được** + caption nói rõ đó là user của **server**; `reason` **bắt buộc** 1–1000; 2 nút Approve/Reject | `api/improvement.py` |
| **C-27** ✨ | `<C5DemoPanel>` | ⚠️ Chỉ hiện khi `demo_enabled == true`. **Phải** cảnh báo trước khi bấm: gọi LLM thật, tới ~20 phút, không huỷ được | `presenter.py`, `api/improvement.py` |

---

## 4. Luật trạng thái — **port nguyên văn**

### 4.1. Badge trạng thái phiên (`components.py`)

```ts
function statusLabel(c: Conversation): string {
  if (c.status === "closed") return "Đã kết thúc";
  if (c.owner_type === "queue")
    return c.handoff_status === "unknown" ? "Cần xác minh bàn giao" : "Chờ tiếp nhận";
  return c.owner_type === "staff" ? "Nhân viên hỗ trợ" : "AI đang tư vấn";
}

function statusTone(c: Conversation): "gray" | "blue" | "amber" | "green" {
  if (c.status === "closed") return "gray";
  return ({ agent: "blue", queue: "amber", staff: "green" } as const)[c.owner_type] ?? "gray";
}
```

| Điều kiện backend | Nhãn | Tone |
|---|---|---|
| `status = closed` | Đã kết thúc | gray |
| `owner_type = agent` | AI đang tư vấn | blue |
| `owner_type = queue` | Chờ tiếp nhận | amber |
| `owner_type = queue` **và** `handoff_status = unknown` | **Cần xác minh bàn giao** | amber |
| `owner_type = staff` | Nhân viên hỗ trợ | green |

> ⚠️ `status = closed` **thắng** mọi `owner_type`. Kiểm nó **trước**.

<a id="42-giải-phóng-tin-đang-pending"></a>

### 4.2. Giải phóng tin đang pending (`state.py`) — **luật quan trọng nhất**

```ts
function receiptFinal(res: ApiResult): boolean {
  const d = res.data;
  if (!d || typeof d.message !== "object" || d.message === null) return false;
  const s = d.status, code = res.statusCode;
  if (["completed", "queued", "staff_owned", "closed"].includes(s))
    return code !== null && code >= 200 && code < 300;
  if (s === "failed")      return code === 502;
  if (s === "interrupted") return code === 409;
  return false;   // processing, hoặc bất kỳ tổ hợp không nhất quán
}
```

**Nếu `receiptFinal === false` → GIỮ pending với CÙNG `client_message_id`.**
Tạo ID mới ở đây sẽ sinh lượt agent thứ hai, có thể tạo đơn hàng thứ hai —
và `order_create` ở backend **không có** idempotency key.

Khách cũng có thể giải phóng pending bằng cách khác (`customer.py`): nếu lịch sử đã có tin với
`client_message_id` đó **và** có tin khác với `in_reply_to === tin.id`.

### 4.3. Validate response (`client.py`) — chống nhận dữ liệu của phiên khác

| Endpoint | Kiểm tra bắt buộc |
|---|---|
| `GET /conversations/{id}` | `data.id === conversationId` → sai thì `malformed_response` |
| `GET .../messages` | mỗi row: `conversation_id` khớp, `sequence` là int (**không phải bool**), `id`/`content` là string, `sender_type ∈ {customer, agent, staff}` |
| `POST .../messages` | `status ∈ _RECEIPT_STATUSES` **và** HTTP code nhất quán **và** `message.conversation_id` khớp **và** `message.client_message_id` khớp payload. Có `agent_message` → `status` phải `completed` **và** `in_reply_to === message.id` |
| `GET /staff/.../context` | `data.conversation.id === conversationId` |
| `POST /perception/audio` | parse theo schema `AudioResponse` |
| ✨ `GET /improvement/status` | `scene_turns` là array **và** `demo_enabled` là boolean |
| ✨ `POST /improvement/c5-demo` | `orders` array **và** `proposal_ids` array **và** `run_id` string |
| ✨ `GET /improvement/proposals` | `proposals` là array |
| ✨ `GET/POST /improvement/proposals/{id}…` | `proposal` là object |
| list endpoints | field bao ngoài phải là array |

Thông điệp cho `malformed_response`:
*"Phản hồi chưa đúng dữ liệu của phiên. **Không tự gửi lại bằng mã tin mới.**"* — `retryable = true`.

> Python dùng `isinstance(x, bool)` để loại bool khỏi int. TypeScript **phải** dùng
> `Number.isInteger()` thay vì `typeof === "number"`.

### 4.4. Retryable vs không (`client.py`)

| Tình huống | `retryable` | Hành động |
|---|---|---|
| Timeout | **true** | Giữ pending. "Hết thời gian chờ. **Kiểm tra lại cùng tin để tránh tạo giao dịch trùng.**" |
| Network error | **true** | Giữ pending. "Mất kết nối backend. Lịch sử đã tải và tin đang soạn **được giữ lại**." |
| Body không parse được JSON | **true** | `malformed_response` |
| HTTP ≥500 **và không** có receipt hợp lệ | **true** | |
| HTTP 408 / 429 **và không** có receipt | **true** | |
| HTTP 4xx **có** receipt hợp lệ | **false** | Thất bại dứt điểm |

---

## 5. Đặc tả từng trang

### 5.1. `/chat` — Khách, chưa có phiên

```
┌──────────────────────────────────────────── max-width 880px ─┐
│ [S] SudoCode                                                  │
│     Tư vấn mua hàng & chăm sóc khách hàng                      │
│ TRANG MÔ PHỎNG KHÁCH HÀNG                     ← eyebrow        │
│                                                                │
│ BẮT ĐẦU TƯ VẤN                                                 │
│ ## Mình có thể hỗ trợ gì cho bạn?                              │
│                                                                │
│ [Tư vấn sản phẩm] [Theo dõi đơn hàng] [Hỗ trợ sau mua]        │
│                                                                │
│ ┌─ card, radius 20 ───────────────────────────────────────┐   │
│ │ Kênh liên hệ mô phỏng          [Web chat        ▾]      │   │
│ │ Số điện thoại (không bắt buộc) [••••••••••      ]       │   │
│ │   ⓘ Chỉ dùng định danh được phép, không đưa thông tin   │   │
│ │     cá nhân lên URL.                                     │   │
│ │ ▸ Ngày liên hệ cho kịch bản demo                         │   │
│ │ [          Bắt đầu trò chuyện (primary)           ]      │   │
│ └──────────────────────────────────────────────────────────┘   │
│ Hội thoại được đồng bộ giữa bạn và nhân viên ·                 │
│ Không phải dịch vụ gọi thoại trực tiếp          ← footer       │
└────────────────────────────────────────────────────────────────┘
```

Label ô định danh **đổi theo kênh**: `web_chat` → "Số điện thoại", `chat_fanpage` →
"Facebook ID", `zalo_oa` → "Zalo ID". Ô luôn `type=password`.

### 5.2. `/chat/:id` — Khách, đang trò chuyện

```
┌──────────────────────── max-width 880px, radius 20, shadow ──┐
│ ## Trợ lý tư vấn            [AI đang tư vấn]  ← C-03         │
│ Web chat                                                      │
│ ⓘ Bạn đang trao đổi với AI. Khi có nhân viên tiếp nhận,      │
│   giao diện sẽ thông báo rõ.                                  │
│ ┌─ history, h=420, autoscroll ────────────────────────────┐   │
│ │                        [Bạn 09:12]                       │   │
│ │           ┌───────────────────────────────┐ [KH]         │   │
│ │           │ Mình cần máy lọc ...          │  ← accent    │   │
│ │           └───────────────────────────────┘    phải      │   │
│ │ [AI] Trợ lý AI 09:12                                      │   │
│ │  ┌───────────────────────────────────────┐ ← xám, trái   │   │
│ │  │ Dạ, với phòng 25m2 em gợi ý ...       │               │   │
│ │  └───────────────────────────────────────┘               │   │
│ └──────────────────────────────────────────────────────────┘   │
│ ┌ Tin nhắn của bạn ─────────────────────────────── 16000 ─┐   │
│ └──────────────────────────────────────────────────────────┘   │
│ [              Gửi tin nhắn (primary)                   ]      │
│ [+ Bắt đầu cuộc trò chuyện mới]                                │
└────────────────────────────────────────────────────────────────┘
```

Tiêu đề đổi theo owner: `staff` → "**Nhân viên tư vấn**", còn lại → "Trợ lý tư vấn".

| `owner_type` / `status` | Banner |
|---|---|
| `closed` | ⓘ "Cuộc trò chuyện đã kết thúc. Nội dung vẫn được lưu để bạn xem lại." |
| `queue` | ⓘ "Yêu cầu đang chờ nhân viên tiếp nhận. Bạn vẫn có thể nhắn thêm thông tin." |
| `staff` | ✓ "Nhân viên đã tiếp nhận và đang hỗ trợ bạn trong chính cuộc trò chuyện này." |
| `agent` | caption "Bạn đang trao đổi với AI. Khi có nhân viên tiếp nhận, giao diện sẽ thông báo rõ." |

### 5.3. `/workspace` — 3 vùng, tỷ lệ `0.95 : 2.1 : 1.1`

```
┌─ header navy: [S] SudoCode AI TELESALE WORKSPACE · Hội thoại · Hiệu quả & demo · [sale-01] ─┐
│ Không gian nội bộ · Theo dõi AI, tiếp nhận đúng ngữ cảnh, hỗ trợ khách xuyên suốt.          │
│ # Trung tâm hội thoại                                            [DỮ LIỆU BACKEND]           │
│ ( ) Tất cả  ( ) AI đang tư vấn  (•) Chờ tiếp nhận  ( ) Của tôi  ( ) Đã kết thúc              │
│ [ Tìm theo khách hoặc nội dung tin gần nhất…                                        ]        │
│ ┌─ 0.95fr ───────────┬─ 2.1fr ──────────────────────┬─ 1.1fr ───────────────────┐           │
│ │ DANH SÁCH HỘI THOẠI│ ### Khách C0XX               │ NGỮ CẢNH TIẾP NỐI          │           │
│ │ 3 phiên đã tải ·   │ [Chờ tiếp nhận]              │ [AI tư vấn][Chờ nhận][NV]  │           │
│ │ tự cập nhật 3 giây │ Web chat · 09:12 · 19/11     │ ┌Bàn giao│Hồ sơ│Lịch sử┐   │           │
│ │ ┌────────────────┐ │ · Chưa có nhân viên nhận     │ │ Lý do chuyển nhân viên │ │           │
│ │ │Khách C0XX      │ │ ┌ history h=430 ──────────┐  │ │ Khách muốn trao đổi... │ │           │
│ │ │[Chờ tiếp nhận] │ │ │ [KH] Khách hàng 09:12   │  │ │ AI đã trao đổi         │ │           │
│ │ │Web chat·09:21  │ │ │ cho em gặp nhân viên    │  │ │ Giá đã báo · lịch sử   │ │           │
│ │ │cho em gặp...   │ │ └─────────────────────────┘  │ │ 4.290.000 ₫            │ │           │
│ │ └────────────────┘ │ ⓘ Khách đang chờ. Đọc brief │ │ ▸ Chi tiết bàn giao    │ │           │
│ │ [Tải thêm]         │   bên cạnh rồi nhận phiên.   │ │ Ticket: TCK-0000·queued │ │          │
│ │                    │ [ Nhận phiên (primary) ]     │ └────────────────────────┘ │           │
│ │                    │ ▸ Kết thúc phiên             │                            │           │
│ │                    │ ▸ Thông tin phiên            │                            │           │
│ └────────────────────┴──────────────────────────────┴────────────────────────────┘           │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

Caption phần giữa theo quyền:

| Điều kiện | Caption |
|---|---|
| `owner_type = agent` | "Đang quan sát AI tư vấn. **Xem phiên không đồng nghĩa nhận quyền trả lời.**" |
| `owner_type = staff`, không phải mình | "Phiên do nhân viên khác phụ trách; bạn đang xem lịch sử." |
| `closed` | "Phiên đã kết thúc. Lịch sử vẫn được lưu, **không tự bật lại AI**." |

### 5.4. `/recordings` — 2 cột `1 : 1.25`

```
┌───────────────────────────────────────────────────────────────────────┐
│ # Ghi âm                                                      [API]   │
│ Phân tích ghi âm offline · không tự chạy agent, công cụ nghiệp vụ     │
│ hoặc ghi memory.    Giới hạn tải lên 10 MiB.                          │
│ ┌─ 1fr ───────────────────────┬─ 1.25fr ──────────────────────────┐  │
│ │ ### Tệp và nguồn            │ ### Kết quả phân tích              │  │
│ │ [ Chọn tệp ghi âm        ]  │ ✓ Đã nhận dạng và trích xuất.      │  │
│ │ Tệp đã chọn · 1.234.567 B · │   Không chạy sales graph hoặc       │  │
│ │ tên gốc không được gửi.     │   ghi memory.                       │  │
│ │ [ ] Cho phép nghe lại tệp   │ ASR 5.02s · tách người nói 1.80s · │  │
│ │ Ngày nghiệp vụ [19/11/2026] │ toàn pipeline 9.62s                 │  │
│ │ Kênh           [Hotline  ▾] │ ┌Transcript│Lượt│ITN│Thực thể│?┐  │  │
│ │ ▸ Định danh recording       │ │ Bản chép lời đã bảo vệ thông    │  │
│ │ [ Xử lý ghi âm (primary) ]  │ │ tin cá nhân. Speaker ID không   │  │
│ │                             │ │ xác minh vai trò khách/NV.      │  │
│ └─────────────────────────────┴───────────────────────────────────┘  │
└───────────────────────────────────────────────────────────────────────┘
```

### 5.5. `/insights` — 5 tab ✨

```
# Hiệu quả & trình diễn                            [ĐO LƯỜNG & GIẢ ĐỊNH]
Bằng chứng kiểm thử, dữ liệu vận hành và giả định kinh doanh — ba nguồn khác nhau.
┌ Vận hành │ Báo cáo BTC │ Tác động kinh doanh │ Kịch bản demo │ Proposal ┐
│ ┌──────┐┌──────┐┌──────┐┌──────┐                                        │
│ │  3   ││  1   ││  1   ││  8   │  ← tabular-nums                        │
│ │AI    ││Chờ   ││NV    ││Phiên │                                        │
│ │đang  ││tiếp  ││đang  ││đã kết│                                        │
│ │tư vấn││nhận  ││xử lý ││thúc  │                                        │
│ └──────┘└──────┘└──────┘└──────┘                                        │
│ Nguồn: backend · 13 phiên mới nhất đã tải · cập nhật mỗi 5 giây.        │
│ Không phải số liệu toàn doanh nghiệp.                                    │
│ ⓘ Kết thúc phiên không đồng nghĩa chốt đơn. Chưa có dữ liệu doanh thu/  │
│   outcome để tính tỷ lệ chốt thực tế.                                    │
└──────────────────────────────────────────────────────────────────────────┘
```

### 5.6. ✨ `/insights/proposals` — tab Proposal (P1)

```
┌──────────────────────────────────────────────────────────────────────┐
│ ### Proposal · Chạy thử và duyệt                                     │
│ ┌ Chạy scene │ Duyệt proposal ┐                                      │
│ │                                                                     │
│ │ [ Tất cả ▾ ] [ pending ] [ approved ] [ rejected ]                  │
│ │ ┌───────────────────────────────────────────────────────────────┐  │
│ │ │ prop-0001  [pending]                        19/11 · 10:02      │  │
│ │ │ intent: order_confirm                                          │  │
│ │ │ situation: khách xác nhận đặt hàng sau khi nghe giá            │  │
│ │ │ ▸ Xem draft · rationale · feedback gốc                         │  │
│ │ │                                                                 │  │
│ │ │ Người duyệt  [ lan.nguyen                               ]      │  │
│ │ │   ⓘ Điền sẵn từ tài khoản của MÁY CHỦ, không phải đăng nhập.   │  │
│ │ │ Lý do (bắt buộc)                                                │  │
│ │ │ [                                                        ]      │  │
│ │ │ [ Approve (primary) ]  [ Reject ]                               │  │
│ │ └───────────────────────────────────────────────────────────────┘  │
│ │ ⓘ Exemplar chỉ có hiệu lực sau khi được gom vào release và backend  │
│ │   khởi động lại. Thí nghiệm 65 kịch bản chưa cho thấy cải thiện TSR.│
│ └─────────────────────────────────────────────────────────────────────┘
└──────────────────────────────────────────────────────────────────────┘
```

> ⚠️ Tab "Chạy scene" chỉ hiện khi `status.demo_enabled == true`, và **phải** cảnh báo:
> gọi LLM thật · tới ~20 phút · không huỷ được · chiếm backend 1-worker.

---

## 6. Responsive

| Breakpoint | Workspace | Khách | Ghi âm | Insights |
|---|---|---|---|---|
| **≥1280 px** | 3 cột `0.95 : 2.1 : 1.1`, `max-width 1660px` | 1 cột `max-width 880px` | 2 cột `1 : 1.25` | grid 4 cột |
| **768–1279 px** | 2 cột (inbox + hội thoại); **ngữ cảnh xuống dưới** | như trên | 1 cột, upload trên kết quả | grid 2 cột |
| **<768 px** | **1 cột xếp dọc, ưu tiên hội thoại đang chọn.** Inbox thành drawer. **Không ép 3 cột hẹp vào một hàng** | 1 cột, padding 16px | 1 cột | grid 1–2 cột |

| Quy tắc bổ sung |
|---|
| Vùng lịch sử: desktop `height` cố định (430/420 px) + autoscroll; mobile để trang tự cuộn, composer **sticky** ở đáy |
| Composer **luôn gần** vùng hội thoại |
| Nút chính `min-height: 44px` ở **mọi** breakpoint |
| Không horizontal scroll ở bất kỳ breakpoint nào |

---

## 7. Accessibility

| Yêu cầu | Chi tiết | Trạng thái |
|---|---|---|
| **Trạng thái không chỉ dựa vào màu** | Badge luôn có **text**, không chỉ dot màu | ✅ code hiện tại tuân thủ |
| Tương phản | `--fg` trên `--surface` ≈ 14:1; `--muted` ≈ 6.5:1. Badge amber/green trên nền nhạt — **kiểm lại đạt AA 4.5:1** | ⚠️ cần đo |
| Focus visible | `theme.py` ghi "preserving native control semantics and focus" | ✅ giữ nguyên tắc |
| Tap target / caption tối thiểu | 44 px / 13–14 px | ✅ |
| Semantic HTML | `<main>`, `<nav>`, `<ul>`, `<button>` thật | ⚠️ **NEW** — Streamlit không kiểm soát được |
| **Live region** | Tin mới qua SSE phải có `aria-live="polite"` | ⚠️ **NEW** |
| Keyboard | Chọn phiên tới được bằng Tab + Enter; tab ngữ cảnh dùng `role="tablist"` + arrow keys | ⚠️ **NEW** |
| Nhãn form | Mọi input có `<label>`; ô password định danh có `aria-describedby` | ⚠️ **NEW** |
| Lỗi | `role="alert"` cho banner lỗi | ⚠️ **NEW** |
| `prefers-reduced-motion` | Tắt animation spinner/transition | ⚠️ **NEW** |
| Ngôn ngữ | `<html lang="vi">` | ⚠️ **NEW** |

---

<a id="8-nội-dung-câu-phải-xuất-hiện-nguyên-văn"></a>

## 8. Nội dung — câu phải xuất hiện nguyên văn

Những dòng này **không phải** copy trang trí. Chúng là ranh giới trung thực mà code hiện tại
cố ý đặt vào. Xoá chúng đi là làm sai sản phẩm.

| Vị trí | Câu |
|---|---|
| Popover mã nhân viên | "Mã ghi nhận người nhận/gửi tin, **không phải đăng nhập**. Hệ thống chưa có auth." |
| Workspace, phiên của AI | "Đang quan sát AI tư vấn. **Xem phiên không đồng nghĩa nhận quyền trả lời.**" |
| Tab Bàn giao khi rỗng | "Chưa có brief được công bố từ agent. **Không tự dựng lại từ trace.**" |
| Tab Lịch sử, trước danh sách giá | "**Giá đã báo · không phải giá hiện hành**" |
| Memory lỗi | "Chưa tải được bộ nhớ khách; **không coi là khách chưa có lịch sử**." |
| Identity chưa resolve | "Chưa xác định được khách. **Không mở hồ sơ để đoán danh tính.**" |
| Handoff `unknown` | "Kết quả ticket bên ngoài chưa chắc chắn. Nhận phiên chỉ chuyển quyền hỗ trợ trong hệ thống này." |
| Thông tin phiên | "Conversation ID cũng là session ID. **Không dùng mã này làm định danh khách.**" |
| Trang ghi âm, đầu trang | "Phân tích ghi âm offline · **không tự chạy agent, công cụ nghiệp vụ hoặc ghi memory**." |
| Ghi âm, tab Lượt thoại | "Vai trò chưa xác minh được giữ là `unknown`; **không suy ra từ thứ tự nói**." |
| Ghi âm, checkbox nghe lại | "Chỉ phát sau khi chủ động bật. **Âm thanh có thể chứa thông tin cá nhân.**" |
| Insights, Vận hành | "Không phải số liệu toàn doanh nghiệp." + "**Kết thúc phiên không đồng nghĩa chốt đơn.** Chưa có dữ liệu doanh thu/outcome để tính tỷ lệ chốt thực tế." |
| Insights, Báo cáo | "UI chỉ đọc kết quả, **không chấm lại và không tạo số liệu thay thế**." + "**Kết quả kiểm thử không phải tỷ lệ chuyển đổi hay doanh thu thực tế.**" |
| Insights, Tác động | "**MÔ HÌNH ƯỚC LƯỢNG** · Mọi đầu vào dưới đây là giả định có thể sửa, không suy ra từ TSR hoặc số phiên đã đóng." |
| Pending | "Không tạo mã gửi mới khi kiểm tra lại." |
| Trang khách, footer | "Hội thoại được đồng bộ giữa bạn và nhân viên · **Không phải dịch vụ gọi thoại trực tiếp**" |
| ✨ Proposal, ô người duyệt | "Điền sẵn từ tài khoản của **máy chủ**, không phải đăng nhập. Sửa thành tên bạn trước khi duyệt." |
| ✨ Proposal, sau approve | "Exemplar chỉ có hiệu lực sau khi được gom vào release và **backend khởi động lại**." |
| ✨ Proposal, chú thích chung | "Thí nghiệm 65 kịch bản **chưa cho thấy cải thiện TSR**." (nguồn `docs/ARCHITECTURE.md §11`) |
| ✨ C.5 demo, trước khi bấm | "Lượt chạy này **gọi LLM thật**, có thể mất tới 20 phút và **không huỷ được**. Backend chỉ có một worker." |

---

## 9. Realtime: SSE hay polling?

| | Polling (Streamlit đang dùng) | SSE (khuyến nghị cho website) |
|---|---|---|
| Cơ chế | `GET` mỗi **3 s** (inbox/hội thoại/context), **5 s** (số vận hành) | `GET /conversations/{id}/events` |
| Ưu | Đơn giản | Độ trễ thấp, ít request |
| Nhược | Nhiều request; trễ tới 1 chu kỳ | Mỗi stream là 1 coroutine trên **1 worker** |

**Kiến trúc đề xuất:**

```
/workspace  : SSE cho phiên đang chọn  +  polling 5 s cho danh sách
/chat/:id   : SSE cho phiên đó
/insights   : polling 5 s
```

Luật SSE bắt buộc:

1. Luôn gửi `Last-Event-ID` khi reconnect (`EventSource` tự làm).
2. **Event type lạ → bỏ qua nhưng vẫn cập nhật cursor.**
3. SSE **không thay thế** việc fetch lịch sử — vẫn phải `GET /messages` khi mở phiên.
4. Đóng `EventSource` khi rời trang/đổi phiên, nếu không sẽ rò coroutine trên backend.
5. SSE chết → **tự rơi về polling**, và nói với người dùng rằng dữ liệu có thể trễ.

> Streamlit **cố ý không** dùng SSE. Website không có ràng buộc đó, nhưng vẫn phải tôn trọng
> giới hạn 1 worker.
