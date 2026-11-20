# 02 — W2: tóm tắt episode và outcome bằng template khi đóng phiên

Thiết kế: mục 8 (W2), mục 14.2-E. Song song được với các plan 02 khác.
Branch: `refactor/02-w2-template`.

## Vấn đề

`close_session` được gọi ở 3 nơi (`agent/runtime.py:458`, `chat/coordinator.py:133`, `evaluation/runner.py:650`), nhưng **không ai
truyền `summary_text` hay `outcome`**. Hệ quả:
- episode đóng với `summary_state = NONE`;
- `_advance_journey_on_outcome` (`agent/memory.py:1059`) thoát sớm vì `outcome is None`, nên journey không bao giờ tiến
  (`hen_goi_lai`, `chot_don`…).

## Mục tiêu

Khi đóng phiên, dựng **tóm tắt và outcome bằng code** (không gọi LLM) từ state của phiên, rồi truyền vào `close_session`.
Ví dụ tóm tắt: `Cuộc 12/03: tư vấn AirPure X, báo 4.890.000đ, khách hẹn hỏi chồng, hẹn gọi lại 15/03 20:00.`

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `agent/memory.py:1029` `close_session(state, services, *, summary_text=None, outcome=None, ...)` | Gọi `engine.episodes.close(..., summary_text=summary_text, outcome=outcome, ...)` rồi `_advance_journey_on_outcome` |
| `memory/models.py:153` `EpisodeOutcome` | `hen_goi_lai`, `chot_don`, `tu_choi`, `chuyen_may`, `khac` (cố định theo schema Call Brief của BTC) |
| `agent/checkout.py:47` `tool_events(state)` | Mọi tool call của phiên kèm kết quả: `{"name", "args", "turn_id", "ok", "data", "error"}` |
| `agent/turn_kind.py` | `_DEFERRAL`, `is_rejection` (qua `agent/working.py`) |
| State | `messages` (lịch sử phiên), `call_date`, `pending_items`, `perception` (chỉ của lượt cuối), `cart`, `quote_snapshot` |

## File được sửa / tạo

| File | Việc |
|---|---|
| `memory/episode_summary.py` (mới) | `summarize_session(state) -> SessionSummary` thuần |
| `agent/memory.py` | Chỉ hàm `close_session`: nếu caller không truyền `summary_text`/`outcome` thì tự dựng |
| `tests/test_episode_summary.py` (mới) | Test |

**Không** sửa 3 caller. Tự dựng bên trong `close_session` nên cả 3 chỗ đều được hưởng.

## Các bước

### Bước 1 — `memory/episode_summary.py`

```python
"""W2 (thiết kế mục 8): tóm tắt phiên bằng template từ dữ liệu có cấu trúc. Không LLM, tất định."""
from dataclasses import dataclass
from ecommerce_callcenter_agent.memory.models import EpisodeOutcome

@dataclass(frozen=True)
class SessionSummary:
    outcome: EpisodeOutcome
    text: str
    facts: dict          # để test và trace: products, quoted, callback_at, order_id, blocker, handed_off

def summarize_session(state: dict) -> SessionSummary: ...
```

Thu thập (dùng `tool_events(state)`, chỉ lấy event `ok`):

| Thông tin | Lấy từ |
|---|---|
| `products` | Tên sản phẩm trong `data` của `pricing_get_quote` / `pricing_quote_order` / `catalog_search` (kiểm field thật bằng một ToolMessage mẫu trong test hiện có, ví dụ `tests/test_checkout.py`) |
| `quoted` | `(sku/tên, giá cuối VND)` từ `pricing_get_quote` / `pricing_quote_order` thành công |
| `order_id` | `order_create` ok → `data["order_id"]` |
| `callback_at` | `schedule_callback` ok → `args["callback_at"]` |
| `handed_off` | `handoff_transfer` ok |
| `blocker` | Có `HumanMessage` nào khớp `_DEFERRAL` (`agent/turn_kind.py`) → `"hỏi người nhà"` nếu khớp cụm `hoi (vo|chong|nguoi nha|ong xa|ba xa|gia dinh)`, ngược lại `"cân nhắc thêm"` |
| `declined` | `HumanMessage` cuối có `is_rejection` đúng |

