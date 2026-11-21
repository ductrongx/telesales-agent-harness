# 02 · System Architecture

← [01_REPOSITORY_INVENTORY.md](01_REPOSITORY_INVENTORY.md) · Tiếp: [03_FEATURE_CATALOG.md](03_FEATURE_CATALOG.md)

> **Phần A (§1–§5)** = kiến trúc **HIỆN TẠI**, mọi hộp đều có file:line.
> **Phần B (§6–§7)** = **PROPOSED** cho website, chưa tồn tại một dòng code nào.

---

# PHẦN A — KIẾN TRÚC HIỆN TẠI (EXISTING)

## 1. Sơ đồ 1 — Component architecture

```mermaid
graph TB
    subgraph clients["Clients hiện có"]
        ST["Streamlit UI<br/>apps/streamlit_app.py<br/>4 pages · HTTP only"]
        CLI["Terminal CLI<br/>agent/cli.py"]
        EVAL["run_eval.py<br/>run_simulator.py"]
        C5CLI["improvement CLI"]
    end

    subgraph backend["FastAPI process · 1 worker"]
        MW["SafetyMiddleware<br/>bound bytes · no-store · tracing off"]
        R1["message router<br/>POST /agent/message"]
        R2["audio router<br/>POST /perception/audio"]
        R3["chat router<br/>12 routes incl. SSE"]
        R4["improvement router<br/>5 routes"]
        SVC["Services container<br/>api/services.py<br/>lifespan-owned"]
        CHATSVC["ChatService + Coordinator"]
        RT["AgentRuntime<br/>InMemorySaver + SessionTrust"]
        AP["AudioPipeline"]
        IMPSVC["ImprovementService"]
    end

    subgraph graph["LangGraph — agent/harness.py"]
        G["11 nodes<br/>working · orchestrator · identity<br/>retrieval · brief · dispatch<br/>tool · quote · observe · respond<br/>capability_result"]
    end

    subgraph guards["Guardrails — bọc node, không phải node"]
        GI["Input Guard<br/>pii vault · admission"]
        GA["Action Guard<br/>quote-before-order · owner · deadline"]
        GR["Result Guard<br/>mask CRM"]
        GO["Output Guard<br/>grounding · render"]
    end

    subgraph mcp["MCP subprocesses · stdio JSON-RPC"]
        MC["commerce_server<br/>10 tools"]
        MR["rag_server<br/>policy_search"]
        MM["memory_server<br/>8 trusted tools<br/>harness KHÔNG dùng"]
    end

    subgraph stores["Persistence — 3 SQLite"]
        DBC[("chat.sqlite3")]
        DBM[("memory.sqlite3<br/>STRICT")]
        DBI[("improvement.sqlite3<br/>immutable releases")]
        IDX[("outputs/rag/index.json")]
        BTC[("dataset/btc/<br/>catalog · policy · crm_seed")]
    end

    subgraph ext["External"]
        LLM["LiteLLM router<br/>OpenAI → Gemini fallback"]
        MEM0["Mem0 optional"]
        WH["faster-whisper + sherpa-onnx<br/>local CPU"]
    end

    ST -->|HTTP| MW
    CLI --> RT
    EVAL --> RT
    C5CLI --> DBI
    MW --> R1 & R2 & R3 & R4
    R1 --> SVC
    R2 --> SVC
    R3 --> CHATSVC
    R4 --> DBI
    SVC --> RT
    SVC --> AP
    SVC --> IMPSVC
    IMPSVC --> DBI
    CHATSVC --> DBC
    CHATSVC --> RT
    RT --> GI
    RT --> GO
    RT --> G
    RT --> IMPSVC
    G --> GA
    G --> GR
    G --> MC
    G --> MR
    MC --> BTC
    MR --> IDX
    RT --> DBM
    RT --> LLM
    DBM -.outbox.-> MEM0
    AP --> WH
    MM --> DBM

    classDef gap stroke-dasharray: 5 5
    class MM gap
```

