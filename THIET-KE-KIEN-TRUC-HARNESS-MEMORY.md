# Thiết kế kiến trúc Harness + Memory (v6)

> **v6:** mục 18 là phần chi tiết logic mới và **được ưu tiên hơn** các mục cũ khi hai bên khác nhau:
> - Notes nhúng sau lời đáp (6.2, 6.2.1, 6.2.2, 6.9) được **thay bằng extractor chạy song song** (18.1).
> - Stream + guard được đơn giản hóa (18.2, thay phần "sửa phần chưa gửi" ở 6.7).
> - Vòng tool bị giới hạn theo **ngân sách thời gian**, trần 3 vòng (18.3, thay mức "≤ 2 vòng" ở 6.1/6.7).
> - Thêm prompt caching (18.4).
> - Thêm sales stage vào working memory (18.5).
> - Audio offline tách thành luồng riêng; voice là adapter đứng trước agent (18.6, thay 6.6 và 10.1).
> - Lộ trình mục 17 đã được viết lại theo v6.

Tài liệu này (1) đánh giá sơ đồ "Harness / Loop / 3 loại memory" so với đề SUDO CODE 2026 Vòng 1, (2) đề xuất thiết kế
sửa lại cho khớp đề, không phụ thuộc công nghệ đang dùng, và (3) chỉ ra phần nào của repo hiện tại nên giữ, phần nào nên thay.

Quy ước:
- Số latency là **ước lượng** với giả định **1 lần gọi LLM = 2 s**, chưa đo.
- Mục "repo hiện tại" (mục 14) đã đối chiếu với code: `agent/runtime.py`, `agent/memory.py`, `agent/nodes/orchestrator.py`,
  `memory/admission.py`, `memory/recall.py`, `perception/pipeline.py`, `perception/extract.py`, `audio/pipeline.py`.
  Phần chưa đọc được ghi rõ là "chưa kiểm".
- Đường đi chi tiết của từng luồng vào (chat, lượt ASR, audio upload) nằm ở mục 6.4–6.6 và mục 10.
- Kiến trúc controller + agent loop ở mục 4.1; luồng trong agent (lấy thông tin, gọi tool, trích xuất/lưu, Brief/identity,
  handoff) so cũ/mới ở mục 6.7–6.8, 5.1–5.3 và 11.5.
- Notes: cách sinh và tách khỏi lời đáp ở 6.2.1–6.2.2; notes → bộ nhớ ở 6.9; trace BTC và trace nội bộ ở 13.1.
- Những gì đổi so với các bản trước được liệt kê ở mục 19.

---

## 1. Sơ đồ gốc nói gì

```
Input (User prompt + Chat history + System prompt) ─▶ Working memory (RAM)
Procedural memory (skill.md)                     ──▶ ┐
Semantic memory (vector, top-k RAG)              ──▶ ├──▶ Working memory ─▶ LLM ⇄ Tools (loop) ─▶ Guardrails ─▶ Reply
Episodic memory (SQL+vector, relevance+recency)  ──▶ ┘
Reply ─▶ lưu messages ─▶ Episodic ─▶ "chỉ consolidate sau N chat mới" ─▶ Summarizer (model rẻ) ─▶ distill facts ─▶ Semantic
```

Ý tưởng đáng giữ:
1. Đường nóng (trả lời) tách khỏi đường lạnh (học/tóm tắt).
2. Ba loại bộ nhớ khác tính chất: thủ tục, ngữ nghĩa, giai đoạn.
3. Working memory là thứ duy nhất model nhìn thấy; các kho đổ vào có chọn lọc.
4. Guardrail đứng giữa model và khách.

---

## 2. Sơ đồ có phù hợp với đề không

**Kết luận: dùng làm xương sống được.** 5 phần khớp đề, 1 phần sai, 2 phần rủi ro, và thiếu 6 thứ đề chấm điểm.

| Phần | Đề yêu cầu | Đánh giá | Cần chỉnh |
|---|---|---|---|
| Working memory | C.1: "khách vừa nói gì, đang chờ xác nhận gì"; đổi ý trong phiên | Khớp | Slot có trạng thái, đổi ý thì vô hiệu giá trị cũ |
| Episodic | C.1: tóm tắt từng cuộc gọi | Khớp | Cần **sổ báo giá có ngày** và **việc còn treo**, không chỉ chat log |
| Procedural (skill.md) | C.5: Exemplar Bank, kịch bản phản đối; thưởng: Playbook | Khớp | Cổng duyệt của người |
| Loop + Tools | C.2: ≥ 3 tool, giá lấy từ tool; C.3: MCP | Khớp | Giới hạn vòng tool vì TTFT p95 ≤ 3 s, tổng p95 ≤ 8 s |
| Lưu sau Reply | Đề không quy định; có lợi cho latency | Khớp | Ghi bền **mỗi lượt**, không đợi hết phiên (mục 8) |
| **"Consolidate sau N chat"** | Call 2 chỉ "vài ngày sau"; kịch bản 2–3 cuộc | **Sai** | Fact cần cho call 2 phải được ghi trước khi phiên kết thúc; N chỉ dùng để nén |
| Semantic = vector top-k | RQR/CCR chấm **theo slot** (`must_not_ask`, `must_carry_over`) | **Rủi ro** | Profile phải tra **chính xác theo key**; vector chỉ là chỉ mục phụ |
| Summarizer distill facts | C.1: ghi gì/không ghi gì, chống đầu độc (M2) | **Rủi ro** | LLM chỉ được **đề xuất**; code chấp nhận khi có bằng chứng nguyên văn |
| *(thiếu)* Nhận diện khách | C.2: Session Continuity, bắt buộc số 1 | Thiếu | Mục 5 |
| *(thiếu)* Call Brief | C.2: ≤ 5 s, nạp trước khi bắt máy | Thiếu | Mục 9 |
| *(thiếu)* Trích intent/entity | B.1, C.1; Entity Accuracy SĐT/tiền | Thiếu | Mục 10 |
| *(thiếu)* PII + xóa dữ liệu 1 khách | C.1 | Thiếu | Mục 11.4 |
| *(thiếu)* Baseline + trace chấm | C.4: 5 chỉ số, 1 lệnh, cùng runtime | Thiếu | Mục 13 |
| *(thiếu)* Vòng cải tiến | C.5: ≥ 1 cơ chế, đo 2 vòng | Thiếu | Mục 13 |

Đề chấm **theo slot và theo ngày**. Vì vậy thiết kế dưới đây lấy **kho có cấu trúc làm gốc** và giữ đường ghi cốt lõi **tất định**.

---

## 3. Năm nguyên tắc thiết kế

1. **Structured trước, vector sau.** Mọi thứ đề chấm (slot, giá đã báo, việc treo, đơn) nằm trong bảng có key, có ngày, có nguồn.
2. **LLM đề xuất, code chấp nhận.** Mọi fact do model trích phải kèm câu nguyên văn của khách; code kiểm câu đó có thật trong lượt, rồi mới ghi.
3. **Mỗi lượt điển hình chỉ 1 lần gọi LLM.** Không có lần gọi riêng chỉ để trích xuất; phần trích xuất mềm đi kèm chính lần gọi trả lời (mục 6.2).
4. **Đường ghi cốt lõi không dùng LLM và ghi bền mỗi lượt.** Call 2 không phụ thuộc vào job nền chạy kịp; số đo tái lập được.
5. **Một runtime cho mọi đường vào.** Chat, audio offline (replay), voice và baseline `memory=off` đi cùng một code path.

---

## 4. Tổng quan

```mermaid
flowchart TB
    subgraph OPEN["MỞ PHIÊN — 1 lần, không LLM, ≤ 0.5 s"]
        ID["Identity<br/>SĐT / Zalo / FB → customer_id<br/>(nhiều khách khớp → ambiguous)"]
        BR["Call Brief<br/>fact · việc treo · giá đã báo · KM còn/hết · must_not_ask"]
        ID --> BR
    end

    subgraph TURN["MỖI LƯỢT — ngân sách ≤ 7 s"]
        direction TB
        G1["① Input guard<br/>PII → token · chuẩn hóa · entity cứng bằng luật"]
        WM["② Working memory<br/>slot · giỏ · báo giá · brief · 3–6 lượt gần nhất · skill"]
        LP["③ LOOP: LLM ⇄ Tools (≤ 2 vòng)<br/>output = lời đáp + notes có cấu trúc"]
        G2["④ Output guard<br/>claim có nguồn · ask-guard · fallback"]
        RP["⑤ Stream lời đáp đã kiểm"]
        W1["⑥ W1: ghi bền lượt (không LLM, sau stream)"]
        G1 --> WM --> LP --> G2 --> RP --> W1
    end

    subgraph STORE["KHO — sau mcp-memory"]
        PRF["Profile: fact(scope,key) · TTL · nguồn · revision"]
        EPI["Episodic: turn_log · episode · quote_ledger · open_item"]
        PRO["Procedural: skills + exemplar bank (đã duyệt)"]
        VEC["Vector (phụ, tùy chọn)"]
    end

    subgraph CLOSE["ĐÓNG PHIÊN — kết thúc rõ ràng hoặc idle timeout"]
        W2["W2: tóm tắt episode bằng template (không LLM)"]
        W3["W3 (tùy chọn): model rẻ làm giàu<br/>sentiment · loại phản đối · bài học"]
        W4["W4: nén episode cũ sau N phiên"]
        W2 --> W3 --> W4
    end

    TOOLS["mcp-commerce · mcp-knowledge<br/>crm · catalog · inventory · pricing · order · callback · handoff · policy.search"]

    BR --> WM
    PRF & EPI & PRO --> BR
    PRO --> WM
    LP <--> TOOLS
    W1 --> PRF & EPI
    EPI --> W2
    W2 --> EPI
    W3 --> PRF & EPI
    EPI -.-> VEC
    G2 -- "không có thông tin" --> GAP["Knowledge Gap log"]
```

### 4.1. Controller trung tâm + agent loop

Kiến trúc **không phải tuyến tính một mạch** tới LLM, và cũng không để LLM làm trung tâm điều phối. Có hai tầng:

- **Controller (code)**: giữ state của phiên, chạy các **cổng** trước loop theo thứ tự cố định, nhận **sự kiện quay lui** từ trong loop.
- **Agent loop** (LLM ⇄ tool) nằm bên trong: controller giao việc, nhận kết quả về.

```mermaid
flowchart TB
    IN[Lượt khách] --> G0[Input guard + perceive bằng luật]
    G0 --> C{{CONTROLLER - code}}

    subgraph PRE["Cổng trước loop (code, không LLM)"]
        ID[Identity gate<br/>resolved / ambiguous / not_found / unresolved]
        BR[Brief: dựng hoặc dùng cache]
        HV[Handoff verdict<br/>required / allowed / forbidden]
        PF[Prefetch tool đọc ‖ retrieval policy]
    end

    C --> ID --> BR --> HV
    HV -- required --> HO[Nhánh handoff<br/>code gọi handoff.transfer]
    HV -- allowed / forbidden --> PF

    subgraph LOOP["Agent loop"]
        LLM[LLM: lời đáp + notes / tool call]
        T[Tool qua action guard]
        CK[Kiểm câu: grounding · verifier · ask · persona · handoff]
        LLM -- tool call --> T --> LLM
        LLM -- lời đáp --> CK
        CK -- lỗi, lần 1 --> FB[Feedback hint] --> LLM
    end

    PF --> LLM
    HO --> LLM
    T -- select_customer --> ID
    CK -- đạt --> OUT[Stream + W1 ghi bộ nhớ]
    CK -- vẫn lỗi sau 1 lần sửa --> SAFE[Bỏ câu lỗi + câu an toàn] --> OUT
```

Ba đường quay lui làm kiến trúc không tuyến tính:

| Sự kiện | Từ | Quay về |
|---|---|---|
| Model gọi `select_customer` (khách tự giới thiệu mà luật không bắt được) | Tool trong loop | Cổng identity → dựng Brief → quay lại LLM cùng lượt (mục 5.2) |
| Kiểm câu phát hiện lỗi | Bước kiểm | LLM kèm feedback hint, tối đa 1 lần (mục 6.7) |
| Handoff `required` | Cổng handoff verdict | Nhánh handoff → LLM viết câu báo khách (mục 11.5) |

**Trong code:** controller chính là node `orchestrator` (LangGraph, mọi node quay về `orchestrator`, kiểu nan hoa). Trước đây node này
vừa điều hướng vừa gọi LLM; nay **đã tách**: `orchestrator` (`agent/nodes/orchestrator.py`) chỉ điều hướng bằng code và không gọi
model, còn bước LLM là node `agent` (`agent/nodes/agent.py`). Mỗi lượt đi qua controller, controller chọn node kế tiếp theo thứ tự cố
định: `identity` → `retrieval` → prefetch tool đọc → handoff bắt buộc → `agent`. Node `agent` trả về tool call (sang `dispatch`)
hoặc câu trả lời cuối (sang `respond`), rồi mọi đường lại quay về `orchestrator`. Chỉ `orchestrator` được nối tới `agent`, nên không
đường nào bỏ qua các cổng.

**Một lượt, cũ và mới:**

```
CŨ
input guard → perceive LLM → [graph] working → orchestrator
   → identity (nếu có SĐT mới / ambiguous) → retrieval (policy BM25 + profile + episodic) → brief
   → orchestrator LLM ⇄ dispatch → tool → quote → observe   (≤ 4 vòng)
   → kiểm bản nháp → viết lại 1 lần (LLM) nếu lỗi → respond → output guard
   → trả nguyên câu (không stream) → _remember (ghi bộ nhớ)

MỚI
input guard → perceive bằng luật → identity gate → brief (cache) → handoff verdict
   → [song song] retrieval ‖ prefetch tool đọc
   → LLM trả lời + notes ⇄ tool   (≤ 2 vòng)
   → kiểm từng câu; lỗi → feedback hint → LLM sửa phần chưa gửi (1 lần) → vẫn lỗi → câu an toàn
   → stream → W1 ghi bộ nhớ
```

---

## 5. Mở phiên và nhận diện

| Trường hợp | Xử lý |
|---|---|
| Hotline có SĐT, Zalo/FB có ID kênh | Tra `identity_link` → `customer_id` → dựng Brief **trước câu đầu tiên** |
| Nhiều khách cùng một SĐT | `ambiguous`: **không nạp hồ sơ ai**, hỏi xác minh nhẹ ("dạ cho em xin tên người nhận đơn trước ạ") |
| Chat không có định danh, khách để lại SĐT giữa chừng | **Nhận diện muộn**: khi entity SĐT xuất hiện, tra lại, dựng Brief giữa phiên, gộp `identity_link` |
| Số lạ / khách mới | Brief rỗng, `must_not_ask` rỗng, mọi thứ ghi theo phiên mới |

Call Brief chỉ đọc SQL và gọi `pricing.get_quote`/`inventory.check` song song cho các SKU đã báo, để biết KM/hàng còn hay hết.

### 5.1. Identity là cổng chạy mỗi lượt

| Trạng thái | Brief | LLM được làm gì | Fact của lượt |
|---|---|---|---|
| `resolved` | Dựng 1 lần, cache; dựng lại khi danh tính đổi hoặc W1 ghi fact mới | Đủ quyền | Ghi ngay |
| `ambiguous` (SĐT khớp nhiều hồ sơ) | **Rỗng**, không nạp hồ sơ ai | Chỉ tư vấn thông tin công khai; context có note "hỏi tên bằng câu mở, không gợi ý tên"; action guard chặn tool riêng tư (`order.status`, `order.create`…) | Hoãn (`deferred`) |
| `not_found` / số lạ | Rỗng | Như khách mới | **v6:** có SĐT → đăng ký khách mới vào CRM overlay, chuyển `resolved` và ghi ngay (mục 5.4) |
| `unresolved` (chat chưa có SĐT) | Rỗng | Tư vấn công khai | Hoãn |

Tín hiệu kích hoạt tra lại: **regex** thấy SĐT/ID kênh mới trong lượt (hiện tại lấy từ `phone_ref` do perceive LLM trích),
hotline có số gọi đến ngay khi bắt máy, hoặc trạng thái đang `ambiguous`. CRM lookup được cache nên vào lại cổng mỗi lượt không tốn gì.

### 5.2. Giải quyết `ambiguous`: kéo qua nhiều lượt, có 2 đường

```
Lượt 1: SĐT 09xx khớp [Loan, Dung]
   identity = ambiguous → Brief rỗng → LLM: "Dạ cho em xin tên người đặt hàng trước ạ?"
   fact khách nói → deferred

Lượt 2: "chị là Loan"
   ĐƯỜNG 1 — cổng identity (code, trước LLM): self_identification thấy tên khớp đúng 1 ứng viên
   → resolved → DỰNG BRIEF GIỮA PHIÊN → ghi bù fact deferred
   → LLM trả lời với Brief đầy đủ ("Dạ chị Loan, lần trước chị hỏi AirPure X…")

   ĐƯỜNG 2 — trong loop: luật không bắt được cách khách tự giới thiệu
   → model gọi select_customer kèm câu nguyên văn → code kiểm đúng là lời tự giới thiệu
   → controller quay về cổng identity → dựng Brief → quay lại LLM trong cùng lượt
```

Không chọn ai khi: chỉ nhắc tên người khác, trùng tên giữa các ứng viên, giới thiệu hai tên. Giữ `ambiguous`; khi cần danh tính
(tạo/tra đơn) thì hỏi SĐT khác hoặc tên + địa chỉ. Mức tin cậy `self_identified` thấp hơn định danh: Brief ẩn danh sách đơn, tra/sửa
đơn vẫn cần mã đơn.

Repo **đã có** cả hai đường (`identity/self_identification.py`, `select_customer` trong `agent/nodes/identity.py`). Thiết kế chỉ đổi
tín hiệu "có SĐT mới" từ perceive LLM sang regex.

### 5.3. Liên kết session/kênh và lưu DB

| | Cũ | Mới |
|---|---|---|
| Liên kết Zalo/FB ↔ SĐT | `_channel_links`: **dict trong RAM** của `AgentRuntime`, restart là mất | Bảng `identity_link` trong store |
| Fact hoãn khi chưa nhận diện | `deferred_candidates` trong checkpoint `InMemorySaver` | Bảng trong store |
| Dựng Brief | Node `brief` dựng lại **mỗi lượt**; không precompute | Dựng 1 lần lúc mở phiên (hoặc khi resolve giữa phiên), cache |

**Lưu DB không làm mất tính tái lập, và không cần reset DB bằng tay.** Eval runner đã tạo **một file SQLite riêng cho mỗi scenario**
(`evaluation/runner.py:192`, `<scenario_id>.sqlite3`): giữ giữa call 1 và call 2 của cùng scenario, làm mới giữa các scenario.
`identity_link` và fact hoãn nằm **trong cùng store đó**, nên:
- **Eval:** mỗi scenario bắt đầu từ DB sạch; mọi lần ghi do code quyết nên tái lập được.
- **Production/demo:** restart server không mất liên kết kênh và fact đang hoãn.

