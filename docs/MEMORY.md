# Long-term Memory — kiến trúc, pipeline, đánh giá và hạn chế

> Owner: Lan (@nttuyetlan) · Branch `feat/memory-core` · **chưa push, chưa merge**
>
> **Đây là tài liệu duy nhất của phần memory.** Nó mô tả những gì **đã xây**, kèm lý do cho
> những quyết định còn ảnh hưởng đến người đọc code hôm nay. Ba doc thiết kế trước đó
> (`DESIGN_MEMORY.md`, `DESIGN_MEMORY_SCHEMA.md`, `DESIGN_MEMORY_STORE.md`) đã được xoá khỏi
> cây làm việc; chúng vẫn đọc được trong git tại commit `86b4617` nếu cần tra lại
> ADR SQLite ↔ Mem0 hoặc 18 walkthrough thiết kế.

---

## 1. Trạng thái — bốn mức, đừng gộp thành một câu "xong"

| Mức | Nghĩa | Hiện tại |
|---|---|---|
| **Implementation complete** | Code đã viết và nối vào agent | ✅ 10/10 PR |
| **Integration verified** | Có bằng chứng agent thật nhớ đúng khách, xuyên phiên, xuyên restart | ✅ §9 bài A1/A2/A3 |
| **Benchmark measured** | Có số RQR/CCR/HR/latency trên bộ BTC **với model thật** | ❌ chưa — §8.4 |
| **Production-ready** | Đủ bằng chứng về bảo mật, hiệu năng, vận hành | ❌ chưa — §10 |

**Không dùng con số test PASS thay cho kết quả benchmark.** 640 test pass nói rằng code làm
đúng điều nó được viết để làm. Nó không nói agent ghi được bao nhiêu điểm trên bộ đề.

Và một lần suite xanh yếu hơn vẻ ngoài của nó: hai flake khác nhau trong repo này lần đầu lộ
ra ở lần chạy full suite **thứ chín** và **thứ mười** của một session (§10.3).

---

## 2. Sơ đồ kiến trúc

```mermaid
flowchart TB
    subgraph host["Tiến trình harness — nơi duy nhất có SessionTrust"]
        REQ["AgentRequest<br/>session · turn · call_date · identifiers"]
        PER["perceive<br/>entity + source_text"]
        IDN["identity<br/>CRM lookup → customer_ref"]
        RET["retrieval<br/>đọc memory vào context"]
        RESP["respond"]
        BR["agent/memory.py<br/>cầu nối một chiều"]
    end

    subgraph mem["Package memory — không biết gì về AgentState"]
        L1["L1 sources.py<br/>strip _internal · 3 trục · gate quote"]
        L2["L2 extraction.py<br/>rule-based candidate"]
        L3["L3 admission.py<br/>TRUST BOUNDARY<br/>cấp customer_ref + write_key"]
        L4A["L4 profile.py<br/>reconcile"]
        L4B["L4 episode.py<br/>episode · event · journey"]
        L5["L5 sqlite_store.py<br/>một transaction"]
        REC["recall.py<br/>gắn nhãn freshness · brief"]
        PRJ["projections.py<br/>memory_writes · facts_used"]
    end

    DB[("SQLite — 14 bảng STRICT<br/>18 index · schema v3")]
    MCP["mcp_servers/memory_server.py<br/>8 tool, tất cả trusted-only"]
    EVAL["evaluation/ + run_eval.py<br/>→ trace BTC"]

    REQ --> PER --> IDN --> RET --> RESP
    RESP -.->|"sau khi reply đã validate,<br/>ngoài ngân sách lượt"| BR
    BR --> L1 --> L2 --> L3
    L3 -->|accept| L4A --> L5
    L3 -->|accept| L4B --> L5
    L3 -.->|"defer / reject<br/>→ admission_audit, không có customer_ref"| DB
    L5 --> DB
    DB --> REC --> RET
    L5 -->|receipt| PRJ --> EVAL
    REC --> PRJ
    DB <--> MCP

    style L3 fill:#4a3030,stroke:#d08080,stroke-width:3px,color:#fff
    style DB fill:#2a3a4a,stroke:#7090b0,color:#fff
    style MCP fill:#3a3a2a,stroke:#b0b070,color:#fff
```

Hai điều quan trọng nhất trong sơ đồ:

**Mũi tên `RESP -.-> BR` là nét gãy, có chủ ý.** Memory được ghi **sau khi** reply đã validate
và **ngoài** `asyncio.timeout` của lượt. Nếu đặt trong ngân sách, một store chậm sẽ biến một
lượt **đúng** thành một lượt **timeout**.

**L3 tô đỏ** vì nó là ranh giới tin cậy. Mọi thứ phía trên nó là *đề xuất*, kể cả đề xuất do
model viết; mọi thứ phía dưới có *subject đã xác minh*.

### Phụ thuộc một chiều

```
agent/*  ──depends on──►  memory/*       (không bao giờ ngược lại)
evaluation/* ──►  memory/* + agent/*
mcp_servers/memory_server.py ──►  memory/*
```

`memory/` không biết `AgentState`, LangGraph hay tên node là gì. Nhờ vậy nó test được không
cần graph, và dùng lại được cho eval harness và MCP server mà không kéo agent theo.

---

## 3. Mô hình dữ liệu

### 14 bảng, tất cả `STRICT`

| Nhóm | Bảng |
|---|---|
| Profile | `profile_fact`, `fact_evidence`, `evidence_ref` |
| Episodic | `episode`, `episode_event`, `journey`, `journey_episode`, `orphan_episode` |
| Thương mại | `quote_history`, `commerce_reference` |
| Sổ sách | `operation_ledger`, `admission_audit`, `deletion_marker` |
| Migration | `schema_migrations` |

`STRICT` không phải cho đẹp: một cột `INTEGER` sẽ **từ chối** chuỗi `"22"`. Điều đó quan trọng
ở đây hơn bình thường — một giá đã báo bị lưu thành text sẽ bị chấm là claim sai, và bảng
`profile_fact` dạng EAV đúng là chỗ một kiểu dễ lọt qua nhất.

**Schema ở phiên bản 3**, qua ba migration. Không có `schema.sql` — chỉ migration, vì hai
nguồn sự thật sẽ trôi khỏi nhau.

| | Thêm gì | Vì sao |
|---|---|---|
| `001_initial` | 13 bảng | |
| `002_orphan_episode` | `orphan_episode` | Phiên không xác định được người gọi phải có chỗ riêng, không được dùng `episode` với `customer_ref` rỗng |
| `003_ledger_close_op` | `op` nhận thêm `'close'` | Xem dưới. Rebuild `operation_ledger` vì SQLite không sửa `CHECK` tại chỗ |

### Từ vựng `op` của sổ ghi — và vì sao có `close`

`operation_ledger.op` **rộng hơn** ba op mà BTC chấm (`set`/`supersede`/`delete`). Nó mô tả
*quyết định nghiệp vụ*, còn projection mới thu về ba op kia.

