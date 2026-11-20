# 02 — Stage reducer: module thuần + test (chưa nối vào graph)

Thiết kế: mục 18.5 (18.5.1–18.5.3, 18.5.8). Song song được với các plan 02 khác.
Branch: `refactor/02-stage-reducer`.

## Mục tiêu

Viết `agent/stage.py`: hàm **tất định**, không gọi LLM, không I/O, tính stage và flag từ state. Plan này **chỉ** tạo module
và test. **Không** sửa graph, prompt hay runtime (việc đó ở plan 05). Vì vậy plan này không đổi hành vi hệ thống.

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `agent/contracts.py:24` | `Stage = Literal["S1", "S2", "S3", "S4", "S5", "S6", "H1"]` — dùng lại kiểu này |
| `agent/state.py:185` | `AgentState.stage: Stage` — hiện chỉ được gán `"S1"` (`runtime.py:157,220`), không ai đọc |
| `agent/turn_kind.py:172` `classify_turn(state)` | Trả `{"kind", "order_intent", "returning", "callback_intent", "handoff"}`. `kind` ∈ `continuation, opening_returning, decision, acknowledgement, closing, deferral, objection, question, statement` |
| `agent/turn_kind.py` regex | `_DEFERRAL`, `_OBJECTION`, `_CLOSING`, `_CALLBACK_INTENT`; hàm `has_order_intent`, `revokes_order`, `affirms`, `is_confirmation_prompt`, `current_customer_message`, `previous_agent_reply`, `is_first_turn_of_call` |
| **Lưu ý** | `classify_turn` xét `acknowledgement` **trước** `closing`, nên "ok cảm ơn em nhé" ra `acknowledgement`. Reducer phải tự kiểm `_CLOSING` |
| `skills/selector.py` regex | `_STATUS_QUERY`, `_WITHDRAWAL`, `_EXISTING_ORDER`, `_CHANGE_REQUEST`, `_ORDER_REQUEST` |
| `agent/working.py` | `is_rejection(text)`, `normalise(text)` |
| `agent/handoff_rules.py` | `handoff_verdict(state)["verdict"]` ∈ `required / allowed / forbidden` |
| Danh mục sản phẩm (catalog) | `gia-dung/may-loc-khong-khi`, `thoi-trang/giay`, `thoi-trang/ao-khoac`, `me-be`, `gia-dung/...` (lấy qua `catalog.search.default_search().products`) |
| Key bộ nhớ | `memory/keys.py`: có `room_area_m2`, `size`, `blocker`, `product_advised`, `objection`… |

## File được tạo

| File | Việc |
|---|---|
| `agent/stage.py` (mới) | Kiểu dữ liệu, tín hiệu, bảng luật, hàm reducer |
| `tests/test_stage_reducer.py` (mới) | Test bảng luật, quy tắc ổn định, và ví dụ đầu cuối 18.5.8 |

## Thiết kế module

```python
"""Sales stage tất định (thiết kế 18.5). Không gọi LLM, không I/O. Stage là gợi ý, không phải quyền."""
from dataclasses import dataclass, field, replace
from typing import Literal
from ecommerce_callcenter_agent.agent.contracts import Stage

Flag = Literal["khach_quay_lai", "doi_kenh", "can_xac_minh", "mau_thuan", "doi_nhu_cau",
               "phan_doi_gia", "doi_thu", "hoi_nguoi_nha", "can_nhac", "gia_km_doi",
               "thieu_thong_tin", "don_chua_ro", "het_kien_nhan"]

#: Slot tối thiểu để rời S2, theo tiền tố danh mục catalog. Không có trong bảng → chỉ cần biết sản phẩm/danh mục.
MIN_SLOTS: dict[str, tuple[str, ...]] = {
    "gia-dung/may-loc-khong-khi": ("room_area_m2",),
    "thoi-trang/giay": ("size",),
    "thoi-trang/ao-khoac": ("size",),
}

@dataclass(frozen=True)
class StageSignals:
    first_turn: bool                 # lượt đầu của phiên
    continuation: bool               # lượt trusted continuation (không có lời khách)
    returning_with_journey: bool     # khách quay lại và Brief có việc dang dở
    resume_hint: Stage | None        # stage suy từ Brief (xem signals_from_state)
    identity_status: str
    turn_kind: str                   # từ classify_turn
    order_intent: bool               # classify_turn["order_intent"]
    order_revoked: bool              # revokes_order(text)
    affirms_after_confirm_prompt: bool  # affirms(text) và is_confirmation_prompt(previous_agent_reply)
    rejection: bool                  # is_rejection(text) hoặc _WITHDRAWAL
    deferral_kind: Literal["hoi_nguoi_nha", "can_nhac"] | None
    objection_kind: Literal["phan_doi_gia", "doi_thu"] | None
    closing: bool                    # _CLOSING khớp (tự kiểm, không dựa vào kind)
    handoff_verdict: str             # required / allowed / forbidden
    post_sale: bool                  # _STATUS_QUERY, _CHANGE_REQUEST, hoặc _EXISTING_ORDER
    need_changed: bool               # danh mục khác danh mục đang bàn, hoặc slot vừa bị thay giá trị
    has_min_slots: bool
    product_or_price_asked: bool     # có entity sku/product_name hoặc khách hỏi giá/tồn kho
    impatient: bool                  # khách phàn nàn bị hỏi lại / bực bội

@dataclass(frozen=True)
class StageDecision:
    stage: Stage
    flags: frozenset[str] = frozenset()
    resume_stage: Stage | None = None
    rule: str = "init"               # mã luật đã khớp, ví dụ "R04_order_intent"
    reason: str = ""

INITIAL = StageDecision(stage="S1")

def next_stage_pre(prev: StageDecision, s: StageSignals) -> StageDecision: ...
def next_stage_post(current: StageDecision, tool_events: list[dict]) -> StageDecision: ...
def signals_from_state(state: dict, *, continuation: bool = False) -> StageSignals: ...
def stage_hint_line(decision: StageDecision) -> str: ...   # dòng tiếng Việt cho prompt (plan 05 dùng)
```