### 5.4. Khách mới ngoài CRM: CRM overlay trong RAM

**Lỗ hổng hiện tại (đã kiểm code).** Identity chỉ tra `crm.get_customer`, tức danh sách 62 khách nạp từ
`dataset/btc/catalog/crm_seed.json`, và chỉ đọc. Khách không có trong CRM thì luôn `not_found`. Fact của khách đó chỉ nằm trong
`deferred_candidates` (`agent/memory.py:859`) và **không bao giờ được ghi**. Kết quả: khách mới gọi lần 2 vẫn bị hỏi lại từ đầu,
đúng Case 1 của đề.

Eval hiện không bắt được lỗi này, vì **cả 77 kịch bản** (BTC 7, nhóm 50 + 12, mở rộng 8) đều dùng SĐT có trong CRM seed.

**Thiết kế.** CRM seed vẫn nạp vào RAM như hiện tại. Thêm một **lớp ghi trong RAM (overlay)** và một tool ghi.
Không ghi ra file, không ghi DB. Đủ cho test và demo; bản thật sẽ ghi vào CRM thật.

```
crm.get_customer(phone | zalo_id | fb_id)
   1. tra BTC mock (crm_seed.json, giữ nguyên logic tham chiếu)  → có → trả như cũ
   2. không có → tra overlay (RAM)                                → có → trả bản ghi overlay
   3. không có ở cả hai                                           → {"found": false}

crm.register_customer(phone, channel, zalo_id?, fb_id?, name?, honorific?)   ← tool MỚI, trusted
   → customer_id = "NEW-" + HMAC(salt, phone)[:10]     (tất định: cùng SĐT → cùng id)
   → idempotent: gọi lại với cùng SĐT trả lại đúng bản ghi
   → bổ sung zalo_id/fb_id vào bản ghi đã có (liên kết kênh, Case 2)
```

**Quy tắc**

| Điểm | Quy tắc | Lý do |
|---|---|---|
| Overlay đặt ở đâu | Trong wrapper `mcp_servers/commerce_server.py`, **không sửa list `CRM` trong `mock_tools.py`** | BTC coi `mock_tools.py` là logic tham chiếu và kiểm bằng `validate_scenarios.py`. Điều chỉnh đề §3 cho phép **thêm** tool |
| Ai được gọi `crm.register_customer` | **Chỉ harness** (cổng identity), không có trong danh sách tool của model | Model không được tự tạo hay sửa danh tính |
| Khi nào gọi | Identity `not_found` **và** đã có SĐT | Chat chưa có SĐT (`unresolved`) thì vẫn hoãn; khách để lại SĐT thì đăng ký và ghi bù fact hoãn |
| `customer_id` tất định | `NEW-` + HMAC(SĐT) | Restart server thì overlay mất, nhưng gọi lại tạo **đúng id cũ**, nên bộ nhớ trong store (theo `customer_id`) tự nối lại. Không đưa SĐT thô vào id |
| Mức tin cậy | Hotline có số gọi đến → `resolved` (như khách CRM). SĐT khách tự gõ trong chat → `resolved` với `reason = self_registered`, tin cậy thấp: Brief ẩn danh sách đơn, tra/sửa đơn vẫn cần mã đơn | SĐT gõ tay có thể là số người khác |
| Vòng đời overlay | Overlay sống trong process MCP commerce. Eval: **reset ở `evaluation_begin_scenario`**, cùng chỗ `FixtureManager` đang reset `BTC.CRM`/`_ORDERS` mỗi kịch bản. API/demo: một overlay cho cả process | Mỗi worker eval có một subprocess MCP riêng và chạy các kịch bản lần lượt; reset theo kịch bản giúp không rò dữ liệu |
| Thứ tự ưu tiên | CRM seed thắng overlay. Một SĐT xuất hiện ở cả hai thì dùng bản CRM | CRM là nguồn sự thật |
| Đơn hàng | Giữ như mock hiện tại (`_ORDERS` trong RAM) | Cùng triết lý: RAM đủ cho test |
| Trace | `crm.register_customer` là tool do harness gọi, ghi vào `tool_calls` như prefetch | Minh bạch khi chấm |

**Luồng khách mới gọi 2 lần**

```
Cuộc 1: 0987xxx → CRM: không · overlay: không → not_found
        → crm.register_customer(0987xxx, hotline) → NEW-a1b2… → resolved
        → tư vấn, báo giá, hẹn hỏi chồng → W1 ghi fact/quote/blocker theo NEW-a1b2…
Cuộc 2: 0987xxx → CRM: không · overlay: có NEW-a1b2… → resolved
        → Brief đầy đủ → mở đầu bằng xác nhận tiếp nối
```

**Bản thật:** `crm.register_customer` ghi vào CRM thật; mọi phần khác giữ nguyên.

**Test cần thêm:** 1–2 kịch bản dùng SĐT không có trong CRM seed (khách mới gọi 2 lần; khách chat để lại SĐT rồi gọi hotline).

---

## 6. Một lượt

### 6.1. Các bước

| # | Bước | LLM? | Ghi chú |
|---|---|---|---|
| 1 | Input guard: PII → token; chuẩn hóa teencode/không dấu; **entity cứng bằng luật** (SĐT, tiền, ngày, size, màu, thanh toán, SKU) | Không | Code cần các giá trị này **trước** model: định danh, giỏ, guard tạo đơn |
| 2 | Cập nhật slot và giỏ; đổi ý → vô hiệu giá trị cũ, báo giá cũ mất hiệu lực | Không | |
| 3 | Prefetch bằng code khi luật nhận ra nhu cầu rõ (hỏi giá SKU đã biết, ý định mua) | Không | `pricing.get_quote` + `inventory.check` song song; giúp model trả lời trong 1 vòng |
| 4 | Dựng working memory có ngân sách token | Không | Brief + slot + lịch sử ngắn + skill phù hợp + policy liên quan |
| 5 | **Loop LLM ⇄ tool** | **1–3** | Tối đa 2 vòng tool |
| 6 | Kiểm từng câu (grounding, verifier, ask, persona, handoff) | 0–1 | Sai → **feedback hint, LLM sửa phần chưa gửi tối đa 1 lần**; vẫn sai → bỏ câu lỗi + câu an toàn (mục 6.7) |
| 7 | Stream câu đã kiểm | — | TTFT = lúc câu đầu qua guard |
| 8 | **W1: ghi bền** lượt + fact được chấp nhận | Không | Sau khi stream xong, không nằm trong TTFT |

### 6.2. Notes có cấu trúc đi kèm câu trả lời (thay cho bước "perceive" riêng)

> **Đã thay ở v6** bằng extractor chạy song song (mục 18.1). Mục 6.2–6.2.2 và 6.9 chỉ giữ lại để tham khảo. Các bước kiểm
> từng mục ở 6.9(a) và cách đổi sang entity ở 6.9(b) **vẫn áp dụng** cho đầu ra của extractor.

Lần gọi LLM cuối của lượt trả về **lời đáp trước**, rồi một khối notes nhỏ sau dấu phân cách. Stream dừng tại dấu phân cách
nên TTFT không đổi:

```json
{
  "intent": "hoi_gia | tu_van | chot_don | doi_tra | hen_goi_lai | khieu_nai | khac",
  "facts":   [{"key": "room_area_m2", "value": 25, "quote": "phòng nhà chị 25 mét vuông"}],
  "blockers":[{"kind": "hoi_nguoi_nha", "who": "chong", "quote": "để chị hỏi anh nhà đã"}],
  "commitments": [],
  "questions_asked": [{"slot": "budget_vnd", "kind": "confirm"}]
}
```

Notes **chỉ phục vụ ghi bộ nhớ** (`intent`, `facts`, `blockers`, `commitments`). Riêng `questions_asked` là tùy chọn và **chỉ dùng nội bộ**,
để so với bộ trích câu hỏi tất định; nó **không** là nguồn của trường `questions` trong trace BTC (mục 13.1).

Code xử lý notes (chi tiết ở 6.9):
- `quote` phải là **chuỗi con** của câu khách trong lượt (sau chuẩn hóa); không khớp thì bỏ. Chặn model bịa fact.
- Entity cứng (tiền, SĐT, ngày) **luôn lấy từ luật** ở bước 1; notes chỉ được bổ sung, không được ghi đè.
- Notes lỗi định dạng thì bỏ qua; lời đáp vẫn đi, hệ thống chỉ mất fact mềm của lượt đó.

Lợi ích: có đủ trích xuất intent/entity mà đề yêu cầu, có `blocker` ngay trong lượt (đây là trường `must_carry_over` của kịch bản mẫu),
mà **không thêm một lần gọi LLM**. Chi phí: thêm khoảng 40–80 token output cho lần gọi cuối.

#### 6.2.1. Lần gọi nào sinh notes

| Vòng | LLM trả về | Notes? |
|---|---|---|
| Vòng gọi tool | `tool_calls`, không có chữ | Không |
| Vòng cuối | Lời đáp + notes | **Có** |
| Lần sửa theo feedback (6.7) | Phần lời đáp còn lại | Không. Dùng notes của bản nháp đầu (harness đã đọc hết bản nháp khi gom lỗi) |
| Handoff `required` (11.5) | Câu báo đã chuyển + notes | Có |

Notes mô tả **lời khách**, không mô tả lời agent, nên sửa lời đáp không làm notes sai.

Prompt hệ thống thêm: *"Sau lời đáp, viết `<<<NOTES>>>` rồi một JSON theo schema. Chỉ ghi điều khách nói trong lượt này, mỗi mục kèm
`quote` chép nguyên văn lời khách. Không chắc thì để trống."*

#### 6.2.2. `split_notes`: một hàm cắt dùng chung cho mọi đầu ra

```
raw LLM output ─▶ split_notes(text) ─▶ (reply_text, notes_json)
                       │
                       ├─ reply_text ─▶ kiểm câu ─▶ stream cho khách
                       │                        └─▶ agent_text trong trace BTC
                       │                        └─▶ tin nhắn AI lưu trong lịch sử hội thoại
                       └─ notes_json ─▶ W1 (ghi bộ nhớ) + capture_trace nội bộ
```

Ba chỗ dùng **chung** kết quả `split_notes`, nên luôn khớp nhau:

1. **Bộ tách stream**: token đi qua bộ đệm giữ lại vài ký tự cuối (dấu phân cách có thể bị cắt giữa hai token: `<<<NO` + `TES>>>`);
   thấy dấu phân cách thì ngừng gửi, phần sau vào `notes_buffer`, cuối stream mới `json.loads`.
2. **`agent_text` trong trace BTC** = **đúng những câu khách đã nhận** sau guard, không bao giờ lấy output thô của LLM.
3. **Lịch sử hội thoại**: tin nhắn AI chỉ giữ `reply_text`; notes nằm trong state/trace, nên lượt sau model không thấy notes cũ và không tốn token.

Ca model viết lệch:

| Ca | Xử lý |
|---|---|
| Dấu phân cách bị cắt giữa hai token | Bộ đệm giữ ký tự cuối trước khi gửi |
| Quên dấu phân cách nhưng vẫn viết khối JSON ở cuối | Regex cắt khối `{...}` cuối nếu parse được JSON **đúng schema notes**; coi là notes |
| Viết sai dấu (`<<NOTES>>`, `NOTES:`) | Regex chấp nhận vài biến thể |
| Không cắt được, câu trông như JSON/dữ liệu nội bộ | Persona guard (`_INTERNAL`) bắt; câu đó bị bỏ, không lọt ra khách |
| Notes hỏng/cắt cụt/không có | `notes = {}`; lời đáp vẫn đi; ghi `notes_status` vào `capture_trace` |

**Test hồi quy** cho runner: với mọi dòng trace, `"<<<NOTES>>>" not in agent_text` và `agent_text` không chứa khối JSON; reply gửi khách
cũng vậy. Test này bắt luôn trường hợp model đổi cách viết notes.

**Dự phòng** nếu model hay lẫn notes vào lời: tool call `record_notes` trong cùng message (có cả `content` lẫn `tool_calls`). Harness coi
`record_notes` là tool kết thúc: không thực thi, không tính là vòng tool, không gọi LLM thêm. Không chọn structured output
`{"reply": ..., "notes": ...}` vì khó stream phần `reply`.

### 6.3. Latency mỗi lượt (LLM = 2 s)

| Kịch bản | Lần LLM | Tổng | TTFT |
|---|---|---|---|
| Mở phiên + Brief | 0 | ≈ 0.2–0.5 s | — |
| Tư vấn/hỏi đáp, bằng chứng đã có trong working memory hoặc đã prefetch | 1 | ≈ 2.5–3.0 s (gồm notes) | ≈ 1–2 s nếu stream |
| Cần 1 tool mà prefetch không đoán được | 2 | ≈ 4.5–5 s | ≈ tổng − notes |
| Chốt đơn: prefetch quote + tồn kho → model gọi `order.create` → xác nhận | 2 | ≈ 4.5–5 s | ≈ 4 s |
| Giới hạn cứng | 3 | ≈ 7 s | Quá 7 s: câu fallback |

TTFT p95 ≤ 3 s đạt được khi phần lớn lượt rơi vào hàng "1 lần LLM". Đây là lý do prefetch bằng code (bước 3) quan trọng hơn mọi tối ưu khác.

**So với repo hiện tại, cùng lượt "khách hỏi giá" (cần `pricing.get_quote`):**

| | Hiện tại | Thiết kế này |
|---|---|---|
| Perceive (LLM) | 2 s | 0 (luật, vài ms) |
| LLM quyết định gọi tool | 2 s | 0 (code prefetch trước) |
| LLM viết lời đáp | 2 s | 2 s |
| **Tổng** | **≈ 6 s** | **≈ 2–2.5 s** |
| **TTFT** | **≈ 6 s** (orchestrator không stream) | **≈ 1 s** (stream câu đầu đã qua guard) |

Phần đóng góp của từng thay đổi:

| Thay đổi | Giảm tổng | Giảm TTFT | Áp dụng cho |
|---|---|---|---|
| Bỏ perceive LLM | ≈ 2 s | ≈ 2 s | Mọi lượt (perceive chỉ trả JSON ngắn, thực tế có thể < 2 s) |
| Prefetch tool đọc | ≈ 2 s | ≈ 2 s | Lượt mà luật đoán được tool (hỏi giá, chốt đơn) |
| Stream lời đáp | 0 | Từ "cả lượt" xuống "câu đầu" | Mọi lượt; **tác động trực tiếp nhất tới TTFT** |
| Giới hạn vòng tool; sửa chỉ phần chưa gửi | 0 ở lượt điển hình | Cắt đuôi p95 | Lượt bất thường (hiện tối đa ≈ 6 lần LLM) |

Chỉ bỏ perceive mà không stream thì TTFT vẫn ≈ 4 s. Thứ tự làm nên là stream → prefetch → giới hạn vòng → bỏ perceive (mục 17).

### 6.4. Perceive bằng luật và prefetch (luồng chat text và lượt ASR)

Perceive trước LLM **chỉ dùng luật** (regex, từ điển, ITN, search catalog). Việc của nó là cho code biết những gì code cần
**trước** khi model chạy, và chuẩn bị sẵn dữ liệu để model không phải tự gọi tool.

```
Câu khách: "con AirPure X giá sao em, còn khuyến mãi không"
   │
   ▼
[Chuẩn hóa]  chat: normalize (teencode, không dấu)  ·  lượt ASR: prepare_audio_text (ITN, bảo vệ SĐT đọc bằng lời)
   │
   ▼
[Perceive bằng luật]  (vài ms, không LLM)
   intent ≈ hoi_gia          ← regex "giá sao", "khuyến mãi"
   sku    = AIRPURE-X        ← search catalog
   │
   ▼
[Prefetch]  pricing.get_quote + inventory.check song song  (vài chục ms)
   │
   ▼
[LLM] context đã có giá + KM + tồn kho → trả lời ngay, 1 lần gọi (+ notes)
```

**Entity và cách lấy:**

| Loại | Cách lấy | Code có sẵn |
|---|---|---|
| SĐT | Regex | `guardrails/pii.py` |
| Tiền ("4 triệu 890", "249k", "bốn triệu tám trăm…") | Regex + bộ đọc số tiếng Việt | `perception/numbers.py` |
| Ngày hẹn ("thứ 6", "tuần sau") | Regex + tính theo `call_date` | `perception/audio_dates.py` |
| Size, màu, số lượng, thanh toán | Từ điển + regex | `perception/fallback.py` |
| Sản phẩm/SKU | Search catalog (fuzzy/BM25), không phải regex | `entity_schema.catalog_candidates` |
| Loại lượt: chốt, từ chối, hẹn lại, phản đối… | Regex trên câu đã bỏ dấu | `agent/turn_kind.py` |

Repo hiện đã chạy luật trước (`_draft_entities` trong `perception/extract.py`), rồi mới gọi LLM duyệt. Thiết kế này giữ phần
luật và bỏ lần gọi LLM đó **ở runtime**.

**Kết quả perceive bằng luật dùng cho 4 việc, đều là việc của code:**

| Dùng cho | Ví dụ |
|---|---|
| Nhận diện khách | Khách đọc SĐT → tra CRM → dựng Brief |
| Cập nhật giỏ/slot trong phiên | "lấy màu trắng" → đổi biến thể, báo giá cũ mất hiệu lực |
| Prefetch tool đọc | Hỏi giá/tồn kho/KM → gọi trước |
| Guard | Nhận ra ý định chốt → kiểm điều kiện trước khi cho tạo đơn |

**Luật prefetch** dùng regex **kết hợp với trạng thái phiên**, không chỉ câu khách:

```
Hỏi giá?   ← regex: "bao nhiêu", "giá sao", "nhiêu tiền", "còn KM không"
  + SKU     ← entity sản phẩm lượt này, hoặc sản phẩm đang bàn trong working memory/giỏ
  → pricing.get_quote(sku) + inventory.check(sku)

Muốn chốt? ← turn_kind = "decision" (regex _ORDER_INTENT đã có)
  + giỏ có SKU
  → pricing.get_quote + inventory.check cho cả giỏ
```

Kết quả prefetch được đưa vào context dưới dạng kết quả tool, nên verifier vẫn nhận nó làm nguồn hợp lệ.

**Khi luật sai:**

| Trường hợp | Hậu quả | Vì sao không thành câu sai |
|---|---|---|
| Bỏ sót (không nhận ra hỏi giá, không biết SKU) | Chậm thêm 1 vòng | Model vẫn có tool và tự gọi như hiện tại |
| Bắt nhầm (prefetch sai SKU) | Tốn 1 tool call đọc | Output guard kiểm giá nói ra khớp đúng SKU/biến thể đang bàn |
| Tool ghi (`order.create`, `order.update`, `schedule.callback`) | — | **Không bao giờ** gọi trước bằng luật; model quyết, có guard |
| Fact cần hiểu nghĩa | — | Luật **không được ghi** vào các key này (mục 6.5) |

