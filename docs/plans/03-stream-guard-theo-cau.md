# 03 — Stream lời đáp + guard theo câu (bản đơn giản)

Thiết kế: mục 18.2. Cần mọi plan 02 đã merge (đặc biệt `02-prompt-caching` vì cùng sửa `orchestrator.py`).
Branch: `refactor/03-stream`.

## Mục tiêu

- Câu đầu tiên tới khách sớm (mục tiêu TTFT p95 ≤ 3 s) thay vì đợi cả lượt.
- Mỗi câu qua guard **trước khi** gửi. Hành vi theo hai giai đoạn:
  - **A** (chưa gửi câu nào): câu đầu lỗi thì hủy stream, viết lại toàn bộ như hiện tại.
  - **B** (đã gửi ít nhất 1 câu): câu lỗi thì dừng, thêm câu an toàn, không gọi lại LLM.
- Bật/tắt bằng biến môi trường `SUDO_STREAM` (mặc định **tắt**), để chạy A/B.
- `AgentRuntime.run()` giữ nguyên hành vi cho mọi caller cũ. Thêm `run_stream()` mới.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `agent/nodes/orchestrator.py:237-244` | `acompletion(...)` không stream; `if not isinstance(response, ModelResponse): raise TypeError("...không streaming.")` |
| `orchestrator.py:253-296` | Kiểm bản nháp: `grounded_output`, `unsupported_claims`→`retry_feedback`, handoff `REQUIRED_RETRY`/`FOLLOWUP_RETRY`, `redundant_questions`→`ask_retry_feedback`, `_INTERNAL`→`INTERNAL_RETRY_PROMPT`; có lỗi thì gọi LLM viết lại 1 lần |
| `orchestrator.py:297-323` | Nhánh tool call |
| `orchestrator.py:324-334` | Trả `final_update(state, context, content, reason)` → `AIMessage(content=...)` |
| `agent/nodes/respond.py: finalize_reply` | `strip_internal_notes` → `strip_unsent_transfer_claim` → `validate_output(normalize_style(...))` → `drop_unsupported` → `apply_persona` → `scrub_internal` |
| `agent/runtime.py:323` | `result = await self.graph.ainvoke(turn, config=config, context=context)` |
| `agent/runtime.py:342-347` | `validate_output` → `render_output(trust.vault, reply)` → `_remember(result)` |
| `llm/client.py: acompletion` | Trả nguyên `CustomStreamWrapper` khi `stream=True`; chỉ ghi usage cho `ModelResponse` |
| `chat/service.py:118` | `response = await self.runtime.run(AgentRequest(...))` rồi `store.finish_message(..., agent_text=response.reply)` |
| `chat/store.py:128` `_event_add(conversation_id, event_type, data)` | Ghi event; SSE `GET /conversations/{id}/events` đọc và đẩy ra client mỗi 0.5 s |
| `evaluation/runner.py:470-498` | Đo `total_ms` quanh `runtime.run`, ghi `ttft_ms = total_ms` (comment ghi rõ vì không có stream) |
| `agent/turn_kind.py:213` `sentences(text)` | Cắt câu đơn giản, dùng lại được làm tham khảo |

## File được sửa / tạo

| File | Việc |
|---|---|
| `agent/streaming.py` (mới) | Cờ bật/tắt, bộ cắt câu, guard theo câu, câu an toàn, `render_sentence` |
| `agent/nodes/orchestrator.py` | Nhánh stream ở lần gọi LLM |
| `agent/nodes/respond.py` | Bỏ qua `finalize_reply` khi message đã stream |
| `agent/runtime.py` | `_run_turn(..., emit=None)`, `run_stream()`, sự kiện `reply_ready` |
| `chat/service.py` | Dùng `run_stream`, ghi event `message_delta` |
| `chat/store.py` | Hàm public `add_event(...)` gọi `_event_add` (nếu chưa có hàm public) |
| `evaluation/runner.py` | Đo `ttft_ms` theo câu đầu khi stream bật; ghi `ttft_gen_ms` vào file audit |
| `tests/test_streaming_splitter.py`, `tests/test_streaming_guard.py`, `tests/test_runtime_stream.py` (mới) | Test |