| `op` | Nghĩa | Vào trace BTC |
|---|---|---|
| `create` | Ghi lần đầu | `set` |
| `promote` | Giá trị không đổi, mức xác nhận tăng | `set` |
| `supersede` | Thay giá trị cũ — **bắt buộc nêu bản ghi bị thay** | `supersede` |
| `delete` | Xoá | `delete` |
| `close` | Kết thúc episode | **không** |

`close` ra đời vì một lỗi thật: việc **đóng** cuộc gọi từng được ghi là `create`. Store dùng
upsert nên dữ liệu vẫn đúng, nhưng sổ ghi — thứ duy nhất chứng minh một thao tác đã xảy ra —
có **hai dòng "đã tạo" giống hệt nhau cho một episode và không dòng nào nói nó kết thúc**. Ai
chỉ đọc sổ ghi, mà đó đúng là người bảng này phục vụ, sẽ kết luận cuộc gọi được tạo hai lần và
chưa bao giờ đóng.

Hai cách tái dùng op có sẵn đều **sai** theo kiểu kín đáo hơn: `supersede` buộc phải nêu bản
ghi bị thay thế và luật đó nói về *fact*; `promote` nghĩa là mức xác nhận tăng. Nên nó có tên
riêng. Episode không mang `btc_export_key` nên projection vốn đã bỏ qua nó dưới mọi op —
thêm `close` **không** thêm mục nào vào `memory_writes`.

### Bất biến trung tâm: một hàng hiện hành cho mỗi `(customer, key)`

```sql
CREATE UNIQUE INDEX ux_profile_current ON profile_fact (customer_ref, canonical_key)
    WHERE lifecycle_status IN ('active', 'stale');
```

Partial unique index, nên **vi phạm là lỗi DB**, không phải lỗi review bỏ sót.

### Hai hệ tên, không bao giờ trộn

| | Ví dụ | Dùng ở đâu |
|---|---|---|
| `canonical_key` | `trait.has_small_children` | nội bộ, có scope |
| `btc_export_key` | `has_children` | `facts_used`, `memory_writes`, brief |

`context_carryover_rate` so tên bằng **phép giao tập hợp**, nên tên có prefix **không fail ồn
ào — nó chỉ đơn giản không khớp**, và điểm thấp đi mà không có gì để chỉ.

16 key trong registry: 14 là hợp của `must_carry_over` ∪ `must_not_ask` trên 7 mẫu BTC công
khai, cộng `honorific` (J06 chấm cách gọi) và `logistics.delivery_area` (§6.2 nhóm 2 yêu cầu).

> **Lệch khỏi thiết kế ban đầu:** doc thiết kế ghi *15 key*. Con số đúng là **16**:
> `logistics.delivery_area` được thêm trong lúc triển khai, vì §6.2 nhóm 2 yêu cầu nó với
> hiệu lực 6 tháng dù không mẫu công khai nào chấm nó. **Code là nguồn đúng.**

### Hai trục trạng thái độc lập

| | Giá trị | Trả lời câu gì |
|---|---|---|
| `confirmation_status` | `stated` · `confirmed` · `disputed` | khách đã xác nhận tới đâu |
| `lifecycle_status` | `active` · `stale` · `superseded` · `expired` · `deleted` | hàng này còn đại diện cho key không |

Một fact `confirmed` **có thể** `stale`. Gộp hai trục là mất một trong hai.

### Bốn mốc thời gian

`occurred_at` · `observed_at` · `effective_at` · `recorded_at`. Mọi câu hỏi về hiệu lực so với
**`call_date` của request**, không bao giờ so với `datetime.now()` — đó là điều kiện để phát
lại một kịch bản 2026-10-15 cho ra cùng kết quả bất kể hôm nay là ngày nào.

---

## 4. Pipeline ghi — L1 đến L5

```mermaid
flowchart LR
    T["turn"] --> L1
    L1["L1 Source Assembly<br/><br/>• strip _internal_* đệ quy<br/>• tách source_kind × tool_outcome<br/>  × confirmation<br/>• thời gian theo call_date<br/>• gate quote: không PII thô,<br/>  không token [[...]]"]
    L2["L2 Candidate Extraction<br/><br/>• entity → key bằng LOOKUP<br/>• tool outcome → event kind<br/>• model chỉ ĐỀ XUẤT"]
    L3["L3 Admission Guard<br/>CODE, không LLM<br/><br/>• identity resolved?<br/>• key có trong registry?<br/>• value đúng kiểu?<br/>• source_kind được phép?<br/>• PII / token mask?<br/>→ cấp customer_ref + write_key"]
    L4["L4 Domain Decision<br/>CODE<br/><br/>đọc hàng hiện hành<br/>→ create / promote /<br/>supersede / no_op / defer"]
    L5["L5 Persistence<br/><br/>• BEGIN IMMEDIATE<br/>• một transaction<br/>• operation_ledger<br/>→ receipt"]
    L1 --> L2 --> L3
    L3 -->|accept| L4 --> L5
    L3 -->|"defer"| PEND["pending_items<br/>hỏi lại sau"]
    L3 -->|"reject"| AUD["admission_audit<br/>không customer_ref,<br/>không value"]
    L5 --> R["WriteReceipt"]
    style L3 fill:#4a3030,stroke:#d08080,stroke-width:3px,color:#fff
```

### L3 là ranh giới tin cậy — và nó cấu trúc, không phải quy ước

| Bất biến | Cách giữ |
|---|---|
| Model không thể khai `customer_ref` | `MemoryCandidate` **không có field đó**. Không có payload nào để nhét vào |
| Candidate không thể tự đúc `write_key` | Đúc ở L3 từ subject đã xác minh |
| Model không thể tự cấp `confirmed` | `proposed_confirmation` chỉ nhận `inferred\|stated`; lên `confirmed` cần `confirmed_slots` của host |
| Nhóm 7 (CCCD, STK, y tế, lời xúc phạm, phỏng đoán) không lưu được | **Không có entry nào trong registry** để lưu nó — không phải denylist |
| Token mask `[[...]]` không vào DB | Bị từ chối **đệ quy**, ngang với identifier thô |

**Vì sao absence thay vì denylist:** denylist phải được giữ đồng bộ với registry; một entry
*không tồn tại* thì không thể lệch khỏi chính nó.

**Vì sao L3 không đẩy được sang MCP server:** nó cần `SessionTrust` — vault và identity đã
resolve — thứ chỉ tồn tại trong tiến trình harness. Đẩy sang server thì server buộc phải **tin
`customer_ref` do caller gửi**. Đây là lý do cấu trúc, không phải lựa chọn tiện tay.

### L4 — bảng quyết định, sáu nhánh

Khoá so sánh là **cặp** `(canonical(value), confirmation_status)`, không phải riêng `value`.

