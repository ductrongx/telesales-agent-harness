# Kiến trúc hệ thống

> **Hiện trạng:** runtime chạy perceive pipeline ngoài graph rồi nối vào `working → orchestrator`, với `brief` nén bộ nhớ khách ngay sau `retrieval`, identity CRM và commerce tool loop, dùng `InMemorySaver`. `run(..., perceive_only=True)` trả PerceptionResult độc lập, không vào graph. Memory store có thể cung cấp profile/episodic; policy retrieval chưa nối backend. Handoff là tool MCP, không còn node riêng. Xem [agent graph](agent_graph.md) và [workflow](workflow_agent.md).

## 1. Sơ đồ tổng thể

```mermaid
flowchart TB
    C["Khách: chat / chọn kênh / audio offline"] --> UI["Streamlit"]
    H["Nhân viên / người duyệt"] --> UI
    UI <-->|"HTTP / phản hồi đã kiểm"| API["FastAPI"]
    API -->|"Audio"| ASR["ASR local + chuẩn hóa"]
    API --> CHAT["ChatService — tầng ứng dụng FastAPI"]
    CHAT <--> CHATDB[("SQLite chat riêng: hội thoại / tin nhắn / bàn giao / sự kiện")]
    CHAT -->|"AgentRequest; session_id = conversation_id"| P
    API -->|"Text + metadata"| P
    ASR -->|"Lượt thoại có vai trò"| P
    P["Perceive pipeline trong runtime, ngoài graph"] -->|"perceive_only=True"| PE["PerceptionResult / dừng"]
    P -->|"Chạy agent mặc định"| W
    subgraph G["Agent graph"]
        W["Working → Summarise"] --> O["Orchestrator: code routing + một LLM trung tâm"]
        O --> I["Identity resolver — code"]
        I --> O
        O --> R["Retrieval — code"]
        R --> O
        O --> T["Tool executor"]
        T --> OB["Observe — code"]
        OB --> O
        O -->|"Hỏi / trả lời"| RESP
    end
    O <-->|"Context masked / tool calls dùng ref"| LLM["LiteLLM → LLM API"]
    P <-->|"Perception context đã masked"| LLM
    G <--> WS["Working state RAM / session"]
    G <--> CP[("InMemorySaver / session_id")]
    I --> MC["Commerce MCP client"]
    T --> MC
    MC <-->|"stdio"| COMMERCE["mcp-commerce"]
    R -. "not_configured" .-> MEM["Không đọc backend"]
    G -->|"PII-safe trace"| TR["JSONL"]
    EV["Runner full / baseline"] -->|"Cùng entrypoint"| G
    TR --> QA["Bộ chấm BTC + báo cáo"]
    QA --> IMP["Cải tiến có người duyệt"]
    IMP -->|"Bản được duyệt"| KB["KB / prompt có phiên bản"]
    KB --> G
    HOST["Host có quyền"] -->|"runtime.set_owner"| G
```

| Thành phần | Trách nhiệm và ranh giới |
|---|---|
| Streamlit | Chat tự động cho khách; Call Brief, timeline, hàng chờ và thao tác nhận/xử lý cho nhân viên. Đa kênh mô phỏng bằng metadata, chưa cần API tổng đài thật. |
| FastAPI / ChatService / Coordinator | Lưu chat và điều phối owner; nhận handoff từ metadata state riêng, không từ trace. Quản lý queue/accept/chat 1–1/SSE, danh sách giám sát và memory context cho sale. Một conversation ID = một session ID; chưa có auth. |
| ASR / perception | Chuyển audio thành text local; chuẩn hóa tiếng Việt và đánh dấu dữ kiện chưa chắc. Với audio hai người, M1 dùng vai trò từ dữ liệu/ánh xạ được xác nhận; không đưa lời nhân viên thành lời khách. Diarization tự động để M2. |
| Harness / orchestrator | Runtime load state → perceive pipeline ngoài graph → graph working/orchestrator, kèm node `brief` trên cạnh ra khỏi retrieval. Code kiểm nghĩa vụ identity/retrieval và dispatch action; một LLM suy luận trung tâm. Control capabilities và commerce đều quay về orchestrator qua observe. API/eval dùng cùng runtime; perceive_only trả extraction độc lập mà không vào graph hoặc thay đổi session. |
| Guard boundaries | Input/Action/Result/Output là logic tập trung ở runtime và common harness wrappers, không phải graph nodes hay LLM calls mới. Phân công và điểm tích hợp được mô tả ở §3. |
| mcp-memory | Chưa tích hợp; không có service hook hoặc memory write tools. |
| mcp-commerce | Commerce MCP thật bọc BTC reference tools; CRM lookup trusted. |
| Retrieval node | Trả `not_configured`, giữ nguyên policy/profile/episodic; chỉ ghi attempt metadata để mandatory routing không lặp. Không gọi backend hoặc LLM. |
| Identity node | Chỉ lookup CRM seed, giữ ambiguous để hỏi thêm định danh; không phải authentication. |
| Handoff tool | `handoff_transfer` qua commerce executor/MCP; trả ticket hoặc lỗi thật. Không có node handoff. Producer brief/state riêng do người triển khai agent cung cấp; backend không suy ra từ trace. |
| Working state / checkpoint | Current runtime uses `InMemorySaver` by session_id; state/checkpoint is not durable and does not restore mock commerce RAM. |
| Eval / cải tiến | Trace từ lượt thực tế; chấm full/baseline, tổng hợp lỗi/knowledge gap và đưa thay đổi vào quy trình duyệt ngoài luồng tư vấn. |