**Bốn điều cần biết để đọc sơ đồ này:**

1. `memory_server` (MCP) **không** được harness dùng. Harness giữ store trong process.
   `configs/mcp.json` ghi rõ server đó **không authenticate caller** (`CD-01B`).
2. Guardrails **không phải node**. Input/Output ở `AgentRuntime`; Action/Result bọc **mọi**
   node qua `_guarded_node()` (`agent/harness.py`).
3. `commerce_server` không đọc DB nghiệp vụ thật — nó `importlib` **module mock của BTC**
   từ `dataset/btc/eval/mock_tools.py` theo đường dẫn tuyệt đối, **một lần mỗi process**.
4. `ImprovementService` được truyền vào `AgentRuntime` — exemplar của release đang ghim được
   đọc **lúc khởi động**, không phải mỗi lượt.

## 2. Sơ đồ 2 — Một lượt chat của khách

```mermaid
sequenceDiagram
    autonumber
    participant U as Khách (UI)
    participant API as POST /conversations/{id}/messages
    participant CS as ChatService
    participant DB as chat.sqlite3
    participant CO as Coordinator
    participant RT as AgentRuntime
    participant GR as Graph (11 nodes)
    participant T as commerce MCP
    participant M as memory.sqlite3

    U->>API: {client_message_id, content}
    API->>CS: send_message()
    CS->>DB: begin_message(sender=customer)
    Note over DB: UNIQUE(conversation_id, client_message_id)<br/>trùng ID khác nội dung → message_conflict
    DB-->>CS: receipt{status: processing}

    alt không phải tin mới
        CS-->>API: receipt cũ (idempotent replay)
    end

    CS->>CO: refresh(conversation_id)
    CO->>DB: get_conversation + latest_handoff
    CO->>RT: set_owner / aupdate_state

    alt owner_type != agent hoặc status == closed
        CS->>DB: finish_message() — KHÔNG chạy agent
        CS-->>API: receipt{staff_owned | closed}
    end

    Note over CS,RT: Lần đầu trong process: có history nhưng<br/>runtime.session_state() rỗng → runtime_session_unavailable
    CS->>RT: run(AgentRequest{…, input_mode="text"})

    RT->>RT: prepare_request + fingerprint SHA-256
    RT->>RT: Input Guard: turn_conflicts / admit_turn
    RT->>RT: PII vault: mask_input → [[PHONE_1]]
    RT->>RT: perception pipeline (LLM)
    RT->>GR: ainvoke(turn, context=LLMContext{deadline})

    GR->>GR: working (slots/cart)
    loop tối đa recursion_limit
        GR->>GR: orchestrator (LLM, native tool calls)
        alt identity
            GR->>T: crm_get_customer (trusted)
            GR->>M: recall profile/episodic/semantic
        else retrieval
            GR->>GR: retrieval → brief (token budget)
        else tools
            GR->>GR: Action Guard: check_tool_call · check_order_quote · order ownership
            GR->>T: catalog / inventory / pricing / order / callback / handoff
            GR->>GR: quote → observe (Result Guard mask CRM)
        end
    end
    GR->>GR: respond — chốt AIMessage sẵn có, KHÔNG gọi LLM thêm
    GR-->>RT: state{final_response, tool_calls, handoff_*}

    RT->>RT: Output Guard: validate_output + grounded_output
    RT->>RT: render_output (vault → giá trị thật)
    RT->>M: _remember(turn) — NGOÀI ngân sách thời gian
    RT-->>CS: AgentResponse{status, reply, tool_calls}
    CS->>CO: refresh → đọc handoff_status từ state
    CS->>DB: finish_message(agent_text=reply)
    CS-->>API: {message, agent_message, status}
    API-->>U: 200
```

Điểm Agent 2 phải nhớ:

- **`turn_id` của agent CHÍNH LÀ `client_message_id` của khách** → idempotency xuyên hai tầng.
- **`conversations.id` CHÍNH LÀ `AgentRequest.session_id`** — không có ID phiên thứ hai.
- Một lượt có thể mất tới **120 giây**.
- `input_mode="text"` được ChatService đặt cứng: *"Typed in the chat box on every channel, a
  simulated hotline call included: chat spelling rules apply, not the ASR number rules."*
- `_remember()` chạy **sau** khi reply đã validate, **ngoài** ngân sách.

## 3. Sơ đồ 3 — ✨ Luồng bàn giao (nay đã hoàn chỉnh)

```mermaid
sequenceDiagram
    autonumber
    participant C as Khách
    participant O as orchestrator
    participant HR as handoff_rules.py
    participant TN as tool node
    participant MCP as commerce MCP
    participant ST as AgentState
    participant CO as Coordinator
    participant DB as handoffs table
    participant S as Nhân viên (workspace)

    C->>O: "cho em gặp nhân viên"
    O->>HR: handoff_verdict(state)
    Note over HR: Chuyển khi: khách yêu cầu gặp người ·<br/>ngoài phạm vi (y tế) · khiếu nại cần thẩm quyền ·<br/>không xác minh được đơn · khách hết kiên nhẫn
    HR-->>O: verdict + reason
    O->>TN: handoff_transfer(brief)
    TN->>TN: host ghi đè customer_phone + customer_name<br/>từ record CRM đã resolve
    TN->>TN: kiểm 9 field bắt buộc → thiếu thì refuse<br/>(handoff_brief_incomplete)
    TN->>TN: _handoff_already_sent? → chặn ticket trùng
    TN->>MCP: handoff.transfer(brief)

    alt ok + có ticket_id
        MCP-->>TN: {ticket_id}
        TN->>ST: handoff_status="queued", ticket_id, brief, turn_id
    else timeout / transport error
        MCP--xTN: lỗi
        TN->>ST: handoff_status="unknown", ticket_id=None
    else refused / brief không hợp lệ
        TN->>ST: (không công bố gì)
    end

    ST->>CO: _consume_notice(state)
    Note over CO: _HandoffNotice validate NGẶT:<br/>queued BẮT BUỘC có ticket + brief khác rỗng
    CO->>DB: start_handoff + settle_handoff
    Note over DB: UNIQUE one_active_handoff (conversation_id)<br/>WHERE status IN (submitting,queued,unknown,accepted)
    CO->>CO: owner_type = "queue" → AI ngừng trả lời

    S->>DB: GET /staff/handoffs?status=queued
    S->>DB: GET /staff/conversations/{id}/context → đọc brief
    S->>DB: POST /staff/handoffs/{id}/accept
    Note over DB: BEGIN IMMEDIATE + compare-and-set<br/>người thứ 2 → 409 handoff_already_assigned
    DB-->>S: owner_type = "staff" → mở ô soạn tin
```

> ✨ **Đây là thay đổi lớn nhất kể từ bản phân tích trước.** Trước đây không có producer nào
> ghi `handoff_status` vào state, nên hàng chờ luôn rỗng. Nay `agent/nodes/tool.py:756` gọi
> `_handoff_notice()` sau mỗi `handoff_transfer`, và `tests/test_handoff_flow.py` phủ luồng này.

## 4. Sơ đồ 4 — Luồng audio offline (tách hoàn toàn khỏi sales graph)

