# Contract giao tiếp giữa các thành phần

## 1. Phạm vi và nguồn chuẩn

Đây là đặc tả interface đang dùng, đối chiếu với code hiện tại. Khi có khác biệt giữa luồng đang chạy và kiến trúc đích, ghi rõ phạm vi; không mô tả evidence/verification như một phần của identity runtime.

Thứ tự đối chiếu: yêu cầu và schema BTC → quy tắc nghiệp vụ → [architecture.md](architecture.md) và [workflow_agent.md](workflow_agent.md) → chi tiết interface trong tài liệu này.


- [AgentState và nguồn ghi](architecture.md#21-working-memory--state-và-checkpoint).
- [Workflow và plan contract](workflow_agent.md).
- [Stack và ranh giới PII](technology_decisions.md).
- [Tool BTC](../dataset/btc/schemas/tools.schema.json), [logic tool tham chiếu](../dataset/btc/eval/mock_tools.py).
- [Trace BTC](../dataset/btc/schemas/trace_log.schema.json), [CallBrief](../dataset/btc/schemas/call_brief.schema.json), [HandoffBrief](../dataset/btc/schemas/handoff_brief.schema.json).

**Mốc tuần 1 (historical):** text → perception → identity → agent loop → commerce MCP stdio → phản hồi. Runtime hiện đã chuyển sang orchestrator/native tool-calling và capability dispatch; nội dung tuần 1 bên dưới chỉ còn là mô tả contract/interface lịch sử ở nơi có ghi rõ.

## 2. Quy ước chung và quyền sở hữu

- `JSONValue`: null, boolean, number, string, array hoặc object JSON; payload không chứa Python exception, connection hoặc model object.
- ID là string không rỗng; không suy ra danh tính khách từ `session_id`/`turn_id`. Một session có nhiều turn; gửi lại cùng lượt giữ nguyên `turn_id`.
- Ngày nghiệp vụ: `call_date` dạng `YYYY-MM-DD`; timestamp có timezone; múi giờ nghiệp vụ `Asia/Ho_Chi_Minh`. Không thay ngày scenario bằng ngày máy.
- Tiền là số nguyên VND; `qty` là số nguyên dương. LLM không tính hoặc xác nhận giá thay commerce tool.
- Field bắt buộc phải có; field nullable được nhận null. Collection rỗng là chưa có phần tử, không chứng minh đã tra cứu. Không dùng null để thay lỗi hoặc giả thành công.
- Type nội bộ mới dùng strict validation, từ chối field ngoài contract; payload BTC theo schema BTC. Raw kết quả MCP/mock có thể có field bổ sung nhưng phải lọc trước model; không yêu cầu sửa nguồn BTC cho vừa schema nội bộ.
- `customer_ref` là tham chiếu opaque tới đúng khách trong vùng tin cậy, không phải SĐT. Không mặc định đổi tên `customer_id` của BTC thành `customer_ref` trên wire/trace.

| Chủ sở hữu | Module/file tính từ `src/ecommerce_callcenter_agent/` | Trách nhiệm |
|---|---|---|
| B — `ductrongx` | `agent/contracts.py`, `agent/state.py`, `agent/harness.py`, `agent/cli.py`, `llm/` | Schema nội bộ, graph wiring, model adapter; dependency/config model tại root do B tích hợp |
| A — `nttuyetlan` | `mcp_servers/commerce_server.py`, `tools/`; `configs/mcp.json` tại root | MCP server/client, tool registry và chuyển kết quả |
| C — `PhuongThao-2005` | `perception/`, `identity/`, node tương ứng trong `agent/nodes/` | Hiểu đầu vào, CRM lookup và lọc context nhận diện |

Mỗi payload có một định nghĩa dùng chung; không sao chép schema vào từng module. Đổi field/tên tool/chữ ký phải cập nhật producer, consumer và tài liệu cùng lần tích hợp. Không duy trì alias cũ không còn người gọi.

## 3. Bề mặt tin cậy và luồng xử lý

```mermaid
flowchart TD
    IN[CLI / API / eval adapter] --> INPUT[Input Guard<br/>request/admission/schema/dedup + PII]
    INPUT --> P[Perceive]
    P --> ORCH[Orchestrator]
    ORCH --> ACTION[Action Guard boundary]
    ACTION --> CAP[Identity / Retrieval / Tool / Handoff]
    CAP --> RESULT[Result Guard trước checkpoint]
    RESULT --> ORCH
    RESULT --> TRACE[Sanitized tool-boundary trace]
    ORCH --> RESP[Respond node → final_response]
    RESP --> END[END graph]
    END --> OUTPUT[Output Guard<br/>owner/epoch/version + final-text PII]
    OUTPUT --> OUT[Response]
```

Bốn guards tập trung tại integration boundaries, không phải graph nodes hay LLM calls: Input Guard ở runtime admission kiểm request/schema/dedup và PII; Action Guard common harness wrapper kiểm owner/deadline tại mọi node entry (kể cả mandatory identity/retrieval) và tool/control validation; Result Guard wrapper sanitize node-returned messages/state patch trước checkpoint, cùng tool-boundary trace sanitize phục vụ cancellation; Output Guard runtime kiểm owner/epoch/version và final-text PII trước phát. Xem [bảng trách nhiệm](architecture.md#3-ranh-giới-an-toàn-và-tính-nhất-quán). Identity lookup rules và tool visibility/trusted args vẫn giữ; backend result schema validation thuộc MCP client. Không có universal patch schema/field ownership enforcement, full claim verification, moderation, prompt-injection classifier hoặc business writing guards mới. Retrieval/handoff vẫn `not_configured`.
Raw tên/SĐT/địa chỉ chỉ nằm ở adapter/vùng nội bộ được phân quyền. Token map không nằm trong prompt, messages model, trace hoặc public response. Ví dụ token `[[PHONE_1]]` là quy ước biểu diễn opaque, không phải chuỗi để tool tra CRM trực tiếp. Resolver/executor khôi phục raw value chỉ ở biên được phép. Perception dựa trên model phải nhận text đã token hóa, không được gọi provider ngoài bằng message nguyên bản.

Code không serialize toàn bộ request/state/CRM vào prompt. Kết quả tool là dữ liệu, không có quyền thay system policy. Nhân viên đã nhận phiên: không chạy perception/LLM; chuyển lượt theo owner. Kiểm lại owner/version trước tool ghi và trước khi phát phản hồi; output AI hết quyền không được gửi.

## 4. Adapter → harness

### 4.1. `AgentRequest`

Đầu vào harness nằm trong vùng tin cậy. CLI/API/eval adapter cùng gọi một entrypoint; không dựng agent riêng cho demo/eval.

| Field | Kiểu | Quy tắc |
|---|---|---|
| `session_id` | string | Bắt buộc; khóa phiên/checkpoint |
| `turn_id` | string | Bắt buộc; nhận diện lượt, không tăng khi gửi lại cùng lượt |
| `message` | string | Bắt buộc với luồng text, không chỉ có whitespace; token hóa trước graph/model |
| `channel` | enum | `hotline`, `chat_fanpage`, `zalo_oa`, `web_chat`, `other` |
| `call_date` | date string | Bắt buộc; ngày nghiệp vụ của lượt |
| `identifiers` | object | Bắt buộc, có thể `{}`; chỉ `phone`, `zalo_id`, `fb_id` là string không rỗng khi có |

`identifiers` là manh mối CRM lookup; Identity không xác thực người gọi và không nhận `trusted_evidence`. `Runtime.run(request)` lấy định danh trong vùng trusted của host; caller không tự đặt `customer_ref`, owner hay version.

Ví dụ request đã token hóa tại biên graph (raw value nằm trong token map riêng):

```json
{
  "session_id": "demo-session-01",
  "turn_id": "turn-01",
  "message": "Tôi muốn tìm máy lọc không khí dưới 5 triệu.",
  "channel": "web_chat",
  "call_date": "2026-10-15",
  "identifiers": {}
}
```

Request trùng cùng session/turn và cùng nội dung: adapter/coordinator không khởi chạy lượt mới; nếu có response đã chốt thì trả lại, nếu đang chạy thì báo đang xử lý. Cùng ID nhưng payload khác là conflict. Quy tắc này không bảo đảm exactly-once side effect sau crash; tool ghi vẫn cần đối soát theo kiến trúc.

### 4.2. `AgentResponse`

| Field | Kiểu | Quy tắc |
|---|---|---|
| `session_id`, `turn_id` | string | Khớp request |
| `status` | enum | `completed`, `failed`, `staff_owned` |
| `identity_status` | enum | `unresolved`, `not_found`, `ambiguous`, `resolved`, `error`; public response field remains flat |
| `stop_reason` | enum | `final`, `need_input`, `tool_error`, `loop_limit`, `deadline`, `staff_owned`, `error`; public response field remains flat |
| `tool_calls` | array | Bản đã lọc PII, đúng shape BTC tại §10, không phải toàn bộ ToolMessage |
| `error` | Error hoặc null | Non-null chỉ khi status failed; xem §11 |

`completed` nghĩa lượt đã kết thúc có phản hồi an toàn, không có nghĩa giao dịch thành công. Ví dụ tool lỗi nhưng agent giải thích được giới hạn: completed/tool_error. Model/validation lỗi khiến không có reply hợp lệ: failed/error. Staff_owned không tự tạo ticket/handoff mới. Public response không trả raw state, trace evaluator đầy đủ, profile hay token map.

## 5. Harness state và checkpoint

`AgentState` hiện dùng grouped identity, retrieval và orchestration; khác raw `IdentityResult` (§7) và public `AgentResponse` (§4.2). `messages` dùng `BaseMessage`/`add_messages`. LangGraph `thread_id = session_id`; runtime hiện dùng `InMemorySaver`, không phải SQLite.

`final_response: str | null` là output được Respond chốt từ AIMessage cuối. Node không gọi LLM, không append message và đi thẳng END. Runtime lấy `final_response` qua Output Guard; reset field khi bắt đầu lượt mới, lỗi, đổi customer scope hoặc mất quyền.

`retrieval_context.status` chứa `policy_turn_id`, `episodic_scope`, `profile_turn_id`, `errors`, theo dõi lần thử/freshness chứ không chứng minh context đã nạp thành công. `orchestration` chứa `next_action`, `task`, `last_result`, `step_count`, `tool_outcomes`, `tool_rounds`, `tool_repairs`, `stop_reason`, `identity_attempted_for_turn_id`. Field này nested, không phải top-level state.

Runtime áp dụng `InMemorySaver` và lock theo session trong một instance/process/event loop; restart mất state, không có bảo đảm multi-process hay exactly-once side effect. `profile_update` không được persist bởi retrieval read; memory write tools chưa có.

### Schema Python dùng chung

Đã hiện thực tại `src/ecommerce_callcenter_agent/agent/`:
- `contracts.py`: Entity, PerceptionResult, IdentityResult, AgentRequest/AgentResponse, Error, ProposedToolCall/PlanDecision và TypedDict ToolCall đúng shape trace BTC.
- `state.py`: AgentState và các cấu trúc working state; `messages` dùng reducer `add_messages`. Đây là TypedDict, không phải Pydantic model, không tự validate hoặc tạo giá trị mặc định.

Node validate payload rồi trả partial update; không mutate state và không trả lại toàn bộ state:

```python
from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.agent.state import AgentState

def perception_update(payload: dict) -> dict[str, object]:
    result = PerceptionResult.model_validate(payload)
    return {"perception": result.model_dump(mode="json")}
```

`perception` có thể vắng mặt trước khi Perceive thành công. `identity`, `retrieval_context`, `orchestration`, `handoff` là các nhóm state. Orchestrator bind control routes cùng commerce tools; dispatch không cho trộn control và commerce calls. Retrieval/handoff hiện chỉ báo `not_configured`, không có service hooks.
`IdentityResult` remains the raw internal lookup contract; its flat fields are not AgentState fields. `AgentResponse.identity_status` and `AgentResponse.stop_reason` likewise remain flat public API fields.

Kiểm tra regression bằng `uv run python -m unittest tests.test_agent_contracts -v` từ root repo. Khi chạy script riêng chưa cài package, thêm `src/` vào Python import path; không import theo đường `src.ecommerce_callcenter_agent`.

## 6. Harness ↔ perception

Interface logic: `perceive(text, recent_context, turn_id, call_date) -> PerceptionResult`. Dùng async khi gọi model; không bắt buộc tên hàm Python trước khi triển khai nhưng input/output phải theo mục này.

Input `text` và `recent_context` đã lọc/token hóa, chỉ gồm ngữ cảnh cần thiết. `recent_context` là messages được chọn trong cùng phiên, không phải raw CRM hoặc toàn state.

### `PerceptionResult`

| Field | Kiểu | Quy tắc |
|---|---|---|
| `intent` | string không rỗng | Mô tả ý định do Perceive suy ra, không có enum đóng. Các nhãn như product_search hoặc price_query chỉ là ví dụ; consumer phải chấp nhận nhãn mới, không dùng intent làm quyền gọi tool hoặc tự xác minh danh tính |
| `entities` | array Entity | Dữ kiện trích xuất, không chứng minh nghiệp vụ đã xong |
| `uncertainties` | array string | Điểm thiếu/mơ hồ; không có thì `[]` |

Mỗi `Entity` có đúng các field:
- `name: string`: tên slot, ví dụ `sku`, `category`, `budget_vnd`, `room_area_m2`, `qty`, `phone_ref`, `zalo_id_ref`, `fb_id_ref`.
- `value: JSONValue`: giá trị chuẩn hóa; định danh là token, tiền là integer. Không biết giá trị thì không tạo entity giả với null.
- `source_turn_id: string`: lượt phát biểu gốc; tham chiếu lịch sử phải giữ ID lượt gốc, không nhận là lời mới.
- `source_text: string`: đoạn bằng chứng đã token hóa trong message nguồn.

```json
{
  "intent": "product_search",
  "entities": [
    {"name": "budget_vnd", "value": 5000000, "source_turn_id": "turn-01", "source_text": "dưới 5 triệu"}
  ],
  "uncertainties": ["Chưa biết diện tích phòng"]
}
```

Quan hệ “dưới” nằm trong bằng chứng và phải được giữ khi lập query, không tự biến thành khách chấp nhận mọi giá bằng ngưỡng. Intent chính không làm mất nhu cầu phụ trong text/context. Câu “mẫu đó” cần ngữ cảnh để chọn đúng SKU; còn nhiều lựa chọn thì hỏi, không chọn đại. Output lỗi schema xử lý theo §11; không thay bằng kết quả rỗng giả thành công.

## 7. Harness ↔ identity ↔ CRM

Interface: `resolve_identity(identifiers, prior_identity, crm_client) -> IdentityResult`. Chạy trong vùng trusted; không nhận perception/evidence và không truyền CRM client/raw identifier cho model.

### `IdentityResult`

| Field | Kiểu | Quy tắc |
|---|---|---|
| `identity_status` | enum | `unresolved`, `not_found`, `ambiguous`, `resolved`, `error` |
| `customer_ref` | string hoặc null | Non-null khi một CRM customer được resolve |
| `reason` | enum | `no_identifier`, `not_found`, `multiple_candidates`, `resolved`, `conflicting_identifiers`, `lookup_failed` |
| `identifiers` | object | Raw lookup identifiers nội bộ |
| `matches` | array | CRM records nội bộ |
| `identity_changed` | boolean | Yêu cầu dọn context liên quan định danh cũ |

Raw identifiers và CRM records chỉ tồn tại trong trusted context/resolver. State/model chỉ nhận identifiers/matches đã mask; ambiguous matches có thể dùng để hỏi làm rõ, không được tự chọn candidate. Identity chỉ CRM lookup, không xác thực khách, OTP, evidence hay tự cấp quyền cá nhân.

Quy tắc: không identifier → `unresolved/no_identifier`; không match → `not_found/not_found`; một customer duy nhất → `resolved/resolved` ngay; nhiều candidate → `ambiguous/multiple_candidates`; identifier đầu vào cùng chỉ về các tập customer không giao nhau → `not_found/conflicting_identifiers`; CRM failure → `error/lookup_failed`. Các identifier được query riêng rồi giao kết quả theo customer ID.

Identity là CRM lookup, không phải authentication; không có OTP, evidence, verified/unverified hay quyền truy cập cá nhân phát sinh từ kết quả lookup.

```json
{
  "identity_status": "ambiguous",
  "customer_ref": null,
  "reason": "multiple_candidates",
  "identifiers": {"phone": "[[PHONE_1]]"},
  "matches": [{"customer_id": "masked-customer-1"}],
  "identity_changed": false
}
```

## 8. Context builder ↔ LLM ↔ guard

Context builder chọn system policy, metadata, messages hợp lệ, perception, identity và việc chờ/xác nhận. Retrieval/handoff hiện chưa cấu hình và không có service hooks; không có persistence Profile/Episodic hoặc memory write tools.

`llm/` là đường gọi LiteLLM dùng chung. Perception và planner không tạo provider client riêng. Model phải hỗ trợ structured output/tool calling; thiếu cấu hình hoặc capability thì báo lỗi rõ, không tự chuyển model khác giữa full/baseline.

### Orchestrator native tool calls

Orchestrator bind `route_identity`, `route_retrieval`, `route_handoff` cùng commerce tools. Code route identity theo đầu vào và retrieval theo turn/scope. Retrieval/handoff chỉ trả `not_configured`; attempt metadata không chứng minh đã load dữ liệu. Dispatch kiểm call/batch, capability result được ghép ToolMessage với `ok=false` khi chưa cấu hình. Commerce giữ loop executor → observe → orchestrator.

Tối đa 4 vòng control/tool, 1 lần sửa schema và deadline toàn lượt mặc định 8 giây. Đây là giới hạn runtime, không phải cam kết latency.

`retrieval_node(state)` và `handoff_node(state)` trả partial state update với `orchestration.last_result = {node, ok: false, status: "not_configured"}`. Retrieval giữ nguyên nội dung context và cập nhật attempt metadata; handoff ghi failed/not_configured, giữ ticket hiện có và không đổi owner. Không gọi backend/LLM, không service injection, không dữ liệu giả.

## 9. Executor ↔ MCP client ↔ commerce server

### 9.1. Interface nội bộ

- Client mở session stdio theo `configs/mcp.json`, initialize, dùng lại session và đóng tài nguyên khi kết thúc; không spawn server mỗi turn.
- `list_tools()` cung cấp tên, description, input JSON Schema thực tế. Registry nội bộ gắn logical name BTC với transport name, quyền và output projection.
- `call_tool(name, args, timeout)` gọi một tool và trả `ToolOutcome` cho executor; timeout hữu hạn lấy từ budget còn lại.
- `ToolOutcome` nội bộ: `status = ok | error | unknown`; `result_present: boolean`; `result: JSONValue` chỉ có khi result_present true; `error: Error | null`. result_present false thì bỏ field result. Đây không phải payload wire MCP, cũng không phải item trace BTC.
- Kết quả nghiệp vụ như `{found:false}` hoặc `{items:[]}` là ok. `{error:"unknown_sku"}` là error nhưng result_present true và giữ payload gốc. Transport timeout chưa nhận response: result_present false. Unknown dành cho side effect tool ghi chưa xác định, không phải cách biểu diễn khách không tồn tại.
- `CallToolResult` content/structuredContent/isError được client giải mã theo SDK MCP; không tự dựng một giao thức JSON ngoài MCP. Output sai cấu trúc là lỗi, không đoán bằng cách regex log stdout.

Tên logical BTC và tên tham số bắt buộc phải giữ nguyên. Ưu tiên expose đúng tên nếu SDK/provider hỗ trợ. Nếu transport/provider bắt buộc tên an toàn khác, registry mapping tường minh hai chiều; trace vẫn dùng tên BTC. Không coi tên alias là contract nghiệp vụ mới.

Correlation IDs do host tạo phải giữ nguyên xuyên `AIMessage.tool_calls[].id` → `orchestration.tool_outcomes[].id` → `ToolMessage.tool_call_id`; control route giữ cùng ID trong `orchestration.task.call_id`. Result Guard không mask metadata này hoặc tên tool/action, kể cả có đoạn 12 chữ số. Arguments, payload và trace args/result vẫn được lọc PII, không có bypass theo tên field `id` trong dữ liệu nghiệp vụ.

### 9.2. Bốn tool tuần 1

| Tool logical | Input | Output/đặc điểm bắt buộc |
|---|---|---|
| `crm.get_customer` | Ít nhất một trong phone/zalo_id/fb_id | found; khi trùng có ambiguous/candidates; chỉ resolver tin cậy nhận raw result |
| `catalog.search` | query/category/sku/max_price_vnd/min_room_area_m2 tùy chọn theo BTC | items; giá niêm yết không phải cam kết giá cuối; không tìm thấy trả items rỗng |
| `inventory.check` | sku; executor truyền on=call_date | sku, in_stock, qty; discontinued/successor_sku/restock_expected khi có và được phép |
| `pricing.get_quote` | sku; on=call_date; qty (mặc định 1); customer_phone/address/basket_skus khi có căn cứ và được phép | list_price_vnd, final_price_vnd và thông tin KM theo BTC; final_price_vnd là giá một đơn vị theo mock, không tự diễn giải thành tổng giỏ |

Theo mô tả BTC, adapter chấp nhận ngày on; CRM/catalog mock không có tham số này thì wrapper xử lý metadata, không truyền kwargs không được hỗ trợ. Các tool ngày nhạy cảm bắt buộc nhận ngày đã resolve, không dùng default REF/ngày máy. Input/output chi tiết lấy từ schema và mock BTC được liên kết ở §1; không chép lại thành một schema đối nghịch.

CRM không nằm trong tool registry tự do của planner; identity vẫn gọi qua cùng MCP client. CRM lookup không xác thực khách và không tự cấp quyền dùng dữ liệu cá nhân. Giá có điều kiện theo khách chỉ được truyền customer_phone khi caller có căn cứ/scope được phép. Ref/token được khôi phục thành raw args ở trusted executor, không để token PHONE đi vào lookup thật.

Server bọc logic BTC và giữ cùng runtime instance, không tạo Commerce DB. Không sửa dataset/schema/mock BTC để làm demo dễ hơn. Lọc `_internal_price_floor_vnd`, các trường nội bộ, PII và nội dung không được phép trước model/customer; không chỉ bỏ một field rồi mặc định mọi field còn lại đều public. Tool stderr dùng cho log, stdout chỉ dành giao thức stdio.

### 9.3. Observation và lỗi

Executor ghép đúng tool call theo runtime ID, tạo ToolMessage từ kết quả đã lọc và cập nhật trace từ cùng lần thực thi. ToolMessage lỗi phải nói rõ không có dữ liệu kiểm chứng. Không dùng proposal của model làm trace lần gọi thực tế. Đọc độc lập có thể song song; phụ thuộc SKU hoặc dữ liệu kết quả trước thì thực thi theo dependency. Tool ghi tuần tự và phải qua confirmation/owner/version guard khi được triển khai.

## 10. Trace và adapter đánh giá

`AgentResponse` không thay `AgentTraceLine`. Eval adapter bổ sung run_id, config, scenario_id, call, turn cùng metadata cần thiết, xuất JSONL đúng [trace_log.schema.json](../dataset/btc/schemas/trace_log.schema.json). Không tự chế scenario/call cho request live để giả đã xuất trace BTC hợp lệ.

Item `tool_calls` chỉ dùng `{name: string, args: object, result?: JSONValue}`. Không thêm status/error/turn_id/tool_call_id ở cấp item; ID và trạng thái nằm runtime/messages. Payload lỗi nhận được có thể nằm trong result. Chưa nhận kết quả thì **bỏ result**, không gán null; null chỉ khi tool thật sự trả JSON null. Trace dùng logical name BTC và args thực đã áp dụng (bản lọc PII), kể cả ngày on do executor bổ sung.

Ví dụ item trace có lỗi nghiệp vụ thật, không phải bản ghi thành công:

```json
{
  "name": "inventory.check",
  "args": {"sku": "SKU-NOT-FOUND", "on": "2026-10-15"},
  "result": {"sku": "SKU-NOT-FOUND", "error": "unknown_sku"}
}
```

Questions/claims trích từ lời thực đã phát, không lấy expected answer hoặc tin nhãn model tự gán. Facts dùng phải phản ánh sử dụng có ý nghĩa; memory_writes theo yêu cầu BTC, không lấy một dict rỗng để chứng minh đã ghi memory. Latency đo bằng đồng hồ runtime; không điền 0 giả hoặc phát câu chờ để làm đẹp TTFT. Trace luôn lọc PII, không log secret.

## 11. Contract lỗi nội bộ

`Error` gồm `code: string`, `message: string` đã lọc và `source: enum(adapter, perception, identity, llm, guard, mcp, harness)`. Không trả stack trace/credential/raw PII cho customer. Code khởi đầu:

| Code | Xử lý |
|---|---|
| invalid_request / turn_conflict | Adapter từ chối trước loop, không gọi model/tool |
| configuration_error | Báo thiếu cấu hình; không fallback giả |
| invalid_model_output | Sửa tối đa theo budget §8; không đạt thì failed |
| tool_validation_error / permission_denied | Không thực thi; observation đủ rõ để hỏi/sửa đúng phần thiếu |
| tool_timeout / tool_unavailable / invalid_tool_result | Không giả có dữ liệu; kết thúc an toàn hoặc retry đọc đúng giới hạn |
| deadline_exceeded / loop_limit | Dừng, không tiếp tục tool call; chỉ phát thông tin đã kiểm |
| owner_changed | Chặn output AI cũ; chuyển quyền xử lý cho coordinator |

Một Error không tự trở thành field của item trace BTC. Identity lookup lỗi phải được phân biệt với not_found. Public failure response chỉ khi request đã có session/turn hợp lệ; lỗi parse request ở transport/CLI được adapter báo trực tiếp, không bịa ID để dựng AgentResponse.

## 12. Ranh giới ngoài tuần 1

| Ranh giới | Contract đã có / điều không tự chốt |
|---|---|
| Audio → perception | ASR local tạo text lượt khách cùng điểm chưa chắc và nguồn; envelope audio/segmentation cụ thể chưa định nghĩa tại đây. |
| Harness ↔ retrieval | Node trả `not_configured`, chỉ cập nhật routing attempt metadata, không đọc/ghi context. |
| Agent ↔ handoff | Node trả `not_configured`, không tạo ticket hoặc đổi owner. |
| Identity | CRM seed lookup; ambiguous cần làm rõ. Không có authentication/evidence verification. |
| Harness ↔ checkpoint | LangGraph `InMemorySaver`, thread_id=session_id; không bền qua restart, không backup RAM commerce hay bảo đảm khôi phục side effect. |

Không triển khai consumer cho những payload chưa chốt bằng cách tự đoán schema. Chỉ cần chốt bổ sung trước khi mở slice tương ứng; không dùng các phần ngoài tuần 1 làm điều kiện chặn server/perception hiện tại.

## 13. Historical milestones and interface checklist

1. **B / task #2:** chuyển state đã có thành code, hiện thực request/response và schema chung; thống nhất interface perception/identity/client với A/C; merge contract trước khi chờ hoàn thiện harness. CLI gọi model thật và kiểm cách ly session để đóng task.
2. **A / #3, C / #4:** chuẩn bị MCP server và perception song song từ thiết kế hiện có; không phải chờ harness hoàn thiện. Dùng schema chung khi nối.
3. **A / #5:** client thật mở đường cho C #6 lookup CRM và B #7 tool loop.
4. **C / #8, A / #9:** tích hợp node/context và đối chiếu kết quả commerce; B #10 nghiệm thu chung.

Current runtime contract:
- Producer/consumer dùng cùng schema và quy tắc lỗi, không gửi field ngầm.
- Graph hiện chạy perceive → orchestrator, capability dispatch, commerce tool/observe; control action không trộn commerce batch.
- Hỏi tiếp cùng phiên giữ đúng sản phẩm; ambiguous identity hỏi làm rõ, không tự chọn candidate và không xác thực qua evidence.
- Retrieval/handoff hiện chỉ báo `not_configured`, không có backend/service hooks hoặc logic nghiệp vụ.
- Giá/tồn kho theo call_date; tool lỗi/hết loop không có claim thành công giả. Trace đúng schema BTC; output chỉ phát khi còn owner/version hợp lệ.

## 14. Historical implementation milestone — Perception / Identity and integration #8
- `perceive(text, recent_context, turn_id, call_date, *, client=None, model="fast")` trả PerceptionResult; keyword-only client/model phục vụ bind dịch vụ chung. Trong graph, node lấy client qua LangGraph Runtime; không khởi tạo provider riêng. JSON output được kiểm Pydantic và đối chiếu nguồn; không tự retry ngoài budget. Slot phổ biến dùng tên chung, intent vẫn là chuỗi mở.
- `perceive_node(state)` và `identity_node(state)` giữ chữ ký một state và chỉ trả partial update. `HumanMessage` và `AIMessage` có `additional_kwargs.turn_id` nguồn; không coi ID message là turn ID. Perceive không đọc message được đánh dấu private.
- `LLMContext` ở `agent/context.py` chứa dịch vụ và SessionTrust theo lượt. SessionTrust/vault/raw identifiers không vào AgentState, checkpoint hay prompt; không chứa evidence.
- `Runtime.run(request)` không nhận `trusted_evidence`. Identity resolver chỉ nhận identifiers, prior identity và CRM client; một customer unique resolve ngay. Mỗi supplied identifier được truy vấn riêng, giao kết quả theo customer ID.
- Raw CRM records chỉ dùng nội bộ trusted resolver/context. Resolver trả `IdentityResult` theo contract phẳng tại §7; identity node ánh xạ sang nhóm `identity` của AgentState, gồm masked matches/identifier refs và lookup revisions. Ambiguous matches được giữ cho planner hỏi làm rõ, không đưa profile/order data.
- CRM lỗi là `error/lookup_failed`, không phải not-found; không dùng cache cũ để phỏng đoán. Khi định danh thay đổi, xóa context liên quan trước khi planner.
- Khi đổi người/quyền cũ mất hiệu lực, RemoveMessage gỡ lịch sử riêng; reset summary/context/quote/cart, loại slot/pending riêng và entity không còn nguồn hợp lệ. Host có thể giữ message `visibility=public` hoặc slot/subject `public:` đã phân loại; marker không do caller tự cấp. Không tự coi việc bổ sung định danh lần đầu là đổi người rồi xóa nhu cầu công khai trước đó.
- `runtime.set_owner(session_id, owner)` là coordinator nội bộ trong một process: kiểm quyền trước Perceive, giữa các node và trước phát phản hồi. Epoch giữ ngoài nhánh checkpoint đang chạy để commit graph không đảo ngược takeover. Lượt nhân viên nhận không gọi model; AI draft hết quyền không được gửi. Không bảo đảm điều phối đa process.
- Runtime có bộ token hóa PII theo quy tắc: SĐT/CCCD/email và tên/địa chỉ có nhãn; không nhận diện đầy đủ PII tự do. Source/turn ID model-facing cũng được kiểm. Toàn graph có deadline cấu hình mặc định 8 giây; chưa chứng minh p95 đạt yêu cầu.
- CLI thử tương tác truyền deadline 45 giây, có thể đổi bằng `--turn-timeout`; runtime không đổi mặc định 8 giây. Hết deadline trả Error `turn_timeout`, không làm mất thông tin phân biệt với `execution_error`. UUID chuẩn chỉ được nhận dạng là ID opaque trong metadata nguồn; PII trong nội dung/entity vẫn kiểm như cũ, source ID vẫn phải khớp nguồn thực tế.
- Nghiệm thu lịch sử: `scripts/smoke_thao.py --live-model` đã chạy model được cấu hình và CRM MCP stdio thật, kể cả graph đổi người. Đây không phải kiểm chứng authentication; test hành vi nằm ở `tests/test_perception.py`, `tests/test_identity.py`, `tests/test_identity_integration.py`.