**Triển khai hiện tại:** backend có coordinator đọc metadata state RAM, lưu bền case/assignment, đồng bộ accepted/closed vào state và owner qua API runtime có sẵn. Chỉ bổ sung field tùy chọn trong AgentState; không đổi logic runtime/graph/prompt/tool/eval. **Producer tạo brief và công bố kết quả handoff chưa được thêm vào agent**, thuộc phần người triển khai agent cung cấp. Không có producer thì tool BTC không tự tạo case backend. Frontend Streamlit đã nối API inbox/context/accept/chat/close, có trang khách riêng và trang bằng chứng/ước lượng; không tạo handoff giả. Checkpoint/vault vẫn in-memory, không được dựng lại từ chat DB.

## 2. Mô hình dữ liệu và bộ nhớ

**Phạm vi hiện tại:** working state in-memory; commerce dùng mock BTC/file và runtime RAM. Retrieval không đọc hay ghi profile/episodic/policy.

| Tầng bộ nhớ | Hiện trạng |
|---|---|
| Working | LangGraph state, `InMemorySaver` theo session trong runtime; mất khi runtime restart. |
| Profile | State contract có data/ref/version; retrieval hiện không nạp hoặc ghi dữ liệu. |
| Episodic | State contract có snapshot theo session/customer; retrieval hiện không nạp hoặc ghi dữ liệu. |

### 2.1. Working memory — state và checkpoint

Harness xử lý `AgentState` trên RAM với LangGraph `InMemorySaver` theo `thread_id = session_id`. Common wrapper kiểm Action Guard trước node và Result Guard trước khi reducer/checkpoint nhận partial update. Identity/orchestration/tool loop đã chạy; handoff dùng commerce MCP executor, không có capability node hoặc state group riêng.
```text
AgentState
├── session_id, turn_id, channel, call_date
├── owner, version
├── stage: S1–S6 | H1
├── messages: list[BaseMessage]
├── call_brief: dict | absent  # Bộ nhớ khách đã nén, do node brief ghi sau retrieval
├── final_response: str | null  # Respond chốt, reset khi bắt đầu turn/lỗi/mất quyền
├── perception: {intent, entities, uncertainties}
├── identity
│   ├── status: unresolved | not_found | ambiguous | resolved | error
│   ├── customer_ref: str | null
│   ├── identifiers: {phone_ref?, fb_id_ref?, zalo_id_ref?}
│   ├── matches: list[{customer_ref, identifiers, customer_data}]  # masked CRM results
│   ├── reason
│   └── input_revision, checked_revision
├── retrieval_context
│   ├── policy: {items, sources, refreshed_for_turn_id}
│   ├── episodic: {items, sources, snapshot_scope}
│   ├── profile: {data, customer_ref, version}
│   └── status: {policy_turn_id, episodic_scope, profile_turn_id, errors}
├── orchestration: {next_action, task, last_result, step_count, tool_outcomes, tool_rounds, tool_repairs, stop_reason, identity_attempted_for_turn_id}
├── confirmed_slots: dict[slot_ref, {value, source_turn_id}]
├── pending_items: list[{id, kind, subject_ref, question, proposed_value, source_turn_id}]
├── profile_update: {patch, source_turn_id, status} | null
├── cart: list[{line_id, sku, qty}]
├── quote_snapshot: {cart_snapshot, quotes, quoted_on, source_tool_call_ids} | null
├── tool_calls: list[{name: str, args: object, result?: JSON value}]
├── turn_results: dict[turn_id, {fingerprint, response}]
├── handoff_brief?: object | null
├── handoff_status?: none | queued | unknown | failed | accepted | closed
├── handoff_ticket_id?: str | null
├── handoff_turn_id?: str | null
└── assigned_staff_id?: str | null
```

