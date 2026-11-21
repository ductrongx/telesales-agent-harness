# 08 · Tech Stack & Deployment

← [07_UI_UX_SPECIFICATION.md](07_UI_UX_SPECIFICATION.md) · Tiếp: [09_IMPLEMENTATION_ROADMAP.md](09_IMPLEMENTATION_ROADMAP.md)

> Khuyến nghị là **PROPOSED**. "Ràng buộc quan sát được" là **EXISTING**.

---

## 1. Ràng buộc quan sát được

| # | Ràng buộc | Nguồn | Hệ quả |
|---|---|---|---|
| 1 | Backend **FastAPI + Python 3.12**, **1 worker** | `main.py` | Không scale ngang khi chưa giải quyết checkpoint RAM |
| 2 | Checkpoint agent + PII vault ở **RAM** | `agent/runtime.py:42` | Không đặt load balancer nhiều instance phía trước |
| 3 | **Không có authentication** | `api/app.py` | Phải có lớp bảo vệ bên ngoài |
| 4 | API **không streaming** | `respond` không gọi LLM | Không dựng UI streaming |
| 5 | Một lượt tới **120 s**; C.5 demo tới **~20 phút** | `settings`, `api/improvement.py` | Timeout client phải **lớn hơn** backend |
| 6 | SSE đã có, có resume | `api/chat.py` | Không cần WebSocket |
| 7 | CORS: chỉ `GET`/`POST`, 2 header, **không credentials**, **không wildcard** | `api/app.py`, `settings.py` | Cross-origin cần `API_CORS_ORIGINS` tường minh |
| 8 | Repo **không có** toolchain JS | — | Website greenfield, tự chọn stack |
| 9 | Dev trên **Windows 11**; `uv` không trên PATH | — | Script build phải chạy được trên Windows |
| 10 | UI hiện tại Streamlit 4 trang, đang chạy | `apps/` | Website phải ít nhất **bằng** nó trước khi thay thế |
| 11 | Mọi nhãn tiếng Việt hard-code | `apps/` | i18n là P2 |
| 12 | Model ASR/RAG **không có trong repo** (`models/` rỗng, `data/` chưa tồn tại) | — | Phải chạy `scripts/setup.py` (~1,6 GB) |
| 13 | ✨ **3 DB phải khác file nhau** | `settings.separate_databases()` | Cấu hình sai → exit 2 |

---

## 2. Decision matrix — framework frontend

Thang 1–5 (5 tốt nhất), trọng số theo ràng buộc §1.

| Tiêu chí | Trọng số | **React 18 + TS + Vite** | Next.js 15 | SvelteKit | Vue 3 + Nuxt | HTMX + Jinja | Giữ Streamlit |
|---|---|---|---|---|---|---|---|
| Tích hợp + tái dùng lõi | 5 | **5** – client HTTP thuần, port `client.py` gần 1:1 | 4 – SSR không dùng được gì | 4 | 4 | **5** – không cần toolchain mới | **5** |
| SSE + idempotency + state máy | 5 | **5** – `EventSource` + TanStack Query chín | 5 | 4 | 4 | 2 – state pending/retry rất khó | 2 – đã phải tự né SSE |
| Tự do UI (3 vùng, tab, responsive, a11y) | 4 | **5** | 5 | 5 | 5 | 3 | **1** – Streamlit chặn đúng chỗ này |
| Độ phức tạp phát triển | 4 | 4 – cần build step | 2 – SSR/RSC là chi phí không đổi gì | 4 | 3 | **5** | **5** |
| Bảo trì / tài liệu | 3 | **5** | 5 | 3 | 4 | 3 | 3 |
| Triển khai + vận hành | 4 | **5** – static build, 0 runtime | 2 – thêm Node server | 3 | 3 | **5** – 0 process mới | **4** |
| Bảo mật & access control | 4 | 4 – static, không secret ở server | 3 – thêm bề mặt tấn công | 4 | 4 | **5** – cùng origin, không CORS | 3 |
| Job dài / long-running | 3 | **5** – optimistic + poll + SSE | 5 | 4 | 4 | 3 | 2 |
| Khớp trình độ repo (team Python) | 2 | 3 | 2 | 2 | 2 | **5** | **5** |
| **Tổng có trọng số** (max 170) | | **🏆 144** | 118 | 123 | 119 | 126 | 103 |

### Vì sao không chọn các phương án gần nhất

