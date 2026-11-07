# Sales Agent có Memory — Một vòng điều phối, một đường thực thi

> **Thiết kế đề xuất để review. Chưa thay đổi code runtime.** Bản này thay các phương án sáu/tám node trước đó. Các phương án đó chưa làm rõ đủ một execution path duy nhất.
>
> **Chốt nguyên tắc:** giữ tên node cũ khi đúng vai trò; graph biểu diễn vòng điều phối, không biểu diễn mọi module. Mọi capability I/O do Orchestrator yêu cầu đều đi qua **một executor `tool`**, rồi **một điểm nhận kết quả `observe`**. Policy, working, quote và summary là function/module, không phải agent hay node riêng.

**Xem nhanh:** [Graph](#2-graph-được-định-nghĩa-lại) · [Node/function](#3-node-và-function) · [Binding và routing](#4-binding-routing-và-execution-không-phải-ba-agent) · [End-to-end](#6-luồng-end-to-end) · [Memory/persistence](#7-memory-persistence-và-quyền-sở-hữu).

## 1. Hiện tại có rối không?

**Có, ở tầng orchestration. Không có nghĩa toàn bộ logic nghiệp vụ sai.**

Graph hiện tại có 13 node trong `agent/harness.py`: perceive, orchestrator, identity, retrieval, handoff, dispatch, capability_result, tool, observe, respond, working, quote, summarise.

Các thành phần đang ở nhiều mức khác nhau nhưng cùng hiện thành node:

| Mức trách nhiệm | Ví dụ hiện tại | Điều cần sửa |
|---|---|---|
| Điều phối/quyết định | Orchestrator | Giữ một điểm quyết định tiếp theo |
| Thực thi capability | Identity, retrieval, handoff, commerce tool | Một execution contract và một executor; không mỗi capability thêm một nhánh graph |
| Protocol bookkeeping | Dispatch, capability_result, Observe | Phân loại/pairing là function; giữ Observe làm điểm áp outcome |
| State/context helpers | Working, quote, summarise | Gọi đúng boundary, không mặc định cần checkpoint node độc lập |

**Binding tool là bình thường:** model cần biết schema tool nó được gọi. Sự phức tạp không đến từ `.bind_tools`/native tool schemas, mà từ việc không phân biệt lựa chọn action, thực thi action, xử lý kết quả và cập nhật context.

Đây là lựa chọn giảm cognitive load, không phải kết luận đã benchmark tối ưu. Không có “chuẩn sales agent phải có 5 node”. Chỉ giữ thêm node khi có nhu cầu routing/checkpoint/recovery độc lập được chứng minh.

## 2. Graph được định nghĩa lại

**Chỉ 5 registered nodes, giữ tên hiện có:** `perceive`, `orchestrator`, `tool`, `observe`, `respond`.

```mermaid
flowchart TD
    IN["Ngoài graph: Coordinator<br/>Validate · dedup · owner · load session"]

    subgraph G["Sales Graph — 5 registered nodes"]
        P["perceive<br/>Hiểu lượt khách → observations có nguồn"]
        O["orchestrator<br/>Code policy → action bắt buộc<br/>Hoặc build context → reasoning LLM"]
        T["tool<br/>Một executor cho mọi ActionRequest<br/>Authorize → gọi đúng function/gateway"]
        OBS["observe<br/>Typed outcome → reducer → persist delta<br/>Pair native tool message nếu thực sự có call"]
        R["respond<br/>Render / kiểm draft → final_response<br/>Không gọi LLM"]

        P --> O
        O -->|"ActionRequest: host hoặc model"| T
        T -->|"ActionOutcome"| OBS
        OBS -->|"State/evidence mới"| O
        O -->|"Reply draft"| R
        R -->|"Cần sửa; còn budget"| O
    end

    IN --> P
    R -->|"Reply hợp lệ"| OUT["Ngoài graph: commit + publish gate<br/>Response · delivery/memory outbox"]
```

**Identity/recall không biến mất và không bị chạy hết ở một pipeline trước Orchestrator.** Orchestrator thấy thiếu identity/context thì tạo host ActionRequest → Tool gọi identity/recall function → Observe áp kết quả → Orchestrator quyết định tiếp. Không bắt model gọi CRM hay tự quyết định quyền đọc.

Graph không vẽ tất cả nhánh lỗi: mất owner thì dừng AI output; hết deadline/repair budget thì trả trạng thái/thông báo có căn cứ, không phát draft chưa kiểm hoặc loop vô hạn. Settlement của action đã dispatch vẫn phải hoàn tất/recover bằng receipt.

## 3. Node và function

### Năm graph node

| Graph key / function | Trách nhiệm duy nhất | Không làm |
|---|---|---|
| `perceive` / `perceive_node` | Trích `TurnObservation`: intent, entities, source spans, subject/confirmation hints | Không xác thực customer, không tự ghi profile, không gán confirmed bằng suy đoán |
| `orchestrator` / `orchestrator_node` | Chọn **action tiếp theo hoặc reply draft** bằng code policy + reasoning LLM khi cần | Không trực tiếp gọi CRM/memory/commerce; không inline luật tính giá, SQL hay memory reconciliation |
| `tool` / `tool_node` | Authorize và thực thi một ActionRequest hoặc batch đọc độc lập; trả typed outcomes | Không quyết định workflow tiếp theo, không tự soạn lời báo thành công |
| `observe` / `observe_node` | Settle/apply outcome đúng một lần, cập nhật evidence/state qua reducer + repository và ghép protocol | Không gọi reasoning LLM, không tự execute tiếp tool khác |
| `respond` / `respond_node` | Render claim blocks, kiểm output và chốt `final_response` hoặc repair reason | Không gọi model thứ hai, không đóng session, không trực tiếp ghi memory server |

Perceive có thể dùng extraction model như hiện tại; Orchestrator là reasoning model chính; summary helper chỉ gọi model khi cần. Năm node không có nghĩa năm lần gọi LLM. Graph registration vẫn dạng `graph.add_node("orchestrator", orchestrator_node)`.

### Những gì chỉ là function/module được import

Tên helper mới là contract đề xuất; dùng lại helper hiện có khi phù hợp thay vì rename hoặc viết lại engine.

| Module/function | Caller | Vai trò |
|---|---|---|
| Sales Policy: `evaluate_sales_policy(state)` | Orchestrator; Action Gate kiểm preconditions lại trước dispatch | Pure function tính required/allowed actions, missing fields và stop/clarify conditions |
| Customer-observation reducer | Orchestrator sau khi subject boundary an toàn | Pure function áp observations mới đúng scope; application repository commit delta/events trước hành động phụ thuộc nó |
| Identity service | Tool với action kind `identity` | Trusted CRM lookup, access policy; trả subject outcome, không tự tin model chọn người |
| Customer memory recall | Tool với action kind `memory_read` | Gọi Memory Gateway theo authorized scope; không đọc store trực tiếp từ agent |
| Policy retrieval | Tool với action kind `policy_read` | Knowledge Service search/evidence/version; không thêm answer LLM riêng |
| Handoff service | Tool với action kind `handoff` | Submit/check support request; staff ownership do coordinator |
| Commerce gateway | Tool với action kind `commerce` | Catalog/inventory/pricing/order/callback; giữ business tool names của BTC |
| Action dispatcher / handler registry | Bên trong Tool | Lookup action kind/name → handler. Không LLM, không node `dispatch`, không tự quyết định action mới |
| Outcome reducers | Observe | State + typed outcome → domain delta. Không I/O; repository mới chịu transaction |
| Working slots/projection | Reducer và Context Builder | Giữ stated/pending/confirmed, scope và invalidation; không riêng node Working |
| Quote capture | Observe khi nhận pricing outcome | Capture evidence, cart hash, business time trước khi dọn outcomes |
| Context Builder: `build_context(...)` | Orchestrator, ngay trước reasoning LLM call | Ghép views đã được phép, active needs, pending work, evidence và history theo token budget; không I/O capability |
| Summary/compaction | Context Builder khi cần | Fold block hoàn chỉnh trước trim; giữ coverage/tool pairing, không là bằng chứng giá/xác nhận |
| Action Gate | Tool | Kiểm schema, trusted args, scope/epoch, confirmation, revisions và operation IDs |
| Response Gate/claim renderer | Respond | Render số liệu từ evidence, kiểm scope/freshness/PII và claim grounding |
| Native-call pairing | Observe | Chỉ ghép ToolMessage cho assistant call thật có call ID tương ứng |
| Conditional routers | Graph edges | Đọc action/reply status để chọn Tool hay Respond; không là agent khác |

**Không gom code vào một giant file:** Orchestrator chỉ gọi policy/reducer/context functions để điều phối; luật và database implementations nằm ở module sở hữu. Pure reducer không gọi database/LLM/MCP.

## 4. Binding, routing và execution không phải ba agent

### Một contract action dùng cho cả code và model

`ActionRequest` có request ID, `origin = host | model`, kind/name, arguments, authorized scope/subject epoch, expected revision và native call ID nếu có. Host tạo trusted fields; model không được tự chọn customer/owner/epoch.

`ActionOutcome` có request/operation ID, `succeeded | rejected | failed | unknown`, typed payload/evidence refs, business time, backend receipt nếu có và error kind. Không biến protocol/transport error thành empty success.

| Khái niệm | Ý nghĩa | Vị trí |
|---|---|---|
| Binding | Cấp schema tool/action model được phép đề xuất | Orchestrator trước LLM call |
| Routing | Chọn action hay reply; code ưu tiên nghĩa vụ bắt buộc, model chọn phần được phép | Orchestrator |
| Dispatch | Tìm handler tương ứng trong registry | Function bên trong Tool |
| Execution | Gọi service/backend sau authorization | Tool |
| Observation | Áp kết quả và cập nhật evidence | Observe |

Không có model “routing” thứ hai, không LLM call để dispatch và không nhảy qua một graph node chỉ để đổi tool name thành function.

### Tool nào model thấy?

- Commerce model-safe schemas và các capability request cần thiết như policy lookup/handoff theo context.
- Có thể giữ native `route_retrieval`/`route_handoff` nếu contract được chọn; chúng đi **cùng executor**, không mở thêm graph routing path. Không giữ thêm API đồng nghĩa chỉ để compatibility lâu dài.
- CRM identity, customer scope, owner changes, memory profile writes/SQL không giao model tự điều khiển.
- Native provider name và business tool name vẫn phân biệt như contract hiện có; không đổi tên BTC tools để làm sơ đồ đẹp.

**Host action không cần giả thành model tool call.** Ví dụ code yêu cầu recall vì memory snapshot stale: tạo internal ActionRequest, Tool thực thi, Observe cập nhật context/evidence. Không bịa một assistant call và ToolMessage chỉ để hợp thức hóa đường đi.

## 5. Orchestrator ra quyết định theo thứ tự nào?

1. Kiểm owner, deadline, step budget và outcome còn phải settle; không phát action mới khi mất quyền.
2. Identity evidence mới/speaker change/unattempted revision cần xử lý → host identity action → Tool → Observe. Chưa rõ người thì hỏi hoặc tư vấn public; không lặp lookup vô hạn.
3. Khi subject boundary an toàn, áp observations chưa xử lý bằng reducer đúng scope và commit domain delta/events. Guest scope không promote private profile.
4. Policy bắt buộc: khách yêu cầu người thật → handoff action; create outcome unknown → lookup receipt/order trước; không cho LLM bỏ qua bằng câu trả lời.
5. Customer memory thiếu/stale hoặc policy evidence chưa đủ → host read action. Chỉ đọc phần cần, không nạp mọi lịch sử mỗi turn.
6. Đã có context phù hợp → build context, bind allowed schemas, gọi reasoning LLM để đề xuất action hoặc draft.
7. Validate decision: action hợp lệ đi Tool; draft đi Respond; invalid native calls được settle/repaired trong budget, không bỏ call lẻ khỏi history.

**Qua Orchestrator không đồng nghĩa gọi LLM.** Identity và recall ban đầu có thể được code routing mà chưa dùng reasoning LLM. Mọi capability I/O vẫn đi cùng Tool/Observe, không chạy ngầm tất cả trước Orchestrator.

Không recall/lookup lại khi loop nếu evidence/scope/revision còn hợp lệ. Attempt keys và bounded retry ngăn một failed read làm vòng lặp bắt buộc mãi. Customer-memory cache khác policy-query cache; câu policy mới phải được xét query/context/date/access riêng.

## 6. Luồng end-to-end

### Một phiên sales đa turn

1. **Channel → Coordinator:** text hoặc ASR transcript vào request chung. Validate/mask, session authorization, turn fingerprint/dedup, owner check và load state/revisions. Trùng turn thì replay response đã commit.
2. **Perceive:** hiểu lời khách, giữ nguồn. Metadata kênh chưa tự là authentication; lời “đồng ý” chỉ là confirmation hint.
3. **Orchestrator → Tool(identity) → Observe nếu cần:** resolve/access subject, tách interaction nếu đổi người, hủy private context và confirmations cũ trước private recall.
4. **Orchestrator áp observations và policy.** Nếu thiếu memory/evidence: Tool(memory/policy read) → Observe → Orchestrator. Snapshot còn phù hợp thì bỏ qua read này.
5. **Orchestrator gọi reasoning LLM khi cần.** Model đề xuất commerce/policy/support action hoặc câu hỏi/trả lời có evidence.
6. **Tool → Observe → Orchestrator:** thực thi, settle kết quả, quyết định tiếp. Hết hàng/lỗi/giá đổi có thể đổi workflow, không mặc định tool xong là chỉ viết câu trả lời.
7. **Orchestrator → Respond:** render và kiểm draft. Cần sửa thì quay Orchestrator trong budget; hết budget tạo thông báo giới hạn đúng sự thật và kiểm, không phát draft chưa kiểm.
8. **Coordinator commit/publish:** recheck owner/subject/revisions, transaction lưu response + minimal sanitized reply events + delivery/memory outbox. Adapter phát; có ACK thì cập nhật delivery status.
9. **Memory Projector ngoài graph:** gửi commands bền qua Memory MCP; admission/reconcile/store bằng engine hiện có, receipt rồi ack. Không nhờ model tự ghi profile.
10. **Lời khách tiếp theo là turn mới.** Hỏi xác nhận kết thúc graph turn hiện tại; không treo tool loop chờ khách. Đóng phiên/episode chỉ khi host lifecycle báo close, không sau mỗi turn.

### Ví dụ “lấy hai cái”

Orchestrator áp qty đúng cart → policy yêu cầu giá/tồn mới → Tool gọi commerce → Observe capture quote/stock → Orchestrator hỏi read-back confirmation → Respond → trả khách.

Turn sau khách “đồng ý”: Orchestrator đối chiếu confirmation payload/quote/subject còn hiệu lực → Tool create order → Observe receipt → Orchestrator draft trạng thái thật → Respond. Nếu create timeout thì state unknown và lookup trước; không tạo lại mù.

## 7. Memory, persistence và quyền sở hữu

```mermaid
flowchart TB
    CHANNEL["Channel adapters + Staff UI"] --> RUN["Coordinator<br/>Session · owner · dedup · commit/publish"]
    RUN --> GRAPH["Sales Graph<br/>5 node · 1 execution loop"]
    GRAPH --> LLM["LiteLLM<br/>Perception / reasoning / compaction khi cần"]
    GRAPH --> COM["Commerce Gateway → MCP<br/>CRM · catalog · giá · tồn · đơn · support"]
    GRAPH --> MEM["Memory Gateway → MCP<br/>Scoped recall · admission · receipts"]
    GRAPH --> KB["Knowledge Service<br/>Policy evidence có version"]
    RUN --> DB[("Runtime + Checkpoint stores")]
    DB --> PROJECTOR["Memory Projector<br/>Outbox → command → receipt"]
    PROJECTOR --> MEM
    COM --> COMDB[("Commerce/backend store")]
    MEM --> MEMDB[("Memory SQLite")]
    KB --> INDEX[("Rebuildable policy index")]
```

Mũi tên trên biểu diễn dependency, không thêm graph node. Order/callback/handoff backend là mục tiêu; commerce contract hiện tại mới có read tools CRM/catalog/inventory/pricing. Không khẳng định capability đã chạy chỉ vì có trên hình.

### Authority và scope

| Dữ liệu | Nguồn chuẩn |
|---|---|
| Session/interaction, owner/epoch, accepted turns/responses, outbox | Coordinator/application repository |
| Active needs, cart draft, confirmation và workflow revision | Sales workflow repository; graph/prompt là snapshots |
| Profile facts, attributed episodes, historical quotes/briefs | Memory server; recall là versioned projection |
| Giá/KM/tồn kho/đơn/callback/support hiện hành | Commerce/backend; memory giữ ref và lịch sử, không thay live truth |
| Policy | Documents có version/effective dates/access; index có thể rebuild |

- Session kênh khác customer, interaction segment và journey. Shared phone không là person ID; đổi người không dùng lại episode/confirmation của người trước.
- Lookup CRM khác quyền đọc lịch sử. Unique match không tự authentication; host access policy cấp scope. M1 contextual confirmation không thay production authentication.
- Fact key có `(customer, scope_type, scope_id, key)`; nhu cầu thuộc journey, lựa chọn thuộc product/cart, “lần này giao cơ quan” thuộc order draft, không tự sửa default profile.
- Facts có provenance/source spans, observed/recorded time, revision, effective interval/TTL và supersedes. Summary/agent claims không thành bằng chứng profile/đặt hàng.
- TTL theo nghiệp vụ: đặc điểm bền 12 tháng, giao nhận 6 tháng, nhu cầu 3 tháng, rào cản 30 ngày hoặc tới khi giải quyết. Historical quote giữ ngày, không tự thành giá hiện hành.

### Ghi và phục hồi

- Khi application chấp nhận domain delta/outcome, transaction ghi delta + minimal sanitized event/outbox. Reply events thêm lúc commit response; không đợi close mới nhớ facts quan trọng.
- Projector gọi **một Memory Gateway MCP**, không agent bypass SQLite. Giữ admission/reconciliation/store/receipt engine hiện có, không viết một memory engine khác.
- Stable command IDs + source refs + subject generation/revision/sequence; at-least-once delivery + idempotent apply. Lỗi giữ payload để retry, không chỉ một error marker.
- Recall cần watermark phù hợp với changes đã commit. Không kịp sync trong deadline thì không dùng stale profile như current truth; dùng authorized workflow state và đánh dấu degraded. Disabled/no-record/unavailable là các trạng thái khác nhau.
- Quote computed khác quote offered; response commit khác delivery ACK. Không khẳng định khách đã đọc/nhận nếu channel không chứng minh.
- Verified erasure chặn commands cũ làm sống lại profile bằng tombstone/generation; xử lý private checkpoints/projections/outbox theo retention; business records ẩn danh/giữ theo nghĩa vụ.
- Không lưu CCCD, số tài khoản, nội dung y tế, lời xúc phạm hoặc suy đoán vào long-term memory/events/outbox. Sensitive handoff chỉ qua authorized staff boundary.

### Stores và concurrency

`runtime.sqlite` giữ domain/coordinator records; `checkpoints.sqlite` giữ execution cursor/snapshots; `memory.sqlite` do memory server sở hữu; commerce có backend/operation ledger riêng; policy index rebuild từ tài liệu. Không transaction xuyên các stores; receipts/outbox bắc cầu, không hứa exactly-once toàn hệ thống.

Serialize cùng session; mutation cùng journey cần CAS cả khi hai kênh khác nhau. Checkpoint cũ không được overwrite state/owner mới. Sau restart thiếu trusted PII vault/access context thì bind lại/fail-closed, không đoán ref. Backend đã commit thì lỗi graph/reply không chứng minh action chưa chạy; recovery qua receipt. Staff takeover chặn action/publish mới, không thu hồi request/tin nhắn đã ra khỏi hệ thống.

## 8. Luật sales và safety giữ bằng code

S1–S6/H1 là state nghiệp vụ, không phải bảy node hoặc bảy agent bắt buộc tuần tự. Không hỏi lại active need, không ép hậu mãi chạy tư vấn mua từ đầu.

- **Order:** confirmation gắn payload/cart hash, quote/version, subject epoch và source turn; nội dung liên quan đổi thì invalid và xin xác nhận lại. Backend recheck quote/stock lúc commit.
- **Idempotency:** operation ID + payload hash + receipt. Timeout là unknown, lookup trước retry. Adapter dedup response không thay backend dedup giao dịch.
- **Batch:** parallel independent reads; writes tuần tự. Mixed capability/commerce batch không tương thích phải reject trước mọi side effect. Basket order cần backend atomic/partial-success contract rõ.
- **Handoff:** requested/queued/accepted/resolved khác nhau; khách yêu cầu/y tế/ngoại lệ/unknown order theo rule. Ticket không tự đổi owner; staff accept qua coordinator.
- **Response:** số liệu giao dịch render từ evidence; chỉ báo success khi receipt chứng minh. Free text không thêm cam kết ngoài blocks. Schema/regex không bảo đảm chặn mọi hallucination, phải đo semantic safety.
- **Context:** giữ subject/safety, active needs, pending work/current evidence và message mới nhất trước; thêm memory/history liên quan sau. Compaction giữ complete blocks và coverage, không cắt lẻ tool-call pairs.
- **Budget:** deadline, host-action steps, model tool rounds, schema/draft repairs và retries hữu hạn. Host identity/recall không giả làm model call; đo riêng để không che latency/cost.

## 9. Mapping từ 13 node hiện tại

| Node hiện tại | Định hình mục tiêu |
|---|---|
| `perceive`, `orchestrator`, `tool`, `observe`, `respond` | Giữ graph key/function; contract cập nhật ở §3 |
| `identity`, `retrieval`, `handoff` | Service/handler do **cùng Tool executor** gọi; không bị dồn thành pipeline trước Orchestrator |
| `dispatch` | Registry/validation function trong Tool; decision validation ở Orchestrator boundary |
| `capability_result` | Native-call pairing helper trong Observe |
| `working` | Observation/outcome reducer + working projection helpers |
| `quote` | Quote outcome handler trong Observe, capture trước khi clear outcomes |
| `summarise` | Compaction helper trong Context Builder, gọi khi cần |

Đây là gom trách nhiệm có chủ đích, không phải chỉ ẩn sơ đồ hoặc rename node. Không xóa capability/behavior khi xóa node. Nếu cần checkpoint/retry riêng cho capability cụ thể, phải có evidence để tách lại, không tự thêm node mỗi khi thêm một hàm.

### Cutover và acceptance

1. Chốt `ActionRequest/ActionOutcome`, policy/reducer boundaries và tool protocol; giữ graph cũ trong lúc chuyển contract.
2. Nối các capability vào một Tool handler registry và Observe chung; kiểm identity boundary/unknown receipts trước khi bỏ node cũ.
3. Gom working/quote/summary thành helper, giữ provenance/confirmation/coverage semantics; migrate mọi caller rồi bỏ đường cũ, không hai writer/engine song song.
4. Nối memory gateway/outbox, durable coordinator/checkpointer, policy evidence và commerce write/support backend thật.
5. Exercise CLI/API/eval cùng entrypoint: returning customer, shared phone/speaker change, scope/TTL/đổi ý, giá đổi, create timeout, Observe fail sau commit, takeover in-flight, memory restart/lag, erasure pending và full/baseline isolation.

Đo RQR/CCR/TSR/HR theo bộ chấm dự án, privacy violations, duplicate operations, latency theo pha, LLM/tool/recall counts và memory lag. Chưa có các phép đo đó thì gọi đây là **kiến trúc đơn giản hóa có contract**, không tuyên bố “đã tối ưu”.

Các luật timeout đóng chat, grouping journey/arbitration kênh và một số staff routing còn nhãn đề xuất trong `business_process_spec.md §6.4` phải cấu hình/chờ duyệt, không coi là chính sách BTC đã chốt.

## 10. Căn cứ

- [Anthropic — Building effective agents](https://www.anthropic.com/research/building-effective-agents): simplest useful workflow + bounded tool loop, không cần thêm nhiều agent khi nhiệm vụ không đòi hỏi.
- [LangGraph — Persistence](https://docs.langchain.com/oss/python/langgraph/persistence): checkpoint theo thread khác memory xuyên thread; không thay authority/idempotency của application/backend.
- [LangGraph — Memory](https://docs.langchain.com/oss/python/concepts/memory): semantic/episodic/procedural memory, foreground/background write tradeoffs.
- [LangGraph — Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts): replay/resume có thể chạy lại code, side effects cần idempotency.
- Repo: [business process](docs/business_process_spec.md), [memory](docs/MEMORY.md), [tool contract](docs/tool_contract.md), [communication contract](docs/communication_contract.md), [technology decisions](docs/technology_decisions.md), [current graph](src/ecommerce_callcenter_agent/agent/harness.py).

**Phạm vi:** chỉ tài liệu đề xuất ở root. Chưa đổi runtime/code, chưa chứng minh behavior/backend mới chạy, chưa migrate các docs hiện trạng khác. Các tên/schema helper mới cần chốt trong implementation, không dựng file/framework rỗng cho đủ hình.
