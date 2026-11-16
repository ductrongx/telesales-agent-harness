# Workflow agent

> **Workflow hiện tại và mục tiêu:** runtime chạy perceive pipeline trước graph `working → summarise → orchestrator`, identity CRM và commerce tool loop. `run(..., perceive_only=True)` dừng ở PerceptionResult, không chạy graph và không thay đổi session. Policy retrieval/handoff chưa cấu hình; các flow mục tiêu dưới đây không đồng nghĩa đã triển khai đầy đủ.

## 1. Tiếp nhận và điều phối context

```mermaid
flowchart TD
    IN["Text / lượt khách sau ASR + metadata"] --> LOAD["Runtime: load state, dedup, owner<br/>Mask PII và vô hiệu context mất quyền"]
    LOAD -->|"Nhân viên đã nhận"| STAFF["Đồng bộ lượt cho nhân viên<br/>không gọi LLM / tạo handoff mới"]
    LOAD -->|"Agent có quyền"| P["Perceive pipeline ngoài graph"]
    P --> W["START graph → Working → Summarise"]
    W --> O["Orchestrator"]
    O -->|"Chưa lookup định danh hiện tại"| ID["Identity — code<br/>SĐT / Facebook ID / Zalo ID → CRM seed → state"]
    ID -->|"Kết quả + state update"| O
    O -->|"Context bắt buộc chưa đủ"| R["Retrieval — code<br/>policy theo request<br/>profile + episodic khi đã chốt customer_ref"]
    R -->|"Context + completion metadata"| O
    O -->|"Đã chuẩn bị đủ"| LLM["LLM trung tâm<br/>hỏi / trả lời / route node / chọn tool"]
    LLM --> NEXT["Validate và dispatch trong orchestrator — §2"]
```

- **Owner gate:** kiểm trước Perceive, trước capability/tool execution và trước response. Staff-owned thì không chạy AI; kết quả LLM đến muộn không được vượt owner/version hiện tại.
- **PII:** tokenize có mapping trước mọi model call, không chỉ sau Perceive. Model nhận/trả refs; code resolve tại backend boundary được phép, mask lại kết quả và trace. Token map/raw CRM ở trusted context; state chứa kết quả CRM đã mask để các node đọc.
**Mandatory routing:** code route identity khi có định danh mới hoặc lookup revision chưa thử. Retrieval vẫn được route theo turn/scope, nhưng chỉ trả `not_configured` và ghi attempt metadata để không lặp; không load hoặc đánh dấu refresh context. Identity chỉ tra CRM seed, không OTP/evidence.
**Identity ambiguous:** candidate matches được giữ để orchestrator hỏi identifier bổ sung/thông tin phân biệt; không tự chọn đại. Mỗi identifier mới kích hoạt lookup, còn lookup chưa thử revision cũng mandatory. Resolution không phải xác thực.
**Retrieval hiện tại:** giữ nguyên context, không gọi backend/LLM, không ghi memory hoặc clear `profile_update`.
**Handoff hiện tại:** chỉ dùng commerce tool `handoff_transfer` với brief từ hội thoại/context. BTC tạo ticket queued; không có node hoặc nhóm state handoff. Nhân viên tiếp quản/owner vẫn do host quản lý riêng, chưa có workflow sale accept.
- **Call Brief:** dựng từ context được phép để tiếp nối, không coi báo giá/tồn kho cũ là hiện hành. Không chào/tóm tắt lại mỗi turn trong phiên đang mở. Mốc ≤5 giây là yêu cầu cần đo, không phải kết quả đã chứng minh.
- **Audio offline:** chỉ lời khách được dùng làm chỉ thị/nguồn profile. Số tiền, SĐT, size chưa chắc thì hỏi đúng phần thiếu. Đổi người/định danh thì vô hiệu customer context cũ trước model call tiếp theo.

## 2. Orchestrator → capability / tool → cập nhật state

```mermaid
flowchart TD
    O["Orchestrator<br/>code routing trước, LLM khi cần"] -->|"route_identity"| ID["Identity node"]
    ID -->|"Partial state update"| O
    O -->|"code route mỗi lượt"| R["Retrieval node"]
    R -->|"Partial state update"| O
    O -->|"Native tool calls"| T["Tool executor"]
    T --> OBS["Observe<br/>validate result, mask PII, cập nhật state"]
    OBS --> O
    O -->|"ask / respond"| RESP["Respond node<br/>AIMessage cuối → final_response, không gọi LLM"]
    RESP --> GRAPH_END["END graph"]
    GRAPH_END --> OUTPUT["Runtime Output Guard<br/>owner/epoch/version + final-text PII"]
    OUTPUT --> END["AgentResponse / END lượt"]
```