**HTMX + Jinja (126) — đứng nhì, đáng cân nhắc thật.**
Thắng ở triển khai (cùng origin → **không CORS**, không build step, không process mới). Nhưng
mất điểm đúng chỗ sản phẩm này khó nhất: **state máy của một tin đang pending** — luật
`receiptFinal` 6 nhánh, giữ `client_message_id` qua reload, 3 vùng cùng cập nhật, 13 trạng thái
của trang chat. Đó là client state, không phải server-rendered fragment. Thêm nữa, HTMX đặt
frontend **vào trong** repo backend → Agent 2 sẽ sửa `src/…/api/`, **vi phạm "adapter, không rewrite"**.

**Next.js (118).** SSR không mang lại gì: không nội dung public để SEO, mọi dữ liệu per-user và
`no-store`, không auth để làm middleware. Đổi lại phải vận hành thêm Node server.

**Giữ Streamlit (103).** Đang chạy và đã tốt, nhưng không cho kiểm soát markup/a11y/responsive
ở mức đã đặc tả tại [07](07_UI_UX_SPECIFICATION.md), và phải **tự né SSE**.

---

<a id="3-stack-được-chọn"></a>

## 3. Stack được chọn (PROPOSED)

```
Frontend
├── React 18 + TypeScript 5 (strict)
├── Vite 5                       — dev server + static build
├── TanStack Query v5            — cache, polling, retry, invalidation
├── React Router v6              — routing, 2 layout tách biệt
├── Tailwind CSS 3               — token hoá từ theme.py §07.2
├── openapi-typescript           — sinh type TỪ /openapi.json
├── Zod                          — runtime validate response (port client.py)
└── Vitest + Testing Library + Playwright + MSW
```

| Quyết định | Lý do |
|---|---|
| **TypeScript `strict: true`** | Contract backend `extra="forbid", strict=True`. Frontend lỏng hơn backend là vô nghĩa |
| **Zod ngoài TS** | TS chỉ compile-time. `client.py` validate **runtime** rất kỹ. Mất lớp này = nhận dữ liệu phiên khác mà không biết |
| **openapi-typescript, không gõ tay** | OpenAPI là nguồn chân lý |
| **TanStack Query, không Redux** | Toàn bộ state là server state |
| **Tailwind, không CSS-in-JS** | Token đã là CSS custom properties trong `theme.py` → map 1:1 |
| **Vite static build** | Output là file tĩnh → nginx hoặc `StaticFiles`. **0 process mới** |
| **Không SSR** | Không nội dung public, mọi response `no-store` |

### Cấu trúc thư mục đề xuất

```
web/                            ← MỚI, ngang hàng apps/, KHÔNG nằm trong src/
├── package.json · vite.config.ts · tailwind.config.ts
├── openapi.json                ← snapshot từ backend đang chạy
├── API_DELTA.md                ← mọi điểm lệch giữa openapi và tài liệu này
├── src/
│   ├── api/
│   │   ├── schema.d.ts         ← SINH, không sửa tay
│   │   ├── client.ts           ← port apps/contact_center/client.py (265 dòng)
│   │   ├── guards.ts           ← Zod + validate cross-field
│   │   └── errors.ts           ← port 37 mã lỗi
│   ├── domain/
│   │   ├── receipt.ts          ← port state.py (4 hàm)
│   │   ├── status.ts           ← port components.py
│   │   ├── labels.ts           ← BRIEF_LABELS, FACTS, REASONS, CHANNELS
│   │   └── impact.ts           ← port insights.py (2 công thức)
│   ├── components/             ← C-01…C-27 của 07 §3
│   ├── routes/{customer,workspace,recordings,insights}/
│   ├── hooks/{useConversation,useMessages,usePendingMessage,useEventStream}.ts
│   └── layouts/{StaffShell,CustomerShell}.tsx
├── tests/ · e2e/
```

> **`web/` nằm ngoài `src/`.** `pyproject.toml` khai `packages.find where=["src"]` — đặt
> frontend vào `src/` sẽ làm bẩn package discovery.

---

## 4. Ba mô hình triển khai

### D-1 · Dev (localhost) — cho phát triển

```
localhost:5173  Vite dev server  → proxy tới :8000
localhost:8000  FastAPI          (API_CHAT_DB + API_MEMORY_DB đã đặt)
localhost:8501  Streamlit        (optional, để so sánh song song)
```

Dùng **Vite proxy** → cùng origin trong dev → **không cần `API_CORS_ORIGINS`**.

```ts
// vite.config.ts (minh họa)
server: {
  proxy: {
    "/conversations": "http://127.0.0.1:8000",
    "/staff":         "http://127.0.0.1:8000",
    "/perception":    "http://127.0.0.1:8000",
    "/agent":         "http://127.0.0.1:8000",
    "/improvement":   "http://127.0.0.1:8000",
    "/openapi.json":  "http://127.0.0.1:8000",
  },
},
```