## Các bước

### Bước 1 — `agent/streaming.py`

```python
"""Stream lời đáp theo câu, mỗi câu qua guard trước khi gửi (thiết kế 18.2)."""
import os, re

STREAM_ENV = "SUDO_STREAM"
def enabled() -> bool:
    return (os.environ.get(STREAM_ENV) or "").strip().lower() in ("1", "on", "true")

FIRST_HOLD_CHARS = 60      # giai đoạn A: giữ tới hết câu 1, hoặc tối thiểu 60 ký tự
MAX_SENTENCE_CHARS = 200   # câu dài hơn thì cắt ở dấu phẩy gần nhất
```

**`class SentenceSplitter`**
- `feed(text: str) -> list[str]`: thêm token, trả các câu **đã hoàn chỉnh**.
- `flush() -> str | None`: phần còn lại khi stream kết thúc.
- Ranh giới câu: `.`, `!`, `?`, `…`, `\n`, khi ký tự **kế tiếp** là khoảng trắng hoặc hết chuỗi.
  Phải đợi thấy ký tự kế tiếp mới cắt, vì token có thể dừng ngay sau dấu chấm.
- **Không** cắt khi:
  - dấu `.`/`,` nằm giữa hai chữ số (`4.890.000`, `2.5`);
  - ngay trước dấu chấm là viết tắt trong danh sách `_ABBREV = ("TP", "Q", "P", "v.v", "Tp", "St", "Mr", "Ms")`;
  - dấu chấm nằm trong mã có gạch nối (`SKU-AP-X.`) mà ký tự sau là chữ thường hoặc số;
  - dấu chấm thuộc URL (`http`, `www.`).
- Câu dài hơn `MAX_SENTENCE_CHARS` mà chưa có dấu kết thúc → cắt tại dấu phẩy cuối cùng trong đoạn đó.

**`SAFE_LINES`**
```python
SAFE_LINES = {
    "price_claim":  "Dạ phần giá em kiểm tra lại chính xác rồi báo mình ngay ạ.",
    "policy_claim": "Dạ phần chính sách này em xác nhận lại rồi báo mình ạ.",
    "state_claim":  "Dạ em đang xác minh lại thông tin này ạ.",
    "ask":          None,   # bỏ câu, không thay
    "internal":     None,
}
```

**`def check_sentence(sentence: str, state: dict) -> str | None`** — trả loại lỗi hoặc `None`, xét theo thứ tự:
1. `grounded_output(sentence, state) != sentence` → `"state_claim"` (import từ `guardrails.output`).
2. `drop_unsupported(sentence, state)` (từ `agent.verifier`) trả `missing` khác rỗng → `"price_claim"` nếu claim là tiền/%,
   ngược lại `"policy_claim"`. Đọc `agent/verifier.py` để biết `missing` chứa gì và phân loại cho đúng.
3. `redundant_questions(sentence, state)` khác rỗng → `"ask"`.
4. `_INTERNAL.search(sentence)` (từ `agent.persona`) → `"internal"`.

**`def render_sentence(sentence: str, state: dict) -> str`** — áp các bước định dạng của `finalize_reply` cho **một câu**:
`strip_internal_notes` → `normalize_style` → `apply_persona` → `scrub_internal`. Import `normalize_style` từ `agent/nodes/respond.py`.
Nếu import vòng thì chuyển `normalize_style` sang `agent/streaming.py` và cho `respond.py` import ngược lại.

**`def stream_allowed(state: dict, context) -> bool`** — trả `False` (dùng đường cũ) khi:
`not enabled()`, hoặc `context.final_continuation`, hoặc
`classify_turn(state)["handoff"]["verdict"] == "required"` và chưa `handoff_sent(state)`. Ca bắt buộc chuyển máy cần cơ chế
viết lại bắt buộc của đường cũ cho tới khi có plan 06.