## Bảng luật `next_stage_pre` (xét theo thứ tự, luật đầu tiên khớp thắng)

| Mã | Điều kiện | Kết quả |
|---|---|---|
| R00 | `s.continuation` | Giữ nguyên `prev` |
| R01 | `handoff_verdict == "required"` | `H1`, `resume_stage = prev.stage` nếu `prev.stage != "H1"` |
| R02 | `post_sale` | `H1`, `resume_stage = prev.stage` (trừ khi prev là H1) |
| R03 | `closing` và **không** `order_intent` | `S6` |
| R04 | `order_intent` và không `order_revoked` | `S5`; gỡ `hoi_nguoi_nha`, `can_nhac`, `phan_doi_gia`, `doi_thu` |
| R05 | `prev.stage == "S5"` và `affirms_after_confirm_prompt` | `S5`, `reason = "ready_to_create"` |
| R06 | `deferral_kind` | `S4`, thêm flag `deferral_kind` |
| R07 | `rejection` hoặc (`order_revoked` và `prev.stage == "S5"`) | `S4`, `reason = "tu_choi"`; gỡ flag phản đối |
| R08 | `objection_kind` | Giữ `prev.stage` nếu là `S3`/`S4`, ngược lại `S3`; thêm flag `objection_kind` |
| R09 | `need_changed` và `prev.stage` thuộc `S3/S4/S5` | `S2`, flag `doi_nhu_cau` |
| R10 | `prev.stage` thuộc `S1/S2` và (`has_min_slots` hoặc `product_or_price_asked`) | `S3` |
| R11 | `first_turn` và `returning_with_journey` | `S1`, `resume_stage = s.resume_hint`, flag `khach_quay_lai` |
| R12 | `first_turn` (khách mới) | `S2` (sau S1) |
| R13 | Còn lại | Giữ nguyên `prev` |

**Quy tắc ổn định**, áp **sau** khi chọn luật (thiết kế 18.5.3):

1. `turn_kind` ∈ `question`, `acknowledgement` và luật khớp là R09/R10/R12 → bỏ chuyển, giữ `prev` (`rule = "STABLE_question"`).
   Không áp cho R01–R08.
2. Không lùi từ `S5` về `S2`/`S3` trừ R07/R09.
3. Rời `H1` (R03–R12 khớp khi `prev.stage == "H1"`): nếu luật cho kết quả `S1`/`S2`/`S3` hoặc giữ nguyên (R13) mà `prev.resume_stage` có giá trị
   thì dùng `prev.resume_stage`, rồi xóa `resume_stage`.
4. Flag `het_kien_nhan`: bật khi `s.impatient`, giữ tới hết phiên.

Từ `S1` sang stage dang dở: lượt đầu vào R11 (giữ `S1` + `resume_stage`). Lượt thứ hai, nếu không luật R01–R10 nào khớp,
thì chuyển sang `prev.resume_stage` (`rule = "R11b_resume"`).

## `next_stage_post` (sau loop)

`tool_events` = các tool đã chạy **trong lượt này**, mỗi phần tử `{"name", "ok"}`
(plan 05 lấy từ `checkout.tool_events(state)` lọc theo `turn_id`; ở plan này chỉ nhận list).

| Điều kiện | Kết quả |
|---|---|
| `order_create` ok | `S6`, `reason = "order_created"` |
| `order_create` lỗi / không rõ | `H1`, flag `don_chua_ro`, `resume_stage = "S5"` |
| `schedule_callback` ok và stage là `S4` | Giữ `S4`, `reason = "callback_scheduled"` |
| `handoff_transfer` ok | `H1`, `reason = "handed_off"` |
| Còn lại | Không đổi |

## `signals_from_state(state)`

