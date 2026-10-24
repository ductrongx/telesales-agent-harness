# Contract giao tiếp giữa các thành phần

## 1. Phạm vi và nguồn chuẩn

Đây là đặc tả interface để team triển khai, **không phải mô tả runtime đã tồn tại**. Các tên kiểu/hàm bên dưới là quy ước nội bộ được định nghĩa trong tài liệu này; không phải tên bắt buộc của BTC. Khi hiện thực, dùng Pydantic 2 cho payload và LangGraph cho state/messages; không tạo một chuẩn song song với schema BTC.

Thứ tự đối chiếu: yêu cầu và schema BTC → quy tắc nghiệp vụ → [architecture.md](architecture.md) và [workflow_agent.md](workflow_agent.md) → chi tiết interface trong tài liệu này. Nếu nguồn mâu thuẫn, ghi rõ để thống nhất trước khi code; không âm thầm thay quy tắc nghiệp vụ.

Nguồn bắt buộc dùng lại:
- [AgentState và nguồn ghi](architecture.md#21-working-memory--state-và-checkpoint).
- [Workflow và plan contract](workflow_agent.md).
- [Stack và ranh giới PII](technology_decisions.md).
- [Tool BTC](../dataset/btc/schemas/tools.schema.json), [logic tool tham chiếu](../dataset/btc/eval/mock_tools.py).
- [Trace BTC](../dataset/btc/schemas/trace_log.schema.json), [CallBrief](../dataset/btc/schemas/call_brief.schema.json), [HandoffBrief](../dataset/btc/schemas/handoff_brief.schema.json).

**Tuần 1:** text → perception → identity → agent loop → commerce MCP stdio → kết quả → phản hồi; bốn tool đọc CRM/catalog/inventory/quote. Chưa cam kết audio, UI/API HTTP, memory MCP, RAG, tạo/sửa đơn hoặc handoff đầy đủ. Kiến trúc đích vẫn có hai MCP server. Các mục về thành phần ngoài tuần 1 xác định ranh giới, không yêu cầu triển khai sớm.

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
| C — `PhuongThao-2005` | `perception/`, `identity/`, node tương ứng trong `agent/nodes/` | Hiểu đầu vào, xác minh và lọc context nhận diện |

Mỗi payload có một định nghĩa dùng chung; không sao chép schema vào từng module. Đổi field/tên tool/chữ ký phải cập nhật producer, consumer và tài liệu cùng lần tích hợp. Không duy trì alias cũ không còn người gọi.

## 3. Bề mặt tin cậy và luồng xử lý

```mermaid
flowchart TD
    IN[CLI / API / eval adapter] --> TRUST[Vùng tin cậy: validate, token hóa PII, owner gate]
    TRUST --> P[Perception từ text đã token hóa]
    P --> ID[Identity: CRM MCP và evidence nội bộ]
    ID --> CTX[Context được phép dùng]
    CTX --> PLAN[LLM plan]
    PLAN --> GUARD[Code validate / guard]
    GUARD --> TOOL[MCP client → server]
    TOOL --> OBS[Lọc kết quả → observation]
    OBS --> CTX
    GUARD --> FINAL[Kiểm draft / owner / version]
    FINAL --> OUT[Response và trace đã lọc]
```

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

`identifiers` do khách cung cấp chỉ là manh mối lookup, **không phải bằng chứng đã xác thực**. Không cho caller tự khai `verified`, owner hay version trong request. Owner/version lấy từ session coordinator/state nội bộ; evidence từ kênh xác thực phải qua adapter tin cậy riêng, không đọc từ text hoặc metadata tự khai.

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
| `reply` | string hoặc null | Nội dung đã qua guard khi completed; null khi failed/staff_owned |
| `identity_status` | enum | `unverified`, `ambiguous`, `verified`; không chứa ứng viên CRM |
| `stop_reason` | enum | `final`, `need_input`, `tool_error`, `loop_limit`, `deadline`, `staff_owned`, `error` |
| `tool_calls` | array | Bản đã lọc PII, đúng shape BTC tại §10, không phải toàn bộ ToolMessage |
| `error` | Error hoặc null | Non-null chỉ khi status failed; xem §11 |

`completed` nghĩa lượt đã kết thúc có phản hồi an toàn, không có nghĩa giao dịch thành công. Ví dụ tool lỗi nhưng agent giải thích được giới hạn: completed/tool_error. Model/validation lỗi khiến không có reply hợp lệ: failed/error. Staff_owned không tự tạo ticket/handoff mới. Public response không trả raw state, trace evaluator đầy đủ, profile hay token map.

## 5. Harness state và checkpoint

`AgentState` **giữ nguyên field và quy tắc tại architecture §2.1**, không rút thành một state khác trong tài liệu này. `messages` dùng `BaseMessage` và reducer `add_messages`, không thay bằng array JSON tùy ý. LangGraph `thread_id = session_id`; checkpoint SQLite tách khỏi memory SQLite và RAM commerce.

Quy tắc phối hợp:
- Perception/identity/node trả phần cập nhật state thuộc trách nhiệm, harness áp dụng; không cùng sửa state shared tùy ý.
- Perception thay cả nhóm mỗi turn; `tool_calls` reset đầu turn mới sau khi xuất trace, không reset giữa các vòng observe.
- `customer_ref`, identity, owner/version do code xác lập; LLM không được tự ghi.
- `stage` khởi tạo S1, thuộc S1–S6/H1; không đồng nhất intent với stage. Bước S6 chuẩn bị khép phiên chưa thay sự kiện xác nhận đóng phiên.
- Giá trị `confirmed_slots` phải có `source_turn_id`; kết quả trích xuất hoặc memory không tự trở thành xác nhận của khách.
- Đổi người: vô hiệu ref/quyền cũ, gỡ private context và slot/evidence riêng liên quan, giữ nhu cầu công khai chỉ khi còn phù hợp. Không tái dùng context cá nhân từ checkpoint trước khi identity gate cho phép.
- Dữ liệu checkpoint phải được lọc theo ranh giới PII; không lưu raw token map như một field graph tùy ý.
- `turn_results` là metadata runtime tùy chọn trong checkpoint: map `turn_id` tới fingerprint SHA-256 của toàn bộ request đã chuẩn hóa và `AgentResponse` JSON đã chốt. Không lưu raw request/identifiers trong map này; không đưa nó vào context model.
- Runtime hiện serialize theo session bằng `asyncio.Lock` trong một instance/process/event loop, bao gồm bước đọc checkpoint và chốt kết quả/rollback. Request trùng đang chạy chờ; khi đã chốt thì trả response cũ (kể cả failed). Khác payload cùng ID trả `turn_conflict`. Lượt thử lại sau lỗi đã chốt dùng ID mới.
- Cài đặt hiện dùng `InMemorySaver`, không phải SQLite bền vững. Lock không bảo vệ nhiều process; không có bảo đảm exactly-once sau crash hay cho tool ghi.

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

`perception` được phép vắng mặt trước khi Perceive thành công; không khởi tạo intent giả để lấp chỗ trống. Harness chịu trách nhiệm khởi tạo các field còn lại theo architecture (collection rỗng, summary rỗng, quote/ref null, handoff false, identity unverified, stage S1). Không đặt raw request/identifiers hoặc service client vào graph state. Schema chỉ kiểm cấu trúc và tính nhất quán; nó không chứng minh evidence xác minh hoặc PII đã được lọc.

IdentityResult yêu cầu reason verified và customer_ref khi verified; ambiguous phải đi với multiple_candidates; mọi kết quả chưa verified có ref null. AgentResponse kiểm quan hệ status/reply/error/stop_reason. ToolCall giữ nguyên khác biệt giữa thiếu result và result null. PlanDecision không thay guard kiểm quyền/handoff; ToolOutcome và payload memory chưa được hiện thực trong hai file này.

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

Interface logic: `resolve_identity(identifiers, perception, prior_identity, verification_evidence, crm_client) -> IdentityResult`. Chỉ chạy trong vùng tin cậy; không truyền client/evidence raw cho model.

### `IdentityResult`

| Field | Kiểu | Quy tắc |
|---|---|---|
| `identity_status` | enum | unverified/ambiguous/verified |
| `customer_ref` | string hoặc null | Non-null chỉ khi verified |
| `reason` | enum | `no_identifier`, `not_found`, `multiple_candidates`, `verification_required`, `verified`, `identity_changed`, `lookup_failed` |
| `pending_checks` | array string | Mô tả điều cần khách bổ sung, không lộ thông tin riêng của ứng viên |
| `identity_changed` | boolean | Yêu cầu invalidation context người cũ trước planner |

Các field này là metadata điều khiển, không mở rộng object `state.perception`. Raw candidates/profile/orders giữ riêng trong vùng resolver; không trả như context mặc định. Private context chỉ được context builder lấy sau verified và đúng scope.

Quy tắc quyết định:
1. Không có định danh hoặc CRM không tìm thấy → unverified; vẫn tư vấn công khai.
2. Nhiều ứng viên → ambiguous, customer_ref null; không dùng lịch sử từng ứng viên để model đoán.
3. Một ứng viên nhưng chỉ có định danh tự khai → unverified/verification_required.
4. Verified cần evidence đáng tin gắn đúng candidate: liên kết kênh đã được xác thực bởi adapter tin cậy hoặc quy trình xác minh được team/nghiệp vụ duyệt. Câu “đúng là tôi”, tên khớp hoặc LLM đánh dấu confirmation không tự đủ.
5. Evidence hợp lệ cùng người trong phiên được tái dùng khi còn hiệu lực; có dấu hiệu đổi người thì vô hiệu trước khi đọc thêm dữ liệu riêng.
6. CRM lỗi khác với not_found: trả lookup_failed, giữ unverified hoặc invalidate quyền không còn chắc; không dùng hồ sơ cache để đoán.

Thiết kế hiện chưa chốt giao thức xác minh production hoặc nhà cung cấp OTP. Tuần 1 không tuyên bố đã xác thực thật khi chỉ có CRM seed. Demo evidence tin cậy phải ghi rõ nguồn mô phỏng nội bộ và không mở cờ verified tự khai trên public request. Chưa có evidence hợp lệ thì nhánh unverified/ambiguous là kết quả đúng, không phải lỗi cần lách.

```json
{
  "identity_status": "ambiguous",
  "customer_ref": null,
  "reason": "multiple_candidates",
  "pending_checks": ["Cần xác minh người đang liên hệ theo quy trình được phép"],
  "identity_changed": false
}
```

## 8. Context builder ↔ LLM ↔ guard

Context builder chọn system policy, metadata không nhạy cảm, stage, messages hợp lệ, perception, identity status, việc chờ/xác nhận và evidence liên quan. Giữ cặp assistant-tool-call/ToolMessage; không gửi raw CRM, `_internal_*`, token map hoặc expected answer từ bộ chấm. Private memory chỉ dùng khi verified; giá/tồn kho cũ không thay kết quả tool hiện tại.

`llm/` là đường gọi LiteLLM dùng chung. Perception và planner không tạo provider client riêng. Model phải hỗ trợ structured output/tool calling; thiếu cấu hình hoặc capability thì báo lỗi rõ, không tự chuyển model khác giữa full/baseline.

### `PlanDecision` — theo workflow hiện có

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `action` | enum | `ask`, `respond`, `tool`, `handoff` |
| `stage` | enum | S1–S6/H1, đề xuất để code kiểm điều kiện |
| `missing_slots` | array string | Slot thực sự cần bổ sung |
| `tool_calls` | array `{name, args}` | Đề xuất gọi tool; không phải kết quả thực thi |
| `evidence_refs` | array string | Tham chiếu evidence thực tế có trong context |
| `stop_reason` | string hoặc null | Lý do dừng ngắn gọn, không chứa suy luận nội bộ dài |

Với ask/respond, model cung cấp thêm `draft_text: string` không rỗng; action tool có ít nhất một call và draft_text null; ask/respond không kèm call. Handoff dùng HandoffBrief đúng schema khi đã triển khai, tuần 1 không advertise action này là khả dụng. Adapter chịu trách nhiệm chuẩn hóa provider tool-calling sang quyết định nội bộ, không yêu cầu tool result do model tự tạo. ID lời gọi từ provider/runtime giữ trong messages, không thêm vào item trace BTC.

Guard kiểm schema/action khả dụng, tên tool, scope, input, stage và evidence. Model không được tự cập nhật metadata/quyền. Gửi draft sau kiểm claim/PII và owner/version; không stream raw token rồi mới kiểm.

Loop: tối đa 4 vòng tool/observe mỗi lượt; tối đa 1 lần sửa output schema/guardrail khi còn ngân sách. Deadline khởi đầu 8 giây theo workflow, là cấu hình cần đo chứ không phải cam kết latency. Tool đọc timeout chỉ thử lại tối đa 1 lần nếu còn thời gian; tool ghi timeout phải đối soát, không phát lại mù. Hết giới hạn trả thông tin đã kiểm/hỏi phần thiếu, không giả có tool result.

## 9. Executor ↔ MCP client ↔ commerce server

### 9.1. Interface nội bộ

- Client mở session stdio theo `configs/mcp.json`, initialize, dùng lại session và đóng tài nguyên khi kết thúc; không spawn server mỗi turn.
- `list_tools()` cung cấp tên, description, input JSON Schema thực tế. Registry nội bộ gắn logical name BTC với transport name, quyền và output projection.
- `call_tool(name, args, timeout)` gọi một tool và trả `ToolOutcome` cho executor; timeout hữu hạn lấy từ budget còn lại.
- `ToolOutcome` nội bộ: `status = ok | error | unknown`; `result_present: boolean`; `result: JSONValue` chỉ có khi result_present true; `error: Error | null`. result_present false thì bỏ field result. Đây không phải payload wire MCP, cũng không phải item trace BTC.
- Kết quả nghiệp vụ như `{found:false}` hoặc `{items:[]}` là ok. `{error:"unknown_sku"}` là error nhưng result_present true và giữ payload gốc. Transport timeout chưa nhận response: result_present false. Unknown dành cho side effect tool ghi chưa xác định, không phải cách biểu diễn khách không tồn tại.
- `CallToolResult` content/structuredContent/isError được client giải mã theo SDK MCP; không tự dựng một giao thức JSON ngoài MCP. Output sai cấu trúc là lỗi, không đoán bằng cách regex log stdout.

Tên logical BTC và tên tham số bắt buộc phải giữ nguyên. Ưu tiên expose đúng tên nếu SDK/provider hỗ trợ. Nếu transport/provider bắt buộc tên an toàn khác, registry mapping tường minh hai chiều; trace vẫn dùng tên BTC. Không coi tên alias là contract nghiệp vụ mới.

### 9.2. Bốn tool tuần 1

| Tool logical | Input | Output/đặc điểm bắt buộc |
|---|---|---|
| `crm.get_customer` | Ít nhất một trong phone/zalo_id/fb_id | found; khi trùng có ambiguous/candidates; chỉ resolver tin cậy nhận raw result |
| `catalog.search` | query/category/sku/max_price_vnd/min_room_area_m2 tùy chọn theo BTC | items; giá niêm yết không phải cam kết giá cuối; không tìm thấy trả items rỗng |
| `inventory.check` | sku; executor truyền on=call_date | sku, in_stock, qty; discontinued/successor_sku/restock_expected khi có và được phép |
| `pricing.get_quote` | sku; on=call_date; qty (mặc định 1); customer_phone/address/basket_skus khi có căn cứ và được phép | list_price_vnd, final_price_vnd và thông tin KM theo BTC; final_price_vnd là giá một đơn vị theo mock, không tự diễn giải thành tổng giỏ |

Theo mô tả BTC, adapter chấp nhận ngày on; CRM/catalog mock không có tham số này thì wrapper xử lý metadata, không truyền kwargs không được hỗ trợ. Các tool ngày nhạy cảm bắt buộc nhận ngày đã resolve, không dùng default REF/ngày máy. Input/output chi tiết lấy từ schema và mock BTC được liên kết ở §1; không chép lại thành một schema đối nghịch.

CRM không nằm trong tool registry tự do của planner; identity vẫn gọi qua cùng MCP client. Giá có điều kiện theo khách chỉ được truyền customer_phone khi đúng người/scope; chưa verified thì không dùng lịch sử ứng viên để hưởng KM cá nhân. Ref/token được khôi phục thành raw args ở trusted executor, không để token PHONE đi vào lookup thật.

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
| Audio → perception | ASR local tạo text lượt khách cùng điểm chưa chắc và nguồn; không đưa lời nhân viên thành chỉ thị khách. Envelope audio/segmentation cụ thể chưa được định nghĩa tại đây; text sau ASR đi cùng đường xử lý text |
| Harness ↔ mcp-memory | Đúng customer/scope đã xác minh, provenance, TTL/quyền theo thiết kế. Schema Profile/Episodic, tên tool ghi cụ thể, query/result và transaction vẫn chưa chốt; không mặc định bảng/key-value/JSON lưu trữ |
| Retrieval → context | Chỉ item có nguồn, quyền, phiên bản/ngày phù hợp; cập nhật memory_context query/items theo architecture; không đưa tài liệu nội bộ vào tư vấn |
| Bootstrap → CallBrief | Dùng call_brief.schema.json; dữ liệu tự suy ra từ memory được phép, không đọc must_not_ask/đáp án scenario. Validate bản nội bộ rồi projection PII trước model/UI |
| Agent → handoff | HandoffBrief theo BTC, validate raw trong vùng tin cậy trước mask; queued không đồng nghĩa nhân viên đã nhận. Không thêm mã stage handoff |
| Đóng phiên → episodic | Sự kiện đóng phiên đã được harness xác nhận mới kích hoạt ghi episode; S6 hoặc im lặng tự nó chưa đủ. Payload lưu episode còn phụ thuộc thiết kế memory |
| Harness ↔ checkpoint | LangGraph SQLite, thread_id=session_id; không backup RAM commerce và không bảo đảm phục hồi side effect ngoài checkpoint |

Không triển khai consumer cho những payload chưa chốt bằng cách tự đoán schema. Chỉ cần chốt bổ sung trước khi mở slice tương ứng; không dùng các phần ngoài tuần 1 làm điều kiện chặn server/perception hiện tại.

## 13. Mốc giao việc và nghiệm thu interface

1. **B / task #2:** chuyển state đã có thành code, hiện thực request/response và schema chung; thống nhất interface perception/identity/client với A/C; merge contract trước khi chờ hoàn thiện harness. CLI gọi model thật và kiểm cách ly session để đóng task.
2. **A / #3, C / #4:** chuẩn bị MCP server và perception song song từ thiết kế hiện có; không phải chờ harness hoàn thiện. Dùng schema chung khi nối.
3. **A / #5:** client thật mở đường cho C #6 lookup CRM và B #7 tool loop.
4. **C / #8, A / #9:** tích hợp node/context và đối chiếu kết quả commerce; B #10 nghiệm thu chung.

Checklist khi nối module:
- Producer/consumer dùng cùng schema và quy tắc lỗi, không gửi thêm field ngầm.
- Chạy text → perception → identity → model → MCP thật → observation → final; không gọi mock trực tiếp từ harness để thay đường MCP.
- Hỏi tiếp cùng phiên giữ đúng sản phẩm hoặc hỏi lại khi mơ hồ; hai phiên không lẫn dữ liệu.
- SĐT dùng chung/đổi người không lộ lịch sử; định danh chưa xác minh vẫn tư vấn hàng công khai.
- Giá/tồn kho theo call_date, không lộ giá sàn nội bộ; tool lỗi/hết loop không có claim thành công giả.
- Trace đúng schema BTC; output chỉ phát khi còn owner/version hợp lệ. Kiểm chứng đường checkpoint/owner đầy đủ khi phần coordinator tương ứng được triển khai, không tuyên bố tính năng chưa có.

## 14. Implementation Perception / Identity và tích hợp #8 — 25/10/2026

- Graph local đã nối `owner gate → perceive → identity → plan`; planner vẫn trả text, chưa có tool loop #7. Vì vậy chưa coi toàn bộ luồng tuần 1/#10 đã hoàn tất.
- `perceive(text, recent_context, turn_id, call_date, *, client=None, model="fast")` trả PerceptionResult; keyword-only client/model phục vụ bind dịch vụ chung. Trong graph, node lấy client qua LangGraph Runtime; không khởi tạo provider riêng. JSON output được kiểm Pydantic và đối chiếu nguồn; không tự retry ngoài budget. Slot phổ biến dùng tên chung, intent vẫn là chuỗi mở.
- `perceive_node(state)` và `identity_node(state)` giữ chữ ký một state và chỉ trả partial update. `HumanMessage` và `AIMessage` có `additional_kwargs.turn_id` nguồn; không coi ID message là turn ID. Perceive không đọc message được đánh dấu private.
- `LLMContext` ở `agent/context.py` chứa dịch vụ và SessionTrust theo lượt. SessionTrust/vault/identifiers/evidence không vào AgentState, checkpoint hay prompt. Trusted context không lấy từ metadata/cờ verified do khách tự khai.
- Evidence cụ thể là `identity/evidence.py::IdentityEvidence(session_id, customer_ref, source, expires_at)` do host cấp. Nguồn hiện chấp nhận `internal_demo` hoặc `trusted_adapter`; chưa hiện thực OTP/provider production. `run(request, trusted_evidence=...)` là interface host nội bộ, không phải field AgentRequest. Evidence phải đúng session, subject CRM và chưa hết hạn; dict JSON tự khai không là evidence.
- Resolver dùng lớp thực tế `CommerceMCPClient` và `ToolResult`, không gọi hàm BTC trực tiếp. `crm.get_customer` cần TrustedContext; raw candidates chỉ dùng nội bộ resolver. Đọc kênh từ `identities` trong kết quả CRM; nhiều ứng viên hoặc các hint không khớp không được tự verified. Cache lookup giữ kết quả quyết định an toàn, invalidation khi hint/evidence/người thay đổi; lỗi lookup không cache lâu dài.
- Khi đổi người/quyền cũ mất hiệu lực, RemoveMessage gỡ lịch sử riêng; reset summary/context/quote/cart, loại slot/pending riêng và entity không còn nguồn hợp lệ. Host có thể giữ message `visibility=public` hoặc slot/subject `public:` đã phân loại; marker không do caller tự cấp. Không tự coi việc bổ sung định danh lần đầu là đổi người rồi xóa nhu cầu công khai trước đó.
- `runtime.set_owner(session_id, owner)` là coordinator nội bộ trong một process: kiểm quyền trước Perceive, giữa các node và trước phát phản hồi. Epoch giữ ngoài nhánh checkpoint đang chạy để commit graph không đảo ngược takeover. Lượt nhân viên nhận không gọi model; AI draft hết quyền không được gửi. Không bảo đảm điều phối đa process.
- Runtime có bộ token hóa PII theo quy tắc: SĐT/CCCD/email và tên/địa chỉ có nhãn; không nhận diện đầy đủ PII tự do. Source/turn ID model-facing cũng được kiểm. Toàn graph có deadline cấu hình mặc định 8 giây; chưa chứng minh p95 đạt yêu cầu.
- CLI thử tương tác truyền deadline 45 giây, có thể đổi bằng `--turn-timeout`; runtime không đổi mặc định 8 giây. Hết deadline trả Error `turn_timeout`, không làm mất thông tin phân biệt với `execution_error`. UUID chuẩn chỉ được nhận dạng là ID opaque trong metadata nguồn; PII trong nội dung/entity vẫn kiểm như cũ, source ID vẫn phải khớp nguồn thực tế.
- Nghiệm thu thực: `scripts/smoke_thao.py --live-model` chạy model được cấu hình và CRM MCP stdio thật, kể cả graph đổi người; verified trong smoke là evidence mô phỏng nội bộ được ghi rõ. Test hành vi nằm ở `tests/test_perception.py`, `tests/test_identity.py`, `tests/test_identity_integration.py`; không lấy fixture model làm bằng chứng live.
