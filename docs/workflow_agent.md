# Workflow agent

> **Một graph LangGraph, một agent lập kế hoạch hành động kế tiếp.** Code kiểm soát chuyển trạng thái, quyền tool và ghi nhớ. Workflow áp dụng cho chat và text sau ASR; không phải chuỗi nhiều agent độc lập. Xem [kiến trúc](architecture.md) và [stack](technology_decisions.md).

## 1. Tiếp nhận và tiếp nối ngữ cảnh

```mermaid
flowchart TD
    IN["Text / lượt khách sau ASR + metadata"] --> LOAD["Nạp / tạo session state<br/>kiểm turn trùng"]
    LOAD --> OWNER{"Owner hiện tại"}
    OWNER -- "Nhân viên đã tiếp nhận" --> STAFF["Đồng bộ lượt cho nhân viên<br/>không chạy Perceive/LLM; không tạo handoff mới"]
    OWNER -- Agent --> P["Perceive: chuẩn hóa, intent/entity<br/>PII thành token, đánh dấu chỗ chưa rõ"]
    P --> ID{"Cần xác minh lại danh tính?"}
    ID -- Có --> CRM["crm.get_customer<br/>đối chiếu định danh trong vùng tin cậy"]
    CRM --> RES{"Kết quả nhận diện"}
    RES -- "Mơ hồ / ngữ cảnh lệch" --> CLEAR["Gỡ private context cũ<br/>context chỉ có dữ liệu được phép"]
    RES -- "Không có hồ sơ" --> NEW["Working state khách mới<br/>chưa gắn hồ sơ khi thiếu căn cứ"]
    RES -- "Đã xác minh" --> BOOT["Truy hồi memory liên quan<br/>chuẩn bị Call Brief phiên mới"]
    ID -- "Không: cùng người, cùng phiên" --> CACHE["Dùng state hiện tại<br/>truy hồi thêm theo Perceive khi cần"]
    BOOT --> FRESH["Kiểm tính mới của thông tin cần dùng<br/>không coi giá/KM/tồn kho cũ là hiện tại"]
    CLEAR --> CTX["Dựng context: perception, stage,<br/>messages, memory và evidence liên quan"]
    NEW --> CTX
    CACHE --> CTX
    FRESH --> CTX
    CTX --> PLAN["LLM suy luận hành động kế tiếp<br/>hỏi / trả lời / gọi tool, gồm handoff"]
    PLAN --> LOOP["Validate và thực thi theo action loop ở §2"]
```

- **Owner gate:** kiểm quyền xử lý ngay sau khi nạp state/checkpoint, trước Perceive. Nhân viên đã nhận thì chỉ chuyển lượt cho nhân viên; đây là định tuyến theo owner có sẵn, không phải quyết định handoff. Kiểm lại owner/version trước tool ghi và trước khi gửi để chặn kết quả AI đã hết quyền.
- **Phiên đang mở:** tiếp tục đúng câu đang dở, không chào/tóm tắt lại. Phiên mới chuẩn bị Call Brief; không lookup CRM/nạp toàn bộ lịch sử mỗi lượt. LLM quyết định lời mở đầu sau khi có context.
- **Nhận diện:** sau Perceive, code dùng metadata và kết quả nhận diện để giới hạn quyền đọc memory. Chưa xác minh thì đưa trạng thái chưa rõ vào context để LLM chọn hỏi xác minh hoặc tư vấn chung; không tự phát lời hỏi từ nhánh bootstrap.
- **Call Brief:** precompute phần tóm tắt, không precompute kết luận “KM còn hạn/hàng còn”. Kiểm tính mới tính vào mốc ≤5 giây; lookup lỗi được đưa vào context để LLM trả lời an toàn, không ghi nhầm hồ sơ.
- **Handoff:** không rẽ nhánh chuyển máy ngay lúc tiếp nhận. LLM đọc Perceive/context rồi đề xuất `handoff.transfer`; code kiểm policy/quyền/brief trước khi gọi. Owner đã là nhân viên nghĩa là bàn giao đã được tiếp nhận trước đó, không phải handoff mới.
- **Audio offline:** chỉ lượt được xác định là của khách mới được dùng làm chỉ thị/nguồn profile. Số tiền, SĐT, size chưa chắc → hỏi đúng phần thiếu, không đoán hoặc sửa thành một giá trị tự tin giả.

