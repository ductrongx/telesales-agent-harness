# 09 · Implementation Roadmap

← [08_TECH_STACK_AND_DEPLOYMENT.md](08_TECH_STACK_AND_DEPLOYMENT.md) · Tiếp: [10_RISKS_GAPS_AND_ASSUMPTIONS.md](10_RISKS_GAPS_AND_ASSUMPTIONS.md)

> **Complexity** là độ phức tạp tương đối (S/M/L/XL), **không** phải giờ người — Agent 1
> không có dữ liệu velocity để ước lượng thời gian.
>
> Thứ tự xếp theo **phụ thuộc thật**. Phase 0 không bỏ qua được.

---

## Sơ đồ phụ thuộc

```mermaid
graph LR
    P0["PHASE 0<br/>Dựng môi trường + xác minh<br/>M"] --> P1["PHASE 1<br/>Nền tảng API client<br/>M"]
    P1 --> P2["PHASE 2<br/>/chat<br/>M"]
    P1 --> P3["PHASE 3<br/>/workspace<br/>L"]
    P1 --> P4["PHASE 4<br/>/recordings<br/>S"]
    P1 --> P5["PHASE 5<br/>/insights<br/>M"]
    P2 --> P6["PHASE 6<br/>Hoàn thiện P0<br/>M"]
    P3 --> P6
    P4 --> P6
    P5 --> P6
    P6 --> P7["PHASE 7<br/>P1: C.5 + healthz + SSE<br/>M"]
    P7 --> P8["PHASE 8<br/>P2 · cần quyết định<br/>?"]

    BE1["Backend: /healthz"] -.->|tuỳ chọn| P7
    BE2["Backend: checkpointer bền"] -.->|gỡ blocker| P7
    BE3["Backend: phơi identity.reason"] -.->|tuỳ chọn| P7

    classDef be fill:#fff3df,stroke:#96540d
    class BE1,BE2,BE3 be
```

---

## PHASE 0 · Dựng môi trường và xác minh (Complexity: **M**) — **BẮT BUỘC**

> ⚠️ Phase này **nặng hơn** bản roadmap trước, vì `models/` đang **rỗng** và `data/` **chưa
> tồn tại** — môi trường chưa từng được setup trên máy này.

| # | Task | Complexity |
|---|---|---|
| 0.1 | **Chốt 3 câu hỏi** [Q-01](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-01), [Q-02](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-02), [Q-03](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-03) với user | S |
| 0.2 | `uv sync`; `cp .env.example .env`; điền `OPENAI_API_KEY` (user tự làm — Agent 2 **không** đọc `.env`) | S |
| 0.3 | **`uv run python scripts/setup.py`** — tải ~1,6 GB model, dựng index chính sách. Chờ `Ready.` | **M** |
| 0.4 | Thêm `API_CHAT_DB`, `API_MEMORY_DB` vào `.env`; khởi động backend | S |
| 0.5 | Lấy `/openapi.json` → lưu `web/openapi.json` | S |
| 0.6 | **So openapi với [05](05_API_INTEGRATION_SPEC.md); ghi mọi điểm lệch vào `web/API_DELTA.md`** | **M** |
| 0.7 | Smoke `curl`: tạo phiên → gửi 1 tin → đọc lịch sử → staff context → đóng | S |
| 0.8 | Mở SSE, **kiểm heartbeat thật tới sau 15 s** | S |
| 0.9 | Thử `POST /perception/audio` 1 file nhỏ; 503 → ghi nhận extra nào thiếu | S |
| 0.10 | ✨ **Smoke luồng handoff**: kịch bản khách xin gặp người → kiểm `GET /staff/handoffs?status=queued` có case | **M** |
| 0.11 | ✨ Bật `API_IMPROVEMENT_DB`, gọi `GET /improvement/status` và `GET /improvement/proposals` (để `API_C5_DEMO_ENABLED=false`) | S |
| 0.12 | Chạy lại test suite, ghi con số mốc | S |

**Tests:** `unittest discover -s tests -t . -q` phải cho ra **cùng hoặc tốt hơn**
`failures=2, errors=2, skipped=10 / 2083 tests`.