```mermaid
sequenceDiagram
    autonumber
    participant U as UI
    participant MW as SafetyMiddleware
    participant API as POST /perception/audio
    participant AP as AudioPipeline
    participant W as faster-whisper CPU
    participant D as sherpa-onnx diarization
    participant L as LLM (batched extraction)

    U->>MW: multipart{file, metadata}
    Note over MW: limit = json_max_bytes + upload_max_bytes<br/>vượt → 413 request_too_large
    MW->>API: replayed body
    API->>API: AudioMetadata.model_validate_json<br/>recording_id qua safe_source_id
    API->>API: form phải ĐÚNG {file, metadata}, mỗi cái 1 phần
    API->>AP: process() trong asyncio.timeout(audio_timeout)
    AP->>W: decode + transcribe
    AP->>AP: corrections (regex phát âm sản phẩm)
    AP->>D: diarize + align
    AP->>AP: postprocess / ITN nghiệp vụ
    AP->>L: extraction theo batch (extraction_batch_size=12)
    AP-->>API: AudioProcessingResult{response, hypothesis}
    API-->>U: AudioResponse — CHỈ .response (PII-safe)

    rect rgb(255, 235, 235)
    Note over AP,L: KHÔNG chạy sales graph · KHÔNG gọi commerce tool<br/>KHÔNG ghi memory khách · ASRHypothesis KHÔNG qua HTTP
    end
```

## 5. Sơ đồ 5 — ✨ Vòng cải tiến C.5 (Exemplar Bank)

```mermaid
graph LR
    subgraph gen["Sinh đề xuất — offline, qua CLI hoặc /improvement/c5-demo"]
        RUN["run_c5_eval.py<br/>chạy scene"] --> TR["full.jsonl + report.json"]
        TR --> FB["cli feedback ingest<br/>→ feedback_events"]
        FB --> PR["cli proposal generate<br/>LLM rút ví dụ, che PII<br/>→ proposals (pending)"]
    end

    subgraph review["Duyệt — người thật"]
        PR --> RV{"approve / reject"}
        RV -->|approve| EX[("exemplars<br/>UNIQUE content_hash")]
        RV -->|reject| X["rejected"]
    end

    subgraph release["Phát hành — bất biến"]
        EX --> REL[("releases<br/>TRIGGER chặn UPDATE/DELETE")]
        REL --> ACT[("active_release<br/>singleton")]
        ACT --> LOG[("activation_log")]
    end

    ACT -.đọc lúc khởi động.-> RT["AgentRuntime<br/>chèn exemplar vào prompt"]

    classDef new stroke-dasharray: 0, stroke-width:2px
```

Điều kiện để một cuộc gọi thành ứng viên (theo README §5): **chốt đơn thành công có `order_id`
thật** *và* **đạt bộ chấm**. Ví dụ được LLM rút ra, **đã che PII**, rồi mới tới người duyệt.
Agent chỉ dùng exemplar của **release được ghim lúc khởi động** — không hot-reload.

## 6. Sơ đồ 6 — Dependency boundaries

```mermaid
graph LR
    subgraph L1["Tầng HTTP"]
        api["api/"]
    end
    subgraph L2["Tầng vận hành"]
        chat["chat/<br/>CHỈ FastAPI dùng"]
    end
    subgraph L3["Tầng agent"]
        agent["agent/"]
        guard["guardrails/"]
        percep["perception/"]
        ident["identity/"]
    end
    subgraph L4["Tầng năng lực"]
        mem["memory/"]
        rag["rag/"]
        tools["tools/"]
        skills["skills/"]
        catalog["catalog/"]
        llm["llm/"]
        impr["improvement/"]
    end
    subgraph L5["Ngoài process"]
        mcps["mcp_servers/"]
    end
    subgraph LE["Lane đánh giá"]
        evalm["evaluation/"]
        sim["simulator/"]
    end

    api --> chat
    api --> agent
    api --> impr
    api --> audio["audio/"]
    chat --> agent
    agent --> guard
    agent --> percep
    agent --> ident
    agent --> mem
    agent --> rag
    agent --> tools
    agent --> skills
    agent --> llm
    agent --> impr
    audio --> percep
    audio --> guard
    tools -.stdio.-> mcps
    mcps --> mem
    evalm --> agent
    sim --> evalm
    catalog --> agent
```

**Hai ranh giới được code bảo vệ tường minh:**