### Bước 2 — Nhánh stream trong `orchestrator.py`

Thay khối gọi LLM (dòng ~237-252) bằng:

```python
if stream_allowed(state, context):
    response, delivered = await _stream_completion(state, context, messages, kwargs)
else:
    response, delivered = await _plain_completion(context, messages, kwargs), None   # code cũ, gồm cả lần gọi lại khi rỗng
```

`delivered` là `None` (không gửi câu nào), hoặc `StreamOutcome(text: str, cut: str | None)` khi đã gửi ít nhất 1 câu.

**`async def _stream_completion(state, context, messages, kwargs)`**
1. `writer = get_stream_writer()` (`from langgraph.config import get_stream_writer`).
2. `stream = await context.client.acompletion(model=..., messages=..., stream=True, stream_options={"include_usage": True}, **kwargs)`.
3. Lặp `async for chunk in stream`, giữ `chunks.append(chunk)`:
   - `delta = chunk.choices[0].delta` (có thể không có `choices` ở chunk usage cuối; bỏ qua).
   - `delta.tool_calls` khác rỗng ⇒ `mode = "tools"`: từ đây không gửi gì, chỉ gom chunk.
   - `delta.content` và `mode != "tools"`: gửi vào `splitter.feed(...)`. Ở chunk content đầu tiên gọi
     `writer({"type": "first_token"})` một lần.
   - Với mỗi câu hoàn chỉnh:
     - **Giai đoạn A** (`sent == []`): gom câu vào `held` tới khi `len(" ".join(held)) >= FIRST_HOLD_CHARS` hoặc có ≥ 1 câu.
       Kiểm từng câu trong `held` bằng `check_sentence`. Có lỗi ⇒ `mode = "rewrite"`, ngừng gửi, gom nốt stream.
       Không lỗi ⇒ gửi từng câu: `writer({"type": "sentence", "text": render_sentence(s, state)})`, thêm vào `sent`.
     - **Giai đoạn B** (`sent` khác rỗng, `mode == "stream"`): `kind = check_sentence(s, state)`. `None` ⇒ gửi.
       Có lỗi ⇒ `cut = kind`; nếu `SAFE_LINES[kind]` khác `None` thì gửi câu an toàn và thêm vào `sent`; `mode = "cut"`;
       ngừng gửi, gom nốt stream (**không** gửi câu nào sau đó).
4. Hết stream: `tail = splitter.flush()`; xử lý `tail` như một câu theo đúng giai đoạn hiện tại.
5. `response = litellm.stream_chunk_builder(chunks, messages=messages)` → `ModelResponse` đầy đủ (gồm `tool_calls`, `usage`).
   Gọi `METER.record(response)` (`from ecommerce_callcenter_agent.llm.usage import METER`), vì client không ghi usage cho stream.
6. Trả `(response, StreamOutcome(" ".join(sent), cut) if sent else None)`.

**Sau khi có `response`, nối vào logic cũ:**
- `delivered is None` (mode `tools` hoặc `rewrite`, hoặc stream tắt): chạy **nguyên code cũ** từ dòng `message = response.choices[0].message`
  (gồm cả nhánh rỗng → gọi lại, kiểm bản nháp → viết lại, nhánh tool call). Không đổi gì.
- `delivered` khác `None`: **bỏ qua** khối kiểm bản nháp và viết lại (dòng 254-296), vì từng câu đã được kiểm. Trả:
  ```python
  update = final_update(state, context, delivered.text, "final")
  update["messages"][0].additional_kwargs.update(streamed=True, stream_cut=delivered.cut)
  return update
  ```

### Bước 3 — `respond.py`

Trong `respond_node`, nếu `message.additional_kwargs.get("streamed")`:
`final = message.content` (đã là đúng những câu khách nhận), **không** gọi `finalize_reply`.
`verified_claims` vẫn tính bằng `verified_keys(final, state)`. Còn lại giữ nguyên.

### Bước 4 — Runtime