**Definition of done — Phase 0**

- [ ] `scripts/setup.py` kết thúc với `Ready.`
- [ ] `web/openapi.json` đã lưu và commit
- [ ] `web/API_DELTA.md` liệt kê mọi điểm lệch (kể cả "không có điểm lệch nào")
- [ ] Smoke 5 bước thành công, log dán vào PR
- [ ] SSE heartbeat đã thấy bằng mắt
- [ ] ✨ **Đã thấy ít nhất 1 case `queued` thật** trong hàng chờ (bằng chứng R-03 đã được sửa)
- [ ] 3 câu hỏi đã có câu trả lời của user
- [ ] **Không** file nào trong `src/`, `dataset/`, `configs/`, `apps/`, `tests/` bị sửa

> ⛔ **Nếu 0.7 thất bại, DỪNG.** Không viết frontend cho một API chưa chứng minh được là chạy.
> ⛔ **Nếu 0.10 thất bại**, báo user ngay — nó mâu thuẫn với kết luận của tài liệu này.

---

## PHASE 1 · Nền tảng API client (Complexity: **M**)

Phase quyết định chất lượng cả sản phẩm. **Port, không viết lại.**

| # | Task | Nguồn để port | Complexity |
|---|---|---|---|
| 1.1 | Scaffold `web/`: Vite + React + TS strict + Tailwind + token [07 §2](07_UI_UX_SPECIFICATION.md#2-design-tokens-themepy--streamlitconfigtoml) | — | S |
| 1.2 | `openapi-typescript` + script `npm run api:types` | 0.5 | S |
| 1.3 | **`src/api/errors.ts`** — **37 mã lỗi** + thông điệp tiếng Việt | `client.py` | S |
| 1.4 | **`src/api/guards.ts`** — Zod + **mọi** kiểm tra cross-field (gồm 4 guard C.5 mới) | `client.py` | **M** |
| 1.5 | **`src/api/client.ts`** — `ApiResult{statusCode, data, errorCode, errorMessage, retryable}` | `client.py` | **M** |
| 1.6 | **`src/domain/receipt.ts`** — `newMessage`, `mergeMessages`, `receiptFinal`, `refreshMessages` | `state.py` | **M** |
| 1.7 | **`src/domain/status.ts`** — `statusLabel`, `statusTone`, `conversationLabel`, `channelLabel` | `components.py` | S |
| 1.8 | `src/domain/labels.ts` — `BRIEF_LABELS`, `REASONS`, `FACTS`, `CHANNELS` | `components.py`, `telesale.py` | S |
| 1.9 | `usePendingMessage` — idempotency + persist `client_message_id` vào localStorage | [07 §4.2](07_UI_UX_SPECIFICATION.md#42-giải-phóng-tin-đang-pending) | **M** |
| 1.10 | `useEventStream` — `EventSource` + `Last-Event-ID` + **fallback polling** | `api/chat.py` | **M** |
| 1.11 | `StaffShell` + `CustomerShell` + router 2 layout tách biệt | `streamlit_app.py` | S |
| 1.12 | `ErrorBoundary` + `/404` | — | S |
| 1.13 | MSW handlers: **đủ** 5 hình dạng receipt + 13 lỗi audio + 6 lỗi C.5 | [05](05_API_INTEGRATION_SPEC.md) | **M** |

**Tests bắt buộc trước khi sang Phase 2:**

| Test | Khẳng định |
|---|---|
| `receiptFinal` × 12 ca | `completed`+200 → true · `completed`+502 → **false** · `failed`+502 → true · `failed`+500 → **false** · `interrupted`+409 → true · `interrupted`+200 → **false** · `processing`+202 → **false** · thiếu `message` → **false** |
| `mergeMessages` | dedupe theo `id`, sort theo `sequence`, incoming thắng existing |
| `refreshMessages` | poll lỗi **giữ** rows cũ · cursor không tiến → dừng + warning · page<100 → dừng |
| `statusLabel` | `closed` **thắng** mọi `owner_type` · `queue`+`unknown` → "Cần xác minh bàn giao" |
| `guards` | `conversation_id` lệch → `malformed_response` · `sequence = 1.5` → reject · `sequence = true` → reject · `agent_message.in_reply_to` lệch → reject |
| `client.retryable` | timeout → true · 500 không receipt → true · 409 có receipt → **false** · 429 → true |
| `estimateImpact` | khớp số Python trên ≥3 bộ input · `autonomous_pct=101` → throw · `NaN`/`Infinity` → throw |
| `reportRows` | `evals/runs/report.json` thật → 5 dòng đúng **cả system lẫn baseline** · `value=150` (%) → throw |

**Definition of done — Phase 1**

- [ ] `tsc --noEmit` sạch với `strict: true`
- [ ] Mọi response đi qua Zod; **không** `as any`, **không** `@ts-ignore` trong `src/api/`
- [ ] ≥90 % coverage cho `src/domain/` và `src/api/guards.ts`
- [ ] **Test so số trực tiếp với Python** cho `estimateImpact` và `reportRows`
- [ ] Không component nào tự gọi `fetch`
- [ ] 37 mã lỗi đều map; mã lạ → fallback "Không thể hoàn thành yêu cầu lúc này."

---

## PHASE 2 · `/chat` (Complexity: **M**)

| # | Task | Complexity |
|---|---|---|
| 2.1 | `CustomerShell` + thương hiệu, `max-width 880px`, radius 20 + shadow | S |
| 2.2 | Form tạo phiên: kênh → **label định danh đổi theo kênh**, `type=password`, ngày trong collapse | S |
| 2.3 | `POST /conversations` → đẩy UUID vào URL → navigate | S |
| 2.4 | Validate UUID từ URL; sai → lỗi rõ, **không** gọi API | S |
| 2.5 | `ChatBubble` 3 biến thể + `ScrollableHistory` (80 tin + xem thêm) | **M** |
| 2.6 | Composer + 3 gợi ý (**chỉ điền nháp**) + giữ nháp qua re-render | **M** |
| 2.7 | **Gửi tin + toàn bộ state máy pending** (13 state) | **L** |
| 2.8 | Banner theo `owner_type` × 4 + banner `closed` | S |
| 2.9 | SSE + fallback polling | **M** |
| 2.10 | "Bắt đầu cuộc trò chuyện mới": `POST /close` **trước** | S |
| 2.11 | Xử lý `runtime_session_unavailable` | S |

**Tests:** unit (form, label theo kênh, UUID guard) · integration MSW (5 receipt → 5 UI) ·
**E2E Playwright backend thật: AC-01.1 → AC-01.10** · E2E đặc biệt: ngắt mạng → reload →
"Kiểm tra lại" → `GET /messages` chỉ có **1** tin khách.

**DoD:** 10 AC pass · reload khi pending → pending vẫn còn · không bao giờ sinh ID thứ hai ·
HTML trong tin render thành text · không `dangerouslySetInnerHTML` · không gọi `/staff/*` từ
không gian khách · mobile 375 px không horizontal scroll.

---

## PHASE 3 · `/workspace` (Complexity: **L**)

| # | Task | Complexity |
|---|---|---|
| 3.1 | `StaffShell`: header navy, logo, 2 link, popover mã nhân viên | **M** |
| 3.2 | 5 filter + lọc cục bộ + `before_id` pagination + "Tải thêm" | **M** |
| 3.3 | `ConversationList`: nhãn khách, badge, kênh, giờ, preview ellipsis | **M** |
| 3.4 | **Cache danh sách theo `(filter, staffId)`**; lỗi poll → giữ cache + caption | **M** |
| 3.5 | Layout 3 vùng `0.95 : 2.1 : 1.1` + responsive | **L** |
| 3.6 | Panel hội thoại: header, caption theo quyền × 4, lịch sử, autoscroll | **M** |
| 3.7 | `JourneyStrip` 3 bước | S |
| 3.8 | Tab **Bàn giao**: `BriefPanel` 7 key + "Chi tiết" + ticket/status + empty state | **M** |
| 3.9 | Tab **Hồ sơ**: format ₫/m²/bool + 3 nhãn hiệu lực + nguồn + `stale_warnings` | **M** |
| 3.10 | Tab **Lịch sử**: timeline + **bắt buộc** nhãn "không phải giá hiện hành" + pending action | **M** |
| 3.11 | **4 trạng thái memory** → 4 thông điệp | S |
| 3.12 | ✨ Nút "Nhận phiên" + xử lý 409 + **phân biệt `queued` vs `unknown`** | **M** |
| 3.13 | Composer nhân viên (chỉ đúng quyền) + pending + "Kiểm tra lại" | **M** |
| 3.14 | `ConfirmCollapse` "Kết thúc phiên" | S |
| 3.15 | "Thông tin phiên" + link "Mở phiên ở trang khách" | S |
| 3.16 | SSE cho phiên đang chọn + polling 5 s cho danh sách | **M** |

**Tests:** unit (filter mapping, cache key, format) · integration (4 trạng thái memory,
`handoff = null`, `identity = ambiguous`) · **E2E AC-02.1 → AC-02.17** · E2E đồng thời:
2 browser context cùng accept → 1 thành công, 1 thấy 409.

**DoD:** 17 AC pass · `owner_type=agent` → **không render** composer trong DOM ·
`ambiguous` → **không** fetch/render hồ sơ ứng viên · `memory.status=error` → thông điệp đúng ·
mọi `quotes_history` có nhãn · đổi phiên → cả 3 vùng đổi đồng thời · ngắt backend → danh sách
cũ còn + caption · tablet 768 px ngữ cảnh xuống dưới · mobile 375 px 1 cột.

---

## PHASE 4 · `/recordings` (Complexity: **S**)

| # | Task | Complexity |
|---|---|---|
| 4.1 | Layout 2 cột `1 : 1.25` | S |
| 4.2 | `AudioUploader`: ≤10 MiB client-side, fingerprint SHA-256, reset khi đổi file | **M** |
| 4.3 | Checkbox nghe lại opt-in + `<audio>` chỉ khi bật + cảnh báo PII | S |
| 4.4 | Form metadata: ngày, kênh, mã recording tự sinh sửa được | S |
| 4.5 | Upload multipart **đúng 2 phần**, `filename="uploaded-audio"`, timeout riêng | **M** |
| 4.6 | 5 tab + `TurnCard` + perception theo lượt | **M** |
| 4.7 | 13 mã lỗi → 13 thông điệp + HTTP status | **M** |
| 4.8 | 3 mốc timing | S |

**DoD:** 8 AC pass · DevTools xác nhận `filename="uploaded-audio"` · không bật checkbox →
không có `<audio>` trong DOM · `role="unknown"` nguyên trạng · không hiện WER/CER nào backend
không trả · file 11 MiB bị chặn ở client (Network tab: không request).

---

## PHASE 5 · `/insights` (Complexity: **M**)

| # | Task | Complexity |
|---|---|---|
| 5.1 | 4 tab (tab Proposal để Phase 7) | S |
| 5.2 | Tab Vận hành: 4 thẻ, poll 5 s, **2 caption trung thực bắt buộc** | **M** |
| 5.3 | Tab Báo cáo: upload ≤2 MiB, `reportRows` whitelist, bảng + Δ, warning thiếu baseline | **M** |
| 5.4 | Tab Tác động: 6 input + bảng giờ + độ nhạy + nhãn "MÔ HÌNH ƯỚC LƯỢNG" | **M** |
| 5.5 | Tab Kịch bản demo: 3 cuộc của `README.md §4` | S |

**DoD:** 10 AC pass · `evals/runs/report.json` thật render đúng **cả system lẫn baseline** ·
**không** render `examples`/`failures[].reasons` · chưa upload → empty state, **tuyệt đối không**
số liệu minh họa · 2 caption trung thực có mặt · nhãn "MÔ HÌNH ƯỚC LƯỢNG" có mặt.

---

## PHASE 6 · Hoàn thiện P0 (Complexity: **M**)

| # | Task | Complexity |
|---|---|---|
| 6.1 | Build production + chọn mô hình triển khai (D-2 hoặc D-3) | **M** |
| 6.2 | Cấu hình timeout client > backend (150 s / 660 s) | S |
| 6.3 | A11y pass: landmark, `aria-live`, `role="tablist"`, `role="alert"`, `lang="vi"`, `prefers-reduced-motion` | **M** |
| 6.4 | Đo tương phản badge amber/green, sửa nếu <4.5:1 | S |
| 6.5 | Responsive pass 3 breakpoint × 4 trang | **M** |
| 6.6 | Banner "Không gian nội bộ · chưa có authentication" | S |
| 6.7 | **UAT: chạy trọn kịch bản 3 cuộc của `README.md §4` hoàn toàn trên website** | **M** |
| 6.8 | `web/README.md`: cách chạy, biến môi trường (**chỉ tên**), giới hạn đã biết | S |

**Definition of done — PHASE 6 = DoD của MVP**

- [ ] **45 AC** (10 + 17 + 8 + 10) đều pass trên backend thật
- [ ] **Kịch bản 3 cuộc chạy trọn vẹn**: cuộc 1 tư vấn + báo giá → hẹn → đóng; cuộc 2 cùng SĐT → **agent mở đầu bằng xác nhận tiếp nối, không hỏi lại** → chốt đơn; cuộc 3 đổi size / hỏi vận đơn → hệ thống biết đơn nào
- [ ] ✨ Luồng bàn giao chạy thật: khách xin gặp người → case xuất hiện trong hàng chờ → nhân viên nhận → nhắn tiếp trong cùng hội thoại
- [ ] 4 trang có **đủ** empty / loading / long-running / success / partial / failure state
- [ ] Không trang nào fallback sang dữ liệu minh họa khi backend lỗi
- [ ] Mọi câu trong [07 §8](07_UI_UX_SPECIFICATION.md#8-nội-dung-câu-phải-xuất-hiện-nguyên-văn) có mặt nguyên văn
- [ ] Lighthouse a11y ≥ 90 trên cả 4 trang
- [ ] Không horizontal scroll ở 375 / 768 / 1280 px
- [ ] **`git status` xác nhận: không file nào ngoài `web/` và `PROJECT_HANDOFF/` bị sửa**
- [ ] Test suite Python vẫn `2083 test`, không hồi quy

---

## PHASE 7 · P1 (Complexity: **M**)

| # | Task | Phụ thuộc | Complexity |
|---|---|---|---|
| 7.1 | ✨ **Tab Proposal C.5**: list + filter + chi tiết + form review (M-05, AC-05.1→8) | — | **M** |
| 7.2 | Banner trạng thái backend | [P-01 `/healthz`](05_API_INTEGRATION_SPEC.md#p-01), hoặc tạm dùng `GET /improvement/status` | S |
| 7.3 | Call Brief riêng trong workspace | cần [P-02](05_API_INTEGRATION_SPEC.md#p-02) | **M** |
| 7.4 | SSE hoá toàn phần | 0.8 | **M** |
| 7.5 | Optimistic UI cho tin nhân viên | — | S |
| 7.6 | Virtualized list cho lịch sử dài | — | **M** |
| 7.7 | i18n scaffold (chưa dịch) | — | **M** |

> ⚠️ **7.1 không bao gồm** nút chạy `POST /c5-demo` — chỉ làm nếu [Q-04](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-04) được user đồng ý.

---

## PHASE 8 · P2 — cần user quyết định phạm vi

| # | Task | Phụ thuộc backend |
|---|---|---|
| 8.1 | Ghi outcome khi đóng phiên | [P-04](05_API_INTEGRATION_SPEC.md#p-04) |
| 8.2 | Memory observability | [P-03](05_API_INTEGRATION_SPEC.md#p-03) |
| 8.3 | Trang tra chính sách | adapter RAG + kiểm lọc `access` |
| 8.4 | Phân biệt `resolved` vs `self_identified` | cần backend phơi `identity.reason` |
| 8.5 | Dark mode · i18n thật | — |
| 8.6 | Tắt/xoá 4 trang Streamlit | **quyết định của user** ([Q-01](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-01)) |

---

## Chiến lược test tổng thể

| Tầng | Công cụ | Phạm vi | Khi nào |
|---|---|---|---|
| **Unit** | Vitest | `src/domain/`, `src/api/guards.ts`, `errors.ts` | mỗi commit |
| **Component** | Vitest + Testing Library | C-01…C-27, tập trung vào **state** | mỗi commit |
| **Integration** | + MSW | 5 receipt × 37 mã lỗi × 4 trạng thái memory × 13 lỗi audio × 6 lỗi C.5 | mỗi commit |
| **Contract** | script so với `/openapi.json` | phát hiện backend đổi schema | CI + sau khi pull backend |
| **Parity** | so số với Python | `estimateImpact`, `reportRows`, `receiptFinal`, `statusLabel` | mỗi commit |
| **E2E** | Playwright + backend thật | 45 AC | trước mỗi PR merge |
| **UAT** | người thật | kịch bản 3 cuộc | cuối Phase 6 |
| **Hồi quy backend** | `unittest discover` | Agent 2 không làm vỡ gì | trước mỗi PR |

### Test "parity" — dễ bị bỏ sót nhất

Bốn hàm port từ Python **phải** cho kết quả giống hệt. Cách rẻ nhất: xuất fixture từ Python
một lần, commit vào `web/tests/fixtures/`, rồi TS đọc lại.

```bash
# (minh họa) sinh fixture — chạy MỘT LẦN, read-only với repo
./.venv/Scripts/python.exe -X utf8 -c "
import json, sys; sys.path.insert(0,'apps')
from contact_center.insights import estimate_impact, report_rows
cases=[dict(monthly_volume=3000,baseline_minutes=8.0,autonomous_pct=40.0,
            assisted_minutes=5.0,hourly_cost=50000,monthly_ai_cost=1500000),
       dict(monthly_volume=0,baseline_minutes=0.0,autonomous_pct=0.0,
            assisted_minutes=0.0,hourly_cost=0,monthly_ai_cost=0),
       dict(monthly_volume=10000,baseline_minutes=12.5,autonomous_pct=100.0,
            assisted_minutes=3.0,hourly_cost=75000,monthly_ai_cost=9000000)]
out={'estimate_impact':[{'input':c,'output':estimate_impact(**c)} for c in cases],
     'report_rows': list(report_rows(json.load(open('evals/runs/report.json',encoding='utf-8'))))}
json.dump(out, open('web/tests/fixtures/parity.json','w',encoding='utf-8'),
          ensure_ascii=False, indent=2)
" && echo written
```

---

## Những gì Agent 2 KHÔNG được làm

| ❌ | Lý do |
|---|---|
| Sửa file trong `src/`, `dataset/`, `configs/`, `evals/`, `scripts/`, `tests/` | Ngoài phạm vi. Nếu cần, **đề xuất** rồi hỏi user |
| Sửa `apps/` (Streamlit) | Cho đến khi [Q-01](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-01) được trả lời |
| Chạy `run_eval.py`, `run_simulator.py`, dataset generation, TTS | Tốn LLM thật, ghi vào `runs/`, `dataset/generated/` |
| ✨ Bấm `POST /improvement/c5-demo` khi chưa được phép | Gọi LLM thật, chiếm backend ~20 phút |
| Mở `data/*.sqlite3`, `dataset/generated/`, `runs/*.jsonl` rồi dán nội dung vào đâu | Chứa PII |
| Đọc hoặc copy `.env` | Chứa secret |
| Expose commerce/memory MCP qua HTTP | Lỗ bảo mật đã biết |
| Dựng nút sửa/xoá release C.5 | DB trigger chặn |
| Dùng số của `runs/` như benchmark | Chưa được chứng thực |
| Tự chấm metric trong browser | Vi phạm "metric không lấy từ LLM" |
| Fabricate trạng thái để lấp chỗ thiếu | Vi phạm nguyên tắc cốt lõi |
| Trình bày C.5 như cải tiến đã chứng minh | `docs/ARCHITECTURE.md §11`: *"chưa cho thấy cải thiện TSR"* |