| Ranh giới | Cơ chế |
|---|---|
| `chat/` chỉ FastAPI dùng; agent & eval không biết tới | docstring + không import ngược |
| Session do chat quản lý **không** gọi được `/agent/message` | `services.chat.manages(session_id)` → **409** |

## 7. Vòng đời, logging, lỗi, ràng buộc runtime

### 7.1. Lifespan (`api/services.py`)

Trong `AsyncExitStack` nên teardown đảo ngược an toàn:

1. Tắt log provider: `litellm.set_verbose=False`, disable 5 logger (`LiteLLM`, `LiteLLM Router`,
   `LiteLLM Proxy`, `httpx`, `httpcore`) — *log provider có thể chứa request data/credential*.
2. `LLMClient(model_config_path)`
3. `LocalRecognizer` → `AudioPipeline` (có `diarization_config` + `extraction_batch_size`)
4. `CommerceMCPClient` cho `commerce` — **đăng ký callback đóng TRƯỚC `__aenter__`**, vì
   discovery có thể lỗi sau khi subprocess đã connect
5. `CommerceMCPClient` cho `rag`
6. **Nếu** `API_MEMORY_DB` → `SqliteMemoryStore` + `migrate()` → **`MemoryServices.with_mem0(store)`** ✨
7. **Nếu** `API_IMPROVEMENT_DB` → `ImprovementStore` → `ImprovementService` ✨
8. `AgentRuntime(…, improvement_service=…)`
9. **Nếu** `API_CHAT_DB` → `ChatStore` + `migrate()` + **`recover_interrupted()`** → `ChatService`

Lỗi ở bất kỳ bước nào → `RuntimeError("Không thể khởi tạo hoặc đóng dịch vụ API…")` với
`raise … from None` để **không** publish credential/provider diagnostics.

### 7.2. Authentication / permission

| Câu hỏi | Trả lời |
|---|---|
| Có authentication? | **KHÔNG.** Không token, cookie, OAuth, API key |
| `staff_id` là gì? | Chuỗi tự khai, chỉ qua `safe_source_id()` + regex `^\S+$` ≤128 ký tự |
| CORS bảo vệ gì? | Không. Validator **từ chối wildcard**, `allow_credentials=False` |
| Phân quyền duy nhất | **Business-level**: chỉ `assigned_staff_id == staff_id` mới gửi tin nhân viên; chỉ khách đã resolve mới đọc order của mình (`order_not_owned`) |
| Memory có gate không? | **Có.** `get_staff_context` chỉ trả memory khi `identity_status == "resolved"` |
| C.5 có gate không? | **Có 2 lớp**: `API_IMPROVEMENT_DB` (503 nếu thiếu) và `API_C5_DEMO_ENABLED` (403 nếu tắt) |

### 7.3. Logging & lộ dữ liệu

| Cơ chế | Chi tiết |
|---|---|
| ASGI access log | **Tắt** — không ghi URL/query do client kiểm soát |
| LangSmith tracing | **Tắt ở API boundary** bằng `tracing_context(enabled=False)` — kể cả khi `.env` bật cho CLI |
| Response header | `Cache-Control: no-store` trên **mọi** response |
| Error body | Luôn `{"error": {"code", "message"}}`, message tiếng Việt cố định |
| Không bao giờ trả ra | token map, raw CRM, graph state, audio bytes, provider diagnostics |

### 7.4. Ràng buộc runtime

| Ràng buộc | Con số |
|---|---|
| Worker | **1** (hard-coded) |
| Ngân sách lượt agent / audio | `120.0` s mỗi loại |
| Upload / JSON body | 10 MiB / 64 KiB |
| Audio tối đa | 1800 s decoded |
| Nội dung tin | 1–16.000 ký tự |
| Page size | ≤100 (messages, conversations, handoffs) |
| SSE heartbeat / poll nội bộ | 15 s / 0,5 s |
| C.5 demo mỗi bước | timeout **300 s**, 4 bước, có lock `c5_demo_running` |
| Checkpoint | **RAM, mất khi restart** |