Nhánh kết thúc graph là `orchestrator → respond → END`. Respond chốt text AIMessage hiện có vào `final_response`, không gọi model hay quay lại orchestrator. Runtime lấy field này qua Output Guard rồi đóng gói AgentResponse; END không tạo hoặc xử lý response.

`orchestration.next_action` uses `identity | retrieval | tools | respond | null`; `identity_attempted_for_turn_id` prevents a same-turn mandatory lookup loop. `retrieval_context.status` records attempts per turn/scope and errors, distinct from populated context. Control actions route identity/retrieval; handoff is a commerce operation recorded in `tool_calls` and tool messages.

Identity revisions track lookup inputs, not verification. Mandatory identity runs for a new identifier or an unattempted revision. The optional handoff fields are host coordination metadata, not an extra graph action or model context. The producer publishes brief/status/ticket/originating turn explicitly; backend manages queue/assignment and never parses tool traces for routing. See the producer contract in README. Direct eval still uses the unchanged runtime and AgentResponse.

**Identity chỉ lookup:** một hồ sơ khớp thì ghi customer_ref và resolved; nhiều hồ sơ thì giữ toàn bộ kết quả CRM đã mask trong `matches`, customer_ref vẫn null. Orchestrator hỏi định danh bổ sung; khi khách cung cấp định danh lookup mới, code route identity lại. Runtime hiện không tự chốt candidate từ một câu xác nhận chung chung; nhánh chọn hồ sơ bằng câu trả lời phân biệt cần contract riêng. Không thêm verify/evidence gate vào identity.

**Giới hạn:** resolved nghĩa là đã chọn hồ sơ CRM để tiếp nối, không phải chứng nhận xác thực bảo mật người đang nói. Thiết kế demo dùng CRM seed không tuyên bố thay thế xác thực production.

`turn_results` is written by runtime after finalizing a turn and excluded from model context. The current runtime uses `InMemorySaver` and an in-process session lock; state is not durable across restart and does not provide multi-worker or crash-safe exactly-once behavior.

**Trusted context tách riêng:** token map và raw identifiers/CRM results nằm trong vùng nội bộ; state giữ kết quả CRM đã mask cùng refs để các node sử dụng. Không có verification evidence trong contract identity mục tiêu. Nếu restart mất token map cần tái lập mapping hoặc lookup lại khi có dữ liệu đầu vào hợp lệ; không gửi raw PII vào model để khắc phục.

#### Nguồn ghi và quy tắc cập nhật

**LLM chỉ đề xuất dữ liệu có cấu trúc; code validate và áp dụng vào state.** Metadata, quyền xử lý và kết quả tool không do LLM tự xác nhận.

