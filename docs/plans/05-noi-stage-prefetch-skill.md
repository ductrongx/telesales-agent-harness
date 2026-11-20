# 05 — Nối stage vào graph, prefetch theo stage, chọn skill theo stage

Thiết kế: mục 18.5.4–18.5.6, 6.4. Cần mọi plan 04 đã merge (dùng `agent/stage.py` của plan 02 và 8 skill của plan 02).
Branch: `refactor/05-stage-wiring`.

## Mục tiêu

Ba phần, mỗi phần một cờ để đo riêng:

| Phần | Cờ | Tắt (mặc định) | Bật |
|---|---|---|---|
| Stage | `SUDO_STAGE` = `off` / `shadow` / `active` | Không tính stage | `shadow`: tính + ghi trace, prompt không đổi. `active`: thêm dòng stage + checklist vào data block |
| Skill theo stage | `SUDO_SKILL_RUNTIME` (đã có) | Như hiện tại | `active`: selector chọn 1 trong 9 skill theo stage/flag |
| Prefetch | `SUDO_PREFETCH` = `0` / `1` | Không prefetch | Code gọi trước tool đọc theo stage + lời khách |

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `agent/harness.py: build_graph` | `START → working → orchestrator`; orchestrator rẽ `identity` / `retrieval` / `tools(dispatch)` / `respond` |
| `agent/stage.py` (plan 02) | `signals_from_state`, `next_stage_pre`, `next_stage_post`, `stage_hint_line`, `StageDecision` |
| `agent/state.py` | `stage: Stage` (đã có); `initial_orchestration()` reset mỗi lượt |
| `agent/runtime.py:157,220` | Gán `stage="S1"` lúc tạo phiên và lúc đổi người nói |
| `agent/nodes/orchestrator.py` | Sau `_identity_needed` và `retrieval_needed` mới dựng request và gọi LLM |
| `agent/nodes/dispatch.py` | Message cuối không có control call → trả `{}` → `_after_dispatch` đi tiếp `tool` |
| `agent/nodes/observe.py:29` | Mỗi lần observe tăng `tool_rounds` |
| `agent/request.py: application_data(state, plan)` | Dict thành data block (cuối prompt) |
| `skills/selector.py: select()` | Chỉ chọn `order-completion` (create/modify) |
| `skills/runtime.py: active_context` | Dùng hằng `SKILL_ID`, render bằng `skills/render.py` |
| `skills/render.py` | `_SECTIONS` chỉ biết workflow `create`/`modify`; ngân sách 320 token, quá thì trả `None` |
| `agent/checkout.py: checkout_view(state)` | Có `focus` (sản phẩm đang bàn), `quote` |
| `dataset/btc/schemas/tools.schema.json` | Tham số `pricing.get_quote`, `pricing.quote_order`, `inventory.check` (đọc để biết tên và tham số bắt buộc, ví dụ `on`) |

## File được sửa / tạo

| File | Việc |
|---|---|
| `agent/state.py` | Thêm `stage_flags: list[str]`, `resume_stage: Stage \| None`, `stage_history: list[dict]` (NotRequired); khóa `prefetched` trong orchestration |
| `agent/nodes/stage.py` (mới) | Node `stage_node` (trước loop) |
| `agent/harness.py` | `working → stage → orchestrator` |
| `agent/nodes/respond.py` | Cập nhật stage sau loop (`next_stage_post`) |
| `agent/prefetch.py` (mới) | `prefetch_plan(state) -> list[dict]` thuần |
| `agent/nodes/orchestrator.py` | Phát lời gọi tool prefetch do host tạo |
| `agent/nodes/observe.py` | Không tính vòng prefetch vào `tool_rounds` |
| `agent/request.py` | Thêm khối `stage` vào `application_data` khi `SUDO_STAGE=active` |
| `skills/selector.py` | `select_for_stage(state)` |
| `skills/runtime.py` | Dùng `skill_id` của selection, không dùng hằng `SKILL_ID` |
| `skills/render.py` | Render skill domain (Steps / Do not / Stop when) |
| `tests/test_stage_wiring.py`, `tests/test_prefetch.py`, `tests/skills/test_stage_skill_selection.py` (mới) | Test |

## Các bước

### Bước 1 — State

`agent/state.py`:
- `AgentState`: thêm `stage_flags: NotRequired[list[str]]`, `resume_stage: NotRequired[Stage | None]`, `stage_history: NotRequired[list[dict]]`.
- `OrchestrationState` + `initial_orchestration()`: thêm `"prefetched": False`.