### 7.5. Xử lý bất đồng bộ

| Có | Không có |
|---|---|
| `asyncio.Lock` theo `session_id` và `conversation_id` | **Không** job queue / Celery / Redis |
| `receipt` 3 trạng thái để UI poll | **Không** endpoint `GET /jobs/{id}` |
| `recover_interrupted()` khi startup | **Không** retry tự động cho lượt agent |
| `SyncOutbox` + `BatchWorker` cho Mem0 | Outbox đó **không** phục vụ HTTP request |
| `app.state.c5_demo_running` chặn chạy song song | — |

### 7.6. External services

| Service | Vai trò | Credential (tên biến) |
|---|---|---|
| OpenAI | LLM primary | `OPENAI_API_KEY` |
| **Gemini** ✨ | LLM fallback đang route | `GEMINI_API_KEY` |
| DeepSeek | Fallback cũ, **không route** | `DEEPSEEK_API_KEY` |
| LangSmith | Tracing CLI/eval; **tắt** ở API | `LANGSMITH_API_KEY` |
| Hugging Face | Tải model RAG (revision pin) | — |
| Mem0 | Semantic memory, optional | — |
| **Không có** | payment, CRM thật, SMS/ZNS, email, telephony/SIP | — |

---

# PHẦN B — KIẾN TRÚC WEBSITE (⚠️ PROPOSED — CHƯA TỒN TẠI)

## 8. Sơ đồ 7 — Website integration (PROPOSED)

```mermaid
graph TB
    subgraph browser["Browser"]
        CW["/chat<br/>Customer space"]
        WW["/workspace<br/>Staff space"]
        RW["/recordings"]
        IW["/insights"]
        PW["/insights/proposals<br/>P1 · C.5"]
    end

    subgraph spa["Web app — PROPOSED · React 18 + TS + Vite"]
        QC["TanStack Query<br/>cache + polling"]
        SSE["EventSource<br/>Last-Event-ID resume"]
        IDM["Idempotency manager<br/>client_message_id bền ở localStorage"]
        API2["Typed client<br/>sinh từ /openapi.json + Zod"]
    end

    subgraph edge["Edge — PROPOSED, bắt buộc nếu không localhost"]
        PX["Reverse proxy<br/>TLS + auth + rate limit<br/>THAY THẾ cho auth đang thiếu"]
    end

    subgraph existing["FastAPI — EXISTING, KHÔNG SỬA"]
        E1["POST /agent/message"]
        E2["POST /perception/audio"]
        E3["12 chat routes + SSE"]
        E4["5 improvement routes"]
    end

    subgraph adapters["Adapter mới — PROPOSED, chỉ nếu cần"]
        A1["GET /healthz"]
        A2["GET /conversations/{id}/brief"]
    end

    subgraph blocked["KHÔNG expose — BLOCKED"]
        B1["commerce MCP qua HTTP"]
        B2["memory MCP qua HTTP"]
        B3["run_eval / run_simulator trigger"]
    end

    CW --> QC
    WW --> QC
    RW --> API2
    IW --> API2
    PW --> API2
    WW --> SSE
    CW --> SSE
    QC --> API2
    IDM --> API2
    API2 --> PX
    SSE --> PX
    PX --> E1 & E2 & E3 & E4
    PX -.->|phase 2| A1 & A2

    classDef prop stroke-dasharray: 4 4
    classDef bad fill:#ffe0e0,stroke:#c00
    class CW,WW,RW,IW,PW,QC,SSE,IDM,API2,PX,A1,A2 prop
    class B1,B2,B3 bad
```

**Nguyên tắc:**

1. **Adapter, không rewrite.** Website là client HTTP thuần. `apps/contact_center/client.py`
   (265 dòng) là bản tham chiếu đầy đủ — port sang TypeScript, đừng viết lại.