| Field | Nguồn / phạm vi | Hiện trạng và quy tắc |
|---|---|---|
| `session_id`, `turn_id` | Nhận request từ API/eval | Code giữ session qua nhiều lượt; đổi turn khi có lượt mới, giữ cùng ID khi gửi lại lượt đó. |
| `channel`, `call_date` | Metadata request/scenario | Code gán; dùng ngày nghiệp vụ, không tự lấy ngày máy thay scenario. |
| `identity` | SĐT/Facebook ID/Zalo ID và kết quả CRM seed | Identity node ghi identifiers, matches đã mask, trạng thái và lookup revision. Một hồ sơ thì resolved; nhiều hồ sơ thì ambiguous để orchestrator điều phối làm rõ và code áp dụng customer_ref đã chốt. Không verify/check evidence; chưa chốt thì không load profile/episodic của các ứng viên. |
| `owner`, `version` | Khởi tạo phiên và khi nhận/bàn giao quyền | Code giữ owner; tăng version sau cập nhật được chấp nhận. Serialize cập nhật, kiểm owner/version trước khi áp dụng kết quả hoặc gửi phản hồi. |
| `stage` | Sau khi hiểu lượt và quan sát kết quả | S1–S6/H1 là giai đoạn nghiệp vụ, không phải quyền sở hữu phiên. Handoff là tool; chỉ host đổi owner khi tiếp quản. |
| `messages` | Nhận lời khách, phản hồi LLM, kết quả tool | Code/node thêm message bằng reducer `add_messages`. Giữ cặp tool call/result hợp lệ khi chọn hoặc rút gọn lịch sử. |
| `call_brief` | Node `brief`, sau mỗi lần retrieval | Code nén profile/episodic/commerce thành một brief có ngân sách token; không gọi LLM. `must_not_ask` và cảnh báo không bao giờ bị cắt, phần bị bỏ được nêu tên. Lịch sử hội thoại vượt ngân sách thì bị **cắt**, không còn tóm tắt. |
| `perception` | Mỗi turn, từ message và ngữ cảnh gần nhất | Perceive trích intent/entities/điểm chưa chắc; code validate rồi thay cả nhóm. Entity chưa đồng nghĩa khách đã xác nhận hay nghiệp vụ đã thành công. |
| `retrieval_context` | Retrieval node | Hiện chỉ ghi attempt metadata với lỗi `not_configured`, giữ nguyên context; không load hoặc đánh dấu refresh thành công. |
| `orchestration` | Capability/tool routing | Code route nghĩa vụ và validate quyết định LLM; control capabilities và commerce cùng tính vào giới hạn vòng. Node trả last_result và partial update. |
| `profile_update` | Patch do agent đề xuất | Có thể giữ patch/status trong working state; hiện không có memory write tool, nên đây không phải bằng chứng đã persist hay profile được cập nhật backend. |
| `confirmed_slots` | Khách xác nhận thông tin trong phiên | LLM đề xuất từ lời khách, code kiểm và ghi theo `slot_ref` có phạm vi sản phẩm/đơn; đổi giá trị thì thay/vô hiệu xác nhận cũ. Không tự coi fact từ memory là đã xác nhận trong phiên. |
| `pending_items` | Phát hiện thiếu/mâu thuẫn hoặc gửi câu hỏi xác nhận | LLM đề xuất, code thêm/cập nhật theo ID; giải quyết xong thì xóa. Xác nhận phải gắn đúng đối tượng/giá trị, không giữ xác nhận cũ khi đối tượng thay đổi. |
| `cart` | Khách chọn/đổi SKU hoặc số lượng | LLM đề xuất, code kiểm SKU/qty rồi cập nhật đúng dòng. Đây là lựa chọn hiện hành, không chứng minh đã tạo đơn. |
| `quote_snapshot` | Tool trả báo giá cho giỏ hiện tại | Code lấy từ tool, giữ nguồn và điều kiện; đổi SKU/qty/điều kiện thì vô hiệu quote không còn khớp, lấy lại khi cần. `source_tool_call_ids` tham chiếu ID trong messages LangGraph, không thêm ID vào bản ghi trace BTC. |
| `tool_calls` | Mỗi tool thực sự được gọi trong lượt hiện tại | Executor ghi `name`, `args` đã validate trước khi gọi; bổ sung `result` khi có kết quả. Reset `[]` đầu turn, giữ qua các vòng tool trong cùng turn; xuất vào trace trước khi reset. Code ghép kết quả đúng lần gọi bằng ID runtime, không ghép chỉ theo tên tool. |

**Chuẩn BTC:** `tool_calls` theo [trace_log.schema.json](../dataset/btc/schemas/trace_log.schema.json), mỗi item bắt buộc `name: string`, `args: object`; `result` tùy chọn, nhận mọi giá trị JSON. Không dùng map `tool_evidence`, không thêm `turn_id`, `tool_call_id`, `status` hay `error` ở cấp item. Turn nằm ở dòng trace; ID và trạng thái thực thi do runtime/messages quản lý. Tool chạy đồng thời phải gom kết quả theo đúng lần gọi, không ghi đè danh sách của nhau.