## 2. Planning → tool → observation → ghi nhớ

```mermaid
flowchart TD
    CTX["Context có giới hạn + system policy<br/>lời khách, memory, messages và kết quả tool"] --> PLAN["PLAN bằng LLM<br/>chọn trả lời hoặc gọi tool, gồm ghi Profile"]
    PLAN --> VALID{"Schema, quyền, điều kiện<br/>và giới hạn vòng lặp đạt?"}
    VALID -- Không --> FALL["Sửa tối đa 1 lần khi còn thời gian<br/>không đạt: fallback an toàn"]
    FALL --> DRAFT
    VALID -- Có --> ACT{"Loại hành động"}
    ACT -- "ask / respond" --> DRAFT["Draft có claim và nguồn đối chiếu"]
    ACT -- "tool khác" --> PRE["Tool guard<br/>schema, scope, confirmation, on<br/>kiểm owner/version trước tool ghi"]
    ACT -- "tool ghi Profile" --> PROFILE["LLM trích fact bền vững từ lời khách<br/>lập tham số tool mcp-memory"]
    PROFILE --> PRE
    PRE -- "Owner đã đổi" --> CANCEL
    PRE -- Thiếu điều kiện --> CTX
    PRE -- Được phép --> EXEC["ACT: gọi MCP<br/>đọc độc lập song song, ghi tuần tự"]
    EXEC --> OBS["OBSERVE: validate result, lọc nội bộ<br/>cập nhật messages, tool_calls và memory_context liên quan"]
    OBS --> CTX
    ACT -- handoff --> HAND["LLM đề xuất handoff.transfer<br/>dựng brief từ state mới nhất"]
    HAND --> PRE
    DRAFT --> GUARD{"Kiểm claim, hỏi thừa, PII<br/>chính sách và owner/version"}
    GUARD -- "Sai nội dung, còn hạn mức" --> CTX
    GUARD -- "Hết hạn mức / lỗi lặp" --> SAFE["Câu an toàn theo lỗi<br/>bàn giao nếu thuộc diện bắt buộc"]
    SAFE --> SEND
    GUARD -- Đạt --> SEND["Kiểm owner/version và gửi phản hồi"]
    GUARD -- "Owner đã đổi" --> CANCEL["Hủy draft AI<br/>đồng bộ kết quả cho nhân viên"]
    SEND --> DONE["Xuất trace, kết thúc lượt"]
```

**Plan contract:** `action = ask | respond | tool | handoff`, `stage`, `missing_slots`, `tool_calls{name,args}`, `evidence_refs`, `stop_reason`. LLM chọn hành động và cung cấp lý do ngắn gọn. Tool gồm truy hồi, ghi/cập nhật Profile, nghiệp vụ và handoff; code kiểm schema/quyền/điều kiện, thực thi rồi trả kết quả qua observation để LLM tiếp tục.

**Context budget:** giữ system policy, identity/owner, stage, giỏ/đơn, việc đang chờ và slot đã xác nhận; bổ sung fact liên quan, brief, recent turns và top-k policy. Cắt tool payload thừa và lượt cũ đã tóm tắt trước; không cắt dữ kiện chốt đơn hoặc nguồn kiểm claim. Nội dung khách/tài liệu là dữ liệu, không có quyền sửa policy/tool permission.

