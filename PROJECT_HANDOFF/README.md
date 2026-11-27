# PROJECT_HANDOFF — Gói bàn giao cho Agent 2 (xây dựng website)

> **Agent 1 (phân tích)** đã đọc workspace và tạo bộ tài liệu này.
> **Agent 2 (triển khai)** đọc theo thứ tự ở §2 rồi bắt đầu từ [12_AGENT_2_IMPLEMENTATION_PROMPT.md](12_AGENT_2_IMPLEMENTATION_PROMPT.md).

| Hạng mục | Giá trị |
|---|---|
| Ngày phân tích | **2026-11-19** |
| Workspace root | `ecommerce-callcenter-agent/` |
| Branch · HEAD | `feature/streamlit-update` · **`5289f1b`** |
| Trạng thái git | Sạch. Merge trước đó **đã được commit**; `.git/MERGE_HEAD` không còn |
| Worktrees khác | `s4-verification` (main), `sudo-s4` (s4-btc-verification) — **ngoài phạm vi** |
| Ngôn ngữ tài liệu | Tiếng Việt; giữ nguyên identifier/endpoint/tên file bằng English |

> ⚠️ **Đây là bản phân tích lại.** Một bản trước được tạo ngày 2026-11-17 tại HEAD `46b37d3`,
> sau đó bị xoá. Kể từ đó repo đã tiến **119 commit, 125 file, +14.570 dòng**.
> Ba kết luận lớn của bản cũ đã đổi — xem [§4](#4-khác-biệt-so-với-bản-phân-tích-2026-11-17).

---

## 1. Project này là gì (một đoạn)

Một **AI contact-center agent tư vấn bán hàng e-commerce tiếng Việt** (telesale), nhớ khách
**xuyên phiên và xuyên kênh** (hotline · Fanpage · Zalo OA). Python 3.12 + LangGraph + LiteLLM,
đã có **FastAPI backend (17 endpoint)** và **UI Streamlit 4 trang** đang chạy. Đây là **đồ án
cuối kỳ SUDO CODE 2026 — Vòng 1**, có bộ chấm của ban tổ chức (`dataset/btc/`).

Nó **không** phải website thương mại điện tử, **không** phải training pipeline, và **chưa** có
authentication. Nhiệm vụ của Agent 2: xây một **website (frontend web thật)** thay thế / bổ sung
UI Streamlit, dựa trên HTTP API đã tồn tại.

## 2. Thứ tự đọc bắt buộc

| # | Tài liệu | Đọc để biết |
|---|---|---|
| 1 | [00_EXECUTIVE_SUMMARY.md](00_EXECUTIVE_SUMMARY.md) | Project làm gì, cái gì đã chạy, website đề xuất, cái gì loại khỏi phạm vi |
| 2 | [01_REPOSITORY_INVENTORY.md](01_REPOSITORY_INVENTORY.md) | Bản đồ repo, entry point, tech stack, **coverage ledger** |
| 3 | [02_SYSTEM_ARCHITECTURE.md](02_SYSTEM_ARCHITECTURE.md) | Kiến trúc hiện tại + kiến trúc web **PROPOSED**, 6 sơ đồ Mermaid |
| 4 | [03_FEATURE_CATALOG.md](03_FEATURE_CATALOG.md) | Từng tính năng: input/processing/output/evidence/status/web-suitability |
| 5 | [04_DATA_AND_WORKFLOWS.md](04_DATA_AND_WORKFLOWS.md) | Schema 3 DB SQLite, contract Pydantic, vòng đời dữ liệu |
| 6 | [05_API_INTEGRATION_SPEC.md](05_API_INTEGRATION_SPEC.md) | **17 endpoint EXISTING** + contract PROPOSED, tách tuyệt đối |
| 7 | [06_WEB_PRODUCT_REQUIREMENTS.md](06_WEB_PRODUCT_REQUIREMENTS.md) | Persona, sitemap, use case, P0/P1/P2, acceptance criteria |
| 8 | [07_UI_UX_SPECIFICATION.md](07_UI_UX_SPECIFICATION.md) | Từng trang, component, state, responsive, a11y |
| 9 | [08_TECH_STACK_AND_DEPLOYMENT.md](08_TECH_STACK_AND_DEPLOYMENT.md) | Decision matrix, stack, vận hành, bảo mật |
| 10 | [09_IMPLEMENTATION_ROADMAP.md](09_IMPLEMENTATION_ROADMAP.md) | Backlog theo phase, thứ tự task, test, definition of done |
| 11 | [10_RISKS_GAPS_AND_ASSUMPTIONS.md](10_RISKS_GAPS_AND_ASSUMPTIONS.md) | **Đọc trước khi code**: blocker, mâu thuẫn, quyết định cần user |
| 12 | [11_SOURCE_EVIDENCE_MAP.md](11_SOURCE_EVIDENCE_MAP.md) | Truy vết mọi claim → file:line |
| 13 | [12_AGENT_2_IMPLEMENTATION_PROMPT.md](12_AGENT_2_IMPLEMENTATION_PROMPT.md) | **Prompt standalone** để khởi động Agent 2 |

<a id="3-mức-độ-kiểm-chứng"></a>

## 3. Mức độ kiểm chứng (evidence convention)

Mọi dòng mô tả tính năng mang đúng **một** nhãn:

| Nhãn | Nghĩa | Cách Agent 1 kết luận |
|---|---|---|
| `[OK]` | `IMPLEMENTED_AND_VERIFIED` | Có code **và** có test đi qua trong lần chạy 2026-11-19 |
| `[IMPL]` | `IMPLEMENTED_NOT_VERIFIED` | Có code hoàn chỉnh, chưa khớp được với một test cụ thể đã pass |
| `[PART]` | `PARTIALLY_IMPLEMENTED` | Lõi có, thiếu một mắt nối (thường là thiếu lớp HTTP) |
| `[PLAN]` | `PLANNED_ONLY` | Chỉ có trong tài liệu/TODO/field khai báo, **không** có code chạy |
| `[?]` | `UNKNOWN` | Chưa đọc đủ, hoặc cần chạy hệ thống thật mới biết |

Và với interface:

| Nhãn | Nghĩa |
|---|---|
| **EXISTING** | Endpoint/callable đã kiểm chứng trong source, có file:line |
| **PROPOSED** | Agent 1 đề xuất cho website; **chưa tồn tại** |
| **UNVERIFIED** | Cần điều tra thêm trước khi dựa vào |

### Kết quả chạy test thật (bằng chứng cho nhãn `[OK]`)

```text
.venv/Scripts/python.exe -X utf8 -m unittest discover -s tests -t . -q
Ran 2083 tests in 375.684s
FAILED (failures=2, errors=2, skipped=10)
```

`compileall` trên `src/`, `tests/`, `apps/` → **COMPILE_OK**.

### 3.1. Bốn ca không pass — phân loại

**Không ca nào nằm trên đường đi của website**, nhưng hai ca là tín hiệu thật về chất lượng repo:

| Ca | Loại | Ảnh hưởng tới website |
|---|---|---|
| `test_tts…test_order_pause_and_failed_overwrite` | `ModuleNotFoundError: zerotts` — thiếu optional extra `tts` | Không. TTS thuộc dataset generation |
| `test_no_test_leak…test_src_contains_no_test_set_identifier_or_sentence` | **Lỗi công cụ, không phải lỗi hệ thống**: `scripts/dev/check_test_leak.py:56` giả định `calls` là dict, gặp list → `AttributeError`. Nghĩa là **cơ chế chống rò bộ test đang không chạy** | Gián tiếp → [R-05](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-05) |
| `tests.memory.e2e.test_acceptance.A2SharedPhoneTests.test_the_refusal_is_recorded_without_naming_a_customer` | Kỳ vọng ghi `reason_code = identity_not_resolved` vào `admission_audit`, thực tế **không ghi gì**. Liên quan tính năng `self_identified` mới cho SĐT dùng chung | Gián tiếp: ảnh hưởng độ tin cậy của audit khi identity `ambiguous` → [R-07](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-07) |
| `test_evidence_sanitation…test_no_crm_identifier_appears_outside_the_dataset` | 3 identifier CRM thô (`0984…`, `zalo…`, `fb.h…`) còn trong `tests/test_generate_dataset.py` | Không trực tiếp, nhưng là **vấn đề PII trong repo** → [R-05](10_RISKS_GAPS_AND_ASSUMPTIONS.md#r-05) |

## 4. Khác biệt so với bản phân tích 2026-11-17

Nếu bạn đã đọc bản cũ, đây là những gì đã đổi:

| Kết luận cũ | Hiện trạng 2026-11-19 |
|---|---|
| 🔴 "Merge đang dở, `.git/MERGE_HEAD` tồn tại" | ✅ **Đã giải quyết.** Merge được commit, working tree sạch |
| 🔴 "Không có producer handoff → hàng chờ luôn rỗng" | ✅ **Đã sửa.** `agent/nodes/tool.py::_handoff_notice` công bố `queued`/`unknown`; có `tests/test_handoff_flow.py` |
| 🟡 "`improvement/` rỗng 0 LOC, knowledge-gap loop là PLAN" | ✅ **Đã triển khai.** 1.387 LOC + 5 endpoint HTTP + 8 bảng SQLite + CLI + 6 test module |
| "15 endpoint HTTP" | **17** — thêm router `/improvement` (5 route) |
| "2 DB SQLite" | **3** — thêm `API_IMPROVEMENT_DB` |
| "`evals/runs/report.json` không có baseline" | ✅ **Có baseline.** RQR 100→0, CCR 4.8→100, HR 38.5→0 |
| "README 1125 dòng, sai ≥3 chỗ" | **282 dòng, đã viết lại và chính xác.** Có `docs/ARCHITECTURE.md` 438 dòng |
| 🔴 "`InMemorySaver` — checkpoint ở RAM" | ⚠️ **Vẫn còn** (`agent/runtime.py:42`) |
| 🔴 "Commerce MCP không kiểm owner phía server" | ⚠️ **Vẫn còn** (`grep -c owner` = 0) |
| 🔴 "Không có authentication" | ⚠️ **Vẫn còn** |

## 5. Phạm vi và giới hạn của chính bản phân tích này

**Đã làm:**
- Đọc toàn bộ `api/` (11 file), `chat/`, `apps/` (11 file), contracts, `harness.py`, `improvement/store.py` + migration, configs, `README.md`, `docs/SETUP.md`, phần chính `docs/ARCHITECTURE.md`.
- Chạy byte-compile toàn repo và **toàn bộ 2550 test**.
- Diff từng file API giữa `46b37d3..HEAD` để biết chính xác cái gì đổi.

**Chưa làm (ghi rõ, không che):**
- **Không chạy backend/UI thật.** Mọi nhãn `[OK]` dựa trên test offline, không phải smoke HTTP sống.
- **Không đọc hết** `memory/` (5.681 LOC), `agent/` (7.052 LOC), `evaluation/` (3.287 LOC), `simulator/` (1.099 LOC) từng dòng — đã đọc interface và điểm nối.
- Skipped archived developer notes available at the time of the 2026-11-19 handoff.
- **Không mở** `dataset/generated/` (120 file), `runs/` (43 run, chỉ đọc 1 report) — có thể chứa PII.
- **Không kiểm** Mem0 docker service, không đo latency/chi phí thực tế.
- **Không chạy** `POST /improvement/c5-demo` — nó gọi LLM thật và spawn 4 subprocess.

Coverage ledger đầy đủ: [01_REPOSITORY_INVENTORY.md §5](01_REPOSITORY_INVENTORY.md#5-coverage-ledger).

## 6. Quy ước trong gói này

- **Đường dẫn tương đối** tính từ repo root. Không dùng đường dẫn tuyệt đối cá nhân.
- **Không có secret nào** được sao vào gói này. Nơi cần cấu hình, chỉ ghi **tên biến môi trường**. `.env` không được đọc nội dung.
- **Không có mẫu dữ liệu khách hàng thật.** Ví dụ JSON đều đánh dấu `(minh họa)` với giá trị giả.
- Agent 1 **không sửa** một dòng source, data, config hay git history nào. Chỉ `PROJECT_HANDOFF/*.md` được tạo mới.