```json
[
  {
    "name": "inventory.check",
    "args": {"sku": "SKU-AP-X", "on": "2026-10-15"},
    "result": {"in_stock": true}
  }
]
```

**Tool và context:** executor tạo `tool_calls` và `ToolMessage` từ cùng kết quả thực tế; LLM không tự ghi kết quả. Lỗi có phản hồi được lưu trong `result` có cấu trúc; chưa có kết quả thì bỏ `result`, không dùng `null` để giả định chưa chạy (tool có thể thực sự trả `null`). Không có kết quả không chứng minh thao tác ghi chưa thực hiện; đối soát trước khi gọi lại. Trace dùng bản đã lọc PII; model chỉ nhận phần kết quả được phép. Lịch sử các turn nằm trong messages/trace, không cộng dồn vào `tool_calls` của turn mới.

**Vòng đời state hiện tại:** metadata, identity progress, stage, giỏ và pending giữ trong phiên runtime; retrieval status chỉ ghi attempts, chưa có logic load memory. `profile_update` không được persist. Runtime restart không khôi phục state vì dùng `InMemorySaver`.

#### Mã giai đoạn hội thoại

| Mã | Giai đoạn | Mục tiêu |
|---|---|---|
| `S1` | Nhận diện và tiếp nối | Tra CRM seed, chốt hồ sơ khách cần phục vụ, chuẩn bị Call Brief và xác định việc đang xử lý. |
| `S2` | Làm rõ nhu cầu | Bổ sung nhu cầu/biến thể còn thiếu; không hỏi lại thông tin hợp lệ. |
| `S3` | Tư vấn | Tìm, so sánh sản phẩm, kiểm giá/KM/tồn kho theo tool. |
| `S4` | Xử lý băn khoăn | Giải quyết phản đối, mâu thuẫn và điều chỉnh lựa chọn. |
| `S5` | Xác nhận và thực hiện | Xác nhận đúng giỏ/điều kiện rồi gọi tool đặt hàng hoặc hành động đã thống nhất. |
| `S6` | Khép phiên | Thông báo kết quả, ghi outcome và việc cần tiếp nối. |
| `H1` | Hậu mãi | Tra đơn, đổi trả, bảo hành hoặc vận đơn theo quyền và policy. |

Khởi tạo ở `S1`; có thể đi thẳng tới giai đoạn phù hợp khi đủ ngữ cảnh hoặc quay lại khi khách đổi ý. `S6` chuẩn bị khép phiên, không tự xóa lịch sử hay đồng nghĩa đã mua/đã đóng phiên. Hẹn lại/bàn giao có thể phát sinh ở bất kỳ stage; chỉ báo thao tác thành công theo kết quả thực tế.

**Ranh giới:** graph/model dùng token/ref, không gửi PII nguyên bản ra model ngoài. Context builder chọn messages, memory và kết quả tool cần thiết, không serialize toàn bộ state vào prompt. Giải phóng RAM không xóa checkpoint; restart khôi phục được state đã checkpoint, không bảo đảm phục hồi phần chưa lưu hoặc side effect của tool. Dữ liệu cần dùng giữa các phiên vẫn ghi qua mcp-memory (Profile/Episodic chưa chốt schema).

### 2.2. Profile memory — vòng đời context, schema lưu trữ chưa chốt

Profile là dữ liệu sống: retrieval nạp khi đã chốt customer_ref; tool ghi/cập nhật qua mcp-memory trả bản/version đã lưu để cập nhật state ngay, không chờ session mới. Fact mới phải đúng hồ sơ, có nguồn và đủ bền vững; nhu cầu nhất thời giữ trong working state thay vì tự đổi profile.

Ghi thất bại thì giữ thông tin phiên trong `confirmed_slots` cùng patch pending/failed; không hỏi lại dữ kiện hợp lệ, cũng không báo đã lưu dài hạn. Nếu nhiều session/nhân viên cùng sửa, mục tiêu đọc profile/version mới nhất đầu mỗi request đã chốt khách và ghi có kiểm version; conflict phải đối chiếu, không ghi đè mù. API/versioning chi tiết và schema bảng chưa chốt.

### 2.3. Episodic memory — snapshot phiên trước

