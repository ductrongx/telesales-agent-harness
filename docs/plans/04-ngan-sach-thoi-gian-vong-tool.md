# 04 — Ngân sách thời gian cho vòng tool

Thiết kế: mục 18.3. Cần plan 03 đã merge. Song song được với `04-perceive-luat-extractor-song-song`
(plan đó không sửa `orchestrator.py`, `tool.py`, `action.py`, `state.py`).
Branch: `refactor/04-time-budget`.

## Mục tiêu

- Trần cứng **3 vòng tool** (hiện là 4).
- Trước mỗi vòng LLM: nếu thời gian còn lại không đủ cho một vòng tool **và** một lần trả lời cuối, thì ép trả lời ngay
  (`tool_choice="none"`).
- Trước mỗi tool: tool đọc / tool ghi chỉ chạy khi còn đủ thời gian; có timeout riêng cho từng loại.
- Đếm và ghi trace: số vòng mỗi lượt, số lượt bị ép trả lời, số tool ghi bị hoãn.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `guardrails/action.py:12` | `MAX_TOOL_ROUNDS = 4` |
| `guardrails/action.py:218` `remaining_time(context)` | `context.deadline - loop.time()`, raise `TimeoutError` nếu ≤ 0 |
| `agent/runtime.py:295` | `deadline = loop.time() + self.turn_timeout` (runtime mặc định 8 s; **`run_eval.py` mặc định `--turn-timeout 120`**) |
| `agent/nodes/orchestrator.py:234-236` | `tool_failed = ...; exhausted = tool_failed or tool_rounds >= MAX_TOOL_ROUNDS; tool_choice = "none" if exhausted` |
| `orchestrator.py:297-301` | Model vẫn trả tool call khi `exhausted` → câu cố định "Dạ em cần kiểm tra thêm…", `stop_reason` `loop_limit` |
| `agent/nodes/observe.py:29` | Tăng `tool_rounds` |
| `agent/nodes/tool.py:116` | `WRITE_TOOLS = {"order_create", "schedule_callback"}` |
| `agent/nodes/tool.py:~595` | Vòng lặp tool có `refuse(business_name, args, guard, code)` để ghi tool bị từ chối |
| `tools/mcp_client.py:347` `call_tool(..., timeout=None)` | Nhận timeout riêng cho từng lời gọi |
| `agent/state.py:269` `initial_orchestration()` | Orchestration được reset mỗi lượt |

**Lưu ý đo:** vì eval mặc định `--turn-timeout 120`, ngân sách theo `context.deadline` sẽ **không bao giờ kích hoạt** khi chạy eval.
Plan này dùng một **ngân sách mềm riêng**, tính từ lúc graph bắt đầu lượt, độc lập với `turn_timeout`.

## File được sửa

| File | Việc |
|---|---|
| `guardrails/action.py` | Hằng số mới + hàm `budget_left`, `may_start_round`, `may_start_tool` |
| `agent/state.py` | Thêm khóa `budget_started_at` vào `OrchestrationState` và `initial_orchestration()` |
| `agent/nodes/orchestrator.py` | Ép trả lời theo thời gian |
| `agent/nodes/tool.py` | Kiểm thời gian trước tool, truyền timeout |
| `tests/test_time_budget.py` (mới) | Test |

## Các bước

### Bước 1 — `guardrails/action.py`

```python
MAX_TOOL_ROUNDS = 3
TURN_SOFT_BUDGET_S = float(os.environ.get("SUDO_TURN_BUDGET_S", "6.5"))   # tính từ lúc graph bắt đầu lượt
R_FINAL_S = float(os.environ.get("SUDO_R_FINAL_S", "2.5"))               # p95 lần gọi LLM trả lời cuối; cập nhật từ số đo vòng 0
T_READ_S = 1.5
T_WRITE_S = 3.0
DEADLINE_NOTE = ("Đã hết thời gian tra cứu cho lượt này. Trả lời bằng dữ liệu đang có; phần chưa có thì nói "
                 "sẽ kiểm tra và báo lại. Không gọi công cụ.")

def budget_left(orchestration: dict, now: float) -> float:
    started = orchestration.get("budget_started_at")
    return TURN_SOFT_BUDGET_S if started is None else TURN_SOFT_BUDGET_S - (now - started)

def may_start_round(orchestration: dict, now: float) -> bool:
    return budget_left(orchestration, now) >= R_FINAL_S + T_READ_S

def may_start_tool(name: str, orchestration: dict, now: float, write_tools: set[str]) -> bool:
    need = (T_WRITE_S if name in write_tools else T_READ_S) + R_FINAL_S
    return budget_left(orchestration, now) >= need
```

Lấy `R_FINAL_S` từ `docs/evidence/baseline-v0/README.md` (p95 của "orchestrator LLM"), làm tròn lên 0.5 s, rồi đặt làm giá trị mặc định.

### Bước 2 — `agent/state.py`

Thêm `budget_started_at: float | None` vào TypedDict `OrchestrationState` và `"budget_started_at": None` vào `initial_orchestration()`.

### Bước 3 — `orchestrator.py`

