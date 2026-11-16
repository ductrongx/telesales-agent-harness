# Memory — ba tầng

> Memory core do Lan (@nttuyetlan) bàn giao; đã nối vào runtime, API, CLI và eval.
> Các số đo/test count trong những mục lịch sử bên dưới không phải kết quả nghiệm thu
> của checkout hiện tại. Cấu hình semantic và worker: [mục Mem0](#mem0--tích-hợp-với-memory-nghiệp-vụ).

| Tầng | Trạng thái |
|---|---|
| **Working** — trong phiên: slot, cart, quote, call brief | đã triển khai (§2) |
| **Profile** — fact bền xuyên phiên: evidence, TTL, revision | đã triển khai (§4, §6) |
| **Episodic** — phiên, sự kiện, kết quả, journey | đã triển khai, **journey đã nối vào runtime** (§9.4) |
| **Promotion** — Working → dài hạn | đã triển khai (§2.4) |
| **Recall** — dài hạn → Working của phiên mới | đã triển khai (§5) |

| | |
|---|---|
| Code | 14 bảng, 5 tầng ghi, 8 MCP tool, 13 node graph, **816 test pass** |
| Tích hợp | nhớ qua restart; 12/12 kịch bản nghiệm thu có test chạy được (§10.1) |
| Đo lường | **đã chạy** — CCR **0 % → ~35 %** (7.4/21) trên 7 sample BTC (§9) |
| Nghiệm thu tay | **chờ chủ dự án** tự chat (`docs/archive/MEMORY_TERMINAL_UAT.md`) |
| Duyệt | **chưa** — mentor chưa review, chưa push |

**Đọc §0 trước** nếu chỉ có vài phút: toàn bộ pipeline, từng khâu giải quyết được gì, và nghẽn
còn lại nằm ở đâu cùng owner của nó.

### Luồng tích hợp hiện tại

- Facebook (`chat_fanpage`), Zalo (`zalo_oa`) và các kênh text dùng normalize chat/teencode.
- Hotline nhận transcript, bảo vệ cả số điện thoại đọc bằng lời trong PII vault của phiên,
  rồi normalize tiền/ngày qua nhánh audio ITN. Không áp từ điển chat lên hotline.
- Eval Agent đọc text BTC có sẵn; `customer_turns_asr` được ưu tiên khi có.
  Không chạy Whisper/ASR hoặc diarization trong eval Agent.
- Sau identity đã resolve, retrieval nạp Profile/Episodic và semantic nếu được bật,
  tạo Compact Call Brief rồi mới đưa vào reasoning. Sau output guard mới ghi memory.
- API dùng `API_MEMORY_DB`; CLI dùng `--memory-db`; thiếu DB nghĩa là memory dài hạn
  chưa bật. `full` trong eval luôn có DB riêng, `baseline_no_memory` không có memory.
- API, CLI, chat terminal và eval cùng dùng `MemoryServices.with_mem0`.
  `SUDO_MEM0_RUNTIME=1` bật semantic; worker dùng cùng transport local/HTTP.
- Xóa khách chặn recall ngay bằng tombstone, scrub payload outbox và giữ remote refs
  để retry nếu Mem0 không xác nhận xóa. Kết quả xóa báo riêng trạng thái semantic.


---

## 0. Tổng kết pipeline — đang làm gì, xong gì, nghẽn ở đâu

### 0.1. Toàn bộ đường đi của một mẩu ký ức

```mermaid
flowchart TB
    SAY["Khách nói · Agent báo giá · Tool trả kết quả"]

    subgraph IN["NGUỒN VÀO"]
        PERC["perceive<br/>entity + source_text nguyên văn"]
        TOOLC["tool_calls<br/>trace: name · args · result"]
        REPLY["final_response<br/>câu agent thực sự nói"]
    end

    subgraph WK["WORKING — trong phiên, mất khi restart"]
        SLOT["working_slots<br/>stated → pending → confirmed"]
        CART["cart + quote_snapshot"]
        SUM["call_brief<br/>bộ nhớ khách đã nén"]
        PROJ["working_projection<br/>cái model được thấy"]
    end

    subgraph WR["GHI — L1..L5, một engine duy nhất"]
        L1["L1 sources<br/>provenance + bằng chứng"]
        L2["L2 extraction<br/>entity → candidate"]
        L3["L3 admission<br/>danh tính · quyền riêng tư · xác nhận"]
        L4["L4 reconcile<br/>create · promote · supersede · defer"]
        L5["L5 store<br/>STRICT · ledger · idempotent"]
    end

    subgraph LT["DÀI HẠN — SQLite"]
        PF["profile_fact<br/>TTL · revision · evidence"]
        EP["episode · episode_event"]
        QH["quote_history<br/>giá ĐÃ BÁO + bằng chứng đã nói"]
        JR["journey · journey_episode"]
    end

    RC["RecallEngine<br/>profile_view · quoted_facts<br/>episodes · journeys · call_brief"]

    SAY --> PERC & TOOLC & REPLY
    PERC --> SLOT
    SLOT --> CART
    SLOT --> PROJ
    CART --> PROJ
    PERC --> L2
    TOOLC --> L2
    REPLY -- "có nói ra con số?" --> L2
    L1 --> L2 --> L3 --> L4 --> L5
    SLOT -. "chỉ confirmed" .-> L3
    L5 --> PF & EP & QH & JR
    PF & EP & QH & JR --> RC
    RC --> SLOT
    PROJ --> LLM["prompt gửi model"]
    SUM --> LLM
    RC --> LLM
```

### 0.2. Từng khâu: làm gì · giải quyết được gì · còn vấn đề gì

| Khâu | Đang làm gì | Giải quyết được | Còn vấn đề |
|---|---|---|---|
| **Nguồn vào** | Nhận entity từ perception, trace tool, và câu trả lời cuối | Một entity sai chỉ mất **một field**, không đổ cả lượt | **10 khoá** perception không gọi tên (§12.3) → không tới được memory |
| **Working slot** | `stated → pending → confirmed`, mọi nâng cấp do **code** quyết, kèm evidence | Không nhãn nào do LLM gán; khách đổi ý không để lại hai giá trị | — |
| **Scope** | `product:SKU/color` vs `session:self/room_area_m2` | Lựa chọn về SKU cũ **không** áp sang SKU mới | Khoá product mà chưa chốt SKU thì **không ghi** — có chủ ý |
| **Cart + quote** | Chỉ sản phẩm `confirmed` vào giỏ; hiệu lực quote **tính lại mỗi lần đọc** | Quote cũ không bao giờ thành giá hiện hành — cả trong projection **và** trong lịch sử ToolMessage | — |
| **Summary + budget** | Gấp block cũ **rồi mới** cắt; mọi con số trong summary phải có trong nguồn | Hội thoại dài không mất pending/confirmed, không cắt lẻ cặp tool | — |
| **L3 admission** | Danh tính chỉ từ `SessionSubject`; `confirmed` chỉ từ `confirmed_slots` | Candidate **không có** trường `customer_ref` → không thể gán sai khách | — |
| **L4 reconcile** | create · promote · supersede · defer · no-op | Giá trị cụ thể **không** bị lời nhắc mơ hồ đẩy mất (PR-14) | Luật chỉ áp cho **một** khoá `need.product_interest` |
| **Promotion** | `confirmed_slots` → `SessionSubject` → admission | Xác nhận đến **muộn một lượt** vẫn lên được Profile | `agent_claim` **không bao giờ** vào Profile — chủ ý |
| **Quote ingestion** | Chỉ ghi khi câu trả lời **thực sự nêu** con số tool trả về | CCR từ ~3.5/21 lên ~7.4/21 | `variant_sku` chờ `order.create` |
| **Journey** | Gắn các cuộc cùng `need_scope` = SKU **tool đã xác thực** | Hai cuộc một nhu cầu → một journey; hai nhu cầu → không gộp | Không tới được `ordered` / `callback_scheduled` (thiếu tool) |
| **Recall** | `profile_view` + `quoted_facts` + episodes + journeys + brief | Quote history vào được `facts_used` — nửa còn lại của PR-11 | — |
| **Prompt** | Nhận projection đã lọc + `retrieval_context` | — | **`prompts/chat.py` không có một dòng nào dạy agent dùng `must_not_ask`** |

### 0.3. Nghẽn thật, đã định lượng

21 kỳ vọng `must_carry_over` trên 7 kịch bản công khai. **7–8 được ghi nhận**; 14 còn lại chia bốn nhóm (§9.5):

| Nhóm | Số | Owner | Sửa được bằng |
|---|---|---|---|
| Bộ nhớ **đã đưa vào context, agent không nói ra** | **4** | Prompt/Respond | Hai câu trong `prompts/chat.py` — **~19 điểm CCR** |
| Prompt không gọi tên slot | 3 | Perception | Few-shot cho đúng slot được chấm; thêm tên **đã đo là làm tệ hơn** |
| Prompt có dạy mà không entity nào được phát | 3 | Perception | Thường vì **agent** mới là người nêu giá trị |
| Giá trị của ta, cần đường tool | 3 | Memory | Mẫu PR-11, phần chưa phủ |
| Chỉ từ tool mà **không có tool** | 1 | Commerce | `order.create` |

**Nghẽn lớn nhất không nằm ở memory.** 4/21 đã sẵn trong prompt mà không được dùng, và 1 mục bị chặn vì thiếu tool.

### 0.4. Ranh giới đã chạm — soát ngày 2026-11-04

| | File | Dòng | |
|---|---|---|---|
| Memory thuần | 18 | ~4 700 | `memory/` · `scripts/` · `docs/` · test memory |
| `agent/` — Working memory | 10 | ~1 300 | Working **là** một tầng memory nhưng sống trong `agent/` |
| Ngoài phạm vi, **đã được duyệt** | 2 | 103 | `perception/extract.py` + test |
| Ngoài phạm vi, **bắt buộc để đúng** | 5 | 26 | xem dưới |
| `prompts/` | **0** | **0** | Không chạm dòng nào |

Năm file nhỏ bắt buộc, và hậu quả nếu hoàn nguyên:

| File | Dòng | Bỏ đi thì |
|---|---|---|
| `identity/context.py` | 9 | `working_slots` · `call_brief` **sống sót qua đổi người** → rò rỉ |
| `guardrails/result.py` | 6 | Giá trị slot vào checkpoint **chưa mask PII** |
| `evaluation/runner.py` | 9 | Quote history **vô hình** với `facts_used` |
| `tests/test_evidence_sanitation.py` | 8 | Chạy benchmark xong là guard PII **đỏ** |
| `.gitignore` | 3 | Trace + SQLite benchmark **bị commit** kèm SĐT seed |

Trong `agent/`, ba file thuộc task harness — `harness.py` (16), `nodes/orchestrator.py` (17), `runtime.py` (3) — tổng **36 dòng, toàn bộ là nối dây**, không đổi logic điều phối.

### 0.5. Bất biến đã kiểm bằng máy

| Kiểm | Kết quả |
|---|---|
| Toàn bộ test (`unittest discover`) | **816 PASS** |
| `PRAGMA integrity_check` · `foreign_key_check` | ok · ok |
| Hai hàng active cùng `(khách, khoá)` | **không có** — partial unique index |
| 24 state group × 4 chỗ bắt buộc (state · init · mask · reset) | **không thiếu chỗ nào** |
| Ma trận nghiệm thu E01–E12 | **12/12** có test chạy được (§10.1) |

---

## 1. Ba tầng bộ nhớ

Working **là một tầng của memory**, không phải phần phụ của agent. Nó khác hai tầng kia ở
**độ bền**, không ở nội dung: cùng một giá trị `color = trắng` nằm ở Working khi còn là lựa
chọn của phiên này, và ở Profile khi đã thành sự thật về người đó.

```mermaid
flowchart TB
    subgraph W["WORKING — trong phiên, mất khi restart"]
        SLOT["working_slots<br/>stated · pending · confirmed"]
        CART["cart + quote_snapshot"]
        SUM["call_brief<br/>bộ nhớ khách đã nén"]
        PROJ["working_projection<br/>cái model được thấy"]
        SLOT --> PROJ
        CART --> PROJ
    end
    subgraph L["DÀI HẠN — SQLite, sống qua restart"]
        PROF["profile_fact<br/>evidence · TTL · revision"]
        EPI["episode · episode_event<br/>journey"]
    end
    SLOT -. "PROMOTION<br/>chỉ confirmed" .-> PROF
    CART -. "lookup, không phải số" .-> EPI
    PROF -. "RECALL<br/>brief đầu phiên" .-> SLOT
    EPI -. RECALL .-> SLOT
    PROJ --> LLM["LLM"]
    SUM --> LLM
```

**Hai cầu nối là chỗ dễ sai nhất**, và cả hai đều một chiều:

| Cầu | Luật |
|---|---|
| **Promotion** | Registry/admission cho phép lưu lời khách dưới nhãn `stated`; bằng chứng Working mới nâng thành `confirmed`. Giá đã báo chỉ nằm ở quote history, không thành sở thích Profile. |
| **Recall** | Trả fact kèm trạng thái và giá lịch sử kèm ngày/nhãn không hiện hành; giá, tồn kho và khuyến mãi hiện tại vẫn phải gọi tool. |

Và một ranh giới nữa: `call_brief` **không phải bằng chứng**. Nó nhắc lại điều đã xảy ra, kèm
ngày; thứ ghi vào Profile/Episodic vẫn phải từ phát biểu gốc hoặc sự kiện tool, và giá hiện
hành vẫn phải hỏi pricing tool.

---

## 2. Working memory

Bốn nhóm state trên LangGraph `InMemorySaver`, `thread_id = session_id`. Không có database
riêng: vòng đời của tầng này là một phiên.

| File | Dòng | Việc |
|---|---|---|
| [`agent/working.py`](../src/ecommerce_callcenter_agent/agent/working.py) | 477 | Slot, cart, hiệu lực quote, và projection model được thấy |
| [`agent/budget.py`](../src/ecommerce_callcenter_agent/agent/budget.py) | 180 | Gom block, cắt lịch sử theo ngân sách, giữ lại giá cũ |
| [`agent/nodes/working.py`](../src/ecommerce_callcenter_agent/agent/nodes/working.py) | 24 | `working_node` (slot+cart) và `quote_node` (chụp quote) |
| [`agent/brief.py`](../src/ecommerce_callcenter_agent/agent/brief.py) | 170 | Nén profile/episodic/commerce thành Compact Call Brief trong ngân sách |
| [`agent/nodes/brief.py`](../src/ecommerce_callcenter_agent/agent/nodes/brief.py) | 21 | Chạy brief một lần mỗi lượt, ngay sau retrieval |

### 2.1. Ba trạng thái, và không nhãn nào do LLM gán

| Trạng thái | Nghĩa | Đủ để |
|---|---|---|
| `stated` | khách có nhắc | không hỏi mở lại |
| `pending` | agent đã đưa giá trị vào câu hỏi đóng | chờ trả lời |
| `confirmed` | khách đã đáp, **hoặc** tự nêu như một quyết định | hành động, và đi lên Profile |

Prompt của perception nói thẳng một entity **không phải** một xác nhận. Nên mọi lần nâng cấp
do **code quyết định dựa trên văn bản**, và đoạn văn bản quyết định được lưu vào `evidence`.
Ba chốt chặn, mỗi chốt một lỗi thật:

- **Câu hỏi không phải câu trả lời.** *"Giá vẫn như hôm trước đúng không?"* chứa đúng từ `đúng`
  và nghĩa ngược lại.
- **Một "đúng rồi" không chốt được hai câu hỏi.** Đang mở ≥ 2 pending thì không nâng cấp cái
  nào: hỏi lại tốn một câu, chốt bừa tốn niềm tin.
- **Từ chối thì xoá, không hạ cấp.** Để lại `stated` là vừa giữ giá trị khách đã phủ nhận,
  vừa cấm agent hỏi lại nó.

### 2.2. Scope — `color` không phải sự thật về người

`slot_ref` dạng `scope/name`: `product:SKU-AP-X/color`, `session:self/room_area_m2`. Khoá
thuộc sản phẩm mà hội thoại chưa chốt SKU thì **không ghi vào đâu cả** — projection báo
`needs_product_before_recording` để agent hỏi là sản phẩm nào. Đoán SKU chính là lỗi
carry-over mà scope sinh ra để chặn.

### 2.3. Cart và quote — quote là *bằng chứng*, không phải giá

Cart chỉ nhận sản phẩm đã `confirmed`: *"cho chị xem máy X"* là đang xem, *"chị lấy máy X"* là
chọn. Hiệu lực của quote **được tính lại mỗi lần đọc**, không lưu — nên không thể lệch với
cart:

| | |
|---|---|
| `quoted_on != call_date` | `stale` · *quoted_on_another_business_date* |
| `cart_snapshot != cart` | `stale` · *cart_changed* |

**Quote `stale` không mang con số nào.** Và vì model đọc **hai đường** — projection *và* lịch
sử ToolMessage — nên con số cũ trong lịch sử cũng bị giữ lại, thay bằng bản ghi rằng đã có lần
tra. Ba trường hợp cố ý để nguyên: lookup của chính lượt này, nguồn của quote đang hợp lệ, và
một lần gọi thất bại (không có số để dùng sai, và agent cần thấy nó đã thất bại).

### 2.4. Promotion — đường lên Profile

`confirmed_slots` → `SessionSubject.confirmed_slots` → admission nâng candidate lên
`confirmed`. **Đây là đường duy nhất** một fact đạt `confirmed`.

Một xác nhận gần như luôn đến **muộn một lượt**: *"bản màu trắng"* → agent hỏi → *"đúng rồi"*.
Tới lượt đó perception không còn entity màu nào để đề xuất, nên fact đã lưu sẽ mãi là `stated`.
Giá trị được xác nhận trong lượt này vì vậy **được đề xuất lại** kèm evidence của chính slot.
Slot không có evidence thì không đề xuất gì.

### 2.5. Hội thoại dài — cắt block, không có rolling summary

`agent/budget.py::build_context` giới hạn phần hội thoại ở mức mặc định 4.000 token:
cắt block cũ trước, giữ ít nhất bốn block gần nhất và lượt đang trả lời. Tool call và
kết quả đi cùng block, không cắt rời. Checkpoint vẫn giữ lịch sử đầy đủ trong RAM;
chỉ request gửi model được thu gọn và báo `trimmed_messages`/`over_budget`.

Không còn node tạo rolling summary trước khi cắt. Summary Episode là dữ liệu đóng
cuộc gọi do host cung cấp, khác với Compact Call Brief dựng từ dữ liệu recall.
Call Brief có ngân sách mặc định 800 token; nếu phần bắt buộc vẫn vượt ngân sách,
code báo `mandatory_overflow` thay vì bỏ `must_not_ask` hoặc cảnh báo stale.

---

---

## 3. Cấu trúc file — tầng dài hạn

Working nằm trong `agent/` (§2); mục này là Profile + Episodic, tức gói `memory/`.

Ba vòng, phụ thuộc **một chiều** từ ngoài vào trong. Vòng trong không biết gì về vòng ngoài.

```mermaid
flowchart TB
    subgraph HOST["Host — ngoài memory"]
        RT["agent/runtime.py<br/>vòng lặp lượt"]
        PER["agent/nodes/perceive.py<br/>trích thực thể"]
        CLI["scripts/chat_memory.py<br/>chat tay"]
    end

    subgraph BRIDGE["Cầu nối — một chiều"]
        BR["agent/memory.py<br/>MemoryServices · remember_turn · recall_patch"]
        MCP["mcp_servers/memory_server.py<br/>8 tool stdio"]
    end

    subgraph CORE["Lõi memory — không biết gì về agent"]
        WRITE["L1 sources · L2 extraction · L3 admission<br/>L4 profile · episode · L5 engine"]
        READ["recall · projections"]
        CONTRACT["store · models · keys · clock"]
    end

    DB[("SQLite — 14 bảng STRICT<br/>18 index · schema v3")]

    PER --> RT
    CLI --> RT
    RT --> BR
    BR --> WRITE
    BR --> READ
    MCP --> WRITE
    MCP --> READ
    WRITE --> CONTRACT
    READ --> CONTRACT
    CONTRACT --> DB
```

**Quy tắc một chiều:** không file nào trong `memory/` import từ `agent/`. Đó là lý do lõi chạy
được dưới MCP server lẫn dưới agent mà không đổi dòng nào.

### Từng file làm gì

| File | Dòng | Việc |
|---|---|---|
| **Hợp đồng — không SQL, không engine** | | |
| `store.py` | 237 | Giao diện `MemoryStore` + `WriteCommand`/`WriteReceipt`. Bất biến của một lệnh ghi nằm ở `__post_init__` |
| `models.py` | 573 | Pydantic v2 strict: `ProfileFact`, `Episode`, `MemoryCandidate`, các enum |
| `keys.py` | 258 | **Registry 16 khoá**: tên nội bộ ↔ tên BTC, kiểu, TTL, nguồn cho phép, `allowed_fields` |
| `clock.py` | 76 | Đồng hồ nghiệp vụ tiêm vào, để thời gian là **đầu vào** chứ không phải biến môi trường |
| **Đường ghi — L1 đến L5** | | |
| `sources.py` | 164 | **L1** — biến thứ đã xảy ra trong lượt thành bằng chứng được phép giữ |
| `extraction.py` | 137 | **L2** — đề xuất candidate. Rule làm phần cấu trúc, model chỉ *gợi ý* |
| `admission.py` | 208 | **L3** — ranh giới tin cậy: cho vào hay không, và cấp thứ candidate không được tự khai |
| `profile.py` | 283 | **L4 fact** — đọc hàng hiện tại, quyết op, dựng lệnh ghi |
| `episode.py` | 344 | **L4/L5 episode** — episode, event log, journey |
| `engine.py` | 194 | **L5** — một lượt vào, receipt ra, năm tầng ở giữa |
| **Đường đọc** | | |
| `recall.py` | 406 | Memory đưa gì cho một lượt, và các brief dựng từ đó |
| `projections.py` | 82 | Chiếu sang hợp đồng BTC. **Code dựng, model không bao giờ khẳng định** |
| **Lưu trữ** | | |
| `sqlite_store.py` | 906 | Hiện thực duy nhất: migration runner, transaction, xoá |
| `migrations/*.sql` | 412 | 3 migration. **Không có `schema.sql`** — hai nguồn sự thật sẽ trôi khỏi nhau |

### Toàn bộ file của phần memory — từng file làm gì

**Working memory — `src/ecommerce_callcenter_agent/agent/`**

| File | Dòng | Làm gì |
|---|---|---|
| [`working.py`](../src/ecommerce_callcenter_agent/agent/working.py) | 336 | Slot `stated/pending/confirmed`, scope theo sản phẩm, cart, hiệu lực quote, và projection model được thấy |
| [`budget.py`](../src/ecommerce_callcenter_agent/agent/budget.py) | 233 | Gom message thành block không cắt lẻ cặp tool, kế hoạch tóm tắt, validator, giữ lại giá cũ trong lịch sử |
| [`memory.py`](../src/ecommerce_callcenter_agent/agent/memory.py) | 488 | Cầu nối agent ↔ memory: dựng subject, thu candidate, chụp quote, nối journey, đọc recall, đóng phiên |
| [`nodes/working.py`](../src/ecommerce_callcenter_agent/agent/nodes/working.py) | 11 | Hai node: ghi slot/cart, và chụp quote giữa `tool` với `observe` |
| [`nodes/summarise.py`](../src/ecommerce_callcenter_agent/agent/nodes/summarise.py) | 42 | Gấp block cũ trước khi cắt; thất bại thì không đánh dấu gì |

**Migration SQL — `src/ecommerce_callcenter_agent/memory/migrations/`**

| File | Dòng | Làm gì |
|---|---|---|
| `001_initial.sql` | 331 | 14 bảng STRICT, partial unique index, FK deferrable |
| `002_orphan_episode.sql` | 30 | Bảng phiên không xác định được khách |
| `003_ledger_close_op.sql` | 51 | Nới CHECK của ledger để nhận `op = close` |

**Công cụ chạy tay — `scripts/`**

| File | Dòng | Làm gì |
|---|---|---|
| [`chat_memory.py`](../scripts/chat_memory.py) | 865 | Chat tay với agent thật; `/working` `/memory` `/trace` `/status` `/newcall` `/close` |
| [`watch_memory.py`](../scripts/watch_memory.py) | 322 | Terminal thứ hai: DB đang lưu gì, cấu trúc, độ trễ — cập nhật liên tục |
| [`run_memory_eval.py`](../scripts/run_memory_eval.py) | 121 | Chạy 7 kịch bản theo `--label`, ghi `runs/<label>/` cho `audit_memory.py` đọc |
| [`audit_memory.py`](../scripts/dev/audit_memory.py) | 171 | Phân loại **từng** kỳ vọng carry-over theo bước nó dừng lại |
| [`demo_memory.py`](../scripts/demo_memory.py) | 162 | Hai cuộc gọi dựng sẵn, **không cần** credentials |

**Test — 816 test, ~4 600 dòng**

| File | Dòng | Khoá điều gì |
|---|---|---|
| [`tests/test_working_memory.py`](../tests/test_working_memory.py) | 665 | Slot, scope, cart, hiệu lực quote, projection |
| [`tests/test_context_budget.py`](../tests/test_context_budget.py) | 499 | Gom block, tóm tắt trước khi cắt, giữ lại giá cũ |
| [`tests/test_terminal_uat.py`](../tests/test_terminal_uat.py) | 333 | Hợp đồng lệnh, phân quyền `/memory`, restart |
| [`tests/memory/e2e/test_acceptance.py`](../tests/memory/e2e/test_acceptance.py) | 342 | A1 restart · A2 SĐT dùng chung · A3 baseline |
| [`tests/memory/e2e/test_runtime_wiring.py`](../tests/memory/e2e/test_runtime_wiring.py) | 352 | Nối vào runtime thật, xoá dữ liệu, phiên orphan |
| [`tests/memory/e2e/test_evaluation_adapter.py`](../tests/memory/e2e/test_evaluation_adapter.py) | 509 | Adapter đánh giá và chiếu sang trace BTC |
| [`tests/memory/e2e/test_runtime_memory.py`](../tests/memory/e2e/test_runtime_memory.py) | 391 | Cầu nối với state dựng tay |
| [`tests/memory/e2e/test_three_tier_audit.py`](../tests/memory/e2e/test_three_tier_audit.py) | 289 | Ba tầng trên một kịch bản nghiệp vụ hai cuộc gọi |
| [`tests/memory/e2e/test_source_aware_ingestion.py`](../tests/memory/e2e/test_source_aware_ingestion.py) | 334 | Chỉ ghi quote khi agent **đã nói** con số |
| [`tests/memory/e2e/test_journey_runtime.py`](../tests/memory/e2e/test_journey_runtime.py) | 351 | Gắn cuộc cùng nhu cầu, không gộp nhu cầu khác nhau |
| [`tests/memory/integration/test_specificity.py`](../tests/memory/integration/test_specificity.py) | 225 | Lời nhắc mơ hồ không đẩy mất giá trị cụ thể |
| [`tests/memory/integration/test_perception_contract.py`](../tests/memory/integration/test_perception_contract.py) | 150 | Khoảng trống perception ↔ registry, khoá thành con số |

Còn lại trong `tests/memory/{unit,integration}/` là test cho từng module ở bảng trên.

### Thứ tự xây

Theo đúng chiều phụ thuộc, mỗi bước có test riêng trước khi sang bước sau:

```
keys + clock + models  →  store (hợp đồng)  →  sqlite_store  →
sources → extraction → admission → profile → episode  →  engine  →
recall → projections  →  agent/memory.py  →  mcp_servers/memory_server.py
```

---

## 4. Luồng ghi — một lượt hội thoại

```mermaid
sequenceDiagram
    participant RT as runtime
    participant BR as agent/memory.py
    participant L2 as extraction
    participant L3 as admission
    participant L4 as profile / episode
    participant ST as sqlite_store

    RT->>BR: remember_turn(state)
    BR->>BR: subject_from_state · turn_source
    Note over BR: danh tính lấy từ state,<br/>candidate không được tự khai
    BR->>L2: candidates_for_turn
    L2-->>BR: MemoryCandidate[]
    BR->>L4: write_turn(candidates, subject, source)
    L4->>L3: admit(candidate, subject)
    alt chưa resolve danh tính
        L3-->>L4: DEFER identity_not_resolved
    else vi phạm registry / PII / hình dạng
        L3-->>L4: REJECT + reason_code
    else chấp nhận
        L3-->>L4: ACCEPT + customer_ref + write_key
        L4->>L4: đọc hàng hiện tại → quyết op
        L4->>ST: apply(WriteCommand)
        ST-->>L4: WriteReceipt
    end
    L4-->>BR: TurnWriteResult
    BR-->>RT: state patch (pending_items nếu defer)
```

### L3 là ranh giới tin cậy, và nó **cấu trúc** chứ không phải quy ước

`MemoryCandidate` **không có trường `customer_ref`**. Một extractor không thể khai nó thuộc về
ai, kể cả khi model muốn. Danh tính đến từ `SessionSubject`, dựng từ identity đã resolve trong
state. Đây là bất biến quan trọng nhất của cả hệ: nó biến *"đừng tin model về danh tính"* từ một
lời dặn thành một thứ **không viết sai được**.

### L4 — sáu nhánh quyết định

| Hàng hiện tại | Candidate | Kết quả |
|---|---|---|
| không có | bất kỳ | `create` |
| cùng giá trị, cùng mức xác nhận | — | `no_op` |
| cùng giá trị, xác nhận cao hơn | — | `promote` |
| khác giá trị | — | `supersede` |
| `confirmed` và còn hiệu lực | giá trị khác | `defer` — hỏi lại, không tự đè |
| bất kỳ | khách phản đối | `dispute` → `promote` với `disputed` |

Khoá so sánh là **cặp** `(giá trị chuẩn hoá, mức xác nhận)`. Chỉ so giá trị sẽ làm một lần xác
nhận trông như không có gì xảy ra.

### L5 bảo đảm gì

- Mỗi `operation_id` ghi **đúng một lần**. Replay trả lại receipt cũ, không ghi lại.
- Quyết định và ghi nằm **cùng một transaction** — L4 đọc hàng hiện tại rồi ghi nguyên tử.
- Một lỗi memory **không** làm hỏng lượt: `remember_turn` bắt mọi exception, ghi
  `profile_update.status = failed`, câu trả lời vẫn đi ra.

---

## 5. Luồng đọc — và chiếu sang BTC

```
phone → CRM → customer_ref → RecallEngine(call_date)
                                  │
            ┌─────────────────────┼─────────────────────┐
       profile_view          call_brief          recent_episodes
      (fact + nhãn)        (cuộc gọi sau)         (hành trình)
            └─────────────────────┼─────────────────────┘
                                  │
                   recall_patch → state["retrieval_context"]
                                  │
                           prompt của model
```

**Freshness phân loại lúc đọc, không lọc trong SQL.** Một fact quá TTL vẫn trả về, gắn nhãn
`stale`, và nằm trong `stale_warnings`. Lọc nó đi trong truy vấn sẽ làm agent hỏi lại như thể
khách chưa bao giờ nói.

`must_not_ask` **gồm** `stale` nhưng **loại** `disputed`: điều khách đã phản đối thì phải hỏi.

**Ba thứ memory từ chối tự trả lời:** giá hiện tại, tồn kho, khuyến mãi còn hiệu lực. Chúng
thuộc tool. `_quote_entry` đặt `promo_still_active: None` thay vì đoán.

---

## 6. Mô hình dữ liệu — ba điều cần nhớ

**Một hàng hiện hành cho mỗi `(khách, khoá)`**, bắt bằng partial unique index:

```sql
CREATE UNIQUE INDEX ux_profile_current ON profile_fact (customer_ref, canonical_key)
    WHERE lifecycle_status IN ('active', 'stale');
```

Vi phạm là **lỗi DB**, không phải lỗi review bỏ sót.

**Hai trục trạng thái độc lập**, không gộp thành một enum:

| Trục | Giá trị |
|---|---|
| `confirmation_status` | `stated` · `confirmed` · `disputed` |
| `lifecycle_status` | `active` · `stale` · `superseded` · `expired` · `deleted` |

Một fact `confirmed` vẫn có thể `stale`. Gộp lại sẽ mất đúng tổ hợp đó.

**Hai hệ tên, không bao giờ trộn:** `canonical_key` có scope (`trait.has_small_children`) dùng
nội bộ; `btc_export_key` phẳng (`has_children`) dùng khi xuất, vì grader so khớp **giao tập
tên** và một tên có tiền tố đơn giản là không khớp.

16 khoá, trong đó **11** phải chứng minh đã dùng (`must_carry_over`) và **10** không được hỏi
lại (`must_not_ask`) — hai tập giao nhau, không phải hai nửa.

---

## 7. Nối vào agent — ba quyết định

| Quyết định | Vì sao |
|---|---|
| `memory=None` là **mặc định** | Agent không trí nhớ là điều kiện đối chứng của bài đánh giá, nên nó phải là mặc định chứ không phải một trường hợp bị tắt |
| Ghi **sau** khi reply đã validate, **ngoài** ngân sách lượt | Một lỗi ghi không được đổi một câu trả lời đúng lấy một fact đã lưu |
| Đóng phiên do **host gọi**, không suy đoán | Cuộc gọi kết thúc khi rớt máy, chat kết thúc sau 30 phút im — không tín hiệu nào tới được API request/response |

Harness **không** dùng MCP server: nó giữ store in-process, nhanh hơn và không phải tin
`customer_ref` do caller gửi. Server tồn tại cho caller **ngoài** tiến trình.

---

## 8. MCP memory server

8 tool stdio, **tất cả `visibility: "trusted"`**, và đó là *toàn bộ* hàng rào. Mỗi tool nhận
một `customer_ref` và tác động lên ký ức người đó — model gọi được bất kỳ tool nào là đọc/ghi
được ký ức người khác. Không tool nào nằm trong tool list của model.

**CD-01B — server không xác thực caller.** Nó tin `customer_ref` nó được đưa. Authorization nằm
một lớp ở harness, vì admission cần session trust (vault PII + identity đã resolve) vốn chỉ tồn
tại trong tiến trình harness và không bao giờ đi qua một lời gọi MCP.

---

## 9. Đánh giá

| Chỉ số | Trạng thái |
|---|---|
| `memory_checks`, `context_carryover_rate`, latency | Đo bằng runner + script BTC; CCR dùng snapshot ký ức trước call, không nhận fact mới trong cùng call |
| RQR (câu hỏi lặp), HR (ảo giác) | Bộ trích **rule-only** điền `questions[]`/`claims[]` từ lời agent đã phát; không thêm LLM, không để agent tự khai nhãn |

Luồng hiện tại và giới hạn extractor: [evaluation-trace-flow.md](evaluation-trace-flow.md).
`claims` giữ cả giá trị agent nói sai, không sao chép số đúng từ tool. `facts_used` yêu cầu
ngữ cảnh slot và nguồn phiên trước; so khớp giá trị đơn thuần không chứng minh dùng có ý nghĩa.
Rule có thể có false positive/false negative, cần kiểm tay evidence; không gọi CCR là cận dưới
được bảo đảm. Các kết quả benchmark ở §9.1–9.7 bên dưới là **lịch sử trước thay đổi extractor**.

### 9.1. Baseline đầu tiên — `runs/baseline-01`, 7 kịch bản công khai

Chạy bằng [`scripts/run_memory_eval.py`](../scripts/run_memory_eval.py), chấm bằng script của BTC
(`reference_eval.py`). Hai cấu hình **cùng graph, cùng tool, cùng prompt**, khác đúng một
thứ: `memory=None`.

| Chỉ số | Baseline (không bộ nhớ) | Có bộ nhớ |
|---|---|---|
| **Context Carryover Rate** | **0.0 %** | **19.0 %** |
| Repeat-Question Rate | *không đo được* | *không đo được* |
| Task Success Rate | 0.0 % | 0.0 % |
| Hallucination Rate | *không đo được* | *không đo được* |
| Lượt TB / cuộc | 3 | 3 |
| Vi phạm guardrail | 0 | 0 |

Độ trễ: TTFT p50 **2 613 ms**, p95 **5 419 ms** trên 39 lượt — script cảnh báo cần ≥ 100 lượt
để p95 có nghĩa. **Call brief p50 0 ms, p95 1 ms**: đọc ký ức không phải chỗ chậm.

CCR đi từ 0 lên 19 % (4/21) là con số đầu tiên cho thấy bộ nhớ có tác dụng đo được. Mẫu nhỏ:
**21 mục** cần mang qua, nên một mục đổi là 4.8 điểm. Ba lần chạy cùng cấu hình cho 19.0 ·
14.3 · 19.0 — **đọc chênh lệch dưới ~5 điểm là đọc nhiễu**.

Còn **~83 %** chưa mang qua được, và §12.3 đo rõ nó nằm ở đâu: 8/21 thuộc ba khoá chỉ tới được
bằng đường tool, phần còn lại ở prompt perception.

### 9.3. PR-11 — giá agent đã báo đi vào bộ nhớ

`price_quoted_vnd`, `promo_code`, `variant_sku` là **đầu ra của ta**, không phải lời khách
(§12.3). Chúng vào `quote_history`, **không** vào Profile — một mức giá đúng với *một thời
điểm*, không đúng với *một con người*. `MemoryCandidate` từ chối mọi `agent_claim` nhắm vào
`profile_fact`, nên đường này không thể trôi thành giá thường trực.

**Điều kiện ghi:** `QuoteHistory.delivery_evidence` là **bắt buộc** và phải có `turn_ref` +
`source_text`. Gọi `pricing.get_quote` **không phải** báo giá — slot được chấm là giá *khách
đã nghe*, nên chỉ ghi khi câu trả lời cuối cùng **thật sự nêu con số đó**, và câu đó được lưu
làm bằng chứng.

| Đo | CCR |
|---|---|
| trước PR-11 | 14.3 · 19.0 — 3–4/21 |
| lưu được quote nhưng trace không thấy | 14.3 · 19.0 — **không đổi** |
| sau khi recall đưa quote vào manifest | 38.1 · 38.1 — 8/21 |

**Đọc đúng con số này:** 38.1 là hai lần chạy đầu sau khi sửa, không phải một giá trị ổn định.
Bảy lần chạy **cùng cấu hình** (§9.6) cho **6–8/21**, trung bình ≈ 7.4/21 (**35.4 %**). Mức tăng
đáng tin là **từ ~3.5/21 lên ~7.4/21**, tức khoảng **gấp đôi**; mọi phát biểu chính xác hơn
thế là đọc nhiễu.

Bước giữa là bài học đáng giữ: **lưu được không phải là được tính điểm.** 10 quote đã nằm trong
DB mà chỉ số không nhích, vì adapter đánh giá dựng `facts_used` **chỉ từ `profile_view()`** —
và giá không phải profile fact. Bốn bước khác nhau: **lưu → recall → agent nói ra → BTC ghi
nhận**; chỉ thiếu bước 2 là ba bước kia thành vô ích.

`facts_used` trước: `budget_vnd 3 · color 2 · product_advised 11 · room_area_m2 2`.
Sau: thêm **`price_quoted_vnd` 8**.

### 9.4. PR-12 — Journey nối các cuộc cùng một nhu cầu

Journey là **thực thể của Episodic**, không phải tầng bộ nhớ thứ tư. Nó trả lời: những cuộc
nào thuộc cùng một nhu cầu, nhu cầu đó đang ở đâu, và cuộc sau phải tiếp nối từ gì.

**`need_scope` phải là SKU do tool xác thực.** Bản đầu khoá theo tên sản phẩm perception trích
ra, và nó **chẻ một nhu cầu thành hai**: một kịch bản cho ra `product:AirPure X` và
`product:Máy lọc không khí AirPure X` — cùng một máy, hai tên. Tên do model gõ **không phải**
một định danh; SKU mà commerce chấp nhận thì có, và nó có mặt ở **11/11** cuộc.

Trước đó còn một bản sai hơn: tôi đòi slot sản phẩm phải `confirmed`, và trên 7 kịch bản thật
nó mở **0 journey** — khách nói *"chị muốn hỏi máy lọc không khí"*, không ai nói *"chị lấy
SKU-AP-X"*. Tính năng xanh trong test của chính nó mà không chạm được dữ liệu thật.

| Kịch bản | Journey | Episode nối |
|---|---|---|
| SAMPLE-02 · 03 · 05 | 1 mỗi cái | **2** mỗi cái |
| SAMPLE-01 | **2** | 1 mỗi cái — agent tra hai SKU khác nhau ở hai cuộc, nên **tách là đúng** |
| SAMPLE-06 | 1 | 1 |

**Trạng thái chỉ đi xa bằng bằng chứng.** Không có `order.create` và `schedule.callback`:

| Outcome host ghi | Journey | Vì sao không hơn |
|---|---|---|
| `hen_goi_lai` | `waiting_decision` | Lời hứa gọi lại **không phải** lịch hẹn hệ thống xác nhận |
| `chot_don` | `ordering` | Hội thoại tới đó; **đơn thì chưa**. `ordered` cần `order.create` |
| `tu_choi` | `declined` | |
| `khac` · `chuyen_may` | **không đổi** | Một cái là catch-all, một cái nói về *ai phục vụ*, không về nhu cầu |

**Đóng episode không đóng journey** — cuộc gọi hết không phải nhu cầu hết. `closed_at` vẫn
`None`, và đó là đúng cặp journey sinh ra để giữ.

CCR: **33.3 · 33.3** (7/21), so với 38.1 · 38.1 (8/21) trước đó. Lệch **một mục**, và cả hai
nằm trong dải 6–8/21 đo được trên cùng cấu hình (§9.6) — **Journey không thay đổi CCR**, đúng
như dự đoán: nó nối và truy hồi lịch sử, không trích thêm fact. Giá trị của nó là `pending_action` và nhu cầu đang mở trong context.

### 9.5. PR-13 — audit từng khoá: 14 mục thiếu, bốn lý do khác nhau

Một con số CCR không nói được nên sửa gì. [`scripts/dev/audit_memory.py`](../scripts/dev/audit_memory.py)
đọc một lần chạy đã xong rồi phân loại **từng** kỳ vọng theo bước nó dừng lại.

```powershell
python -X utf8 scriptsudit_memory.py runs\pr12-17
```

| Khoá | Cần | Được | Thiếu vì |
|---|---|---|---|
| `product_advised` | 5 | 2 | prompt có dạy mà **không entity nào được phát** ×2 · recall đưa rồi agent không nói ×1 |
| `price_quoted_vnd` | 5 | **4** | cần đường tool ×1 |
| `room_area_m2` | 2 | 0 | **recall đưa rồi agent không nói** ×2 |
| `promo_code` | 2 | 0 | cần đường tool ×1 · recall đưa rồi không nói ×1 |
| `color` | 1 | 1 | — |
| `blocker` · `competitor_price_vnd` · `objection` | 1 mỗi | 0 | prompt không dạy slot |
| `size` | 1 | 0 | prompt có dạy mà không entity nào được phát |
| `variant_sku` | 1 | 0 | cần đường tool |
| `order_id` | 1 | 0 | chỉ từ tool, mà **không có tool đó** |

| Bước còn thiếu | Số | Nghĩa là |
|---|---|---|
| `not_stored` | **10** | |
| → prompt có dạy mà không được phát | 3 | Thường vì **agent** mới là người nêu giá trị, không phải khách |
| → prompt không dạy slot | 3 | §12.3, đường đã biết là khó |
| → cần đường tool cho giá trị của ta | 3 | Mẫu PR-11, còn lại phần chưa phủ |
| → chỉ từ tool mà không có tool | 1 | `order.create` |
| `recalled_not_said` | **4** | **Bộ nhớ đã làm xong việc; agent không nhắc** |

**Phát hiện đáng chú ý nhất: 4/21 mục đã nằm trong tay agent mà nó không nói ra.** Đó là ~19
điểm CCR có thể lấy **không cần sửa gì trong memory** — thuộc prompt/chính sách trả lời.

Và một khiếm khuyết lưu trữ được audit chỉ tên: trong SAMPLE-03, `product_advised` =
*"Giày sneaker Urban Classic"* bị **thay bằng đúng từ "giày"**, vì reconcile đi theo thứ tự
thời gian — một lần nhắc mơ hồ hơn, muộn hơn, đẩy mất bản cụ thể. Đó là lỗi *lưu*, không phải
lỗi trích.

> Lưu ý về cách đọc: trạng thái store đọc ở **cuối lần chạy**, nên một giá trị ghi ở cuộc sau
> vẫn tính là "đã lưu" cho kỳ vọng ở cuộc trước. Sai lệch theo hướng **lạc quan** và nhỏ;
> muốn chính xác tuyệt đối phải chụp store giữa từng cuộc.

### 9.6. Dao động giữa các lần chạy — và vì sao 7/21 với 8/21 không mâu thuẫn

Cùng code, cùng kịch bản, cùng model. Chỉ khác lần gọi LLM:

| Sau PR-11 | CCR | used/21 |
|---|---|---|
| pr11-11 · pr11-12 · pr12-13 · pr12-15 | 38.1 | 8 |
| pr12-16 · pr12-17 | 33.3 | 7 |
| pr12-14 | 28.6 | 6 |

**Trung bình ≈ 35.4 % (7.4/21), biên độ 28.6–38.1.** Nên `8/21` trong báo cáo PR-11 và `7/21`
trong bảng audit PR-13 là **hai lần chạy khác nhau của cùng một cấu hình**, không phải hai
scorer bất đồng. Không ép chúng bằng nhau, và **không lấy một trong hai làm "hiện trạng"**.

Nguồn dao động nằm ở hai khoá: `room_area_m2` (0–3 lần được dùng) và `color` (0–2). Cả hai đều
**đã được recall đưa vào context** — chúng dao động vì agent có nhắc hay không, không vì bộ nhớ
có hay không. Đây cũng chính là `recalled_not_said` mà §9.5 đo được.

Hệ quả cho cách báo cáo: với mẫu 21, **một mục đổi là 4.8 điểm**. Mọi so sánh dưới ~10 điểm
cần ≥ 3 lần chạy mỗi phía mới nói được điều gì.

### 9.7. Ba thứ chặn các chỉ số còn lại

| Chặn gì | Nguyên nhân | Thuộc ai |
|---|---|---|
| RQR, HR | `AgentResponse` thiếu `questions[]`/`claims[]` (CD-03) | contract agent |
| TSR, calls-to-close | Grader tính theo `order.create` trong `tool_calls`; **commerce server không publish tool đó** (chỉ có catalog/inventory/pricing/crm). TSR = 0 là **tất yếu về cấu trúc**, không phải agent tư vấn kém | commerce |
| 1 lượt lỗi / 39, cả hai cấu hình | Perception raise `ValueError("Entity evidence does not match its source turn")` khi model trả `source_text` không phải đoạn nguyên văn. **Một entity sai làm đổ cả lượt**, khách nhận thông báo lỗi, và lượt đó không có entity nào tới memory | perception |

Lỗi thứ ba **không phải** của memory: nó xảy ra ở cả cấu hình `memory=None`. Nhưng nó giới hạn
trực tiếp CCR — lượt đổ là lượt không nhớ được gì.

**Con số test PASS không thay được benchmark:** 816 test nói code làm đúng điều nó định làm,
không nói agent tư vấn tốt.

---

## 10. Chạy và kiểm chứng

```powershell
.\.venv\Scripts\Activate.ps1

python -m unittest discover -s tests -q              # 816 test, ~3 phút
python -m unittest tests.memory.e2e.test_acceptance  # nghiệm thu, ~17s
python -m unittest tests.memory.e2e.test_three_tier_audit   # ba tầng, một kịch bản
python scripts\demo_memory.py                        # 2 cuộc gọi, không cần credentials
```

**Một harness, hai lệnh vào.** `run_eval.py` ở **gốc repo** chạy `full` +
`baseline_no_memory`, trích trace bằng rule và ghi manifest `run.json`; **không chấm metric**.
`scripts/run_memory_eval.py --label <tên>` chỉ gọi lại harness này vào `runs/<tên>/`;
không duy trì thêm một implementation khác. `audit_memory.py` đọc layout mới này.
Mỗi lần chạy dùng directory mới; trace/DB đã tồn tại sẽ bị từ chối để tránh nhiễm dữ liệu.

**Benchmark** (cần credentials, ~10 phút cho 7 kịch bản × 2 cấu hình):

```powershell
python -X utf8 scripts/run_memory_eval.py --label baseline-02
python -X utf8 scripts/dev/audit_memory.py runs/baseline-02   # vì sao từng mục thiếu
```

Ghi `runs/<label>/{full,baseline_no_memory}.jsonl`, raw/evidence sidecar và manifest `run.json`.
Chạy `dataset/btc/eval/reference_eval.py` riêng để tạo report điểm; không gộp bước chấm vào
harness. Lệnh audit ghi thêm `audit.json`. `runs/` **nằm ngoài git** — đây là artifact.

**Chat tay để nghiệm thu** — xem [`MEMORY_TERMINAL_UAT.md`](archive/MEMORY_TERMINAL_UAT.md):

```powershell
python -X utf8 scripts/chat_memory.py --db runs/terminal-uat/uat.db
python -X utf8 scripts/chat_memory.py --db runs/terminal-uat/uat.db --baseline
```

Trong lúc chat: `/working` · `/memory` · `/trace` · `/status` · `/newcall` · `/close`.

**Chat tay, hai terminal** (cần credentials):

```powershell
python -X utf8 scripts\chat_memory.py     # terminal 1: hội thoại + menu quy trình
python -X utf8 scripts\watch_memory.py    # terminal 2: đã lưu gì, cấu trúc DB, độ trễ
```

Menu có 3 chế độ: cuộc gọi đầu (xoá sạch rồi bắt đầu), **khách gọi lại** (giữ bộ nhớ, phiên
mới, ngày muộn hơn — bài kiểm tra chính), tiếp tục phiên đang mở.

**Bẫy PowerShell:** `unittest` ghi ra **stderr**. Thêm `2>&1` sẽ bọc mỗi dòng trong
`NativeCommandError` và cho **exit 255 dù test pass**. Muốn lưu log thì `2>"file.txt"`.

---

### 10.1. Ma trận nghiệm thu ba tầng

Mười hai tình huống nghiệm thu, và test chạy được tương ứng. Không có mục nào "đã kiểm bằng
tay" — mỗi dòng là lệnh chạy lại được.

| | Tình huống | Test khoá nó |
|---|---|---|
| **E01** | Cuộc A nói nhu cầu → cuộc B recall đúng khách | `test_call_b_recalls_the_confirmation_and_must_not_ask_it_again` · `test_the_second_call_knows_what_the_first_one_learnt` |
| **E02** | Quote cũ là **lịch sử có ngày**, không phải giá hiện hành | `test_the_next_call_is_told_the_old_price_as_history_not_as_current` · `test_call_b_starts_with_no_cart_and_no_current_price` |
| **E03** | Đổi ý · nhắc lại mơ hồ không xoá giá trị cụ thể | `test_a_generic_restatement_leaves_the_specific_value_in_place` · `test_changing_a_value_leaves_one_active_value_in_that_scope` |
| **E04** | **Restart** giữa A và B | `test_the_new_runtime_starts_with_no_conversation_state` · `test_the_erasure_survives_a_restart` |
| **E05** | Hai hồ sơ CRM **dùng chung SĐT** | `test_an_ambiguous_caller_is_attributed_to_nobody` · `test_neither_candidates_history_reaches_the_model` |
| **E06** | Đổi người giữa phiên | `test_a_speaker_change_leaves_no_slot_behind` · `test_a_speaker_change_leaves_the_recalled_journey_behind` |
| **E07** | Tool timeout · giá không khớp | `test_a_timeout_produces_no_quote_at_all` · `test_a_reply_stating_a_different_price_than_the_tool_returned_is_not_a_quote` |
| **E08** | Retry · double commit | `test_replaying_the_restating_turn_adds_no_revision` · `test_replaying_the_turn_does_not_record_a_second_quote` · `test_replaying_a_turn_does_not_link_the_episode_twice` |
| **E09** | Stale ≠ deleted | `test_an_expired_fact_is_returned_as_stale_rather_than_hidden` · `test_the_erased_customer_is_a_new_customer_on_the_next_call` |
| **E10** | Journey continuity | `test_two_calls_about_the_same_need_are_one_journey` · `test_two_independent_needs_are_not_merged` |
| **E11** | Baseline không bộ nhớ | `test_the_baseline_sees_no_profile_however_full_the_store_is` · `test_with_no_memory_configured_the_runtime_behaves_as_before` |
| **E12** | Hội thoại dài · gấp rồi cắt | `test_a_long_history_folds_the_oldest_blocks_and_keeps_the_recent_ones` · `test_no_surviving_block_is_ever_half_a_tool_pair` |

Hai dòng đáng nói riêng. **E04** mạnh hơn vẻ ngoài: checkpointer là in-memory, nên runtime mới
khởi động **không có một chút state hội thoại nào** — mọi thứ cuộc B biết đều đến từ store và
không từ đâu khác. **E05** chạy trên **seed BTC thật qua MCP server thật**, vì câu hỏi là
resolver *thật* làm gì với fixture *thật*, không phải một stub được dặn trả về gì.

---

## 11. Lưu ý đặc biệt

Những chỗ đã cắn một lần, hoặc sẽ cắn người sửa tiếp theo.

| Chỗ | Lưu ý |
|---|---|
| `unicodedata.normalize("NFD")` | **Không phân rã `đ`** — nó là một chữ riêng, không phải `d` có dấu. "đúng" thành "đung", nên mọi mẫu viết là `dung`/`doi` trượt im lặng. Hai từ quan trọng nhất của matcher tiếng Việt đều bắt đầu bằng `đ` |
| Thứ tự node quanh `observe` | `observe` **xoá `tool_outcomes`** sau khi phát ToolMessage, và outcome là nơi **duy nhất** còn giữ tham số lời gọi — payload echo `sku` nhưng không có `on`. Đọc sau `observe` thì `quoted_on` chỉ còn cách đoán. Vì vậy `quote` nằm **giữa `tool` và `observe`** |
| Memory đọc state **sau** khi graph xong | Nên `tool_outcomes` đã rỗng. Sự kiện tool trước đây **chưa bao giờ** tới Episodic dù code map đã đúng; nay đọc fallback từ `tool_calls` — trace sống suốt lượt. Trace không mang error kind, nên không có `result` được ghi là `UNKNOWN`, **không phải** `FAILED` |
| Hai đường dẫn giá tới model | Projection *và* lịch sử ToolMessage. Chặn một đường là chưa đủ: projection báo "cần tra lại" mà lịch sử vẫn hiện con số, và con số là thứ model nhắc lại |
| `confirmed_slots` không phải nơi dẫn xuất toàn bộ | Working chỉ **sở hữu** các ref có `/`. Dẫn xuất cả group sẽ xoá mất slot `public:` do đường khác ghi — lỗi này đã làm đỏ `test_identity_integration` |
| Thêm group state mới | Phải nhớ **bốn** chỗ: khởi tạo ở `runtime`, allow-list ở `guardrails/result.py` (mask PII trước checkpoint), reset ở `identity/context.py` (đổi người), và `AgentState`. Thiếu chỗ thứ ba là rò rỉ |
| `source_text` của entity | Phải là đoạn **nguyên văn** trong lời gốc, phân biệt chữ hoa. "phòng" không khớp "Phòng" và perception từ chối cả entity. Bẫy này đã cắn ba lần trong lúc viết test |
| `PRAGMA foreign_keys` | **Per-connection**, mặc định **OFF**. Connection mới phải bật lại, nếu không FK im lặng không hoạt động |
| `executescript` | **Tự commit** transaction đang mở. Migration runner phải đặt `BEGIN IMMEDIATE`/`COMMIT` **bên trong** chuỗi script |
| FK `superseded_by_fact_id` | `DEFERRABLE INITIALLY DEFERRED`, vì supersede cần hai hàng trỏ nhau — kiểm ngay lập tức làm nó bất khả thi theo cả hai thứ tự. Kéo theo: `COMMIT` phải nằm **trong** `try` |
| Lý do lỗi integrity | SQLite báo tên **cột**, không phải tên index. Khớp theo `profile_fact.write_key`, không theo `ux_profile_current` |
| Tool MCP | Phải là `async`. FastMCP chạy tool **sync** trên worker thread, còn connection `sqlite3` chỉ dùng được từ thread đã mở nó — **vỡ ngay lời gọi đầu tiên** |
| Danh tính bản ghi | **Không lấy từ đồng hồ**. Float timestamp quanh 1.7e9 chỉ còn ~0.2µs độ phân giải; hai thao tác cùng tick đụng khoá chính |
| Nhãn `op` trong ledger | Mô tả *chuyện đã xảy ra*, không phải thứ store làm. Store upsert episode dù op là gì, nên một nhãn sai không mất dữ liệu nhưng làm sổ kiểm toán kể sai |
| Xoá ledger | **Redact, không delete**. Xoá hàng làm mất bản ghi duy nhất rằng operation đã xảy ra, nên một replay sẽ ghi lại và **làm fact sống lại**. `record_id` cũng bỏ: nó là hash của `(khách, khoá, giá trị, xác nhận, lượt)` |
| Hình dạng giá trị | `value_type` không đủ — một địa chỉ đường phố **cũng là object**. Khoá tự khai `allowed_fields`, và kiểm **định danh trước, tên trường sau** |
| Windows + test crash | Test `kill` process đang giữ file DB; Windows nhả handle muộn nên dọn thư mục tạm thua một cuộc đua không có lý do gì để thắng. `ignore_cleanup_errors=True`, giới hạn trong class đó |
| Một lần suite xanh | Bằng chứng **yếu hơn vẻ ngoài**. Hai flake của phiên gần nhất chỉ lộ ra ở lần chạy full suite **thứ chín** và **thứ mười** |

---

## 12. Hạn chế

### 12.1. Thuộc owner khác

| ID | Hạn chế | Owner |
|---|---|---|
| **P1** | **10 khoá không học được từ lời khách** — prompt perception không dạy tên slot. Xem §12.3 | Perception |
| **CD-03** | `AgentResponse` thiếu `questions[]`/`claims[]` → RQR, HR không đo được | Runtime + Orchestrator |
| **CD-01B** | Authorization một lớp ở harness (§8) | Architecture + Security |
| **P0** | Lịch sử ứng viên ambiguous vào prompt qua `identity.py` (denylist, không allowlist). Memory **không** vá được — lọc ở read path là quá muộn | Identity/Security |
| **Vault eviction** | `AgentRuntime._trust` không evict theo thời gian | Runtime/Security |
| **`test_cli` flake** | 2/11 lần chạy full suite. Một biểu hiện (`unresolved`) đã xác nhận do timeout; biểu hiện thứ hai (`2 != 4`) **chưa giải thích được** | CLI/Runtime |

### 12.2. Thuộc memory, đã biết

- **Không có sweeper đóng phiên** — host phải gọi `close_session` (§7).
- **`lifecycle_status='stale'` chưa có gì ghi** — chủ ý, freshness quyết lúc đọc. Có test khoá
  rằng mọi hàng đều `active`, và `freshness_audit()` **báo mà không ghi** — nếu nó ghi thì brief
  sẽ trả lời khác tuỳ audit đã chạy chưa.
- **`PROMOTE` mang hai nghĩa** — `dispute()` cũng dùng nó. Đổi tên chạm bộ op đã chốt → cần duyệt.
- **`delivery_area` chưa hoạt động** — `allowed_fields` đã sẵn sàng nhưng prompt không gọi tên
  nó (§12.3), nên khoá đúng về spec mà chưa đổi gì ở đầu ra.
- **Xoá mức 3 không chứng minh được** — WAL chưa checkpoint, backup, trace đã xuất, và **CRM
  seed có thể nạp lại người đã xoá**. `verification_status` giữ `rows_removed`, **không bao
  giờ** `externally_verified`.

### 12.3. Mười khoá không học được từ lời khách

Memory không thấy lời khách — nó thấy *thực thể* node `perceive` đã trích, và
`candidates_from_entities` **vứt mọi tên registry không biết**.

| | Số | Khoá |
|---|---|---|
| Cần lời khách, prompt **có** dạy | 5 | `budget_vnd` `color` `room_area_m2` `size` `product_advised` |
| Cần lời khách, prompt **không** dạy | **10** | `blocker` `competitor_price_vnd` `delivery_area` `has_children` `honorific` `objection` `payment` `price_quoted_vnd` `promo_code` `variant_sku` |

Quan sát thật: khách nói *"Nhà chị có bé nhỏ, ngân sách tầm 5 triệu"* → chỉ `budget_vnd` được
ghi. `must_not_ask` thiếu `has_children`, nên agent được tự do hỏi lại điều khách đã trả lời.

Mọi test vẫn xanh vì **test memory tự dựng thực thể với tên đúng sẵn**, chưa bao giờ chạm prompt
thật. [`test_perception_contract.py`](../tests/memory/integration/test_perception_contract.py)
khoá con số lại: thêm tên slot vào prompt sẽ làm test đỏ kèm yêu cầu đo lại trước khi gỡ khoá.

#### Đã thử thêm 7 tên slot vào prompt — và nó làm CCR tệ đi

Thêm `blocker`, `competitor_price_vnd`, `delivery_area`, `has_children`, `honorific`,
`objection`, `payment` vào `PERCEPTION_PROMPT`, đo bằng `scripts/run_memory_eval.py`:

| Cấu hình | Các lần chạy (CCR %) | Trung bình |
|---|---|---|
| prompt nguyên bản | 19.0 · 14.3 · 19.0 | **~17 %** |
| prompt nguyên bản + `extract.py` mới | 19.0 · 14.3 | **~17 %** |
| **+ 7 tên slot** | 9.5 · 9.5 · 9.5 | **9.5 %** |

Ba lần đều 9.5 % — **không phải nhiễu**. Ablation tách rõ: bản sửa `extract.py` không đổi điểm,
nên mất mát đến **từ prompt**.

Trace nói vì sao: `honorific` được trích **8 lần** và **không nằm trong `must_carry_over`** (0
điểm), trong khi `product_advised` tụt 11 → 8 và `budget_vnd` 4 → 1. Prompt dài hơn mua được
các slot không được chấm và làm loãng đúng những slot được chấm.

**Đã hoàn nguyên prompt.** Khoảng trống vẫn mở, nhưng giờ nó mở *có số liệu*: đóng nó cần một
prompt **tốt hơn**, không phải **dài hơn** — few-shot cho đúng các slot được chấm, và đo lại
cùng cách.

#### Ba khoá không bao giờ nên vào prompt

`price_quoted_vnd`, `promo_code`, `variant_sku` là **đầu ra của ta**, không phải lời khách.
Trích chúng từ câu của agent sẽ gán nguồn `customer_utterance` và khẳng định khách đã nói điều
chính ta nói. `extract.py` giờ **từ chối theo tên**, và chúng phải tới memory bằng đường tool.

Đó là **8 trong 21** mục `must_carry_over` được chấm. **Đã xây đường tool cho chúng** (§9.3),
và CCR đi từ ~17 % lên **38.1 %**.

---

## 13. Phát hiện cần BTC / mentor trả lời

| ID | Phát hiện |
|---|---|
| **EF-01** | `memory_checks` đánh dấu một **no-op đúng** là `review`. Lượt 2 nói lại cùng giá trị thì memory ghi `no_op` và trace **không** có `memory_writes` — grader đọc đó là thiếu sót. Phát một `set` thừa để làm cờ xanh là **báo cáo sai**; quyết định này bị khoá trong một test |
| **EF-02** | **Không sample công khai nào** có `memory_expectation`. Mọi kỳ vọng về memory đang suy ra từ `must_carry_over` / `must_not_ask` |
| **EF-03** | `customer_input_mode` trong trace dùng enum `clean｜asr_transcript｜chat_teencode`, khác cách viết `input_mode` trong kịch bản |

---

## 14. Bước tiếp theo

1. **Đã chạy xong** — CCR, latency và audit từng khoá có trong §9. RQR vẫn không đo được
   (CD-03), nên đối chứng đáng đo tiếp theo là RQR trước/sau khi có `must_not_ask_open`, một
   khi `AgentResponse` mang được `questions[]`.
2. **Chuyển §12.3 cho owner perception** — 10 tên slot, kèm bằng chứng bản thử đã hoạt động.
   Đây vẫn là chỗ nghẽn lớn nhất: Working chỉ xác nhận được giá trị mà perception gọi đúng tên.
3. **Nối journey vào agent** — code và test đã có, không đường vào (§12.2). Cart hiện một dòng
   một sản phẩm; giỏ nhiều dòng và journey nhiều cuộc cùng một nhu cầu là cùng một việc.
4. **Chuyển EF-01 cho BTC/mentor** — cần câu trả lời trước khi tin con số `memory_checks`.
5. **Chuyển `test_cli` flake cho owner CLI** — biểu hiện thứ hai chưa có giả thuyết.

## Mem0 — tích hợp với memory nghiệp vụ

### Nguồn dữ liệu chuẩn

SQLite giữ Profile, Episode/Event, Journey, Quote History, evidence, revision, TTL và
operation ledger. Mem0 là lớp tìm lại theo ngữ nghĩa, không thay thế dữ liệu nghiệp vụ
và không được dùng làm bằng chứng giá/tồn kho/khuyến mãi hiện hành.

Migration 006 thay `mem0_queue`/`mem0_memory_link` bằng:

| Bảng | Trách nhiệm |
|---|---|
| `mem0_sync_outbox` | Job từ write đã commit, identity subject, version, payload an toàn, lease/retry |
| `mem0_sync_ref` | Subject/customer → remote memory ID và trạng thái đồng bộ |
| `deletion_marker` | Chặn capture, worker và recall của khách đã yêu cầu xóa |

`WriteEngine` ghi domain data và outbox trên **cùng connection/transaction**.
Replay dùng operation ledger/fingerprint, không queue lại một write đã commit.
Worker dựng nội dung từ record có cấu trúc và gọi Mem0 với `infer=False`;
không có bước LLM extraction trong worker. Embedding vẫn cần backend/model.

### Bật ở ứng dụng

Memory dài hạn cần DB: `API_MEMORY_DB` ở API, `--memory-db` ở CLI, hoặc `--db`
ở `scripts/chat_memory.py`. Không cấu hình DB thì runtime không có memory dài hạn.
Eval `full` luôn tạo DB riêng theo scenario; `baseline_no_memory` không gắn memory.

API, CLI, terminal chat và eval cùng dùng `MemoryServices.with_mem0`.
Semantic mặc định tắt; SQLite vẫn hoạt động độc lập.

```powershell
# Local SDK; giữ các extra khác mà ứng dụng của bạn đang dùng.
uv sync --extra rag-e5 --extra mem0
$env:SUDO_MEM0_RUNTIME = "1"
$env:SUDO_MEM0_TRANSPORT = "local"
```

Local cần `OPENAI_API_KEY`, dùng embedding mặc định `text-embedding-3-small`.
`MEM0_EMBED_MODEL`, `MEM0_LLM_MODEL` và `MEM0_COLLECTION` là các override.
LLM model được cấu hình cho SDK nhưng structured writes không gọi extraction LLM.

HTTP dùng service trong `docker/mem0_service/`:

```powershell
$env:SUDO_MEM0_RUNTIME = "1"
$env:SUDO_MEM0_TRANSPORT = "http"
$env:MEM0_SERVICE_URL = "http://127.0.0.1:8077"
# Đặt MEM0_SERVICE_TOKEN và OPENAI_API_KEY trong môi trường; không ghi token vào repo.
docker compose -f docker/mem0_service/docker-compose.yml up -d --build
```

`auto` chọn HTTP khi có service token, local nếu không có.
`http` thiếu token hoặc backend được yêu cầu nhưng không khởi tạo được sẽ fail,
không tự đổi sang backend khác. Chỉ dùng `SUDO_MEM0_OPTIONAL=1` khi chủ động
chấp nhận semantic không hoạt động; không dùng tùy chọn đó để nghiệm thu benchmark.

### Worker vận hành

Worker không nằm trên reply path. Chạy định kỳ ở host với **cùng DB, transport và
collection** của ứng dụng. CLI đọc biến môi trường của tiến trình; có thể nạp `.env`
vào shell trước khi chạy.

```powershell
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3 --status
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3 --once --customer C-EXAMPLE
```

`--collection` chọn namespace khác mặc định. Local và HTTP cùng nhận namespace đó;
eval tách namespace theo run/arm/scenario, không dùng chung vector store giữa các lần chạy.
Worker có lease, retry giới hạn và giữ job `needs_reconcile` khi chưa xác nhận remote write.
Không coi queue còn pending/retry/dead-letter/unverified là đã đồng bộ xong.

### Xóa dữ liệu

`AgentRuntime.erase_customer` là đường trusted, không cho model gọi. SQL ghi tombstone,
xóa dữ liệu nghiệp vụ, scrub nội dung outbox và đánh dấu remote refs `deleted` trước
khi gọi remote. Recall bị chặn ngay cả khi Mem0 chưa xóa được.

Kết quả trả `store_is_clear` cho SQL và `semantic.complete` cho remote.
Lỗi remote giữ refs để retry và xuất hiện trong `unreachable`, không báo quên hoàn toàn.
MCP trusted `memory.erase` dùng cùng logic; không thể xóa checkpoint/vault ở tiến trình gọi.

```powershell
# Chỉ chạy cho yêu cầu xóa đã được xác minh; cũng xóa memory nghiệp vụ trong DB.
python -m ecommerce_callcenter_agent.memory.batch_worker --db .local/memory.sqlite3 --erase C-EXAMPLE
```

WAL, backups, trace xuất ra ngoài và CRM không tự biến mất. Không có backfill/rebuild
tự động cho các record cũ chưa được queue; bật semantic không đồng nghĩa dữ liệu cũ
đã được đồng bộ. Telemetry Mem0 bị tắt trước import; embedding có thể gửi nội dung
an toàn ra provider nên đây không phải hệ thống hoàn toàn offline.

### Eval

Runner drain worker sau mỗi call, trước call tiếp nối, và ghi preflight/postflight,
queue counts, unresolved refs cùng freshness vào `run.json`. Chỉ nhận một run semantic
khi manifest `completed`; `incomplete_semantic_sync` là diagnostic, không phải nghiệm thu.
Trace BTC giữ nguyên schema, `memory_writes` báo write nghiệp vụ, không coi enqueue
là remote write thành công. Lệnh xuất trace và chấm riêng: [run-eval.md](run-eval.md).