Sau khi chốt customer_ref, retrieval lấy lịch sử liên quan từ các phiên trước thành snapshot theo session/customer scope. Không rebuild snapshot mỗi turn; diễn biến hiện tại nằm trong messages/working state. Khi cần lịch sử sâu hơn, orchestrator gọi memory tool và bổ sung context có nguồn.

Khi đóng phiên hiện tại, tóm tắt diễn biến, kết quả có tool xác nhận và việc còn lại để lưu episode mới. Đổi khách/mất quyền thì vô hiệu snapshot ngay. Đơn vị lưu, cấu trúc tóm tắt và schema Episodic chưa chốt; yêu cầu tóm tắt từng cuộc gọi vẫn phải đáp ứng.

### 2.4. Nguyên tắc truy hồi và freshness

- **Policy theo request:** retrieval chạy code để lấy relevant public policy theo message mỗi request mới, kể cả khi đã có identity. Cùng turn quay lại orchestrator không truy hồi lại vô điều kiện; tool policy có thể lấy thêm hoặc chọn đúng phiên bản cho tình huống cụ thể.
- **Customer context theo hồ sơ đã chốt:** chưa chốt customer_ref thì chỉ lấy policy công khai; đã chốt thì nạp thêm profile/episodic đúng hồ sơ. Không dùng SĐT làm khóa duy nhất và không load memory của mọi candidate. Đây là điều kiện resolution, không phải verify/evidence gate.
- **Profile khác episodic:** profile cập nhật trong hội thoại; episodic nền là snapshot cũ. Không dùng một cờ “đã load” chung cho cả hai hoặc refresh tất cả theo turn.
- **Không hỏi lại:** dùng profile/episodic, confirmed slots và pending hiện có; thiếu lịch sử mới gọi memory tool. Fact lịch sử không tự trở thành xác nhận cho hành động mới.
- **State khác prompt:** chỉ chọn context liên quan, đã mask và được phép; không nạp toàn bộ transcript mọi phiên vào model.
- **Backend chung:** retrieval node và memory/policy tools dùng chung service và kiểm quyền. Node không cần LLM thinking; orchestrator chọn truy hồi bổ sung khi cần.
- **Baseline:** nhánh không-memory bỏ load/ghi profile/episodic và memory tools; vẫn chạy identity, policy và commerce theo cùng điều kiện, không đọc lén lịch sử riêng qua CRM.

**Ngoài database memory:** mock đọc file BTC và giữ đơn/lịch hẹn/ticket phát sinh trong RAM; policy retrieval dùng index RAM dựng từ file theo mục/mã BTC, có metadata nguồn, phiên bản, hiệu lực và quyền. Index là dữ liệu dẫn xuất, không phải nguồn sự thật; tài liệu nội bộ không vào context tư vấn, ngày hàng về chỉ lấy từ trường công khai đã lọc.

**Nguồn sự thật:** memory cho nhu cầu/lịch sử; commerce tools cho giá, KM, tồn kho, đơn và lịch hẹn; policy đúng phiên bản cho quyền/điều kiện hậu mãi. Cùng dùng đồng hồ nghiệp vụ `call_date` và múi giờ `Asia/Ho_Chi_Minh`; không lấy ngày máy tính thay ngày scenario.

## 3. Ranh giới an toàn và tính nhất quán

