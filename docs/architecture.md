# Kiến trúc hệ thống

> **Kiến trúc mục tiêu:** một agent có state, hai MCP server, triển khai local theo M1. [Quyết định công nghệ](technology_decisions.md) giải thích lựa chọn; [workflow](workflow_agent.md) mô tả mỗi lượt xử lý. Đây không phải sơ đồ các thành phần đã triển khai.

## 1. Sơ đồ tổng thể

```mermaid
flowchart TB
    C["Khách: chat / chọn kênh / audio offline"] --> UI["Streamlit"]
    H["Nhân viên / người duyệt"] --> UI
    UI <-->|"HTTP / phản hồi đã kiểm"| API["FastAPI"]
    API -->|"Audio"| ASR["ASR local + chuẩn hóa"]
    API -->|"Text + metadata"| G
    ASR -->|"Lượt thoại có vai trò"| G["Harness LangGraph"]
    G <-->|"Context đã lọc PII"| LLM["LiteLLM → LLM API"]
    G <--> WS["Working state RAM / session"]
    G <--> CP[("Checkpoint SQLite / thread_id = session_id")]
    G --> MC["MCP client + tool guard"]
    MC <-->|"stdio"| MEM["mcp-memory"]
    MC <-->|"stdio"| COM["mcp-commerce"]
    MEM <--> MDB[("Memory SQLite")]
    COM --> MOCK["Mock tools BTC / trạng thái runtime RAM"]
    MOCK --> SRC["File catalog / KM / CRM / tồn kho BTC"]
    COM --> RAG["Policy retrieval"]
    RAG --> IDX["Index truy hồi RAM + E5 local"]
    POL["File policy BTC"] -->|"Chunk + phiên bản + quyền"| IDX
    G -->|"PII-safe trace"| TR["JSONL"]
    EV["Runner full / baseline"] -->|"Cùng entrypoint"| G
    TR --> QA["Bộ chấm BTC + báo cáo"]
    QA --> IMP["Cải tiến có người duyệt"]
    IMP -->|"Bản được duyệt"| KB["KB / prompt có phiên bản"]
    KB -->|"Dựng lại index"| IDX
    KB --> G
    API -->|"Nhận bàn giao / cập nhật kết quả"| MC
```

| Thành phần | Trách nhiệm và ranh giới |
|---|---|
| Streamlit | Chat tự động cho khách; Call Brief, timeline, hàng chờ và thao tác nhận/xử lý cho nhân viên. Đa kênh mô phỏng bằng metadata, chưa cần API tổng đài thật. |
| FastAPI | Nhận một envelope gồm `session_id`, `turn_id`, `message` hoặc audio, kênh/định danh, `call_date`; kiểm quyền người dùng, loại request trùng và điều phối owner. Không chứa logic tính giá. |
| ASR / perception | Chuyển audio thành text local; chuẩn hóa tiếng Việt và đánh dấu dữ kiện chưa chắc. Với audio hai người, M1 dùng vai trò từ dữ liệu/ánh xạ được xác nhận; không đưa lời nhân viên thành lời khách. Diarization tự động để M2. |
| Harness | Load state → nhận diện/truy hồi → plan/action loop → kiểm phản hồi → ghi nhớ. API và eval cùng gọi `agent/harness.py`; không có agent demo riêng. |
| MCP client / guard | Validate schema, scope, quyền ghi, deadline; chuyển PII token sang dữ liệu thật ở biên nội bộ. Bỏ trường nội bộ trước khi trả tool result cho LLM. |
| mcp-memory | Phụ trách bộ nhớ dài hạn của agent và truy hồi thông tin cần thiết cho lượt hiện tại. Schema, đơn vị lưu và giao diện đọc/ghi Profile/Episodic chưa chốt; xem §2. Không lưu bảng nghiệp vụ bán hàng. |
| mcp-commerce | Bọc `dataset/btc/eval/mock_tools.py`: đọc dữ liệu BTC từ file, dùng logic giá/KM/tồn kho và trạng thái đơn/lịch hẹn/ticket trong RAM của mock. Không tạo Commerce DB. Policy retrieval nằm tại đây để chỉ cần hai server M1. |
| Working state / checkpoint | Harness xử lý state trên RAM và lưu snapshot bằng LangGraph SQLite checkpointer; `thread_id = session_id`. Khôi phục phiên từ checkpoint gần nhất, không thay thế Profile/Episodic và không khôi phục RAM của mock commerce. |
| Eval / cải tiến | Trace từ lượt thực tế; chấm full/baseline, tổng hợp lỗi/knowledge gap và đưa thay đổi vào quy trình duyệt ngoài luồng tư vấn. |

