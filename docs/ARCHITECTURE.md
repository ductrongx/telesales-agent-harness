# Kiến trúc hệ thống — E-commerce Call Center Agent

**SUDO CODE 2026 · Vòng 1** | Tài liệu kiến trúc triển khai

[Mô tả dữ liệu](DATASET.md) · [Báo cáo đánh giá](EVALUATION_REPORT.md) · [Cài đặt](SETUP.md)

## Tổng quan

Một cuộc gọi bán hàng hiếm khi kết thúc ngay ở lần liên hệ đầu tiên. Khách có thể quay lại qua kênh khác, thay đổi lựa chọn hoặc hỏi về một báo giá đã hết hiệu lực. Hệ thống được thiết kế để tiếp nối đúng hành trình đó mà không đánh đổi độ chính xác nghiệp vụ lấy sự tự nhiên của hội thoại.

Giải pháp sử dụng **harness điều phối theo trạng thái (code-first, stateful agent)**. LLM hiểu yêu cầu, diễn đạt và đề xuất hành động; host kiểm soát danh tính, bộ nhớ, điều kiện nghiệp vụ và quyền thực thi. Kiến trúc này kết hợp khả năng linh hoạt của agent với các ràng buộc có thể kiểm tra và tái lập bằng code.

| Trụ cột | Đóng góp kỹ thuật |
| --- | --- |
| Continuity | Nhận diện khách đa kênh, bộ nhớ ba tầng, Call Brief có cấu trúc và kiểm tra dữ kiện cũ. |
| Reliable execution | LangGraph điều phối bằng trạng thái, MCP tools có schema, checkout và kiểm chứng phát ngôn bằng kết quả nghiệp vụ. |
| Grounded knowledge | RAG lai có hiệu lực theo thời gian, phân quyền nội dung và cơ chế abstain khi thiếu căn cứ. |
| Voice & Vietnamese | Xử lý tiếng Việt, ASR file local, phân vai, trích xuất entity và hotline WebRTC hỗ trợ chen lời. |
| Governed improvement | Feedback, Exemplar Bank, Knowledge Gap, Skill Candidate, phát hành có duyệt và hồi quy; judge offline không chặn luồng phục vụ. |

## Mục lục