- `text = current_customer_message(state)`, `flat = normalise(text)`, `kind = classify_turn(state, continuation=continuation)`.
- `first_turn = is_first_turn_of_call(state)` (đã có trong `turn_kind.py`).
- `deferral_kind`: `_DEFERRAL` khớp và có cụm `hoi (vo|chong|nguoi nha|gia dinh|ong xa|ba xa)` → `hoi_nguoi_nha`; chỉ `_DEFERRAL` khớp → `can_nhac`.
- `objection_kind`: `_OBJECTION` khớp; có `ben kia|cho khac|re hon|so sanh` → `doi_thu`, còn lại → `phan_doi_gia`.
- `post_sale`: `_STATUS_QUERY`, `_CHANGE_REQUEST` hoặc `_EXISTING_ORDER` của `skills/selector.py` khớp **và không** `_WITHDRAWAL` khớp.
  Import các regex này từ selector; **không** sửa selector ở plan này.
- `has_min_slots`: danh mục đang bàn (entity `category`, hoặc danh mục của SKU trong `state["perception"]`/`state["cart"]`/`working_slots`)
  khớp tiền tố trong `MIN_SLOTS` và mọi slot yêu cầu có trong `state["working_slots"]` **hoặc** trong `must_not_ask` của Brief
  (`state["retrieval_context"]` — tìm nơi Brief lưu bằng `grep -n "must_not_ask" src/ecommerce_callcenter_agent/agent/brief.py`).
  Danh mục không có trong bảng → `True` khi đã biết danh mục hoặc SKU.
- `returning_with_journey` và `resume_hint`: đọc Brief đã dựng. Không có Brief → `False/None`. Có Brief:
  - có blocker còn mở loại hỏi người nhà/cân nhắc → `S4`
  - có sản phẩm đã tư vấn + giá đã báo → `S4`
  - chỉ có sản phẩm đã tư vấn → `S3`
  - có đơn đang xử lý và khách nhắc tới đơn → để R02 lo (H1)
- `impatient`: regex trên `flat`: `hoi (lai|hoai|mai)|noi roi|da noi|bao nhieu lan|met qua|lam on nhanh`.
- Mọi lỗi đọc state → dùng giá trị trung tính (`False`/`None`). **Hàm không bao giờ raise.**

`stage_hint_line(decision)` trả một dòng như `"Giai đoạn: S4 — khách đang cân nhắc (hỏi người nhà)."`, lấy mô tả từ dict
`STAGE_LABELS` và `FLAG_LABELS` khai báo trong module.

## Test (`tests/test_stage_reducer.py`)

1. **Mỗi luật một test** (R00–R13): dựng `StageSignals` trực tiếp (thêm helper `signals(**overrides)` với mặc định trung tính),
   gọi `next_stage_pre`, assert `stage`, `rule`, `flags`.
2. **Quy tắc ổn định:**
   - S5 + `turn_kind="question"` + `product_or_price_asked=True` → giữ S5.
   - S5 + `order_revoked=True` → S4 (R07).
   - H1 với `resume_stage="S4"` + câu thường → S4.
   - "ok em" (`turn_kind="acknowledgement"`): ở S3 → giữ S3; ở S5 với `affirms_after_confirm_prompt=True` → S5 `ready_to_create`.
3. **`next_stage_post`**: 5 dòng của bảng.
4. **Ví dụ đầu cuối 18.5.8**: dựng chuỗi `StageSignals` cho 7 lượt cuộc 1 và 4 lượt cuộc 2, chạy reducer nối tiếp, assert dãy stage
   đúng như bảng trong thiết kế (cuộc 1: S2, S3, S3, S3+phan_doi_gia, S4+hoi_nguoi_nha, S4, S6; cuộc 2: S1(resume S4), S5, S5, S5→S6 sau post).
5. **`signals_from_state`** với 3 state thật (dựng message bằng `HumanMessage`/`AIMessage` có `additional_kwargs={"turn_id": ...}`):
   - "để chị hỏi ông xã đã" → `deferral_kind == "hoi_nguoi_nha"`.
   - "ok cảm ơn em nhé" → `closing is True` (dù `turn_kind == "acknowledgement"`).
   - "đơn hôm trước giao chưa em" → `post_sale is True`.
6. State hỏng (thiếu khóa) → `signals_from_state` không raise.

```
uv run python -m unittest tests.test_stage_reducer
uv run python -m unittest discover -s tests
```

## Tiêu chí hoàn thành

- [x] `agent/stage.py` không import gì từ `agent/nodes/*`, `agent/runtime.py`, `llm/*` (có test `IsolationTests`).
- [x] Test xanh (`tests/test_stage_reducer.py`: 52 test); ví dụ đầu cuối 18.5.8 đúng từng lượt ở mức reducer, và cuộc 1 cũng đúng qua runtime thật (`tests/test_stage_wiring.py`).
- [x] Không file nào khác bị sửa (ở plan này: chỉ `agent/stage.py` và test).