**Triển khai:** một tiến trình API/harness, một UI và hai tiến trình MCP; ASR/embedding nạp sẵn, audio chạy worker/thread local để không chặn chat. Chưa cần microservice mạng, Redis hoặc hàng đợi phân tán. Memory SQLite do mcp-memory ghi; Checkpoint SQLite do harness/checkpointer ghi, bật WAL và serialize cập nhật theo session/customer. Không có Commerce DB. Giữ cùng instance mock qua các phiên trong một lượt chạy demo/eval; mỗi lượt chạy độc lập khởi tạo mock riêng. Checkpoint giữ tiến trình agent qua restart, nhưng trạng thái đơn/lịch hẹn/ticket trong RAM mock không tồn tại qua restart mock.

## 2. Mô hình dữ liệu và bộ nhớ

**Phạm vi database:** chỉ phục vụ memory/state của agent: bộ nhớ dài hạn và checkpoint phiên. Catalog, CRM seed, giá/KM, tồn kho, đơn, lịch hẹn và ticket do mock BTC đọc file/giữ runtime phục vụ; không thiết kế các bảng commerce tương ứng. Ba tầng bộ nhớ là ba vai trò, không phải ba database hay bắt buộc ba bảng.

| Tầng bộ nhớ | Nơi lưu | Nội dung và quy tắc |
|---|---|---|
| Working | RAM + checkpoint SQLite theo `session_id` | Metadata phiên, messages, perception, memory context, stage, owner/version, lựa chọn hiện hành và bằng chứng tool; xem §2.1. State không đồng nghĩa toàn bộ LLM context. |
| Profile | Dự kiến trong Memory SQLite; chưa thiết kế schema | Giữ thông tin về khách còn phù hợp để sử dụng. Chưa chốt cách biểu diễn, cập nhật và truy hồi. |
| Episodic | Dự kiến trong Memory SQLite; chưa thiết kế schema | Giữ diễn biến/lịch sử tương tác để tiếp nối và hỗ trợ hậu mãi. Chưa chốt đơn vị lưu, cấu trúc và cách truy hồi. |

### 2.1. Working memory — state và checkpoint

Harness xử lý `AgentState` trên RAM; LangGraph SQLite checkpointer lưu snapshot theo `thread_id = session_id` ở ranh giới bước graph và trước khi kết thúc lượt. Lượt tiếp theo trong cùng phiên hoặc sau khi khởi động lại dùng cùng thread ID để nạp checkpoint gần nhất; phiên mới dùng thread ID mới. Checkpoint không phải schema bảng nghiệp vụ tự thiết kế. Field để phẳng, chỉ group kết quả Perceive và retrieval:

```text
AgentState
├── session_id: str
├── turn_id: str
├── customer_ref: str | null
├── identity_status: unverified | ambiguous | verified
├── channel: str
├── call_date: str                       # YYYY-MM-DD
├── owner: str                          # agent hoặc ID nhân viên
├── version: int
├── stage: str                          # giai đoạn hội thoại, không phải intent
├── messages: list[BaseMessage]          # HumanMessage / AIMessage / ToolMessage
├── conversation_summary: str
├── perception
│   ├── intent: str
│   ├── entities: list[object]
│   └── uncertainties: list[str]
├── memory_context
│   ├── query: str
│   └── items: list[object]              # nội dung liên quan + nguồn
├── confirmed_slots: dict[slot_ref, {value, source_turn_id}]
├── pending_items: list[{id, kind, subject_ref, question, proposed_value, source_turn_id}]
├── cart: list[{line_id, sku, qty}]
├── quote_snapshot: {cart_snapshot, quotes, quoted_on, source_tool_call_ids} | null
├── handoff_requested: bool
├── tool_calls: list[{name: str, args: object, result?: JSON value}]
└── turn_results?: dict[turn_id, {fingerprint: str, response: AgentResponse JSON}]
```