Perceive bằng luật là **lớp tăng tốc**: đúng thì bớt 1–2 lần LLM, sai thì chậm hơn chút nhưng câu trả lời vẫn đúng.

### 6.5. Ghi bộ nhớ: luật không quyết định fact mềm

Luật chỉ bắt mặt chữ, nên có thể **bắt nhầm**:

| Câu khách | Luật bắt | Sai vì |
|---|---|---|
| "không phải màu đỏ đâu em" | màu = đỏ | Phủ định |
| "nếu phòng 25 mét thì dùng loại nào" | diện tích = 25 | Giả định |
| "phòng con chị có 15 mét thôi" | diện tích = 15 | Nói về người/phòng khác |
| "bên kia bán 4 triệu" | tiền = 4.000.000 | Giá đối thủ, không phải ngân sách |
| "để chị hỏi anh nhà đã" | (bỏ sót) | Rào cản cần hiểu nghĩa |

Bỏ sót chỉ làm RQR tăng nhẹ. **Bắt nhầm rồi lưu** mới nguy hiểm: call 2 nói sai với khách.

Thiết kế tránh điều này bằng thứ tự thực hiện:

```
Lượt:  [luật] → [LLM trả lời + notes] → stream → [W1 ghi bộ nhớ]
                                                  ↑ lúc này đã có notes từ LLM
```

Ghi bộ nhớ xảy ra **sau** lời đáp, nên fact mềm vẫn do LLM hiểu nghĩa (qua notes), chỉ là trong cùng lần gọi trả lời.
Chất lượng trích ngang perceive hiện tại mà không tốn latency.

| Cần trước model (luật) | Có ghi vào Profile? |
|---|---|
| SĐT → nhận diện | Không, chỉ `identity_link` |
| SKU/biến thể → giỏ, prefetch | Chỉ giỏ trong phiên |
| Ý định chốt → guard tạo đơn | Không |
| Tiền khách nói | **Không bao giờ** là nguồn giá |

**Cổng ghi** (chặn cả khi LLM trích nhầm):

1. **Phân quyền theo key**: mỗi key khai báo nguồn được phép. `room_area_m2`, `has_children`, `blocker`… chỉ nhận từ notes có bằng chứng; luật không ghi được.
2. **Bằng chứng nguyên văn**: `quote` phải là chuỗi con của câu khách trong lượt.
3. **Phủ định/giả định/người khác** kiểm bằng code trên câu bằng chứng ("không phải", "nếu", "giả sử", "của con/của chồng") → không ghi. Đã có `memory/polarity.py`.
4. **Ghi ở mức `STATED`**, chưa phải `CONFIRMED`. Call 2 nói dạng xác nhận ("lần trước chị nói phòng 25m² đúng không ạ?"); khách sửa → `supersede`.
5. **Mâu thuẫn → `disputed`**, không ghi đè im lặng.

Repo hiện có 2–5; thay đổi chỉ là nguồn fact mềm: perceive LLM (trước) → notes (sau).

**Nếu notes không ổn** (model trộn notes vào lời, hoặc notes kém perceive), vẫn giữ LLM để hiểu nghĩa nhưng đổi vị trí:
- chạy perceive LLM **song song** với lần gọi trả lời; W1 đợi perceive xong, TTFT không đổi; hoặc
- chạy perceive LLM **sau** lượt, trong W1; fact vẫn được ghi trước khi phiên kết thúc.

### 6.6. Ba luồng vào và perceive tương ứng

```
HIỆN TẠI (dùng chung extract có LLM)
 chat / lượt ASR trong runtime ─┐
                                ├─▶ normalize ─▶ extract (luật nháp + LLM duyệt)
 audio upload (file ghi âm)  ───┘                 ├─ runtime: extract()                   1 LLM / lượt
                                                  └─ audio:   extract_recording_batch()   1 LLM / 12 lượt

THIẾT KẾ NÀY
 chat text ──────────┐
                     ├─▶ normalize ─▶ perceive bằng LUẬT ─▶ prefetch ─▶ LLM trả lời + notes ─▶ W1
 lượt ASR (voice /   │   (chat hoặc
  replay) ───────────┘    audio_text)

 audio upload ─▶ ASR → diarization → audio_text ─▶ luật + LLM theo lô (giữ như cũ) ─▶ cổng ghi (mục 10)
```

| Luồng | Perceive | Lý do |
|---|---|---|
| Chat text | Luật | Khách đang chờ |
| Lượt ASR vào runtime (voice realtime, replay) | Luật, chuẩn hóa nhánh audio | Khách đang chờ |
| Audio upload (file ghi âm) | Luật + **LLM theo lô** | Không ai chờ, cần trích đúng nghĩa |

Hai luồng **dùng chung phần luật** (`numbers.py`, `fallback.py`, `_draft_entities`, search catalog, `normalize`/`prepare_audio_text`).
Chỉ **lần gọi LLM** bị tách: runtime bỏ, audio upload giữ.

**Khi sửa code:**
1. `runtime.py`: thay `run_pipeline` (gọi `extract` có LLM) bằng hàm chỉ chạy luật, **trả cùng kiểu `PerceptionResult`**, để working slots, checkout, memory không phải sửa.
2. `run(..., perceive_only=True)` hiện cũng gọi `extract` có LLM. Nếu eval perception/Entity Accuracy dùng đường này, phải chọn rõ đo bản luật hay bản LLM, tránh số đo bị đổi mà không biết.
3. Fact mềm (rào cản, người quyết định, fact về khách) chuyển sang notes. **Chưa có notes thì chưa được bỏ LLM khỏi runtime**, nếu không sẽ mất các fact này.

### 6.7. Gọi tool và kiểm câu có feedback

> **v6:** cách kiểm câu khi stream xem mục 18.2; giới hạn vòng tool xem mục 18.3. Phần "LLM sửa phần chưa gửi" dưới đây không còn dùng.

| | Cũ | Mới |
|---|---|---|
| Ai quyết gọi tool | **Chỉ model.** Docstring `orchestrator_node`: host không tự gọi tool vì hành động code suy ra có thể trái ý khách | Tool đọc (`pricing`, `inventory`): **code prefetch**. Mọi tool khác: model quyết |
| Số vòng tool | ≤ 4 (`MAX_TOOL_ROUNDS`) | ≤ 2 |
| Tham số tin cậy | Host chèn SĐT/tên, kiểm đơn đúng chủ, `order_create` phải kèm câu đồng ý nguyên văn | Giữ nguyên |
| Danh sách tool | `list_tools()` của MCP gọi **mỗi vòng** | Cache 1 lần mỗi phiên |
| Kiểm bản nháp | grounding, verifier, ask guard, persona/nội bộ, handoff → lỗi → **feedback hint, LLM viết lại cả bản nháp 1 lần** → vẫn lỗi → bỏ câu chưa có nguồn | Cùng các bước kiểm và cùng feedback hint (`GROUNDING_RETRY_PROMPT`, `retry_feedback`, `ask_retry_feedback`, `REQUIRED_RETRY`, `FOLLOWUP_RETRY`, `INTERNAL_RETRY_PROMPT`); LLM sửa **phần chưa gửi** tối đa 1 lần → vẫn lỗi → bỏ câu lỗi + câu an toàn |

**Prefetch và nguyên tắc "host không tự gọi tool":** prefetch chỉ đưa **dữ liệu** vào context, không tạo **hành động**. Model vẫn đọc
lời khách và tự quyết dùng hay bỏ. Lý do trong docstring (code hành động trái ý khách) chỉ đúng với tool ghi, và tool ghi không bao giờ
được prefetch. Ngoại lệ duy nhất là handoff `required` (mục 11.5).

**Stream + feedback:** câu đã gửi cho khách thì không rút lại được, nên kiểm theo câu và chỉ sửa phần chưa gửi:

```
LLM stream token ─▶ bộ đệm ─▶ cắt theo câu ─▶ kiểm từng câu
   câu 1 đạt  → gửi khách
   câu 2 đạt  → gửi khách
   câu 3 LỖI  → dừng gửi; đọc nốt bản nháp để gom MỌI lỗi còn lại
             → gọi LLM lần 2: [câu đã gửi: giữ nguyên] + [feedback hint cho từng lỗi]
               "viết tiếp phần còn lại"
             → kiểm phần mới:
                  đạt     → gửi tiếp
                  vẫn lỗi → bỏ câu lỗi + câu an toàn
                            ("dạ phần này em kiểm tra lại rồi báo mình ngay ạ")
```

| Tình huống | Số lần LLM | TTFT |
|---|---|---|
| Không lỗi | 1 | Câu đầu |
| Lỗi ở câu sau câu đầu | 2 | Không đổi (câu đầu đã gửi) |
| Lỗi ngay câu đầu | 2 | + ≈ 1 lần LLM |
| Lỗi khi model gọi tool sai định dạng | Trả lỗi validation cho model sửa ở vòng sau, trong giới hạn vòng | — |

Gom mọi lỗi vào **một** lần sửa (như hiện tại) để sửa lỗi này không sinh lỗi khác. Đo **tỷ lệ lượt phải sửa**; nếu cao thì nguyên nhân
thường ở prompt hoặc context thiếu dữ liệu (chưa prefetch), không phải ở guard.

### 6.8. Lấy thông tin và trích xuất/lưu: cũ và mới

**Lấy thông tin (retrieval)**

| | Cũ | Mới |
|---|---|---|
| Chính sách | Node `retrieval` tự tra BM25 `linked` mỗi lượt (bỏ khi khách chỉ xác nhận đơn); model gọi thêm `policy_search` (hybrid) khi cần | Giữ nguyên |
| Profile | Đọc lại SQL **mỗi lượt** | Chỉ đọc lại khi lượt trước W1 có ghi, hoặc danh tính đổi |
| Episodic | Đọc 1 lần cho mỗi khách, dùng lại snapshot | Giữ nguyên |
| Thời điểm | Tuần tự sau identity | **Song song** với prefetch |
| LLM | Không | Không |

Phần này cũ đã tốt; mới chỉ bớt vài truy vấn SQL/MCP.

**Trích xuất và lưu**

| | Cũ | Mới |
|---|---|---|
| Entity cứng (SĐT, tiền, ngày, SKU) | Perceive LLM (luật nháp + LLM duyệt) | Luật (mục 6.4) |
| Entity mềm (rào cản, người quyết định, fact về khách) | Perceive LLM, **trước** lời đáp | Notes đi kèm lời đáp, **sau** khi trả lời (mục 6.2, 6.5) |
| Fact đề xuất | `candidates_for_turn`: entity + kết quả tool + giá đã báo + sản phẩm đã tư vấn + khu vực giao | Giữ; chỉ đổi nguồn entity |
| Cổng ghi | L3 admission → L4 reconcile → L5 store, `STATED` ngay, mỗi lượt | Giữ |
| Chưa nhận diện | `deferred_candidates` trong checkpoint RAM | Lưu trong store (mục 5.3) |
| Đóng phiên | `close_session` không có tóm tắt (`summary_state = NONE`) | W2 template |

### 6.9. Notes → bộ nhớ (W1)

**Ví dụ đầu cuối.** Khách: *"phòng nhà chị 25 mét, AirPure X giá sao em? để chị hỏi anh nhà đã rồi tính"*

```
① Perceive bằng luật     sku = AIRPURE-X · intent ≈ hoi_gia · (25 mét: luật thấy số nhưng KHÔNG ghi)
② Prefetch               pricing.get_quote(AIRPURE-X) + inventory.check(AIRPURE-X)
③ LLM (1 lần)            context: Brief + lịch sử + kết quả prefetch
   output:
     Dạ phòng 25m² thì AirPure X là vừa ạ. Giá hôm nay 4.890.000đ, đang giảm 10% đến 30/11.
     Chị cứ trao đổi với anh nhà, em gửi thông tin để anh chị tham khảo nhé.
     <<<NOTES>>>
     {"intent":"hoi_gia",
      "facts":[{"key":"room_area_m2","value":25,"quote":"phòng nhà chị 25 mét"}],
      "blockers":[{"kind":"hoi_nguoi_nha","who":"chong","quote":"để chị hỏi anh nhà đã"}],
      "commitments":[]}
④ split_notes            reply_text → kiểm câu → stream; notes_json giữ lại
⑤ Kiểm câu               giá 4.890.000 có nguồn (kết quả prefetch) → đạt
⑥ W1 (sau stream)        notes → kiểm → đổi thành entity → candidates_for_turn → L3–L5
```

W1 chạy **sau stream**, ngoài TTFT; lỗi ghi không ảnh hưởng lời đáp (giống `remember_turn` hiện tại).

```
notes_json
  │
  ▼ (a) Kiểm từng mục  ── trượt → bỏ mục, ghi lý do vào capture_trace (nội bộ)
  │
  ▼ (b) Đổi sang dạng entity của perceive → nối vào perception.entities
  │
  ▼ (c) candidates_for_turn → L3 admission → L4 reconcile → L5 store   (code HIỆN CÓ, không sửa)
  │
  ▼ (d) Kết quả admission ─▶ memory_writes trong trace BTC
```

**(a) Kiểm từng mục bằng code**

| Kiểm | Ví dụ bị loại |
|---|---|
| `key` có trong registry (`memory/keys.py`) | `"key": "so_thich_mau"` |
| `quote` là chuỗi con của câu khách lượt này (sau chuẩn hóa) | Model viết `"phòng 25m2 rộng"`, khách không nói nguyên văn vậy |
| `value` suy được từ `quote`: số phải có trong quote; màu/size khớp từ điển | `value: 30` mà quote là "25 mét" |
| Phủ định / giả định / người khác trên quote (`memory/polarity.py`) | "nếu phòng 25 mét…", "phòng con chị 15 mét" |
| Không chứa PII token / giá trị định danh | Admission đã chặn `masked_token_in_value` |
| Entity cứng (SĐT, tiền, ngày): luật thắng | Notes ghi ngân sách 5 triệu, luật đọc 4,5 triệu → lấy 4,5 triệu |

Đa số kiểm này đã có: `_literal_value`, `_quantity_values`, `EvidenceIndex` trong `perception/extract.py` (đang duyệt kết quả perceive LLM),
`polarity.py`, admission. Notes bị kiểm **chặt như perceive hiện tại**.

**(b) Đổi sang dạng entity để tái dùng đường ghi.** Mỗi mục đạt kiểm thành một entity giống perceive đang sinh ra
(`name`, `value`, `evidence`, `source_turn_id`) rồi nối vào `perception.entities`. Từ đó `candidates_for_turn` → admission → reconcile
→ store chạy **y như hiện tại**.

| Mục notes | Đi vào |
|---|---|
| `facts` | `profile_fact` (`room_area_m2 = 25`, `STATED`) |
| `blockers` | Rào cản còn treo trong episode/open item → Brief call 2 mục `blockers` |
| `commitments` ("mai chị chuyển khoản") | Open item kèm hạn |
| `intent` | Sự kiện episode; W2 dùng suy `outcome` |
| `questions_asked` | **Không ghi bộ nhớ**; chỉ `capture_trace` để so với bộ trích tất định |

Không lấy từ notes: **giá đã báo** (`quote_history`, từ câu đã gửi có nguồn tool), **kết quả tool** (đơn, lịch hẹn, ticket),
**SĐT/danh tính** (luật + cổng identity).

**(c) Cổng ghi quyết định cuối.** Chưa nhận diện → hoãn (lưu trong store, ghi bù khi resolve). Trùng key khác giá trị trong phiên →
`supersede`. Mâu thuẫn phiên trước → `disputed`. Ghi ở `STATED` → call 2 thấy trong `must_not_ask`, chỉ hỏi dạng xác nhận.

**(d) Trace BTC chỉ thấy kết quả**, không thấy notes: fact được chấp nhận xuất hiện trong `memory_writes`
(`{key, value, op, source, customer_id}`), giống fact từ perceive hiện nay. Notes thô và mục bị loại chỉ ở `capture_trace`.

**Thời điểm có dữ liệu**

| Thứ | Có từ lúc nào | Ai dùng |
|---|---|---|
| Entity cứng (luật) | **Trước** LLM, trong lượt | Identity, giỏ, prefetch, guard tạo đơn |
| Fact mềm (notes) | **Sau** lời đáp, ghi ở W1 | Lượt sau (working memory), call sau (Brief) |

Trong lượt hiện tại code không có fact mềm, nhưng không cần: chính LLM vừa đọc lời khách và đã dùng nó để trả lời.

**So với hiện tại**

| | Hiện tại | Mới |
|---|---|---|
| Ai trích fact mềm | Perceive LLM, lần gọi riêng, trước graph | Lần gọi trả lời, sau lời đáp |
| Kiểm bằng chứng | `EvidenceIndex`, `_literal_value`… | Cùng các hàm đó |
| Đường ghi | entity → `candidates_for_turn` → L3–L5 | Giống hệt |
| Số lần LLM | +1 mỗi lượt | +0 (thêm 40–80 token output) |
| Rủi ro | — | Notes kém perceive chuyên dụng → so theo key trên bộ dev (mục 16.3) |

---

## 7. Bộ nhớ

### 7.1. Ánh xạ sang tầng của đề

| Tầng đề | Kho | Đọc khi nào |
|---|---|---|
| Working (M1) | RAM của phiên: slot, giỏ, báo giá hiện hành, đang chờ xác nhận | Mỗi lượt |
| Episodic (M1) | `turn_log`, `episode`, `quote_ledger`, `open_item` | Brief; khi khách nhắc chuyện cũ |
| Profile (M1) | `fact` | Brief; mỗi lượt qua slot |
| Semantic / KB (M2) | `policy.search` (RAG chính sách có hiệu lực) | Khi câu hỏi liên quan chính sách |
| Procedural (sơ đồ) | `skills/*.md` + `exemplar_bank` | Code chọn theo tình huống |

### 7.2. Lược đồ tối thiểu

```
turn_log(session_id, turn_no, role, text_tokenized, tool_calls, at)                 -- append-only, ghi ở W1
fact(customer_id, scope, key, value, status, source_session, source_turn, quote,
     observed_on, ttl_until, revision)
   status: active | superseded | expired | disputed
   scope : global | product:<sku>                     -- "màu trắng" chỉ thay màu của đúng sản phẩm
episode(session_id, customer_id, channel, started_on, closed_on, outcome, summary, summary_source)
   outcome: chot | hen_lai | tu_choi | chuyen_nguoi | khong_ro
   summary_source: template | llm
quote_ledger(customer_id, session_id, sku, price_vnd, promo_code, promo_expiry, quoted_on)
   -- chỉ ghi khi giá đã thực sự được nói cho khách (đã qua output guard)
open_item(customer_id, session_id, kind, text, quote, due_on, status)             -- "chờ hỏi chồng", hẹn gọi lại
identity_link(customer_id, channel, identifier, verified)
audit(customer_id, action, actor, at)
```