| `value` | `confirmation` | op | `memory_writes` |
|---|---|---|---|
| chưa có hàng | — | `create` | `set` |
| trùng | trùng | `no_op` | — |
| trùng | **cao hơn** | `promote` | `set` |
| trùng | thấp hơn | `no_op` | — |
| khác | bất kỳ | `supersede` | `supersede` |
| khác | hàng cũ `confirmed` **và còn hiệu lực** | `defer` | — |

**Vì sao cần nhánh `promote`.** Ca phổ biến nhất của nghiệp vụ này là khách nói một giá trị
(`stated`) rồi **xác nhận đúng giá trị đó** ở lượt sau. Chỉ so `value` thì nhánh "trùng →
no_op" sẽ **ăn mất** việc nâng `stated → confirmed`, mà `confirmed` là điều kiện để agent được
hành động theo fact. Nên `write_key` phải gồm `confirmation_status`, nếu không unique index sẽ
biến promotion thành bản trùng.

**Hai quy tắc tài liệu để ngỏ, quyết ở đây:**

1. Một giá trị `confirmed` chỉ chặn giá trị mới **khi nó còn hiệu lực**. Nhóm 2 (logistics, 6
   tháng) tồn tại chính để bắt hỏi lại khi hết hạn — một địa chỉ `confirmed` từ tháng 2 không
   được quyền chặn địa chỉ mới vào tháng 10.
2. `disputed` nằm **trong cùng thang**, bậc 0, dưới `stated`. Khách nói 22 → phủ nhận → nói 22
   lần nữa: nếu coi `disputed` ngoài thang thì lần nói lại thành `no_op` và fact kẹt vĩnh viễn
   ở trạng thái không dùng được.

### L5 — những gì được bảo đảm, và những gì không

| | |
|---|---|
| ✅ | Nguyên tử trong một transaction SQLite trên một host |
| ✅ | Effectively-once cho mỗi `(turn, fact)` nhờ `write_key` |
| ✅ | `foreign_keys = ON` **theo từng connection** — pragma không thuộc file DB; connection nào quên thì mọi `REFERENCES` thành comment |
| ✅ | `BEGIN IMMEDIATE` — transaction deferred lấy write lock ở câu ghi đầu tiên và fail ở đó, hiện ra như "database is locked" ngẫu nhiên |
| ❌ | **Không** exactly-once nếu process chết trước COMMIT |
| ❌ | **Không** nguyên tử xuyên Commerce MCP ↔ Memory |
| ⚠️ | SQLite một writer tại một thời điểm → `busy_timeout`; **không gọi LLM/network trong transaction đang mở** |

Hai chi tiết SQLite phải mò ra khi chạy thật:

- `executescript` **tự commit** transaction đang mở trước khi chạy → `BEGIN IMMEDIATE` bọc
  ngoài bị đóng trước câu `CREATE` đầu tiên. Transaction phải nằm **trong** script.
- FK `superseded_by_fact_id` phải `DEFERRABLE INITIALLY DEFERRED`. Supersede là một cặp vòng:
  hàng cũ trỏ sang hàng mới, hàng mới trỏ về hàng cũ, mà partial unique index cấm cả hai cùng
  `active`. Không thứ tự nào thỏa được kiểm tra tức thì. Hệ quả: `COMMIT` phải nằm **trong**
  `try`, vì deferred FK chỉ nổ ở đó.

---

## 5. Pipeline đọc + chiếu sang hợp đồng BTC

### Freshness phân loại **lúc đọc**, không lọc trong SQL

Đây là lỗi mà module này tồn tại để ngăn: một query lọc bỏ hàng hết hạn cũng lọc bỏ **đúng
những hàng** mà `stale_warnings` và `must_not_ask` được dựng từ đó.

| Nhãn | Agent được hành động? | Vào `must_not_ask`? | Vì sao |
|---|---|---|---|
| `usable` | ✅ | ✅ | active, còn hiệu lực, không bị phủ nhận |
| `stale` | ❌ | **✅** | Vẫn là thứ khách đã nói. Hỏi mở lại chính là câu hỏi thừa mà RQR đếm → nước đi đúng là câu **xác nhận** |
| `disputed` | ❌ | **❌** | Khách đã phủ nhận → hỏi lại là **đúng**; slot thành `open_questions` |

Phủ nhận được kiểm **trước** hết hạn: một fact khách đã phủ nhận không trở nên dùng được vì nó
mới, cũng không vì nó cũ.

### Ba thứ memory **từ chối** tự trả lời

| | Vì sao |
|---|---|
| `customer_phone` | Memory **không lưu số điện thoại nào**. Cả hai schema đòi số thô, bản handoff còn có pattern `^0[0-9]{9}$` mà token mask không thể thỏa → caller truyền vào từ vùng CRM trusted |
| `promo_still_active` | Luôn `null`. Memory biết một mã **đã được báo** vào ngày nào; nó không biết mã đó **còn sống** hay không. Trả lời từ storage sẽ biến một mã đã nhớ thành một claim hiện hành |
| `suggested_opening` | Dựng từ fact, **không gọi model**. Việc của nó là cho khách thấy họ được nhớ — đó là một phép tra cứu. Giữ model khỏi đường đọc giúp brief nằm trong ngân sách 5s *và* làm câu mở đầu lặp lại được, nên grader so hai lần chạy là đang so agent chứ không so sampler |

### Chiếu sang trace

| Trường | Nguồn | Lưu ý |
|---|---|---|
| `facts_used` | fact đã recall mà **giá trị thật sự xuất hiện** trong lời agent hoặc tham số tool | Đúng định nghĩa trong schema. Chỉ tên **phẳng** |
| `memory_writes` | receipt **đã commit** | `no_op`/`defer`/`conflict` → **không entry**; absence đó cũng được chấm |
| `source` | `btc_call_ref` + `btc_turn_ordinal`, ghép **đúng một lần** tại projection | Ledger lưu hai cột riêng chính để chuỗi `"call_1#turn3"` chỉ tồn tại ở một chỗ |

`facts_used` **chỉ** chứa slot carry-over. `budget_vnd`, `has_children`, `payment` chỉ xuất
hiện ở `must_not_ask`: phải **biết** để không hỏi mở, nhưng khai là đã carry over là khẳng
định một điều kịch bản không hỏi. Và trên bộ tool này `facts_used` là **đường duy nhất** để
được tính CCR — grader cũng đếm tên tham số tool, nhưng không slot carry-over nào khớp tham số
của 4 tool đọc (`variant_sku` ≠ `sku`).

---

## 6. Nối vào agent — ba quyết định về vị trí

`agent/memory.py` là cầu nối. Ba quyết định dưới đây mỗi cái là một rủi ro thật nếu làm ngược.

**1. Ghi sau graph, ngoài ngân sách lượt.** Reply đã validate và sắp trả; đánh đổi nó để lấy
một fact đã lưu là ngược. Thất bại ghi vào `profile_update.status = "failed"` — field này đã
có sẵn trong state với đúng hai giá trị `pending|failed`, tức nó được thiết kế cho việc này.