`agent/runtime.py` dòng 220 (`update["stage"] = "S1"`): thêm `update["stage_flags"] = []` và `update["resume_stage"] = None`.
Đây là thay đổi duy nhất ở runtime.

### Bước 2 — Node stage (trước loop)

`agent/nodes/stage.py`:

```python
async def stage_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    mode = stage_mode()                      # đọc SUDO_STAGE: off/shadow/active, lạ → off
    if mode == "off":
        return {}
    context = runtime.context
    prev = StageDecision(stage=state.get("stage") or "S1",
                         flags=frozenset(state.get("stage_flags") or []),
                         resume_stage=state.get("resume_stage"))
    decision = next_stage_pre(prev, signals_from_state(state, continuation=bool(context and context.final_continuation)))
    capture_trace.record("stage", turn_id=state["turn_id"], phase="pre", before=prev.stage,
                         after=decision.stage, rule=decision.rule, flags=sorted(decision.flags))
    return {"stage": decision.stage, "stage_flags": sorted(decision.flags), "resume_stage": decision.resume_stage,
            "stage_history": [*(state.get("stage_history") or []),
                              {"turn_id": state["turn_id"], "phase": "pre", "from": prev.stage,
                               "to": decision.stage, "rule": decision.rule}]}
```

`shadow` và `active` đều cập nhật state (`stage` không ảnh hưởng hành vi trừ khi bước 4–6 đọc nó ở chế độ `active`).
Bọc toàn bộ trong `try/except Exception` → trả `{}` (stage không bao giờ làm hỏng lượt).

`agent/harness.py`: đăng ký `("stage", stage_node)` trong vòng `for name, node in (...)`;
đổi `graph.add_conditional_edges("working", _next_node("orchestrator"))` thành
`graph.add_conditional_edges("working", _next_node("stage"))` và thêm `graph.add_conditional_edges("stage", _next_node("orchestrator"))`.

**Lưu ý:** node `stage` chạy **sau** `working`, nhưng **trước** identity/retrieval (identity/retrieval do orchestrator điều hướng sau đó).
Lượt đầu của khách quay lại vì vậy chưa có Brief khi `stage_node` chạy. Xử lý: trong `orchestrator_node`, ngay **sau** nhánh
`retrieval_needed` (tức Brief vừa nạp xong) và **trước** khi dựng request, nếu `state["stage"] == "S1"` và
`signals_from_state(state).returning_with_journey` mà `state.get("resume_stage")` còn rỗng, thì trả patch đặt `resume_stage`
và flag `khach_quay_lai` (không gọi LLM ở lần vào này; trả thêm `_route(state, None)` để orchestrator chạy lại).
Nếu cách trả patch rồi chạy lại khó làm, thì tính lại `signals_from_state` ngay trong orchestrator và đưa thẳng vào khối stage của request (bước 4).
Chọn một cách và ghi rõ trong PR.

### Bước 3 — Cập nhật sau loop

`agent/nodes/respond.py: respond_node`, trước `return patch`:

```python
if stage_mode() != "off":
    events = [{"name": e["name"], "ok": e["ok"]} for e in tool_events(state) if e.get("turn_id") == state["turn_id"]]
    current = StageDecision(stage=state.get("stage") or "S1", flags=frozenset(state.get("stage_flags") or []),
                            resume_stage=state.get("resume_stage"))
    after = next_stage_post(current, events)
    if after != current:
        patch.update(stage=after.stage, stage_flags=sorted(after.flags), resume_stage=after.resume_stage)
        # ghi thêm stage_history phase "post" và capture_trace như bước 2
```

`tool_events` lấy từ `agent/checkout.py`.

### Bước 4 — Dòng stage trong prompt (`SUDO_STAGE=active`)

`agent/request.py: application_data`: khi `stage_mode() == "active"`, thêm khóa:

```python
data["stage"] = {
    "current": state.get("stage"),
    "hint": stage_hint_line(decision),        # dựng StageDecision từ state như bước 3
    "flags": state.get("stage_flags") or [],
    "checklist": STAGE_CHECKLIST[state.get("stage")],
}
```

`STAGE_CHECKLIST` khai báo trong `agent/stage.py`: mỗi stage một dict `{"do": [...], "dont": [...]}`, chép từ cột "Agent nên làm" và
"Không làm" của bảng thiết kế 18.5.4. Mỗi ý ≤ 120 ký tự, mỗi stage ≤ 4 ý `do` + 3 ý `dont`, viết tiếng Việt, không chứa số liệu.