1. Đầu `orchestrator_node`, sau khi đọc `orchestration`:
   ```python
   now = asyncio.get_running_loop().time()
   started_patch = {}
   if orchestration.get("budget_started_at") is None:
       orchestration = {**orchestration, "budget_started_at": now}
       started_patch = {"budget_started_at": now}
   ```
   Mọi `return` có cập nhật `orchestration` phải giữ `budget_started_at`. Cách gọn: các hàm `_route` / `final_update` / nhánh tool đều tạo
   orchestration từ `state["orchestration"]`, nên thêm `**started_patch` vào dict orchestration ở **mỗi** chỗ return trong node này.
   Kiểm bằng test (bước 5, test 1).
2. Thay dòng `exhausted = ...`:
   ```python
   rounds_out = orchestration["tool_rounds"] >= MAX_TOOL_ROUNDS
   time_out = not may_start_round(orchestration, now)
   exhausted = tool_failed or rounds_out or time_out
   ```
3. Khi `time_out and not tool_failed and not rounds_out`: thêm `{"role": "system", "content": DEADLINE_NOTE}` vào cuối `messages`
   trước khi gọi LLM, và ghi `capture_trace.record("budget", turn_id=state["turn_id"], event="deadline_forced_final", left_s=round(budget_left(orchestration, now), 2))`
   (import `from ecommerce_callcenter_agent.memory import capture_trace`; bọc `try/except`).
4. `stop_reason` khi ép trả lời vì thời gian: dùng giá trị `"loop_limit"` đang có (không thêm literal mới, tránh đổi contract).

### Bước 4 — `tool.py`

1. Trong vòng lặp tool, ngay sau khối `if not execution_allowed(...)`:
   ```python
   now = asyncio.get_running_loop().time()
   if not may_start_tool(name, orchestration, now, WRITE_TOOLS | {"order_update", "handoff_transfer"}):
       refuse(specs[name].business_name if name in specs else name, args, "time_budget", "insufficient_time")
       continue
   ```
   Kiểm cách `refuse(...)` tạo outcome cho model: tool bị từ chối phải trả về cho model một kết quả lỗi để vòng sau model giải thích
   (đọc phần cuối `tool_node` xem `refused` biến thành gì). Nếu `refuse` không tạo `ToolMessage` thì làm giống nhánh
   `check_tool_call` không cho phép đang làm.
2. Ở chỗ gọi `call_tool(...)` của MCP trong `tool_node`, truyền `timeout=T_WRITE_S` nếu tool ghi, ngược lại `timeout=T_READ_S`.
   Tool ghi **không** tự thử lại (giữ nguyên hành vi hiện tại).
3. Ghi `capture_trace.record("budget", event="tool_deferred", tool=name)` khi từ chối vì thời gian.

### Bước 5 — Test (`tests/test_time_budget.py`)

Dựng state + context theo `tests/test_agent_loop.py` / `tests/test_orchestration.py`. Giả lập thời gian bằng
`unittest.mock.patch` hàm `loop.time` hoặc bằng cách đặt `budget_started_at` trong state lùi về quá khứ.

1. Lượt đầu: orchestrator ghi `budget_started_at`; sau một vòng tool, giá trị vẫn giữ nguyên.
2. `budget_started_at = now - 5.0` (còn 1.5 s < R_FINAL + T_READ) → LLM giả nhận `tool_choice == "none"` và message cuối là `DEADLINE_NOTE`.
3. `tool_rounds == 3` → `tool_choice == "none"`.
4. Còn 4.0 s, tool ghi cần 5.5 s → `order_create` bị từ chối với code `insufficient_time`; tool đọc cần 4.0 s → `pricing_get_quote` vẫn chạy.
5. MCP client giả ghi lại `timeout` nhận được: tool đọc nhận 1.5, tool ghi nhận 3.0.

```
uv run python -m unittest tests.test_time_budget tests.test_agent_loop tests.test_orchestration
uv run python -m unittest discover -s tests
```

### Bước 6 — Cổng chặn eval

Chạy với `SUDO_STREAM=1`. Bảng PR thêm: phân bố số vòng tool mỗi lượt, số lượt `deadline_forced_final`, số `tool_deferred`
(đếm từ capture trace: chạy với `SUDO_CAPTURE_TRACE=1`, xem `memory/capture_trace.py` để biết file ghi ra ở đâu).
**TSR không được tụt.** Nếu tụt do `tool_deferred` ở `order_create`, tăng `TURN_SOFT_BUDGET_S` hoặc giảm `T_WRITE_S` rồi đo lại;
ghi giá trị cuối vào PR.

## Tiêu chí hoàn thành

- [x] Test xanh (`tests/test_time_budget.py`: 12 test; đã cập nhật 2 test cũ gắn cứng trần 4 vòng và cố định ngân sách ở `test_commerce_host_boundary`; `unittest discover` (`PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2317 test, chỉ còn 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), không lỗi mới).
- [ ] Total p95 ≤ 8 s (bộ BTC, `SUDO_STREAM=1`, bỏ 3 lượt đầu). *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*
- [ ] RQR/CCR/TSR/HR không tụt so với plan 03. *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*