- **Guards tập trung — điểm tích hợp hiện tại:**

  | Guard | Trách nhiệm | Điểm tích hợp |
  |---|---|---|
  | Input | Runtime request/admission, request schema, dedup và PII tokenization/masking. PII detection có giới hạn, không bao phủ mọi PII tự do. | Trước khi graph/model xử lý; owner/replay semantics vẫn do runtime quản lý. |
  | Action | Một common harness execution wrapper áp dụng owner/current-guard và deadline ở mọi node entry, gồm mandatory identity/retrieval; tool/control call được kiểm tra trước dispatch/thực thi. | Trước node entry và tool/control boundary. Existing identity lookup conditions và tool visibility/trusted-argument rules vẫn giữ nguyên. |
  | Result | Sanitize message results/state patch của node trước LangGraph checkpoint; tool-boundary trace được sanitize trước khi giữ/trao cho luồng cancellation. | Common harness wrapper sau node return, trước checkpoint; tool boundary cho trace cancellation. Không tuyên bố field-ownership hay strict patch-schema validator. |
  | Output | Kiểm runtime owner/epoch/version hiện hành và PII trong final text trước khi gửi. | Runtime final response boundary; kết quả AI hết quyền không phát ra. |

  Các guards không bổ sung model calls. MCP client phân loại lỗi tool; host bind định danh và kiểm quyền truy cập đơn. Identity vẫn chỉ CRM lookup, không authentication. Chưa có universal result/patch schema validator, full output claim verification, content moderation hay prompt-injection classifier. Handoff tool đã tạo được ticket BTC; đây không phải workflow tiếp quản của nhân viên.

  Result Guard phân biệt metadata protocol với dữ liệu nghiệp vụ: giữ nguyên `tool_outcomes[].id/name`, `task.call_id/action`, message call IDs và tên tool trong trace. Chỉ mask arguments, payload và trace args/result. Không miễn mask toàn cục cho mọi field tên `id`: ID nằm trong payload nghiệp vụ vẫn bị lọc theo quy tắc PII, kể cả giống hệt correlation ID.
- **Đổi người / đổi kênh:** khi khách đổi người hoặc định danh thay đổi, runtime gỡ customer context không còn đúng scope trước model call tiếp theo và cập nhật lookup input; không để dữ liệu khách cũ lẫn sang khách mới. Serialize memory updates theo customer; kiểm owner/version trước thực thi và gửi để tránh AI và nhân viên cùng trả lời. Không có bước thu hồi/cấp verification evidence trong identity.
- **Lỗi giữa lượt:** khôi phục working state từ checkpoint gần nhất, không tự phát lại tool ghi có thể đã thực hiện nhưng chưa kịp lưu kết quả. Đối soát bằng kết quả/checkpoint/messages và `order.status` khi mock còn giữ runtime; chưa rõ thì bàn giao. Checkpoint không sao lưu `_ORDERS`/lịch hẹn/ticket của mock; không cam kết exactly-once hay phục hồi nghiệp vụ qua restart mock. Transaction memory dài hạn chưa chốt cùng schema Profile/Episodic.
- **Xóa dữ liệu:** xác minh người yêu cầu, xác nhận một câu; trong 72 giờ xóa profile, episode, transcript/audio, checkpoint phiên và trace liên kết cá nhân, đồng thời xóa working state/token map và dữ liệu runtime liên quan trong mock. Không sửa file seed BTC; nếu cần ngăn seed nạp lại người đã xóa, phải bổ sung cơ chế chặn riêng trước khi tuyên bố hỗ trợ xóa đầy đủ. Mock hiện không thay thế một hệ thống xóa dữ liệu production.
- **Giới hạn policy:** quy tắc còn “Đề xuất” ở §6.4 nghiệp vụ là cấu hình chờ duyệt. Khi mâu thuẫn nguồn hoặc thiếu quyền thực thi, ghi việc còn lại/bàn giao; không tự cấp ngoại lệ.

## 4. Vòng đánh giá và cải tiến

```mermaid
flowchart TD
    FIX["Golden set cố định"] --> RUN["Full và baseline<br/>store cô lập, cùng điều kiện"]
    RUN --> MET["Trace → chấm BTC<br/>metrics + ca sai"]
    OUT["Outcome phiên"] --> GAP["Knowledge gaps<br/>gom nhóm + nguồn đề xuất"]
    MET --> GAP
    GAP --> APPROVE{"Người phụ trách duyệt?"}
    APPROVE -- Không --> REJECT["Lưu lý do"]
    APPROVE -- Có --> CAND["KB / prompt ứng viên<br/>+ regression candidate"]
    CAND --> CHECK["Đo vòng 1 trên golden set<br/>so với vòng 0"]
    CHECK --> SAFE{"KPI và an toàn đạt?"}
    SAFE -- Có --> RELEASE["Phát hành phiên bản"]
    SAFE -- Không --> ROLLBACK["Hoàn tác"]
```

Không sửa giá/KM/chính sách chính thức bằng feedback bán hàng. Câu test mới chỉ nhập bộ regression phiên bản kế tiếp; giữ nguyên tập dùng so sánh hai vòng. Model không nhận đáp án/điều kiện chấm; baseline không được lén đọc memory qua CRM hoặc policy retrieval.