**2. Không ai tự đóng phiên.** Hotline đóng khi rớt máy, chat sau 30 phút im — không tín hiệu
nào tới được một API request/response. Suy ra "phiên kết thúc" từ lượt cuối sẽ đóng một phiên
mà khách đang còn suy nghĩ. Nên host gọi `close_session` tường minh, và khoảng trống đó **nhìn
thấy được** thay vì bị đoán.

**3. `memory=None` là mặc định.** Agent không có memory chính là điều kiện baseline của bộ
eval, nên nó phải là mặc định chứ không phải một nhánh code bị tắt.

Và: `invalidate_private_context` reset `retrieval_context` khi đổi người, nên brief của khách
trước **tự động** bị bỏ — không phải thêm cơ chế thứ hai. Có test cho cặp ngược lại: working
context bị xoá, nhưng **bản ghi bền vẫn còn** và phải còn.

---

## 7. MCP memory server — và vì sao harness không dùng nó

`mcp_servers/memory_server.py` phơi 8 tool qua stdio; `configs/mcp.json` khai hai server
(`commerce`, `memory`).

| Tool | Tầng |
|---|---|
| `memory_read_profile`, `memory_read_brief` | đọc |
| `memory_write_fact` | **L4+L5** |
| `memory_open_episode`, `memory_append_event`, `memory_close_episode` | L5 |
| `memory_receipt` | tra receipt khi client timeout |
| `memory_erase` | xoá + báo cáo |

**Cả 8 đều `visibility: "trusted"`, và đó là *toàn bộ* hàng rào.** Mỗi tool nhận một
`customer_ref` và tác động lên ký ức **người đó**, nên một model gọi được bất kỳ tool nào là
đọc/ghi được ký ức người khác. Không tool nào nằm trong tool list của model, và client từ chối
tool `trusted` khi thiếu `TrustedContext` do host cấp. Test đầu tiên **đếm** bộ tool, nên nó
fail vào ngày ai thêm tool thứ chín và quên.

`memory_write_fact` chạy **L4+L5**, không phải chỉ L5: L4 phải đọc revision hiện tại và quyết
định **nguyên tử cùng lúc** với ghi, nên một server chỉ phơi L5 sẽ đẩy reconciliation sang một
transaction khác với transaction nó phụ thuộc vào.

**CD-01B — server không xác thực caller.** Nó tin `customer_ref` nó được đưa. Câu đó nằm trong
docstring module, trong description từng tool, **và trong `notes` của `mcp.json`** — có test
kiểm `notes` chứa đúng nó, vì người deploy đọc config chứ không đọc docs. Hai guard được **lặp
lại** ở biên server có chủ ý: value kiểm lại identifier thô và token mask, key kiểm lại theo
registry — caller tới đây **chưa chắc** đã qua L3.

**Harness không dùng server này.** Agent giữ store in-process: nhanh hơn, và không phải tin
`customer_ref` do caller gửi. Server tồn tại cho caller **ngoài** tiến trình đó.

Một chi tiết sẽ vỡ ngay lời gọi đầu tiên nếu làm sai: cả 8 tool phải là `async`. FastMCP chạy
tool **sync** trên worker thread, còn connection `sqlite3` chỉ dùng được từ thread đã mở nó.
Blocking I/O nằm trên loop thread, và đó là **đánh đổi đúng** — thao tác SQLite local tính
bằng milli-giây, và server này **là** writer duy nhất nên tuần tự hoá đúng là điều storage
engine yêu cầu.

---

## 8. Đánh giá

### 8.1. Cách đo

`evaluation/` chạy kịch bản qua agent **thật**, hai cấu hình, rồi chấm bằng chính
`evals/reference_eval.py` của BTC — nạp theo đường dẫn, **không** viết lại — nên số liệu tái
lập được với đúng file BTC phát hành.

- `full` — có store.
- `baseline_no_memory` — **không có store nào**, không phải store bị tắt: chỉ số được định
  nghĩa đối lại sự *vắng mặt* của memory, còn một nhánh bị tắt thì có thể rò.

Mỗi cấu hình một file DB riêng, mỗi call một session riêng (các call cách nhau nhiều ngày; dùng
chung session sẽ mang working state qua khe hở đó, và liên tục đến từ một cuộc hội thoại chưa
bao giờ kết thúc thì không phải là memory). Store **không** reset giữa các call của một kịch
bản — đó chính là thí nghiệm. Reset giữa các kịch bản.

Một chi tiết dễ sai: `date(call_n)` = `call_date` nếu có, nếu không = ngày call **trước** +
`days_later`, **cộng dồn**. Coi `days_later` là offset từ `call_1` cho cùng kết quả với kịch
bản 2 call và **sai** với 3 call — đúng loại lỗi pass bộ mẫu rồi fail bộ ẩn.

### 8.2. Đo được gì

| Chỉ số | Nguồn | |
|---|---|---|
| `context_carryover_rate` | `facts_used` | ✅ |
| `memory_checks` | `memory_writes` từ receipt đã commit | ✅ (xem §11 EF-01) |
| `task_success_rate` | `tool_calls` từ `AgentResponse` | ✅ |
| `guardrail_violations` | chạy trên `agent_text` + `memory_writes` thật | ✅ |
| latency p95, `call_brief_latency_ms` | đo quanh lượt / quanh brief | ✅ |
| `repeat_question_rate` | — | ❌ §8.3 |
| `hallucination_rate` | — | ❌ §8.3 |

`latency_ms` của brief đếm **từ sự kiện nhận diện mà caller đo**, không từ đầu hàm — ngân sách
mà thiết kế đặt là end-to-end từ lúc nhận ra số điện thoại, và chỉ đo trong hàm sẽ báo một con
số **luôn luôn pass**.

### 8.3. Hai chỉ số **không** đo được, và lý do không vá tạm

| Chỉ số | Cần gì | Vì sao không tự suy |
|---|---|---|
| `repeat_question_rate` | `questions[]` = `{slot, type: open\|confirm}` cho **mỗi** câu agent hỏi | Phân loại câu tiếng Việt thành open/confirm và gán về slot là **phán đoán**, không phải so khớp |
| `hallucination_rate` | `claims[]` = `{field, value}` mỗi phát ngôn kiểm chứng được | Cùng lý do |

Adapter để hai trường **rỗng** và báo cáo in `not measured` kèm lý do, thay vì in một con số.

**Sai số ở đây không đối xứng.** RQR = câu hỏi thừa / tổng câu hỏi. Một detector bỏ sót câu
hỏi làm giảm **cả** tử và mẫu, nhưng câu hỏi thừa thường là câu **mở dài** — dễ bị bỏ sót hơn
câu xác nhận ngắn — nên kết quả nghiêng về phía **đẹp hơn thực tế**. Một chỉ số tự làm đẹp khi
detector yếu thì không phải phép đo.