`turn_results` là metadata điều phối, chỉ runtime ghi sau khi chốt lượt; không đưa
vào context LLM. Cùng request trả lại response đã chốt, payload khác cùng turn ID bị từ chối.
Runtime hiện khóa theo session trong một instance/process/event loop và dùng `InMemorySaver`;
không bảo đảm điều phối nhiều worker hoặc exactly-once qua crash.

#### Nguồn ghi và quy tắc cập nhật

**LLM chỉ đề xuất dữ liệu có cấu trúc; code validate và áp dụng vào state.** Metadata, quyền xử lý và kết quả tool không do LLM tự xác nhận.

| Field | Ghi khi nào / lấy từ đâu | Ai ghi và cập nhật thế nào |
|---|---|---|
| `session_id`, `turn_id` | Nhận request từ API/eval | Code giữ session qua nhiều lượt; đổi turn khi có lượt mới, giữ cùng ID khi gửi lại lượt đó. |
| `channel`, `call_date` | Metadata request/scenario | Code gán; dùng ngày nghiệp vụ, không tự lấy ngày máy thay scenario. |
| `customer_ref`, `identity_status` | Nhận diện từ CRM/định danh và câu xác minh | Code gắn ref sau xác minh; đổi người thì xóa context riêng của người trước. Chưa xác minh không truy hồi lịch sử riêng; SĐT không unique một người. |
| `owner`, `version` | Khởi tạo phiên và khi nhận/bàn giao quyền | Code giữ owner; tăng version sau cập nhật được chấp nhận. Serialize cập nhật, kiểm owner/version trước khi áp dụng kết quả hoặc gửi phản hồi. |
| `stage` | Sau khi hiểu lượt và quan sát kết quả tool | LLM đề xuất, code kiểm điều kiện chuyển; giữ qua nhiều turn, không đổi chỉ vì intent đổi. Mã S1–S6/H1 theo bảng dưới; handoff dùng `handoff_requested` và `owner`, không thêm mã stage riêng. |
| `messages` | Nhận lời khách, phản hồi LLM, kết quả tool | Code/node thêm message bằng reducer `add_messages`. Giữ cặp tool call/result hợp lệ khi chọn hoặc rút gọn lịch sử. |
| `conversation_summary` | Khi lịch sử vượt ngân sách context | LLM đề xuất tóm tắt, code cập nhật trước khi rút gọn messages; giữ việc đang chờ, không dùng summary thay bằng chứng tool. |
| `perception` | Mỗi turn, từ message và ngữ cảnh gần nhất | Perceive trích intent/entities/điểm chưa chắc; code validate rồi thay cả nhóm. Entity chưa đồng nghĩa khách đã xác nhận hay nghiệp vụ đã thành công. |
| `memory_context` | Retrieval dựa trên Perceive/ngữ cảnh hoặc yêu cầu đọc thêm | Code ghi query và items có nguồn cùng nhau; làm mới theo lượt, không dùng kết quả cũ như kết quả truy hồi mới. Nếu gộp nhiều truy vấn, giữ liên kết nguồn trong từng item. |
| `confirmed_slots` | Khách xác nhận thông tin trong phiên | LLM đề xuất từ lời khách, code kiểm và ghi theo `slot_ref` có phạm vi sản phẩm/đơn; đổi giá trị thì thay/vô hiệu xác nhận cũ. Không tự coi fact từ memory là đã xác nhận trong phiên. |
| `pending_items` | Phát hiện thiếu/mâu thuẫn hoặc gửi câu hỏi xác nhận | LLM đề xuất, code thêm/cập nhật theo ID; giải quyết xong thì xóa. Xác nhận phải gắn đúng đối tượng/giá trị, không giữ xác nhận cũ khi đối tượng thay đổi. |
| `cart` | Khách chọn/đổi SKU hoặc số lượng | LLM đề xuất, code kiểm SKU/qty rồi cập nhật đúng dòng. Đây là lựa chọn hiện hành, không chứng minh đã tạo đơn. |
| `quote_snapshot` | Tool trả báo giá cho giỏ hiện tại | Code lấy từ tool, giữ nguồn và điều kiện; đổi SKU/qty/điều kiện thì vô hiệu quote không còn khớp, lấy lại khi cần. `source_tool_call_ids` tham chiếu ID trong messages LangGraph, không thêm ID vào bản ghi trace BTC. |
| `handoff_requested` | Khách yêu cầu hoặc agent/guardrail cần bàn giao | Mặc định `false`; LLM đề xuất hoặc code kích hoạt. Giữ `true` khi chờ, reset khi đã tiếp nhận hoặc hủy yêu cầu hợp lệ. Ticket thành công chưa đồng nghĩa người thật đã nhận; chỉ đổi owner khi thực sự tiếp nhận. |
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