> ⚠️ SSE qua Vite proxy cần `changeOrigin` và **không** buffer. Heartbeat không tới → kiểm
> proxy trước khi nghi backend.

### D-2 · Demo đơn máy — **KHUYẾN NGHỊ cho MVP**

FastAPI serve **cả** API lẫn static build của `web/dist` qua `StaticFiles`.

| Ưu | Nhược |
|---|---|
| **Cùng origin → không CORS** | Phải thêm ~5 dòng vào `api/app.py` → **sửa backend** |
| 1 process, 1 URL, dễ demo | SafetyMiddleware chạy cả cho static |

> ⚠️ Đây **là** sửa backend. Nếu phạm vi cấm sửa `src/`, dùng D-3.

### D-3 · Hai origin + reverse proxy — cho nhiều người dùng

```
         ┌──────── nginx / Caddy ────────┐
Browser →│ TLS + basic-auth/SSO          │
         │ rate limit                    │
         │ /                          → web/dist (static)
         │ /conversations /staff /improvement /perception /agent → 127.0.0.1:8000
         │ proxy_buffering off cho /events   ← SSE
         └───────────────────────────────┘
```

**Đây là nơi duy nhất bù được việc thiếu authentication.**

```nginx
location /conversations/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;          # BẮT BUỘC cho SSE
    proxy_read_timeout 3600s;     # SSE sống lâu
    proxy_send_timeout 180s;      # > API_AGENT_TIMEOUT (120s)
}
location /improvement/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_read_timeout 1500s;     # C.5 demo tới ~20 phút
}
```

| Hạng mục | Giá trị bắt buộc |
|---|---|
| `proxy_buffering` cho `/events` | **off** |
| `proxy_read_timeout` cho `/events` | ≥3600 s |
| `proxy_send_timeout` cho POST messages | > 120 s (khuyến nghị 180 s) |
| ✨ timeout cho `/improvement/c5-demo` | ≥1500 s **nếu** bật demo |
| `/perception/audio` | `client_max_body_size 12m` + timeout > `API_AUDIO_TIMEOUT` |
| `X-Accel-Buffering` | Backend **đã** gửi `no` — nginx tôn trọng |

### So sánh

| | D-1 Dev | D-2 Đơn máy | D-3 Proxy |
|---|---|---|---|
| Số process | 2–3 | **1** | 2 |
| CORS | không cần | **không cần** | không cần |
| Sửa backend | không | **có (~5 dòng)** | không |
| Có auth? | không | không | **có (ở proxy)** |
| Phù hợp | phát triển | **MVP / demo** | nhiều người dùng |

---

## 5. Cấu hình & biến môi trường

### Frontend (PROPOSED — chỉ TÊN biến)

| Biến | Vai trò |
|---|---|
| `VITE_API_BASE_URL` | Base URL FastAPI. **Rỗng** khi cùng origin (D-2/D-3) |
| `VITE_API_TIMEOUT_MS` | **Phải > `API_AGENT_TIMEOUT`** — đề xuất `150000` |
| `VITE_AUDIO_TIMEOUT_MS` | **Phải > `API_AUDIO_TIMEOUT`** — đề xuất `660000` |
| ✨ `VITE_C5_DEMO_TIMEOUT_MS` | Chỉ khi bật C.5 demo — đề xuất `1500000` (25 phút) |
| `VITE_POLL_INTERVAL_MS` | Chu kỳ polling danh sách — đề xuất `5000` |

> Streamlit đã học bài này: README ghi *"đặt UI lớn hơn backend (ví dụ 660/600 giây)"*.
> Timeout client **nhỏ hơn** backend → client cắt trước khi backend kịp trả lỗi có nghĩa.

> ⚠️ `VITE_*` được **nhúng vào bundle** lúc build. **Không bao giờ** đặt secret vào đó.

### Backend — biến phải đặt để website chạy

| Biến | Giá trị | Nếu không |
|---|---|---|
| `OPENAI_API_KEY` | (tên biến) | Agent không chạy |
| `API_CHAT_DB` | `data/chat.sqlite3` | **12 route chat trả 503** → website không chạy được |
| `API_MEMORY_DB` | `data/memory.sqlite3` | Memory tắt → **mất chức năng tiếp nối, tức mất giá trị cốt lõi** |
| ✨ `API_IMPROVEMENT_DB` | tuỳ chọn | Route `/improvement/*` trả 503 → tab Proposal không dùng được |
| ✨ `API_C5_DEMO_ENABLED` | **để `false`** trừ khi user đồng ý | `POST /c5-demo` trả 403 |
| `API_CORS_ORIGINS` | chỉ khi khác origin | Browser chặn request |
| `API_AUDIO_TIMEOUT` | `600` cho file dài | File dài → 504 |