1. Đổi chữ ký: `async def _run_turn(self, request, fingerprint, *, continuation=False, emit=None)`.
2. Thay dòng 323:
   ```python
   if emit is None:
       result = await self.graph.ainvoke(turn, config=config, context=context)   # đường cũ, không đổi
   else:
       result = None
       async for mode, chunk in self.graph.astream(turn, config=config, context=context,
                                                   stream_mode=["custom", "values"]):
           if mode == "custom":
               event = dict(chunk)
               if event.get("type") == "sentence":
                   event["text"] = render_output(trust.vault, event["text"])
               await emit(event)
           else:
               result = chunk
   ```
   Kiểm với LangGraph bản đang dùng (`uv run python -c "import langgraph, importlib.metadata as m; print(m.version('langgraph'))"`)
   rằng `astream` nhận `context=` và `stream_mode` dạng list trả về tuple `(mode, chunk)`. Nếu khác thì làm theo tài liệu của bản đó.
3. Ngay sau `reply = render_output(trust.vault, reply)` (dòng ~343), **trước** `_remember`:
   `if emit is not None: await emit({"type": "reply_ready", "reply": reply})`.
4. Hàm mới:
   ```python
   async def run_stream(self, request: AgentRequest):
       """Như run(), nhưng yield {"type": "first_token"|"sentence"|"reply_ready"|"final", ...}. Event "final" chứa AgentResponse."""
   ```
   Hiện thực bằng `asyncio.Queue`: tạo task chạy `prepare_request` + giữ `self._session_locks` + `_run_turn(..., emit=queue.put)`,
   cuối task `put({"type": "final", "response": response})`; generator `yield` từ queue tới khi gặp `final`. Task lỗi thì re-raise trong generator.
5. `run()` **không đổi**.

### Bước 5 — Chat

1. `chat/store.py`: nếu chưa có hàm public ghi event, thêm `def add_event(self, conversation_id, event_type, data)` gọi `_event_add`
   trong transaction như các chỗ khác trong file đang làm (đọc `_event_add` và một caller của nó để làm đúng).
2. `chat/service.py: send_message`: thay `await self.runtime.run(...)` bằng:
   ```python
   response = None
   async for event in self.runtime.run_stream(AgentRequest(...)):
       if event["type"] == "sentence":
           self.store.add_event(conversation_id, "message_delta",
                                {"message_id": message["id"], "text": event["text"]})
       elif event["type"] == "final":
           response = event["response"]
   ```
   Phần sau giữ nguyên. Text trong event đã được `render_output`, đúng như `agent_text` cuối cùng.
3. Frontend (`apps/contact_center/client.py`) **không bắt buộc** sửa trong plan này: client cũ bỏ qua event lạ.
   Ghi chú vào PR là UI chưa hiển thị từng câu.

### Bước 6 — Eval runner

Trong `evaluation/runner.py: _run_turn`, khi **không** phải continuation và `streaming.enabled()`:

```python
first_sentence_ms = first_token_ms = ready_ms = None
async for event in runtime.run_stream(request):
    now = (time.perf_counter_ns() - started) // 1_000_000
    if event["type"] == "first_token" and first_token_ms is None: first_token_ms = now
    elif event["type"] == "sentence" and first_sentence_ms is None: first_sentence_ms = now
    elif event["type"] == "reply_ready": ready_ms = now
    elif event["type"] == "final": response = event["response"]
total_ms = ready_ms if ready_ms is not None else elapsed
ttft_ms = first_sentence_ms if first_sentence_ms is not None else total_ms
```

- `TraceRow(ttft_ms=ttft_ms, total_ms=total_ms, ...)`. Sửa comment cũ cho đúng.
- Ghi `"ttft_gen_ms": first_token_ms` vào dòng `self._audit.write(...)` (file audit nội bộ), **không** thêm vào `TraceRow`.
- Stream tắt thì giữ code cũ.

### Bước 7 — Test