### 7.3. Quy tắc ghi

| Ghi | Không ghi |
|---|---|
| Fact **khách tự nói về mình**, có câu nguyên văn trong lượt | Lời agent tự khẳng định; suy đoán của model không có câu nguồn |
| Giá/KM **đã nói ra** cho khách, có ngày | Giá tool trả về mà agent không nói; giá do khách tự nêu |
| Kết quả tool đã xác thực (đơn, lịch hẹn, ticket) | CCCD, số tài khoản, y tế |
| Rào cản, người ra quyết định, cam kết đã hứa | Nhu cầu chỉ có nghĩa trong phiên |

Fact khách tự nói được ghi ngay (`active`), **không cần chờ xác nhận**: RQR tính "slot đã có giá trị hợp lệ trong bộ nhớ", nên đợi
xác nhận mới ghi sẽ làm call 2 hỏi lại. Xác nhận chỉ cần khi có xung đột (mục 7.4).

### 7.4. Đổi ý, mâu thuẫn, chống đầu độc

| Tình huống | Xử lý |
|---|---|
| Đổi ý trong phiên ("thôi anh lấy màu trắng") | Giá trị mới `supersede` giá trị cũ cùng `(scope,key)` trong một transaction; báo giá của biến thể cũ mất hiệu lực |
| Mâu thuẫn với phiên trước (ca khó của đề) | Fact cũ chuyển `disputed`; agent hỏi **câu xác nhận**; khách xác nhận → supersede |
| Khách tự nêu giá/KM ("bên kia bán 4 triệu") | Không bao giờ là nguồn cho claim giá của agent |
| SĐT dùng chung | `ambiguous` → không nạp, không ghi hồ sơ nào cho đến khi xác minh |
| Hết hạn | TTL: đặc điểm 12 tháng · giao nhận 6 tháng · nhu cầu 3 tháng · rào cản 30 ngày hoặc khi giải quyết; KM theo `promo_expiry` |

---

## 8. Đường ghi

| Bước | Khi nào | LLM? | Ghi gì | Vai trò |
|---|---|---|---|---|
| **W1** | Mỗi lượt, ngay sau stream | Không | `turn_log`; fact được chấp nhận (luật + notes có bằng chứng); `quote_ledger`; kết quả tool; `open_item` | **Bắt buộc**. Phiên bị ngắt giữa chừng vẫn không mất dữ liệu |
| **W2** | Đóng phiên (kết thúc rõ ràng hoặc idle 15–30 phút) | Không | `outcome` suy từ tool call; `summary` dựng bằng template từ dữ liệu có cấu trúc | **Bắt buộc**. Ví dụ: "Cuộc 1 (12/03): tư vấn AirPure X, báo 4.890.000đ, khách hẹn hỏi chồng" |
| **W3** | Sau W2, bất đồng bộ | Model rẻ | Sentiment, loại phản đối, cách xử lý, bài học (Reflection M2); tóm tắt văn xuôi | Tùy chọn. Qua cùng cổng chấp nhận theo bằng chứng |
| **W4** | Sau N phiên mới của một khách | Model rẻ | Nén episode cũ cho Brief gọn | Tùy chọn |

So với sơ đồ gốc:
- Thứ đề chấm (slot, giá đã báo, việc treo, kết quả) **không phụ thuộc LLM nền**, nên không có race condition khi khách gọi lại sớm.
- Tóm tắt episode dạng template là đủ cho mẫu của đề và tái lập được; LLM chỉ làm giàu thêm.
- Job W3/W4 kiểm `source_version` và tombstone xóa dữ liệu ngay trước khi ghi; dữ liệu đã đổi thì hủy job, không ghi đè.
- W3 là **job nền**, không gọi là "agent" trong tài liệu nộp (C.3 phạt "chuỗi prompt đặt tên cho oai").

**Khi chạy eval:** runner gọi `close_session` giữa call 1 và call 2 và chờ W2 xong (W3 tắt hoặc chạy đồng bộ có seed),
để số liệu tái lập được bằng code.

---

## 9. Đường đọc và Call Brief

### 9.1. Thứ tự đọc

1. SQL: `identity_link` → `fact` active → `open_item` mở → `quote_ledger` → `episode` gần nhất.
2. `policy.search` khi câu hỏi liên quan chính sách; lọc hiệu lực/phiên bản trước khi xếp hạng.
3. Vector (nếu có) chỉ khi khách nhắc điều 1–2 không trả lời được; kết quả luôn kèm `source_session`.

### 9.2. Call Brief (đề: ≤ 5 s ở M1, ≤ 3 s ở M2)

Dựng **bằng code**:

```
who          : tên, số lần đã liên hệ, kênh trước
advised      : sản phẩm đã tư vấn + giá/KM đã báo (có ngày) + trạng thái hôm nay (còn KM? còn hàng?)
blockers     : việc còn treo
next_action  : gợi ý hành động tiếp
must_not_ask : slot đã có giá trị hợp lệ → chỉ được hỏi xác nhận
stale        : KM hết hạn / hết hàng / fact sắp hết TTL
```

`must_not_ask` và `stale` không bao giờ bị cắt khi vượt ngân sách token.
Không đọc vẹt toàn bộ Brief vào câu chào (đề cảnh báo "cày điểm" CCR); skill mở đầu chỉ chọn 1–2 ý liên quan nhất.

---

## 10. Trích xuất có cấu trúc và audio

| Loại thông tin (theo C.1) | Cách lấy | Ở đâu |
|---|---|---|
| SĐT, tiền, ngày hẹn, size, màu, thanh toán, SKU | Luật + từ điển + ITN | Bước 1 mỗi lượt (tất định) |
| Intent, người ra quyết định, rào cản, cam kết | Notes đi kèm lời đáp (mục 6.2), có bằng chứng | Mỗi lượt, không thêm lần gọi |
| Giá đã báo | Output guard ghi `quote_ledger` khi câu có giá được phát ra | Mỗi lượt |
| Kết quả cuộc gọi | Suy từ tool call | W2 |
| Loại phản đối + cách xử lý, sentiment (M2) | Model rẻ | W3 |

### 10.1. Audio offline (file ghi âm upload)

Audio offline khác luồng text ở một điểm: **không ai đang chờ trả lời**. File được xử lý sau khi cuộc gọi đã xong, nên lý do
bỏ LLM ở perceive (tiết kiệm 2 s/lượt) không áp dụng. Ở đây **giữ LLM để trích nghĩa**, vì độ chính xác quan trọng hơn tốc độ.

**Repo hiện tại** (`audio/pipeline.py`):

```
file ghi âm
 → Whisper (local)                    ASR
 → sửa tên sản phẩm (từ điển)         luật
 → diarization + căn từ ↔ người nói   tách lượt A/C
 → ITN số/tiền/ngày, che SĐT          luật
 → LLM trích entity theo lô 12 lượt   1 LLM / 12 lượt  (extract_recording_batch)
 → trả kết quả qua /perception/audio và scripts/run_asr_eval.py
```

Đã ổn: phần luật tất định nên Entity Accuracy ổn định; LLM theo lô nên rẻ.
Còn thiếu: kết quả audio **chỉ trả về để xem và để chấm**, chưa thấy đi vào bộ nhớ khách (mới tìm caller, chưa kiểm hết).

**Thiết kế: 3 nhánh**

```
file ghi âm → ASR local → diarization A/C → ITN số/ngày → PII token → danh sách lượt
   ├─▶ (1) benchmark: WER/CER + Entity Accuracy bằng chính bộ luật entity của luồng text
   ├─▶ (2) nạp lịch sử: luật + LLM theo lô → cổng ghi → episode / fact / quote_ledger
   └─▶ (3) replay: lượt khách → cùng runtime (spoken=true) → ghi nhớ như phiên chat
```

| Nhánh | Mục đích | Luật hay LLM | Ghi bộ nhớ? |
|---|---|---|---|
| **1. Benchmark** | WER/CER + Entity Accuracy (SĐT, tiền) | **Chỉ luật**, cùng bộ với luồng text, để số đo tất định và không đổi theo model | Không |
| **2. Nạp cuộc gọi lịch sử** | Biến ghi âm người–người cũ thành episode/fact | Luật cho entity cứng + **LLM theo lô** (giữ như hiện tại) cho rào cản, người quyết định, kết quả, phản đối | **Có**, qua cùng cổng ghi (mục 6.5) |
| **3. Replay** | Test agent trên input có lỗi ASR | Như luồng text: luật trước, LLM trả lời + notes | Có, như phiên thường |

Recording lịch sử không đi qua loop trả lời.

**Cổng ghi riêng cho audio**, thêm vào 5 điều kiện ở mục 6.5:
1. **Chỉ lời khách (role C) thành fact về khách.** Lời nhân viên chỉ dùng cho `quote_ledger` (nhân viên nói "giá 4.890.000") hoặc lời hứa. Diarization không chắc ai nói thì không ghi.
2. **Số ASR không chắc thì không ghi** (SĐT thiếu số, tiền đọc lẫn "bốn tám chín"). Chỉ đánh dấu `uncertainties` (đã có), không vào Profile.
3. **Fact từ ghi âm có `source = recording`.** Mâu thuẫn với điều khách tự nói trong chat/call mới thì lời mới thắng.

### 10.2. Voice realtime (M2, điểm thưởng)

Khách đang chờ, nên đi đúng luồng text: câu ASR cuối → chuẩn hóa nhánh audio → perceive bằng luật → prefetch → LLM stream → TTS.
Adapter phải nhận lời đáp **dạng stream**, nếu không TTFA ≈ tổng latency lượt.

Tóm lại: **audio offline giữ LLM** (không ai chờ, cần đúng nghĩa); **text và voice realtime dùng luật trước LLM** (có người chờ);
phần luật dùng chung một bộ.

---

## 11. Tool, MCP, guardrail, lỗi, PII

### 11.1. MCP (Hướng 1 của C.3)

| Server | Tool | Ai được gọi |
|---|---|---|
| `mcp-memory` (bắt buộc) | `read_brief`, `read_facts`, `search_episodes`, `commit_turn`, `close_session`, `erase_customer`, `timeline` | Model chỉ được `search_episodes`; tool ghi chỉ harness gọi |
| `mcp-commerce` | `crm.get_customer`, `catalog.search`, `inventory.check`, `pricing.get_quote`, `order.create/status/update`, `schedule.callback`, `handoff.transfer` | Model; tool ghi có action guard |
| `mcp-knowledge` | `policy.search` | Model; chỉ đọc |

Lý do chọn MCP: một cuộc hội thoại cần một ngữ cảnh; tách agent tạo bài toán đồng bộ trạng thái (đúng lỗi Case 1–3) và thêm lượt LLM.

### 11.2. Guardrail

| Vị trí | Kiểm tra |
|---|---|
| Trước loop | PII → token; prompt injection trong câu khách; dedup tin nhắn |
| Trước tool ghi | `order.create`: danh tính đã xác minh · khách đồng ý bằng lời trong 3 lượt gần nhất · giá khớp báo giá **hiện hành** đúng biến thể · còn hàng |
| Sau loop | Mỗi claim giá/KM/chính sách/tồn kho phải có nguồn hợp lệ (bên dưới); ask-guard; không giả làm người thật khi bị hỏi |
| Fallback | Không có bằng chứng → "dạ em chưa có thông tin này, em kiểm tra và báo lại mình" + ghi Gap log |

Nguồn hợp lệ cho một claim giá:
- **Giá hiện hành**: kết quả `pricing.get_quote` trong phiên hiện tại.
- **Giá lịch sử**: dòng `quote_ledger`, và câu phải đặt nó trong quá khứ có ngày ("hôm 12/03 em có báo…").
  Thiếu ngoại lệ này thì guard sẽ chặn đúng câu mở đầu mà đề lấy làm ví dụ.
- Giá lịch sử không bao giờ được nói như giá hôm nay; muốn chốt phải báo giá lại.

### 11.3. Xử lý lỗi

| Lỗi | Nói gì với khách |
|---|---|
| Tool timeout | Thử lại 1 lần trong ngân sách; vẫn lỗi → "hệ thống đang chậm, em ghi nhận và gọi lại mình" + đề nghị `schedule.callback` |
| ASR rác / số không chắc | Hỏi xác nhận lại đúng con số đó (SĐT, tiền); không đoán |
| LLM sai định dạng | Lời đáp vẫn dùng nếu qua guard; notes hỏng thì bỏ; tool call hỏng thì thử lại 1 lần rồi câu an toàn |
| Quá 7 s | Câu fallback; vẫn chạy W1 |
| Khách đòi gặp người / khiếu nại nặng / ngoài quyền | `handoff.transfer` kèm brief: ai, đã tư vấn gì, đang vướng gì, đã hứa gì |

### 11.4. PII và quyền được quên

- Model và log chỉ thấy token; giá trị thật ở vault của phiên.
- `erase_customer`: xóa `fact`, `turn_log`, `episode`, `quote_ledger`, `open_item`, `identity_link`, vector, job đang chờ, vault → ghi `audit`.
- Job W3/W4 kiểm tombstone ngay trước khi ghi.

### 11.5. Handoff

**Quyết định có chuyển hay không** luôn do **code** (`agent/handoff_rules.py`), đọc lời khách theo playbook:

| Verdict | Khi nào | Ai gọi `handoff.transfer` |
|---|---|---|
| `required` | PB-06 (y tế, an toàn trẻ em, thuốc), PB-07 (khách đòi gặp người) | **Cũ:** model; nếu model không gọi → feedback `REQUIRED_RETRY` + LLM viết lại, có thể vẫn không gọi. **Mới:** **code gọi** |
| `allowed` | Khiếu nại, đơn số lượng lớn, xóa dữ liệu, thông tin nội bộ, hỏi lại điều cuộc trước còn treo… | Model quyết (như cũ) |
| `forbidden` | Không có lý do, hoặc tool/chính sách trả lời được (PB-05: lần đầu nói "chưa có thông tin", ghi nhận, hẹn báo lại) | Bị chặn (như cũ) |

**Luồng `required` (mới):** code gọi tool, nhưng **LLM vẫn viết câu báo khách** từ kết quả tool, như khi model tự gọi:

```
Handoff verdict = required
  │
  ▼
Code gọi handoff.transfer(reason, brief)
  brief dựng từ dữ liệu có cấu trúc: ai · đã tư vấn gì · giá đã báo (quote_history)
                                     · việc còn treo · câu hỏi đang mở · tóm tắt template
  host chèn SĐT/tên đã xác minh (như hiện tại)
  │
  ▼
Chèn vào messages: [tool_call handoff.transfer] + [tool_result: ok, ticket_id]
  ← model thấy như chính nó đã gọi
  │
  ▼
LLM viết lời đáp từ tool result → kiểm câu (feedback 1 lần) → stream
  "Dạ câu hỏi về an toàn cho bé em xin phép chuyển cho nhân viên chuyên môn,
   bên em sẽ liên hệ lại chị trong hôm nay ạ."
```

| Tình huống | Xử lý |
|---|---|
| Tool trả ok | LLM báo đã chuyển; guard chỉ cho nói "đã chuyển" khi tool result ok (`guardrails/output.py`) |
| Tool lỗi | LLM thấy kết quả lỗi → xin lỗi, đề nghị `schedule.callback`; không được nói "đã chuyển" |
| LLM lỗi/rỗng | Câu template theo tool result: "Dạ em đã chuyển yêu cầu của anh/chị cho nhân viên phụ trách, nhân viên sẽ liên hệ lại mình sớm ạ." (chỉ khi ok) |
| PB-06 | Kiểm câu chặn LLM tự trả lời câu hỏi y tế trong lời báo chuyển |
| Đã chuyển trong phiên | Không gọi lại (`handoff_sent`); chặn ticket trùng (như hiện tại) |
| Brief thiếu trường bắt buộc | Tool từ chối (như hiện tại); brief do code dựng nên luôn đủ trường |

**Vì sao code gọi được ở đây** dù nguyên tắc chung là tool ghi do model quyết: quyết định chuyển **đã do code đưa ra** theo playbook,
và chuyển người không mất tiền, không làm sai đơn. Lợi: luôn chuyển đúng ca bắt buộc; vẫn chỉ **1 lần LLM** (bớt lần viết lại);
brief đúng số liệu vì giá lấy từ sổ giá, không do model chép lại.

---

## 12. Ca khó của đề → cơ chế

| Ca khó (C.4) | Cơ chế |
|---|---|
| Khách đổi ý giữa chừng | Supersede theo `(scope,key)`; báo giá cũ mất hiệu lực (7.4) |
| Thông tin mâu thuẫn với phiên trước | `disputed` + câu hỏi xác nhận (7.4) |
| Đòi áp KM đã hết hạn | Brief `stale`; `pricing.get_quote` chỉ trả KM còn hiệu lực; guard chặn KM cũ như giá hiện hành |
| Hỏi thông tin không có trong tài liệu | Không có nguồn → fallback "chưa có thông tin", không gọi tool vô ích, ghi Gap log |

---

## 13. Đánh giá và cải tiến

### 13.1. Hai loại trace

| | Trace BTC | Trace chẩn đoán nội bộ |
|---|---|---|
| Schema/code | `dataset/btc/schemas/trace_log.schema.json`, do `run_eval.py` xuất | `memory/capture_trace.py` |
| Bật khi nào | Luôn có khi chạy eval | Tắt mặc định; bật bằng `SUDO_CAPTURE_TRACE` |
| Ai đọc | `reference_eval.py` của BTC (có thể chấm tay đối chiếu) | Nhóm, để debug |
| Có notes/entity? | **Không** | Có: perceive, notes thô, mục notes bị loại + lý do, fact đề xuất, kết quả admission, `notes_status` |

**Trace BTC: mỗi trường lấy từ đâu** (1 dòng/lượt):

| Trường | Lấy từ | Dùng cho |
|---|---|---|
| `customer_text`, `customer_input_mode` | Input lượt (`clean` / `asr_transcript` / `chat_teencode`) | — |
| `agent_text` | `reply_text` sau `split_notes` và kiểm câu = **đúng câu khách nhận** (6.2.2) | — |
| `questions[{slot, type, text}]` | **Bộ trích tất định trên `agent_text`** (cùng bộ với `agent/ask_guard.py`); không lấy từ notes | RQR |
| `claims[{field, value, text}]` | Bộ trích tất định trên `agent_text` | HR |
| `facts_used` | Slot phiên trước xuất hiện trong lời đáp hoặc tham số tool | CCR |
| `tool_calls[{name, args, result}]` | Mọi tool đã chạy, **gồm prefetch và handoff do code gọi** | TSR |
| `memory_writes[{key, value, op, source, customer_id}]` | **Kết quả sau admission** (set / supersede / delete), PII đã che. Bắt buộc với kịch bản có `memory_expectation` | Kiểm bộ nhớ |
| `latency{ttft_ms, total_ms, ttfa_ms}` | TTFT = lúc câu đầu qua guard được gửi | Latency |
| `call_brief_latency_ms` | Turn 1 của call_2/call_3 | Brief ≤ 5 s |
| WER/CER/Entity | Không nằm trong trace lượt; nhánh benchmark audio (mục 10.1) | — |

