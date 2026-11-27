# Tài liệu kiến trúc — Harness Agent Call Center E-commerce

> Tài liệu nộp BTC theo mục F của đề: **sơ đồ hệ thống & vòng lặp harness · thiết kế bộ nhớ ·
> danh sách tool · các quyết định thiết kế và lý do**. Chi tiết từng phần nằm ở các tài liệu
> chuyên sâu được link trong từng mục. Những chỗ ghi _(điền sau)_ là số liệu/hạng mục chưa chốt.

## Mục lục

1. [Tổng quan và lựa chọn kiến trúc](#1-tổng-quan-và-lựa-chọn-kiến-trúc)
2. [Sơ đồ hệ thống](#2-sơ-đồ-hệ-thống)
3. [Vòng lặp harness](#3-vòng-lặp-harness)
4. [Thiết kế bộ nhớ](#4-thiết-kế-bộ-nhớ)
5. [Session Continuity và Call Brief](#5-session-continuity-và-call-brief)
6. [Danh sách tool và MCP server](#6-danh-sách-tool-và-mcp-server)
7. [Guardrail và fallback](#7-guardrail-và-fallback)
8. [Xử lý tiếng Việt: text, audio và PII](#8-xử-lý-tiếng-việt-text-audio-và-pii)
9. [Quyết định thiết kế và lý do](#9-quyết-định-thiết-kế-và-lý-do)
10. [Khả năng mở rộng và chi phí](#10-khả-năng-mở-rộng-và-chi-phí)
11. [Hạn chế đã biết](#11-hạn-chế-đã-biết)

---

## 1. Tổng quan và lựa chọn kiến trúc

Hệ thống là **một agent điều phối duy nhất** chạy trên một harness tự viết bằng LangGraph, nối với
nghiệp vụ qua **MCP server**. Agent duy trì ngữ cảnh khách xuyên phiên và xuyên kênh
(hotline / Fanpage / Zalo OA), mở đầu cuộc gọi lại bằng xác nhận tiếp nối, và lấy mọi giá/khuyến mãi
từ tool.

| Hạng mục | Lựa chọn |
|---|---|
| Hướng C.3 | **MCP** (Hướng 1) — 3 server: `mcp-memory`, `mcp-commerce`, `mcp-rag` |
| Harness | LangGraph `StateGraph`, routing bằng code, **một** lời gọi LLM suy luận trung tâm mỗi vòng |
| LLM | Qua LiteLLM (`configs/model.yaml`), alias `fast` cho runtime; có fallback provider |
| Bộ nhớ | SQLite (Profile, Episodic, Journey, Quote history) |
| RAG chính sách | Truy hồi tự động mỗi lượt: BM25 có liên kết (`linked`, không cần model). Tool `policy.search`: Jina v3 Hybrid (BM25 + dense, RRF) trên CPU. Cả hai lọc phiên bản/hiệu lực trước khi xếp hạng |
| ASR | faster-whisper `small` local (CPU int8) + diarization local + sửa tên sản phẩm bằng từ điển |
| Ứng dụng | FastAPI (backend) + Streamlit (giao diện telesale / khách / hiệu quả) |
| Đánh giá | `run_eval.py` xuất trace theo `trace_log.schema.json`, chấm bằng `reference_eval.py` của BTC |

**Vì sao chọn MCP thay vì A2A/multi-agent:**

- Bài toán cốt lõi là *một* cuộc hội thoại cần *một* ngữ cảnh nhất quán. Tách nhiều agent làm phát
  sinh bài toán đồng bộ trạng thái giữa chúng — đúng loại lỗi mà Case 1–3 của đề đang mô tả.
- Mỗi agent thêm là một lượt gọi LLM thêm, trong khi chỉ tiêu M1 là TTFT p95 ≤ 3 giây.
- Các trách nhiệm mà A2A tách thành agent (Context & Memory, Policy & Compliance) ở đây là **code
  tất định** trong harness: nhận diện, dựng Call Brief, kiểm tra claim giá, chặn hỏi lại. Code
  kiểm chứng được bằng unit test, còn một agent LLM thì không.
- MCP cho phép đóng gói nghiệp vụ (CRM, catalog, đơn hàng, bộ nhớ, chính sách) thành dịch vụ dùng
  chung cho agent, UI và công cụ ngoài mà không viết lại tích hợp.

---

## 2. Sơ đồ hệ thống

```mermaid
flowchart TB
    subgraph CH["Kênh vào"]
        HL["Hotline<br/>(file ghi âm / transcript)"]
        FB["Fanpage chat"]
        ZL["Zalo OA chat"]
    end

    UI["Streamlit<br/>Telesale workspace · trang khách · trang hiệu quả"]
    API["FastAPI<br/>/agent/message · chat · audio"]
    ASR["Audio pipeline<br/>Whisper → diarization → sửa tên SP → ITN"]
    CHATDB[("chat.sqlite<br/>hội thoại · tin nhắn · bàn giao")]

    subgraph RT["AgentRuntime"]
        IG["Input Guard<br/>admission · dedup · PII vault"]
        PER["Perceive<br/>normalize → extract → validate"]
        G["LangGraph harness<br/>(mục 3)"]
        OG["Output Guard<br/>owner/version · PII · persona"]
        MW["Ghi bộ nhớ<br/>L1–L5 admission"]
    end

    LLM["LiteLLM → LLM API"]
    MEM[("memory.sqlite<br/>Profile · Episodic · Journey · Quote")]
    COM["mcp-commerce<br/>10 tool nghiệp vụ"]
    RAG["mcp-rag<br/>policy.search"]
    MMCP["mcp-memory<br/>8 tool trusted"]
    EV["run_eval.py<br/>full / baseline_no_memory"]
    TR["Trace JSONL"] --> SC["reference_eval.py (BTC)"]

    HL --> ASR --> API
    FB & ZL --> UI --> API
    API <--> CHATDB
    API --> IG --> PER --> G --> OG --> MW
    PER <--> LLM
    G <--> LLM
    G <--> COM
    G <--> RAG
    G <--> MEM
    MW --> MEM
    MEM -.-> M0
    MMCP <--> MEM
    EV --> IG
    G --> TR
```

| Thành phần | Trách nhiệm | Code |
|---|---|---|
| Streamlit | Khung hội thoại, Call Brief khi khách gọi lại, hồ sơ và dòng thời gian bộ nhớ, hàng chờ bàn giao | `apps/` |
| FastAPI | Nhận text/audio, quản lý phiên chat, hàng chờ bàn giao, SSE | `src/.../api/`, `src/.../chat/` |
| AgentRuntime | Điểm vào chung cho API, CLI và eval — **baseline và full chạy cùng một runtime** | `src/.../agent/runtime.py` |
| Perceive | Chuẩn hóa chat/teencode hoặc transcript hotline, ITN tiền/SĐT/ngày, trích intent/entity | `src/.../perception/` |
| Harness graph | Vòng lặp nhận diện → truy hồi → lập kế hoạch → tool → quan sát | `src/.../agent/harness.py`, `agent/nodes/` |
| Bộ nhớ | Ghi có chọn lọc, recall, Call Brief | `src/.../memory/`, `agent/memory.py`, `agent/brief.py` |
| MCP servers | Nghiệp vụ, chính sách, bộ nhớ | `src/.../mcp_servers/`, `configs/mcp.json` |

---

## 3. Vòng lặp harness

### 3.1. Ánh xạ sang 8 bước của đề

| Bước (đề C.2) | Hiện thực | Gọi LLM? |
|---|---|---|
| **PERCEIVE** — ASR / NLU | `perception/perceive.py`: normalize theo kênh → extract intent/entity → validate bằng code. Audio đi qua `audio/pipeline.py` trước đó. Với chat, `perception/normalize.py` mở rộng viết tắt (cả nv/cskh/tvv/ql), gom chữ kéo dài, chuẩn đơn vị tiền, rồi `perception/accents.py` khôi phục dấu cho phần gõ không dấu bằng mô hình n-gram âm tiết (dựng bởi `scripts/dev/build_accent_lm.py` từ tài liệu và catalog, không đọc bộ test; đo bằng `scripts/eval/normalize_accuracy.py`). Không dùng LLM; bản gốc không bị ghi đè | Có (1 lượt trích xuất có cấu trúc) |
| **RESOLVE IDENTITY** | Node `identity`: tra CRM theo SĐT / FB ID / Zalo ID; nhiều hồ sơ khớp → `ambiguous`, không nạp lịch sử ai | Không |
| **RETRIEVE** — memory + RAG | Node `retrieval`: nạp Profile/Episodic/Journey/Quote của đúng khách + chính sách theo ngày; node `brief` nén thành Call Brief | Không |
| **PLAN** | Node `orchestrator`: code quyết nghĩa vụ bắt buộc (identity/retrieval), chọn skill quy trình phù hợp (mục 3.5), LLM chọn tool hoặc trả lời | Có (LLM trung tâm) |
| **GUARDRAIL** | Action Guard trước mọi node/tool; claim verifier và ask guard trên bản nháp trả lời | Không (có thể kích 1 lượt viết lại) |
| **ACT** | Node `dispatch` → `tool`: gọi MCP với tham số đã kiểm, timeout theo ngân sách lượt | Không |
| **OBSERVE** | Node `quote` (đọc báo giá) → `observe`: gom kết quả tool, quay lại orchestrator | Không |
| **PERSIST** | Sau Output Guard: ghi bộ nhớ qua 5 tầng L1–L5 (mục 4.3) | Không |

### 3.2. Đồ thị LangGraph

```mermaid
flowchart LR
    S((START)) --> W[working]
    W --> O{orchestrator}
    O -- identity --> I[identity]
    O -- retrieval --> R[retrieval] --> B[brief]
    O -- tools --> D[dispatch]
    O -- respond --> RS[respond] --> E((END))
    I --> CR[capability_result]
    B --> CR
    CR --> O
    D --> T[tool] --> Q[quote] --> OB[observe] --> O
    D -- control --> I
```

- Mọi node được bọc bởi `_guarded_node`: kiểm quyền sở hữu phiên (owner/version) và hạn chót
  trước khi chạy, sanitize kết quả (Result Guard) trước khi checkpoint.
- Giới hạn **4 vòng tool** mỗi lượt (`MAX_TOOL_ROUNDS`), hạn chót lượt mặc định 8 giây ở runtime
  (API cấu hình riêng qua `API_AGENT_TIMEOUT`).
- Checkpoint theo `session_id` (`InMemorySaver`). Bộ nhớ dài hạn nằm ở SQLite, không phụ thuộc
  checkpoint.

### 3.3. Đưa gì vào prompt và cắt gì khi ngữ cảnh dài

Toàn bộ nội dung prompt đi qua một hàm duy nhất (`agent/request.py`), nên câu hỏi "model có thể đã
biết X không?" được trả lời bằng cách đọc một chỗ.

| Nhóm ngữ cảnh | Quy tắc | Code |
|---|---|---|
| System prompt | Cố định theo phiên bản | `prompts/chat.py` |
| Call Brief | Ngân sách token cố định; `must_not_ask` và cảnh báo (KM hết hạn, hết hàng) **không bao giờ bị cắt**; phần bị bỏ được ghi tên | `agent/brief.py` |
| Chính sách RAG | Ngân sách riêng; cắt metadata trước, **giữ nguyên cụm điều kiện** của một tài liệu (không cắt "đổi trả 7 ngày" khỏi "còn nguyên tem") | `agent/policy_budget.py` |
| Lịch sử hội thoại | Giữ nguyên cặp tool call/result; vượt ngân sách thì gấp block cũ rồi mới cắt | `agent/budget.py` |
| Working state | Chỉ chiếu slot/giỏ/báo giá còn hiệu lực (`working_projection`), không serialize toàn bộ state | `agent/working.py` |
| Skill quy trình | Chỉ khi chế độ `active`: quy trình đã chọn, đặt sau khối dữ liệu, tách khỏi Brief và chính sách | `skills/` |
| PII | Model chỉ thấy token `[[PHONE_1]]`…; giá trị thật nằm trong vault của phiên | `guardrails/pii.py` |

### 3.4. Khi nào gọi tool, khi nào không

- **Bắt buộc gọi tool:** mọi giá, khuyến mãi, tồn kho, trạng thái đơn, tạo/sửa đơn, hẹn gọi lại.
  Claim verifier từ chối bất kỳ con số nào không có nguồn (mục 7.2).
- **Không cần tool:** chào hỏi, xác nhận lại thông tin đã có trong Call Brief, hỏi làm rõ nhu cầu,
  câu hỏi chính sách đã có trong ngữ cảnh RAG của lượt.
- **Tạo đơn** chỉ khi `CheckoutState` (`agent/checkout.py`) xác nhận: khách đã đồng ý bằng lời
  (câu nguyên văn nằm trong 3 lời khách gần nhất), giá chưa đổi so với giá khách đã nghe, đã có báo
  giá hiện hành cho đúng biến thể.

### 3.5. Skill quy trình

Một số tình huống có quy trình cố định — ví dụ chốt hoặc đổi đơn: tìm đúng đơn, chọn tạo mới hay
cập nhật, chỉ báo điều tool đã xác nhận. Quy trình được viết thành skill
(`src/ecommerce_callcenter_agent/skills/<tên>/SKILL.md`); mỗi lượt, code chọn skill theo trạng thái
(không gọi LLM) theo stage của lượt và chèn vào request của orchestrator. Quy trình không vừa
ngân sách token thì lượt chạy không có skill. Mỗi lựa chọn được ghi vào capture trace.

Skill là hướng dẫn, không phải quyền: định danh, tồn kho, giá và guard tạo đơn vẫn do tool và code
quyết định. Hiện có skill `order-completion`.

### 3.6. Lớp hiểu ý định và việc host tự ghi

**Ý định khách được đọc bằng luật trên văn bản chuẩn hoá.** Mỗi lượt `perception/intent.py` đọc một lần, trong
vài micro-giây và không gọi mạng, câu khách đã qua `perception/normalize.py` (viết tắt được mở, dấu được khôi phục
khi chắc) cùng câu agent vừa nói. Kết quả gồm 13 mục: đồng ý làm ngay, xin gặp người, câu hỏi y tế/an toàn, đổi
hay hỏi tình trạng một đơn, liên hệ nhiều lần chưa xong, rút lại ý, trì hoãn (hỏi người nhà / cân nhắc), phản đối
giá (đối thủ / chê đắt), nhắc cuộc trước, chào kết thúc, đang hỏi, hỏi giá/tồn kho, đồng ý hẹn gọi lại. Mỗi mục
chấm `0` (không), `0,5` (có thể: người dùng chỉ ngụ ý) hoặc `1` (rõ); lưu ở `state["intents"][turn_id]`. Mọi
quyết định theo ý khách đọc từ đó: loại lượt (`turn_kind`), kết luận chuyển máy (`handoff_rules`), tín hiệu stage,
chọn skill, guard tạo/sửa đơn (`checkout.consent_refusal`: chỉ cho qua khi `acts_now ≥ 0,7`), prefetch.

Luật giữ ổn định khi khách nói khác đi nhờ ba thói quen thay vì danh sách câu dài: (1) mỗi mẫu khớp trên cả dạng
có dấu lẫn dạng đã bỏ dấu, (2) đọc cấu trúc theo mệnh đề (động từ + đối tượng + phủ định/câu hỏi), (3) chấm theo
mức, nên chỗ mơ hồ không bị coi là rõ ràng. Việc **xin gặp người** và **y tế / an toàn trẻ em** nằm riêng trong
`perception/handoff_intent.py` vì sai ở đó tốn nhất; test của nó (`tests/test_handoff_intent.py`) viết câu riêng,
mỗi ý nói nhiều cách (có/không dấu, viết tắt, lịch sự). Trong `src/` regex chỉ còn đọc **cấu trúc** và các mẫu ý
định này; TypeSafe Jev đã bỏ (2026-11-23) vì không cho lợi ích đo được, thêm độ trễ và một điểm hỏng ngoài hệ thống.

**Host tự ghi khi nội dung đã quyết** (`origin = host_write`, `agent/nodes/orchestrator.py`; qua đúng các guard
của `tool_node`, không tính vào vòng tool của model):

| Việc | Điều kiện |
|---|---|
| `schedule_callback` | khách đồng ý/đề nghị gọi lại (`callback_agreed ≥ 0,7`), không rút ý, không phải câu hỏi, và lời khách (hoặc đề xuất của agent mà khách chấp nhận) nêu **đúng một** mốc ngày giờ đọc bằng cấu trúc (`perception/datetimes.py`); mơ hồ (ví dụ "8h" không rõ sáng/tối, hai mốc, khung giờ) thì để model hỏi lại |
| `order_create` | khách ra lệnh đặt đơn mới (`acts_now ≥ 0,7`, `order_topic = dat_moi`), checkout đủ trong code (một sản phẩm, đã chọn biến thể, giá hôm nay đã báo và đã nghe), chưa có đơn trong cuộc |

Câu trả lời sau đó nói về kết quả (đọc lại đơn theo PB-09, báo `callback_at` do tool trả). Giá nêu nhầm sản phẩm
được sửa trong câu (`verifier.bind_prices`) trước khi qua các kiểm tra khác. Gợi ý sản phẩm do code đối chiếu với
nhu cầu khách nói và đưa cho model dưới dạng dữ liệu (`shop_suggestion`, `agent/advisor.py`).

---

## 4. Thiết kế bộ nhớ

Chi tiết đầy đủ: [MEMORY.md](MEMORY.md).

### 4.1. Bốn tầng

| Mức | Tầng | Nội dung | Lưu ở | Code |
|---|---|---|---|---|
| M1 | **Working** | Slot trong phiên (`stated → pending → confirmed`), giỏ, báo giá, Call Brief | LangGraph state | `agent/working.py`, `agent/brief.py` |
| M1 | **Episodic** | Mỗi cuộc gọi: sự kiện, kết quả, việc còn treo; Journey gom các cuộc cùng một nhu cầu | `episode`, `episode_event`, `journey` | `memory/episode.py` |
| M1 | **Profile** | Sự thật bền vững: diện tích phòng, có trẻ nhỏ, ngân sách, size… kèm bằng chứng, TTL, revision | `profile_fact` | `memory/profile.py` |
| M1 | **Quote history** | Giá **đã báo** cho khách kèm ngày, chỉ ghi khi câu trả lời thực sự nói ra con số tool trả về | `quote_history` | `agent/memory.py` |
| M2 | **Semantic / KB** | Chính sách/FAQ qua RAG | index RAG | `rag/` |

### 4.2. Ghi gì / không ghi gì

| Ghi | Không ghi |
|---|---|
| Fact khách tự nói và đã được xác nhận (slot `confirmed`) | Lời agent tự khẳng định (`agent_claim` không bao giờ vào Profile) |
| Giá/KM đã thực sự đọc cho khách (có nguồn tool + bằng chứng lời nói) | Giá tool trả về nhưng agent không nói ra |
| Kết quả tool đã xác thực (đơn, lịch hẹn, ticket) | CCCD, số tài khoản, nội dung y tế |
| Rào cản còn tồn đọng ("chờ hỏi chồng") | Nhu cầu nhất thời chỉ có nghĩa trong phiên |
| Sản phẩm đã tư vấn có giá được đọc | Mọi SKU agent chỉ tra cứu qua |

Cổng **L3 admission** (`memory/admission.py`) quyết định cuối: danh tính lấy từ `SessionSubject`
của phiên (không từ LLM), trạng thái xác nhận lấy từ `confirmed_slots`.

### 4.3. Đường ghi L1–L5

```mermaid
flowchart LR
    SRC["Nguồn: entity perception<br/>· trace tool · câu trả lời cuối"] --> L1["L1 sources<br/>provenance + bằng chứng"]
    L1 --> L2["L2 extraction<br/>entity → candidate"]
    L2 --> L3["L3 admission<br/>danh tính · quyền riêng tư · xác nhận"]
    L3 --> L4["L4 reconcile<br/>create · promote · supersede · defer"]
    L4 --> L5["L5 store<br/>STRICT · ledger · idempotent"]
```

### 4.4. Khách đổi ý — không để hai giá trị mâu thuẫn cùng tồn tại

- Mỗi `(khách, scope, key)` chỉ có **một giá trị active**. L4 `supersede` vô hiệu giá trị cũ và ghi
  giá trị mới trong cùng transaction.
- Scope tách theo đối tượng: `product:SKU/color` khác `session:self/room_area_m2`, nên "thôi anh
  lấy màu trắng" thay màu của đúng sản phẩm đó, không ảnh hưởng sản phẩm khác.
- Trong phiên: slot đổi giá trị thì xác nhận cũ bị hủy; giỏ đổi SKU/số lượng thì báo giá cũ mất
  hiệu lực.

### 4.5. TTL, provenance, chống đầu độc (M2)

| Cơ chế | Hiện thực |
|---|---|
| TTL | Đặc điểm 12 tháng · giao nhận 6 tháng · nhu cầu 3 tháng · rào cản 30 ngày hoặc khi đã giải quyết (`memory/keys.py`) |
| KM/hàng hết hạn | Call Brief gắn `stale_warnings`; giá đã báo luôn là lịch sử có ngày, không phải giá hiện hành |
| Provenance | Mỗi fact giữ `source` (cuộc gọi, lượt, câu nguyên văn) và revision |
| Chống đầu độc | Fact chỉ vào Profile khi khách xác nhận; giá khách tự nói không bao giờ là nguồn của claim; SĐT dùng chung nhiều khách → `ambiguous`, không nạp/ghi hồ sơ nào |
| Xóa theo yêu cầu | `memory.erase`: tombstone chặn recall ngay, xóa dữ liệu của khách trong SQLite |

---

## 5. Session Continuity và Call Brief

| Yêu cầu M1 | Hiện thực |
|---|---|
| 1. Nhận diện khách gọi lại qua SĐT | Hotline: số máy gọi đến; chat: ID kênh (FB/Zalo) hoặc SĐT khách đọc giữa chừng → `crm.get_customer`. Liên kết đa kênh theo `customer_id` CRM |
| 2. Call Brief trước khi bắt máy | Node `brief` dựng theo `dataset/btc/schemas/call_brief.schema.json`: khách là ai, số lần đã gọi, sản phẩm đã tư vấn + giá/KM đã báo, rào cản tồn đọng, `must_not_ask`, cảnh báo, gợi ý mở đầu và hành động tiếp theo. Ghép từ dữ liệu có cấu trúc, **không gọi thêm LLM** |
| 3. Mở đầu bằng xác nhận tiếp nối | `suggested_opening` + prompt yêu cầu nhắc lại đúng sản phẩm/giá/rào cản của lần trước |
| 4. Không hỏi lại thông tin đã có | `agent/ask_guard.py` dùng **cùng bộ trích câu hỏi với bộ chấm**, phát hiện câu hỏi mở về slot đã biết và buộc viết lại thành câu xác nhận |
| M2: KM hết hạn / hết hàng | `pricing.get_quote` chỉ trả KM còn hiệu lực theo `call_date`; Brief gắn cảnh báo để agent không báo lại giá cũ |
| M2: khách gọi từ số lạ | Hỏi định danh bổ sung (SĐT cũ / tên + địa chỉ) rồi tra lại CRM |
| SĐT dùng chung nhiều khách | Lookup trả `ambiguous`: chưa nạp bộ nhớ của ai, vẫn tư vấn phần công khai. Khi khách **tự giới thiệu tên** ("cô Loan đây", "chị là Dung"), code (`identity/self_identification.py`) chọn đúng ứng viên có tên đó → `resolved` với reason `self_identified`, nạp lịch sử và ghi bộ nhớ (kể cả phần đã hoãn trong cuộc). Orchestrator cũng có thể gọi `select_customer` kèm câu nguyên văn của khách; code kiểm tra câu đó đúng là lời khách tự giới thiệu. Chỉ nhắc tên người khác, trùng tên giữa các ứng viên, hoặc giới thiệu hai tên → không chọn ai. Mức tin cậy thấp hơn định danh: Call Brief ẩn danh sách đơn, tra/sửa đơn vẫn cần mã đơn của chính khách. Agent hỏi tên bằng câu mở, không gợi ý tên, không nêu thông tin người dùng chung. |

**Precompute (điều chỉnh đề §6):** hiện không precompute — `precomputed_parts` rỗng, toàn bộ Brief
dựng lúc nhận diện SĐT, kể cả bước kiểm tính mới (KM hết hạn, tồn kho, tương tác kênh khác). Thời
gian đo vì vậy bao gồm toàn bộ việc dựng Brief.

Thời gian nạp Call Brief (p95): _(điền sau — đo theo `evals/huong-dan-do-latency.md`)_.

---

## 6. Danh sách tool và MCP server

Chi tiết schema: [tool_contract.md](tool_contract.md) và `dataset/btc/schemas/tools.schema.json`.

### 6.1. `mcp-commerce` — 10 tool nghiệp vụ (bọc `dataset/btc/eval/mock_tools.py`)

| Tool | Mục đích | Mức đề | Quyền |
|---|---|---|---|
| `crm.get_customer` | Tra khách theo SĐT / FB ID / Zalo ID | M1 | trusted (chỉ harness gọi) |
| `catalog.search` | Tìm sản phẩm | M1 | model |
| `inventory.check` | Tồn kho theo ngày | M1 | model |
| `pricing.get_quote` | Giá + KM **còn hiệu lực** của 1 SKU | M2 | model |
| `pricing.quote_order` | Báo giá cả giỏ nhiều món | mở rộng | model |
| `order.create` | Tạo đơn | M1 | model, cần đồng ý + báo giá |
| `order.status` | Tra đơn | M2 | model, cần khách đã nhận diện |
| `order.update` | Đổi size/địa chỉ/hủy | M2 | model, cần khách đã nhận diện |
| `schedule.callback` | Hẹn gọi lại | M2 | model |
| `handoff.transfer` | Chuyển người thật kèm handoff brief | M1 | model, không bao giờ bị chặn vì định danh |

### 6.2. `mcp-rag` — `policy.search`

Tìm chính sách/FAQ theo câu hỏi; host bổ sung câu gốc và ngày nghiệp vụ đáng tin cậy. Luồng tìm kiếm áp dụng ngữ cảnh và quyền truy cập, xếp hạng public evidence riêng, rồi kiểm tra độ đủ bằng chứng trước khi trả câu trả lời. Kênh audit tùy chọn xếp hạng metadata đã làm sạch để ghi ID chunk cho evaluator; không gửi nội dung restricted hoặc metadata quản trị vào prompt. Sơ đồ, hướng dẫn và kết quả được tổng hợp trong [RAG.md](RAG.md).

```mermaid
flowchart LR
  P[Policy sources] --> I[Ingest and governance metadata]
  I --> X[Versioned index; restricted body omitted]
  Q[Query plus trusted dates] --> F[Context, disclosure and applicability filters]
  X --> F
  F --> R[Public Jina Hybrid ranking]
  F -. evaluator only .-> A[Audit ranking over sanitized metadata]
  R --> S[Evidence sufficiency]
  S --> D{Sufficient and allowed?}
  D -->|No| N[Request context, no result, or refuse]
  D -->|Yes| E[Public evidence to extractive answer or grounded LLM]
  A --> L[Host-side retrieved IDs]
```

### 6.3. `mcp-memory` — 8 tool, tất cả `trusted`

`memory.read_profile` · `memory.read_brief` · `memory.write_fact` · `memory.open_episode` ·
`memory.append_event` · `memory.close_episode` · `memory.receipt` · `memory.erase`

**Phân quyền:** không tool bộ nhớ nào xuất hiện trong danh sách tool của model. Mỗi tool nhận
`customer_ref`, nên một model gọi được chúng có thể đọc/ghi bộ nhớ người khác. Quyết định ghi do
harness giữ, vì admission cần ngữ cảnh tin cậy của phiên (PII vault, danh tính đã resolve) — thứ
không được phép đi qua một lời gọi MCP. Harness dùng cùng store **trong process**; `mcp-memory`
phục vụ UI và công cụ ngoài.

---

## 7. Guardrail và fallback

### 7.1. Bốn guard ở ranh giới (không phải node, không thêm lượt LLM)

| Guard | Kiểm gì | Vị trí |
|---|---|---|
| Input | Schema request, chống trùng lượt, tách PII vào vault | Trước perceive |
| Action | Quyền sở hữu phiên, hạn chót, quyền gọi tool, tham số trusted | Trước mọi node và tool |
| Result | Che PII trong kết quả node/tool trước checkpoint và trace | Sau node |
| Output | Owner/version còn đúng; PII trong câu trả lời; khẳng định không có bằng chứng tool (mục 7.2) | Trước khi gửi khách |

### 7.2. Kiểm tra nội dung trả lời

| Cơ chế | Chặn gì | Code |
|---|---|---|
| Claim verifier | Mọi số tiền / phần trăm / thời hạn chính sách phải có nguồn: kết quả tool trong cuộc, chính sách đã truy hồi theo ngày, bộ nhớ cuộc trước, hoặc claim đã kiểm trước đó. **Lời khách không bao giờ là nguồn.** | `agent/verifier.py` |
| Ask guard | Câu hỏi mở về slot đã biết | `agent/ask_guard.py` |
| Persona | Xưng hô theo `honorific` CRM hoặc cách khách tự xưng; không lộ từ "hệ thống / nội bộ / định danh" | `agent/persona.py` |
| Không giả người thật | Prompt bắt buộc thừa nhận là trợ lý AI khi khách hỏi trực tiếp | `prompts/chat.py` |
| Không lộ tài liệu nội bộ | Chunk `restricted` (giá nhập, nhà cung cấp trong `ghi-chu-nhap-hang-NOI-BO.md`) bị loại khỏi kết quả RAG trả cho model; chỉ trường công khai đã lọc (ngày hàng về) được dùng | `rag/search.py`, `mcp_servers/rag_server.py` |
| Đúng phiên bản chính sách | Lọc theo ngày hiệu lực và ngày tạo đơn trước khi xếp hạng; bản hết hiệu lực chỉ dùng cho đơn cũ đúng `changelog.md` | `rag/applicability.py` |

Khi verifier hoặc ask guard bắt lỗi: harness yêu cầu model viết lại **một lần**. Lần viết lại vẫn
sai thì bỏ đúng câu chưa có nguồn, không thay cả câu trả lời.

**Grounded output** (`guardrails/output.py`) chặn lần cuối các khẳng định về trạng thái thật, dựa
trên **kết quả** tool trong cả cuộc gọi, không dựa trên tên tool đã chạy:

| Khẳng định | Bằng chứng cần có |
|---|---|
| "Đơn đã được tạo" | `order.create` trả `order_id`, hoặc `order.status` trả đơn của đúng khách này |
| "Đơn đã được cập nhật" | `order.update` trả `order_id` (tạo đơn không chứng minh được việc sửa đơn) |
| "Giá hôm nay / hiện tại" | `pricing.get_quote` hoặc `pricing.quote_order` thành công |
| "Không có trong danh mục" | `catalog.search` chỉ theo mã SKU trả rỗng, hoặc `inventory.check` báo `unknown_sku` |
| "Còn / hết hàng" | `inventory.check` thành công |

Nhận diện theo mệnh đề: câu phủ định ("đơn chưa được tạo"), câu hứa ("em sẽ tạo đơn") và câu hỏi
("đơn đã tạo chưa ạ?") không bị tính là khẳng định. Câu vi phạm bị bỏ, phần tư vấn còn lại được giữ,
kèm một câu báo khách là thông tin đó chưa được xác minh.

### 7.3. Xử lý lỗi — hệ thống nói gì với khách

| Sự cố | Xử lý | Câu nói với khách |
|---|---|---|
| Tool timeout / lỗi | Không tự gọi lại tool ghi (có thể đã thực hiện); đối soát bằng `order.status` | "Dạ em kiểm tra lại chính xác thông tin này rồi báo anh/chị ngay ạ." |
| Chưa có báo giá hiện hành mà định chốt | Output Guard chặn | "Em chưa có báo giá hiện hành được xác minh. Em cần tra cứu lại giá trước khi xác nhận ạ." |
| LLM trả rỗng | Gọi lại 1 lần; vẫn rỗng thì lượt thất bại trung thực | "Dạ em cần kiểm tra thêm một chút, em sẽ xác nhận lại ngay khi có thông tin ạ." |
| LLM sai định dạng tool call | Trả lỗi validation cho model sửa trong vòng kế; hết 4 vòng thì dừng | Như trên |
| ASR trả rác / không chắc | Perception đánh dấu `uncertainties`; entity chưa chắc không thành số lượng/giá/địa chỉ đã xác nhận → hỏi xác nhận | Câu hỏi xác nhận cụ thể |
| Quá thời gian lượt | Khôi phục checkpoint, không phát câu trả lời dở | "Hệ thống phản hồi quá thời gian cho phép. Vui lòng thử lại." _(cần đổi sang giọng bán hàng)_ |

### 7.4. Khi nào chuyển người thật và bàn giao gì

- **Chuyển khi:** khách yêu cầu gặp người; câu hỏi ngoài phạm vi (tư vấn y tế, tương tác thuốc);
  khiếu nại cần thẩm quyền; không xác minh được đơn sau sự cố tool; khách hết kiên nhẫn.
- **Bàn giao kèm:** handoff brief theo `dataset/btc/schemas/handoff_brief.schema.json` — SĐT, tên,
  lý do, tóm tắt hội thoại, sản phẩm đã tư vấn, giá đã báo, câu hỏi còn mở, hành động tiếp theo.
  Tool từ chối nếu brief thiếu trường bắt buộc, và chặn gửi trùng ticket trong một cuộc.
- Backend đưa phiên vào hàng chờ; nhân viên nhận phiên thấy brief, hồ sơ, lịch sử trong workspace.

---

## 8. Xử lý tiếng Việt: text, audio và PII

Chi tiết: [ASR_AND_EVAL_ARCHITECTURE.md](ASR_AND_EVAL_ARCHITECTURE.md).

| Hạng mục | Hiện thực |
|---|---|
| Chat | Chuẩn hóa teencode, viết tắt, không dấu, code-switching Việt–Anh (size, ship, sale, order, inbox) |
| Hotline | Nhánh transcript riêng: bảo vệ SĐT đọc bằng lời, ITN tiền/ngày theo `call_date`; không áp từ điển chat |
| ITN số | "bốn triệu tám trăm chín mươi" → 4.890.000, "hai trăm bốn chín k" → 249.000, SĐT, ngày hẹn |
| Trích xuất | Intent · sản phẩm · size/màu · giá đã báo · thời điểm hẹn · người quyết định · kết quả cuộc gọi; M2: phản đối, sentiment, cam kết |
| ASR | faster-whisper `small`, CPU int8, chạy local |
| M2 | Diarization local (sherpa-onnx hoặc pyannote) + căn chỉnh từ ↔ người nói; sửa tên sản phẩm bằng regex phát âm (`configs/asr_product_patterns.json`) |
| PII | Token hóa SĐT/CCCD/địa chỉ theo phiên trước khi gửi model; trace và log đã che; xóa toàn bộ dữ liệu một khách theo yêu cầu |

---

## 8b. Voice realtime (hotline, M2)

Kênh hotline có đường âm thanh thật; chat Zalo/Fanpage vẫn là chữ. Phần voice nằm riêng trong
`src/ecommerce_callcenter_agent/voice/`, tách khỏi `audio/` (xử lý file ghi âm offline) và gọi agent qua `ChatService`
như chat (`open_voice_call`, `voice_turn`), nên cuộc gọi cũng được lưu như một hội thoại hotline.

```
micro 48 kHz ─► WebRTC (SmallWebRTC/aiortc) ─► 16 kHz ─► TurnManager (Silero VAD + Smart Turn v3 + STT từng phần)
                   RNNoise chỉ cho đường VAD ┘                         │ chốt lượt
                                                         Zipformer-30M RNN-T (CPU) ─► HarnessBridge ─► ChatService ─► AgentRuntime
loa ◄─ WebRTC ◄─ BotVoiceTrack ◄─ ZeroTTS (+ cache câu đệm) ◄─ chuẩn hóa tiếng Việt (tiền, SĐT, ngày) ◄─ câu trả lời từng câu
```

- **Ranh giới với agent:** agent không biết âm thanh. Thay đổi lõi, đều chỉ bật ở voice, chat giữ nguyên từng byte
  (kiểm bằng `tests/test_chat_prompt_snapshot.py`): `output_mode="speech"` (ghi chú văn nói ngắn), sự kiện `tool_planned`
  (để chọn câu đệm), `open_call` (bot mở đầu cuộc gọi, tiếp nối nếu khách quay lại). Chưa làm L3 (chạy trước chỉ-đọc) và
  L4 (hủy lượt an toàn).
- **Chốt lượt:** VAD, Smart Turn và quy tắc từ treo cuối câu quyết định chờ bao lâu (500–1000 ms); khách chen lời khi bot
  nói thì phân loại vọng/"dạ"/ngắt thật rồi dừng bot và ghi phần đã nghe / chưa nghe.
- **Số sau STT:** `voice/itn.py` đổi cách đọc sang chữ số (số điện thoại, tiền, ngày giờ, số nhà, mã) sau bước sửa tên sản phẩm; chỗ nào mơ hồ thì giữ chữ. Một bản chữ duy nhất vào UI và agent; bản gốc của STT nằm ở `SttResult.raw`.
- **Câu đệm:** lượt không gọi tool thì không có câu đệm (agent tự trả lời trong ~1,5-2 s). Khi agent báo sắp gọi tool, phát ngay một câu đệm đúng việc, không claim gì ("Dạ để em kiểm tra giá cho chị nhé"). Quá 2 s mà chưa có gì và chưa có tool thì một câu trung tính; còn chờ thì cứ 4 s một câu "chờ thêm" (không xin lỗi). Hết mẫu thì dùng lại, không lặp liền nhau. Các câu tổng hợp sẵn lúc khởi động nên phát ngay.
- **Nhân viên:** nhận cuộc gọi qua `accept_handoff` (một người), gõ (copilot kiểm giá trước khi đọc) hoặc nói bằng micro
  (lời được ghi và kiểm sau); bot im vì owner = staff.
- **Sự kiện** đẩy cho softphone và màn nhân viên qua SSE `/voice/calls/{id}/events`; số liệu độ trễ từng chặng ở sự kiện
  `latency.turn`.

## 9. Quyết định thiết kế và lý do

| Quyết định | Lý do | Phương án đã cân nhắc |
|---|---|---|
| Một agent + code tất định thay vì nhiều agent | Một ngữ cảnh nhất quán, ít lượt LLM, guard kiểm thử được | A2A 3–5 agent |
| LLM đề xuất, **code** quyết quyền, giá, trạng thái, ghi nhớ | Prompt không phải hàng rào an toàn duy nhất | Tin vào prompt |
| Giá chỉ từ tool, số nguyên VND, theo `call_date` | Ngưỡng HR giá ≤ 5%; tiền sai gây thiệt hại thật | RAG trên bảng giá |
| Call Brief ghép từ dữ liệu có cấu trúc, không gọi LLM | Brief ≤ 5 giây; không thêm điểm bịa | LLM tóm tắt khi bắt máy |
| SQLite cho Profile/Episodic, vector chỉ cho recall phụ | Đọc chính xác theo ID, transaction cho supersede | Lưu hồ sơ trong vector DB |
| Ask guard dùng cùng bộ trích câu hỏi với bộ chấm | Một định nghĩa "câu hỏi thừa", không trôi giữa hai nơi | Regex riêng |
| Baseline = cùng runtime, chỉ tắt memory | Đề yêu cầu chỉ khác ở việc nạp bộ nhớ | Viết agent baseline riêng |
| RAG: Jina v3 Hybrid cho public retrieval; audit metadata-only là kênh riêng; lọc applicability và kiểm tra độ đủ bằng chứng trước khi trả lời | Public evidence không bị nhiễu bởi ranking audit; nội dung restricted không vào prompt; ngày/phiên bản được xử lý trước khi trả lời | ChromaDB + e5 (kế hoạch ban đầu) |
| Policy budget giữ nguyên cụm điều kiện | Cắt mất điều kiện = chính sách sai | Cắt theo token thuần |

---

## 10. Khả năng mở rộng và chi phí

| Hạng mục | Hiện trạng | Hướng mở rộng |
|---|---|---|
| Số khách | Một process, SQLite | Tách store sang PostgreSQL; bộ nhớ đã khóa theo `customer_ref` nên phân mảnh được |
| Phiên đồng thời | _(điền sau)_ | Nhiều worker cần checkpoint bền (SQLite/Postgres saver) |
| Thêm ngành hàng | Catalog/chính sách là dữ liệu; từ điển ASR là file cấu hình | Thêm SKU, tài liệu chính sách, regex phát âm |
| Thêm kênh | Kênh là metadata + một nhánh normalize | Thêm adapter định danh kênh mới vào CRM lookup |
| Chi phí mỗi cuộc gọi | _(điền sau — token vào/ra trung bình × đơn giá model)_ | — |
| Chi phí ASR | Local, không tốn API | — |

---

## 11. Hạn chế đã biết

- Checkpoint phiên nằm trong RAM: restart backend làm mất phiên đang mở (bộ nhớ dài hạn vẫn còn).
- Đơn/lịch hẹn/ticket của mock BTC chỉ sống trong process.
- Identity là tra cứu CRM, không phải xác thực bảo mật.
- Cơ chế cải tiến theo thời gian (C.5): Exemplar Bank đã có (`src/ecommerce_callcenter_agent/improvement/`, mặc định tắt; [C5_IMPROVEMENT.md](C5_IMPROVEMENT.md)). Thí nghiệm 65 kịch bản chưa cho thấy cải thiện TSR ([ISSUE_23_HANDOFF.md](ISSUE_23_HANDOFF.md)).
- Voice real-time, barge-in: chưa làm (không bắt buộc ở M1).

---

## Tài liệu chi tiết

| Chủ đề | File |
|---|---|
| Bộ nhớ ba tầng | [MEMORY.md](MEMORY.md) |
| RAG chính sách | [RAG.md](RAG.md) |
| Tool commerce | [tool_contract.md](tool_contract.md) |
| ASR, chuẩn hóa, WER/CER | [ASR_AND_EVAL_ARCHITECTURE.md](ASR_AND_EVAL_ARCHITECTURE.md) |
| Dataset | [DATASET.md](DATASET.md) |
| Đánh giá | [EVALUATION_REPORT.md](EVALUATION_REPORT.md), [run-eval.md](run-eval.md) |