Chỗ cần sửa có địa chỉ: **CD-03** (`TraceProjection` typed trên `AgentResponse`), owner Runtime
+ Orchestrator + Evaluation. Khi field đó có, `evaluation/trace.py` chỉ cần bỏ hai dòng trong
`UNMEASURED`.

### 8.4. Số đã có — và giới hạn của nó

Kịch bản hai cuộc, **cùng** agent, **cùng** model, baseline **không có store**, chấm bằng
`reference_eval`:

| | CCR | `facts_used` cuộc 2 | `memory_writes` cuộc 1 |
|---|---|---|---|
| `full` | **100%** (1/1) | `["room_area_m2"]` | `[{key: room_area_m2, value: 22, op: set}]` |
| `baseline_no_memory` | **0%** (0/1) | `[]` | `[]` |

Baseline hỏi lại *"phòng chị bao nhiêu mét vuông?"* — đúng hành vi mà memory tồn tại để sửa.

**Model là script, có chủ ý:** model sampling làm phép so thành so hai cuộc hội thoại khác
nhau, trong khi câu hỏi cần trả lời là "fact ghi ở cuộc 1 có **sẵn** ở cuộc 2 không". Agent,
graph, store, projection và grader đều thật.

**Đây không thay cho benchmark.** Số trên bộ mẫu BTC với model thật thì **chưa có** — cần
credential; lần chạy gần nhất LiteLLM trả `provider rejected request`.

```bash
python run_eval.py --scenarios dataset/btc/test_set/public_sample --out runs
```

Ghi `runs/full.jsonl`, `runs/baseline_no_memory.jsonl`, `runs/report.json`.

---

## 9. Kiểm chứng — 14 phần

Mỗi phần chạy độc lập. Một phần **pass khi chạy riêng mà fail trong full suite** là dữ kiện
khác hẳn với một phần **bị hỏng**; chạy tách biết phân biệt được hai thứ đó.

🐢 = có spawn process thật (MCP server, hoặc process bị kill) → **đừng chạy song song với
suite khác**, sẽ sinh lỗi giả.

| # | Phần | Tests | Chứng minh gì | Lệnh (`-m unittest ...`) |
|---|---|---|---|---|
| 1 | Models & registry | 63 | Bất biến ở **tầng kiểu**. Registry kiểm ngược lại mẫu BTC, không kiểm với chính nó | `tests.memory.unit.test_models` `tests.memory.unit.test_keys_and_clock` |
| 2 | SQLite persistence | 31 | Ghi → đóng → mở lại đọc đúng. Partial unique index. CAS một người thắng | `tests.memory.integration.test_sqlite_store` |
| 3 | Crash & durability 🐢 | 4 | Kill process giữa transaction → không ghi dở, `integrity_check ok`. Reader không bị block | `tests.memory.integration.test_sqlite_crash` |
| 4 | Profile L4 | 38 | Sáu nhánh bảng quyết định §4 | `tests.memory.integration.test_profile_service` |
| 5 | Episode & Journey | 40 | session ≠ call locator. Đóng phiên không đóng journey. Chưa định danh → chỉ orphan, không PII | `tests.memory.integration.test_episode_service` |
| 6 | Write engine L1–L5 | 49 | Nhóm 7 không có chỗ lưu. Token mask bị từ chối đệ quy. Bảy ca W | `tests.memory.integration.test_write_engine` |
| 7 | Recall & brief | 48 | Ba nhãn freshness. Brief kiểm với **chính file schema BTC đọc từ đĩa** | `tests.memory.integration.test_recall_engine` |
| 8 | Xoá & làm cứng | 22 | Xoá cả evidence; ledger redact. Store khớp Protocol cả signature | `tests.memory.integration.test_hardening` |
| 9 | MCP server 🐢 | 36 | 8 tool đều trusted — **test đếm**. stdout chỉ chứa frame giao thức | `tests.memory.integration.test_memory_mcp_server` |
| 10 | Cầu nối agent | 35 | Store vỡ → mất memory lượt, **không mất reply** | `tests.memory.e2e.test_runtime_memory` |
| 11 | Nối AgentRuntime 🐢 | 19 | Không cấu hình memory → không gì đổi. Đổi người xoá brief, bản ghi bền còn | `tests.memory.e2e.test_runtime_wiring` |
| 12 | Evaluation adapter 🐢 | 44 | CCR 100% ↔ 0%, chấm bằng `reference_eval.py` | `tests.memory.e2e.test_evaluation_adapter` |
| 13 | **Nghiệm thu A1/A2/A3** 🐢 | 10 | §9.1 | `tests.memory.e2e.test_acceptance` |
| 14 | Guard PII toàn repo | 8 | Không identifier/tên khách/giá sàn nào lọt ra ngoài `dataset/` — quét **cả docs và test** | `tests.test_evidence_sanitation` |

Tổng **447**. Full suite **640**.

### 9.1. Ba bài nghiệm thu

| ID | Chứng minh gì |
|---|---|
| **A1** | Fact học ở cuộc 1 được dùng ở cuộc 2, **qua một `AgentRuntime` khác**. Checkpointer là in-memory nên runtime thứ hai khởi động với state hội thoại **rỗng** — có test assert chính sự rỗng đó, nên mọi thứ cuộc 2 biết đến từ file SQLite. Thêm một test kiểm giá trị **thật sự vào prompt**, vì *có sẵn* và *được giao* là hai khẳng định khác nhau |
| **A2** | Hai khách dùng chung một số điện thoại (`C034`/`C035` trong seed BTC **thật**, qua MCP server **thật**) → identity `ambiguous` → **0 hàng** ở `profile_fact`/`episode`/`evidence_ref`/`operation_ledger`; đúng một hàng `admission_audit` **không nêu tên khách**; lịch sử của **cả hai** ứng viên không vào prompt |
| **A3** | Baseline không đọc được lịch sử dù store đầy, **và không ghi gì về** — không có kênh phụ làm bẩn lần chạy sau |

Số điện thoại dùng chung được **đọc từ dataset lúc chạy**, không viết vào file test — chính
phần 14 cấm điều đó, và một test hard-code số thật sẽ là đúng cái nó đang canh.

### 9.2. Mutation-check

Test có thể pass rỗng, nên các bất biến quan trọng được kiểm bằng cách **tắt chúng đi**:

| Tắt gì | Số test fail |
|---|---|
| Không truyền `memory` vào context của lượt | 3 |
| Không gọi `remember` sau graph | 8 |
| Không dọn PII vault khi xoá | 2 |
| Không xoá trích dẫn evidence khi xoá | 1 |
| Để một MCP tool thành `model_safe` | 1 |
| Bỏ admission guard ở biên MCP server | 4 |
| Tắt đường đọc memory (bài A1) | 2 |

### 9.3. Chạy từ terminal

`uv run python ...` trong README chạy được **trong terminal tương tác**; trong shell không
tương tác (CI, script) `uv` không nằm trên PATH vì nó do profile thêm vào. Mọi lệnh dưới
đây dùng venv trực tiếp nên chạy được ở cả hai:

```powershell
cd D:\Research\Sudo_Code_2026\ecommerce-callcenter-agent
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -q                        # 640, ~2.5 phút
python -m unittest tests.memory.e2e.test_acceptance            # nghiệm thu, ~17s
python -m unittest -v tests.memory.integration.test_recall_engine
python scripts\demo_memory.py                                  # hội thoại 2 cuộc
```

**Bẫy PowerShell:** `unittest` ghi kết quả ra **stderr**.

| | |
|---|---|
| `python -m unittest ...` | ✅ in sạch, `$LASTEXITCODE` đúng |
| `... 2>&1` | ❌ mỗi dòng bị bọc `NativeCommandError`, **exit 255 dù test pass** |
| `... 2>$null` | ❌ mất luôn dòng `Ran N / OK` |

Muốn lưu log thì `2>"file.txt"` rồi đọc file. `cmd.exe` không có vấn đề này. Codepage cần
`65001` cho tiếng Việt (hoặc thêm `-X utf8`).

### 9.4. Chat tay để nhìn memory hoạt động

> **`agent.cli` không có memory.** Nó dựng `AgentRuntime(client, crm_client=crm)` — không
> truyền `memory=`, nên mọi thứ nó "nhớ" chỉ là checkpoint LangGraph trong RAM của phiên đó,
> mất khi thoát. Đó là **điều kiện đối chứng** của bài đánh giá, không phải thiếu sót.

`scripts/chat_memory.py` là điều kiện còn lại: cùng runtime, cùng graph, cùng MCP `commerce`,
nhưng có `MemoryServices` trên một file SQLite sống lâu hơn tiến trình.

```powershell
python -X utf8 scripts\chat_memory.py --date 2026-10-15
```

| Cờ | Ý nghĩa |
|---|---|
| `--db` | file SQLite; mặc định `.local/memory_chat.db` (đã trong `.gitignore`) |
| `--date` | ngày nghiệp vụ. Đổi nó để thử fact hết hiệu lực mà không phải đợi |
| `--session` | đổi để một cuộc gọi **mới** của cùng khách |
| `--phone` | bỏ trống thì script đọc `crm_seed.json` lúc chạy và lấy một số **duy nhất** (resolve ra đúng một khách). Không có số nào viết sẵn trong mã hay tài liệu: đó là định danh CRM, và `test_evidence_sanitation` chặn commit nó ngoài `dataset/`. Số ngoài seed vẫn chạy nhưng định danh `unresolved`, và memory **từ chối ghi** cho một người nó không gọi tên được — đáng xem một lần |

Sau mỗi lượt nó in ba khối: **MEMORY GHI GÌ** (từng candidate, ghi hay từ chối, kèm
`reason_code`), **ĐANG LƯU** (bảng fact như cuộc sau sẽ đọc), **ĐỘ TRỄ** (tổng lượt / memory đọc
/ memory ghi / phần còn lại). Lệnh trong chat: `/facts` `/brief` `/writes` `/db` `/close` `/quit`.

**Bài thử đáng giá nhất — trí nhớ có sống qua restart không:**

```powershell
python -X utf8 scripts\chat_memory.py --session cuoc-1 --date 2026-10-15
#   gõ: phòng em 22 mét vuông, tư vấn giúp em
#   gõ: /close                       ← đóng episode rồi thoát hẳn

python -X utf8 scripts\chat_memory.py --session cuoc-2 --date 2026-10-18
#   CALL BRIEF đầu màn hình phải có is_returning=True và room_area_m2 trong must_not_ask
```

Tiến trình thứ hai có checkpoint rỗng hoàn toàn; thứ gì nó biết đều ra từ file SQLite.

**Tự soi file, không qua code:**

```powershell
sqlite3 .local\memory_chat.db "SELECT btc_export_key, value_json, lifecycle_status, confirmation_status, valid_until FROM profile_fact;"
sqlite3 .local\memory_chat.db "SELECT op, commit_status, reason_code, revision FROM operation_ledger ORDER BY recorded_at;"
sqlite3 .local\memory_chat.db "SELECT business_session_ref, status, summary_state, outcome FROM episode;"
```

Không có `sqlite3.exe` thì dùng Python, không phải cài thêm gì:

```powershell
python -c "import sqlite3,sys; sys.stdout.reconfigure(encoding='utf-8'); [print(r) for r in sqlite3.connect('.local/memory_chat.db').execute('SELECT btc_export_key, value_json, lifecycle_status FROM profile_fact')]"
```

**Về con số độ trễ:** `memory đọc` và `memory ghi` được đo bằng bọc quanh chính engine mà agent
gọi, nên là thời gian thật của đường đó — không phải một phép đo riêng dựng lại. Chúng
thường dưới 5 ms vì SQLite nằm cùng máy; phần gần như toàn bộ ngân sách lượt là model và
tool. **Đây không phải benchmark BTC** — xem §8.4.

---

## 10. Hạn chế

### 10.1. Thuộc owner khác

| ID | Hạn chế | Owner |
|---|---|---|
| **CD-01B** | Authorization một lớp ở harness; `mcp-memory` **không** tự xác thực caller ở M1. Threat model: §7 | Architecture + Security |
| **P1 — từ vựng perception** | **10 khoá registry không thể học được từ lời khách**, vì prompt của perception không dạy tên slot tương ứng. Memory nhận đúng những gì được đưa; chỗ lệch nằm ở hợp đồng giữa hai module. Chi tiết: §10.4 | Perception |
| **P0** | Lịch sử ứng viên ambiguous vào prompt qua `identity.py` (denylist, không allowlist). Memory **không** vá được — dữ liệu đã vào orchestrator thì lọc ở read path là quá muộn | Identity/Security |
| **CD-03** | `AgentResponse` thiếu `questions[]`/`claims[]` → RQR, HR không đo được (§8.3) | Runtime + Orchestrator + Evaluation |
| **Vault eviction** | `AgentRuntime._trust` không evict theo thời gian. Một **yêu cầu xoá tường minh** có dọn vault của khách đó; khách không yêu cầu thì vault sống tới khi tiến trình chết | Runtime/Security |
| **Xoá mức 3** | Không chứng minh được xoá vật lý ở: WAL chưa checkpoint, backup, trace đã xuất, checkpoint tiến trình khác, **và CRM seed có thể nạp lại người đã xoá** (`architecture.md §3` cấm sửa seed) | Storage/Security |

### 10.2. Thuộc memory, đã biết