**Ba file DB phải khác nhau.**

---

## 6. Bảo mật

### 6.1. Bảng rủi ro

| # | Rủi ro | Mức | Giảm thiểu |
|---|---|---|---|
| S-1 | **Không có auth** — ai vào URL là đọc/gửi được mọi hội thoại | 🔴 **Cao** | Bắt buộc 1 trong: localhost-only · VPN · proxy có auth. **Và** UI nói rõ `staff_id` không phải đăng nhập |
| S-2 | `staff_id` tự khai → giả làm nhân viên khác | 🔴 Cao | Chỉ giảm được bằng auth thật ở proxy |
| S-3 | ✨ `reviewer_id` của C.5 cũng tự khai | 🟠 TB | UI **không** trình bày như chữ ký có giá trị. Ghi rõ `default_reviewer` là user của **server** |
| S-4 | UUID conversation là bearer token trên thực tế | 🟠 TB | Không đưa UUID vào Referer bên thứ ba; `rel="noopener noreferrer"` |
| S-5 | XSS từ nội dung tin / brief / profile / proposal | 🟠 TB | React escape mặc định. **Tuyệt đối không** `dangerouslySetInnerHTML` cho dữ liệu backend |
| S-6 | Report JSON upload độc hại | 🟡 Thấp | 2 MiB + **whitelist** `reportRows` + **không** render text tự do |
| S-7 | PII rò qua localStorage | 🟠 TB | **Chỉ** lưu `client_message_id`, bản nháp, `staff_id`, filter |
| S-8 | PII rò qua URL/access log | 🟠 TB | Chỉ UUID trong URL. Proxy **cũng phải** tắt log query |
| S-9 | Expose commerce/memory MCP qua HTTP | 🔴 **Cao** | **Không làm** |
| S-10 | Không có rate limit → 1 worker bị DoS bằng vài request 120 s | 🟠 TB | Rate limit ở proxy; giới hạn SSE đồng thời; khoá nút khi pending |
| S-11 | ✨ **`POST /c5-demo` chiếm backend ~20 phút** | 🟠 **TB–Cao** | Để `API_C5_DEMO_ENABLED=false` trong MVP. Nếu bật: rate limit riêng, cảnh báo UI, chỉ cho người có quyền ở proxy |
| S-12 | Nghe lại audio chứa PII | 🟡 Thấp | Giữ checkbox opt-in + cảnh báo |
| S-13 | CSRF | 🟡 Thấp | Không cookie auth → không CSRF cổ điển. Nếu thêm cookie ở proxy, **phải** thêm CSRF token |

### 6.2. Checklist trước khi mở cho người thứ hai dùng

- [ ] Không bind `API_HOST=0.0.0.0` khi chưa có proxy có auth
- [ ] TLS nếu không phải localhost
- [ ] Rate limit ở proxy, **riêng** cho `/improvement/c5-demo`
- [ ] Access log của proxy **không** ghi query string
- [ ] `API_CORS_ORIGINS` là origin tường minh
- [ ] Không có `VITE_*` nào chứa secret
- [ ] `API_C5_DEMO_ENABLED=false` trừ khi có lý do rõ
- [ ] Banner "Không gian nội bộ · chưa có authentication" trên không gian nhân viên

---

## 7. Vận hành

### 7.1. Phụ thuộc runtime

| Thành phần | Cần gì | Nếu thiếu |
|---|---|---|
| FastAPI | Python 3.12 + deps | Không chạy |
| Chat | `API_CHAT_DB` + quyền ghi | 503 mọi route chat |
| Memory | `API_MEMORY_DB` + migration chạy được | "disabled"; migration lỗi → **startup fail** (cố ý) |
| ✨ Improvement | `API_IMPROVEMENT_DB` | 503 route `/improvement/*` |
| Commerce MCP | subprocess spawn được; `dataset/btc/eval/mock_tools.py` tồn tại | Startup fail |
| RAG MCP | `outputs/rag/index.json` + model dưới `data/rag/` | `policy_search` lỗi |
| ASR | extra `audio` + Whisper weights | 503 `asr_unavailable` |
| Diarization | extra `audio-diarization` + model | 503 `diarization_unavailable` |
| LLM | `OPENAI_API_KEY` (hoặc Gemini fallback) | Lượt agent fail |
| Mem0 | extra `mem0` + `SUDO_MEM0_RUNTIME=1` | Tầng semantic tắt (không lỗi) |