**Vòng đời:** metadata giữ theo phiên; Perceive/context và `tool_calls` làm mới theo lượt; stage, giỏ và việc chờ giữ đến khi có thay đổi rõ. Messages dùng reducer chuẩn. Các collection ban đầu rỗng, summary rỗng, quote/ref chưa có là `null`, handoff là `false`; stage bắt đầu ở nhận diện.

#### Mã giai đoạn hội thoại

| Mã | Giai đoạn | Mục tiêu |
|---|---|---|
| `S1` | Nhận diện và tiếp nối | Xác minh khách, chuẩn bị Call Brief, xác định việc đang cần xử lý. |
| `S2` | Làm rõ nhu cầu | Bổ sung nhu cầu/biến thể còn thiếu; không hỏi lại thông tin hợp lệ. |
| `S3` | Tư vấn | Tìm, so sánh sản phẩm, kiểm giá/KM/tồn kho theo tool. |
| `S4` | Xử lý băn khoăn | Giải quyết phản đối, mâu thuẫn và điều chỉnh lựa chọn. |
| `S5` | Xác nhận và thực hiện | Xác nhận đúng giỏ/điều kiện rồi gọi tool đặt hàng hoặc hành động đã thống nhất. |
| `S6` | Khép phiên | Thông báo kết quả, ghi outcome và việc cần tiếp nối. |
| `H1` | Hậu mãi | Tra đơn, đổi trả, bảo hành hoặc vận đơn theo quyền và policy. |

Khởi tạo ở `S1`; có thể đi thẳng tới giai đoạn phù hợp khi đã đủ ngữ cảnh, hoặc quay lại khi khách đổi ý. `S6` đóng phiên, không xóa lịch sử và không có nghĩa khách đã mua. Việc hẹn lại/bàn giao có thể phát sinh ở bất kỳ stage; chỉ ghi đã thực hiện sau khi tool xác nhận.

**Ranh giới:** graph/model dùng token/ref, không gửi PII nguyên bản ra model ngoài. Context builder chọn messages, memory và kết quả tool cần thiết, không serialize toàn bộ state vào prompt. Giải phóng RAM không xóa checkpoint; restart khôi phục được state đã checkpoint, không bảo đảm phục hồi phần chưa lưu hoặc side effect của tool. Dữ liệu cần dùng giữa các phiên vẫn ghi qua mcp-memory (Profile/Episodic chưa chốt schema).

### 2.2. Profile memory — chưa thiết kế

**Chưa chốt thiết kế.** Đã bỏ schema `customer_profiles`, JSON mẫu và quy ước key–value trước đó; chúng không còn là thiết kế hiện tại.

Cần quyết định cách biểu diễn thông tin, phạm vi áp dụng, cập nhật khi khách đổi ý và truy hồi theo nhu cầu của lượt hiện tại. Chưa chọn giữa slot chuẩn, fact có mô tả hay cách kết hợp; chưa chốt số bảng.

### 2.3. Episodic memory — chưa thiết kế

**Chưa chốt thiết kế.** Đã bỏ schema `episodes`, JSON mẫu và quy ước `need_refs`/journey trước đó; chúng không còn là thiết kế hiện tại.