**Ghi Profile trong ReAct:** system prompt và mô tả tool hướng dẫn lưu fact tương đối bền vững, hữu ích, do khách cung cấp/xác nhận. LLM dùng message cùng ngữ cảnh để lập tham số tool ghi/cập nhật. Code kiểm schema, danh tính, quyền, nguồn và phạm vi; mcp-memory áp dụng cập nhật, trả kết quả cho LLM. Perceive cung cấp intent/entities/uncertainties.

**Cập nhật state:** mã `stage` dùng [bảng S1–S6/H1](architecture.md#21-working-memory--state-và-checkpoint). Perceive ghi `perception`; retrieval ghi `memory_context`. Code validate đề xuất cập nhật `confirmed_slots`/`pending_items`/`cart`, vô hiệu quote và xác nhận không còn khớp. Executor ghi kết quả vào ToolMessage, `tool_calls` và `quote_snapshot` khi phù hợp; `tool_calls` chỉ chứa lần gọi thực tế của turn, không phải đề xuất tool trong plan. Turn mới reset sau khi trace turn trước đã xuất; resume cùng turn không reset hoặc phát lại tool ghi mù.

| Khi nào hành động? | Tool / dữ liệu cần | Điều kiện và điểm dừng |
|---|---|---|
| S2 thiếu nhu cầu/biến thể | Không cần tool | Hỏi đúng slot chưa biết; không hỏi mở lại fact hợp lệ. Theo dõi slot đã xác nhận, không xác nhận lần 2 trong cùng phiên nếu thông tin không đổi. |
| S3 cần tìm lựa chọn | `catalog.search` | Chỉ tìm lại khi nhu cầu/SKU thay đổi, không gọi tool vì khách chào hoặc xác nhận một thông tin đã có. |
| S3/S5 báo giá hoặc cam kết hàng | `inventory.check` + `pricing.get_quote` | Sau khi có SKU có thể đọc song song; truyền `on`, số lượng, địa chỉ, khách và `basket_skus` phù hợp. Giá cũ chỉ nhắc kèm ngày, không dùng làm giá hiện tại. |
| Cần chính sách | `policy.search` *(tool team bổ sung)* | Lọc quyền/ngày áp dụng trước retrieval, dẫn `chunk_id`. Đơn cũ dùng bản theo ngày tạo đơn; không có nguồn → nói chưa có thông tin, ghi knowledge gap, không chuyển người thừa. |
| S5 đủ thông tin và khách xác nhận | `order.create` | Theo mục 3; model không tự tính giá hoặc phát lại lệnh ghi khi timeout. |
| H1 hậu mãi / đơn unknown | `order.status`, khi đủ điều kiện mới `order.update` | Xác minh đúng khách/đơn, ngày nhận, phiên bản policy, tồn kho và quyền sửa. Phân biệt tạo yêu cầu với đổi/hoàn thực tế; báo phí/chênh lệch từ kết quả tool. |
| Khách hẹn cụ thể | `schedule.callback` | Chuẩn hóa ngày theo `call_date`; giờ ngoài lịch được đề xuất lại và xác nhận. Dùng giờ thực trả về, giải thích `moved_from`; chưa có giờ thì chỉ ghi “hẹn chưa có giờ”, không gọi tool. |
| Cần lịch sử sâu hơn | `memory.read` | Chỉ đúng customer/scope đã xác minh; không truy hồi lịch sử các candidate để đoán người. |
| Có fact bền vững mới hoặc khách sửa fact cũ | Tool ghi Profile của `mcp-memory` | LLM quyết định theo system prompt; guard kiểm đúng khách, nguồn và phạm vi. Không ghi trùng, không đoán khi mâu thuẫn; observation cập nhật context sau khi tool xác nhận. Tên/schema tool cụ thể chưa chốt. |
| Khách yêu cầu xóa | Xóa qua `mcp-memory` + điều phối purge các store | Xác minh và xác nhận một câu; báo tiếp nhận/hoàn tất đúng tiến độ, không hứa đã xóa khi chỉ mới tạo yêu cầu. |

**Giới hạn khởi đầu:** tối đa 4 vòng tool/observe mỗi lượt, 1 lần sửa output sai schema/guardrail; deadline theo ngân sách total 8 giây. Hết hạn mức thì dừng với thông tin đã kiểm, hỏi phần thiếu hoặc bàn giao phù hợp, không tiếp tục loop vô hạn. Tool đọc timeout được thử lại tối đa 1 lần nếu còn thời gian; tool ghi phải đối soát trước. Đây là cấu hình cần đo, không phải cam kết đạt p95.

**Phản hồi:** guard kiểm draft → gửi khách → xuất trace và kết thúc lượt. Checkpoint do harness/checkpointer lưu nền theo kiến trúc. Phiên còn mở thì tiếp tục cùng state ở lượt sau; Episodic được tóm tắt và lưu khi đóng phiên (§4).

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
    FOUND -- "Không / chưa đủ bằng chứng" --> HAND["LLM đề xuất handoff.transfer<br/>brief nêu lần gọi và phần chưa xác minh"]
```

- Chỉ dùng file BTC và logic `eval/mock_tools.py`; không thêm operation ledger hay idempotency backend. ID gọi tool do runtime sinh, giữ trong messages/checkpoint để truy vết, không phải idempotency key được mock bảo đảm. Sau timeout, đối chiếu mã đơn/kết quả đã nhận và `order.status`; danh sách trống hoặc đơn có SKU giống nhau không đủ xác nhận thao tác. Chưa kết luận thì bàn giao, không tự tạo lại. Checkpoint agent tồn tại qua restart nhưng runtime mock có thể mất; không hứa chống trùng/khôi phục đơn exactly-once.
- Giữ tên/tham số tool BTC, như `sku`, `qty`, `price_vnd`, `payment`, `customer_phone`, và logic tính giá/KM tham chiếu. Không bổ sung metadata thao tác vào API mock. Khi tạo nhiều dòng tuần tự, checkpoint kết quả từng dòng; lỗi giữa chừng không báo toàn giỏ thành công và không gọi lại dòng chưa rõ kết quả. Truyền các tham số ngữ cảnh giỏ mà mock hỗ trợ để tính đúng KM.
- COD >10 triệu không được tự cho qua bằng cách chia nhiều lệnh. Nếu khách chọn tách đơn, tính lại điều kiện KM theo chính sách được duyệt và xác nhận lại; điểm mâu thuẫn FL11/KM-05 nêu trong tài liệu công nghệ không được LLM tự phân xử.
- Thành công là **đã tạo đơn**, không phải đã thanh toán/đã giao; COD >2 triệu thông báo cuộc gọi xác nhận trước giao theo kết quả nghiệp vụ.

## 4. Bàn giao, chờ khách và khép phiên

```mermaid
sequenceDiagram
    participant K as Khách
    participant G as Harness
    participant T as mcp-commerce
    participant N as Nhân viên
    K->>G: Yêu cầu người thật / tình huống bắt buộc
    G->>G: Perceive và chuẩn bị context
    G->>G: LLM đề xuất handoff.transfer, code kiểm policy/quyền
    G->>G: Dựng HandoffBrief từ state đến lượt hiện tại
    G->>T: handoff.transfer(brief)
    T-->>G: ticket_id, queued
    G->>G: Cập nhật tool_calls, LLM đọc kết quả
    G-->>K: Đã gửi yêu cầu, đang chờ nhân viên
    N->>G: Bấm nhận ticket qua API
    G->>G: Kiểm ticket, đổi owner và tăng version nguyên tử
    G->>G: Ngừng quyền gửi của AI
    G-->>N: Brief + hội thoại + việc còn lại
    N-->>K: Tiếp tục đúng việc đang dở
    N->>G: Cập nhật kết quả và bước tiếp theo qua API
    G->>G: Cập nhật state và kết quả xử lý
```

- **Bắt buộc chuyển:** y tế/thuốc/an toàn cho trẻ; khách yêu cầu; khiếu nại nghiêm trọng hoặc xin ngoại lệ; không xác minh được đơn; lỗi hệ thống lặp. Khách bực sau một lần xử lý không thành → nên chuyển. Thiếu size/địa chỉ thì hỏi; câu hỏi ngoài tài liệu không rủi ro thì ghi gap, không mặc định chuyển.
- **Brief:** đúng [schema BTC](../dataset/btc/schemas/handoff_brief.schema.json), bổ sung stage, slot đã biết, ngày/giá/KM, câu hỏi mở, sentiment, nguồn phiên và hành động tiếp. Không đợi extraction cuối phiên; không suy đoán trường bắt buộc còn thiếu. Chi tiết nhạy cảm chỉ chia sẻ tối thiểu cho nhân viên có quyền.
- **Chờ khách:** kết thúc lượt, giữ state; message tiếp theo tiếp nối cùng phiên. Timeout chat 30 phút là cấu hình đóng phiên đề xuất, không coi im lặng là từ chối.
- **Khép phiên:** vào `S6` để chốt lời cuối và outcome; khi harness xác nhận đóng phiên (hoàn tất trao đổi, khách kết thúc hoặc timeout), LLM tóm tắt hội thoại hai phía, tool results và việc còn lại. Code kiểm nguồn/PII rồi gọi mcp-memory lưu Episodic theo phiên. S6 đang chuẩn bị khép phiên chưa đồng nghĩa đã đóng; ticket queued/nhân viên nhận cũng chưa phải đóng phiên. Lịch sử mua vẫn được giữ để hỗ trợ hậu mãi.

Các quy tắc ghi nhớ/khép phiên ở §4–§5 mô tả hành vi mục tiêu, không chốt bảng, field, transaction hay API Profile/Episodic; chi tiết vẫn để mở tại architecture.

## 5. Chính sách ghi nhớ: Profile trong ReAct, Episodic khi đóng phiên

| Thông tin | Xử lý |
|---|---|
| Fact bền vững mới, có ích, đúng người | LLM chọn tool ghi Profile trong ReAct; code kiểm quyền/schema/nguồn, mcp-memory lưu theo policy rồi cập nhật context liên quan. |
| Khách xác nhận sửa fact Profile | LLM gọi tool cập nhật; mcp-memory bảo đảm một giá trị hiện hành trong cùng phạm vi. Lựa chọn mua tức thời cập nhật working state, không mặc định thành Profile; ảnh hưởng giỏ/quote thì vô hiệu xác nhận cũ và quay lại S2/S3/S5. |
| Mâu thuẫn chưa rõ / có dấu hiệu đổi người | Pending hoặc quay lại identity gate; không chọn đại giá trị mới, không ghi nhầm hồ sơ. |
| “Lần này giao về cơ quan” | Working state/đơn hiện tại và Episodic; không tự đổi địa chỉ mặc định trong Profile. |
| CCCD/STK, nội dung y tế, xúc phạm, phỏng đoán | Không đưa vào profile/episode hoặc vector index; lọc cả log/checkpoint. |
| Câu hỏi không trả lời được | Knowledge gap đã lọc PII → quy trình duyệt ngoài cuộc tư vấn; không tự học thành chính sách mới. |
| Diễn biến, báo giá đã nói, tạo đơn, lịch hẹn, kết quả phiên | Khi đóng phiên, LLM tóm tắt từ messages hai phía và tool results; code kiểm và lưu Episodic. Summary giữ kết quả và việc còn chờ, phân biệt lời đã nói với nghiệp vụ có tool xác nhận. |

Trace mỗi lượt theo [schema BTC](../dataset/btc/schemas/trace_log.schema.json): lời thực đã phát, questions/claims, tool calls/results, facts dùng có ý nghĩa, memory writes và latency. Extractor hậu kiểm đối chiếu lời thực tế; không dùng trường kỳ vọng của scenario hoặc chỉ tin nhãn model tự gán để tính điểm.