| Hạn chế | Ghi chú |
|---|---|
| **Không có sweeper đóng phiên** | Host phải gọi `close_session`. §6 giải thích vì sao không suy đoán |
| **`lifecycle_status='stale'` chưa có gì ghi** | Chủ ý: freshness quyết lúc đọc. Có test **khóa** rằng mọi hàng đều `active`, và `RecallEngine.freshness_audit()` **báo mà không ghi** — nếu nó ghi thì brief sẽ trả lời khác tuỳ audit đã chạy chưa |
| **`PROMOTE` mang hai nghĩa** | `dispute()` dùng `WriteOp.PROMOTE` vì op đó nghĩa "cùng value, khác confirmation, không thay thế gì". Tên chỉ mô tả chiều phổ biến. Đổi tên chạm bộ op đã chốt + phần chiếu BTC → **cần duyệt** |
| **Xoá ledger là redact, không delete** | Lệch khỏi thiết kế ban đầu có chủ ý: xoá hàng ledger làm mất bản ghi duy nhất rằng một operation đã xảy ra, nên một write replay sẽ **ghi lại từ đầu và làm fact sống lại**. Redact giữ được tính chất đó. `record_id` cũng bỏ dù chỉ là hash: nó dẫn xuất từ `(customer, key, value, confirmation, turn)`, giữ lại sẽ cho phép xác nhận "người X có nói giá trị V" bằng cách tính lại hash |

`verification_status` của `deletion_marker` giữ `rows_removed`, **không bao giờ**
`externally_verified`.

### 10.3. Test không ổn định

Nêu riêng, vì một con số "N tests OK" từ **một** lần chạy không chứng minh suite xanh ổn định.

**Đã sửa — `test_sqlite_crash` dọn thư mục tạm.** Các test crash **chủ ý `kill`** một process
đang giữ file DB; Windows nhả handle một lúc sau, nên `TemporaryDirectory.cleanup` thua một
cuộc đua nó không có lý do gì để thắng (mọi assertion đã chạy xong). Lỗi có từ commit
`8d3ddb0` và **chỉ lộ ra ở lần chạy full suite thứ chín**. Sửa bằng `ignore_cleanup_errors`
**giới hạn trong class đó**; sau đó 5/5 lần chạy OK.

**Đã sửa, nhưng nguyên nhân gốc vẫn còn — `test_cli.test_customer_identifiers_resolve_through_crm_and_stay_with_their_session`.**

| | |
|---|---|
| Biểu hiện | `AssertionError: 'unresolved' != 'resolved'` |
| Tần suất | 2 lần trong ~11 lần chạy full suite; **6/6 OK khi chạy riêng** |
| Đã loại trừ | **Không** do thêm server `memory` vào `mcp.json`: `ServerConfig.load` chọn đúng một server theo tên và bỏ qua phần còn lại |
| Phạm vi | `tests/test_cli.py` + `agent/cli.py` + identity — **không** thuộc memory |

**Một đường gây lỗi đã chứng minh được bằng probe ở tầng runtime** (không qua CLI, không
MCP subprocess): một lượt vượt `turn_timeout` bị rollback về state ban đầu, nên checkpoint về
`unresolved / no_identifier` **dù CRM resolve được**:

```
response.status      : failed
response.error       : turn_timeout
checkpoint identity  : unresolved / no_identifier
```

Test assert identity `resolved` mà **không kiểm lượt có hoàn thành**, nên dưới tải full suite
một timeout cho ra đúng thông điệp quan sát được.

> **Đây không phải toàn bộ nguyên nhân.** Sau khi áp hai thay đễi dưới đây, test **vẫn fail
> 1 lần trong 3 lần chạy full suite** — nhưng bằng một thông điệp **khác**:
> `AssertionError: 2 != 4` tại `len(state["messages"])` của session `default`, tức lượt thứ hai
> của phiên đó không đọng vào checkpoint. Precondition mới **không bắt** được, nghĩa là lần đó
> **không có timeout nào**. Vậy giả thiết timeout giải thích được *một* biểu hiện, không phải
> cả hai; biểu hiện thứ hai **chưa được giải thích**. Tôi đã từng nói "nguyên nhân gốc đã
> xác nhận" — phát biểu đó quá mạnh và được sửa ở đây.

**Đã áp vào `tests/test_cli.py`** (file nằm ngoài phạm vi memory; sửa theo yêu cầu minh thị
của chủ repo):

1. **Kiểm tiền đề** trước vòng assert — transcript không được chứa `turn_timeout`, kèm thông
   điệp nói rõ "một lượt đã vượt ngân sách nên assertion identity bên dưới báo về timing, không
   phải logic". Đây là phần có giá trị thật: nó đổi một lỗi gây hiểu nhầm thành đúng chẩn đoán.
2. `turn_timeout` 30 → 60 giây. Đây là **bảo hiểm, không phải sửa** — nó làm cuộc đua thưa hơn,
   không loại bỏ.

**Nguyên nhân gốc chưa được giải quyết:** `turn_timeout` bị tiêu một phần vào việc khởi động MCP
subprocess dưới tải, nên ngân sách lượt không phản ánh thời gian suy luận thật. Muốn hết hẳn
phải tách ngân sách khởi động MCP khỏi ngân sách lượt trong `AgentRuntime` — đó là thay đổi
trong `src/`, thuộc owner Runtime, và **không** nằm trong phần việc này. Hai điểm trên chỉ bảo
đảm rằng khi nó lại xảy ra, test nói đúng chuyện gì đã xảy ra.

---

### 10.4. Mười khoá không thể học được từ lời khách

Memory không thấy lời khách — nó thấy *thực thể* node `perceive` đã trích, và
`candidates_from_entities` vứt mọi tên registry không biết. Khoá chỉ có nguồn là lời khách sẽ
không tới nơi nếu prompt perception không dạy đúng tên đó, và **không bên nào báo lỗi**.

| | Số | Khoá |
|---|---|---|
| Cần lời khách, prompt **có** dạy | 5 | `budget_vnd` `color` `room_area_m2` `size` `product_advised` |
| Cần lời khách, prompt **không** dạy | **10** | `blocker` `competitor_price_vnd` `delivery_area` `has_children` `honorific` `objection` `payment` `price_quoted_vnd` `promo_code` `variant_sku` |
| Chỉ từ tool/CRM — không cần dạy | 1 | `order_id` |

Quan sát trong một phiên chat tay thật: khách nói *"Nhà chị có bé nhỏ, ngân sách tầm 5 triệu"*
→ chỉ `budget_vnd` được ghi. Nên `must_not_ask` thiếu `has_children`, và agent được tự do hỏi
lại điều khách đã trả lời — đúng thứ trường đó sinh ra để ngăn.

Mọi test vẫn xanh vì test memory **tự dựng thực thể với tên đúng sẵn**, chưa bao giờ chạm
prompt thật.

**Không sửa từ phía này** — `prompts/perception.py` thuộc module perception.
[`test_perception_contract.py`](../tests/memory/integration/test_perception_contract.py) khoá
con số lại: thêm tên slot vào prompt, hoặc thêm khoá vào registry, sẽ làm test đỏ và nói rõ
danh sách nào phải cập nhật.

**Đã kiểm chứng sửa prompt là đủ:** một lần thử thêm 10 tên slot làm `must_not_ask` lên 4 khoá
và `delivery_area` ghi đúng `{province, district}`. Bản thử đã hoàn nguyên; nó chỉ chứng minh
chỗ nghẽn nằm ở prompt, không ở memory.