Cần quyết định đơn vị lưu, mức độ tóm tắt/cấu trúc và cách truy hồi diễn biến qua nhiều phiên, bao gồm mua mới và hậu mãi. Yêu cầu của đề về tóm tắt từng cuộc gọi vẫn phải được đáp ứng; chưa chốt cách ánh xạ yêu cầu đó thành schema và cơ chế truy hồi.

### 2.4. Thiết kế hiện tại và nguyên tắc truy hồi

- **Working memory:** xử lý trên RAM, checkpoint bền theo `session_id`, schema tại §2.1; dùng lại cùng phiên, không thay bộ nhớ dài hạn của khách.
- **Long-term memory:** do mcp-memory phụ trách, dự kiến dùng SQLite. Profile/Episodic chưa có schema được chốt; không mặc định phải có hai bảng hay phải lưu JSON key–value.
- **Truy hồi chọn lọc:** sau khi xác minh khách, lấy thông tin cần cho Call Brief và yêu cầu hiện tại; trong phiên truy hồi thêm khi thiếu. Có thể cache memory của khách trên RAM để tra cứu, nhưng `memory_context` và prompt chỉ chứa phần được chọn; không đồng nhất state/cache với LLM context.
- **Không hỏi lại thông tin đã biết:** trước khi hỏi một thông tin có thể đã có, cần truy hồi memory phù hợp. Cách tìm kiếm và lọc kết quả là phần chưa chốt, không giả định agent tự biết các key tùy ý trong database.
- **Giữ lịch sử hữu ích:** không loại lịch sử mua hàng chỉ vì đã chốt đơn; hậu mãi có thể cần các lần tư vấn/mua trước. Điều này không đồng nghĩa nạp toàn bộ lịch sử mỗi lượt.
- **Đúng người, đúng ngữ cảnh:** chỉ truy hồi lịch sử riêng sau khi xác minh danh tính; không dùng SĐT làm khóa duy nhất của một người. Phân biệt thông tin lịch sử với thông tin hiện hành; giá/KM/tồn kho/trạng thái đơn vẫn kiểm tra qua tool.
- **Ghi nhớ:** cần chọn thông tin đáng lưu và xử lý thay đổi/mâu thuẫn, nhưng giao diện ghi, quy tắc cập nhật và transaction cụ thể sẽ được xác định cùng thiết kế Profile/Episodic.

**Ngoài database memory:** mock đọc file BTC và giữ đơn/lịch hẹn/ticket phát sinh trong RAM; policy retrieval dùng index RAM dựng từ file theo mục/mã BTC, có metadata nguồn, phiên bản, hiệu lực và quyền. Index là dữ liệu dẫn xuất, không phải nguồn sự thật; tài liệu nội bộ không vào context tư vấn, ngày hàng về chỉ lấy từ trường công khai đã lọc.

**Nguồn sự thật:** memory cho nhu cầu/lịch sử; commerce tools cho giá, KM, tồn kho, đơn và lịch hẹn; policy đúng phiên bản cho quyền/điều kiện hậu mãi. Cùng dùng đồng hồ nghiệp vụ `call_date` và múi giờ `Asia/Ho_Chi_Minh`; không lấy ngày máy tính thay ngày scenario.

## 3. Ranh giới an toàn và tính nhất quán

- **PII boundary:** dữ liệu định danh/giao nhận thật chỉ xử lý trong vùng nội bộ được phân quyền (memory, RAM và mock); graph/model dùng token/ref, log dùng bản mask. Validate tool/brief nguyên bản trong vùng tin cậy **trước** khi mask bản trace; không ép SĐT đã mask khớp regex SĐT thật của Handoff Brief. Khôi phục tên/xưng hô/địa chỉ chỉ trên đúng bề mặt được phép.
- **Đổi người / đổi kênh:** khi nghi đổi người, loại private context cũ trước khi xác minh. Khi nhiều kênh cùng liên hệ, serialize cập nhật memory theo customer; kiểm lại owner/version trong working state trước khi gửi để tránh AI và nhân viên cùng trả lời.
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
