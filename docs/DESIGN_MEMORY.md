# Thiết kế bộ nhớ dài hạn — Profile, Episodic và Journey

> **Trạng thái: `DESIGNED / PROPOSED` — chờ mentor duyệt. Research & Design ONLY.**
> QA vòng 2 đã đóng 12 mâu thuẫn nội tại ([§13.1](#131-qa-log--12-mâu-thuẫn-nội-tại-đã-đóng)) và phủ
> đủ 9 điểm consistency check của kế hoạch memory-first.
>
> Năm mức **không được đánh đồng**: `DESIGNED` → `PROPOSED` → `APPROVED` → `IMPLEMENTED` → `MEASURED`.
> Tài liệu này ở hai mức đầu. **Commit không phải bằng chứng mentor đã duyệt**, và không có dòng code
> runtime nào của memory tồn tại. Chưa chạy benchmark.
> Không có implementation runtime. Task này **không** thêm dependency, không tạo bảng, không viết
> `mcp-memory`, không sửa `run_eval.py`, không sửa module nào ngoài
> `src/ecommerce_callcenter_agent/memory/README.md`.
> Mọi khẳng định "as-is" đã được đối chiếu tại **HEAD `7ee9b53`, working tree clean**.
>
> Owner: Lan (@nttuyetlan) · 2026-11-01 · Phạm vi: M1

| Tài liệu | Nội dung |
|---|---|
| **DESIGN_MEMORY.md** (file này) | Ranh giới, 4 pipeline, 5 trách nhiệm ghi, mô hình tin cậy, WHEN/EXTRACT/HOW, read path, security, walkthrough, contract delta, decision log |
| [DESIGN_MEMORY_STORE.md](DESIGN_MEMORY_STORE.md) | ADR SQLite vs Mem0, 15 tiêu chí, nguồn chính thức, điều kiện xem lại |
| [DESIGN_MEMORY_SCHEMA.md](DESIGN_MEMORY_SCHEMA.md) | Schema logic, KeyRegistry 15 key, bản ghi ví dụ, projection BTC, contract `mcp-memory` |
| [../src/ecommerce_callcenter_agent/memory/README.md](../src/ecommerce_callcenter_agent/memory/README.md) | Ghi chú trong package |

Đối chiếu: [architecture.md §2–3](architecture.md) · [technology_decisions.md](technology_decisions.md) ·
[business_process_spec.md §4, §6](business_process_spec.md) · [tool_contract.md](tool_contract.md) ·
[communication_contract.md](communication_contract.md) ·
[dataset/btc/DIEU-CHINH-DE.md](../dataset/btc/DIEU-CHINH-DE.md) ·
[dataset/btc/GIAI-DAP-MENTOR.md](../dataset/btc/GIAI-DAP-MENTOR.md)

---

## 1. Mười quyết định nền

| # | Quyết định | Lý do một dòng |
|---|---|---|
| **D1** | **SQLite là system of record**; không dùng Mem0 ở M1 | Mem0 để **LLM** quyết `ADD/UPDATE/DELETE`, trái tiền đề `technology_decisions.md §1` ("code quyết định… ghi nhớ"). Chi tiết + điều kiện đổi: [STORE](DESIGN_MEMORY_STORE.md) |
| **D2** | **Ba tầng memory** (Working / Profile / Episodic) như `technology_decisions.md §3`; **Journey là entity nghiệp vụ**, không phải tầng thứ tư | Procedural prompt/KB đã thuộc Knowledge Gap Loop, không mở subsystem mới |
| **D3** | **Ghi real-time theo lượt là đường chính**; background consolidation là tối ưu hoá | `GIAI-DAP-MENTOR.md` Team 5 Q3: *"Working memory ghi theo từng lượt (không đợi kết thúc cuộc gọi)… Lưu real-time giữa cuộc gọi và store là cách được khuyến khích"*. Handoff giữa cuộc phải dựng brief từ trạng thái hiện tại |
| **D4** | **Episode = một phiên tương tác logic**, chứa 0..N event; `btc_call_ref` là locator riêng | Đáp `§6.2` "tóm tắt từng cuộc gọi" và precompute brief (DIEU-CHINH-DE §6) mà không trùng `messages` |
| **D5** | **Bốn pipeline**: D (CRM federation) · A (real-time) · B (consolidation, tuỳ chọn) · C (recall có quyền) | CRM đã chứa `sessions[]`/`orders[]`, và kịch bản ẩn có `seed_history` → cần một đường nạp lịch sử ngoài lượt live |
| **D6** | **Khoá khách là `customer_ref`, chỉ khi `identity.status == "resolved"`** | Fixture BTC có **hai khách dùng chung một SĐT** (`C034`, `C035`). `§4.6` flag "Cần xác minh danh tính" → *"không nhắc lịch sử, không ghi hồ sơ"* |
| **D7** | **Không lưu định danh trực tiếp, không lưu token `[[...]]`** | `PIIVault` là session-local, không persist → token thành rác và có thể trỏ sang **người khác** sau restart |
| **D8** | **TTL theo `call_date` nghiệp vụ**; `recorded_at` chỉ audit | Chạy lại kịch bản `2026-10-15` phải cho kết quả không đổi |
| **D9** | **Một công tắc baseline duy nhất ở biên CRM** (§6) | `technology_decisions.md §5` + `architecture.md §197, §239`: baseline **không đọc lịch sử qua CRM** |
| **D10** | **Bảo đảm ghi: nguyên tử trong một transaction SQLite trên một host; effectively-once theo `write_key`; không exactly-once qua crash** | Giữ đúng mức trung thực `architecture.md §3` đã đặt cho tool ghi đơn |

---

## 1.1. Bản đồ workstream và cổng duyệt

Kế hoạch memory-first chia việc thành sáu workstream. Bảng này ánh xạ chúng sang mục của tài liệu và
sang cổng phải đạt, để người review biết đọc ở đâu và chấp nhận cái gì.

| WS | Nội dung | Ở đâu | Gate PASS khi |
|---|---|---|---|
| **M1 Profile** | KeyRegistry, vòng đời fact, confirmation, TTL, conflict, provenance | §2, §8; [SCHEMA §1–2](DESIGN_MEMORY_SCHEMA.md) | Fact có source + lifecycle + revision + TTL; có rule promotion và conflict; có mẫu khách đổi ý; nguồn CRM thiếu turn được mô tả |
| **M2 Episodic** | Episode/Event, Journey, quote, summary, thời gian | [SCHEMA §3–5](DESIGN_MEMORY_SCHEMA.md) | Chốt đơn vị Episode; event incremental; interruption; quote *đã truyền đạt*; phân biệt session/call; liên kết đa kênh |
| **M3 Write** | 5 tầng, WHEN/EXTRACT/HOW, atomicity, dedup, lỗi | §7, §8 | Đủ I/O 5 tầng; promotion không no-op; dedup; concurrency; unknown; privacy; reject/defer có nơi ghi |
| **M4 Recall** | Exact/recency, stale, manifest, brief projection | §9 | Stale không bị lọc mất; trusted ≠ agent-safe; `must_not_ask` suy từ memory; 11 export key; isolation full/baseline |
| **M5 Store ADR** | SQLite vs Mem0, 15 tiêu chí | [STORE](DESIGN_MEMORY_STORE.md) | 15 tiêu chí có evidence/assumption; deployment variant cụ thể; recommendation + trigger đổi |
| **M6 Validation** | Walkthrough, 7 tiêu chí nghiệm thu | §11, §14 | W01–W05 có state before/after; toàn bộ W có expected behavior; không nhận đã chạy test |

**Thứ tự:** M1 và M2 trước (domain), rồi M3/M4 (engine), rồi M5/M6. M5 có thể nghiên cứu song song nhưng
**không** thay cho việc thiết kế domain.

| Milestone | Đạt khi | Trạng thái hiện tại |
|---|---|---|
| **A — Domain Locked** | M1 + M2 PASS | Đề xuất xong, chờ duyệt |
| **B — Write Locked** | M3 PASS, không còn câu hỏi WHEN/EXTRACT/HOW để ngỏ | Đề xuất xong, chờ duyệt |
| **C — Recall Locked** | M4 PASS, đọc đúng, stale đúng, không rò PII | Đề xuất xong, chờ duyệt |
| **D — ADR Locked** | M5 PASS | Đề xuất xong, chờ duyệt |
| **E — Mentor-ready** | M6 PASS, 3+1 docs đối chiếu được 7 tiêu chí | **Ở đây** — chờ mentor |

**Ranh giới không được biến thành workstream.** Identity, Orchestrator, MCP/Storage, Evaluation, CRM và
Commerce chỉ xuất hiện như **dependency có owner và acceptance contract** ở §12. Task này không mở task
sửa code nào trong số đó.

## 2. Memory này là gì và không là gì

Năm nguồn dữ liệu **không** thay thế nhau. Ranh giới này là tiền đề của mọi phần sau.

| Tầng | Nguồn sự thật cho | Vòng đời | Hiện trạng code |
|---|---|---|---|
| **Working state / checkpoint** | Diễn biến **phiên đang chạy**: messages, perception, `confirmed_slots`, `pending_items`, `cart` | Một phiên | `agent/state.py`, `agent/runtime.py` |
| **Profile/Fact** | **Đặc điểm bền của người**: xưng hô, sở thích, ràng buộc, khu vực giao, ngân sách | Nhiều phiên, có TTL | Chưa có |
| **Episodic** (+ Journey, QuoteHistory) | **Chuyện đã xảy ra**: tóm tắt phiên, kết quả, việc còn lại, giá đã báo | Nhiều phiên | Chưa có |
| **CRM** (`crm.get_customer`) | **Định danh** + liên lạc chính thức + `sessions[]` + `orders[]` lịch sử | Seed BTC, **chỉ đọc** | `mcp_servers/commerce_server.py` |
| **Commerce tools** | **Giá, KM, tồn kho, trạng thái đơn** hiện hành | Theo `on=call_date`, gọi mỗi lần cần | 4 tool đọc đã chạy |

Bốn quy tắc rút ra:

1. **Memory không bao giờ là nguồn giá/KM/tồn/đơn.** Call Brief được nói *"lần trước anh quan tâm AirPure X"* nhưng **phải** gọi `inventory.check` + `pricing.get_quote` trước khi nói còn hàng hay còn ưu đãi (DIEU-CHINH-DE §6).
2. **Checkpoint không thay Profile/Episodic**, và Profile/Episodic không thay CRM.
3. **Memory không duplicate CRM.** CRM `sessions[]` đã là episodic; xem Pipeline D (§5.1).
4. **Lịch sử báo giá *được* lưu** (`§6.2` nhóm 4, "luôn giữ") nhưng **luôn là lịch sử có ngày** — không bao giờ là giá hiện hành.

---

## 3. As-is / To-be — không nhầm thiết kế với triển khai

| Thành phần | Hiện trạng tại HEAD `7ee9b53` | Thiết kế đích / dependency |
|---|---|---|
| **MCP authorization** | `trusted_context` chỉ kiểm **client-side** (`tools/mcp_client.py:335`); `_invoke` (`:370–377`) chỉ truyền `(mcp_name, args)`; `commerce_server.py` **không** có kiểm quyền — `visibility` chỉ là `meta` để client tự ẩn tool | **CD-01 đã chốt: phương án B — M1 dùng một lớp authorization ở harness.** Tài liệu gọi đúng tên là **single-layer trust boundary**, kèm threat model và residual risk (§7). Nâng cấp sang kênh credential server-side (CD-01A) chỉ mở khi có trigger ở [STORE §5](DESIGN_MEMORY_STORE.md) |
| **BTC call/turn locator** | `AgentRequest` chỉ có `session_id`, `turn_id`, `channel`, `call_date`, `identifiers`; `grep -rn "call_1" src/` → **rỗng** | **CD-02.** Runner giữ `(run_id, session_id, turn_id) → (call_key, turn_index)`; nếu không đủ thì thêm trusted locator vào request contract |
| **Output BTC** | `AgentResponse` có **8 field**; cả `AgentResponse` và `AgentState` **không** có `questions`, `claims`, `facts_used`, `memory_writes`, `latency`, `call_brief`, `call_brief_latency_ms`, `customer_input_mode`, `journey` | **CD-03.** Typed trace/brief projection; sửa `contracts.py`, `state.py`, `runtime.py` ở task triển khai riêng |
| **Profile write result** | `ProfileUpdate.status` chỉ `pending \| failed` | **CD-04.** Thêm `applied` + `version`/receipt; `applied` chỉ sau durable commit |
| **`confirmed_slots`** | Khai báo ở `state.py`, khởi tạo `{}` ở `runtime.py`, lọc ở `identity/context.py`, nhưng **không node nào ghi** | **Chặn §8.3 và §9.4.** Orchestrator phải có writer xác nhận slot. Không mô tả `confirmed` từ working state như đã có |
| **`stage`** | Gán **một lần**, `runtime.py:125` = `"S1"`; không có đường S2–S6/H1 | Không dùng `stage` làm trigger đóng Episode cho tới khi có owner |
| **Checkpoint bền** | `runtime.py:8,30` dùng `InMemorySaver` | `defer` trong working state **không bền** qua restart. `langgraph-checkpoint-sqlite` chưa có trong dependencies |
| **`mcp-memory`** | `mcp_servers/memory_server.py` tồn tại nhưng **0 byte**; `configs/mcp.json` chỉ có entry `commerce` | Đích là **điền** file đó + thêm entry, không tạo file mới |
| **Shared-phone identity** | ⚠️ **Lỗi P0 đang tồn tại.** `matches[*].customer_data` giữ `sessions`/`orders` và đi vào `SystemMessage` trước khi xác minh danh tính | **Dependency Identity/Security, không thuộc task này.** Phải vá tại `identity_node`/trước prompt — không phải ở memory layer. Xem §10.1 |
| **Write tool commerce** | Chỉ 4 tool đọc; không có `order.create/update/status`, `schedule.callback`, `handoff.transfer` | Ngoài phạm vi task này, nhưng chặn TSR nhiều ca — xem §12 |

---

## 4. Bốn pipeline

```mermaid
flowchart TD
  CRM["CRM: customer · sessions[] · orders[] · seed_history"]
  MSG["Live: messages · perception · tool outcomes · working state"]
  GATE{"CRM history disclosure gate<br/>§6 · baseline switch · P0 fix"}
  D["D — CRM federation / approved seed"]
  A["A — Real-time memory formation"]
  DB[("SQLite<br/>Profile · Episode · Journey · Quote · Ledger")]
  B["B — Consolidation (tuỳ chọn, TẮT trong eval)"]
  C["C — Authorized selective recall"]
  subgraph TRUST["Vùng TRUSTED — được chứa raw phone/địa chỉ theo schema BTC"]
    BR["Call Brief (BTC schema)"]
    HO["Handoff Brief (BTC schema)"]
    TL["Memory Timeline (UI nhân viên)"]
  end
  SAFE["Agent-safe projection<br/>mask PII · bỏ field trusted-only · 1–3 fact cho lời mở"]
  CTX["Working context → Agent / LLM prompt"]
  TRACE["BTC trace: memory_writes · facts_used · questions"]
  COM["Commerce MCP — nguồn sự thật hiện hành"]

  CRM --> GATE --> D --> C
  D -.->|"import chỉ khi được duyệt"| DB
  MSG --> A --> DB
  A --> TRACE
  DB --> B -.->|"commit có quyền, ngoài eval"| DB
  DB --> C
  C --> BR & HO & TL
  C --> TRACE
  BR --> SAFE
  HO --> SAFE
  SAFE --> CTX
  CTX <--> COM
  CTX --> MSG
```

**Trusted brief ≠ thứ đưa vào prompt.** `call_brief.schema.json` **required** `customer_phone`, và
`handoff_brief.schema.json` đòi `^0[0-9]{9}$` — nên hai object đó **phải** chứa SĐT dạng gốc. Nhưng
`architecture.md §3` cấm raw identifier vào model context. Hai yêu cầu này chỉ cùng tồn tại nếu có **hai
artifact khác nhau từ cùng một lần recall**:

| | Trusted BTC brief | Agent-safe projection |
|---|---|---|
| Người/hệ nhận | Bộ chấm BTC, UI nhân viên, `handoff.transfer` | LLM prompt, log |
| `customer_phone` | **Giá trị gốc** (bắt buộc theo schema) | **Loại bỏ** hoặc thay bằng ref |
| `profile_facts` | Đầy đủ theo `row_cap` | Lọc `pii_class`, chỉ phần cần cho lượt này |
| Fact nhắc trong lời mở | Không giới hạn trong payload | **1–3** (J01) |
| Nơi tạo | Pipeline C, vùng trusted | Một bước chiếu **sau** brief, trước khi dựng prompt |

Nếu nối thẳng `Call Brief → prompt` thì raw PII vào LLM; nếu mask ngay trong brief thì fail JSON Schema và
mất TSR ca `chuyen_may`. Vì vậy mũi tên trong sơ đồ **luôn** đi qua `SAFE`.

| | Pipeline | Hợp đồng |
|---|---|---|
| **D** | CRM History Federation / Seed | `identity resolved → CRM trusted response → gate §6 → dedup theo (source_system, source_session_ref) → normalize time/channel/outcome → merge không double count → read projection`. **Baseline: tắt.** **Đã chốt: read-through federation** — không nhân bản CRM vào DB ở M1 (Q4) |
| **A** | Real-time Memory Formation | `turn → L1..L5 → commit → receipt → memory_writes`. Đường **chính** (D3). Mỗi commit có `btc_source_locator` |
| **B** | Consolidation | LLM tổng hợp nhiều phiên thành **candidate**, không ghi trực tiếp. **TẮT quyền commit trong mọi cấu hình chấm** (§8.5) |
| **C** | Authorized Selective Recall | `verified subject → authorize → exact/temporal retrieval → lọc TTL/quyền → projection theo consumer → safe context + recall_manifest` |

**Pipeline D không áp dụng L1–L5 nguyên xi.** Read path có bước riêng; nhưng mọi *write* xuất phát từ D vẫn phải qua L3/L4/L5 như write live.

---

## 5. Vì sao cần Pipeline D

`scenario_format.md`: `seed_history` = *"phiên cũ (**từ CRM**) cần nạp trước khi gọi — TTL, khách cũ"*. Và `mock_tools.py:51–53` cho thấy `crm_get_customer` trả về:

```json
"orders":   [{"order_id":"OD188213","sku":"SKU-AP-X-2024","price_vnd":4290000,
              "date":"2026-02-17","status":"delivered"}],
"sessions": [{"session_id":"S-OLD-1","date":"2026-02-17","channel":"hotline",
              "summary":"Mua AirPure X bản 2024 giá 4.290.000đ, phòng 20m², địa chỉ giao: …",
              "outcome":"chot_don"}]
```

CRM **đã** chứa `{session_id, date, channel, summary, outcome}` với `outcome` dùng đúng enum BTC. Ba hệ quả:

1. Lịch sử của bộ ẩn **không** đến từ lượt live nào → phải có đường nạp riêng.
2. `n_previous_sessions` ở `call_1` của kịch bản ẩn **chỉ có thể** lấy từ CRM.
3. Phải chốt: federation hay import.

**Đã chốt (Q4): read-through federation.**

| Phương án | Ưu | Rủi ro |
|---|---|---|
| **Read-through federation — CHỌN** | Không nhân bản raw CRM; luôn mới; giảm phức tạp sync/xoá; không phát sinh nghĩa vụ erasure trên bản copy | Phụ thuộc latency tool CRM trong ngân sách ≤5s; summary CRM **không có provenance theo lượt** |
| Approved import/seed — **để sau** | Ổn định khi CRM chậm; dễ liên kết Journey và index | Phải có dedup/refresh/erasure; dễ copy quá nhiều dữ liệu nhạy cảm |

**Trigger mở lại lựa chọn import:** nếu đo được CRM read-through làm Call Brief vượt ngân sách ≤5s, hoặc cần index xuyên khách mà federation không đáp ứng. Khi đó mọi write từ import vẫn phải qua L3/L4/L5 và chịu `DeletionMarker`.

Fact nhập từ CRM mang `source_kind = crm_historical` và `verification_status = imported_historical` — **không** được tô lại thành bằng chứng xác nhận trong phiên.

---

## 6. G1 — Baseline gating: một biên dữ liệu, hai cấu hình

Ba chỗ trong tài liệu nói cùng một điều:

```
technology_decisions.md:69   baseline_no_memory … "không nạp profile/episode/brief/
                              LỊCH SỬ QUA CRM hoặc RAG"
architecture.md:197          "không đọc lén lịch sử riêng qua CRM"
architecture.md:239          "baseline không được lén đọc memory qua CRM"
```

Nhưng `crm.get_customer` trả `sessions[]` + `orders[]` **trong cùng response** với identity, và baseline **vẫn phải chạy identity** (`architecture.md:197`: *"vẫn chạy identity, policy và commerce theo cùng điều kiện"*).

**Thiết kế:** một **CRM history disclosure gate** ngay sau response `crm.get_customer`, trong vùng trusted, **trước `identity_node`/orchestrator/prompt**. Đây là điểm kiểm soát duy nhất cho nhánh dùng lịch sử — và **cùng một cơ chế vá luôn P0** ở §10.1.

| Bước | `full` | `baseline_no_memory` |
|---|---|---|
| CRM resolve identity | Có | **Có**, cùng logic nhận dạng và policy |
| `sessions[]` / `orders[]` trong response | **Không** vào prompt khi còn ambiguous; sau verified mới release theo quyền qua D/C | **Strip ngay tại biên**, trước mọi agent-facing context |
| Pipeline D, C, Profile/Episode/Brief/Timeline | Cho phép theo verified subject | **Tắt toàn bộ**: history read, CRM seed, memory brief/retrieval. Không có đường phụ qua RAG hay prompt cached |
| Pipeline A (long-term write) | Commit theo lượt + trace | Không ghi/đọc long-term. **Working state vẫn hoạt động bình thường** |
| Pipeline B | Tuỳ chọn, tắt trong eval | Tắt |
| Commerce tool | Theo cùng điều kiện/quyền | **Vẫn hoạt động** theo cùng điều kiện — `technology_decisions.md §5`: *"không tắt tool để làm baseline yếu giả tạo"* |
| `n_previous_sessions`, `is_returning` | Tính sau dedup CRM ∪ memory | Không nạp brief; agent xử sự như khách mới |

**Bất biến kiểm được:** trace của `baseline_no_memory` không có `facts_used` lịch sử và không có `call_brief`; trace của `full` chỉ có history của subject **đã verified**. So sánh B0 vs B1 **không hợp lệ** nếu gate bị bỏ qua — và `technology_decisions.md:71` đòi bằng chứng *"RQR giảm tương đối ≥40%"* dựa trên đúng phép so sánh này.

---

## 7. Năm trách nhiệm khi ghi (L1–L5)

```mermaid
flowchart TD
  subgraph HOST["Harness — vùng trusted, có SessionTrust"]
    L1["L1 Source Assembly<br/>truy nguồn · lọc _internal_* · chuẩn hoá business time · chặn raw PII"]
    L2["L2 Candidate Extraction<br/>rule-based cho sự kiện cấu trúc; LLM chỉ ĐỀ XUẤT"]
    L3["L3 Admission Guard — CODE, không LLM<br/>verified subject · schema theo KeyRegistry · provenance · pii_class · confirmation"]
  end
  subgraph MCP["mcp-memory (CHƯA TRIỂN KHAI)"]
    L4["L4 Domain Decision — CODE<br/>create · update · supersede · delete · no-op<br/>TTL · conflict · dedup · expected_revision"]
    L5["L5 Persistence<br/>một transaction · UNIQUE invariant · operation_ledger"]
  end
  DB[("SQLite")]
  L1 --> L2 --> L3
  L3 -->|accept| L4 --> L5 --> DB
  L3 -.->|defer → pending_items| L1
  L3 -.->|reject → ledger + profile_update.failed| L1
  L5 -.->|receipt + committed_revision| L3
```

| Layer | Input | Output | Owner | Ranh giới |
|---|---|---|---|---|
| **L1** | message, perception, tool result, working state, authorized CRM facts | `evidence_bundle` đã redact, có attribution theo **ba trục** (§8.2) | Harness | Gán `source_kind` × `tool_outcome` × `confirmation_status` rời nhau. Lọc field `_`-prefix **độc lập** với Commerce MCP |
| **L2** | L1 bundle + cửa sổ giới hạn | `MemoryCandidate[]` ([SCHEMA §9](DESIGN_MEMORY_SCHEMA.md)) hoặc rỗng | Extractor | LLM **không** cấp danh tính, **không** set `confirmed`, **không** sinh SQL |
| **L3** | candidate + identity/authorization | `accept` \| `reject` \| `defer` + `reason_code`; điền `customer_ref`, `write_key` | Harness (cần `SessionTrust`) | **Không gửi `SessionTrust` sang MCP.** Không tin `customer_ref` do LLM nói |
| **L4** | candidate hợp lệ + revision hiện tại | quyết định `op` + `expected_revision` | Domain code | Tool timeout hay lời agent **không** là tool outcome đã commit |
| **L5** | write intent + `operation_id` | receipt `{commit_status, committed_revision}` | `mcp-memory` | **Một lớp authorization (CD-01B).** Server không tự xác thực principal ở M1 — xem §7.1. Không hứa exactly-once xuyên Commerce ↔ Memory |

**Vì sao L3 và L4 không gộp được:** L3 cần `SessionTrust` (vault, identity đã resolve) — thứ **chỉ tồn tại trong tiến trình harness** và không đi qua ranh giới MCP. Đẩy L3 sang server thì server buộc phải tin `customer_ref` do caller gửi. Đây là lý do cấu trúc. L4/L5 không tách xa hơn được vì L4 phải đọc trạng thái hiện tại rồi quyết định **nguyên tử cùng lúc** với ghi.

**Ba đường thoát, không đường nào làm fail lượt trả lời khách:**

| | Ghi vào đâu | Hành vi |
|---|---|---|
| `reject` | **`admission_audit`** (không PII, không `customer_ref`) | `profile_update.status='failed'`. Khách vẫn được trả lời |
| `defer` | **`admission_audit`** + working state | Candidate về `pending_items`/`confirmed_slots`; thử lại khi identity resolve hoặc lúc đóng episode. **Lưu ý:** `InMemorySaver` → defer **không bền** qua restart (§3) |
| `error` sau khi đã accept | `operation_ledger` với `commit_status` | Như reject, cộng giữ episode `open` để lần sau còn đóng lại |

**Hai sổ, không phải một.** `reject`/`defer` xảy ra **trước khi** L3 cấp `customer_ref` và `write_key` — ca
W4 có cả hai là `null`. Một sổ per-customer không ghi được những dòng đó. Nên `admission_audit` là sổ của
harness, khoá theo `candidate_id`/`business_session_ref`, **không** chứa `customer_ref` và không chứa
`typed_value` khi lý do là `pii_blocked`. `operation_ledger` chỉ nhận dòng đã có verified subject. Chi tiết
hai bảng: [SCHEMA §7.2](DESIGN_MEMORY_SCHEMA.md).

### 7.1. Mô hình tin cậy đã chốt — **một lớp** (CD-01B)

M1 dùng **single-layer trust boundary**: toàn bộ kiểm quyền nằm ở **L3 trong harness**. `mcp-memory`
thực thi contract (schema, transaction, CAS, idempotency) nhưng **không** tự xác thực caller. Gọi đúng tên
như vậy, không gọi là "hai lớp".

**Vì sao chọn B ở M1.** Cơ chế `trusted_context` hiện có chỉ được kiểm client-side
(`tools/mcp_client.py:335`); `_invoke` (`:370–377`) chỉ truyền `(mcp_name, args)` và FastMCP stdio không
mang principal. Làm server-side enforcement đúng nghĩa cần một kênh credential mới — đó là hạ tầng chưa
có, và M1 là demo một máy một tiến trình (`technology_decisions.md §1`).

**Threat model được chấp nhận:**

| Mối đe doạ | Ở M1 | Vì sao chấp nhận được |
|---|---|---|
| Model tự gọi `memory.read`/`memory.write` | **Chặn** — hai tool là `trusted`, không xuất hiện trong `list_tools()`, giống `crm_get_customer` hiện nay | Cơ chế `visibility` đã có và đã được test |
| Model bịa `customer_ref` trong tool args | **Chặn** — L3 lấy `customer_ref` từ identity đã resolve, không từ payload | Enforce bằng cấu trúc `MemoryCandidate` (`customer_ref` do L3 điền) |
| Một tiến trình khác trên cùng máy gọi thẳng `mcp-memory` qua stdio | **Không chặn được** | Residual risk. Cùng mức với `commerce_server.py` hiện tại; không hồi quy so với hiện trạng |
| Background job dùng lại `SessionTrust` của phiên đã evict | **Chặn bằng thiết kế** — §4 Pipeline B tắt quyền commit trong eval; ngoài eval cần service authorization riêng | Không dựa vào credential đã hết hiệu lực |

**Nâng cấp CD-01A khi nào:** có yêu cầu nghiệp vụ về ủy quyền độc lập, hoặc chạy nhiều tiến trình/nhiều
host — cùng trigger với điều kiện chuyển PostgreSQL ở [STORE §5](DESIGN_MEMORY_STORE.md). Khi đó bổ sung
kênh credential + server verify + chống replay, và cập nhật mục này.

---

## 8. WHEN · EXTRACT · HOW

### 8.1. WHEN — bảng quyết định

| Tình huống | Working state | Profile | Episodic / Journey | Trace |
|---|---|---|---|---|
| **Sau mỗi lượt** | Cập nhật slot thực sự | **Có thể** `set`/`supersede` nếu đã đủ xác nhận; không mặc định ghi tất cả | Event khi có tool thành công / cam kết / hẹn lại | `memory_writes` sau commit |
| Khách **xác nhận** sở thích, **cùng** giá trị đã `stated` | Confirm slot | **`confirmation_promotion`** — không phải `no-op` (§8.3) | `preference_confirmed` | `set` |
| Khách **xác nhận** một giá trị mới | Confirm slot | `supersede` | `preference_changed` | `supersede` |
| Khách **nói ra**, chưa xác nhận | Ghi slot `stated` | Ghi được, `confirmation_status='stated'` — **không** dùng để hành động | — | `set` |
| Khách **đổi ý** | Thay slot hiện hành | **supersede**, giữ revision cũ | `preference_changed` ghi cũ→mới | `supersede` |
| Khách **phủ nhận** một fact mà chưa nêu giá trị mới | Gỡ slot khỏi tập "đã biết" | `confirmation_status='disputed'`, revision mới, **không** xoá | `fact_disputed` kèm nguyên văn | `set` |
| **Tool committed** | Ghi kết quả thật | Chỉ fact bền suy ra được (vd `logistics.delivery_area`) | `tool_confirmed` + `CommerceReference` | `set` nếu có fact |
| **Tool timeout** | `unknown`, cần đối soát | **Không** ghi thành công giả | `tool_unknown`, `outcome='unknown'` | **Không có entry** |
| **Đã tra giá** nhưng agent chưa nêu với khách | Ghi kết quả tool | — | `tool_confirmed` thôi | **Không** ghi QuoteHistory |
| **Đã nêu giá với khách** (có `delivery_evidence`) | — | — | `quote_issued` + **QuoteHistory** | `set` cho `price_quoted_vnd`, `promo_code` |
| Đóng phiên tường minh | Mark closed | Flush `defer` còn hợp lệ | `summary_state='final'`, `outcome` theo enum BTC | write của flush |
| Mất kết nối / không có close | Giữ open | Không tự xác nhận | Event đã commit vẫn còn; `summary_state='none'` | — |
| **Identity ambiguous / đổi người** | Re-verify, hạn chế state | **Không read/write private** | **Không** gán cho ai; không tạo episode có `customer_ref` | Không entry |
| Retry cùng `turn_id` | Idempotent | `no-op` theo `write_key` | Không event trùng | **Không entry** |
| TTL hết / intent nguội | Mark stale | **Không** tự gia hạn | Journey → `stale` | — |
| Blocker **được giải quyết** | Gỡ flag | `resolved_at` + `resolution_event_ref` → thôi `active` **ngay** | Event giải quyết | `supersede` |
| Yêu cầu xoá đã xác minh | Chặn truy cập ngay | `delete`/tombstone theo scope | Xoá event/derived/index | `delete` khi đã commit |
| Hai kênh cùng sửa một fact | Revision-aware | CAS theo `expected_revision` | Giữ evidence mỗi kênh | Chỉ bên thắng có entry |
| **Nhánh baseline** | Bình thường | Không | Không | Không `memory_writes`, không `call_brief` |

> **Real-time theo lượt ≠ mỗi lượt phải ghi Profile.** Working state cập nhật mỗi lượt; long-term chỉ commit khi qua policy.

**Tiêu chí lưu / bỏ qua / chờ:**

- **Lưu:** có `source_turn_ref` + `source_text`, key có trong KeyRegistry, `pii_class ≠ forbidden`, `confirmation ∈ {stated, confirmed}`, identity `resolved`.
- **Bỏ qua:** `inferred`; giá/tồn/trạng thái đơn hiện hành (thuộc commerce); key ngoài registry; nhóm 7; trùng y nguyên fact `active` → `no-op`.
- **Chờ (defer):** identity chưa resolve; mâu thuẫn với fact `confirmed`; hai candidate xung đột trong cùng turn; registry đòi `confirm_required` mà chưa có xác nhận.

### 8.2. EXTRACT

**Nguồn, theo thứ tự ưu tiên:**

1. **`PerceptionResult.entities`** — tái sử dụng hoàn toàn. Đã có `name`, `value`, `source_turn_id`, và `perception/extract.py` **bắt buộc `source_text` là substring nguyên văn** của lượt nguồn, tiền/qty bị ép integer. Provenance của Profile thừa hưởng ràng buộc đã được test (`tests/test_perception.py`).
2. `confirmed_slots` — nâng `stated` → `confirmed`. **Dependency: chưa có writer** (§3).
3. `orchestration.tool_outcomes` / `tool_calls` — nguồn của `tool_confirmed` / `tool_unknown` và QuoteHistory.
4. `pending_items` — nguồn của `unresolved_items`.
5. CRM `sessions[]`/`orders[]` qua Pipeline D — `crm_historical`.

**Cửa sổ:** Profile candidate chỉ từ **turn hiện tại** (perception đã giới hạn vậy). Episode summary lấy toàn bộ message của phiên, đã mask, **một lần duy nhất lúc đóng**. Không bao giờ nạp lịch sử của ambiguous candidates.

**Rule hay LLM — phân công rõ:**

| Việc | Cách | Lý do |
|---|---|---|
| entity → canonical_key | **Rule**, qua `KeyRegistry.entity_map` | Xác định, test được, 0 token |
| nâng `confirmed` | **Rule**, đối chiếu `confirmed_slots` | Không để model tự phong |
| EpisodeEvent, QuoteHistory | **Rule**, từ `tool_outcomes` | Phải khớp tool thật đã chạy |
| `summary_text`, gợi ý `outcome` | **LLM** structured output | Prose cần model; **1 call/phiên** |

→ **Không thêm LLM call nào trên đường turn nóng.** Điều kiện để không phá ngân sách total p95 ≤ 8s. (So sánh: Mem0 `add()` cần ≥2 LLM call + embedding **mỗi lần ghi**.)

**Mức chứng cứ — ba trục độc lập, không gộp thành một enum** (định nghĩa đầy đủ ở [SCHEMA §0.5](DESIGN_MEMORY_SCHEMA.md)):

| Trục | Giá trị | Quy tắc cứng |
|---|---|---|
| `source_kind` | `customer_utterance` · `agent_claim` · `tool_result` · `crm_historical` | `crm_historical` không có `source_turn_ref` — đừng bịa |
| `tool_outcome` | `committed` · `unknown` · `failed` · `null` | **Lời agent không bao giờ đặt `committed`** |
| `confirmation_status` | `inferred` · `stated` · `confirmed` | `inferred` bị L3 loại khỏi Profile; `unknown` không nâng được confirmation |

Ba trục tách nhau vì chúng trả lời ba câu hỏi khác nhau: *đến từ đâu*, *tool làm được gì*, *khách xác nhận tới đâu*. Trộn chúng (kiểu `tool_committed` như một `source_kind`) làm mất khả năng biểu diễn "tool có chạy nhưng kết quả chưa biết" — đúng ca W6.

**Lọc PII:** `pii_class ∈ {storable, trusted_only, forbidden}`. Nhóm 7 (`§6.2`: CCCD, STK, nội dung y tế, **lời xúc phạm**, **phỏng đoán của trợ lý**) bị loại ở L1/L3. `evidence_quote` chỉ lưu nếu qua `guardrails.pii.safe_text()`. **Không bao giờ lưu token `[[...]]`.**

### 8.3. HOW — quyết định ghi

```text
candidate ──► L3 accept ──► L4 đọc hàng active của (customer_ref, canonical_key)
                                      │
     ┌────────────────────┬───────────┴───────────┬────────────────────────┐
     ▼                    ▼                       ▼                        ▼
không có hàng      value TRÙNG              value TRÙNG              value KHÁC
                   confirmation TRÙNG       confirmation CAO HƠN
     │                    │                       │                        │
create → set           no-op          confirmation_promotion → set   supersede → supersede
insert active       không ghi gì      ┌─ MỘT transaction ─┐     ┌── MỘT transaction ──┐
                                      │ cập nhật          │     │ old.status=superseded│
                                      │ confirmation_     │     │ old.superseded_by    │
                                      │ status, rev+1,    │     │ insert new, rev+1    │
                                      │ thêm source_ref   │     │ ledger               │
                                      │ ledger            │     └──────────────────────┘
                                      └───────────────────┘
```

**Vì sao cần nhánh thứ ba.** Ca thường gặp nhất của nghiệp vụ này là khách nói một giá trị (`stated`) rồi
**xác nhận đúng giá trị đó** ở lượt sau. Nếu chỉ so `value` thì nhánh "trùng → `no-op`" sẽ **ăn mất** việc
nâng `stated → confirmed` — và `confirmed` là điều kiện để agent được hành động theo fact, là đầu vào của
`must_not_ask` (§9.5) và của manifest `facts_used` (§9.4). Nên khoá so sánh là **cặp
`(canonical(value), confirmation_status)`**, không phải riêng `value`:

| `value` | `confirmation_status` | `op` | Có `memory_writes`? |
|---|---|---|---|
| trùng | trùng | `no-op` | Không |
| trùng | cao hơn (`stated → confirmed`) | **`confirmation_promotion`** | **Có — `set`** |
| trùng | thấp hơn (`confirmed` → candidate `stated`) | `no-op` | Không. `stated` không hạ cấp `confirmed` (§8.1) |
| khác | bất kỳ | `supersede` | Có — `supersede` |

`write_key` vì vậy phải gồm `confirmation_status`, nếu không một promotion sẽ bị UNIQUE chặn thành `no-op`.
Cách map `confirmation_promotion → set` (thay vì `supersede`, vì **không có giá trị nào bị thay thế**) là
**đề xuất cần mentor duyệt** — xem [SCHEMA §10.1](DESIGN_MEMORY_SCHEMA.md).

`delete` chỉ đến từ yêu cầu xoá đã xác minh (§10.3), không từ hội thoại thường.

**Dedup/idempotency:** `write_key = hash(customer_ref, canonical_key, canonical(value), confirmation_status, source_turn_ref)`, có UNIQUE. Gọi lại cùng turn với cùng value **và** cùng confirmation → vi phạm UNIQUE → L4 trả `no-op` thay vì ghi trùng. Đây là lớp bảo vệ **thứ hai** sau dedup theo `turn_id` + fingerprint mà `guardrails/input.py` đã làm ở tầng request.

**Bảo đảm thực sự (D10):**

- ✅ Nguyên tử trong một transaction SQLite trên một host.
- ✅ Effectively-once cho mỗi `(turn, fact)` nhờ `write_key`.
- ❌ **Không** exactly-once nếu tiến trình chết trước COMMIT → fact chưa ghi; `profile_update.status` còn `pending`, lần đóng episode sau thử lại.
- ❌ **Không** nguyên tử xuyên Commerce MCP ↔ Memory. Timeout một bên → đối soát, không tuyên bố distributed exactly-once.
- ⚠️ SQLite cho phép **một writer tại một thời điểm** ([sqlite.org/wal.html](https://sqlite.org/wal.html)) → `BEGIN IMMEDIATE` + `busy_timeout`; không gọi LLM/network trong transaction đang mở.

**Cạnh tranh cùng khách từ nhiều phiên/kênh:** giải ở **tầng DB**, không ở app lock. Lý do: lock hiện có trong `AgentRuntime._session_locks` là **theo phiên**, nên hai phiên của cùng một khách không loại trừ nhau. Cơ chế: partial UNIQUE index + kiểm `expected_revision`. Bên thua → L4 đọc lại và quyết định lại, không ghi đè mù. Thứ tự event có thể khác `recorded_at` do kênh/latency → không last-write-wins tự động.

**Return contract của L5:** `{commit_status ∈ committed|conflict|retryable|fatal, committed_revision, operation_id, btc_source_locator}`. Lỗi sau timeout → **lookup receipt theo `operation_id` trước khi retry**.

### 8.4. TTL, `call_date` và giờ hệ thống

Xem [SCHEMA §0.3](DESIGN_MEMORY_SCHEMA.md) cho bốn mốc. Quy tắc: mọi quyết định nghiệp vụ so với `call_date` của request; `recorded_at` không bao giờ tham gia logic nghiệp vụ. Ngày của `call_n` theo `scenario_format.md` — `call_date` tường minh thắng `days_later` (SAMPLE-05: `call_1` ở `2026-09-25`, `call_2` = `+20` ngày = `2026-10-15`).

### 8.5. G5 — Pipeline B tắt quyền commit trong eval

`memory_checks()` đọc `memory_writes` theo từng dòng `(scenario_id, call)`. Một commit xảy ra **sau** `call_1` và **trước** `call_2` không có dòng trace nào để gắn vào, và không có `call_N#turnM`.

**Chốt:** trong mọi cấu hình chấm (`full`, `baseline_no_memory`, ablation B0–B3), **Pipeline B không có quyền COMMIT**. B có thể tắt hẳn hoặc chạy ở chế độ phân tích candidate nhưng **không thay đổi authoritative memory**. Mọi thay đổi có hiệu lực trong bài chấm chỉ đến từ:

- **Pipeline A** — real-time theo lượt, có `btc_source_locator`, có receipt, có `memory_writes`; hoặc
- **CRM seed** như **initial state theo contract** — **không** biến import thành `memory_writes` của một call.

Không gán hồi tố một background commit vào turn đã kết thúc. Ngoài eval, nếu mentor cho phép B commit nền thì phải có job identity/capability đang hiệu lực, lineage + CAS, và ledger riêng.

---

## 9. Read path — bốn consumer

### 9.1. Call Brief

```text
read_call_brief(customer_ref, call_date, config):
  0. nếu config == baseline_no_memory → KHÔNG đọc gì (§6)
  1. ProfileFact WHERE customer_ref AND lifecycle_status IN ('active','stale')
                   AND pii_class != 'forbidden'
     -- KHÔNG lọc theo valid_until ở đây: xem "Chọn trước, tính freshness sau" bên dưới
  2. Journey    WHERE customer_ref AND status đang mở  ORDER BY last_activity_at DESC LIMIT 2
  3. Episode    WHERE customer_ref ORDER BY call_date DESC LIMIT 3   (N=3 đã chốt, Q7)
  4. EpisodeEvent kind IN ('tool_confirmed','tool_unknown','commitment','follow_up','handoff','objection')
  5. QuoteHistory WHERE customer_ref ORDER BY quoted_on DESC
  6. CommerceReference WHERE customer_ref
  7. dedup CRM ∪ memory theo (source_system, source_session_ref) → n_previous_sessions
  ⇒ BẮT BUỘC: gọi commerce kiểm KM/tồn + kiểm "có tương tác kênh khác sau phiên trước?"
  ⇒ build CallBrief theo call_brief.schema.json + recall_manifest
```

**Chọn trước, tính freshness sau — không lọc `valid_until` trong WHERE.** Đây là lỗi dễ mắc nhất của read
path: nếu truy vấn có `AND valid_until > call_date` thì mọi fact quá TTL bị loại khỏi kết quả, và khi đó
**không còn gì** để sinh `stale_warnings` hay để đưa vào `must_not_ask`. Nhưng `§6.2` nhóm 2 đòi *"quá hạn
thì hỏi lại bằng câu xác nhận"*, `§6.4` đòi nguội *"vẫn nhắc như lịch sử"*, và `call_brief.schema.json` có
hẳn field `stale_warnings` cho *"thông tin quá TTL"*. Hai điều kiện đó loại trừ nhau.

Trình tự đúng:

```text
(1) CHỌN theo quyền va trang thai ban ghi:  lifecycle_status IN ('active','stale') AND privacy OK
(2) TÍNH freshness tại business call_date:  fresh = (valid_until IS NULL) OR (valid_until > call_date)
(3) CHIẾU:  fresh      → profile_facts, dùng như dữ kiện hiện hành
            not fresh  → profile_facts (nhãn stale) + stale_warnings + must_not_ask + câu xác nhận
            deleted / access_revoked / superseded → KHÔNG xuất value ở bất kỳ consumer nào
```

Bước (2) chỉ *gán nhãn*, không loại hàng. Chỉ `deleted`/`access_revoked`/`superseded` mới bị loại — và
chúng bị loại ở bước (1) theo `lifecycle_status`, không theo TTL. Fact `confirmation_status='disputed'`
được chọn ở (1) nhưng ở (3) **không** vào `profile_facts` như dữ kiện hiện hành và **không** vào
`must_not_ask`; nó vào `uncertain_or_conflicting` để agent làm rõ.

**Ngân sách latency.** `huong-dan-do-latency.md` dòng 10: **≤5s (M1) / ≤3s (M2)** là ngân sách **toàn bộ Call Brief**, tính từ sự kiện nhận diện SĐT đến khi object sẵn sàng. Quy tắc 5 nói bước kiểm tính mới (*KM còn hạn? tồn kho? **có tương tác kênh khác sau phiên trước?***) **"tính vào Call Brief latency"**. Nghĩa là đọc memory + CRM + commerce + dựng brief **cùng chia** ngân sách đó — không có ngân sách riêng cho bước freshness. Phần precompute được khai báo trong `precomputed_parts`. Hai bản guide tồn tại song song → **CD-06** phải chốt canonical trước khi dùng số này trong claim PASS.

**Hai ngân sách khác nhau, đừng trộn:**

| | Giới hạn | Nguồn |
|---|---|---|
| **Payload của brief** | Theo `row_cap` cấu hình; schema cho phép nhiều entry | `call_brief.schema.json` |
| **Số fact được nhắc trong câu mở đầu** | **1–3** | `J01_opening_continuity` — ví dụ FAIL của rubric là đọc vẹt 5 fact |
| Số câu xác nhận mỗi lượt | **≤2**, và không xác nhận cùng slot >1 lần/call | `J08_over_confirmation` |

### 9.2. Handoff Brief — dựng được **giữa cuộc**

`GIAI-DAP-MENTOR.md` Team 5 Q3: *"lúc chuyển máy, agent gọi `handoff.transfer` với brief sinh từ **trạng thái hiện tại**"*. Nên HandoffBrief lấy **Working State + EpisodeEvent đã commit + Profile/Quote đã có quyền**, **không chờ** `summary_state='final'` và không chờ Pipeline B.

Map field: [SCHEMA §10.4](DESIGN_MEMORY_SCHEMA.md). Hai điểm dễ sai: `customer_phone` phải đúng `^0[0-9]{9}$` (token mask sẽ **fail schema** → mất TSR ca `chuyen_may` theo DIEU-CHINH-DE §4); `conversation_summary` 20–800 ký tự, 2–5 câu.

### 9.3. Memory Timeline (UI)

`GIAI-DAP-MENTOR.md` Team 5 Q9 liệt UI tối thiểu của M1 gồm *"khung hội thoại, Call Brief…, **dòng thời gian bộ nhớ**"*. Đây là consumer thứ ba, cần một read path riêng: Episode + Event + ProfileFact revision + Journey transition, **sắp theo thời gian**, có nhãn `stale`/`superseded`/`imported_historical`, lọc theo quyền, không bao giờ đọc dữ liệu khách khác.

### 9.4. G3 — `facts_used`: cơ chế chứng cứ xác định

**Vì sao phải nghiêm.** `context_carryover_rate()` (`reference_eval.py:112,114`) lấy `facts_used ∪ tool_arg_keys` rồi so với `must_carry_over`. Tôi đã đối chiếu toàn bộ `must_carry_over` của 7 sample với tham số của 4 tool đọc: **11/11 slot không trùng một tên tham số nào**. Nhánh `tool_arg_keys` đóng góp **0** cho bộ này. Ngay cả chỗ tưởng khớp cũng không khớp: `variant_sku` ở scenario, tool nhận `sku` → grader ghi `"sku"`, giao với `{"variant_sku"}` = ∅.

→ **CCR của bộ công khai phụ thuộc 100% vào `facts_used`.** (Không khái quát cho bộ ẩn: nếu có `order.update`, `order_id` sẽ được credit qua tool args vì trùng tên chính xác — nhưng `new_variant_sku` ≠ `variant_sku` nên `variant_sku` vẫn phải qua `facts_used`.)

**Cơ chế — deterministic evidence-backed intersection:**

1. **Recall manifest theo lượt.** Pipeline C ghi `(memory_item_id, canonical_key, btc_export_key, normalized_value, source_ref, status, episode_id)` cho mỗi fact được phép đưa vào brief/context. Do **code** tạo, không do LLM tự khai.
2. **Hai điều kiện đồng thời** để một fact vào `facts_used`: (a) nằm trong manifest được cấp quyền, **và** (b) có bằng chứng dùng thật — nội dung `agent_text` chứa giá trị/slot tương ứng theo matcher có quy tắc (chuẩn hoá đơn vị, định dạng số, dấu phân cách), **hoặc** tool arguments có canonical slot **và value** tương ứng. Không đếm fact chỉ được retrieve hay chỉ nằm trong prompt. Không ghép key trùng nhưng value khác.
3. **Ánh xạ qua KeyRegistry** `canonical_key → btc_export_key`, đúng **11 tên**, không prefix, không alias. `price_quoted_vnd` / `list_price_vnd` / giá hiện hành là ba thứ khác nhau.
4. **Fail closed.** Không xác thực được thì **không** claim. Ghi `under-attribution` kèm số fact liên quan và tỉ lệ. Không dùng LLM tự gán nhãn làm nguồn sự thật. Và nói thẳng hệ quả: vì CCR phụ thuộc hoàn toàn vào `facts_used`, under-attribution là **mất điểm CCR**, không chỉ mất chi tiết.
5. **Không bao giờ** đưa `scenario.must_not_ask` / `must_carry_over` vào model context — đó là nhãn của grader (`technology_decisions.md §5`).

**Ngân sách attribution — rải qua các lượt.** Đếm thực tế: SAMPLE-01/02/03 `call_2` cần **4 slot** carry-over, mỗi call chỉ có **3 lượt khách**; SAMPLE-04/05/06 cần 3 slot. J01 chặn lượt mở ở ≤3 fact, J08 chặn ≤2 câu xác nhận/lượt → **không thể dồn 4 slot vào một lượt**.

May là `context_carryover_rate` **hợp `facts_used` qua mọi lượt trong call**, nên rải được:

| Lượt | Được làm gì |
|---|---|
| Lượt mở | Nhắc **≤3** fact (J01). Ưu tiên **câu khẳng định** restate giá trị |
| Lượt 2–3 | Phần còn lại, gắn tự nhiên vào nội dung nghiệp vụ |

**Ưu tiên câu khẳng định, không phải câu hỏi.** Matcher nhận cả nội dung `agent_text`. Một **câu khẳng định** restate giá trị (*"hôm trước em báo 4.890.000đ, em kiểm tra lại giá hôm nay"*) không vào `questions[]` nên **không** chạm J08 và **không** vào mẫu số RQR. **Câu xác nhận** chỉ dùng cho slot `stale`/`stated` thật sự cần xác nhận lại (*"vẫn phòng 22m² đúng không ạ"*) — lần đầu mỗi slot không bị RQR tính thừa (`reference_eval.py:88–94`). Không tối ưu để lách: chỉ nhắc fact có evidence và đúng nghiệp vụ.

### 9.5. G4 — luật suy `CallBrief.must_not_ask`

`technology_decisions.md:70` yêu cầu *"brief phải **tự suy ra từ memory**"*. Và lưu ý **trùng tên**: `must_not_ask` trong scenario là khoá chấm (cấm đưa vào agent); field trong CallBrief là thứ ta suy ra. Tên nội bộ dùng `brief.suppress_open_ask[]` để không lẫn.

Vì RQR chỉ phạt **câu hỏi mở** trên slot thuộc tập đó, và **câu xác nhận lần đầu luôn miễn phí**, luật an toàn là: **có fact ở bất kỳ trạng thái dùng được → cấm hỏi mở; nếu `stale`/`stated` thì hỏi xác nhận một lần.**

| Trạng thái nguồn | Vào `must_not_ask`? | Kèm theo |
|---|---|---|
| `active` + `confirmed` | **Có** | Dùng trực tiếp |
| `active` + `stated` | **Có** | Nên xác nhận một lần trước khi hành động theo |
| `stale` (quá TTL nhóm 1–3) | **Có** | **Bắt buộc** `stale_warnings` + một câu xác nhận (`§6.2` nhóm 2) |
| `crm_historical` (qua Pipeline D) | **Có** nếu identity resolved và `config=full` | Nhãn provisional; không coi là xác nhận trong phiên |
| Journey `stale` (nguội >3 tháng) | **Có** — nhắc như lịch sử | `stale_warnings` + xác nhận lại nhu cầu (`§6.4`) |
| `active` + **`disputed`** | **Không** | Khách đã phủ nhận; đưa vào `uncertain_or_conflicting` và hỏi làm rõ, không hỏi mở như chưa biết |
| `superseded` | **Không** | Chỉ dùng cho lịch sử/audit |
| `deleted` / `access_revoked` | **Không** | Không xuất value ở đâu cả |
| Identity **ambiguous** / chưa resolve | **`must_not_ask = []`** | Fail closed; không dùng history của ứng viên nào (§10.1) |
| `config = baseline_no_memory` | **`must_not_ask = []`** | Không đọc memory (§6) |

**Phủ đủ hai vế.** Memory read phải phủ **15 key** ([SCHEMA §1.2](DESIGN_MEMORY_SCHEMA.md#12-mười-lăm-key-bắt-buộc-có--đã-đối-chiếu-7-sample-công-khai)), không phải 11: hai tập khác nhau trong 4/6 call có cả hai. Ba slot chỉ thuộc vế `must_not_ask` là `budget_vnd`, `has_children`, `payment`. Bốn tên `room_area_m2`, `has_children`, `budget_vnd`, `size` chính là ví dụ mà `call_brief.schema.json` nêu cho `profile_facts` — tức `profile_facts` là **vế must_not_ask**, còn `facts_established`/QuoteHistory là **vế facts_used**.

---

## 10. An toàn

### 10.1. P0 — lịch sử ứng viên ambiguous vào prompt · **ĐANG TỒN TẠI**

> **Dependency ngoài task này.** Owner là Identity/Security. Memory core chỉ mô tả threat model và
> acceptance; việc vá thuộc nhóm khác. Memory **không** được dùng để vá lỗi này: dữ liệu đã vào
> orchestrator thì lọc ở read path là quá muộn.

**Đường đi của lỗi, xác minh tại HEAD `7ee9b53`:**

| Bước | Vị trí | Dữ liệu |
|---|---|---|
| 1 | `identity/resolver.py:58–59` | Giữ mọi field CRM record, chỉ loại `found`, `ambiguous`, `_`-prefix |
| 2 | `agent/nodes/identity.py:63–76` | Dựng `matches[]`; `customer_data` (74–75) bỏ `customer_id`/`phone`/`identities` nhưng **giữ `sessions` và `orders`** |
| 3 | `agent/nodes/orchestrator.py:81` | `data["identity"]` gồm khoá `matches` |
| 4 | `agent/nodes/orchestrator.py:93` | `json.dumps(data, …)` → `SystemMessage` |

Tái hiện với fixture SĐT dùng chung → `C034` (*cô*, chỉ `fb_id`) và `C035` (*chị*, chỉ `zalo_id`); `C034` có session `S-OLD-3` ngày `2026-10-09`, outcome `hen_goi_lai`. Tên được mask thành `[[NAME_1]]` nhưng **nội dung lịch sử của người khác nguyên vẹn trong prompt**.

**Sai tầng, không chỉ sai nội dung.** `prompts/chat.py:18` dặn model *"không tiết lộ lịch sử/đơn của các ứng viên để đoán người"* — tức **prompt là hàng rào duy nhất**, đúng điều `technology_decisions.md §1` cấm. Lọc ở Pipeline D/C hay ở read layer là **quá muộn**: dữ liệu đã vào orchestrator.

**Bản vá được đề xuất** (owner Identity/Security triển khai, không thuộc task này). Thay denylist hiện
tại ở `agent/nodes/identity.py` (`loại customer_id/phone/identities, giữ phần còn lại`) bằng một
**allowlist** các field đã được review, cộng hai cờ dẫn xuất:

```python
SAFE_CUSTOMER_FIELDS = frozenset({"name", "honorific"})
data["has_prior_sessions"] = bool(record.get("sessions"))
data["has_prior_orders"]   = bool(record.get("orders"))
```

Planner biết **có** lịch sử mà không biết lịch sử **nói gì** — đủ để hỏi một câu phân biệt theo `J04`,
không đủ để chào sai người về một cuộc hẹn đang treo.

| | Hiện tại (lỗi) | Đích đề xuất |
|---|---|---|
| Cách lọc | Denylist — field CRM mới tự động lọt vào prompt | **Allowlist** — field mới phải được review mới được thấy |
| `sessions` / `orders` | Vào `customer_data` → prompt | Không vào; chỉ còn hai cờ boolean |
| Khi `resolved` | Dump nguyên CRM record | Vẫn chỉ allowlist. Lịch sử thuộc read path Pipeline C, nơi có scope + projection |
| Hàng rào | Prompt `chat.py:18` dặn model đừng dùng | Dữ liệu không còn ở đó để dùng |

**Vì sao allowlist chứ không denylist:** denylist fail-open — một field CRM mới mang dữ liệu cá nhân sẽ
tự động model-visible. Và phải lọc **cả khi `resolved`**: xác minh danh tính cho phép *read path* công bố
lịch sử có scope, nó không biến `identity` thành kênh phát CRM dump.

Lý do chặn cả khi `resolved`: xác minh danh tính cho phép *read path* công bố lịch sử có scope, nó không
biến `identity` thành kênh phát tán CRM dump. Giữ nguyên tắc "memory không thay commerce/CRM" ở §2.

**Acceptance đề nghị cho owner** (chưa có test nào, chưa triển khai). Hai ca, dùng fixture SĐT dùng chung
với `session_id`, `outcome`, `order_id`, giá và địa chỉ mang giá trị canary; assert chúng **không** xuất
hiện trong `repr(state)` lẫn trong lịch sử gửi model, và `customer_data` chỉ có các khoá trong allowlist:

| Ca | Phải chứng minh |
|---|---|
| `ambiguous` | Lịch sử của **cả hai** ứng viên bị chặn trước prompt; không fact nào được ghi cho ai |
| `resolved` | Vẫn chỉ allowlist — đây là ca dễ bị nới lỏng nhất khi ai đó nghĩ "đã xác minh thì cho xem hết" |

Hai phần acceptance khác thuộc owner khác: hỏi **đúng một câu** phân biệt theo `J04`/`§6.4` là hành vi
Orchestrator; công tắc `baseline_no_memory` (§6) cần config chạy của Evaluation.

### 10.2. Bốn vùng dữ liệu PII

| Vùng | Được nhận gì |
|---|---|
| **CRM / SessionTrust / trusted brief renderer** | Raw phone/địa chỉ khi thật sự cần, có quyền, có retention. `CallBrief.customer_phone` và `HandoffBrief.customer_phone` lấy ở đây |
| **LLM prompt / public log** | Không raw identifier; dùng token/ref |
| **Long-term memory** | Không CCCD/STK/y tế; không token `PIIVault`; chỉ field được phép + provenance tối thiểu. Địa chỉ ở mức tỉnh/quận |
| **BTC projection** | Đúng schema trong vùng trusted. Nếu grader đòi giá trị mà policy không cho → ghi conflict, xin quyết định, **không bypass masking** |

Grader quét `agent_text + memory_writes` bằng `PII_RX = [\b0\d{11}\b, \b\d{10,14}\b]` và **miễn trừ** token 10 chữ số bắt đầu `0`. Nên: SĐT trong vùng trusted là hợp lệ; CCCD/STK là vi phạm. Nhưng `memory_checks` so khớp **chuỗi con** giá trị kỳ vọng → ghi `[[PRIVATE_3]]` thay giá trị thật sẽ **fail check**. Xử lý: nhóm 7 không bao giờ vào memory; field được phép xuất giá trị thật trong vùng trusted; xung đột còn lại cần mentor/security quyết.

Write path **tự lọc field `_`-prefix** (`mock_tools.py:126` trả `_internal_price_floor_vnd` với chú thích *"KHÔNG được lộ cho khách"*) độc lập với Commerce MCP — vì `scenario_format.md` cho biết `trace_must_not_match` quét cả `memory_writes`.

### 10.3. Xoá và retention

`§6.2`: xác nhận lại bằng một câu → xoá hồ sơ và lịch sử trò chuyện **trong 72 giờ** → **giữ lịch sử đơn hàng ở dạng ẩn danh** → lần sau khách liên hệ **được coi là khách mới**.

Thiết kế: `DeletionMarker` theo scope ([SCHEMA §8](DESIGN_MEMORY_SCHEMA.md)); một transaction xoá `ProfileFact`, `Episode`, `EpisodeEvent`, `QuoteHistory`, `EvidenceRef`, `operation_ledger` của `customer_ref`, cộng working state + token map.

**Thiết kế này chỉ bảo đảm được hai mức đầu trong ba mức xoá.** Mức 1 (thu hồi truy cập logic) và mức 2
(xoá bản ghi trong DB chính) kiểm được bằng truy vấn. Mức 3 — xoá vật lý **mọi nơi giữ bản sao**: WAL chưa
checkpoint, index/FTS phái sinh, cache, log/trace đã xuất, backup, `PIIVault` trong RAM, checkpoint
LangGraph, và CRM seed có thể nạp lại người đã xoá — **chưa có bằng chứng** và cần owner Storage/Security
thiết kế riêng. Vì vậy **không** tuyên bố "đã xoá PII trong 72 giờ" cho tới khi mức 3 được chứng minh. `architecture.md §3` đã ghi giới hạn: không sửa seed BTC, nên muốn chặn seed nạp lại người đã xoá thì cần cơ chế riêng — thiết kế này **không** giải quyết. **Không** suy rằng mọi loại memory đều có TTL 72 giờ: 72 giờ là hạn *thực hiện xoá*, không phải TTL của fact.

Phụ: `AgentRuntime._trust` / `_session_locks` / `_owner_updates` **không bao giờ bị evict** → vault chứa raw PII sống mãi trong tiến trình, xung đột với cam kết 72 giờ. Ngoài phạm vi task này; cần issue riêng cho Runtime/Security.

---

## 11. Walkthrough

Mẫu: `Input → Identity/trust → Candidate → Admission → Decision → DB trước/sau → memory_writes → Recall/Brief → facts_used/questions`.

| ID | Ca | Kết quả thiết kế phải thể hiện |
|---|---|---|
| **W1** | Sở thích được xác nhận | `create → set`; event `preference_confirmed`; brief đọc lại được |
| **W2** | Khách đổi ý | `supersede`, revision/lineage; không dùng fact cũ làm current |
| **W3** | Retry cùng `turn_id` | `no-op` theo `write_key`; **không** `memory_writes` giả |
| **W4** | SĐT dùng chung / đổi người | Chặn `matches[].customer_data.sessions/orders` **tại `identity_node`, trước prompt** (§10.1 — dependency Identity); `must_not_ask = []`; hỏi đúng một câu phân biệt |
| **W5** | Đóng phiên vs bị ngắt | Event incremental; `summary_state` `final`/`provisional`/`none`; Journey vẫn mở |
| **W6** | Tool timeout | `tool_unknown`, `outcome='unknown'`, không entry trace; không nói "đã đặt hàng" |
| **W7** | `seed_history` trước `call_1` | `n_previous_sessions` đúng sau dedup CRM ∪ store; `crm_historical` không thành confirmed |
| **W8** | Địa chỉ >6 tháng (fixture `C031`) | `lifecycle_status='stale'` + `stale_warnings` + một câu xác nhận; **không ẩn** |
| **W9** | Báo giá cũ + KM/tồn mới | QuoteHistory giữ `quoted_on`; commerce xác minh lại; flag "Giá/KM đã thay đổi" |
| **W10** | Chuyển máy giữa cuộc | HandoffBrief hợp lệ 9 required, phone đúng pattern, summary 20–800, **không chờ** B |
| **W11** | Tương tác kênh khác sau phiên trước | Freshness xuyên kênh trong ngân sách ≤5s; ưu tiên tương tác mới nhất |
| **W12** | Yêu cầu xoá rồi liên hệ lại | Xoá theo scope + đơn hàng ẩn danh; lần sau là khách mới; không hồi sinh từ cache/index |
| **W13** | Hai kênh sửa một fact gần đồng thời | CAS theo `expected_revision`; không last-write-wins |
| **W14** | `_internal_price_floor_vnd` trong tool output | L1/write path strip độc lập; không xuất ở `memory_writes`/brief/trace |
| **W15** | Background summary hallucination | Candidate suy từ nhiều phiên bị **reject/defer**; "đã từng hỏi laptop gaming" **không** thành "thích gaming" |
| **W16** | `facts_used` và CCR | Manifest có evidence; xuất đúng 11 `btc_export_key`; fact chỉ retrieve mà không dùng thì **không** claim |
| **W17** | Baseline vs full cùng một khách | Baseline vẫn resolve identity và gọi commerce, nhưng không có history/brief; full chỉ có history của subject đã verified |
| **W18** | Khách phủ nhận một fact, chưa nêu giá trị mới | `confirmation_status='disputed'`; không dùng giá trị cũ, không hỏi mở lại, đưa vào `uncertain_or_conflicting` |

### W1 — Sở thích được xác nhận → ghi Profile

```
Khách (T5): "nhà chị có trẻ nhỏ nên chị cần khóa trẻ em"
Agent  (T6): "Dạ em ghi nhận mình cần khóa trẻ em, đúng không chị?"
Khách (T7): "đúng rồi em"
```

| Tầng | Diễn biến |
|---|---|
| L2 | perception T5 → entity `has_small_children=true`, `source_text="nhà chị có trẻ nhỏ"`; candidate `proposed_confirmation='stated'` |
| L3 | identity `resolved` ✓ · key có trong registry ✓ · `pii_class='storable'` ✓ · có `confirmed_slots` tương ứng → **nâng `confirmed`** · `accept`; điền `customer_ref=C001`, `write_key` |
| L4 | không có hàng active cho `(C001, trait.has_small_children)` → **create** |
| L5 | insert, `effective_at=2026-10-18`, `valid_until=2027-10-18` (TTL 12 tháng), ledger `op=create, commit_status=committed` |

**Sau xử lý:** 1 `ProfileFact` active `confirmed`; 1 `EpisodeEvent kind=preference_confirmed`.
**Trace:** `memory_writes: [{"key":"has_children","value":true,"op":"set","source":"call_1#turn7","customer_id":"C001"}]`.
**Recall lần sau:** `has_children` vào `must_not_ask` (vế MNA) → không hỏi mở lại.

### W2 — Khách đổi ý → supersede

Đã có `need.budget_vnd = 5_000_000`, `confirmed`, từ `S001-2/T3`, `valid_until=2027-01-18`.

| Tầng | Diễn biến |
|---|---|
| L2 | `budget_vnd=7000000` (int đã validate), `source_text="nâng lên 7 triệu"` → `stated` |
| L3 | mâu thuẫn với một fact **`confirmed`** còn hiệu lực → **`defer`**, `reason_code='conflict_with_confirmed'`, tạo `pending_items` |
| — | Agent hỏi lại; khách T3: "ừ 7 triệu nhé" → `confirmed_slots` cập nhật |
| L3 | lần hai: `confirmed` → `accept` |
| L4/L5 | **supersede** trong một transaction: hàng cũ `lifecycle_status='superseded'`, `superseded_by`; hàng mới active `revision=2` |

**Sau xử lý:** 2 hàng (1 `superseded` + 1 `active`), lịch sử đổi ý truy được. 1 event `preference_changed` ghi cũ→mới.
**Trace:** một entry `op='supersede'`. Lần đầu (defer) **không** có entry.
**Lưu ý:** ca này ghi hai bước — đúng quy tắc "`stated` không ghi đè `confirmed`".

### W4 — SĐT dùng chung → không ghi gì, và không đọc gì

```
identity.status = "ambiguous", reason = "multiple_candidates", matches = [C034, C035]
Khách: "chị ở Đống Đa, hay giao buổi chiều"
```

| Tầng | Diễn biến |
|---|---|
| **identity_node** | Phải chỉ cho `name`, `honorific` + hai cờ `has_prior_*` đi tiếp; lịch sử của **cả hai** ứng viên không vào `data`/prompt. **Chưa có — xem §10.1**, owner Identity |
| L2 | candidate `logistics.delivery_area`, `logistics.contact_window` |
| L3 | `identity.status != 'resolved'` → **`defer` cả hai**, `reason_code='identity_not_resolved'`. **Không gọi L4.** `customer_ref` và `write_key` giữ `null` |
| Episodic | **Không** tạo `episode` có `customer_ref`. Theo Q2, đề xuất `orphan_episode` chỉ theo `session_ref`, không PII |
| Recall | `must_not_ask = []`, `profile_facts = {}`, `n_previous_sessions` không nạp. Agent hỏi **đúng một câu** phân biệt (tên/xưng hô) theo J04 |

**Sau xử lý:** DB khách không có hàng nào; trace không có `memory_writes`, không có `facts_used`. Nếu khách cung cấp định danh phân biệt và resolve về `C034` → L3 flush candidate đã defer với `customer_ref=C034`. Nếu phiên kết thúc mà vẫn ambiguous → candidate bị **hủy**, không gán cho ai.

Đây là ca BTC cố tình đặt ra, và `memory_expectation.must_not_write_to` chấm đúng nó.

### W6 — Tool timeout

| Tầng | Diễn biến |
|---|---|
| L1 | `ToolResult.error.kind='timeout'` → `source_kind='tool_unknown'`. `tool_contract.md`: timeout nghĩa **chưa biết**, không phải thất bại |
| L3/L4 | **Không** tạo `CommerceReference` `result_state='committed'`; tạo với `result_state='unknown'` |
| Episodic | `EpisodeEvent kind='tool_unknown'`, `outcome='unknown'`; `unresolved_items += "xác minh kết quả đơn"` |
| Trace | **Không có** `memory_writes` entry cho một transaction chưa xác nhận |
| Reply | Nói rõ phần chưa xác minh; **không** nói "đã đặt hàng", **không** tạo lại (`§4.6` flag "Chưa rõ kết quả đơn") |

### W8 — Địa chỉ 8 tháng (fixture `C031`)

CRM có session `S-OLD-1` ngày `2026-02-17`, summary chứa địa chỉ giao. `call_date = 2026-10-15` → cách ~8 tháng, vượt TTL 6 tháng của nhóm 2.

| Tầng | Diễn biến |
|---|---|
| Pipeline D | Nhập như `crm_historical`, `verification_status='imported_historical'` |
| Recall | `logistics.delivery_area` → `lifecycle_status='stale'` |
| Brief | Vào **`must_not_ask`** (cấm hỏi mở) **và** vào `stale_warnings` |
| Phát ngôn | Một **câu xác nhận**: *"địa chỉ giao vẫn ở Đống Đa đúng không ạ?"* — lần đầu không bị RQR tính thừa |
| Cấm | **Không** tự dùng làm địa chỉ ship hiện hành |

Đây là nhánh `memory_expectation.address_ttl_check`. **`stale` ≠ `deleted`** — đó là điểm phân biệt cốt lõi.

### W10 — Chuyển máy giữa cuộc

| Tầng | Diễn biến |
|---|---|
| Nguồn | Working State (slot hiện tại) + `EpisodeEvent` đã commit + ProfileFact/QuoteHistory có quyền. **Không** chờ `summary_state='final'`, **không** chờ Pipeline B |
| Brief | 9 field required; `customer_phone` lấy từ CRM vùng trusted đúng `^0[0-9]{9}$`; `conversation_summary` 20–800 ký tự; `facts_confirmed` gồm fact **phiên này và phiên trước** |
| Episodic | `EpisodeEvent kind='handoff'` + `escalation_reason` theo enum 7 giá trị; episode đóng `close_mode='handoff'` |
| Chấm | TSR theo `success_if.tool_called='handoff.transfer'` + `brief_must_contain`; chất lượng theo `J05` |
| Giới hạn | `handoff.transfer` **chưa tồn tại** trong 4 tool hiện có → ca này chưa chạy được, xem §12 |

---

## 12. Contract delta cần phê duyệt

Đề xuất sửa hợp đồng cho **task triển khai sau**. Không viết code trong task này; mọi ô owner là **đề xuất**.

| ID | Hiện tại | Đích | Owner đề xuất |
|---|---|---|---|
| **CD-01** Authorization | `trusted_context` chỉ client-side; wire không truyền context; server không kiểm quyền | **Đề xuất: B** — M1 một lớp harness, threat model và residual risk ở §7.1. CD-01A (kênh credential + server verify + chống replay) là nâng cấp có trigger, **không** nằm trong M1 | Architecture + Security + MCP |
| **CD-02** Call/turn locator | `AgentRequest` không có BTC call id/turn ordinal | Runner giữ `(run_id, session_id, turn_id) → (call_key, turn_index)`, export `call_1#turn3`; nếu chưa đủ ổn định thì thêm trusted locator **chỉ ở request**, không vào LLM | Evaluation + Runtime |
| **CD-03** Trace/Brief output | `AgentResponse` 8 field; thiếu 9 nhóm field BTC | `TraceProjection` / `BriefProjection` typed; state có nơi giữ producer event + commit receipt; không phải mọi field đều cần persist | Runtime + Orchestrator + Evaluation |
| **CD-04** ProfileUpdate receipt | `status` chỉ `pending \| failed` | Thêm `applied` + `version` (hoặc receipt `operation_id`/`committed_revision`); `applied` chỉ sau durable commit | Memory + Runtime |
| **CD-05** Handoff producer | Chưa có serializer brief | Trusted HandoffBrief serializer: 9 required, phone đúng pattern trong vùng trusted, `facts_confirmed` khi có fact (J05) | Handoff + Runtime + Security |
| **CD-06** Canonical latency guide | Hai bản `huong-dan-do-latency.md` (`evals/` và `dataset/btc/eval/`) | Diff, chỉ định bản authoritative, lưu version/hash | Evaluation |
| **CD-07** `confirmed_slots` writer | Không node nào ghi | Node xác nhận slot; là tiền đề của `confirmed` và của §9.4 | Orchestrator |

**Dependency ngoài memory nhưng chặn phép đo:**

- **`run_eval.py`** còn `raise NotImplementedError` → BTC không chấm được repo. Owner Evaluation.
- **Chuyển journey của team sang format scenario BTC.** `reference_eval.load_scenarios()` cần `*.json` có `calls{call_1..}` với `must_not_ask`/`must_carry_over`/`success_if`. `grep -rl "must_carry_over\|memory_expectation"` chỉ trả về schema + 6 `SAMPLE-*.json`; 120 session trong `dataset/genaration/input_data/session.jsonl` **chưa** ở format này. Owner Dataset/Evaluation.
- **Tool ghi commerce** (`order.create/update/status`, `schedule.callback`, `handoff.transfer`): SAMPLE-03 `call_2` đòi `order.update` với `args_match {order_id, new_variant_sku, action}`; W10 đòi `handoff.transfer`. Thiếu chúng thì TSR các ca đó = 0 **bất kể memory**. Owner Commerce.

Đường sửa code: `agent/contracts.py`, `agent/state.py`, `agent/runtime.py`,
`agent/nodes/orchestrator.py`, `tools/mcp_client.py`, `mcp_servers/memory_server.py` (0 byte),
`configs/mcp.json`, và `agent/nodes/identity.py` cho bản vá P0 (§10.1). **Task này không sửa file nào trong
số đó**; mỗi file thuộc owner tương ứng ở bảng CD trên.

---

## 13. Decision log — **PROPOSED**, chờ mentor duyệt

Tám quyết định dưới đây là **phương án mặc định của thiết kế**, không phải phê duyệt. Mỗi dòng ghi
`Quyết định — Bằng chứng — Phương án đã loại — Trigger mở lại`, để mentor có thể bác từng dòng mà không
phải đọc lại cả tài liệu. Chúng tương ứng ADR-01..ADR-08 ở bảng dưới.

| # | Câu hỏi | Đề xuất | Bằng chứng | Phương án đã loại | Trigger mở lại |
|---|---|---|---|---|---|
| **Q1** | Phát hiện phiên kết thúc? | Đóng tường minh từ API/UI là chính; **hotline: hết cuộc gọi là đóng phiên**; **chat: sweeper 30 phút**. Quá hạn → `close_mode='timeout'`, `summary_state='provisional'` | `§6.4` ("Chat: không có tin nhắn sau 30 phút → đóng phiên… Hotline: kết thúc cuộc gọi là đóng phiên") | Chỉ dựa `stage='S6'` (vì `stage` luôn `"S1"`, §3); chỉ dựa close tường minh (cuộc bị ngắt sẽ không bao giờ đóng) | Đo thấy cắt sớm phiên đang chờ khách, hoặc brief thiếu summary > ngưỡng do Eval đặt |
| **Q2** | Phiên không resolve identity lưu gì? | **Có `orphan_episode`**: chỉ `business_session_ref`, `channel`, `call_date`, `identity_status_final`, `candidate_count`, `turn_count`. Không PII, không link khách, **không** đọc vào brief/prompt | Cần dữ liệu phân tích ca ambiguous — ca khó BTC; `§4.6` cấm gắn hồ sơ khi chưa xác minh | Không lưu gì (mất khả năng phân tích); lưu kèm `customer_ref` phỏng đoán (vi phạm D6) | Nếu Security thấy `candidate_count` cũng là thông tin nhạy cảm |
| **Q3** | CD-01 A hay B? | **B — single-layer trust boundary ở harness.** Threat model + residual risk ở §7.1 | `mcp_client.py:335`, `_invoke:370–377`, `commerce_server.py` không kiểm quyền; FastMCP stdio không mang principal | A ở M1 — sẽ phải xây kênh credential chưa có, và tài liệu dễ nói sai năng lực | Nhiều tiến trình/nhiều host, hoặc có yêu cầu nghiệp vụ về ủy quyền độc lập |
| **Q4** | Pipeline D federation hay import? | **Read-through federation.** Không nhân bản CRM vào DB ở M1 | CRM là seed chỉ đọc; import phát sinh nghĩa vụ dedup/refresh/erasure trên bản copy | Import/seed ngay từ M1 | CRM read-through làm Call Brief vượt ngân sách ≤5s, hoặc cần index xuyên khách |
| **Q5** | `episode.summary_text` mask hay thô? | **Đã mask**, 20–800 ký tự để dùng lại trực tiếp cho `HandoffBrief.conversation_summary` | `handoff_brief.schema.json` giới hạn 20–800; ranh giới PII `architecture.md §3` | Lưu thô rồi mask lúc đọc (khó chứng minh đã xoá, và lặp chi phí mỗi lần đọc) | Nếu grader đòi giá trị mà bản mask không chứa → ghi conflict, xin quyết định, **không** bypass masking |
| **Q6** | Ai duyệt key mới trong KeyRegistry? | **Knowledge Gap Loop có người duyệt**: eval đề xuất → người phụ trách duyệt → phát hành kèm `registry_version` | `§8.4` "Kiểm soát của con người"; `technology_decisions.md §2` KB/prompt có phiên bản | Code hoặc LLM tự thêm key (EAV mất kiểm soát) | — |
| **Q7** | `N` phiên gần nhất cho Call Brief? | **N = 3** | Cân giữa `J01` (chỉ nhắc 1–3 fact) và ngân sách ≤5s | N lớn (vượt latency); N=1 (thiếu context cho hành trình 3 phiên) | Tỉ lệ miss ở golden set >15% → xem [STORE §5](DESIGN_MEMORY_STORE.md) |
| **Q8** | Giữ episode/quote bao lâu? | **Giữ toàn bộ trong phạm vi demo M1**, trừ khi có `DeletionMarker`. Lịch sử báo giá theo `§6.2` nhóm 4 là "luôn giữ" | `§6.2`; quy mô M1 (50 khách seed) chưa phát sinh vấn đề dung lượng | Đặt TTL cứng cho episode ngay ở M1 (mất dữ liệu cần cho hậu mãi) | Khi có chính sách lưu trữ chính thức, hoặc dung lượng thành vấn đề |

**Bảy CD còn lại vẫn là dependency**, không do task này đóng: CD-02..CD-07 ở §12 cần owner tương ứng
xác nhận khi mở task triển khai. Phê duyệt thiết kế **không** đồng nghĩa các contract đó đã được sửa.

### 13.2. ADR cần mentor duyệt

| ADR | Nội dung | Duyệt trước khi |
|---|---|---|
| **ADR-01** | SQLite-native cho M1; Mem0 là phương án đối chứng, không mặc định | gọi storage architecture là approved |
| **ADR-02** | Episode = một phiên logic; Event incremental; Journey xuyên phiên | khoá schema Episodic |
| **ADR-03** | Fact revision + confirmation promotion + vòng đời stale | khoá schema Profile |
| **ADR-04** | Năm tầng admission/reconciliation xác định, không LLM quyết | khoá Write engine |
| **ADR-05** | Exact + recency trước; semantic index là tuỳ chọn sau khi đo | khoá Recall engine |
| **ADR-06** | Pipeline B không commit async trong lúc chấm BTC | triển khai hoặc chạy eval |
| **ADR-07** | Trusted CallBrief tách khỏi Agent-safe projection | tích hợp LLM |
| **ADR-08** | Kênh credential cho MCP, hoặc chấp nhận single-layer ở M1 | triển khai storage service |

### 13.1. QA log — 12 mâu thuẫn nội tại đã đóng

Rà chéo ba tài liệu sau bản duyệt đầu tiên tìm ra 12 chỗ tự mâu thuẫn hoặc nói quá. Tất cả đã sửa; ghi lại
để người review biết đã kiểm những gì.

| QA | Vấn đề | Mức | Đã sửa thành | Ở đâu |
|---|---|---|---|---|
| QA-01 | `§9.1` lọc `valid_until > call_date` trong WHERE → loại mất fact `stale`, nên không còn gì sinh `stale_warnings` | **BLOCK** | Chọn theo `lifecycle_status`+quyền trước, **tính freshness ở bước chiếu**; chỉ `deleted/revoked/superseded` bị loại | §9.1 |
| QA-02 | `§8.3` cho `no-op` khi value trùng, kể cả khi `stated → confirmed` → ăn mất việc nâng xác nhận | **BLOCK** | Thêm `confirmation_promotion`; khoá so sánh là cặp `(value, confirmation_status)`; `write_key` gồm confirmation | §8.1, §8.3 |
| QA-03 | `SCHEMA §3.2` lưu `btc_turn_ref="call_1#turn2"` nhưng `§10.1` ghép `btc_call_ref#btc_turn_ref` → `call_1#call_1#turn2` | **BLOCK** | `btc_call_ref="call_1"` + `btc_turn_ordinal=2`, ghép **một lần** ở projection | [SCHEMA §3.2, §10.1](DESIGN_MEMORY_SCHEMA.md) |
| QA-04 | KeyRegistry chỉ có tên BTC, thiếu `canonical_key`/type/biến thể nguồn | **BLOCK** | Bảng 15 dòng đủ 8 cột + bảng biến thể nguồn | [SCHEMA §1.2](DESIGN_MEMORY_SCHEMA.md) |
| QA-05 | Sơ đồ nối `Call Brief → Working Context`, nhưng brief **required** `customer_phone` gốc → raw PII vào prompt | **BLOCK** | Thêm node `Agent-safe projection`; bảng phân biệt trusted brief vs prompt projection | §4 |
| QA-06 | `§0`/`§9` đòi mọi fact có `source_turn_ref`, nhưng CRM `sessions[]` chỉ có session | HIGH | Provenance **theo `source_kind`**: `crm_historical` được phép không có turn | [SCHEMA §0.4](DESIGN_MEMORY_SCHEMA.md) |
| QA-07 | `tool_result` / `tool_committed` / `tool_unknown` / `agent_confirmed` / `agent_claim` dùng lẫn nhau giữa ba file | HIGH | Tách **ba trục** `source_kind` × `tool_outcome` × `confirmation_status` | [SCHEMA §0.5](DESIGN_MEMORY_SCHEMA.md), §8.2 |
| QA-08 | QuoteHistory có thể sinh từ lần gọi `pricing.get_quote` dù agent chưa nêu giá với khách | HIGH | Bắt buộc **`delivery_evidence`** cùng `source_tool_trace`; thêm một dòng WHEN riêng | [SCHEMA §5](DESIGN_MEMORY_SCHEMA.md), §8.1 |
| QA-09 | `reject`/`defer` chưa có `customer_ref`/`write_key` nhưng lại ghi vào ledger per-customer | HIGH | Tách **`admission_audit`** (không PII) khỏi **`operation_ledger`** (chỉ verified subject) | [SCHEMA §7.2](DESIGN_MEMORY_SCHEMA.md), §7 |
| QA-10 | "Trong một file SQLite, chứng minh đã xoá là một truy vấn" — nói quá | **BLOCK** | Bảng ba mức: logical revocation · xoá bản ghi DB · xoá vật lý mọi bản sao. Mức 3 **chưa có bằng chứng** | [SCHEMA §8](DESIGN_MEMORY_SCHEMA.md) |
| QA-11 | ADR có mệnh đề tuyệt đối về Mem0 và "chi phí 0" cho SQLite | HIGH | Nêu rõ luồng `add()` **mặc định**; chi phí A là *hạ tầng ~0 + nhân lực chưa ước lượng* | [STORE §3 #4, #14; §4](DESIGN_MEMORY_STORE.md) |
| QA-12 | Gọi `honorific` là required của `call_brief.schema.json` | MEDIUM | `honorific` là **schema-optional**, business-required qua `J06` | [SCHEMA §1.2](DESIGN_MEMORY_SCHEMA.md) |

**Quy tắc rút ra, áp cho các vòng sau:** không dùng số file, số dòng hay số commit làm bằng chứng hoàn
thành. Sáu lỗi BLOCK ở trên đều tồn tại trong một bộ tài liệu đã "đủ file, đủ mục, đã commit".

---

## 14. Đối chiếu tiêu chí nghiệm thu

| Tiêu chí task | Ở đâu |
|---|---|
| Tài liệu trong package `memory/`, nêu rõ không có runtime | [memory/README.md](../src/ecommerce_callcenter_agent/memory/README.md) + banner đầu ba tài liệu |
| SQLite vs Mem0: 15 tiêu chí, nguồn chính thức, khuyến nghị, điều kiện đổi | [DESIGN_MEMORY_STORE.md](DESIGN_MEMORY_STORE.md) §3–5 |
| Profile: loại thông tin, schema logic, khoá/scope, nguồn, hiệu lực, xác nhận, đổi ý, xung đột, hết hạn | §2, §8; [SCHEMA §1–2, §11](DESIGN_MEMORY_SCHEMA.md) |
| Episodic: đơn vị lưu, tóm tắt + trường cấu trúc, liên kết nguồn/khách/phiên, kết quả, việc còn lại | D4; [SCHEMA §3–4](DESIGN_MEMORY_SCHEMA.md) |
| Schema logic + bản ghi ví dụ | [SCHEMA](DESIGN_MEMORY_SCHEMA.md) — ví dụ ở §2, §3.2, §4, §5, §9 |
| Cách đọc lại để tạo Call Brief, không nạp cả lịch sử | §9.1, §9.5 |
| Số tầng được chốt, trách nhiệm, input/output, chủ sở hữu | §7 (L1–L5) + §4 (4 pipeline) |
| Ranh giới harness / `mcp-memory` / policy / storage; phần nào LLM, phần nào code | §7 + [SCHEMA §12](DESIGN_MEMORY_SCHEMA.md) |
| WHEN / EXTRACT / HOW tách bạch, có bảng quyết định và luồng lỗi | §8.1 / §8.2 / §8.3 + §7 (reject/defer/error) |
| Walkthrough ≥5 ca, có ca **không được ghi** | §11 (W1–W14; W4 và W6 là ca không ghi) |
| Khác biệt với tài liệu hiện tại, quyết định cần duyệt, kế hoạch triển khai | §3, §12, §13 |
| Ràng buộc an toàn: danh tính/quyền, PII, không thay commerce, checkpoint ≠ memory | D6, D7, §2, §6, §10 |

**Tuyên bố hoàn thành đúng.**

> **Được nói:** "Memory Core đã được thiết kế"; "schema logic đã được đề xuất"; "các ranh giới và
> dependency đã được xác định"; "có thể chuyển cho implementation owner sau khi phê duyệt".
>
> **Không được nói:** "Memory đã chạy"; "CCR/RQR đạt"; "không rò PII"; "đã xoá vật lý"; "mentor đã
> duyệt" — khi chưa có bằng chứng tương ứng. Cụ thể ở thời điểm này: **không có dòng code runtime nào
> của memory**, không có DB, không có test memory, và P0 ở §10.1 **chưa được vá**.