**Outcome** (xét theo thứ tự):
1. `order_id` → `CHOT_DON`
2. `handed_off` → `CHUYEN_MAY`
3. `callback_at` hoặc `blocker` → `HEN_GOI_LAI`
4. `declined` → `TU_CHOI`
5. còn lại → `KHAC`

**Template** (tiếng Việt, các phần rỗng thì bỏ, nối bằng `", "`):

```
"Cuộc {dd/mm}: " + ", ".join([
  "tư vấn {sp1}[, {sp2}]",              # tối đa 2 sản phẩm
  "báo {giá}đ" (định dạng 4.890.000),   # giá của sản phẩm đầu
  "đã chốt đơn {order_id}",
  "khách hẹn {blocker}",
  "hẹn gọi lại {callback_at hiển thị dd/mm HH:MM}",
  "đã chuyển nhân viên",
  "khách từ chối",
]) + "."
```

- Ngày lấy từ `state["call_date"]`.
- **Không đưa PII** vào text (không SĐT, địa chỉ, tên khách). Gọi `guardrails.pii.safe_text(text)`; lỗi thì fallback
  `f"Cuộc {dd/mm}: {outcome}."`.
- Giới hạn 300 ký tự.

### Bước 2 — Gọi trong `close_session`

Trong `agent/memory.py: close_session`, ngay **trước** `engine.episodes.close(...)` (sau khi chắc chắn `episode is not None`):

```python
if summary_text is None or outcome is None:
    from ecommerce_callcenter_agent.memory.episode_summary import summarize_session
    try:
        summary = summarize_session(state)
    except Exception:            # W2 không bao giờ được làm hỏng việc đóng phiên
        summary = None
    if summary is not None:
        summary_text = summary_text if summary_text is not None else summary.text
        outcome = outcome if outcome is not None else summary.outcome
```

Kiểm `engine.episodes.close` chấp nhận `summary_text` có giá trị (đọc `memory/episode.py:93`). Nếu nó đòi thêm tham số
(ví dụ `summary_source`) thì truyền `"template"`; nếu model `Episode` chưa có trường đó thì **không** thêm cột ở plan này, ghi vào PR.

### Bước 3 — Test (`tests/test_episode_summary.py`)

Dựng `state` có `messages` gồm `HumanMessage`, `AIMessage(tool_calls=[...])`, `ToolMessage(content=json.dumps({"ok": True, "data": {...}}))`.
Xem `tests/test_checkout.py` để copy cách dựng cặp tool call/ToolMessage mà `tool_events` đọc được.

1. Có `pricing_get_quote` ok + câu "để chị hỏi chồng" + `schedule_callback` ok → outcome `HEN_GOI_LAI`; text chứa tên sản phẩm,
   `4.890.000đ`, `hỏi người nhà`, `hẹn gọi lại`.
2. Có `order_create` ok → `CHOT_DON`, text chứa mã đơn.
3. `handoff_transfer` ok → `CHUYEN_MAY`.
4. Câu cuối "thôi chị không mua đâu" → `TU_CHOI`.
5. Không có gì → `KHAC`, text `"Cuộc dd/mm: ..."` hợp lệ.
6. Tool lỗi (`ok: false`) không được tính.
7. Text không chứa SĐT dù messages có SĐT.
8. `close_session` với store thật trong thư mục tạm (xem `tests/memory/` để biết cách dựng `MemoryServices` + `SqliteMemoryStore`):
   sau khi đóng, episode có `summary_text` khác rỗng và journey được tiến theo outcome.

```
uv run python -m unittest tests.test_episode_summary
uv run python -m unittest discover -s tests
```

Cổng chặn eval trên bộ BTC (README mục 7): CCR có thể **tăng** nhờ journey có `pending_action`. RQR/TSR/HR không được tụt.

## Tiêu chí hoàn thành

- [x] Test xanh (`tests/test_episode_summary.py`: 15 test, gồm test với store SQLite thật; `unittest discover` (`PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2317 test, chỉ còn 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), không lỗi mới). Bộ test từng bắt được một lỗi của plan này (summary ngắn hơn 20 ký tự làm `close` raise), đã sửa.
- [ ] Sau eval, mở một file `<scenario>.sqlite3` trong thư mục `.run/`: bảng episode có `summary_text` và `outcome` khác rỗng. *(chưa làm trên eval thật; test với store thật đã xác nhận episode có `summary_text` và journey tiến theo outcome)*
- [ ] Không tụt chỉ số. *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*
