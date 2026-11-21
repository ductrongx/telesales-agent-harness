# 00 · Executive Summary

← [Index](README.md) · Tiếp: [01_REPOSITORY_INVENTORY.md](01_REPOSITORY_INVENTORY.md)

---

## 1. Project này thực sự làm gì

**E-commerce Call Center Agent** là một **harness agent tư vấn bán hàng (telesale) tiếng Việt
cho contact center**, có bộ nhớ khách hàng duy trì **xuyên phiên và xuyên kênh**
(hotline · Fanpage · Zalo OA · web chat).

Mục tiêu nghiệp vụ, đọc được từ code và README: khi một khách quay lại qua một kênh khác vào
một ngày khác, hệ thống **nhận diện** được họ, nạp **Call Brief trước khi trả lời**, và agent
**mở đầu bằng xác nhận tiếp nối** thay vì hỏi lại từ đầu. Giá và khuyến mãi **luôn lấy từ tool**,
không bao giờ từ trí nhớ của model. Hệ thống **tự đo mình so với baseline không có bộ nhớ**.

Đây là **đồ án cuối kỳ SUDO CODE 2026 — Vòng 1**, có bộ chấm của ban tổ chức (**BTC**) tại
`dataset/btc/`. Điều đó quyết định một ràng buộc lớn: **toàn bộ "backend nghiệp vụ" là mock
của BTC** (`dataset/btc/eval/mock_tools.py`), không phải hệ thống thương mại thật.

Hai nửa của repo:

| Nửa | Nội dung | Liên quan tới website? |
|---|---|---|
| **Runtime sản phẩm** | `src/…/{api,chat,agent,memory,perception,guardrails,rag,tools,mcp_servers,audio,improvement}`, `apps/` | **Có — phạm vi của Agent 2** |
| **Nghiên cứu & đánh giá** | `dataset/`, `evals/`, `runs/`, `run_eval.py`, `run_simulator.py`, `src/…/{evaluation,simulator}`, `scripts/` | Chỉ ở dạng **đọc report đã chấm**; không chạy từ web |

## 2. Cái gì đã chạy được

| Khối | Trạng thái | Nội dung ngắn |
|---|---|---|
| **FastAPI backend** | `[OK]` | **17 endpoint**; lifespan sở hữu LLM gateway + 2 MCP client + AgentRuntime + 3 store; **1 worker** |
| **Chat vận hành persisted** | `[OK]` | SQLite WAL + migrations; conversation / messages / handoffs / events; idempotency theo `client_message_id` |
| **SSE realtime** | `[OK]` | `GET /conversations/{id}/events`, resume bằng `Last-Event-ID`, heartbeat 15 s |
| **Agent graph (LangGraph)** | `[OK]` | 11 node: `working → orchestrator → {identity, retrieval→brief, dispatch→tool→quote→observe} → respond` |
| **Handoff producer → hàng chờ** | `[OK]` ✨**mới** | `_handoff_notice()` công bố `queued` (có ticket) hoặc `unknown` (timeout/transport); coordinator đưa vào hàng chờ |
| **Guardrails 4 lớp** | `[OK]` | Input (PII vault, admission/replay) · Action (quote-before-order, order ownership, deadline) · Result (mask CRM) · Output (grounding claim) |
| **Bộ nhớ dài hạn** | `[OK]` | SQLite STRICT, 6 migration: `profile_fact` bi-temporal + supersede, `episode`/`episode_event`, `journey`, `quote_history`, ledger, outbox Mem0 |
| **Identity resolve** | `[OK]` | phone/zalo_id/fb_id → CRM; 5 status; ✨ thêm `self_identified` cho SĐT dùng chung |
| **Commerce tools (MCP)** | `[OK]` | 10 tool: CRM, catalog, inventory, pricing ×2, order ×3, callback, handoff |
| **Policy RAG** | `[OK]` | `dataset/btc/policy/` → `outputs/rag/index.json`; Jina v3 Hybrid trên CPU; lọc hiệu lực ngày/phiên bản |
| **ASR offline + diarization** | `[OK]` | Upload → faster-whisper local → tách người nói → perception theo lượt; **không** chạy sales graph, **không** ghi memory |
| **C.5 Exemplar Bank** | `[OK]` ✨**mới** | feedback → proposal → human review → exemplar → release bất biến → activation. 5 endpoint HTTP + CLI. **Mặc định tắt** |
| **Customer simulator** | `[IMPL]` ✨**mới** | `run_simulator.py` chạy agent với simulator chuẩn BTC qua nhiều seed, báo TSR ± stdev |
| **UI Streamlit 4 trang** | `[IMPL]` | `/` workspace · `/khach-hang` · `/hieu-qua` (5 tab) · `/ghi-am` — HTTP client thuần |
| **Eval harness BTC** | `[OK]` | `run_eval.py` 1 hoặc 2 arm cùng điều kiện, `--workers`, warm-up; chấm bằng `evals/reference_eval.py` |

### Số đo đánh giá đã có

`evals/runs/report.json`, 7 scenario của `dataset/btc/test_set/public_sample`, **có cả baseline**:

| Chỉ số | Baseline (không bộ nhớ) | Hệ thống | Chênh lệch |
|---|---|---|---|
| RQR — hỏi lại không cần thiết (↓) | 100.0 % | **0.0 %** | −100 điểm % |
| CCR — tiếp nối ngữ cảnh (↑) | 4.8 % | **100.0 %** | +95.2 điểm % |
| TSR — hoàn thành nhiệm vụ (↑) | 85.7 % | **85.7 %** | 0 |
| HR — sai giá/ưu đãi (↓) | 38.5 % | **0.0 %** | −38.5 điểm % |
| Lượt/cuộc | 3 | 3 | 0 |
| Vi phạm guardrail | — | **0 / 4 loại** | — |