Báo cáo phải mô tả cách trích `questions`/`claims` (yêu cầu của schema): bộ trích tất định trên `agent_text`, dùng chung với ask guard.
Có thể kèm tỷ lệ khớp giữa bộ trích và `questions_asked` model tự khai (từ `capture_trace`) để cho thấy bộ trích đã được kiểm.

**Lưu ý prefetch:** prefetch do code gọi nhưng vẫn là tool call thật, nên phải có trong `tool_calls`. Nếu kịch bản TSR assert "agent đã
gọi `pricing.get_quote`" thì prefetch thỏa điều đó. Cần nói rõ trong báo cáo là tool đó do harness gọi.

### 13.2. Baseline

Cờ `memory=off` trên cùng runtime: không đọc Brief/fact/episode, không ghi W1–W4; model, tham số, tool, prompt giữ nguyên.

### 13.3. Tái lập

Đường cốt lõi (luật, W1, W2, Brief, guard) tất định. Phần ngẫu nhiên chỉ còn ở lời của model: cố định model, nhiệt độ, seed;
W3 tắt hoặc chạy đồng bộ khi eval.

### 13.4. Cải tiến không fine-tune (C.5)

| Cơ chế | Thiết kế | Duyệt người |
|---|---|---|
| Knowledge Gap Loop (M1) | Fallback → `gap_log` → người bổ sung tài liệu → tự thêm ca test | Trước khi publish |
| Exemplar Bank (M1) = Procedural memory | Cuộc gọi chốt đơn **không có claim sai** → ví dụ mẫu theo persona/tình huống | Trước khi dùng làm few-shot |
| Reflection (M2) | W3 viết bài học có cấu trúc, qua cổng bằng chứng | Có |

Đo hai vòng trên cùng bộ test giữ nguyên; giữ phiên bản tài liệu/exemplar để quay lui khi chỉ số tụt.

---

## 14. Giữ gì / thay gì so với repo hiện tại

> Đã đối chiếu với code. Kết luận: **về memory, repo đã gần đạt thiết kế này**; khác biệt thật nằm ở **latency/TTFT**.

### 14.1. Đã có trong repo (không cần làm lại)

| Thiết kế | Code hiện tại |
|---|---|
| W1 ghi bền mỗi lượt | `_remember` chạy **mỗi lượt** sau output guard (`agent/runtime.py:347` → `agent/memory.py: remember_turn`) |
| Fact khách tự nói ghi ngay, không đợi xác nhận | Admission ghi ở `STATED` (`memory/admission.py:113-119`); `must_not_ask` lấy mọi fact không `disputed` (`memory/recall.py:64`) |
| Sổ giá đã báo | `quote_history` |
| Guard nhận giá lịch sử làm nguồn | Verifier chấp nhận "bộ nhớ cuộc trước" (`agent/verifier.py`) |
| SĐT dùng chung, khách tự giới thiệu tên | `ambiguous` + `identity/self_identification.py` |
| Nhận diện muộn | Fact hoãn trong `deferred_candidates`, ghi bù khi đã resolve |
| Brief bằng code, `must_not_ask`/`stale` không cắt | `agent/brief.py` |
| Supersede, `disputed`, TTL, chống phủ định | `memory/profile.py`, `memory/keys.py`, `memory/polarity.py` |
| Baseline cùng runtime | `AgentRuntime(memory=None)` |

`docs/ARCHITECTURE.md` mục 4.2/4.5 ghi "fact chỉ vào Profile khi đã xác nhận" là **lỗi thời so với code**, cần sửa doc.

### 14.2. Khác biệt thật

| # | Hiện tại | Thiết kế | Bên tối ưu hơn |
|---|---|---|---|
| A | **Perceive gọi LLM riêng mỗi lượt**, trước graph (`perception/extract.py:586`) | Luật + notes (mục 6.4–6.6) | Thiết kế: bớt ≈ 1 LLM/lượt |
| B | Orchestrator **không stream** (`agent/nodes/orchestrator.py:244`) | Stream câu đã qua guard | Thiết kế: TTFT hiện ≈ tổng lượt; đây có lẽ là điểm nghẽn lớn nhất |
| C | `MAX_TOOL_ROUNDS = 4` (`guardrails/action.py:12`); kiểm bản nháp lỗi → feedback, **LLM viết lại cả bản nháp 1 lần** | ≤ 2 vòng tool; giữ feedback 1 lần nhưng chỉ sửa **phần chưa gửi** (mục 6.7) | Thiết kế: ca xấu nhất hiện ≈ 6 lần LLM, vượt timeout 8 s |
| D | Chưa thấy prefetch bằng code trong orchestrator (chưa kiểm hết `retrieval.py`) | Prefetch tool đọc | Thiết kế |
| E | `close_session` không truyền `summary_text` (runtime, eval runner, coordinator) → `summary_state = NONE` | W2 template | Thiết kế, lợi nhỏ: Brief đã dựng từ dữ liệu có cấu trúc; lợi cho timeline/handoff/demo |
| F | `deferred_candidates` nằm trong checkpoint `InMemorySaver`, restart là mất; không có `turn_log` bền | W1 ghi bền mọi thứ, có `turn_log` | Thiết kế, lỗ nhỏ |
| G | ~~Orchestrator node vừa điều hướng vừa gọi LLM (nan hoa)~~ **Đã làm:** `orchestrator` là controller thuần code, bước LLM tách ra node `agent` | Controller code + agent loop (mục 4.1); vẫn dùng LangGraph | Thiết kế: dễ giải thích, latency gần như không đổi (thêm một bước routing bằng code) |
| H | Audio upload chưa đi vào bộ nhớ | Nhánh nạp lịch sử (mục 10.1) | Thiết kế |
| I | Liên kết kênh `_channel_links` là dict RAM | `identity_link` trong store (mục 5.3) | Thiết kế: Session Continuity không mất khi restart |
| J | Handoff `required`: model phải tự gọi; không gọi → LLM viết lại | Code gọi, LLM viết câu báo khách từ tool result (mục 11.5) | Thiết kế: luôn chuyển, bớt 1 lần LLM |
| K | Brief dựng lại mỗi lượt; Profile đọc lại mỗi lượt; `list_tools()` mỗi vòng | Cache theo phiên, chỉ làm mới khi có thay đổi | Thiết kế, lợi nhỏ |

**Rủi ro khi làm A:** perceive không vào prompt (`agent/request.py`) nhưng **code dùng nhiều**: working slots, `CheckoutState`,
`candidates_for_turn` lấy từ `perception.entities`. Notes đến **sau** lời đáp nên trong lượt code không có entity mềm (ví dụ sản phẩm
quan tâm hiện do LLM chọn qua `catalog_candidates`). Phải so luật vs LLM theo từng key trước (mục 16.3). Phương án ít rủi ro hơn:
giữ perceive nhưng **chạy song song** thay vì tuần tự trước graph.

### 14.3. Giữ / thay

| Thành phần hiện có | Đề xuất |
|---|---|
| Output/action/ask guard, PII vault, `CheckoutState` | Giữ |
| Call Brief, `must_not_ask` không cắt | Giữ |
| Admission + supersede + ledger (L1–L5) | Giữ; khi trình bày gộp còn *Capture → Admit → Reconcile* |
| Hybrid RAG chính sách, lọc hiệu lực | Giữ |
| Audio pipeline + LLM theo lô | Giữ; thêm nhánh nạp lịch sử và `replay` |
| Simulator, runner, trace BTC | Giữ |
| Perceive LLM ở runtime | **Thay** bằng luật + notes, sau khi so theo key |
| Orchestrator không stream, 4 vòng, viết lại cả bản nháp | **Thay**: stream, ≤ 2–3 vòng, feedback 1 lần cho phần chưa gửi, rồi câu an toàn |
| Feedback hint hiện có (`GROUNDING_RETRY_PROMPT`, `retry_feedback`…) | Giữ |
| `handoff_rules.py` (verdict bằng code) | Giữ; `required` → code gọi tool |
| `self_identification`, `select_customer` | Giữ |
| `_channel_links` RAM, `deferred_candidates` trong checkpoint | **Thay**: lưu trong store |
| Mem0 | **Đã gỡ** (2026-11-21): không cải thiện CCR/TSR, chậm hơn ~0.5 s p50; xem `docs/MEMORY.md` |
| LangGraph | Giữ; đã tách node điều hướng (`orchestrator`, controller) khỏi node LLM (`agent`) |

---

## 15. Đối chiếu thang điểm Vòng 1

| Tiêu chí (hệ số) | Thiết kế đáp ứng |
|---|---|
| Dữ liệu & tiếng Việt (12%) | Luật entity dùng chung chat/audio; ITN; notes có bằng chứng; PII token |
| Kiến trúc & Harness (22%) | Loop có giới hạn; Session Continuity (nhận diện + Brief + must_not_ask); 4 tầng; đổi ý; guard + fallback |
| MCP / A2A (15%) | 3 server, phân quyền tool ghi, lý do chọn MCP |
| Đánh giá (15%) | Trace đủ 5 chỉ số; baseline cùng runtime; tái lập |
| Cải tiến (13%) | Gap Loop + Exemplar Bank có duyệt; 2 vòng; quay lui |
| Trải nghiệm & demo (13%) | Brief + timeline từ `episode`/`turn_log`; kịch bản 3 cuộc gọi |
| Mở rộng & chi phí (5%) | ≈ 1 lần LLM/lượt điển hình + tùy chọn 1 lần model rẻ/phiên; SQL scale theo khách |
| Trình bày (5%) | Mục 2 và 8 giải thích rõ chỗ khác sơ đồ gốc và vì sao |

Chi phí mỗi cuộc gọi 3 phút ước tính bằng công thức (điền giá model thực tế khi báo cáo):
`số lượt × số lần LLM trung bình/lượt × (token vào × giá vào + token ra × giá ra) + (W3 nếu bật)`.

---

## 16. Rủi ro và quyết định còn mở

1. **Notes làm chậm hoặc làm loạn lời đáp:** cần thử với model đang dùng. `split_notes` + test hồi quy chặn notes lọt ra khách/trace (6.2.2). Nếu model hay trộn notes vào lời thì đổi sang tool call `record_notes` cùng message, hoặc bỏ notes và chạy perceive LLM song song/sau lượt (6.5).
2. **Prefetch đoán sai** thì tốn tool call vô ích nhưng không sai kết quả; cần đo tỷ lệ lượt chỉ 1 lần LLM.
3. **Luật entity vs LLM:** so theo từng key trên bộ dev trước khi bỏ perceive; key nào luật kém thì giữ LLM cho key đó qua notes.
4. **Idle timeout đóng phiên** cho chat: chọn theo hành vi thực; eval thì đóng phiên tường minh.
5. **Vector:** có thể bỏ hẳn ở M1; chỉ thêm khi có ca recall mờ mà tra theo key không đủ.
6. **Số đo:** mọi latency ở đây là ước lượng; đo lại trước khi đưa vào báo cáo.
7. **Eval perception:** `run(..., perceive_only=True)` đang dùng `extract` có LLM; khi đổi runtime sang luật phải quyết eval đo bản nào.
8. **Bỏ perceive trước khi có notes** sẽ mất fact mềm (rào cản, người quyết định) → không làm theo thứ tự đó.
9. **Stream + sửa phần chưa gửi:** lời đáp sau khi sửa phải nối mạch với câu đã gửi; cần thử với model đang dùng. Nếu nối không tự nhiên,
   phương án dự phòng là đệm 1–2 câu đầu rồi mới gửi (TTFT tăng nhẹ, dễ sửa hơn).
10. **Handoff do code gọi** đi ngược docstring hiện tại của orchestrator ("host không tự gọi tool"); cần ghi rõ ngoại lệ này trong tài liệu nộp.

## 17. Lộ trình

Sắp theo lợi nhiều, rủi ro ít trước (v6).

**Cổng chặn cho mọi bước:** chạy `run_eval.py` ở cả `full` và `baseline_no_memory` trên BTC public sample và bộ private, 3 seed.
Chỉ merge khi RQR, CCR, TSR, HR **không tụt** so với bước trước và chỉ số mục tiêu của bước đó cải thiện. Lưu số liệu
của từng bước để làm bảng trước/sau cho báo cáo.

| # | Việc | Mục | Đạt khi |
|---|---|---|---|
| 0 | **Đo vòng 0:** 4 chỉ số + latency p50/p95 theo từng bước (perceive, từng lần LLM, tool, Brief). Không đổi code | 13 | Có bảng số làm baseline cho refactor, đồng thời là "vòng 0" cho phần Cải tiến (C.5) |
| 1 | Prompt caching: đo `cached_tokens`, giữ prefix ổn định | 18.4 | Tỷ lệ token cache ≥ 50% ở lượt ≥ 2; TTFT giảm |
| 2 | Stream + guard theo câu, bản đơn giản | 18.2 | TTFT p95 (câu đầu tới khách) ≤ 3 s |
| 3 | Ngân sách thời gian cho vòng tool, trần 3 vòng | 18.3 | Total p95 ≤ 8 s; TSR không tụt |
| 4 | Perceive LLM → luật trước + **extractor song song** | 18.1, 6.4 | Total giảm ≈ 1 lần LLM; CCR/RQR không tụt |
| 5 | Prefetch tool đọc theo stage | 6.4, 18.5 | Tỷ lệ lượt chỉ 1 lần LLM tăng |
| 6 | Sales stage: shadow → active | 18.5 | Độ chính xác stage ≥ 90% trên mẫu gán tay; TSR/RQR không tụt |
| 7 | CRM overlay + `crm.register_customer`; lưu `identity_link` + fact hoãn trong store; handoff `required` do code gọi | 5.3, 5.4, 11.5 | Kịch bản khách mới (SĐT ngoài CRM) gọi 2 lần đạt; test restart; TSR ca `chuyen_may` |
| 8 | W2 template khi `close_session` | 8 | Timeline/demo có tóm tắt |
| 9 | **Gap Loop + Exemplar Bank (theo stage), đo vòng 1** | 13.4 | Vòng 1 tốt hơn vòng 0 trên cùng bộ test |
| 10 | Viết lại tài liệu kiến trúc nộp BTC ngắn gọn; sửa `docs/ARCHITECTURE.md` 4.2/4.5 | — | — |

Hạ ưu tiên (ghi ở phần "mở rộng"): W3/W4, vector, audio replay và nạp lịch sử (10.1).

---

## 18. Chi tiết logic v6

### 18.1. Extractor chạy song song (thay notes nhúng sau lời đáp)

**Vì sao bỏ notes.**
- Notes gộp trích xuất bộ nhớ vào prompt trả lời. Sửa prompt để bán hàng tốt hơn có thể làm hỏng trích xuất mà không ai biết.
- Model nhỏ hay lệch định dạng, nên phải dựng cả một hệ phụ để đỡ (cắt delimiter, regex biến thể, chặn JSON lọt ra khách).
- Notes được sinh sau khi model đã viết lời đáp, nên dễ bị lời của chính nó dẫn dắt.

Extractor riêng chạy song song giữ được cả hai lợi ích của notes: **không nằm trên đường găng TTFT**, và **fact mềm vẫn do LLM hiểu nghĩa**.

**Luồng một lượt**

```
câu khách (đã token hóa PII)
   ├─▶ [đường găng]  luật → identity → Brief → stage → prefetch ‖ policy → LLM trả lời (stream) → guard → khách
   └─▶ [song song]   extractor LLM (alias rẻ, temperature 0, JSON schema)
                              │
                              ▼
          W1 (sau stream): đợi extractor ≤ T_wait → kiểm từng mục (6.9a) → entity (6.9b) → L3–L5
```

**Đầu vào extractor:** câu khách lượt này, **1–2 câu agent gần nhất** (để hiểu câu trả lời ngắn: "dạ 25 mét" trả lời câu hỏi
nào), danh sách key hợp lệ từ `memory/keys.py`, `call_date`. Không cần Brief hay kết quả tool.

**Đầu ra** (structured output, không cần stream):

```json
{
  "intent": "hoi_gia | tu_van | chot_don | doi_tra | hen_goi_lai | khieu_nai | khac",
  "facts":       [{"key": "room_area_m2", "value": 25, "quote": "phòng nhà chị 25 mét"}],
  "blockers":    [{"kind": "hoi_nguoi_nha", "who": "chong", "quote": "để chị hỏi anh nhà đã"}],
  "decision_maker": {"who": "chong", "quote": "..."},
  "commitments": [{"text": "mai chị chuyển khoản", "due": "2026-11-20", "quote": "..."}],
  "objection":   {"kind": "gia | doi_thu | nguoi_nha | chat_luong | khac", "quote": "..."}
}
```

`objection` và `sentiment` thuộc M2 và cũng là dữ liệu cho Exemplar Bank theo stage (18.5).

**Quy tắc**

| Việc | Quy tắc |
|---|---|
| Bắt đầu | Ngay sau input guard, cùng lúc với identity. Không đợi gì |
| Model | Alias `summary` (rẻ), timeout riêng `T_extract` = 4 s, temperature 0 |
| Kiểm | Giống hệt 6.9(a): key hợp lệ · `quote` là chuỗi con câu khách · `value` suy được từ `quote` · `polarity.py` · không PII · **entity cứng (tiền, SĐT, ngày) luật thắng** |
| Đồng bộ với W1 | W1 chạy sau stream, đợi extractor tối đa `T_wait` = 1.5 s. Quá hạn thì W1 ghi phần tất định (giá đã báo, kết quả tool) trước, đánh dấu `extraction_pending`, ghi bù khi extractor xong |
| Lượt kế đến khi extractor lượt trước chưa xong | Hàng đợi theo `session_id`, ghi theo đúng thứ tự `turn_no`. Lượt kế **không đợi**, vì lượt kế đã có lịch sử hội thoại; fact chỉ cần trước Brief của call sau |
| Đóng phiên | `close_session` **đợi mọi extraction pending** rồi mới chạy W2. Eval vì vậy vẫn tái lập được |
| Lỗi / JSON hỏng | Bỏ kết quả lượt đó, ghi `extraction_status` vào `capture_trace`. Lời đáp không bị ảnh hưởng |
| Baseline `memory=off` | Không chạy extractor (không ghi gì), nên baseline không tốn thêm chi phí |

