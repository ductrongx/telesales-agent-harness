# Kiến trúc E-commerce Call Center Agent

**SUDO CODE 2026 · Vòng 1**

Khi khách quay lại, hệ thống cần biết đang nói chuyện với ai, lần trước đã trao đổi gì và thông tin nào còn hiệu lực. Kiến trúc đặt ba quyết định đó trong harness. Model hiểu lời khách và soạn câu trả lời, còn danh tính, bộ nhớ, báo giá và thao tác tạo đơn đi qua các bước kiểm tra trong code.

[Mô tả dữ liệu](DATASET.md) · [Báo cáo đánh giá](EVALUATION_REPORT.md) · [Cài đặt và chạy](../README.md)

**Mục lục**

[Luồng hệ thống](#1-luồng-hệ-thống) · [Harness](#2-vòng-lặp-harness) · [Bộ nhớ và Call Brief](#3-bộ-nhớ-và-call-brief) · [MCP](#4-mcp-và-công-cụ-nghiệp-vụ) · [Guardrails](#5-guardrails-và-bàn-giao) · [Tiếng Việt và audio](#6-xử-lý-tiếng-việt-và-audio) · [Quyết định thiết kế](#7-quyết-định-thiết-kế-và-giới-hạn) · [Điểm vào đánh giá](#8-điểm-vào-đánh-giá)

## 1. Luồng hệ thống

FastAPI phục vụ cả API và giao diện trong `fontend/` trên cùng cổng. Trang `/chat` cho khách gửi tin theo kênh hoặc mở hotline. Trang `/workspace` cho nhân viên xem hội thoại, Call Brief, hồ sơ và hàng chờ bàn giao. Lớp `ChatService` quản lý hội thoại và gọi `AgentRuntime`.

### Sơ đồ thành phần và luồng dữ liệu

```mermaid
flowchart TB
    subgraph IN["Kênh vào"]
        C["Khách<br/>/chat · Fanpage · Zalo OA"]:::entry
        H["Hotline<br/>âm thanh hai chiều"]:::entry
        W["Nhân viên<br/>/workspace"]:::entry
    end

    subgraph APP["Ứng dụng FastAPI · một tiến trình"]
        API["HTTP / SSE<br/>API và giao diện web"]:::service
        V["VoiceService<br/>Whisper Turbo · ZeroTTS"]:::service
        CH["ChatService<br/>hội thoại · bàn giao"]:::service
        AU["AudioService<br/>Zipformer · tách vai · entity"]:::service
        AR["AgentRuntime<br/>nhận diện · Call Brief · LangGraph"]:::core
    end

    subgraph DATA["Lưu trữ"]
        CD[("SQLite hội thoại<br/>tin nhắn · hàng chờ")]:::storage
        MD[("SQLite bộ nhớ khách<br/>Profile · Episodic · Journey · báo giá")]:::storage
    end

    subgraph DEP["Tích hợp model và nghiệp vụ"]
        LM["LiteLLM<br/>model suy luận và trích xuất"]:::external
        CO["Commerce MCP<br/>CRM · catalog · giá · đơn"]:::external
        RA["RAG MCP<br/>truy hồi chính sách"]:::external
        MM["Memory MCP<br/>tiến trình riêng · trusted"]:::external
    end

    subgraph EVAL["Chấm độc lập"]
        RUN["run_eval.py<br/>Full / Baseline"]:::evaluation
        EV["Trace JSONL → reference_eval.py"]:::evaluation
    end

    C -->|tin nhắn| API
    W <-->|hội thoại và hàng chờ| API
    H <-->|WebRTC| V
    V <-->|transcript và lời đáp| CH
    API -->|chat| CH
    API -->|POST /agent/message| AR
    API -->|file ghi âm| AU
    AU -.->|transcript, vai, entity| API
    AU -.->|trích entity nếu bật LLM| LM
    CH <-->|lượt xử lý và kết quả| AR
    CH <-->|lưu hội thoại| CD
    AR <-->|recall và ghi nhớ trong process| MD
    AR <-->|prompt và lời đáp| LM
    AR <-->|tool và kết quả| CO
    AR <-->|truy vấn và bằng chứng| RA
    MM -.->|store theo MEMORY_DB_PATH| MD
    RUN -.->|kịch bản qua cùng runtime| AR
    RUN -->|xuất trace| EV

    classDef entry fill:#E0F2FE,stroke:#0369A1,color:#0C4A6E
    classDef service fill:#EFF6FF,stroke:#2563EB,color:#1E3A8A
    classDef core fill:#1E3A8A,stroke:#1E3A8A,color:#FFFFFF,stroke-width:2px
    classDef storage fill:#ECFDF5,stroke:#047857,color:#064E3B
    classDef external fill:#F5F3FF,stroke:#7C3AED,color:#4C1D95
    classDef evaluation fill:#FFF7ED,stroke:#C2410C,color:#7C2D12
```

**Cách đọc sơ đồ.** Chat và hotline gặp nhau ở `ChatService`. Upload file trả transcript, vai và entity qua API. Runner gọi cùng runtime để chấm trên lời khách viết sẵn. Memory MCP mở kho SQLite theo cấu hình của tiến trình đó. Runtime dùng store của mình trực tiếp trong FastAPI, nên không có cạnh từ runtime sang Memory MCP. Xem [phân quyền MCP](#4-mcp-và-công-cụ-nghiệp-vụ).

| Điểm vào | Luồng xử lý |
|---|---|
| Khởi động Web/API | [main.py](../src/ecommerce_callcenter_agent/main.py) nạp factory [api/app.py](../src/ecommerce_callcenter_agent/api/app.py). [api/services.py](../src/ecommerce_callcenter_agent/api/services.py) mở model client, MCP và các store theo cấu hình. |
| Chat và transcript | [api/chat.py](../src/ecommerce_callcenter_agent/api/chat.py) quản lý hội thoại qua `ChatService`. `POST /agent/message` có thể gọi runtime trực tiếp qua [api/message.py](../src/ecommerce_callcenter_agent/api/message.py). |
| Tải file ghi âm | [api/audio.py](../src/ecommerce_callcenter_agent/api/audio.py) gọi pipeline nhận dạng, tách vai và trích xuất dữ kiện. Transcript có thể được dùng làm đầu vào cho lượt thoại. |
| Hotline WebRTC | [voice/service.py](../src/ecommerce_callcenter_agent/voice/service.py) đưa lời khách đã nhận dạng vào luồng hội thoại và phát âm thanh trả lời. |
| Kịch bản chấm | [run_eval.py](../run_eval.py) chạy runtime với lời khách viết sẵn và xuất trace JSONL. |

`API_CHAT_DB` bật lưu hội thoại và bàn giao. `API_MEMORY_DB` bật bộ nhớ khách xuyên phiên. Hai store SQLite phục vụ hai mục đích riêng. [Biến môi trường và cách chạy](SETUP.md).

## 2. Vòng lặp harness

[AgentRuntime](../src/ecommerce_callcenter_agent/agent/runtime.py) nhận lượt, chuẩn bị ngữ cảnh và gọi đồ thị [LangGraph](../src/ecommerce_callcenter_agent/agent/harness.py). Một lượt có thể quay lại model sau khi nhận kết quả tool. Host cũng có thể tự lập lời gọi khi điều kiện nghiệp vụ đã đủ, ví dụ tạo đơn sau một yêu cầu mua rõ ràng và checkout hợp lệ.

### 2.1. Tám bước theo đề bài

| Bước | Trách nhiệm | Code chính |
|---|---|---|
| 1. **Perceive** | Chuẩn hóa đầu vào theo kênh, lấy intent và entity có thể dùng cho lượt hiện tại. | `perception/`, `agent/runtime.py` |
| 2. **Resolve identity** | Tra CRM bằng số điện thoại hoặc định danh kênh và xác định phạm vi dữ liệu của khách. | `agent/nodes/identity.py`, `identity/` |
| 3. **Retrieve** | Nạp bộ nhớ theo danh tính đã xác minh, truy hồi chính sách khi cần và dựng Call Brief. | `agent/nodes/retrieval.py`, `agent/nodes/brief.py` |
| 4. **Plan** | Cập nhật trạng thái cuộc bán hàng, chọn bước bắt buộc, đề xuất tool hoặc soạn lời đáp. | `agent/nodes/stage.py`, `orchestrator.py`, `agent.py` |
| 5. **Guardrail** | Kiểm quyền sở hữu phiên, thời gian, phạm vi tool, tham số và nội dung có thể gửi ra. | `guardrails/`, `agent/verifier.py` |
| 6. **Act** | Kiểm và thực thi lời gọi nghiệp vụ, gắn ngày cuộc gọi và dữ kiện đáng tin cậy khi cần. | `agent/nodes/dispatch.py`, `tool.py` |
| 7. **Observe** | Đọc kết quả, cập nhật báo giá vào trạng thái phiên và quay về bộ điều phối. | `agent/nodes/working.py`, `observe.py` |
| 8. **Persist** | Sau khi có kết quả lượt, xét dữ kiện đủ điều kiện ghi vào bộ nhớ khách cùng nguồn và phạm vi. | `agent/memory.py`, `memory/` |

Guardrail là các điểm kiểm tra quanh runtime và node. Persist chạy trong runtime sau phần trả lời. Hai bước này bao quanh đồ thị dưới đây.

### 2.2. Đồ thị điều phối

```mermaid
flowchart TB
    REQ(["Lượt khách"]):::boundary
    PRE["AgentRuntime<br/>kiểm đầu vào · chờ ghi nhớ trước · xử lý text"]:::boundary

    subgraph GRAPH["LangGraph · các node thực thi"]
        S(["START"]):::terminal
        W["working<br/>cập nhật trường và giỏ"]:::step
        ST["stage<br/>xác định giai đoạn hội thoại"]:::step
        O{"orchestrator<br/>chọn bước kế tiếp"}:::decision
        A["agent<br/>model chọn tool hoặc soạn lời đáp"]:::model

        subgraph CTX["Chuẩn bị ngữ cảnh"]
            I["identity<br/>xác định khách qua CRM"]:::context
            R["retrieval<br/>đọc bộ nhớ và chính sách"]:::context
            B["brief<br/>dựng Call Brief"]:::context
            CR["capability_result<br/>kết thúc bước chuẩn bị"]:::context
        end

        subgraph ACTION["Vòng thực thi công cụ"]
            D["dispatch<br/>phân loại lời gọi"]:::tool
            T["tool<br/>kiểm tham số và thực thi"]:::tool
            Q["quote<br/>cập nhật bằng chứng báo giá"]:::tool
            OB["observe<br/>đọc kết quả và đóng vòng"]:::tool
        end

        P["respond<br/>hoàn tất lời đáp"]:::step
        E(["END"]):::terminal
    end

    POST["AgentRuntime<br/>kiểm quyền phát lời đáp · render theo vault"]:::boundary
    OUT(["Lời đáp hoặc bàn giao"]):::terminal
    MEM["Persist<br/>xét và ghi dữ kiện đủ điều kiện"]:::context

    REQ --> PRE --> S
    S --> W --> ST --> O
    O -->|cần nhận diện| I
    O -->|cần ngữ cảnh| R
    O -->|cần model| A
    O -->|host chọn tool| D
    O -->|đủ để trả lời| P
    A -->|tool call| D
    A -->|lời đáp| P
    D -.->|lệnh điều khiển identity| I
    D -.->|lệnh điều khiển retrieval| R
    D -->|lời gọi nghiệp vụ| T
    D -.->|đã có kết quả| OB
    T --> Q --> OB
    I --> CR
    R --> B --> CR
    CR -.->|có kết quả cần ghi nhận| OB
    CR -->|tiếp tục điều phối| O
    OB -->|vòng tiếp theo| O
    P --> E --> POST --> OUT
    POST -.->|ghi sau lượt đủ điều kiện| MEM

    classDef terminal fill:#0F172A,stroke:#0F172A,color:#FFFFFF
    classDef boundary fill:#F1F5F9,stroke:#475569,color:#0F172A
    classDef step fill:#EFF6FF,stroke:#2563EB,color:#1E3A8A
    classDef decision fill:#1E3A8A,stroke:#1E3A8A,color:#FFFFFF,stroke-width:2px
    classDef model fill:#F5F3FF,stroke:#7C3AED,color:#4C1D95
    classDef context fill:#ECFDF5,stroke:#047857,color:#064E3B
    classDef tool fill:#FFF7ED,stroke:#C2410C,color:#7C2D12
```

**Cách đọc sơ đồ.** Xanh lá là nhánh nhận diện và nạp ngữ cảnh, tím là lượt gọi model, cam là vòng gọi tool. Nét đứt trong graph biểu thị các nhánh điều khiển qua `dispatch` hoặc `capability_result`. Hình vẽ đường đi của lời đáp hoàn chỉnh. Khi streaming, runtime kiểm từng câu trước khi phát. Các cạnh kết thúc sớm khi phiên mất quyền hoặc lượt dừng được lược khỏi hình.

`working` và `stage` chuẩn bị trạng thái cho lượt. `orchestrator` quyết định nhánh thực thi. Khi có lời gọi tool, `quote` đọc kết quả báo giá trước khi `observe` thu dọn kết quả của vòng đó. Code giới hạn ba vòng tool theo `MAX_TOOL_ROUNDS`. Ngân sách mềm mặc định là 9 giây theo `SUDO_TURN_BUDGET_S`; thời hạn request do `API_AGENT_TIMEOUT` cấu hình. Đây là giới hạn thực thi, còn độ trễ thực tế được trình bày trong báo cáo đo.

Prompt được ghép tại [agent/request.py](../src/ecommerce_callcenter_agent/agent/request.py) từ trạng thái phiên, brief, chính sách và skill phù hợp. Các phần có ngân sách riêng để ưu tiên dữ kiện điều khiển như `must_not_ask`, cảnh báo về dữ liệu cũ và điều kiện của chính sách.

### 2.3. Một lượt được xử lý và lưu trạng thái như thế nào

1. **Nhận lượt.** Request mang `session_id`, `turn_id`, kênh, ngày nghiệp vụ và lời khách hoặc transcript. Runtime chuẩn bị fingerprint của request rồi dùng khóa theo phiên để tránh hai lượt cùng sửa một checkpoint.
2. **Kiểm tra lại lượt gửi trùng.** Nếu cùng `turn_id` và nội dung đã xử lý, runtime dùng kết quả đã lưu của lượt. Nếu nội dung xung đột với fingerprint, Input Guard từ chối. Quyền sở hữu phiên được kiểm trước khi trả lại kết quả, vì nhân viên có thể đã nhận cuộc trong lúc giao diện thử gửi lại.
3. **Chuẩn bị lời khách và trạng thái.** Runtime đưa thông tin nhạy cảm vào vault, chuẩn hóa nội dung theo kênh và chạy perception khi cần. `working` cập nhật dữ kiện của lượt. `stage` dùng những tín hiệu đã có để xác định phiên đang tư vấn, xác nhận, xử lý đơn hay bàn giao. Trạng thái giai đoạn có thể cập nhật lại sau khi tool trả kết quả.
4. **Điều phối đến khi có lời đáp.** Host quyết định khi nào cần nhận diện, lấy ngữ cảnh, gọi model hoặc thực thi tool đã đủ điều kiện. Tool trả bằng chứng vào cùng trạng thái lượt để model hoặc host dùng ở bước kế tiếp.
5. **Chốt kết quả và ghi nhớ.** Runtime giữ bản nội bộ đã lọc trong checkpoint và hiển thị lời đáp theo vault của phiên. Phần ghi bộ nhớ đủ điều kiện được xếp chạy nền. Khi định danh hoặc quyền sở hữu thay đổi, runtime kiểm lại phạm vi trước khi phát lời đáp.

| Trạng thái | Dùng để làm gì | Nơi giữ |
|---|---|---|
| `session_id`, `turn_id`, fingerprint | Gắn một request với phiên và phát hiện gửi trùng hoặc xung đột. | Runtime và checkpoint phiên. |
| Danh tính, vault và quyền sở hữu | Giới hạn dữ liệu cá nhân và xác định agent hay nhân viên được gửi phản hồi. | Runtime và trạng thái phiên. |
| Working slots, giỏ, báo giá, stage | Quyết định câu hỏi còn cần hỏi và tool nghiệp vụ tiếp theo. | `AgentState` trong LangGraph. |
| Kết quả tool và lời đáp đã kiểm | Làm căn cứ cho cam kết với khách, cập nhật giai đoạn và ghi nhớ. | Trạng thái lượt, sau đó chiếu sang trace hoặc dữ kiện được phép lưu. |

Đọc lần lượt [runtime.py](../src/ecommerce_callcenter_agent/agent/runtime.py), [state.py](../src/ecommerce_callcenter_agent/agent/state.py), [stage.py](../src/ecommerce_callcenter_agent/agent/stage.py) và [orchestrator.py](../src/ecommerce_callcenter_agent/agent/nodes/orchestrator.py) để lần theo luồng này.

## 3. Bộ nhớ và Call Brief

### 3.1. Ba tầng bộ nhớ khách

| Tầng | Giữ gì | Tuổi thọ và nơi lưu |
|---|---|---|
| **Working** | Trường khách vừa nêu, trường chờ xác nhận, giỏ đang chọn và báo giá đang được xem xét. | Trạng thái LangGraph theo phiên, với `InMemorySaver`. |
| **Episodic** | Diễn biến từng cuộc, việc đang chờ và kết quả. Journey liên kết các cuộc cùng nhu cầu. | SQLite, qua lớp `memory/`. |
| **Profile** | Dữ kiện có thể dùng lại, kèm phạm vi, nguồn, thời hạn và phiên bản. | SQLite. Khi chấp nhận giá trị thay thế, giá trị cũ được đánh dấu đã thay thế. |

Quote history lưu giá thực sự đã báo và ngày báo. Nó cho agent biết khách đã nghe gì ở phiên trước. Giá có hiệu lực để xác nhận hôm nay đến từ công cụ báo giá theo ngày nghiệp vụ. RAG lưu chính sách dùng chung, tách khỏi hồ sơ cá nhân.

### 3.2. Ghi nhớ có điều kiện

1. [agent/memory.py](../src/ecommerce_callcenter_agent/agent/memory.py) lấy ứng viên từ lời khách, trạng thái đã xác nhận, kết quả tool và lời trả lời có nguồn.
2. [memory/admission.py](../src/ecommerce_callcenter_agent/memory/admission.py) kiểm tra chủ thể của phiên, phạm vi dữ kiện, nguồn và điều kiện ghi. Profile dùng dữ kiện được chấp nhận qua chính sách admission.
3. [memory/engine.py](../src/ecommerce_callcenter_agent/memory/engine.py) đối chiếu với trạng thái đã lưu để hợp nhất, thay thế hoặc hoãn ghi. SQLite lưu thay đổi và biên nhận theo cơ chế của store.
4. Runtime có thể ghi ở nền sau khi trả lời. Đầu lượt tiếp theo, `flush_memory` đợi phần ghi đã xếp hàng của phiên để dữ kiện vừa được chấp nhận có thể dùng lại.

Ví dụ, khách đổi màu của một SKU đang cân nhắc. Working memory cập nhật đúng lựa chọn trong giỏ và bỏ xác nhận đã gắn với lựa chọn cũ. Giá và tồn kho cho biến thể mới được kiểm tra khi cần. Việc đổi màu của SKU này không sửa sở thích liên quan tới SKU khác.

### 3.3. Đọc lịch sử khi khách quay lại

CRM nối số điện thoại và định danh kênh với hồ sơ khách. Nếu một số khớp nhiều người, phiên ở trạng thái `ambiguous`. Hệ thống có thể tiếp tục tư vấn công khai và chỉ nạp phần cá nhân sau khi có bằng chứng để chọn hồ sơ. Với số dùng chung, lời tự giới thiệu được kiểm tra theo [quy tắc nhận diện](../src/ecommerce_callcenter_agent/identity/self_identification.py).

Node retrieval đọc lịch sử đúng khách và áp dụng thời hạn dữ kiện. Với SKU có báo giá đã lưu, code kiểm lại tồn kho. Nếu có mã ưu đãi và đủ ngữ cảnh khách, code kiểm thêm ưu đãi theo ngày cuộc gọi. Khi không xác minh được, hồ sơ vẫn giữ giá từng báo với trạng thái lịch sử. [Call Brief](../src/ecommerce_callcenter_agent/agent/brief.py) ghép sản phẩm đã trao đổi, giá từng báo, rào cản, dữ kiện nên tránh hỏi lại và cảnh báo thành bản tóm tắt có cấu trúc, không cần gọi thêm LLM.

| Dữ kiện trong brief | Cách dùng |
|---|---|
| SKU đã tư vấn và giá đã báo | Nối tiếp đúng sản phẩm, gọi báo giá hiện hành trước khi cam kết. |
| Diện tích, ngân sách hoặc biến thể còn hợp lệ | Dùng làm điều kiện tư vấn. `ask_guard.py` kiểm các câu hỏi mở về trường đã biết. |
| Rào cản và việc đang chờ | Mở đầu bằng một xác nhận có ích cho bước tiếp theo. |
| Cảnh báo hết hạn hoặc mâu thuẫn | Tra lại công cụ hoặc xin xác nhận đúng điểm còn mơ hồ. |

**Ví dụ từ bộ mẫu BTC.** Khách quay lại trong [SAMPLE-01](../dataset/btc/test_set/public_sample/SAMPLE-01.json) sau khi hỏi ý kiến người nhà. Brief cho agent biết sản phẩm đang cân nhắc và bối cảnh lần tư vấn. Agent có thể xác nhận tiếp nối mà không hỏi lại diện tích, ngân sách hay việc nhà có trẻ nhỏ. Nếu khách quyết mua, đường tạo đơn vẫn xác nhận lựa chọn và báo giá hiện hành. Đây là hai hành vi mà bộ chấm đo riêng qua **Repeat-Question Rate** và **Context Carryover Rate**. [Công thức và mẫu số](EVALUATION_REPORT.md#13-công-thức-và-cách-đọc-từng-metric).

Chi tiết về khóa, TTL, nguồn và xóa dữ liệu nằm trong [specs/memory-architecture.md](specs/memory-architecture.md).

### 3.4. Xác nhận, phạm vi và thời hạn

- **Xác nhận trong phiên.** `working.py` phân biệt giá trị khách mới nêu (`stated`), giá trị đang chờ câu xác nhận (`pending`) và giá trị khách đã chọn (`confirmed`). Việc khách nói “màu trắng có sẵn không?” và “lấy màu trắng” có thể cập nhật hai trạng thái khác nhau. Phân biệt này giúp host tránh biến một câu hỏi về sản phẩm thành quyết định mua.
- **Phạm vi dữ kiện.** Màu hoặc size gắn với sản phẩm đang xét. Một lần điều chỉnh lựa chọn trong giỏ không đủ để ghi thành sở thích lâu dài. Khi đưa dữ kiện vào Profile, admission kiểm loại khóa, nguồn được phép và mức xác nhận tối thiểu.
- **Thời hạn theo loại thông tin.** [memory/keys.py](../src/ecommerce_callcenter_agent/memory/keys.py) đặt 365 ngày cho đặc điểm, 182 ngày cho thông tin giao nhận và 91 ngày cho nhu cầu. Rào cản thuộc nhóm 30 ngày hoặc kết thúc khi đã được giải quyết. Báo giá có ngày và được giữ làm lịch sử. Tồn kho, ưu đãi và giá hiện hành được đọc từ công cụ nghiệp vụ.
- **Thay thế và xóa.** Write engine ghi trong transaction và có biên nhận để nhận biết đường ghi đã được xử lý. Khi chấp nhận giá trị mới thay thế giá trị cũ, hồ sơ đổi phiên bản. Xóa bộ nhớ theo khách cũng chặn recall qua đường kiểm của store.

## 4. MCP và công cụ nghiệp vụ

[configs/mcp.json](../configs/mcp.json) khai báo ba server MCP qua stdio. Host khởi tạo Commerce và RAG khi mở dịch vụ. Runtime đọc và ghi bộ nhớ trực tiếp qua SQLite trong cùng process, nơi đang giữ thông tin tin cậy về phiên. Memory MCP cung cấp cùng nghiệp vụ cho tiến trình ngoài và được giới hạn ở quyền `trusted`.

| Server | Tool | Mục đích |
|---|---|---|
| **Commerce** | `crm.get_customer` | Tra danh tính. Host gọi qua giao diện trusted. |
| **Commerce** | `catalog.search`, `inventory.check` | Tìm SKU, biến thể và kiểm tra tồn theo ngày. |
| **Commerce** | `pricing.get_quote`, `pricing.quote_order` | Lấy báo giá SKU hoặc cả giỏ, với điều kiện áp dụng khuyến mãi. |
| **Commerce** | `order.create`, `order.status`, `order.update` | Tạo, tra và cập nhật đơn qua bước kiểm quyền và trạng thái. |
| **Commerce** | `schedule.callback`, `handoff.transfer` | Hẹn gọi lại hoặc chuyển nhân viên kèm brief. |
| **RAG** | `policy.search` | Truy hồi bằng chứng từ chính sách và FAQ công khai. |
| **Memory** | `memory.read_profile`, `memory.read_brief`, `memory.write_fact`, `memory.open_episode`, `memory.append_event`, `memory.close_episode`, `memory.receipt`, `memory.erase` | Đọc và cập nhật bộ nhớ có phạm vi khách. Cả tám tool là trusted. |

Commerce bọc nghiệp vụ tham chiếu BTC. Profile mặc định `btc` dùng catalog chung. Profile `extended` bổ sung 60 SKU tổng hợp qua catalog provider, với cấu hình và phạm vi riêng. [Hợp đồng tool](specs/mcp-tools.md) · [Profile catalog](M2_SKU_CATALOG_REPORT.md).

Harness có truy hồi chính sách nhẹ theo lượt cho các tình huống cần ngữ cảnh. Khi cần tìm sâu, `policy.search` dùng Jina v3 Hybrid theo cấu hình mặc định. Luồng áp dụng ngày của cuộc gọi hoặc đơn hàng, lọc quyền truy cập và kiểm độ đủ bằng chứng. Ranking audit của bộ chấm có thể ghi ID nội bộ từ metadata đã làm sạch. Nội dung trả ra cho khách lấy từ các chunk công khai. [Thiết kế RAG](specs/policy-rag.md).

### 4.1. Từ đề xuất tool đến thao tác thật

| Bước | Điều kiện được kiểm |
|---|---|
| Lập lời gọi | Model có thể đề xuất lời gọi. Host cũng có thể tạo lời gọi để thực hiện yêu cầu rõ ràng đã đủ điều kiện, chẳng hạn xác nhận đặt đơn hoặc hẹn giờ cụ thể. |
| Chuẩn bị tham số | Node tool lấy định danh đáng tin cậy từ host và dùng ngày nghiệp vụ cho các phép tra theo ngày. Trường định danh trusted không lấy trực tiếp từ tham số do model đề xuất. |
| Kiểm tra trước khi ghi | Đơn mới cần bằng chứng khách muốn đặt, đúng SKU hoặc biến thể, số lượng và điều kiện đã xác nhận. Khi đổi giỏ, giá hoặc phương thức thanh toán, hệ thống có thể yêu cầu báo lại điều kiện và xác nhận lại trước khi gọi tạo đơn. |
| Thực thi trên MCP | Công cụ trả dữ liệu nghiệp vụ hoặc lỗi có cấu trúc. `quote` và `observe` đưa kết quả vào trạng thái trước khi orchestrator quyết định bước tiếp. |
| Phát ngôn kết quả | Mã đơn hoặc trạng thái từ tool là căn cứ để báo thành công. Nếu thiếu căn cứ, lời trả lời có thể giải thích phần cần kiểm tra hoặc đề nghị bước tiếp theo. |

Ví dụ, “Áo màu trắng có size L không?” đủ để tra sản phẩm hoặc tồn kho. “Em đặt size L màu trắng theo giá vừa báo nhé” mới có thể đi vào bước kiểm checkout. Đường kiểm dùng lựa chọn thực tế trong giỏ và lời khách đã nói để phân biệt hai tình huống. [Node tool](../src/ecommerce_callcenter_agent/agent/nodes/tool.py) · [Checkout](../src/ecommerce_callcenter_agent/agent/checkout.py).

## 5. Guardrails và bàn giao

| Ranh giới | Kiểm tra |
|---|---|
| **Input** | Kiểm request và trạng thái lượt. Đưa dữ liệu nhận diện nhạy cảm vào vault trước khi gửi phần nội dung tới model. |
| **Action** | Kiểm quyền sở hữu phiên, hạn chót, điều kiện gọi tool và dữ kiện do host cung cấp. Thao tác ghi cần trạng thái nghiệp vụ hợp lệ. |
| **Result** | Lọc giá trị nhạy cảm trong payload được dùng tiếp trong đồ thị. |
| **Output** | Kiểm quyền phát câu trả lời, che PII và ràng buộc phát ngôn về giá, tồn kho hoặc trạng thái đơn với bằng chứng nghiệp vụ. |

Ở luồng tạo đơn, checkout cần khách bày tỏ ý định đặt hàng, SKU và biến thể đã chọn, cùng báo giá phù hợp với lựa chọn đã xác nhận. Sau khi tool trả kết quả, [respond.py](../src/ecommerce_callcenter_agent/agent/nodes/respond.py) lọc câu hỏi thừa, kiểm phát ngôn thiếu căn cứ và bổ sung xác nhận có mã đơn khi có dữ kiện phù hợp. Đường streaming kiểm nội dung theo câu qua [streaming.py](../src/ecommerce_callcenter_agent/agent/streaming.py). [checkout.py](../src/ecommerce_callcenter_agent/agent/checkout.py) và [verifier.py](../src/ecommerce_callcenter_agent/agent/verifier.py) giữ các quy tắc cho hành động đặt đơn và lời báo giá.

Nếu chưa có kết quả xác thực, agent có thể nói rõ phần đang chờ kiểm tra, hỏi đúng một điểm cần xác nhận hoặc chuyển nhân viên theo quy tắc của tình huống. Khi bàn giao, backend lập brief theo [schema BTC](../dataset/btc/schemas/handoff_brief.schema.json) rồi đưa hội thoại vào hàng chờ. Nhân viên nhận quyền xử lý và xem lý do, tóm tắt, việc đang chờ cùng bước tiếp theo trong workspace.

Dữ liệu gửi ra model và log vận hành đi qua lớp bảo vệ PII. Trace phục vụ chấm có quy tắc riêng đối với tham số tool đã thực thi. Hồ sơ khách hỗ trợ xóa theo `customer_ref` qua đường xóa bộ nhớ.

### 5.1. Xử lý khi lượt không đi hết luồng chính

| Tình huống | Hệ thống xử lý thế nào |
|---|---|
| Gửi lại request đã hoàn thành | Dùng kết quả theo fingerprint của lượt nếu quyền sở hữu phiên còn phù hợp. Việc gửi lại không tự tạo một lượt tool mới. |
| Thiếu căn cứ để xác nhận giá hoặc đơn | Bộ kiểm bỏ phát ngôn thiếu căn cứ. Khi phần còn lại không đủ để trả lời, hệ thống dùng lời báo cần kiểm tra. |
| Tool lỗi hoặc lượt hết thời gian | Nếu phiên còn hợp lệ, runtime có thể khôi phục phản hồi từ câu đã phát hoặc kết quả nghiệp vụ đã xác nhận. Khi không thể khôi phục, API trả trạng thái lỗi và giữ thông tin về tool đã thực thi để đối chiếu. |
| Nhân viên nhận phiên trong khi agent đang chạy | Runtime kiểm lại quyền và phiên bản trước khi chốt lời đáp. Nếu quyền đã chuyển, phần trả lời của agent không được gửi tiếp từ nhánh cũ. |
| Nhận dạng ra hai khách dùng chung số | Giữ phiên ở trạng thái `ambiguous`, giới hạn dữ liệu cá nhân và tiếp tục tư vấn công khai trong lúc làm rõ danh tính. |

## 6. Xử lý tiếng Việt và audio

| Đầu vào | Xử lý |
|---|---|
| Chat | Chuẩn hóa từ viết tắt, teencode, chữ không dấu và cách nói trộn Việt–Anh. Giữ văn bản gốc để đối chiếu. |
| Transcript hotline | Chuẩn hóa số tiền, số điện thoại, ngày hẹn và mã sản phẩm theo ngữ cảnh. Trường chưa chắc được giữ ở trạng thái cần xác nhận. |
| File ghi âm | Zipformer 30M RNN-T qua Sherpa-ONNX. Pipeline có bước tách vai theo cấu hình và hiệu chỉnh tên sản phẩm theo mẫu phát âm trước khi trích xuất entity. |
| Hotline trực tiếp | Whisper Large-v3-Turbo theo `configs/voice.yaml`. ZeroTTS phát âm thanh cho khách. |

### Hotline WebRTC

Voice nhận audio qua WebRTC, phát hiện hết lượt, nhận dạng lời khách và chuyển văn bản vào `ChatService`. Câu từ runtime được chuẩn hóa sang dạng đọc rồi đưa vào ZeroTTS. Khách có thể chen lời. Bộ điều phối voice quản lý phát âm thanh và quyền điều khiển khi nhân viên tiếp nhận cuộc gọi. Copilot dùng phiên MCP riêng để tra giá hiện hành cho nhân viên.

Luồng âm thanh có ba mốc để đối chiếu với số đo:

1. [voice/turn.py](../src/ecommerce_callcenter_agent/voice/turn.py) dùng tín hiệu nói và hết lượt để quyết định thời điểm chốt câu khách. [voice/stt.py](../src/ecommerce_callcenter_agent/voice/stt.py) đưa kết quả nhận dạng vào pipeline.
2. [voice/bridge.py](../src/ecommerce_callcenter_agent/voice/bridge.py) nối lượt voice vào dịch vụ hội thoại. Runtime dùng cùng quy tắc nhận diện, Call Brief và tool như chat.
3. [voice/pipeline.py](../src/ecommerce_callcenter_agent/voice/pipeline.py) điều phối lời đáp, câu đệm, phát audio và việc khách chen lời. [voice/tts.py](../src/ecommerce_callcenter_agent/voice/tts.py) xử lý tổng hợp tiếng nói.

Audio đầu có thể là câu đệm trong lúc đang tra cứu. Báo cáo đo cả **Time to First Audio** và thời gian tới câu chứa thông tin. Kết quả WebRTC được gắn với STT/TTS của lượt đo. [Thiết kế voice & Copilot](specs/voice-and-copilot.md) · [Cấu hình voice](../configs/voice.yaml) · [Pipeline ASR gốc](archive/legacy-specs/ASR_AND_EVAL_ARCHITECTURE.md).

## 7. Quyết định thiết kế và giới hạn

| Quyết định | Lý do và hệ quả |
|---|---|
| Một harness giữ trạng thái và dùng MCP | Quyền, dữ kiện và trạng thái đơn nằm trong một lượt điều phối. Tool có schema và có thể kiểm tra độc lập. |
| SQLite theo chức năng, checkpoint phiên trong RAM | SQLite giữ hồ sơ và lịch sử qua phiên. Checkpoint RAM đơn giản cho một worker; khởi động lại sẽ mất trạng thái thực thi trong RAM. |
| Call Brief dựng bằng code | Có thể truy ngược dữ kiện đến hồ sơ, lịch sử hoặc giá từng báo. Mục cần kiểm tra tính mới đi qua retrieval và tool nghiệp vụ. |
| Tách báo giá nghiệp vụ khỏi RAG | Công cụ tính giá và tồn theo SKU, điều kiện và thời điểm. RAG tìm căn cứ chính sách và kiểm phạm vi công bố. |
| ASR file chạy local, LLM qua LiteLLM | Bộ nhận dạng chạy tại máy chủ ứng dụng. Cấu hình alias và biến môi trường điều khiển model và nhà cung cấp LLM. |
| Tách cấu hình chấm khỏi trình diễn | Profile `btc` giữ fixture chung. Baseline và Full chạy cùng runtime để đo tác động của bộ nhớ xuyên phiên. |

CRM mô phỏng phục vụ nhận diện trong bộ dữ liệu. Các đơn và ticket dùng nghiệp vụ mock của BTC. Để mở rộng nhiều worker hoặc nối tổng đài thật, cần đồng bộ checkpoint, quyền sở hữu phiên và các thao tác ghi vào kho dùng chung, đồng thời thay adapter mock bằng tích hợp nghiệp vụ thật.

Luồng phản hồi và phát hành Exemplar Bank có kho riêng, với các bước duyệt và quay lui. [Hướng dẫn vận hành C.5](specs/self-improvement.md).

## 8. Điểm vào đánh giá

[run_eval.py](../run_eval.py) chạy `full` và `baseline_no_memory` trên cùng kịch bản và fixture. [evals/reference_eval.py](../evals/reference_eval.py) đọc trace để chấm câu hỏi, dữ kiện được dùng, phát ngôn và kết quả nghiệp vụ. Thời gian backend, ASR file và WebRTC có mốc đo riêng. Xem [lệnh tái lập](archive/legacy-specs/run-eval.md) và [kết quả](EVALUATION_REPORT.md).

[evaluation/runner.py](../src/ecommerce_callcenter_agent/evaluation/runner.py) ghi lời khách, lời đáp, tool call và dấu thời gian từ lượt thực tế. `questions`, `claims` và `facts_used` được tạo từ bước chú thích trace. Nhãn chấm ở kịch bản được đối chiếu ở bộ chấm sau đó. Cách tách này giúp một ca điểm thấp được truy ngược về lời đáp, dữ kiện đã dùng hoặc hành động tool cụ thể. [Nguồn từng trường trace](archive/legacy-specs/evaluation-trace-flow.md).