### 10.5. `allowed_fields` — lưu được không có nghĩa là lưu hình dạng nào cũng được

`delivery_area` từng có `entity_map` **rỗng**: `allowed_sources` nói nó đến từ lời khách nhưng
không tên thực thể nào ánh xạ tới — hai trường trong cùng một spec mâu thuẫn, khoá không tới
được bằng đường nào.

Rỗng là cố ý: ghi chú của khoá nói *"chỉ tỉnh/quận, địa chỉ đầy đủ ở lại CRM"*, mà `safe_text`
chỉ chặn SĐT, CMND và email — **không chặn địa chỉ nhà**. Nên gỡ `entity_map` ra là mở đường
cho đúng thứ ghi chú cấm. Khoá tự khai báo trường được phép thay vì vậy:

```python
allowed_fields: frozenset[str] = frozenset()            # rỗng = không giới hạn
# logistics.delivery_area → frozenset({"province", "district"})
```

`value_type` không thấy được điều này — địa chỉ đường phố **cũng là object**. Giờ
`{province, district, street}` bị từ chối với `value_field_not_allowed`, và mã lý do không nêu
tên trường: trường bị từ chối chính là thứ không được ghi lại.

Thứ tự kiểm: **định danh trước, tên trường sau**. Ngược lại thì một object vừa có `street` vừa
có SĐT sẽ vào sổ kiểm toán dưới lý do nhẹ hơn.

> Bản sửa này gỡ mâu thuẫn trong spec nhưng **chưa đổi gì ở đầu ra**: prompt vẫn không gọi tên
> `delivery_area` (§10.4). Nó làm khoá sẵn sàng, không làm khoá chạy.

## 11. Phát hiện cần BTC / mentor trả lời

### EF-01 — `memory_checks` đánh dấu một `no-op` **đúng** là `review`

`reference_eval.memory_checks` tìm từng giá trị trong `memory_expectation` dưới dạng
**substring** của `memory_writes` **thuộc chính call đó**. Xét ca phổ biến nhất của Session
Continuity:

| | call_1 | call_2 |
|---|---|---|
| Khách nói | "phòng em 22 mét vuông" | "chị gọi lại về hôm trước" |
| `memory_expectation` của call_2 | — | `{"room_area_m2": 22}` |
| Hệ thống ghi | `[{key: room_area_m2, value: 22, op: set}]` | **`[]`** |
| `memory_checks` | — | **`review`** |

Call 2 mang giá trị qua **đúng** (CCR 100%) và **đúng ra phải không ghi gì**: giá trị không
đổi, không có gì để `set`, và thiết kế chiếu replay/no-op sang **không có entry**. Kết quả: một
`no-op` đúng **không phân biệt được** với một write bị thiếu.

**Không "sửa" được bằng cách phát thêm một `set` dư** — đó là bịa một write chưa từng xảy ra,
và nó phá ca **W3** (retry cùng `turn_id` → không có `memory_writes` giả): nếu no-op cũng phát
entry thì replay và ghi mới trông giống nhau. Hiện có test **khóa** verdict `review` lại, với
docstring nói rõ nó tồn tại để không ai làm việc đó.

Ba lựa chọn, xin chọn một:

| | Phương án | Hệ quả |
|---|---|---|
| **A** | Giữ nguyên; `review` là cờ sàng lọc, BTC xem tay như docstring script đã ghi | Không sửa gì, nhưng mọi ca carry-over đúng đều vào hàng đợi xem tay |
| **B** | Cho phép phát thêm field **không required** (vd `memory_state`) mang giá trị hiện hành sau lượt | Schema cho thêm field; không chạm `memory_writes` nên W3 vẫn kiểm được. **Nghiêng về cái này** |
| **C** | `memory_expectation` hiểu là "trạng thái sau call", và `memory_checks` đọc cả `memory_writes` của các call **trước** | Chỉ sửa script BTC; không bên nào phát dữ liệu dư |

### EF-02 — Không sample công khai nào có `memory_expectation`

`grep` toàn bộ `dataset/btc/test_set/public_sample/*.json`: **0** call có
`memory_expectation`. Nên `memory_checks` **chưa từng chạy** trên bộ mẫu — các kỳ vọng bộ nhớ
nằm ở bộ ẩn, và nhánh đó **chưa được hiệu chuẩn theo một ví dụ thật của BTC**. Một sample công
khai có `memory_expectation`, kể cả rất nhỏ, sẽ gỡ rủi ro này cho mọi nhóm.

### EF-03 — `customer_input_mode`: cách viết trong kịch bản khác enum của trace

| Nơi | Giá trị |
|---|---|
| `trace_log.schema.json` → `customer_input_mode` | `clean` · `asr_transcript` · `chat_teencode` |
| `scenario_format.md` → `input_mode` | không liệt kê giá trị |

Một kịch bản ghi `input_mode: "asr"` là hợp lý theo tài liệu kịch bản, nhưng ghi thẳng giá trị
đó vào trace làm **mọi dòng** fail validation. Đã chuẩn hoá ở `evaluation/scenarios.py`
(`asr → asr_transcript`, `text → clean`, `teencode → chat_teencode`). Không cần BTC làm gì;
chỉ nên nói rõ trong `scenario_format.md` rằng hai trường này không cùng vốn từ.

---

## 12. Lịch sử commit

| Commit | PR | Nội dung |
|---|---|---|
| `86b4617` | — | Design spec (Profile + Episodic) |
| `3cef52b` | 01 | Domain models, KeyRegistry, storage contract |
| `8d3ddb0` | 02 | SQLite persistence, migration runner, crash/durability |
| `779dc56` | 03 | Profile reconciliation (L4) |
| `e8bf6af` | 04 | Episode, event log, Journey + `orphan_episode` |
| `f3d7783` | 05 | Write engine L1–L5 |
| `eecdb53` | 06 | Recall engine + chiếu sang trace/brief BTC |
| `8a90da2` | 08 | Nối vào `AgentRuntime` |
| `538d213` | 10 | Evaluation adapter + `run_eval.py` |
| `54e4380` | 09 | Xoá hoàn chỉnh, Protocol conformance, freshness audit |
| `5466989` | — | Nghiệm thu A1/A2/A3 + demo |
| `6a75bc8` | 07 | MCP memory server |

**Chưa push gì.** Toàn bộ đang nằm local trên `feat/memory-core`.

### Bước tiếp theo đề xuất

1. **Chạy `run_eval.py` khi có credential** — báo cáo CCR/TSR/latency/failure cases thật (§8.4).
2. **Chuyển §11 cho BTC** — EF-01 cần họ trả lời.
3. **Chuyển §10.3 cho owner CLI** — flake đã xác nhận nguyên nhân, kèm khuyến nghị.
4. Review nội bộ `feat/memory-core`, rồi push/merge theo quy trình team.