1. [Kiến trúc tổng thể](#1-kiến-trúc-tổng-thể)
2. [Agent harness và điều phối](#2-agent-harness-và-điều-phối)
3. [Identity, memory và Call Brief](#3-identity-memory-và-call-brief)
4. [Skills, MCP và nghiệp vụ](#4-skills-mcp-và-nghiệp-vụ)
5. [Policy RAG](#5-policy-rag)
6. [Guardrails và handoff](#6-guardrails-và-handoff)
7. [Xử lý tiếng Việt và audio](#7-xử-lý-tiếng-việt-và-audio)
8. [Vòng lặp cải tiến C.5](#8-vòng-lặp-cải-tiến-c5)
9. [Kiến trúc đánh giá](#9-kiến-trúc-đánh-giá)
10. [Cấu trúc code và triển khai](#10-cấu-trúc-code-và-triển-khai)

## 1. Kiến trúc tổng thể

FastAPI là điểm vào chung cho API và giao diện web trong `frontend/`. `/chat` phục vụ khách qua chat hoặc hotline; `/workspace` cung cấp lịch sử hội thoại, hồ sơ, Call Brief và hàng chờ cho nhân viên. Chat và voice cùng đi vào `AgentRuntime` qua `ChatService`. Upload audio là luồng nhận dạng riêng, không đồng nhất với hotline trực tiếp.

```mermaid
flowchart TB
    subgraph Entry["Kênh tương tác"]
        C["Chat / Fanpage / Zalo OA"]
        V["Hotline WebRTC"]
        W["Workspace nhân viên"]
        F["File ghi âm"]
    end
    subgraph App["FastAPI · Application services"]
        API["HTTP / SSE"]
        VO["VoiceService"]
        CH["ChatService"]
        AU["AudioService"]
        AR["AgentRuntime · LangGraph"]
    end
    subgraph Core["Trạng thái và nghiệp vụ"]
        DB[("SQLite chat")]
        M[("SQLite memory")]
        L["LiteLLM"]
        CO["Commerce MCP"]
        R["RAG MCP"]
        MM["Memory MCP · trusted"]
    end
    subgraph Learn["C.5 · offline / operator"]
        J["Feedback & Semantic Judge"]
        G["Review · Quality gate · Release"]
        I[("SQLite improvement")]
    end
    subgraph Eval["Đánh giá độc lập"]
        E["Scenario runner / Simulator"]
        T["Trace JSONL"]
        S["BTC reference evaluator / BTC Judge"]
    end
    C --> API --> CH
    W <--> API
    V <--> VO <--> CH
    F --> API --> AU
    AU -.->|"transcript / roles / entities"| API
    CH <--> AR
    CH <--> DB
    API -->|"agent/message"| AR
    AR <--> M
    MM -.->|"cùng lớp store theo cấu hình"| M
    AR <--> L
    AU -.->|"trích entity nếu cấu hình LLM"| L
    AR <--> CO
    AR <--> R
    E --> AR
    E --> T --> S
    T -.->|"chỉ dữ liệu phát triển hợp lệ"| J
    W -.-> J
    J --> G <--> I
    I -.->|"release được ghim, chỉ đọc"| AR
```

**Ranh giới triển khai:** Commerce và RAG được host kết nối qua MCP stdio. Memory MCP cung cấp giao diện trusted cho tiến trình bên ngoài; đường phục vụ trực tiếp đọc/ghi memory store trong process, không gọi Memory MCP cho mọi lượt. Judge chạy offline trên trace; chỉ nội dung cải tiến đã được duyệt và đưa vào release hợp lệ mới có thể được truy hồi khi phục vụ.

| Điểm vào | Luồng xử lý |
|---|---|
| Khởi động Web/API | [main.py](../src/ecommerce_callcenter_agent/main.py) nạp factory [api/app.py](../src/ecommerce_callcenter_agent/api/app.py). [api/services.py](../src/ecommerce_callcenter_agent/api/services.py) mở model client, MCP và các store theo cấu hình. |
| Chat và transcript | [api/chat.py](../src/ecommerce_callcenter_agent/api/chat.py) quản lý hội thoại qua `ChatService`. `POST /agent/message` có thể gọi runtime trực tiếp qua [api/message.py](../src/ecommerce_callcenter_agent/api/message.py). |
| Tải file ghi âm | [api/audio.py](../src/ecommerce_callcenter_agent/api/audio.py) gọi pipeline nhận dạng, tách vai và trích xuất dữ kiện. Transcript có thể được dùng làm đầu vào cho lượt thoại. |
| Hotline WebRTC | [voice/service.py](../src/ecommerce_callcenter_agent/voice/service.py) đưa lời khách đã nhận dạng vào luồng hội thoại và phát âm thanh trả lời. |
| Kịch bản chấm | [run_eval.py](../run_eval.py) chạy runtime với lời khách viết sẵn và xuất trace JSONL. |

`API_CHAT_DB` bật lưu hội thoại và bàn giao. `API_MEMORY_DB` bật bộ nhớ khách xuyên phiên. Hai store SQLite phục vụ hai mục đích riêng. [Biến môi trường và cách chạy](SETUP.md).

## 2. Agent harness và điều phối

### 2.1. Ánh xạ tám bước của BTC vào implementation

[AgentRuntime](../src/ecommerce_callcenter_agent/agent/runtime.py) quản lý vòng đời của request, còn [harness.py](../src/ecommerce_callcenter_agent/agent/harness.py) định nghĩa `StateGraph(AgentState)` và các cạnh điều kiện. Tám bước của đề là trách nhiệm logic, không phải tám LLM call hay tám node tuần tự bắt buộc.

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

### 2.2. Đồ thị LangGraph thực thi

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

Đồ thị phản ánh các node được đăng ký trong `build_graph()`: `working`, `stage`, `orchestrator`, `agent`, `identity`, `retrieval`, `brief`, `capability_result`, `dispatch`, `tool`, `quote`, `observe`, `respond`. Host định tuyến tới capability cần thiết thay vì để model tự điều khiển toàn bộ quy trình. Nhánh nhận diện và retrieval trở lại orchestrator qua `capability_result`; nhánh tool đi qua `quote` trước `observe` để không mất bằng chứng báo giá. Các node có kiểm tra quyền thực thi và kết quả, với ngoại lệ settlement cho lời gọi đã phát trước khi đổi quyền.

Vòng lặp giới hạn ba vòng tool (`MAX_TOOL_ROUNDS`), ngân sách mềm mặc định 9 giây (`SUDO_TURN_BUDGET_S`) và timeout request theo `API_AGENT_TIMEOUT`. Đây là tham số điều khiển, không phải cam kết độ trễ quan sát được.

### 2.3. Vòng đời một lượt và quản lý trạng thái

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

## 3. Identity, memory và Call Brief

Điểm khác biệt so với chatbot chỉ lưu lịch sử là hệ thống phân biệt **dữ kiện đang sử dụng**, **sự kiện đã xảy ra** và **dữ kiện đủ điều kiện tái sử dụng**. Nhận diện là điều kiện trước khi nạp hồ sơ cá nhân; thông tin mang tính thời điểm không được tái sử dụng như sự thật hiện hành.

### 3.1. Ba tầng bộ nhớ

| Tầng | Giữ gì | Tuổi thọ và nơi lưu |
|---|---|---|
| **Working** | Trường khách vừa nêu, trường chờ xác nhận, giỏ đang chọn và báo giá đang được xem xét. | Trạng thái LangGraph theo phiên, với `InMemorySaver`. |
| **Episodic** | Diễn biến từng cuộc, việc đang chờ và kết quả. Journey liên kết các cuộc cùng nhu cầu. | SQLite, qua lớp `memory/`. |
| **Profile** | Dữ kiện có thể dùng lại, kèm phạm vi, nguồn, thời hạn và phiên bản. | SQLite. Khi chấp nhận giá trị thay thế, giá trị cũ được đánh dấu đã thay thế. |

Quote history lưu giá thực sự đã báo và ngày báo. Nó cho agent biết khách đã nghe gì ở phiên trước. Giá có hiệu lực để xác nhận hôm nay đến từ công cụ báo giá theo ngày nghiệp vụ. RAG lưu chính sách dùng chung, tách khỏi hồ sơ cá nhân.

```mermaid
flowchart LR
    IN["Lời khách / định danh kênh"] --> ID{"CRM: danh tính rõ?"}
    ID -->|"ambiguous / chưa đủ"| PUB["Tư vấn công khai / xác minh thêm"]
    ID -->|"đã xác minh"| R["Recall đúng customer_ref"]
    P[("Profile · facts / TTL")] --> R
    E[("Episodic · Journey / quote history")] --> R
    R --> F["Kiểm tính mới · tồn kho / KM khi cần"] --> B["Call Brief có cấu trúc"]
    B --> W["Working state · slots / basket / stage"]
    PUB --> W
    W --> A["Agent + tool outcomes"] --> G{"Memory admission"}
    G -->|"đủ điều kiện"| P
    G -->|"sự kiện hợp lệ"| E
    G -->|"thiếu căn cứ / sai phạm vi"| X["Không ghi"]
```

### 3.2. Write path: admission trước persistence

1. [agent/memory.py](../src/ecommerce_callcenter_agent/agent/memory.py) lấy ứng viên từ lời khách, trạng thái đã xác nhận, kết quả tool và lời trả lời có nguồn.
2. [memory/admission.py](../src/ecommerce_callcenter_agent/memory/admission.py) kiểm tra chủ thể của phiên, phạm vi dữ kiện, nguồn và điều kiện ghi. Profile dùng dữ kiện được chấp nhận qua chính sách admission.
3. [memory/engine.py](../src/ecommerce_callcenter_agent/memory/engine.py) đối chiếu với trạng thái đã lưu để hợp nhất, thay thế hoặc hoãn ghi. SQLite lưu thay đổi và biên nhận theo cơ chế của store.
4. Runtime có thể ghi ở nền sau khi trả lời. Đầu lượt tiếp theo, `flush_memory` đợi phần ghi đã xếp hàng của phiên để dữ kiện vừa được chấp nhận có thể dùng lại.

Ví dụ, khách đổi màu của một SKU đang cân nhắc. Working memory cập nhật đúng lựa chọn trong giỏ và bỏ xác nhận đã gắn với lựa chọn cũ. Giá và tồn kho cho biến thể mới được kiểm tra khi cần. Việc đổi màu của SKU này không sửa sở thích liên quan tới SKU khác.

### 3.3. Read path: nhận diện, recall và Call Brief

CRM nối số điện thoại và định danh kênh với hồ sơ khách. Nếu một số khớp nhiều người, phiên ở trạng thái `ambiguous`. Hệ thống có thể tiếp tục tư vấn công khai và chỉ nạp phần cá nhân sau khi có bằng chứng để chọn hồ sơ. Với số dùng chung, lời tự giới thiệu được kiểm tra theo [quy tắc nhận diện](../src/ecommerce_callcenter_agent/identity/self_identification.py).

Node retrieval đọc lịch sử đúng khách và áp dụng thời hạn dữ kiện. Với SKU có báo giá đã lưu, code kiểm lại tồn kho. Nếu có mã ưu đãi và đủ ngữ cảnh khách, code kiểm thêm ưu đãi theo ngày cuộc gọi. Khi không xác minh được, hồ sơ vẫn giữ giá từng báo với trạng thái lịch sử. [Call Brief](../src/ecommerce_callcenter_agent/agent/brief.py) ghép sản phẩm đã trao đổi, giá từng báo, rào cản, dữ kiện nên tránh hỏi lại và cảnh báo thành bản tóm tắt có cấu trúc, không cần gọi thêm LLM.

| Dữ kiện trong brief | Cách dùng |
|---|---|
| SKU đã tư vấn và giá đã báo | Nối tiếp đúng sản phẩm, gọi báo giá hiện hành trước khi cam kết. |
| Diện tích, ngân sách hoặc biến thể còn hợp lệ | Dùng làm điều kiện tư vấn. `ask_guard.py` kiểm các câu hỏi mở về trường đã biết. |
| Rào cản và việc đang chờ | Mở đầu bằng một xác nhận có ích cho bước tiếp theo. |
| Cảnh báo hết hạn hoặc mâu thuẫn | Tra lại công cụ hoặc xin xác nhận đúng điểm còn mơ hồ. |

**Ví dụ từ bộ mẫu BTC.** Khách quay lại trong [SAMPLE-01](../dataset/btc/test_set/public_sample/SAMPLE-01.json) sau khi hỏi ý kiến người nhà. Brief cho agent biết sản phẩm đang cân nhắc và bối cảnh lần tư vấn. Agent có thể xác nhận tiếp nối mà không hỏi lại diện tích, ngân sách hay việc nhà có trẻ nhỏ. Nếu khách quyết mua, đường tạo đơn vẫn xác nhận lựa chọn và báo giá hiện hành. Đây là hai hành vi mà bộ chấm đo riêng qua **Repeat-Question Rate** và **Context Carryover Rate**. [Công thức và mẫu số](EVALUATION_REPORT.md#13-định-nghĩa-chỉ-số-và-đơn-vị-chấm).

Chi tiết về khóa, TTL, nguồn và xóa dữ liệu nằm trong [specs/memory-architecture.md](specs/memory-architecture.md).

### 3.4. Xác nhận, phạm vi và thời hạn dữ kiện

- **Xác nhận trong phiên.** `working.py` phân biệt giá trị khách mới nêu (`stated`), giá trị đang chờ câu xác nhận (`pending`) và giá trị khách đã chọn (`confirmed`). Việc khách nói “màu trắng có sẵn không?” và “lấy màu trắng” có thể cập nhật hai trạng thái khác nhau. Phân biệt này giúp host tránh biến một câu hỏi về sản phẩm thành quyết định mua.
- **Phạm vi dữ kiện.** Màu hoặc size gắn với sản phẩm đang xét. Một lần điều chỉnh lựa chọn trong giỏ không đủ để ghi thành sở thích lâu dài. Khi đưa dữ kiện vào Profile, admission kiểm loại khóa, nguồn được phép và mức xác nhận tối thiểu.
- **Thời hạn theo loại thông tin.** [memory/keys.py](../src/ecommerce_callcenter_agent/memory/keys.py) đặt 365 ngày cho đặc điểm, 182 ngày cho thông tin giao nhận và 91 ngày cho nhu cầu. Rào cản thuộc nhóm 30 ngày hoặc kết thúc khi đã được giải quyết. Báo giá có ngày và được giữ làm lịch sử. Tồn kho, ưu đãi và giá hiện hành được đọc từ công cụ nghiệp vụ.
- **Thay thế và xóa.** Write engine ghi trong transaction và có biên nhận để nhận biết đường ghi đã được xử lý. Khi chấp nhận giá trị mới thay thế giá trị cũ, hồ sơ đổi phiên bản. Xóa bộ nhớ theo khách cũng chặn recall qua đường kiểm của store.

## 4. Skills, MCP và nghiệp vụ

### 4.1. Skill system và xây dựng prompt

Thư mục [`skills/`](../src/ecommerce_callcenter_agent/skills/) định nghĩa quy trình theo từng tình huống bằng `SKILL.md`: `returning-opening`, `needs-discovery`, `product-advice`, `objection-handling`, `price-change`, `order-completion`, `callback-scheduling`, `after-sales-support`, `handoff`. `registry.py`, `selector.py`, `render.py` và `runtime.py` quản lý lựa chọn và biểu diễn skill phù hợp với lượt.

[agent/request.py](../src/ecommerce_callcenter_agent/agent/request.py) ghép context, brief, policy, lịch sử và skill theo ngân sách. Skill định hướng cách giải quyết tình huống; nó không cấp thêm quyền gọi tool hoặc thay thế checkout, guardrail, nguồn giá. Nội dung từ C.5 được ghim theo release và chỉ đưa vào lượt phù hợp (mục 8).

### 4.2. Ranh giới MCP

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

Catalog có hai profile: `btc` mặc định (40 SKU gốc, 96 mã biến thể) và `extended` (thêm 60 SKU synthetic, tổng 100 SKU gốc). [`catalog/provider.py`](../src/ecommerce_callcenter_agent/catalog/provider.py) cung cấp snapshot thống nhất cho tìm kiếm, tư vấn, commerce, chuẩn hóa SKU và pipeline dataset. Generator dùng template, seed và ràng buộc tương đồng mã; mode và hash được dùng để phân tách artifact/cache. Không tự thay catalog của BTC khi chuyển sang đánh giá M2. Xem [M2 SKU Catalog Report](M2_SKU_CATALOG_REPORT.md).

### 4.3. Từ đề xuất tool đến thao tác thật

| Bước | Điều kiện được kiểm |
|---|---|
| Lập lời gọi | Model có thể đề xuất lời gọi. Host cũng có thể tạo lời gọi để thực hiện yêu cầu rõ ràng đã đủ điều kiện, chẳng hạn xác nhận đặt đơn hoặc hẹn giờ cụ thể. |
| Chuẩn bị tham số | Node tool lấy định danh đáng tin cậy từ host và dùng ngày nghiệp vụ cho các phép tra theo ngày. Trường định danh trusted không lấy trực tiếp từ tham số do model đề xuất. |
| Kiểm tra trước khi ghi | Đơn mới cần bằng chứng khách muốn đặt, đúng SKU hoặc biến thể, số lượng và điều kiện đã xác nhận. Khi đổi giỏ, giá hoặc phương thức thanh toán, hệ thống có thể yêu cầu báo lại điều kiện và xác nhận lại trước khi gọi tạo đơn. |
| Thực thi trên MCP | Công cụ trả dữ liệu nghiệp vụ hoặc lỗi có cấu trúc. `quote` và `observe` đưa kết quả vào trạng thái trước khi orchestrator quyết định bước tiếp. |
| Phát ngôn kết quả | Mã đơn hoặc trạng thái từ tool là căn cứ để báo thành công. Nếu thiếu căn cứ, lời trả lời có thể giải thích phần cần kiểm tra hoặc đề nghị bước tiếp theo. |

Ví dụ, “Áo màu trắng có size L không?” đủ để tra sản phẩm hoặc tồn kho. “Em đặt size L màu trắng theo giá vừa báo nhé” mới có thể đi vào bước kiểm checkout. Đường kiểm dùng lựa chọn thực tế trong giỏ và lời khách đã nói để phân biệt hai tình huống. [Node tool](../src/ecommerce_callcenter_agent/agent/nodes/tool.py) · [Checkout](../src/ecommerce_callcenter_agent/agent/checkout.py).

## 5. Policy RAG

RAG trả lời các câu hỏi về điều khoản, chính sách, FAQ; giá, tồn kho, khuyến mãi hiện hành và trạng thái đơn phải được xác nhận từ công cụ nghiệp vụ phù hợp. Việc tách hai đường dữ liệu tránh coi một đoạn policy là kết quả giao dịch đã thực hiện.

```mermaid
flowchart TB
    D["Tài liệu BTC + changelog"] --> ING["Ingestion · chunk theo điều khoản"]
    ING --> IDX[("Index model-safe · metadata")]
    Q["Query + call_date / order_created_at"] --> P["Public candidates · applicability / access"]
    IDX --> P
    P --> B["Linked BM25"]
    P --> E["Jina v3 dense"]
    B --> H["Hybrid fusion / ranking"]
    E --> H
    H --> G{"Đủ bằng chứng và được phép?"}
    G -->|"Có"| OUT["Public evidence → policy.search → agent"]
    G -->|"Không"| AB["Abstain / restricted"]
    IDX -.-> A["Audit candidate metadata"]
    Q -.-> A
    A -.-> EV["Audit evidence IDs → evaluator"]
```

| Thành phần | Implementation và vai trò |
| --- | --- |
| Ingestion | `rag/ingestion.py`: bảo toàn điều khoản, bảng, điều kiện; trích ID, tiêu đề, ngày hiệu lực, access level. |
| Hybrid search | `rag/search.py`, `embeddings.py`, `model_encoders.py`: Jina v3 Hybrid mặc định của RAG MCP, Linked BM25 hỗ trợ từ khóa và số. |
| Temporal applicability | `rag/applicability.py`: dùng ngày nghiệp vụ và ngày đơn khi áp dụng điều khoản chuyển tiếp. |
| Disclosure & grounding | `rag/disclosure.py`, `answerability.py`, `policy_payload.py`: kiểm nội dung hạn chế và độ đủ bằng chứng; không đưa raw restricted text vào index model-safe. |
| Context budget | `agent/policy_budget.py`: ưu tiên giữ điều kiện, ngoại lệ của quy định khi cấp ngữ cảnh cho agent. |

Public ranking độc lập với audit ranking; audit có thể ghi các ID nội bộ từ metadata an toàn để đối chiếu với bộ chấm, không làm thay đổi xếp hạng public và không cấp nội dung hạn chế cho LLM. Vì vậy Recall@k audit và khả năng trả lời an toàn cần được đánh giá riêng. Retriever mặc định dùng Jina v3 Hybrid trên CPU; cấu hình Linked BM25 là một lựa chọn khi không có model embedding.

Chi tiết: [Policy RAG](specs/policy-rag.md) · [Kết quả truy hồi và held-out](EVALUATION_REPORT.md#4-policy-rag).

## 6. Guardrails và handoff

| Ranh giới | Kiểm tra |
|---|---|
| **Input** | Kiểm request và trạng thái lượt. Đưa dữ liệu nhận diện nhạy cảm vào vault trước khi gửi phần nội dung tới model. |
| **Action** | Kiểm quyền sở hữu phiên, hạn chót, điều kiện gọi tool và dữ kiện do host cung cấp. Thao tác ghi cần trạng thái nghiệp vụ hợp lệ. |
| **Result** | Lọc giá trị nhạy cảm trong payload được dùng tiếp trong đồ thị. |
| **Output** | Kiểm quyền phát câu trả lời, che PII và ràng buộc phát ngôn về giá, tồn kho hoặc trạng thái đơn với bằng chứng nghiệp vụ. |

Ở luồng tạo đơn, checkout cần khách bày tỏ ý định đặt hàng, SKU và biến thể đã chọn, cùng báo giá phù hợp với lựa chọn đã xác nhận. Sau khi tool trả kết quả, [respond.py](../src/ecommerce_callcenter_agent/agent/nodes/respond.py) lọc câu hỏi thừa, kiểm phát ngôn thiếu căn cứ và bổ sung xác nhận có mã đơn khi có dữ kiện phù hợp. Đường streaming kiểm nội dung theo câu qua [streaming.py](../src/ecommerce_callcenter_agent/agent/streaming.py). [checkout.py](../src/ecommerce_callcenter_agent/agent/checkout.py) và [verifier.py](../src/ecommerce_callcenter_agent/agent/verifier.py) giữ các quy tắc cho hành động đặt đơn và lời báo giá.

Nếu chưa có kết quả xác thực, agent có thể nói rõ phần đang chờ kiểm tra, hỏi đúng một điểm cần xác nhận hoặc chuyển nhân viên theo quy tắc của tình huống. Khi bàn giao, backend lập brief theo [schema BTC](../dataset/btc/schemas/handoff_brief.schema.json) rồi đưa hội thoại vào hàng chờ. Nhân viên nhận quyền xử lý và xem lý do, tóm tắt, việc đang chờ cùng bước tiếp theo trong workspace.

Dữ liệu gửi ra model và log vận hành đi qua lớp bảo vệ PII. Trace phục vụ chấm có quy tắc riêng đối với tham số tool đã thực thi. Hồ sơ khách hỗ trợ xóa theo `customer_ref` qua đường xóa bộ nhớ.

### 6.1. Xử lý khi lượt không đi hết luồng chính

| Tình huống | Hệ thống xử lý thế nào |
|---|---|
| Gửi lại request đã hoàn thành | Dùng kết quả theo fingerprint của lượt nếu quyền sở hữu phiên còn phù hợp. Việc gửi lại không tự tạo một lượt tool mới. |
| Thiếu căn cứ để xác nhận giá hoặc đơn | Bộ kiểm bỏ phát ngôn thiếu căn cứ. Khi phần còn lại không đủ để trả lời, hệ thống dùng lời báo cần kiểm tra. |
| Tool lỗi hoặc lượt hết thời gian | Nếu phiên còn hợp lệ, runtime có thể khôi phục phản hồi từ câu đã phát hoặc kết quả nghiệp vụ đã xác nhận. Khi không thể khôi phục, API trả trạng thái lỗi và giữ thông tin về tool đã thực thi để đối chiếu. |
| Nhân viên nhận phiên trong khi agent đang chạy | Runtime kiểm lại quyền và phiên bản trước khi chốt lời đáp. Nếu quyền đã chuyển, phần trả lời của agent không được gửi tiếp từ nhánh cũ. |
| Nhận dạng ra hai khách dùng chung số | Giữ phiên ở trạng thái `ambiguous`, giới hạn dữ liệu cá nhân và tiếp tục tư vấn công khai trong lúc làm rõ danh tính. |

## 7. Xử lý tiếng Việt và audio

Hai luồng audio phục vụ hai mục tiêu khác nhau: nhận dạng và phân tích cuộc gọi ghi sẵn, và tương tác thoại hai chiều với yêu cầu độ trễ. Cả hai đưa dữ liệu ngôn ngữ về cùng miền nghiệp vụ của agent, nhưng model và mốc đánh giá không giống nhau.

### 7.1. Perception và ASR file

| Đầu vào | Xử lý |
|---|---|
| Chat | Chuẩn hóa từ viết tắt, teencode, chữ không dấu và cách nói trộn Việt–Anh. Giữ văn bản gốc để đối chiếu. |
| Transcript hotline | Chuẩn hóa số tiền, số điện thoại, ngày hẹn và mã sản phẩm theo ngữ cảnh. Trường chưa chắc được giữ ở trạng thái cần xác nhận. |
| File ghi âm | Zipformer 30M RNN-T qua Sherpa-ONNX. Pipeline có bước tách vai theo cấu hình và hiệu chỉnh tên sản phẩm theo mẫu phát âm trước khi trích xuất entity. |
| Hotline trực tiếp | Whisper Large-v3-Turbo theo `configs/voice.yaml`. ZeroTTS phát âm thanh cho khách. |

```mermaid
flowchart LR
    F["WAV / upload"] --> A["Zipformer · timestamps"]
    A --> D["Diarization / speaker roles"]
    D --> N["Postprocess · SKU / ITN"]
    N --> E["Entity extraction · rule / LLM"]
    E --> O["Transcript + turns + entities"]
```

Các module `audio/recognition.py`, `diarization.py`, `role_model.py`, `pipeline.py`, `postprocess.py`, `entities.py` và `extract.py` tách nhận dạng, phân vai và trích entity. Acoustic speaker ID khác vai nghiệp vụ `agent/customer`; pipeline căn chỉnh timestamp, suy luận vai và có thể giữ `unknown` khi thiếu bằng chứng. Nhánh phục hồi vai bằng LLM phụ thuộc cấu hình; không mô tả như bước bắt buộc của ASR thuần. `perception/normalize.py`, `numbers.py`, `sku_reading.py` xử lý biến thể tiếng Việt và biểu diễn số/mã cho nghiệp vụ.

### 7.2. Hotline WebRTC

Voice nhận audio qua WebRTC, phát hiện hết lượt, nhận dạng lời khách và chuyển văn bản vào `ChatService`. Câu từ runtime được chuẩn hóa sang dạng đọc rồi đưa vào ZeroTTS. Khách có thể chen lời. Bộ điều phối voice quản lý phát âm thanh và quyền điều khiển khi nhân viên tiếp nhận cuộc gọi. Copilot dùng phiên MCP riêng để tra giá hiện hành cho nhân viên.

Luồng âm thanh có ba mốc để đối chiếu với số đo:

1. [voice/turn.py](../src/ecommerce_callcenter_agent/voice/turn.py) dùng tín hiệu nói và hết lượt để quyết định thời điểm chốt câu khách. [voice/stt.py](../src/ecommerce_callcenter_agent/voice/stt.py) đưa kết quả nhận dạng vào pipeline.
2. [voice/bridge.py](../src/ecommerce_callcenter_agent/voice/bridge.py) nối lượt voice vào dịch vụ hội thoại. Runtime dùng cùng quy tắc nhận diện, Call Brief và tool như chat.
3. [voice/pipeline.py](../src/ecommerce_callcenter_agent/voice/pipeline.py) điều phối lời đáp, câu đệm, phát audio và việc khách chen lời. [voice/tts.py](../src/ecommerce_callcenter_agent/voice/tts.py) xử lý tổng hợp tiếng nói.

Audio đầu có thể là câu đệm trong lúc đang tra cứu. Báo cáo đo cả **Time to First Audio** và thời gian tới câu chứa thông tin. Kết quả WebRTC được gắn với STT/TTS của lượt đo. [Thiết kế voice & Copilot](specs/voice-and-copilot.md) · [Cấu hình voice](../configs/voice.yaml) · [Pipeline ASR gốc](archive/legacy-specs/ASR_AND_EVAL_ARCHITECTURE.md).

Cấu hình [`voice.yaml`](../configs/voice.yaml) hiện tại chọn Whisper Turbo (CTranslate2, float16, CUDA theo cấu hình) và ZeroTTS. Zipformer vẫn được sử dụng cho ASR file và là backend voice có thể cấu hình. Số đo WebRTC ngày 26/11 sử dụng Zipformer CUDA, vì vậy không được gán cho cấu hình Whisper mặc định nếu chưa đo lại.

## 8. Vòng lặp cải tiến C.5

Hệ thống học từ tín hiệu vận hành mà không fine-tune LLM và không cho phép judge tự sửa prompt hay tự đưa dữ kiện mới vào bộ nhớ khách. C.5 là một control plane riêng với store SQLite, API quản trị, CLI và release chỉ đọc tại runtime.

```mermaid
flowchart TB
    F["Tool outcome · evaluator · operator feedback · runtime signals"] --> S["Feedback store / PII masking / dedup"]
    J["Semantic Judge · offline"] -->|"development only"| S
    S --> K["Knowledge Gap"]
    S --> X["Exemplar / Lesson / Skill Candidate"]
    S --> T["Technical QA ticket"]
    K --> R{"Review / nguồn / nguyên nhân"}
    X --> R
    T --> R
    R -->|"reject"| Z["Không phát hành"]
    R -->|"knowledge approved"| P["Versioned knowledge + regression"]
    R -->|"exemplar / skill approved"| B["Immutable release"]
    R -->|"technical QA"| Q["Sửa đúng tầng + regression"]
    B --> G["A/B quality gate"]
    G -->|"pass / quyết định kích hoạt"| A["Pinned release · runtime chỉ đọc"]
    G -->|"fail"| RB["Giữ baseline / rollback"]
```

| Nhóm module trong `improvement/` | Trách nhiệm |
| --- | --- |
| `feedback.py`, `runtime_signals.py`, `judge_feedback.py` | Thu tín hiệu, định tuyến finding có bằng chứng, loại lỗi simulator/dataset khỏi learning. |
| `gaps.py`, `knowledge_publish.py` | Xác minh thiếu tri thức thật, publish nội dung có nguồn và hồi quy ở vùng cô lập; không sửa bộ BTC gốc. |
| `extraction.py`, `candidates.py`, `exemplars.py`, `lessons.py` | Rút trích ví dụ an toàn, bài học, ứng viên skill; không đồng nhất chốt đơn với câu trả lời đúng. |
| `qa_tickets.py` | Tách sự cố kỹ thuật và guard đã chặn khỏi nội dung khách thực sự nghe sai. |
| `store.py`, `models.py`, `quality_gate.py`, `governance.py` | Lưu review, release bất biến, kiểm chất lượng, rollback, cô lập và xóa dữ liệu theo phạm vi. |
| `service.py` | `ImprovementService` đọc pinned release: tối đa một exemplar, hai approved skill khớp lượt; không có manifest hoặc không khớp thì không thêm context. |

[api/improvement.py](../src/ecommerce_callcenter_agent/api/improvement.py) phục vụ workspace learning và quản lý đề xuất/release. Các kịch bản đóng băng bị chặn publish vào C.5. Kiểm thử có thể dùng store phát triển riêng; review tự động hoặc được ủy quyền phải được ghi đúng provenance, không được coi là chấm độc lập của con người.

**Trạng thái kiểm chứng.** Exemplar Bank đã chạy R0, R1 và R2 trên cùng 9 ca. Tần suất sử dụng ví dụ thay đổi và TSR giữ 88,9%. Phần Knowledge Gap xuất tài liệu ra vùng riêng, hiện chưa nối với index RAG mặc định. Cổng A/B hiện báo kết quả để người phụ trách quyết định kích hoạt release. [Đặc tả C.5](specs/self-improvement.md) · [Báo cáo Semantic Judge](llm-judge/FINAL_REPORT.md) · [Kết quả ba vòng](EVALUATION_REPORT.md#72-đánh-giá-ba-vòng-trên-tập-đóng-băng-28112026)

## 9. Kiến trúc đánh giá

```mermaid
flowchart LR
    F["Frozen scenario / fixture"] --> R["run_eval.py · Full / Baseline"]
    F --> SIM["run_simulator.py · 3 seeds"]
    SIM --> AR["AgentRuntime thật"]
    R --> AR
    AR --> T["Trace JSONL + annotations"]
    T --> BTC["reference_eval.py · A.6"]
    T --> J["BTC Judge · J01–J12 PASS/FAIL"]
    J --> H["Human annotation / agreement"]
    T --> SJ["Semantic Judge · diagnostic"]
    SJ -.->|"dev only"| C5["C.5 proposals"]
```

| Luồng | Đầu vào và đầu ra | Module / entrypoint |
| --- | --- | --- |
| Reference evaluation | Lời khách cố định → trace chuẩn BTC → RQR, CCR, TSR, HR, guardrail và latency. Full và baseline dùng cùng runtime; baseline bỏ bộ nhớ xuyên phiên. | `run_eval.py`, `evaluation/runner.py`, `trace.py`, `annotation.py`, `speech_rules.py`, `evals/reference_eval.py` |
| Customer simulator | Persona BTC, rule engine quyết định patience/outcome, LLM diễn đạt và phân tích trường hợp cần thiết; trace và báo cáo TSR từng seed. | `run_simulator.py`, `simulator/rules.py`, `speaker.py`, `runner.py`, `report.py` |
| BTC LLM Judge | Rubric J01–J12 dạng PASS/FAIL, evidence đã che PII, sampling và human agreement. Không thay điểm A.6. | `scripts/run_judge.py`, `evaluation/judge.py`, `judge_context.py`, `judge_alignment.py` |
| Semantic Judge | Tìm finding có bằng chứng và nguyên nhân lỗi trên trace; chỉ publish feedback từ development hợp lệ. Rubric riêng J01–J10, không phải judge BTC. | `scripts/run_judge_eval.py`, `evaluation/semantic_judge/`, `improvement/judge_feedback.py` |
| ASR và hotline | ASR file, entity, turn accuracy; WebRTC đo TTFA và các mốc phản hồi riêng. | `scripts/run_asr_eval.py`, `scripts/voice/` |
| Policy RAG | Q&A có nhãn, Recall@k, abstain, version accuracy, latency. | `scripts/run_rag_eval.py`, `rag/` |

Trace ghi lời khách, phát ngôn, tool call và timestamp thực tế. `questions`, `claims`, `facts_used` được chú thích từ lượt chạy; nhãn kịch bản dùng ở bộ chấm sau đó. Simulator giữ logic ground truth ở rule engine, không chuyển `success_if` hoặc `must_not_ask` vào prompt persona như đáp án. Các báo cáo đo riêng chất lượng, độ trễ, chi phí và giới hạn của mỗi cấu hình.

Tham khảo [BTC Judge](LLM_JUDGE_DESIGN.md), [Simulator](../src/ecommerce_callcenter_agent/simulator/README.md), [Trace flow](archive/legacy-specs/evaluation-trace-flow.md) và [Tái lập](archive/legacy-specs/run-eval.md).

## 10. Cấu trúc code và triển khai

```text
src/ecommerce_callcenter_agent/
├── main.py, api/                 # Application factory, HTTP/SSE, settings
├── chat/, voice/, audio/         # Chat/workspace, WebRTC, offline ASR
├── agent/                       # Runtime, state, LangGraph, nodes, checkout
├── identity/, perception/       # Identity resolution, Vietnamese understanding
├── memory/                      # Admission, recall, episode, profile, SQLite
├── skills/, prompts/, llm/       # Skill selection, prompts, model client/router
├── catalog/, mcp_servers/, tools/ # Catalog, MCP servers/client
├── rag/                         # Policy ingestion, search, applicability
├── guardrails/                  # Input, action, result, output, PII
├── improvement/                 # Feedback, gap, lesson, release, governance
├── evaluation/, simulator/      # Trace, reference inputs, judges, simulator
└── ...
configs/                         # Model, MCP, voice, catalog, evaluation
frontend/                         # Web UI
scripts/                         # Dataset, benchmark, judge, C.5 operations
run_eval.py, run_simulator.py     # Entrypoints
evals/                          # Reference scorer và rubric
dataset/                        # BTC fixtures + team generated datasets
```

### 10.1. Các quyết định triển khai và trade-off

| Quyết định | Lý do và hệ quả |
|---|---|
| Một harness giữ trạng thái và dùng MCP | Quyền, dữ kiện và trạng thái đơn nằm trong một lượt điều phối. Tool có schema và có thể kiểm tra độc lập. |
| SQLite theo chức năng, checkpoint phiên trong RAM | SQLite giữ hồ sơ và lịch sử qua phiên. Checkpoint RAM đơn giản cho một worker; khởi động lại sẽ mất trạng thái thực thi trong RAM. |
| Call Brief dựng bằng code | Có thể truy ngược dữ kiện đến hồ sơ, lịch sử hoặc giá từng báo. Mục cần kiểm tra tính mới đi qua retrieval và tool nghiệp vụ. |
| Tách báo giá nghiệp vụ khỏi RAG | Công cụ tính giá và tồn theo SKU, điều kiện và thời điểm. RAG tìm căn cứ chính sách và kiểm phạm vi công bố. |
| ASR file chạy local, LLM qua LiteLLM | Bộ nhận dạng chạy tại máy chủ ứng dụng. Cấu hình alias và biến môi trường điều khiển model và nhà cung cấp LLM. |
| Tách cấu hình chấm khỏi trình diễn | Profile `btc` giữ fixture chung. Baseline và Full chạy cùng runtime để đo tác động của bộ nhớ xuyên phiên. |

CRM mô phỏng phục vụ nhận diện trong bộ dữ liệu. Các đơn và ticket dùng nghiệp vụ mock của BTC. Để mở rộng nhiều worker hoặc nối tổng đài thật, cần đồng bộ checkpoint, quyền sở hữu phiên và các thao tác ghi vào kho dùng chung, đồng thời thay adapter mock bằng tích hợp nghiệp vụ thật.

Để triển khai production nhiều worker, cần kiểm chứng thêm đồng bộ checkpoint/quyền sở hữu, tích hợp CRM và commerce thật, quyền truy cập dữ liệu, độ trễ voice trên cấu hình đích và quy trình duyệt C.5. Kiến trúc hiện tại ưu tiên khả năng tái lập, truy vết và kiểm soát hành động trong phạm vi bài thi, không tuyên bố đã hoàn tất vận hành production.
dấu thời gian từ lượt thực tế. `questions`, `claims` và `facts_used` được tạo từ bước chú thích trace. Nhãn chấm ở kịch bản được đối chiếu ở bộ chấm sau đó. Cách tách này giúp một ca điểm thấp được truy ngược về lời đáp, dữ kiện đã dùng hoặc hành động tool cụ thể. [Nguồn từng trường trace](archive/legacy-specs/evaluation-trace-flow.md).