### 7.2. Thứ tự khởi động — ✨ nay đơn giản hơn nhiều

```
1. uv sync
2. cp .env.example .env  → điền OPENAI_API_KEY
3. uv run python scripts/setup.py      ← kiểm key, dựng index, tải model (~1,6 GB)
                                          in [ok]/[FAIL] từng bước, kết thúc "Ready."
4. Thêm vào .env: API_MEMORY_DB=data/memory.sqlite3
                  API_CHAT_DB=data/chat.sqlite3
5. uv run python -m ecommerce_callcenter_agent.main   → :8000
6. (dev)  cd web && npm run dev                       → :5173
   (prod) npm run build → serve web/dist
```

> ✨ `scripts/setup.py` là bước mới, thay cho chuỗi lệnh thủ công trước đây.
> Trên máy này `models/` **rỗng** và `data/` **chưa tồn tại** → bước 3 chưa chạy.

### 7.3. Giám sát — thành thật về cái đang thiếu

| Cần | Có? |
|---|---|
| Health endpoint | ❌ → [P-01](05_API_INTEGRATION_SPEC.md#p-01). ✨ Tạm dùng `GET /improvement/status` (trả 200 kể cả khi không DB nào bật) |
| Metrics (Prometheus…) | ❌ |
| Structured log | ❌ — chỉ `logger.exception` vào `uvicorn.error` |
| Access log | ❌ **cố ý tắt** |
| Request ID / trace ID | ❌ |
| LangSmith tracing | ✅ nhưng **cố ý tắt ở API** |
| Usage meter LLM | ✅ `llm/usage.py::METER` — dùng trong eval, **không** expose qua HTTP |

### 7.4. Backup

| Dữ liệu | Cách |
|---|---|
| `data/*.sqlite3` (3 file) | Copy khi backend **đã dừng**, hoặc `VACUUM INTO`. **WAL mode → copy nóng file chính là hỏng** |
| ✨ `improvement.sqlite3` | Đặc biệt quan trọng: `releases` **không thể tái tạo** (trigger chặn sửa/xoá) |
| `outputs/rag/index.json` | Sinh lại bằng `scripts/ingest_policy.py` |
| `runs/` | Artifact đánh giá |

### 7.5. Chi phí

| Khoản | Ước lượng |
|---|---|
| Frontend hosting | **0** — static file |
| Backend | 1 VM/container nhỏ; ASR trên CPU là phần nặng nhất |
| LLM | Theo lượt. `gpt-4.1-mini` cho `fast`/`summary`, `gpt-6.1-sol` cho `reasoning`, Gemini fallback |
| ✨ C.5 demo | Mỗi lần bấm = một lượt eval + một lượt LLM rút exemplar |
| Lưu trữ | SQLite — không đáng kể |

> **Không có số đo chi phí thực tế trong repo.** `docs/ARCHITECTURE.md §10` để trống ô
> *"Chi phí mỗi cuộc gọi — (điền sau)"* và *"Phiên đồng thời — (điền sau)"*.
> Bất kỳ con số nào Agent 2 đưa ra phải ghi là **giả định**.

---

## 8. Việc backend nên làm (ngoài phạm vi Agent 2, để đề xuất)

| # | Việc | Chi phí | Giá trị |
|---|---|---|---|
| 1 | `GET /healthz` | rất thấp | Cao — gỡ điểm mù vận hành |
| 2 | **Thay `InMemorySaver` bằng checkpointer bền** | Trung bình | **Rất cao** — gỡ blocker [R-03](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-03), mở đường multi-worker. `docs/ARCHITECTURE.md §10` cũng nêu |
| 3 | Kiểm owner **trong** commerce server | Trung bình | Cao — mở đường cho HTTP commerce API |
| 4 | `GET /conversations/{id}/brief` | Thấp | Trung bình |
| 5 | Phơi `identity.reason` ra `staff_context` | Rất thấp | Trung bình — để UI phân biệt `self_identified` |
| 6 | Auth tối thiểu (API key cho `/staff/*` + `/improvement/*`) | Trung bình | Cao nếu mở ra mạng |
| 7 | HTTP route cho release/activate/rollback C.5 | Trung bình | Thấp — CLI đã đủ |
| 8 | `POST /close` nhận `outcome` | Thấp | Trung bình |
| 9 | Sửa `scripts/dev/check_test_leak.py` | Rất thấp | Trung bình — cơ chế chống rò bộ test đang không chạy |

> Việc #2 là thứ **thực sự chặn** việc demo hệ thống như một sản phẩm.
> Không dòng frontend nào thay thế được nó.