2. **Không thêm backend mới trong P0.** 17 endpoint EXISTING đủ cho 4 trang P0 + tab C.5.
3. **Reverse proxy bắt buộc nếu không localhost** — đây là nơi bù cho việc thiếu auth.
4. **Ba thứ tuyệt đối không expose:** commerce MCP (không kiểm owner phía server), memory MCP
   (không authenticate caller), trigger `run_eval`/`run_simulator` (tốn LLM thật).

## 9. Sơ đồ 8 — User journeys ưu tiên cao (PROPOSED)

```mermaid
graph TD
    START(["Người dùng mở website"]) --> ROLE{"Vai"}

    ROLE -->|Khách| J1

    subgraph J1["J1 · Khách được tư vấn và tiếp nối — P0"]
        J1a["Chọn kênh + ngày nghiệp vụ<br/>+ identifier tuỳ chọn"] --> J1b["POST /conversations"]
        J1b --> J1c["Nhắn tin · gửi client_message_id"]
        J1c --> J1d{"receipt?"}
        J1d -->|completed| J1e["Thấy reply AI"]
        J1d -->|processing 202| J1f["'đang xử lý' · KHÔNG tạo ID mới"]
        J1f -->|SSE| J1e
        J1d -->|failed 502| J1g["Lỗi an toàn · tin khách VẪN được lưu"]
        J1e --> J1h["Kết thúc phiên → POST /close"]
        J1h --> J1i["Liên hệ lần 2 cùng identifier<br/>→ agent tiếp nối, không hỏi lại"]
    end

    ROLE -->|Nhân viên| J2

    subgraph J2["J2 · Giám sát và tiếp nhận — P0 · nay chạy thật"]
        J2a["GET /conversations?owner_type=&status="] --> J2b["Chọn phiên"]
        J2b --> J2c["GET /staff/conversations/{id}/context"]
        J2c --> J2d{"handoff_status"}
        J2d -->|none| J2e["Chỉ quan sát"]
        J2d -->|queued| J2f["Đọc brief → POST /accept"]
        J2d -->|unknown| J2g["Cảnh báo ticket chưa chắc chắn"]
        J2f --> J2h["owner_type=staff → mở ô soạn"]
        J2h --> J2i["POST /staff/…/messages"]
        J2i --> J2j["Xác nhận → POST /close"]
    end

    ROLE -->|Nhân viên| J3

    subgraph J3["J3 · Ghi âm offline — P0"]
        J3a["File ≤10 MiB + metadata"] --> J3b["POST /perception/audio"]
        J3b --> J3c["5 tab: transcript · lượt thoại<br/>ITN · entity · uncertainties"]
    end

    ROLE -->|Trình diễn| J4

    subgraph J4["J4 · Bằng chứng & vận hành — P0"]
        J4a["4 thẻ từ GET /conversations?limit=100"] --> J4b["Upload report BTC ≤2 MiB"]
        J4b --> J4c["Bảng whitelist RQR/CCR/TSR/HR + Δ"]
        J4c --> J4d["Mô hình năng lực: giả định sửa được"]
    end

    ROLE -->|Người duyệt| J5

    subgraph J5["J5 · Duyệt proposal C.5 — P1"]
        J5a["GET /improvement/status"] --> J5b["GET /improvement/proposals?status=pending"]
        J5b --> J5c["Đọc draft + rationale + feedback"]
        J5c --> J5d["POST /proposals/{id}/review<br/>approve | reject + lý do"]
    end

    J1i -.->|cùng conversation_id| J2b
    J2h -.->|hai vai nhìn cùng hội thoại| J1e

    classDef p0 stroke-dasharray: 4 4
    class J1,J2,J3,J4,J5 p0
```

> ✨ **J2 nay chạy thật end-to-end.** Ở bản phân tích trước, nhánh `queued` không bao giờ
> xảy ra vì thiếu producer. Nay agent tự công bố case khi `handoff_transfer` thành công.