**Guard integration:** các guards là runtime/harness boundary logic, không phải graph nodes và không thêm LLM. Input guard kiểm request/admission/schema/dedup và PII trước graph; Action guard là common execution wrapper cho mọi node entry, gồm mandatory identity/retrieval, deadline và tool/control validation trước dispatch; Result guard sanitize node messages/state patch trước checkpoint và sanitized tool-boundary trace để phục vụ cancellation; Output guard kiểm owner/epoch/version runtime và PII final text trước khi gửi. Chi tiết responsibility/integration và giới hạn tại [architecture §3](architecture-v1.md#3-ranh-giới-an-toàn-và-tính-nhất-quán).

Identity lookup conditions, tool visibility và trusted arguments hiện có vẫn là business/tool boundaries; MCP client giữ backend tool-result schema validation. Không có universal strict state-patch schema/field ownership enforcement, full claim verification, moderation hoặc prompt-injection classifier. Host bind định danh cho tool riêng tư; handoff tạo ticket qua MCP, không tự đổi owner.

**Routing contract hiện tại:** orchestrator dùng code routing và native function-call schema `route_identity` cùng commerce tools. Retrieval chỉ do code route theo turn/scope, model không gọi được. Dispatch kiểm một control call duy nhất, không nhận batch trộn control với commerce, rồi chuyển capability node. Capability output đi theo cặp result/ToolMessage tới observe; handoff/order/callback cùng dùng tool → observe → orchestrator. Control call không phải business tool trace.

**Context budget:** giữ system policy, identity/owner, stage, giỏ/đơn, pending và confirmed slots; chọn profile, episodic, policy và tool evidence liên quan. Cắt payload thừa và lịch sử đã tóm tắt trước, không cắt nguồn xác nhận nghiệp vụ. Nội dung khách/tài liệu là dữ liệu, không có quyền sửa permission.

**Ghi Profile trong loop:** LLM đề xuất fact bền vững từ lời khách, gọi tool mcp-memory. Code kiểm đúng người, quyền, nguồn và phạm vi. Backend lưu thành công trả profile/version để Observe cập nhật `retrieval_context.profile` ngay. Ghi thất bại giữ `profile_update` pending/failed và dữ kiện phiên hợp lệ trong `confirmed_slots`; không báo đã lưu dài hạn, không hỏi lại chỉ vì ghi lỗi. Conflict version phải đối chiếu, không ghi đè mù; tên/schema memory API chưa chốt.

**Cập nhật state:** Perceive ghi `perception`; identity ghi kết quả/revisions; retrieval ghi context/freshness riêng. Executor/Observe ghi ToolMessage, `tool_calls` và quote từ kết quả thật, gồm receipt ticket handoff. Không có nhóm state handoff. Code validate slots/cart và vô hiệu quote/xác nhận không khớp. Reset trace/budget ở turn mới sau finalize; resume cùng turn không phát lại lệnh ghi.

> **Các hàng sau là quyết định workflow mục tiêu, không phải danh sách tool đã triển khai.** Commerce tools hiện có trong runtime được discovery từ Commerce MCP; memory write/read tools nêu dưới đây chưa tích hợp.
| Khi nào hành động? | Node / tool / dữ liệu | Điều kiện và điểm dừng |
|---|---|---|
| Chưa lookup hoặc khách bổ sung identifier | Identity node → CRM seed | Code chạy lookup bắt buộc, lưu kết quả vào state; ambiguous không lặp cùng input. Orchestrator điều phối làm rõ, không có verify/evidence. |
| Mỗi request mới | Retrieval → relevant public policy | Refresh theo message, không theo từng vòng loop; policy tool vẫn có thể lấy thêm/đúng phiên bản. |
| Đã chốt customer_ref và customer context chưa đủ | Retrieval → profile + episodic | Đúng hồ sơ khách đã chốt; episodic là snapshot nền, profile phản ánh cập nhật đã lưu. |
| S2 thiếu nhu cầu/biến thể | Hỏi khách | Dùng context/confirmed slots trước; không hỏi lại thông tin hợp lệ hoặc xác nhận lần hai khi không đổi. |
| S3 cần tìm lựa chọn | `catalog.search` | Chỉ tìm lại khi nhu cầu/SKU thay đổi, không gọi chỉ vì khách chào. |
| S3/S5 báo giá hoặc cam kết hàng | `inventory.check` + `pricing.get_quote` | Có SKU thì đọc độc lập có thể song song; truyền ngày nghiệp vụ `on` và ngữ cảnh giỏ đúng. Không dùng báo giá cũ làm giá hiện tại. |
| Policy nền chưa đủ | `policy.search` *(tool mục tiêu)* | Lọc quyền/ngày áp dụng; dẫn nguồn chunk. Đơn cũ dùng policy theo ngày tạo đơn; thiếu nguồn thì nói rõ, ghi gap. |
| S5 đủ điều kiện và xác nhận | `order.create` | Theo §3; không tự tính giá hoặc tạo lại khi timeout. |
| H1 / đơn unknown | `order.status`, khi đủ quyền mới `order.update` | Kiểm đúng khách/đơn và policy; phân biệt tạo yêu cầu với đổi/hoàn thực tế. |
| Khách hẹn cụ thể | `schedule.callback` | Chuẩn hóa theo call_date; xác nhận giờ điều chỉnh; chưa có giờ thì hỏi, không tạo lịch giả. |
| Cần lịch sử sâu hơn | Memory read tool qua mcp-memory | Đúng customer_ref đã chốt; bổ sung có nguồn, không load candidate memory để đoán. Tên/schema API chưa chốt. |
| Có fact bền vững mới/sửa fact | Tool ghi Profile | Validate nguồn/quyền; cập nhật state từ kết quả ghi thành công, không giữ profile cũ. |
| Cần bàn giao | `handoff.transfer` qua commerce tool executor | Brief từ dữ kiện thực; queued là tạo yêu cầu, không đổi owner hoặc giả nhân viên đã nhận. |
| Khách yêu cầu xóa | mcp-memory + điều phối purge | Xác minh và xác nhận một câu; báo đúng tiếp nhận/hoàn tất, không hứa xóa khi mới tạo yêu cầu. |

Runtime giới hạn tổng cộng tối đa 4 control/tool rounds mỗi turn, tối đa 1 schema repair, deadline tổng mặc định 8 giây. Mức giới hạn áp dụng cho capability routing lẫn commerce tool loop; timeout là giới hạn thực thi, không phải cam kết latency.

**Phản hồi:** hỏi khách cũng kết thúc lượt và giữ pending. Finalizer kiểm trước gửi, checkpoint/trace ghi đúng kết quả thực tế; không phát draft không an toàn. Đóng phiên mới lưu episode hiện tại (§4), không rebuild snapshot episodic cũ mỗi request.

## 3. Nhánh chốt đơn — không tạo trùng, không cam kết sai

```mermaid
flowchart TD
    CART["Giỏ đầy đủ: mọi món, biến thể, số lượng<br/>SĐT, địa chỉ, thanh toán"] --> CHECK["Kiểm tồn và tính lại giá toàn giỏ<br/>COD, KM, ngân sách, ngày giao"]
    CHECK --> READ["Đọc lại toàn giỏ + tổng + giao nhận"]
    READ --> YES{"Khách xác nhận<br/>đúng snapshot?"}
    YES -- "Sửa / chưa đồng ý" --> EDIT["Chỉnh giỏ hoặc hỏi phần thiếu"]
    EDIT --> CART
    YES -- Có --> PRE["Checkpoint giỏ và xác nhận<br/>kiểm lại giá/tồn, không thêm ledger"]
    PRE --> CREATE["order.create qua mock BTC"]
    CREATE --> R{"Kết quả"}
    R -- Thành công --> OK["Có mã đơn và ETA<br/>báo đúng các món đã tạo"]
    R -- "Hết hàng / giá đổi / lỗi rõ" --> FIX["Báo lý do, sửa lựa chọn<br/>giá đổi phải xác nhận lại"]
    FIX --> CART
    R -- "Timeout / mất phản hồi" --> UNKNOWN["Đánh dấu unknown<br/>không tạo lại"]
    UNKNOWN --> LOOK["Đọc messages/checkpoint và order.status<br/>chỉ dữ liệu seed + runtime mock còn giữ"]
    LOOK --> FOUND{"Có kết quả đủ xác nhận<br/>đúng đơn vừa tạo?"}
    FOUND -- Có --> OK
    FOUND -- "Không / chưa đủ bằng chứng" --> HAND["Orchestrator route Handoff node<br/>brief nêu lần gọi và phần chưa xác minh"]
```

- Chỉ dùng file BTC và logic `eval/mock_tools.py`; không thêm operation ledger hay idempotency backend. ID gọi tool do runtime sinh, giữ trong messages/checkpoint để truy vết, không phải idempotency key được mock bảo đảm. Sau timeout, đối chiếu mã đơn/kết quả đã nhận và `order.status`; danh sách trống hoặc đơn có SKU giống nhau không đủ xác nhận thao tác. Chưa kết luận thì bàn giao, không tự tạo lại. Checkpoint agent tồn tại qua restart nhưng runtime mock có thể mất; không hứa chống trùng/khôi phục đơn exactly-once.
- Giữ tên/tham số tool BTC. Đơn nhiều máy lấy giá bằng `pricing.quote_order(lines=[{sku, qty}, ...])`, rồi tạo một đơn bằng `order.create(lines=[{sku, qty, price_vnd}, ...])`. Giữ riêng các máy cùng SKU nếu giá sau KM khác nhau; không lấy một giá đơn vị nhân toàn bộ số lượng. BTC phân bổ AIR-2ND-50/TRADE-IN-AP, agent không tự tính hay cộng dồn KM. Không thêm metadata thao tác vào API mock.
- COD >10 triệu không được tự cho qua bằng cách chia nhiều lệnh. Nếu khách chọn tách đơn, tính lại điều kiện KM theo chính sách được duyệt và xác nhận lại; điểm mâu thuẫn FL11/KM-05 nêu trong tài liệu công nghệ không được LLM tự phân xử.
- Thành công là **đã tạo đơn**, không phải đã thanh toán/đã giao; COD >2 triệu thông báo cuộc gọi xác nhận trước giao theo kết quả nghiệp vụ.
- Lượt agent cuối do host khởi tạo chỉ hoàn tất hành động đã được khách xác nhận sau khi đọc lại tổng báo giá. Lượt này không tạo HumanMessage hay sự đồng ý giả. Lệnh tạo trùng đơn đã thành công/chưa rõ kết quả bị chặn, kể cả lượt lỗi đã rollback messages nhưng còn execution receipt; lỗi nghiệp vụ xác nhận chưa tạo đơn có thể xử lý theo lựa chọn thật tiếp theo của khách.

## 4. Handoff tool và workflow tiếp quản mục tiêu ngoài graph

Graph hiện chỉ có đường commerce executor gọi `handoff.transfer`. Quy trình lưu brief/case,
sale accept và giao tiếp customer–sale dưới đây là **mục tiêu ứng dụng, chưa triển khai**;
không thêm node bàn giao trở lại graph.

```mermaid
sequenceDiagram
    participant K as Khách
    participant O as Orchestrator
    participant E as Commerce executor
    participant T as MCP plugin
    participant H as Conversation service mục tiêu
    participant N as Nhân viên
    K->>O: Yêu cầu gặp nhân viên
    O->>E: handoff_transfer với brief
    E->>T: handoff.transfer
    T-->>E: ticket_id, queued
    E-->>O: ToolMessage và trace đã mask
    O-->>K: Đã gửi yêu cầu, đang chờ tiếp nhận
    Note over E,H: Tích hợp lưu case/brief tại service ứng dụng là bước chưa triển khai
    N->>H: Nhận case qua API
    H->>H: Gán owner/version, lưu sự kiện
    H-->>N: Brief và lịch sử được phép
    Note over O,H: Host thu hồi quyền AI khi nhân viên nhận
    K->>H: Tin nhắn tiếp theo
    H-->>N: Chuyển tới nhân viên, không gọi AI
```

- **Bắt buộc chuyển:** y tế/thuốc/an toàn cho trẻ; khách yêu cầu; khiếu nại nghiêm trọng hoặc xin ngoại lệ; không xác minh được đơn; lỗi hệ thống lặp. Khách bực sau một lần xử lý không thành → nên chuyển. Thiếu size/địa chỉ thì hỏi; câu hỏi ngoài tài liệu không rủi ro thì ghi gap, không mặc định chuyển.
- **Service ứng dụng mục tiêu:** lưu brief/ticket/case ngoài graph; queued không tự đổi owner, nhân viên nhận mới gọi host owner transition. Không đọc biến global của MCP. Hiện chỉ có tool BTC và owner gate, chưa có hàng chờ/accept/chat sale. Brief theo [schema BTC](../dataset/btc/schemas/handoff_brief.schema.json); không điền thông tin chưa biết để làm đẹp điểm.
- **Chờ khách:** kết thúc lượt, giữ state; message tiếp theo tiếp nối cùng phiên. Timeout chat 30 phút là cấu hình đóng phiên đề xuất, không coi im lặng là từ chối.
- **Khép phiên:** vào `S6` để chốt lời cuối và outcome; khi harness xác nhận đóng phiên (hoàn tất trao đổi, khách kết thúc hoặc timeout), LLM tóm tắt hội thoại hai phía, tool results và việc còn lại. Code kiểm nguồn/PII rồi gọi mcp-memory lưu Episodic theo phiên. S6 đang chuẩn bị khép phiên chưa đồng nghĩa đã đóng; ticket queued/nhân viên nhận cũng chưa phải đóng phiên. Lịch sử mua vẫn được giữ để hỗ trợ hậu mãi.

Workflow quy định vòng đời và ranh giới cập nhật; schema lưu trữ, transaction và API Profile/Episodic chi tiết vẫn chưa chốt tại [architecture](architecture-v1.md). Việc tóm tắt khi đóng phiên là tác vụ lifecycle riêng, không phải planner LLM thứ hai trong tool loop.

## 5. Chính sách ghi nhớ mục tiêu — chưa có memory write tools

| Thông tin | Xử lý |
|---|---|
| Fact bền vững mới, có ích, đúng người | Orchestrator chọn tool ghi Profile; code kiểm quyền/schema/nguồn, backend xác nhận lưu rồi Observe cập nhật profile/version trong state ngay. |
| Khách xác nhận sửa fact Profile | Ghi cập nhật có kiểm version khi có nhiều writer; conflict phải đối chiếu. Nhu cầu mua tức thời chỉ cập nhật working state; đổi giỏ/quote thì vô hiệu xác nhận không khớp. |
| Mâu thuẫn chưa rõ / có dấu hiệu đổi người | Gỡ quyền/context cũ khi cần; pending hoặc route Identity node với dữ kiện mới. Không chọn đại giá trị hay ghi nhầm hồ sơ. |
| “Lần này giao về cơ quan” | Working state/đơn hiện tại và Episodic; không tự đổi địa chỉ mặc định trong Profile. |
| CCCD/STK, nội dung y tế, xúc phạm, phỏng đoán | Không đưa vào profile/episode hoặc vector index; lọc cả log/checkpoint. |
| Câu hỏi không trả lời được | Knowledge gap đã lọc PII → quy trình duyệt ngoài cuộc tư vấn; không tự học thành chính sách mới. |
| Diễn biến, báo giá đã nói, tạo đơn, lịch hẹn, kết quả phiên | Khi đóng phiên, LLM tóm tắt từ messages hai phía và tool results; code kiểm và lưu Episodic. Summary giữ kết quả và việc còn chờ, phân biệt lời đã nói với nghiệp vụ có tool xác nhận. |
| Ghi profile thất bại | Giữ patch pending/failed và thông tin phiên có nguồn; không báo đã lưu, không để dữ liệu profile cũ ghi đè thông tin khách vừa cung cấp. |
| Episodic từ các phiên trước | Giữ snapshot theo session/customer/access scope; chỉ đọc bổ sung khi cần. Không refresh vì request mới hoặc vì vừa ghi profile. |
| Relevant policy | Retrieval refresh mỗi request theo message; tool RAG bổ sung trong loop nếu context chưa đủ. Không trộn với vòng đời profile/episodic. |

Trace mỗi lượt theo [schema BTC](../dataset/btc/schemas/trace_log.schema.json): lời thực đã phát, questions/claims, tool calls/results, facts dùng có ý nghĩa, memory writes và latency. Extractor hậu kiểm đối chiếu lời thực tế; không dùng trường kỳ vọng của scenario hoặc chỉ tin nhãn model tự gán để tính điểm.