**Trong lượt dùng gì?** Lượt hiện tại chỉ có entity cứng từ luật. Fact mềm có từ **lượt sau** (qua working memory) và từ
**call sau** (qua Brief). Không cần hơn thế, vì chính LLM trả lời đã đọc câu khách.

**Rủi ro phải xử lý khi code:** các chỗ đang đọc `perception.entities` **ngay trong lượt** gồm working slots, `CheckoutState`
(`_focus_product` dùng `catalog_candidates` do perceive LLM chọn) và `candidates_for_turn`. Trước khi bỏ perceive LLM:
1. Liệt kê từng entity mà code đọc trong lượt và ghi rõ nguồn mới của nó (luật, hay extractor từ lượt sau).
2. Thay sản phẩm đang bàn bằng search catalog bằng luật + sản phẩm trong giỏ/báo giá gần nhất.
3. So theo key trên bộ dev: perceive LLM hiện tại vs luật + extractor. Key nào tụt thì xử lý trước khi chuyển.

**So với notes**

| | Notes (v5) | Extractor song song (v6) |
|---|---|---|
| TTFT | Không đổi | Không đổi |
| Total | +40–80 token output | Không đổi (chạy song song) |
| Prompt trả lời | Phải dạy thêm định dạng notes | Không đổi |
| Hệ phụ chống lỗi định dạng | `split_notes`, regex biến thể, test hồi quy | Không cần (structured output) |
| Chất lượng trích xuất | Chưa biết, phải so lại | Giữ code `extract.py` hiện có |
| Chi phí | +0 lần gọi | +1 lần gọi model rẻ mỗi lượt |

### 18.2. Stream + guard theo câu (bản đơn giản)

TTFT theo BTC là "token đầu tiên được sinh" (`evals/huong-dan-do-latency.md`), và **không stream thì TTFT = Total**.
Thiết kế báo **hai số**: `ttft_gen_ms` (token đầu từ model, đúng định nghĩa BTC) và `ttft_ms` (câu đầu tới khách sau guard, con
số trung thực hơn). Trace ghi `latency.ttft_ms` theo **số trung thực**. Có số này thì phần phản biện mạnh hơn.

**Bộ cắt câu tiếng Việt**
- Cắt ở `.` `!` `?` `…` và xuống dòng, khi ký tự kế là khoảng trắng hoặc hết chuỗi.
- **Không cắt** trong số (`4.890.000`, `2.5`), viết tắt (`TP.HCM`, `v.v.`, `Q.1`), mã (`SKU-AP-X`), URL.
- Câu dài hơn 200 ký tự thì cắt ở dấu phẩy gần nhất, để guard không phải đợi lâu.

**Hai giai đoạn**

```
token ─▶ bộ cắt câu ─▶ câu i ─▶ guard(câu i, ngữ cảnh)
                                   │
 Giai đoạn A: chưa gửi gì          ├─ đạt  → gửi khách
   (câu 1, hoặc ≥ 60 ký tự đầu)    └─ lỗi  → hủy stream, đọc nốt bản nháp để gom MỌI lỗi
                                             → LLM viết lại toàn bộ 1 lần kèm feedback hint (như hiện tại)
                                             → bản viết lại vẫn lỗi → câu an toàn
 Giai đoạn B: đã gửi ≥ 1 câu       ├─ đạt  → gửi khách
                                   └─ lỗi  → DỪNG ở câu này: bỏ câu lỗi và phần sau,
                                             thêm 1 câu an toàn theo loại lỗi, kết thúc lượt
```

Giai đoạn B **không gọi lại LLM**. Lý do: viết tiếp cho nối mạch với phần đã gửi khó làm tự nhiên bằng tiếng Việt và khó test.
Dừng hẳn ở câu lỗi thay vì kiểm tiếp các câu sau, vì câu sau thường dựa vào câu trước ("giá đó đã gồm VAT").

**Câu an toàn theo loại lỗi**

| Guard bắt | Xử lý ở giai đoạn B |
|---|---|
| Claim giá/KM không có nguồn (verifier) | "Dạ phần giá em kiểm tra lại chính xác rồi báo mình ngay ạ." |
| Claim chính sách không có nguồn | "Dạ phần chính sách này em xác nhận lại rồi báo mình ạ." |
| Khẳng định trạng thái chưa có bằng chứng tool (`guardrails/output.py`) | "Dạ em đang xác minh lại thông tin này ạ." |
| Ask guard (hỏi lại slot đã biết) | Bỏ câu hỏi, **không** thêm câu thay thế |
| Persona / lộ chữ "hệ thống", "nội bộ", JSON | Bỏ câu, không thêm câu thay thế |

**Kiểm cả lời đáp (không theo từng câu)** chạy khi stream xong: các yêu cầu bắt buộc như `REQUIRED_RETRY`, `FOLLOWUP_RETRY`.
Thiếu thì **nối thêm 1 câu template tất định**, không gọi lại LLM.

**Vòng gọi tool:** phần chữ model viết kèm `tool_calls` ("dạ em kiểm tra ạ") **không gửi**, chỉ stream ở vòng trả lời cuối.
Có thể mở sau nếu đo thấy cần.

**Hiện thực**
- LiteLLM `acompletion(stream=True)`. Trong LangGraph, node đẩy câu đã kiểm qua `get_stream_writer()`; runtime đọc
  `graph.astream(stream_mode="custom")` và chuyển tiếp ra SSE của API.
- `agent_text` trong trace = **các câu đã gửi**, nối theo thứ tự.
- Eval runner đọc stream để ghi `ttft_gen_ms`, `ttft_ms`, `total_ms`.

**Chỉ số theo dõi:** tỷ lệ lượt viết lại ở giai đoạn A, tỷ lệ lượt bị cắt ở giai đoạn B, phân theo loại guard.
Tỷ lệ cao thì sửa **prompt hoặc prefetch**, không sửa guard.

### 18.3. Ngân sách thời gian cho vòng tool

Cắt cứng còn 2 vòng có thể làm giảm TSR ở luồng chốt đơn (`catalog.search` → `pricing.quote_order` → `order.create`).
Vì vậy giới hạn chính là **thời gian còn lại**, trần 3 vòng chỉ là lưới an toàn.

| Hằng số | Giá trị khởi đầu | Ghi chú |
|---|---|---|
| `TURN_DEADLINE` | 7.0 s | Dưới mức 8 s p95 của đề, chừa chỗ cho W1/SSE |
| `R_FINAL` | p95 đo được của lần gọi LLM trả lời cuối (khởi đầu 2.5 s) | Cập nhật từ số đo bước 0 |
| `T_READ` | 1.5 s / tool đọc | Timeout mỗi tool đọc |
| `T_WRITE` | 3.0 s / tool ghi | Timeout mỗi tool ghi |
| `MAX_TOOL_ROUNDS` | 3 | Lưới an toàn |

**Quy tắc trước mỗi vòng LLM** (`còn = TURN_DEADLINE − đã dùng`):

```
nếu round == MAX_TOOL_ROUNDS  hoặc  còn < R_FINAL + T_READ:
    gọi LLM với tool_choice="none" + note:
      "Trả lời bằng dữ liệu đang có. Phần chưa có thì nói sẽ kiểm tra và báo lại."
ngược lại:
    gọi LLM bình thường (có tool)
```

**Trước mỗi tool:**
- Tool đọc: chỉ chạy nếu `còn ≥ T_READ + R_FINAL`. Lỗi hoặc timeout thì thử lại 1 lần nếu vẫn đủ thời gian.
- Tool ghi (`order.create`, `order.update`, `schedule.callback`): chỉ **bắt đầu** nếu `còn ≥ T_WRITE + R_FINAL`.
  Không đủ thì kết thúc lượt bằng câu chờ tất định ("Dạ em đang lên đơn cho mình, mình chờ em một chút ạ"), lưu hành động vào
  `pending_action`, và chạy tiếp bằng **trusted continuation** đã có trong runtime (`run_continuation`). Tool ghi
  **không bao giờ tự thử lại**; timeout thì đối soát bằng `order.status` (như hiện tại).

**Chỉ số theo dõi:** phân bố số vòng mỗi lượt, tỷ lệ lượt bị ép trả lời (`deadline_forced_final`), tỷ lệ tool ghi phải hoãn.
Prefetch (6.4) là thứ kéo số vòng trung bình xuống; quy tắc này chỉ cắt đuôi p95.

### 18.4. Prompt caching

**Hiện trạng (đã kiểm code):** thứ tự request ở `agent/request.py` **đã gần đúng** cho cache:
`CHAT_SYSTEM_PROMPT` (tĩnh, ≈ 13.5k ký tự) → lịch sử (chỉ nối thêm) → turn note → data block (Brief, policy) → skill.
Phần động nằm cuối. Việc cần làm là **đo** và **giữ prefix ổn định**, không cần viết lại.

**Cách cache hoạt động (OpenAI, alias `fast`):** tự động với prompt từ 1024 token, khớp theo **prefix** chính xác, giữ trong
vài phút khi không dùng. Phần đầu prompt chỉ cần đổi 1 ký tự là mất cache của toàn bộ phần sau.

| Việc | Lý do |
|---|---|
| Ghi `usage.prompt_tokens_details.cached_tokens` của mọi lần gọi vào trace nội bộ; báo tỷ lệ token cache | Không đo thì không biết có cache hay không |
| `CHAT_SYSTEM_PROMPT` **không chứa dữ liệu động** (ngày, tên khách, kênh). Dữ liệu động đưa vào data block | Một ký tự đổi ở đầu là mất toàn bộ cache |
| Danh sách tool cố định thứ tự (sort theo tên) và cache theo phiên (14.2-K) | Schema tool nằm trong prefix |
| `build_context` bỏ block cũ **theo từng cụm** (ví dụ vượt ngân sách thì bỏ một lần đủ 4 block), không bỏ từng block mỗi lượt | Bỏ block đầu lịch sử mỗi lượt làm prefix lịch sử đổi liên tục |
| `withhold_stale_prices` sửa nội dung tin nhắn cũ: chấp nhận mất cache ở lượt đó (hiếm) | Đúng đắn quan trọng hơn cache |
| Truyền `prompt_cache_key` = `session_id` (nếu LiteLLM hỗ trợ cho deployment đang dùng) | Tăng khả năng định tuyến về cùng máy có cache |
| Extractor (18.1) có system prompt tĩnh riêng, đặt đầu | Cache riêng cho extractor |

Fallback (DeepSeek, Gemini) có cơ chế cache riêng của nhà cung cấp, không cần làm gì thêm.
Lợi ích (TTFT giảm bao nhiêu, chi phí giảm bao nhiêu) **phải đo ở bước 1 của lộ trình**, không đưa con số ước lượng vào báo cáo.

### 18.5. Sales stage trong working memory

Dựa trên Business Stage Map đã làm trước đó (`docs/archive/stage_map.md`: S1–S6, H1, flag) và playbook BTC
(`dataset/btc/policy/playbook-telesale.md`: PB-01 → PB-11).

#### 18.5.1. Stage, turn kind và flag là ba thứ khác nhau

| Khái niệm | Trả lời câu hỏi | Phạm vi | Ví dụ | Code |
|---|---|---|---|---|
| **Stage** | Cuộc trao đổi đang ở bước nào của quy trình bán | Bền qua các lượt, lưu cả qua phiên (journey) | S4 Quyết định | Mới |
| **Turn kind** | Câu khách lượt này là loại gì | Một lượt | `deferral`, `objection`, `decision` | `agent/turn_kind.py` (đã có) |
| **Flag** | Điều kiện đặc biệt cần chú ý; nhiều flag có thể cùng bật | Đến khi được giải quyết | `hoi_nguoi_nha`, `phan_doi_gia`, `het_kien_nhan` | Mới (gom từ tín hiệu đã có) |

Turn kind là **tín hiệu đầu vào** để cập nhật stage. Stage là **trạng thái** được giữ lại.

#### 18.5.2. Các stage

| Stage | Mục tiêu | Thoát khi |
|---|---|---|
| **S1 Tiếp nhận** | Biết khách là ai, đang tiếp nối việc gì | Rõ mục đích: mua → S2/S3 hoặc stage dang dở; hậu mãi → H1 |
| **S2 Nhu cầu** | Có đủ slot để tư vấn | Đủ slot tối thiểu của ngành hàng, hoặc khách hỏi thẳng một SKU |
| **S3 Tư vấn** | Khách hiểu lựa chọn, có giá/KM/tồn kho từ tool | Khách ra tín hiệu quyết định (mua, hoãn, từ chối) |
| **S4 Quyết định** | Phân loại: mua, hẹn cụ thể, hẹn chưa rõ, cân nhắc, từ chối | Mua → S5; còn lại → S6 (hoặc quay S3 nếu hỏi thêm) |
| **S5 Đặt hàng** | Đơn tạo thành công, có xác nhận từ tool | `order.create` ok → S6; lỗi/chưa rõ → H1 |
| **S6 Khép phiên** | Kết quả rõ, việc còn lại được ghi | Hết phiên (W2). Khách nói tiếp thì quay về stage phù hợp |
| **H1 Hỗ trợ** | Hậu mãi (đổi size, sửa đơn, khiếu nại), sự cố, bàn giao | Giải quyết xong → `resume_stage` hoặc S6 |

**Slot tối thiểu theo ngành hàng** (khai báo trong registry, cạnh `memory/keys.py`): máy lọc không khí cần `room_area_m2`;
thời trang cần `size` (hoặc chiều cao/cân nặng); mẹ & bé cần `child_age_months`; ngân sách là tùy chọn ở mọi ngành.
Slot đã có trong Brief (`must_not_ask`) tính là đã có, nên khách quay lại thường **bỏ qua S2**.

#### 18.5.3. Xác định stage: bộ giảm tất định

Stage được tính **bằng code, không gọi LLM**, giống cách `skills/selector.py` chọn quy trình: luật có thứ tự, luật đầu tiên
khớp sẽ thắng, và mỗi lần chuyển đều ghi lý do.

```
stage_moi, ly_do = next_stage(stage_cu, tin_hieu)
tin_hieu = turn_kind · entity luật · identity · handoff_verdict · checkout_view · tool_events · Brief/journey
```

Stage được cập nhật ở **hai thời điểm** trong một lượt:

| Thời điểm | Dựa vào | Ví dụ |
|---|---|---|
| **Trước loop** (sau perceive bằng luật) | Lời khách | "để chị hỏi anh nhà" → S4 kèm flag `hoi_nguoi_nha` |
| **Sau loop** (sau tool) | Kết quả tool và lời agent đã gửi | `order.create` ok → S6; `schedule.callback` ok → S6 |

**Bảng chuyển (trước loop), xét theo thứ tự:**

| # | Điều kiện | Stage mới | Tín hiệu có sẵn |
|---|---|---|---|
| 1 | Handoff verdict `required` | H1 | `handoff_rules.py` |
| 2 | Hỏi trạng thái đơn / đổi trả / sửa đơn / khiếu nại | H1 (lưu `resume_stage`) | `_STATUS_QUERY`, `_CHANGE_REQUEST`, `_EXISTING_ORDER` trong `skills/selector.py` |
| 3 | `turn_kind = closing` | S6 | `turn_kind.py` |
| 4 | Ý định đặt hàng rõ, chưa bị rút lại | S5 | `has_order_intent()`, `revokes_order()` |
| 5 | Đang S5 và khách xác nhận câu đọc lại đơn | S5 (đủ điều kiện tạo đơn) | `affirms()`, `is_confirmation_prompt()`, `checkout_view` |
| 6 | `turn_kind = deferral` | S4, flag `hoi_nguoi_nha` hoặc `can_nhac` | `_DEFERRAL` |
| 7 | Từ chối rõ | S4 (kết quả `tu_choi`) | `is_rejection()`, `_WITHDRAWAL` |
| 8 | `turn_kind = objection` | S3 hoặc giữ S4, flag `phan_doi_gia` / `doi_thu` | `_OBJECTION` |
| 9 | Nhu cầu đổi (ngành hàng mới, slot bị supersede) | S2 | Slot supersede trong `working.py` |
| 10 | Đủ slot tối thiểu, hoặc khách nêu SKU/hỏi giá | S3 | Entity luật, search catalog |
| 11 | Lượt đầu phiên, khách quay lại có journey dang dở | Stage dang dở của journey (qua S1) | Brief: `last_stage`, `blockers` |
| 12 | Lượt đầu phiên, khách mới | S1 → S2 | identity `not_found` |
| 13 | Không khớp luật nào | Giữ stage cũ | — |

**Ví dụ khách quay lại** (kịch bản mẫu của đề): journey lưu `last_stage = S4`, flag `hoi_nguoi_nha`. Call 2 mở ở S1 với
`resume_stage = S4`. Câu chào theo PB-01 nhắc **tối đa 2 ý** (sản phẩm + rào cản). Khách nói "chồng chị đồng ý rồi, lên đơn
cho chị" → luật 4 → S5.

**Danh sách flag:** `khach_quay_lai`, `doi_kenh`, `can_xac_minh`, `mau_thuan` (fact `disputed`), `doi_nhu_cau`,
`phan_doi_gia`, `doi_thu`, `hoi_nguoi_nha`, `can_nhac`, `gia_km_doi` (Brief `stale`: KM hết hạn, giá đổi, hết hàng, SKU ngừng bán),
`thieu_thong_tin`, `don_chua_ro` (tạo đơn lỗi/chưa rõ kết quả), `het_kien_nhan`. Lấy từ stage map §4.

**Flag:** bật bởi cùng các tín hiệu ở bảng trên. Flag được gỡ khi có bằng chứng đã giải quyết: `hoi_nguoi_nha` gỡ khi khách nói
đã hỏi xong hoặc quyết định; `phan_doi_gia` gỡ khi khách đồng ý mua. Flag `het_kien_nhan` bật khi khách phàn nàn bị hỏi lại,
hoặc có ≥ 2 câu ngắn bực bội liên tiếp.

**Quy tắc ổn định** (chống stage nhảy qua lại vì một câu mơ hồ). `next_stage()` chạy mỗi lượt, nhưng phần lớn lượt rơi vào
luật #13 (giữ nguyên).

1. **Câu hỏi và câu đáp xã giao không đổi stage.** `turn_kind = question` hoặc `acknowledgement` thì giữ stage.
   Đang S5 mà khách hỏi "ship mấy ngày?" thì vẫn S5.
2. **Không lùi khi không có lý do rõ.** Chỉ lùi về S2/S3 khi khách đổi sản phẩm hoặc nhu cầu (slot bị supersede) hoặc rút ý định
   mua (`revokes_order()`).
3. **Tiến lên cần tín hiệu mạnh.** S3/S4 → S5 chỉ khi `has_order_intent()` đúng, tức đã loại câu giả định ("nếu lấy thì…"),
   câu phủ định và câu hoãn.