`tests/test_streaming_splitter.py`:
- `"Dạ giá 4.890.000đ ạ. Chị cần thêm gì không?"` theo từng ký tự → đúng 2 câu, không cắt trong số.
- `"Giao tới TP.HCM trong 2 ngày. Dạ."` → không cắt sau `TP.`.
- Câu 250 ký tự không có dấu chấm nhưng có dấu phẩy → cắt ở dấu phẩy, mọi câu ≤ 200.
- Token kết thúc đúng tại dấu chấm (chưa thấy ký tự kế) → chưa trả câu; `flush()` trả phần còn lại.

`tests/test_streaming_guard.py` (dựng state như `tests/test_output_guard.py` và `tests/test_order_claims_need_evidence.py`):
- Câu có giá không có tool result → `"price_claim"`.
- Câu "đơn đã được tạo" không có `order_create` ok → `"state_claim"`.
- Câu hỏi lại slot trong `must_not_ask` → `"ask"`.
- Câu thường → `None`.

`tests/test_runtime_stream.py` — client LLM giả trả **stream** (async iterator các chunk `litellm.ModelResponseStream`/dict tương thích;
xem cách tests hiện có giả `acompletion`, rồi thêm nhánh `stream=True`):
1. Bản nháp 3 câu hợp lệ → `run_stream` yield ≥ 3 `sentence`, rồi `reply_ready`, rồi `final`;
   `final.response.reply == " ".join(các câu)`.
2. Câu 1 có giá không nguồn → không có event `sentence` nào trước lần viết lại; client nhận đúng 2 lần gọi (đường cũ).
3. Câu 2 có giá không nguồn → khách nhận câu 1 + câu an toàn giá; **không** có câu 3; client chỉ được gọi 1 lần.
4. Model trả `tool_calls` khi stream → không có `sentence`; nhánh tool chạy như cũ.
5. `SUDO_STREAM` tắt → `run()` cho kết quả giống hệt trước plan (so với test hiện có trong `tests/test_agent_loop.py`).

```
uv run python -m unittest tests.test_streaming_splitter tests.test_streaming_guard tests.test_runtime_stream
uv run python -m unittest discover -s tests
```

### Bước 8 — Cổng chặn eval

Chạy cổng chặn (README mục 7) **hai lần**: `SUDO_STREAM=0` (phải giống vòng 0) và `SUDO_STREAM=1`.
Trên PowerShell: `$env:SUDO_STREAM = "1"` trước lệnh.

Bảng PR: RQR/CCR/TSR/HR, TTFT p50/p95, Total p95, tỷ lệ lượt viết lại ở giai đoạn A, tỷ lệ lượt bị cắt ở giai đoạn B.
Hai tỷ lệ cuối đếm từ `stream_cut` trong state hoặc thêm `capture_trace.record("stream", ...)` trong `_stream_completion`.

## Tiêu chí hoàn thành

- [ ] `SUDO_STREAM=0`: không đổi hành vi (test cũ + eval giống vòng 0). *(test cũ đã xanh, `run()` không đổi, có test chạy cờ tắt; còn thiếu eval giống vòng 0: cần OpenAI)*
- [ ] `SUDO_STREAM=1`: TTFT p95 ≤ 3 s trên bộ BTC (bỏ 3 lượt đầu); RQR/CCR/TSR/HR không tụt. *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*
- [x] `agent_text` trong trace đúng bằng nội dung đã gửi khách (test: `final.reply` == các câu `sentence` nối lại; chat: `agent_message` == các `message_delta` nối lại). Chưa chạy qua eval runner với stream bật.

## Rủi ro

- **Nhân viên tiếp quản giữa lúc đang stream:** câu đã gửi không rút lại được. Runtime vẫn kiểm `owner_decision` sau graph như cũ.
  Ghi vào PR như một hạn chế đã biết.
- **`stream_chunk_builder`** có thể khác nhau theo bản LiteLLM. Nếu không dựng lại được `tool_calls`, dùng cách khác:
  gom `delta.tool_calls` theo `index` thành list `{"id", "function": {"name", "arguments"}}`, rồi dựng `ModelResponse` bằng tay.