Data block nằm cuối prompt nên **không** phá prompt cache (plan 02-prompt-caching).

### Bước 5 — Skill theo stage

`skills/selector.py`: thêm

```python
STAGE_SKILL_ORDER = ("handoff", "price-change", "order-completion", "after-sales-support", "callback-scheduling",
                     "objection-handling", "returning-opening", "needs-discovery", "product-advice")

def select_for_stage(state: dict, *, mode: str, versions: dict[str, str]) -> Selection:
```

Điều kiện từng skill (thiết kế 18.5.7, bảng "Danh sách skill"):

| Skill | Điều kiện |
|---|---|
| `handoff` | `classify_turn(state)["handoff"]["verdict"]` là `required`, hoặc `allowed` và stage `H1` |
| `price-change` | flag `gia_km_doi` |
| `order-completion` | gọi `select(state, mode=...)` cũ; trả `workflow` không rỗng → dùng nguyên selection đó |
| `after-sales-support` | stage `H1` và không có workflow `modify` |
| `callback-scheduling` | stage `S4` và flag `hoi_nguoi_nha` hoặc `can_nhac`, hoặc `classify_turn(...)["callback_intent"]` |
| `objection-handling` | flag `phan_doi_gia` hoặc `doi_thu` |
| `returning-opening` | stage `S1` và flag `khach_quay_lai` |
| `needs-discovery` | stage `S2` |
| `product-advice` | stage `S3` |

Duyệt theo `STAGE_SKILL_ORDER`, skill đầu tiên thỏa thắng. Trả `Selection(skill_id=..., workflow="domain" hoặc workflow của order-completion, selection_reason="stage:<stage>:<skill>", ...)`.

`skills/runtime.py`:
- Trong `observe` và `active_context`: nếu `stage_mode() != "off"` thì dùng `select_for_stage`, ngược lại dùng `select` cũ.
- Lấy skill bằng `skills().get(selection.skill_id)` thay cho hằng `SKILL_ID`.

`skills/render.py`:
- `render(skill, workflow, counter)`: nếu `workflow == "domain"` thì giữ preamble + các mục `Steps`, `Do not`, `Stop when`
  (dùng `_split` có sẵn). Vượt `SKILL_BUDGET_TOKENS` thì trả `None` như cũ.

### Bước 6 — Prefetch

`agent/prefetch.py`:

```python
PRICE_ASK = re.compile(r"\b(?:bao nhieu|gia sao|gia bn|nhieu tien|het bao nhieu|con (?:km|khuyen mai)|khuyen mai|giam gia)\b")
STOCK_ASK = re.compile(r"\b(?:con hang|het hang|con khong|co san)\b")

def prefetch_plan(state: dict) -> list[dict]:
    """Lời gọi tool ĐỌC do host tạo trước khi model chạy (thiết kế 6.4). Không bao giờ tạo tool ghi."""
```

Luật (trả `[]` khi `SUDO_PREFETCH != "1"`, hoặc `state["orchestration"]["prefetched"]`, hoặc đang continuation):

| Điều kiện | Lời gọi |
|---|---|
| `PRICE_ASK` hoặc `STOCK_ASK` khớp lời khách (đã `normalise`) **và** biết SKU: entity `sku` lượt này, nếu không có thì `checkout_view(state)["focus"]["sku"]` | `pricing_get_quote(sku, on=call_date)` + `inventory_check(sku, on=call_date)` |
| `state["stage"] == "S5"` và giỏ (`state["cart"]`) có ≥ 1 dòng, chưa có `quote_snapshot` hợp lệ (`agent/working.py: quote_status(state)[0] != "valid"`) | `pricing_quote_order(lines=...)` + `inventory_check` cho từng SKU (tối đa 3) |
| `state["stage"] == "S3"`, biết SKU, lượt này chưa có báo giá cho SKU đó | `pricing_get_quote` + `inventory_check` |

- Tên tool dùng **tên MCP** (`pricing_get_quote`…). Tham số theo `tools.schema.json`. **Không** truyền `customer_phone`
  (host tự chèn ở tool node khi cần).
- Mỗi lời gọi: `{"id": f"call_{uuid4().hex}", "name": ..., "args": {...}}`.

`orchestrator.py`: ngay **sau** nhánh `retrieval_needed` và **trước** `skill_context = ...`:

```python
calls = prefetch_plan(state)
if calls:
    orchestration = {**state["orchestration"], "prefetched": True, "next_action": "tools", "task": None,
                     "step_count": state["orchestration"]["step_count"] + 1}
    return {"orchestration": orchestration, "messages": [AIMessage(content="", tool_calls=calls,
            additional_kwargs={"turn_id": state["turn_id"], "origin": "prefetch",
                               "visibility": "private" if state["identity"]["status"] == "resolved" else "conversation"})]}
```

Đi qua `dispatch → tool → quote → observe → orchestrator` như tool do model gọi, nên mọi guard, trace (`tool_calls`), `quote_snapshot`
và verifier đều nhận kết quả prefetch là nguồn hợp lệ.

`observe.py`: nếu message AI chứa các tool call này (tìm AIMessage cuối có `tool_calls` trong `state["messages"]`) có
`additional_kwargs.get("origin") == "prefetch"` thì **không** tăng `tool_rounds`.

Nhớ giữ `budget_started_at` (plan 04-ngan-sach) trong orchestration của nhánh prefetch.

### Bước 7 — Test

`tests/test_stage_wiring.py`:
1. `SUDO_STAGE=off` → graph không ghi `stage_history`, request giống hệt trước plan.
2. `SUDO_STAGE=shadow` → state có `stage_history`, request **không** có khóa `stage`.
3. `SUDO_STAGE=active` → data block có `stage.current` và `stage.checklist`.
4. Chạy 2 cuộc của ví dụ 18.5.8 qua runtime với LLM giả (trả câu cố định, gọi tool khi được yêu cầu), assert dãy `state["stage"]`
   sau mỗi lượt đúng như bảng thiết kế.
5. `order_create` ok → stage sau lượt là `S6`.

`tests/test_prefetch.py`:
1. "con AirPure X giá sao em" + SKU nhận được → 2 lời gọi đọc; `SUDO_PREFETCH=0` → `[]`.
2. Không bao giờ trả `order_create`, `order_update`, `schedule_callback`, `handoff_transfer`.
3. Đã `prefetched` → `[]`.
4. Qua runtime: lượt hỏi giá có prefetch → LLM giả chỉ được gọi **1 lần**, trace `tool_calls` có `pricing.get_quote`, `tool_rounds == 0`.

`tests/skills/test_stage_skill_selection.py`: mỗi dòng của bảng điều kiện skill → đúng skill; nhiều điều kiện cùng đúng → theo `STAGE_SKILL_ORDER`.

```
uv run python -m unittest tests.test_stage_wiring tests.test_prefetch tests.test_stage_reducer
uv run python -m unittest discover -s tests/skills
uv run python -m unittest discover -s tests
```

### Bước 8 — Cổng chặn eval (đo riêng từng phần)

Tất cả với `SUDO_STREAM=1`, `SUDO_PERCEIVE` theo kết quả plan 04:

| Lần chạy | Cờ |
|---|---|
| A | `SUDO_STAGE=shadow` (phải giống plan 04) |
| B | A + `SUDO_PREFETCH=1` |
| C | B + `SUDO_STAGE=active` |
| D | C + `SUDO_SKILL_RUNTIME=active` |

Thêm vào bảng PR: tỷ lệ lượt chỉ 1 lần gọi LLM (đếm từ `latency_breakdown`), và độ chính xác stage. Để đo độ chính xác, gán tay
stage cho 50 lượt bộ BTC/private vào `docs/evidence/stage-labels.json` (`{"scenario","call","turn","stage"}`), rồi viết
`scripts/dev/stage_accuracy.py` so với `stage_history` lấy từ capture trace.

Chỉ bật mặc định phần nào **không làm tụt** RQR/CCR/TSR/HR. Giá trị mặc định cuối cùng ghi vào `.env.example`.

## Tiêu chí hoàn thành

- [x] Test xanh (`test_stage_wiring` 12, `test_prefetch` 11, `test_stage_skill_selection` 13, `test_stage_accuracy` 2; `unittest discover` (`PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2317 test, chỉ còn 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), không lỗi mới); cờ tắt thì hành vi như trước (có test cho `off`).
- [ ] Độ chính xác stage ≥ 90% trên 50 lượt gán tay. *(cần một người gán 50 lượt vào `docs/evidence/stage-labels.json`; `scripts/dev/stage_accuracy.py` đã sẵn sàng)*
- [ ] Có bảng A/B/C/D trong PR. *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*