4. **H1 nhớ chỗ quay về.** Vào H1 thì lưu `resume_stage`; xong hỗ trợ thì quay về đúng stage đó, không về S1.
5. **Cùng một câu có thể cho stage khác nhau tùy stage trước.** "ok em" ngay sau câu agent hỏi xác nhận đơn ở S5 là đồng ý
   chốt (luật #5); ở S3 chỉ là acknowledgement (giữ S3). Vì vậy stage là **trạng thái được lưu**, không phân loại lại từng tin nhắn.

**Hiện trạng code:** `AgentState.stage` và kiểu `Stage = S1…S6, H1` (`agent/contracts.py:24`) **đã có**. Nhưng runtime chỉ gán
`"S1"` lúc tạo phiên và lúc sang phiên mới (`agent/runtime.py:157, 220`), không có code nào chuyển stage, và không node nào đọc
trường này. `PlanDecision.stage` (LLM tự chọn stage) chỉ còn dùng trong test. Thiết kế này **nối lại trường `stage` có sẵn**
bằng `next_stage()`, và bỏ `PlanDecision.stage`.

#### 18.5.4. Mỗi stage làm gì

| Stage | Agent nên làm | Không làm | Prefetch (code) | Skill (18.5.7) · playbook | Ghi bộ nhớ |
|---|---|---|---|---|---|
| **S1** | Khách quay lại: chào tên + **1 câu xác nhận tiếp nối** (≤ 2 ý: sản phẩm + rào cản). Khách mới: chào, hỏi nhu cầu bằng câu mở. `ambiguous`: hỏi tên bằng câu mở, không gợi ý tên | Đọc vẹt cả Brief (bị trừ ở tiêu chí 6) | `pricing.get_quote` + `inventory.check` cho SKU trong `quote_ledger` (Brief đã làm khi kiểm tính mới) | `returning-opening` · PB-01 | `identity_link` |
| **S2** | Chỉ hỏi slot **còn thiếu**, mỗi lượt 1 câu. Slot đã có thì chỉ hỏi dạng xác nhận, và chỉ khi cần | Hỏi slot trong `must_not_ask` bằng câu mở | `catalog.search` theo ngành hàng nếu luật nhận ra | `needs-discovery` | Fact khách nói (qua extractor) |
| **S3** | Đề xuất 1–2 SKU, **nêu lý do gắn với fact của khách** ("phòng 25m² nên…"). Mọi số từ tool. Chính sách qua RAG | So sánh/nói xấu đối thủ (PB-04). Tự bịa thông số (PB-05) | `pricing.get_quote` + `inventory.check` cho SKU đang bàn | `product-advice` · PB-05 | `product_advised`, `quote_ledger` |
| **S4** | Theo loại: **phản đối giá** → giá trị đi kèm, KM hiện hành (PB-02). **Hỏi người nhà** → hỏi ngày + khung giờ cụ thể, `schedule.callback`, nhắc hạn KM nếu còn (PB-03). **Từ chối** → ghi nhận, không ép | Tạo áp lực giả ("chỉ còn 1 máy") khi tồn kho không xác nhận. Hứa giảm ngoài chương trình | KM hiện hành của SKU đang bàn | `objection-handling` hoặc `callback-scheduling` · PB-02, PB-03, PB-04, PB-11 | `blocker`, `decision_maker`, lịch hẹn, `outcome` |
| **S5** | Đọc lại đơn **một lần** (PB-09): biến thể, số lượng, giá cuối sau KM, địa chỉ, thanh toán, ngày giao (tính cả ngày nghỉ). Có đồng ý thì `order.create` | Đọc lại lần 2 khi khách đã xác nhận (RQR tính thừa, điều chỉnh đề §5). COD cho đơn > 10 triệu | `pricing.quote_order` cho cả giỏ + `inventory.check` | `order-completion` (create) · PB-09 | Đơn (từ kết quả tool) |
| **S6** | Tóm tắt kết quả và bước tiếp theo trong 1–2 câu | Mở câu hỏi mới | — | Không dùng skill (checklist stage là đủ) | `outcome`; W2 tóm tắt |
| **H1** | Xác minh đơn (`order.status`), xử lý trong chính sách; ngoài thẩm quyền thì bàn giao kèm brief | Hứa ngoại lệ chính sách | `order.status` nếu có mã đơn | `after-sales-support`, `order-completion` (modify) hoặc `handoff` · PB-06, PB-07, PB-08, PB-10 | Kết quả hỗ trợ, ticket |

**Lớp phủ theo flag** (áp dụng ở mọi stage): `het_kien_nhan` → PB-10 (xin lỗi ngắn, tối đa 1 câu xác nhận). Khách quay lại →
PB-01. `hoi_nguoi_nha` còn mở → câu mở đầu call sau hỏi kết quả trao đổi.

#### 18.5.5. Stage được dùng ở đâu

| Nơi dùng | Cách dùng |
|---|---|
| Prompt | Một dòng trong data block: `Giai đoạn: S4 — khách đang cân nhắc (hỏi người nhà)`, kèm checklist ngắn của stage (cột "nên làm"/"không làm") |
| Skill | Chọn skill theo stage: `skills/<tên>/SKILL.md`. Mở rộng `skills/selector.py` thay vì viết mới |
| Prefetch | Luật prefetch tra theo stage (cột Prefetch) |
| Brief call sau | Lưu `last_stage` + flag còn mở vào journey; `next_action` của Brief suy từ đó |
| Cải tiến (C.5) | Exemplar Bank gắn khóa `(stage, persona, loại phản đối)`. Đo tỷ lệ chốt theo cách xử lý S4 → dữ liệu cho Playbook (điểm thưởng) |
| UI telesale | Hiện stage và flag trong workspace; nhân viên nhận bàn giao thấy ngay khách đang ở bước nào (Case 3 của đề) |
| Báo cáo | Phễu stage (bao nhiêu phiên tới S5), phân tích lỗi theo stage |

**Stage không bao giờ là quyền.** Stage sai chỉ làm gợi ý trong prompt lệch. Tạo đơn vẫn do `CheckoutState`, tool vẫn qua action
guard, giá vẫn qua verifier. Đây cũng là lý do stage chỉ cần luật, không cần LLM.

#### 18.5.6. Lưu trữ và triển khai

```
working (theo phiên):  stage, flags[], resume_stage, stage_history[(turn_no, tu, den, ly_do)]
journey (bền):         last_stage, open_flags[], outcome
trace nội bộ:          stage trước/sau mỗi lượt + lý do (capture_trace)
```

Triển khai theo chế độ như skill (`SUDO_SKILL_RUNTIME`):
1. **shadow:** tính stage và ghi trace, prompt không đổi.
2. Gán tay stage cho khoảng 50 lượt trên bộ dev; đo độ chính xác và sửa luật. Đạt ≥ 90% thì chuyển tiếp.
3. **active:** đưa dòng stage và checklist vào prompt, bật prefetch theo stage. Chạy eval có cổng chặn (mục 17).

#### 18.5.7. Bộ skill theo domain

**Nguyên tắc chung** (giữ đúng khung đang có ở `skills/registry.py` và `skills/selector.py`):
- Mỗi skill là `skills/<tên>/SKILL.md`: frontmatter `name` + `description`, thân ≤ 4000 ký tự, có digest phiên bản và ghi vào trace.
  Tên skill phải có trong allowlist `ALLOWED`.
- **Skill là hướng dẫn, không phải quyền.** Danh tính, tồn kho, giá, guard tạo đơn vẫn do tool và code quyết.
- **Mỗi lượt tối đa 1 skill**, chọn bằng code theo `(stage, flag, turn_kind)`, đặt sau data block như hiện tại. Không gộp nhiều skill
  vì tốn token và các hướng dẫn dễ mâu thuẫn nhau.
- Skill **không chứa số liệu** (giá, %, ngày). Số luôn lấy từ tool hoặc chính sách đã truy hồi, đúng như playbook BTC yêu cầu.
- Mỗi skill có mục **"Dừng khi"** để model biết lúc nào thôi theo quy trình.

**Danh sách skill**

| Skill | Dùng khi (code chọn) | Bám theo | Flow (stage map) |
|---|---|---|---|
| `returning-opening` | S1 · khách quay lại có journey dang dở | PB-01 | FL02, FL10 |
| `needs-discovery` | S2 · thiếu slot tối thiểu của ngành hàng | Bảng slot theo ngành, `must_not_ask` | FL01 |
| `product-advice` | S3 · không có flag phản đối | PB-05, catalog, RAG | FL01 |
| `objection-handling` | S3/S4 · flag `phan_doi_gia` hoặc `doi_thu` | PB-02, PB-04 | FL02, FL03 |
| `callback-scheduling` | S4 · flag `hoi_nguoi_nha` / `can_nhac`, hoặc khách xin gọi lại | PB-03, PB-11, lịch nghỉ | FL02 |
| `price-change` | Mọi stage · flag `gia_km_doi` (Brief `stale`: KM cũ hết hạn, giá đổi, hết hàng, SKU ngừng bán) | Changelog, `successor_sku`, PB-10 | FL05 |
| `order-completion` (đã có) | S5 (create) · H1 có yêu cầu đổi/sửa đơn (modify) | PB-09, guard tạo đơn | FL01, FL04, FL07 |
| `after-sales-support` | H1 · hỏi trạng thái đơn, khiếu nại, đổi trả **chưa** chọn được hành động cụ thể | Chính sách đổi trả/bảo hành, PB-10 | FL07 |
| `handoff` | H1 · handoff verdict `allowed` hoặc `required` | PB-06, PB-07, `handoff_brief.schema.json` | FL06 |

**Thứ tự chọn khi nhiều điều kiện cùng đúng** (khớp đầu tiên thắng):
`handoff` (required) → `price-change` → `order-completion` → `after-sales-support` → `callback-scheduling` →
`objection-handling` → `returning-opening` → `needs-discovery` → `product-advice` → không skill.

Lý do thứ tự: an toàn trước bán hàng; thông tin giá/KM sai lệch phải xử lý trước khi chốt; hành động có tool ghi đứng trước tư vấn.

**Nội dung từng skill (dàn ý thân `SKILL.md`)**

**`returning-opening`**
1. Chào bằng tên và xưng hô đã lưu (`honorific`, hoặc cách khách tự xưng).
2. Một câu xác nhận tiếp nối, **tối đa 2 ý**: sản phẩm đã tư vấn + rào cản còn mở. Giá cũ nói kèm ngày ("hôm 12/03 em báo…").
3. Kết thúc bằng một câu hỏi tiếp nối rào cản ("chị đã trao đổi với anh nhà chưa ạ?"), không hỏi lại nhu cầu.
4. Brief không khớp điều khách đang nói (ngành hàng khác, xưng tên khác) → hỏi xác nhận danh tính **một câu** trước khi tiếp tục.
5. Brief có `stale` (KM hết hạn, hết hàng) → không nhắc giá cũ như giá hiện hành; chuyển sang `price-change` ở lượt kế.
- **Dừng khi:** khách nêu việc cần làm (mua tiếp, hỏi khác, hậu mãi).

**`needs-discovery`**
1. Đọc danh sách slot tối thiểu của ngành hàng; bỏ các slot đã có trong `must_not_ask` hoặc working memory.
2. Hỏi **một** slot còn thiếu mỗi lượt, ưu tiên slot quyết định lựa chọn (máy lọc: diện tích; thời trang: size hoặc chiều
   cao/cân nặng; mẹ & bé: tuổi của bé).
3. Slot đã biết mà cần chắc chắn → câu xác nhận ("chị vẫn dùng cho phòng 25m² đúng không ạ?"), không câu hỏi mở. Mỗi slot chỉ xác
   nhận **một lần** trong phiên (điều chỉnh đề §5).
4. Ngân sách là tùy chọn: chỉ hỏi khi có nhiều lựa chọn chênh giá lớn.
- **Dừng khi:** đủ slot tối thiểu, hoặc khách hỏi thẳng một sản phẩm.

**`product-advice`**
1. Đề xuất 1–2 SKU, mỗi SKU kèm **một lý do gắn với fact của khách**.
2. Giá, KM, tồn kho chỉ nói khi đã có kết quả tool trong ngữ cảnh. Biến thể có phụ thu thì nói giá đúng biến thể.
3. Thông số lấy từ catalog/spec; câu hỏi chính sách lấy từ đoạn RAG đã truy hồi.
4. Không có trong tài liệu → "hiện em chưa có thông tin về…", ghi nhận và hẹn phản hồi (PB-05). Không suy đoán thông số, xuất xứ,
   tác dụng y tế.
5. Kết thúc bằng một câu mở cho khách quyết định, không ép chốt.
- **Dừng khi:** khách ra tín hiệu quyết định, phản đối hoặc đổi nhu cầu.

**`objection-handling`**
1. Ghi nhận băn khoăn trong một câu, không tranh luận.
2. "Đắt quá": nêu giá trị đi kèm **có trong tài liệu** (bảo hành, đổi trả, quà, giao lắp, chính hãng) và KM hiện hành nếu có.
3. "Bên kia rẻ hơn": không xác nhận hay phủ nhận giá đối thủ, không nói xấu đối thủ.
4. Vẫn muốn giảm: không hứa mức giảm ngoài chương trình; đơn số lượng lớn → "em xin phép chuyển quản lý xem xét và báo lại trong ngày".
5. Có SKU rẻ hơn vẫn đáp ứng slot của khách → có thể gợi ý **một** phương án thay thế.
- **Dừng khi:** khách quyết định (mua, hoãn, từ chối) hoặc hỏi sang chuyện khác.

**`callback-scheduling`**
1. Tôn trọng việc khách cần hỏi người nhà hoặc cân nhắc; không tạo áp lực giả.
2. Hỏi **ngày + khung giờ cụ thể**. Khách chỉ nói "để sau" → ghi nhận "chưa xác định thời gian", **không tự đặt lịch**.
3. Có thời điểm → `schedule.callback`. Thời điểm rơi vào ngày nghỉ (lịch nghỉ) → đề xuất ngày làm việc gần nhất.
4. KM đang có hạn → nhắc hạn **một lần**, chỉ khi KM còn hiệu lực.
5. Khách đã 3 phiên không chốt (PB-11) → không đề nghị gọi lại chủ động, trừ khi khách hẹn.
- **Dừng khi:** đã đặt lịch, hoặc khách từ chối hẹn.

**`price-change`**
1. Nói rõ thông tin cũ **có ngày** ("hôm 12/03 em báo…") và thông tin hiện hành từ tool.
2. KM đã hết hạn: xin lỗi ngắn, không hứa giữ KM cũ; nêu chương trình hiện hành nếu có. Khách đòi ngoại lệ → chuyển người có thẩm
   quyền (`handoff` allowed), không tự hứa.
3. Hết hàng: nêu ngày hàng về nếu có nguồn công khai (không lộ tài liệu nội bộ), hoặc gợi ý `successor_sku`/SKU tương đương.
4. Báo giá khác nhau giữa các kênh (Case 2): thừa nhận, giải thích KM theo thời điểm, không đổ lỗi cho khách (PB-10).
- **Dừng khi:** khách đã nắm thông tin hiện hành và đưa ra quyết định.

**`after-sales-support`**
1. Xác định đơn: dùng mã đơn khách đưa, hoặc `order.status` theo SĐT đã xác minh. Danh tính tin cậy thấp
   (`self_identified`/`self_registered`) → bắt buộc mã đơn.
2. Hỏi trạng thái → trả lời đúng kết quả tool, không hứa ngày giao ngoài dữ liệu.
3. Đổi/trả/sửa → kiểm điều kiện theo chính sách **đúng phiên bản theo ngày đặt đơn** (changelog), rồi chuyển sang `order-completion` (modify).
4. Khiếu nại → xin lỗi ngắn, đi thẳng vào việc, tối đa 1 câu xác nhận (PB-10); vượt thẩm quyền → `handoff`.
5. Không mặc định tư vấn mua mới trong luồng hậu mãi.
- **Dừng khi:** đã trả lời hoặc đã chuyển sang `order-completion`/`handoff`; quay về `resume_stage`.

**`handoff`**
1. Nói rõ lý do chuyển trong một câu, không tự trả lời phần ngoài phạm vi (y tế, thuốc, an toàn trẻ em: PB-06).
2. Khách hỏi "người hay máy" → trả lời trung thực là trợ lý AI, đề nghị chuyển người thật (PB-07).
3. `handoff.transfer` kèm brief đủ trường (ai, đã tư vấn gì, giá đã báo, việc còn treo, câu hỏi mở). Ca `required` do code gọi (11.5).
4. Chỉ nói "đã chuyển" khi tool trả ok. Lỗi → xin lỗi, đề nghị `schedule.callback`.
- **Dừng khi:** đã chuyển (`handoff_sent`), không chuyển lại trong phiên.

**Triển khai skill:** viết lần lượt theo thứ tự lợi ích cho chỉ số: `returning-opening` (RQR/CCR) → `callback-scheduling`
(TSR ca hẹn lại) → `price-change` (HR, ca khó KM hết hạn) → `objection-handling` → các skill còn lại. Mỗi skill: thêm vào
`ALLOWED`, thêm luật chọn trong `selector.py`, chạy shadow rồi active, đo qua cổng chặn (mục 17).

#### 18.5.8. Ví dụ đầu cuối: stage, luật và skill qua 2 cuộc gọi

Kịch bản mẫu của đề (chị Hoa, máy lọc không khí). Số luật theo bảng ở 18.5.3; giá chỉ để minh họa.

**Cuộc 1 (12/03), khách mới**

| Lượt | Khách nói | Tín hiệu code đọc | Luật | Stage | Code làm thêm | Skill |
|---|---|---|---|---|---|---|
| 1 | "chị muốn hỏi máy lọc không khí" | Lượt đầu, `not_found` → `crm.register_customer` (5.4); ngành = máy lọc | #12 | S1 → S2 | `catalog.search` | `needs-discovery` |
| 2 | "phòng 25 mét, nhà có bé nhỏ" | `room_area_m2 = 25` → đủ slot tối thiểu | #10 | S2 → S3 | Prefetch quote + tồn kho AP-X | `product-advice` |
| 3 | "chạy có ồn không em" | `question` | #13 | S3 | Retrieval spec | `product-advice` |
| 4 | "hơi đắt, ngân sách chị tầm 5 triệu" | `objection`; `budget_vnd = 5.000.000` | #8 | S3 + flag `phan_doi_gia` | — | `objection-handling` |
| 5 | "để chị hỏi ông xã đã" | `deferral`; `has_order_intent = false` | #6 | S3 → S4 + flag `hoi_nguoi_nha` | — | `callback-scheduling` |
| 6 | "tối thứ 6 tầm 8h nhé" | Ngày/giờ theo `call_date` | #13 | S4 | LLM gọi `schedule.callback` → ok | `callback-scheduling` |
| 7 | "ok cảm ơn em" | `closing` | #3 | S4 → S6 | Lưu journey: `last_stage = S4`, `open_flags = [hoi_nguoi_nha]`; W2 tóm tắt | — |

Extractor (song song) ghi qua các lượt: `has_children = true`, `blocker = hoi_nguoi_nha`, `decision_maker = chong`.

**Cuộc 2 (15/03), khách gọi lại**

| Lượt | Khách nói | Tín hiệu code đọc | Luật | Stage | Code làm thêm | Skill |
|---|---|---|---|---|---|---|
| 1 | "alo em ơi" | Overlay có `NEW-…` → `resolved`; journey `last_stage = S4` | #11 | S1 (`resume_stage = S4`) | Brief kiểm tính mới: KM còn đến 16/03, còn hàng | `returning-opening` |
| 2 | "anh nhà ok rồi, lên đơn cho chị" | `has_order_intent = true` | #4 | S1 → S5, gỡ `hoi_nguoi_nha` | Prefetch `pricing.quote_order` + tồn kho | `order-completion` |
| 3 | "ship mấy ngày em" | `question` | Ổn định (1) | S5 | — | `order-completion` |
| 4 | "ok em" | Lượt trước agent hỏi xác nhận đơn; `affirms() = true` | #5 | S5 | `CheckoutState` đạt → LLM gọi `order.create` → ok → **sau loop** S5 → S6 | `order-completion` |

**Chuyển stage dựa vào 4 nguồn**, đều không cần LLM: lời khách (`turn_kind`, entity luật), stage trước đó, kết quả tool
(cập nhật sau loop), journey của cuộc trước.

### 18.6. Ba đường vào: chat, voice, audio offline

**Quyết định:**
- **Audio offline là một luồng riêng, độc lập**: module riêng, prompt riêng, lần gọi LLM riêng, schema riêng. Không dùng chung code
  trích xuất với chat.
- **Luồng chat giữ nguyên** như các mục trên: luật trước, agent loop, extractor song song (18.1).
- **Voice sau này chỉ là một tầng chuyển âm thanh thành text đứng trước agent.** Sau tầng đó, voice đi đúng luồng chat.

**Lý do:** mỗi luồng có mục tiêu và nhịp chạy khác nhau. Chat cần nhanh và có người chờ; audio offline cần đúng nghĩa trên cả cuộc gọi và
không ai chờ. Dùng chung một hàm trích xuất thì mỗi lần sửa cho luồng này phải kiểm lại luồng kia. Tách ra thì sửa luồng nào chỉ test
luồng đó.

```
CHAT TEXT ───────────────────────────────▶ ┐
                                           ├─▶ AGENT (input guard → luật → identity → stage → loop → guard → W1)
VOICE (sau này) ─▶ [ASR + VAD + ITN] ─▶ text┘        └─▶ extractor chat (18.1, song song)

AUDIO OFFLINE (file ghi âm) ─▶ ASR → diarization → ITN → PII
                              ─▶ extractor AUDIO (module riêng, LLM riêng, theo lô)
                              ─▶ kết quả có cấu trúc của cuộc gọi
                                   ├─▶ benchmark WER/CER/Entity Accuracy
                                   └─▶ (tùy chọn) nạp vào bộ nhớ khách qua cổng ghi của store
```

#### 18.6.1. Luồng audio offline

| Bước | Việc | Ghi chú |
|---|---|---|
| 1 | ASR local (faster-whisper) | Giữ như `audio/pipeline.py` hiện tại |
| 2 | Diarization + căn từ ↔ người nói, gán vai A (nhân viên) / C (khách) | M2 |
| 3 | Sửa tên sản phẩm bằng từ điển, ITN số/tiền/ngày, token hóa PII | Luật của riêng luồng audio |
| 4 | **Extractor audio**: LLM theo lô (ví dụ 12 lượt/lần gọi), prompt và schema riêng, biết vai người nói | Alias rẻ; không ai chờ nên ưu tiên đúng hơn nhanh |
| 5 | Kiểm kết quả: bằng chứng nguyên văn có trong transcript, số khớp ITN, vai người nói đúng | Kiểm của riêng luồng audio |
| 6 | Xuất **bản ghi cuộc gọi có cấu trúc** (JSON) | Dùng cho xem lại, benchmark, và nạp bộ nhớ |

**Schema đầu ra (riêng của audio):**

```json
{
  "recording_id": "...", "call_date": "2026-03-12", "caller": "[[PHONE_1]]", "channel": "hotline",
  "turns": [{"turn": 1, "speaker": "A|C", "text": "...", "uncertain": false}],
  "customer_facts": [{"key": "room_area_m2", "value": 25, "quote": "...", "turn": 4}],
  "quotes_by_agent": [{"sku": "SKU-AP-X", "price_vnd": 4890000, "promo": "GIFT-FILTER", "turn": 7}],
  "blockers": [{"kind": "hoi_nguoi_nha", "quote": "...", "turn": 12}],
  "commitments": [{"by": "A|C", "text": "...", "due": "2026-03-15", "turn": 13}],
  "objections": [{"kind": "gia", "handled_by": "...", "turn": 9}],
  "outcome": "chot | hen_lai | tu_choi | chuyen_nguoi | khong_ro",
  "uncertainties": [{"turn": 5, "field": "phone", "reason": "thiếu số"}]
}
```

`objections` + `outcome` là dữ liệu cho Case 4 (học từ cuộc gọi) và Exemplar Bank.

**Quy tắc riêng của audio:**
- Chỉ lượt của **khách (C)** thành `customer_facts`. Lượt của nhân viên (A) chỉ thành `quotes_by_agent` và `commitments`.
- Diarization không chắc ai nói → không đưa vào `customer_facts`.
- Số ASR không chắc (SĐT thiếu số, tiền đọc lẫn) → đưa vào `uncertainties`, không đưa vào facts.
- Danh tính khách lấy từ **metadata của file** (số gọi đến, kênh), không đoán từ nội dung cuộc gọi.

#### 18.6.2. Điểm nối duy nhất với hệ thống agent: cổng ghi của store (tùy chọn)

Luồng audio không gọi bất kỳ code nào của agent hay của extractor chat. Nếu muốn ghi âm trở thành trí nhớ của khách (demo: upload cuộc 1
→ khách nhắn chat cuộc 2 → Brief tiếp nối), luồng audio gọi **API ghi của store** (`mcp-memory`: `commit_turn` / `close_session`,
hoặc hàm tương đương trong process) với bản ghi cuộc gọi ở 18.6.1.

Store vẫn áp các luật của chính nó (L3 admission → L4 reconcile → L5): danh tính đã xác minh, không PII, supersede, TTL. Đây là
**hợp đồng của store**, không phải code dùng chung giữa hai luồng extract. Thêm 2 điều kiện cho nguồn ghi âm:

| Điều kiện | Lý do |
|---|---|
| `source = recording`, tin cậy thấp hơn chat/call | Mâu thuẫn với điều khách nói ở cuộc mới hơn thì lời mới thắng |
| `caller` không có hoặc `ambiguous` → không ghi | Không gán nhầm lịch sử cho người khác |

Không nạp bộ nhớ thì luồng audio vẫn chạy đủ cho benchmark và xem lại.

#### 18.6.3. Benchmark (WER/CER/Entity Accuracy)

- WER/CER: so transcript bước 1–3 với ground truth, chuẩn hóa theo `asr/ground_truth.json → normalization_rule` của BTC.
- Entity Accuracy (SĐT, tiền): so giá trị sau ITN của luồng audio, exact match.
- **Không dùng LLM** khi đo, để số đo tất định và không đổi khi đổi model.
- Báo cáo phải ghi rõ: Entity Accuracy đo **bộ luật ITN của luồng audio**. Luồng chat có bộ luật riêng, nên số này không đại diện
  cho chat.

#### 18.6.4. Voice realtime sau này

Voice là một **adapter đứng trước agent**, không phải luồng thứ tư:

```
mic → VAD (phát hiện ngừng nói) → ASR streaming → ITN nhánh lời nói (bảo vệ SĐT đọc bằng chữ)
    → text + spoken=true ─▶ AGENT (y hệt chat) ─▶ lời đáp stream theo câu (18.2) ─▶ TTS ─▶ loa
```

- Agent không biết đầu vào là chat hay voice, ngoài cờ `spoken=true` (để chuẩn hóa đúng nhánh, và để câu trả lời ngắn hơn).
- Stream theo câu ở 18.2 dùng lại nguyên cho TTS: mỗi câu qua guard thì đưa sang TTS ngay, nên TTFA thấp.
- Barge-in (khách ngắt lời) xử lý ở adapter: dừng TTS và hủy phần câu chưa phát; agent ghi đúng những câu khách đã nghe vào
  `agent_text`.

#### 18.6.5. Đổi so với các mục cũ

| Mục cũ | Nội dung cũ | Nay |
|---|---|---|
| 6.6 | Audio upload dùng chung `extract`/luật với chat | Audio có extractor riêng |
| 10.1 | 3 nhánh dùng chung bộ luật entity với luồng text | Luồng audio tự chứa; chỉ nối với store qua cổng ghi (18.6.2) |
| 10.2 | Voice đi đúng luồng text | Giữ, mô tả chi tiết ở 18.6.4 |

**Chấp nhận:** một số luật (ITN tiền/ngày, từ điển sản phẩm) có thể tồn tại ở cả hai luồng. Đây là đánh đổi có chủ ý để hai luồng
sửa độc lập. Nếu sau này thấy hai bản lệch nhau gây lỗi, tách riêng **thư viện ITN thuần** (không phụ thuộc luồng nào) làm điểm
dùng chung, chứ không gộp lại luồng extract.

**Code:** di chuyển `extract_recording_batch()` và phần dùng riêng cho audio ra module riêng (ví dụ `audio/extract.py`), bỏ phụ thuộc
vào `perception/extract.py`. `perception/pipeline.py` không còn nhánh audio.

---

## 19. Thay đổi giữa các phiên bản

### Thay đổi v5 → v6

| # | v5 | v6 | Vì sao |
|---|---|---|---|
| 1 | Notes nhúng sau lời đáp (`<<<NOTES>>>`) | Extractor LLM rẻ chạy song song, W1 đợi có hạn (18.1) | Không gộp trích xuất vào prompt trả lời; bỏ hệ phụ chống lệch định dạng; giữ code trích xuất hiện có |
| 2 | Stream; câu lỗi → LLM sửa phần chưa gửi | Giai đoạn A viết lại toàn bộ; giai đoạn B dừng ở câu lỗi + câu an toàn (18.2) | Viết tiếp cho nối mạch khó và khó test; báo thêm `ttft_gen_ms` |
| 3 | ≤ 2 vòng tool | Ngân sách thời gian, trần 3 vòng; tool ghi hoãn qua continuation (18.3) | Cắt cứng 2 vòng có thể làm giảm TSR ở luồng chốt đơn |
| 4 | Không nói prompt caching | Đo `cached_tokens`, giữ prefix ổn định (18.4) | Giảm TTFT và chi phí; code hiện tại đã gần đúng thứ tự |
| 5 | Không có stage | Sales stage tất định S1–S6/H1 + flag, theo stage map và playbook (18.5) | Một trục chung cho skill, prefetch, Brief, Exemplar Bank và UI |
| 6 | Lộ trình không có cổng chặn | Lộ trình có cổng chặn theo chỉ số, bước 0 là đo (17) | Refactor phải chứng minh được bằng số |
| 7 | Khách ngoài CRM luôn `not_found`, không bao giờ được nhớ | CRM overlay trong RAM + tool trusted `crm.register_customer`, `customer_id` tất định (5.4) | Khách mới gọi lần 2 phải được nhận diện (Case 1); không sửa logic tham chiếu của BTC |
| 8 | Chỉ có 1 skill `order-completion` | 9 skill theo stage và playbook, mỗi lượt tối đa 1 skill, thứ tự chọn cố định (18.5.7) | Skill gắn đúng luồng nghiệp vụ; ví dụ đầu cuối ở 18.5.8 |
| 9 | Audio upload dùng chung `extract`/luật với chat (6.6, 10.1) | Audio offline là luồng riêng: extractor, prompt, schema, LLM riêng; chỉ nối với store qua cổng ghi (tùy chọn). Voice sau này là adapter ASR đứng trước agent (18.6) | Dễ bảo trì: sửa luồng nào chỉ test luồng đó |

### Thay đổi so với bản v1

| # | Bản v1 | Bản v2 | Vì sao |
|---|---|---|---|
| 1 | Ghi kho dài hạn khi đóng phiên; trong phiên chỉ giữ RAM | **W1 ghi bền mỗi lượt** | Chat không có lúc "cúp máy" rõ ràng; crash/restart sẽ mất cả phiên |
| 2 | Chỉ ghi fact khi `confirmed` | Fact khách tự nói có câu nguyên văn → ghi ngay; xác nhận chỉ khi xung đột | Đợi xác nhận làm call 2 hỏi lại → tăng RQR |
| 3 | Blocker/người ra quyết định trích ở job nền | Trích trong lượt qua notes | `blocker` nằm trong `must_carry_over` mẫu của đề; job nền lỗi thì mất CCR |
| 4 | Tóm tắt episode bằng LLM nền | Template tất định, LLM chỉ làm giàu | Mẫu tóm tắt của đề dựng được từ dữ liệu có cấu trúc; tái lập; hết race condition |
| 5 | Perceive: luật + LLM ở đường lạnh | Luật + **notes đi kèm lời đáp** | Có intent/entity mỗi lượt như đề yêu cầu mà không thêm lần gọi LLM; cấp `questions_asked` cho RQR |
| 6 | Guard: mọi giá phải có nguồn tool trong lượt | Thêm nguồn "giá lịch sử có ngày" từ `quote_ledger` | Bản v1 chặn đúng câu mở đầu mẫu của đề |
| 7 | Không có nhận diện muộn | Thêm nhận diện giữa phiên, xử lý số dùng chung | Khách chat để lại SĐT giữa chừng; ca số lạ (M2) |
| 8 | Không nêu eval với job nền | Runner đóng phiên tường minh, chờ W2; W3 tắt khi eval | Số liệu phải tái lập được bằng code |
| 9 | Không ánh xạ ca khó | Thêm mục 12 | Đề bắt buộc ≥ 5 ca khó |
| 10 | Lỗi tham chiếu nội bộ ("mục 6.3", "mục 7" cho MCP), đếm sai "thiếu 7 thứ" | Đã sửa | — |

### Thay đổi v2 → v3

| # | v2 | v3 | Vì sao |
|---|---|---|---|
| 1 | Mục 14 cho rằng repo chỉ ghi fact `confirmed` và chưa ghi mỗi lượt | Sửa: repo đã ghi `STATED` ngay và ghi mỗi lượt (14.1) | Đối chiếu code |
| 2 | Không so latency với repo | Thêm bảng hiện tại vs thiết kế và phần đóng góp từng thay đổi (6.3) | Bỏ perceive không phải nguồn giảm TTFT lớn nhất; stream mới là |
| 3 | Perceive bằng luật chỉ có 1 dòng | Thêm 6.4: entity/luật/code có sẵn, luật prefetch, xử lý khi luật sai | Làm rõ luật dùng để làm gì |
| 4 | Không nói rủi ro luật bắt nhầm | Thêm 6.5: luật không ghi fact mềm, ghi xảy ra sau notes, cổng ghi 5 điều | Tránh lưu sai |
| 5 | Audio chỉ có benchmark + replay | Thêm 6.6 và 10.1: tách 3 luồng; audio upload giữ LLM theo lô; nhánh nạp lịch sử; cổng ghi riêng cho audio | Audio offline không bị ràng buộc latency |
| 6 | Lộ trình bắt đầu bằng W1/admission | Lộ trình mới: stream → vòng tool → prefetch → W2 → notes/bỏ perceive | W1 và admission đã có |

### Thay đổi v3 → v4

| # | v3 | v4 | Vì sao |
|---|---|---|---|
| 1 | Sơ đồ mục 4 dạng tuyến tính tới loop | Thêm 4.1: controller code trung tâm + agent loop, 3 đường quay lui; so một lượt cũ/mới | Làm rõ kiến trúc không tuyến tính và khác orchestrator hiện tại ở đâu |
| 2 | Kiểm câu sai → câu an toàn ngay, không gọi lại model | Giữ feedback hint, LLM sửa phần chưa gửi tối đa 1 lần, rồi mới câu an toàn (6.1, 6.7) | Không bỏ câu đúng ý chỉ vì một lỗi sửa được; tương thích stream |
| 3 | Nhận diện chỉ có bảng trường hợp | Thêm 5.1–5.3: identity là cổng mỗi lượt, 4 trạng thái, 2 đường giải `ambiguous`, liên kết kênh lưu store, eval vẫn tái lập nhờ DB riêng mỗi scenario | Làm rõ `ambiguous` được resolve thế nào và lo ngại reset DB |
| 4 | Handoff chỉ một dòng ở 11.3 | Thêm 11.5: verdict bằng code; `required` → code gọi tool, LLM viết câu báo khách từ tool result; xử lý tool lỗi/LLM lỗi | Khách phải được báo đã chuyển; luôn chuyển đúng ca bắt buộc |
| 5 | Không so retrieval/trích xuất cũ/mới | Thêm 6.8 | Đủ 5 luồng trong agent |
| 6 | 14.2 có A–H | Thêm I (liên kết kênh), J (handoff), K (cache); sửa C, G | Đối chiếu thêm `retrieval.py`, `handoff_rules.py`, `nodes/tool.py`, `evaluation/runner.py` |

### Thay đổi v4 → v5

| # | v4 | v5 | Vì sao |
|---|---|---|---|
| 1 | Notes có `questions_asked` làm nguồn RQR, regex dự phòng | `questions`/`claims` trong trace BTC lấy từ **bộ trích tất định trên `agent_text`**; `questions_asked` chỉ dùng nội bộ (6.2, 13.1) | Schema BTC yêu cầu mô tả cách trích và có thể chấm tay; lời model tự khai không kiểm chứng được |
| 2 | Không nói cách tách notes khỏi lời đáp | Thêm 6.2.1 (lần gọi nào sinh notes) và 6.2.2 (`split_notes` dùng chung cho stream, `agent_text`, lịch sử; ca viết lệch; test hồi quy) | Notes không được lọt ra khách hay trace |
| 3 | Notes → bộ nhớ chỉ có sơ đồ ngắn ở 6.5 | Thêm 6.9: ví dụ đầu cuối, kiểm từng mục, đổi sang entity để tái dùng L3–L5, mục nào đi đâu, `memory_writes` | Làm rõ đường ghi |
| 4 | Viết "ghi vào trace" chung chung | 13.1 tách trace BTC và `capture_trace` nội bộ; bảng nguồn từng trường BTC; prefetch phải có trong `tool_calls` | Trace BTC không có trường entity/notes |