`comparison` tự chấm: `meets_rqr_threshold_40pct: true`, `meets_tsr_70pct: true`,
`meets_hr_price_5pct: true`.

> ⚠️ **Caveat phải nói kèm:** 7 scenario là mẫu nhỏ. **TSR không cải thiện** — bộ nhớ giúp
> *không hỏi lại* và *không bịa giá*, chứ không giúp hoàn thành thêm nhiệm vụ nào trên bộ này.
> Và `docs/EVALUATION_REPORT.md` — tài liệu nộp chính thức — **hiện vẫn là template với ô `…`
> chưa điền** cho bộ chính 51 scenario. Đừng trình bày các số trên như kết quả cuối cùng.

## 3. Cái gì KHÔNG có (và website phải tôn trọng)

| Thiếu | Hệ quả bắt buộc cho website |
|---|---|
| **Không có authentication.** `staff_id` chỉ là nhãn tự khai | Website **không được** mở ra Internet. Phải có auth ở reverse proxy hoặc chỉ chạy mạng tin cậy |
| **Checkpoint agent ở RAM** (`InMemorySaver`) | Restart backend = **mất giỏ hàng/slot/quote**. Website phải xử lý `runtime_session_unavailable` |
| **Không có HTTP API cho commerce/orders** | Website **không** gọi được catalog/order/pricing trực tiếp. Chỉ qua hội thoại với agent |
| **Commerce MCP không kiểm owner ở phía server** | **Tuyệt đối không** expose MCP commerce ra HTTP → [R-02](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-02) |
| **Không có HTTP API cho Call Brief** | Chỉ là Python function + MCP tool |
| **Không có health endpoint, metrics, structured log, rate limit** | Đừng giả định có |
| **Backend 1 worker, không queue** | Một lượt agent tới 120 s. Website phải hiển thị trạng thái long-running |
| **Không streaming** | Node `respond` không gọi LLM thêm. **Không** dựng typewriter effect |
| **Mọi đơn/ticket/callback là mock process-local** | Website **không được** trình bày như giao dịch thật |
| **Không có dữ liệu outcome/revenue** | Không dựng dashboard doanh thu / tỷ lệ chốt |

## 4. Website đề xuất (PROPOSED)

**Một web app duy nhất, hai không gian tách biệt**, thay vai trò UI Streamlit:

| Không gian | Người dùng | Trang |
|---|---|---|
| **Customer** (`/chat`) | Khách / người diễn vai khách | 1 trang chat, không thấy brief/memory/trace |
| **Workspace** (`/workspace`, `/recordings`, `/insights`) | Nhân viên telesale, người trình diễn | Inbox 3 vùng · upload ghi âm · báo cáo & vận hành & C.5 |

Khuyến nghị stack: **React 18 + TypeScript + Vite + TanStack Query + Tailwind**, nói chuyện với
FastAPI đã có qua **17 endpoint EXISTING**, **không viết lại backend**, **không thêm
microservice**. Decision matrix: [08_TECH_STACK_AND_DEPLOYMENT.md §2](08_TECH_STACK_AND_DEPLOYMENT.md#2-decision-matrix--framework-frontend).

**P0 MVP — chỉ những trang có backend thật đỡ:**

1. `/chat` — tạo phiên, gửi tin, nhận trả lời AI/nhân viên, SSE, retry an toàn
2. `/workspace` — danh sách phiên, lịch sử, staff context (brief + profile + history), **hàng chờ bàn giao nay có case thật**, gửi tin nhân viên, đóng phiên
3. `/recordings` — upload audio offline, 5 tab kết quả perception
4. `/insights` — 4 thẻ vận hành + upload report BTC đã chấm + mô hình năng lực

**P1**: tab duyệt proposal C.5 (5 endpoint đã có, chỉ cần UI).

## 5. Loại khỏi phạm vi website (exclusions)

- ❌ Voice realtime / WebRTC / barge-in — `docs/ARCHITECTURE.md §11` ghi rõ "chưa làm"
- ❌ Trang quản trị catalog/đơn hàng/khách hàng — commerce là mock, chưa có HTTP API có kiểm quyền
- ❌ Chạy `run_eval.py` / `run_simulator.py` từ web — tốn LLM thật, chạy phút–giờ
- ❌ Dashboard doanh thu / tỷ lệ chốt — không có dữ liệu outcome/revenue
- ❌ Viết lại agent, prompt, graph, memory, guardrails, eval
- ❌ Dataset generation, TTS, ASR training

> ⚠️ **Ngoại lệ cần cân nhắc:** `POST /improvement/c5-demo` **đã tồn tại** và chạy 4 subprocess
> gồm một lượt eval LLM thật (timeout 300 s/bước). Nó bị gate bởi `API_C5_DEMO_ENABLED` (mặc
> định `false`). Website có thể phơi nó ra **chỉ khi** user đồng ý — xem [Q-04](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-04).

## 6. Ba việc phải quyết trước khi Agent 2 code

1. **Website thay thế hay sống song song với Streamlit?** → [Q-01](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-01)
2. **Có triển khai auth trong MVP không?** Nếu không, cam kết chỉ chạy localhost/VPN → [Q-02](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-02)
3. **Mô hình triển khai: cùng origin (cần sửa ~5 dòng `api/app.py`) hay hai origin + proxy?** → [Q-03](10_RISKS_GAPS_AND_ASSUMPTIONS.md#q-03)
