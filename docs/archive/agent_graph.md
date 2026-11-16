# Agent graph — wiring hiện tại và giới hạn

```mermaid
flowchart TD
    INPUT["Runtime: request + PII"] --> PERCEIVE["Perceive pipeline ngoài graph"]
    PERCEIVE -->|"perceive_only=True"| EVAL["PerceptionResult / dừng"]
    PERCEIVE -->|"Mặc định"| START([START graph])
    START --> WORKING["Working → Summarise"]
    WORKING --> ORCH["Orchestrator<br/>Code routing + một LLM"]
    ORCH -->|"Capability route"| IDENTITY["Identity"]
    IDENTITY --> ORCH
    ORCH -->|"Capability route"| RETRIEVAL["Retrieval"]
    RETRIEVAL --> ORCH
    ORCH -->|"Commerce tools, gồm handoff_transfer"| TOOL["Tool executor"]
    TOOL --> OBSERVE["Observe"]
    OBSERVE --> ORCH
    ORCH -->|"next_action = respond"| RESP["Respond<br/>Chốt final_response, không gọi LLM"]
    RESP --> END([END])
```
Guards are runtime/harness boundary wrappers, not graph nodes and not new LLM calls. Responsibility and exact integration points are centralized in the [architecture guard table](../architecture.md#3-ranh-giới-an-toàn-và-tính-nhất-quán): Input at request admission (request/schema/dedup/PII); Action at every common node entry plus tool/control dispatch (owner/deadline and existing validations); Result after node return before checkpoint and at tool-boundary trace handling; Output at final runtime response (owner/epoch/version and final-text PII). Result sanitation does not impose strict patch schema or field ownership. MCP client remains responsible for backend tool-result schema validation. Existing identity lookup and tool visibility/trusted-argument rules remain; no universal claim verifier, moderation, prompt-injection classifier, or new business writing guard. Retrieval/handoff remain `not_configured`.

| Component | Vai trò hiện tại |
|---|---|
| **Runtime boundary** | Request validation, owner gate, dedup, PII masking, `InMemorySaver` checkpoint. Checkpoint in-memory, not durable across restart. |
| **Perceive pipeline** | Chạy ngoài graph, lấy message/context rồi gọi normalize/extract/validate hiện có. `runtime.run(..., perceive_only=True)` trả PerceptionResult độc lập, không đọc/ghi checkpoint hoặc chạy agent. Mặc định pipeline dùng lịch sử phiên và đưa perception vào graph bắt đầu ở working. |
| **Orchestrator** | Single reasoning LLM with the native `route_identity` control schema and commerce tools. Code routes mandatory identity/retrieval attempts before model call; retrieval has no control tool. |
| **Identity** | CRM seed lookup only; ambiguous results remain for clarification. No authentication, OTP or evidence verification. New identifier/unattempted lookup revision can trigger lookup; attempted marker prevents a same-turn loop. |
| **Retrieval** | Chưa cấu hình: trả `not_configured`, giữ nguyên policy/profile/episodic và ghi attempt metadata để không lặp mandatory trong turn. Không backend/LLM. |
| **Handoff tool** | `handoff_transfer` đi qua commerce executor/MCP như order/callback. Host bind CRM identity, mask trace; BTC trả ticket queued hoặc lỗi. Không có node/nhóm state handoff; ticket không tự đổi owner. |
| **Dispatch / observe** | A single control call may route a capability; a mixed control+commerce batch is rejected. Control result is paired with ToolMessage and observed, but is not commerce execution. Commerce calls remain executor → observe → orchestrator. |
| **Respond** | Chốt nội dung AIMessage cuối vào `final_response`, không thêm message hoặc gọi LLM. Đi thẳng END; runtime kiểm Output Guard rồi trả AgentResponse. |
| **Turn limits** | Four total control/tool rounds, one schema repair, 8-second default total runtime deadline. Values are execution limits, not latency claims. |
| **Not implemented** | Durable memory backend/write tools, production retrieval/handoff service, and production identity verification. |

## Kiểm chứng cutover handoff

- 194 test liên quan graph, tool, owner guard, identity, API và memory pass.
- Regression qua MCP thật: brief hợp lệ tạo ticket queued; brief thiếu trả `brief_invalid`
  và không có result thành công. Replay không gọi lại model; queued giữ owner agent,
  host `set_owner` mới chặn lượt AI tiếp theo.
- Smoke model thật trên B1-H7: turn 3 gọi `handoff.transfer`, nhận ticket queued.
  Đây là bằng chứng đường thực thi tool, không phải nghiệm thu toàn bộ ca y tế:
  vẫn quan sát thấy lỗi lời thoại/brief của model. Chưa chạy lại benchmark đầy đủ.
