# 04 — Perceive bằng luật trước graph + extractor LLM chạy song song

Thiết kế: mục 18.1, 6.4, 6.5. Cần plan 01 (audio đã tách khỏi `perception/`) và plan 03 (có event `reply_ready`) đã merge.
Song song được với `04-ngan-sach-thoi-gian-vong-tool` (plan đó không sửa `runtime.py`, `perception/*`, `agent/memory.py`).
Branch: `refactor/04-perceive-parallel`.

## Mục tiêu

- Bỏ lần gọi LLM perceive **khỏi đường găng**: trước graph chỉ chạy **luật** (vài ms).
- Lần gọi LLM trích xuất (code `extract()` hiện có) chạy **song song** với graph. Kết quả của nó chỉ dùng cho **ghi bộ nhớ (W1)**
  và cho lượt sau.
- Bật/tắt bằng `SUDO_PERCEIVE` = `llm` (mặc định, như cũ) | `parallel` (mới).

## Bối cảnh code hiện tại

| Chỗ | Nội dung |
|---|---|
| `agent/runtime.py:307-322` | Trước graph: `perception = await run_pipeline(...)` (có LLM) rồi `turn.update(check_result({"perception": ...}))` |
| `agent/runtime.py:93-116` | `run(..., perceive_only=True)` cũng gọi `run_pipeline` có LLM (dùng cho eval perception). **Giữ nguyên** |
| `agent/runtime.py:347` | `memory_patch = self._remember(result)` → `agent/memory.py: remember_turn(result, services)` |
| `perception/pipeline.py: run_pipeline / prepare_and_perceive` | Chuẩn hóa (`normalize` / `prepare_audio_text`) rồi `extract(...)` |
| `perception/extract.py: extract()` | Dựng `drafts = _draft_entities(...)` (luật) → gọi LLM → `_checked_result(raw, ..., drafts=drafts)` |
| `perception/extract.py: _checked_result` | Khi `raw` rỗng và có `failure` → chỉ giữ draft (đường "regex fallback") |
| `perception/extract.py: _draft_entities` | Nhánh `if recording_context:` (dòng ~353-367) khớp alias tên sản phẩm trong catalog → entity `sku`. **Chat hiện không có** nhánh này; SKU ở chat do LLM chọn từ `catalog_candidates` |
| `perception/fallback.py` | Luật: SĐT → `phone_ref` (token), tiền, size, màu, thanh toán, ngày… |
| `agent/nodes/orchestrator.py: _identity_needed` | Đọc entity `phone_ref`, `zalo_id_ref`, `fb_id_ref`, `speaker_changed` trong `state["perception"]` |
| `agent/runtime.py:180-183` | Regex `speaker_changed` riêng của runtime (không phụ thuộc LLM) |
| Code đọc `perception.entities` **trong lượt** | `agent/working.py` (slot, giỏ), `agent/checkout.py` (`_latest_entity`, `_focus_product`), `skills/selector.py: _entity_names`, `agent/memory.py: candidates_for_turn` |
| `PerceptionResult.intent` | Không code runtime nào đọc (đã grep: chỉ `improvement/` dùng intent của exemplar, không phải của perception) |

## File được sửa / tạo

| File | Việc |
|---|---|
| `perception/extract.py` | Hàm mới `perceive_rules(...)`; tách helper `_catalog_alias_skus` |
| `perception/pipeline.py` | `run_pipeline(..., mode="llm")` và `prepare_and_perceive(..., mode="llm")` |
| `agent/runtime.py` | Chế độ `parallel`: luật trước graph, tạo task LLM, đợi có hạn ở W1 |
| `agent/memory.py` | `merge_extraction(rule_perception, llm_perception)` |
| `scripts/dev/compare_perceive_modes.py` (mới) | So luật với LLM theo từng key |
| `tests/test_perceive_rules.py`, `tests/test_parallel_extraction.py` (mới) | Test |

## Các bước

### Bước 1 — `perceive_rules` (chỉ luật)

Trong `perception/extract.py`:

1. Tách vòng lặp alias sản phẩm ở nhánh `recording_context` của `_draft_entities` thành hàm:
   ```python
   def _catalog_alias_skus(text: str, turn_id: str) -> list[Entity]:
       """SKU khi tên/alias sản phẩm trong catalog xuất hiện nguyên văn và chỉ ra đúng 1 SKU."""
   ```
   Nhánh `recording_context` gọi lại hàm này (hành vi không đổi).
2. Hàm mới:
   ```python
   def perceive_rules(text: str, cleaned: str, turn_id: str, call_date: str) -> PerceptionResult:
       """Perceive tất định, không gọi model (thiết kế 6.4). Dùng trên đường găng."""
       safe_source_id(turn_id); safe_text(text); safe_text(cleaned)
       candidates = catalog_candidates(cleaned)
       drafts = _draft_entities(text, turn_id, call_date, False, candidates, canonical=cleaned)
       drafts += [e for e in _catalog_alias_skus(text, turn_id)
                  if not any(d.name == "sku" and d.value == e.value for d in drafts)]
       sources = {turn_id: [(text, "customer")]}
       return _checked_result({"intent": "rules", "entities": [], "uncertainties": []}, sources, turn_id, text,
                              call_date, recording_context=False, catalog_candidates=candidates, drafts=drafts)
   ```
   Kiểm: `_checked_result` với `entities: []` và không `failure` phải **không** gắn ghi chú "regex fallback". Đọc lại hàm; nếu nó gắn
   thì truyền thêm cờ hoặc lọc ghi chú đó khỏi `uncertainties` trong `perceive_rules`.

### Bước 2 — `perception/pipeline.py`

- `prepare_and_perceive(..., mode: Literal["llm", "rules"] = "llm")`: `mode == "rules"` thì gọi `perceive_rules(source_text, canonical, source_id, call_date)`
  thay cho `extract(...)`. Bước chuẩn hóa giữ nguyên (chat: `normalize`; audio nói: `prepare_audio_text`).
- `run_pipeline(..., mode="llm")`: truyền `mode` xuống.

### Bước 3 — Runtime chế độ `parallel`

Trong `agent/runtime.py`:

1. Hàm nhỏ: `def _perceive_mode() -> str` đọc `SUDO_PERCEIVE` (`llm` | `parallel`), giá trị lạ → `llm` + log warning.
2. Khối dòng 307-322, khi `_perceive_mode() == "parallel"`:
   ```python
   history = add_messages(state["messages"], turn["messages"])
   extraction = asyncio.create_task(run_pipeline(history, request.turn_id, request.call_date,
       channel=request.channel, spoken=request.spoken(), vault=trust.vault,
       client=context.client, model=self._extract_model(), mode="llm"))
   perception = await run_pipeline(history, ..., mode="rules")
   ```
   Phần còn lại (`turn.update(check_result(...))`) giữ nguyên với `perception` của luật.
   - `self._extract_model()`: đọc `SUDO_EXTRACT_MODEL`, mặc định bằng `context.model`. Đổi sang alias rẻ hơn thì sửa biến môi trường, không sửa code.
   - Task tạo **bên trong** khối `async with asyncio.timeout(self.turn_timeout)`. Phải chắc task **không** bị hủy khi khối timeout đóng:
     tạo task là đủ (timeout chỉ hủy coroutine đang `await`). Thêm `extraction.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)`
     để không có cảnh báo "exception never retrieved".
   - Lượt lỗi hoặc timeout (nhánh `except`) → `extraction.cancel()`.
3. Truyền `extraction` vào W1: đổi `memory_patch = self._remember(result)` thành `memory_patch = await self._remember_async(result, extraction)`.
   ```python
   async def _remember_async(self, result: dict, extraction: asyncio.Task | None) -> dict:
       if extraction is not None:
           wait = float(os.environ.get("SUDO_EXTRACT_WAIT_S", "2.5"))
           try:
               llm_perception = await asyncio.wait_for(asyncio.shield(extraction), timeout=wait)
           except Exception:          # gồm TimeoutError và lỗi model
               llm_perception = None
               capture_trace.record("extraction", turn_id=result.get("turn_id"), status="timeout_or_error")
           if llm_perception is not None:
               merged = merge_extraction(PerceptionResult.model_validate(result["perception"]), llm_perception)
               result = {**result, "perception": merged.model_dump(mode="json")}
       return self._remember(result)
   ```
   - Chế độ `llm` thì `extraction = None`, nên hành vi không đổi.
   - Lệnh `await` này nằm **sau** event `reply_ready` (plan 03), nên khi stream bật TTFT và Total không bị ảnh hưởng.

### Bước 4 — `merge_extraction` trong `agent/memory.py`

```python
def merge_extraction(rules: PerceptionResult, llm: PerceptionResult) -> PerceptionResult:
    """Luật thắng ở entity cứng; LLM bổ sung entity mềm. Thiết kế 6.9(a)."""
```

- `HARD = {"phone_ref", "zalo_id_ref", "fb_id_ref", "budget_vnd", "price_vnd", "qty", "size", "color", "payment", "callback_at", "callback_date", "order_id"}`.
- Kết quả = mọi entity của `rules` + entity của `llm` thỏa:
  - `name not in HARD`, hoặc `name in HARD` nhưng `rules` không có entity nào cùng `name` trong cùng `source_turn_id`;
  - chưa có entity cùng `(name, value, source_text)`.
- `intent` lấy của `llm`; `uncertainties` = hợp của hai bên, bỏ trùng.
- Entity LLM đã qua `_checked_result` (bằng chứng nguyên văn, polarity…) nên không kiểm lại ở đây.

### Bước 5 — So luật với LLM theo key (`scripts/dev/compare_perceive_modes.py`)

- Đọc lời khách từ `dataset/generated/test_set/public/*.json` (mọi `call_*.turns`; mở một file để biết cấu trúc).
- Mỗi câu: chạy `prepare_and_perceive(mode="llm")` và `mode="rules"` (vault mới mỗi câu, `call_date` của call).
- Ghi `runs/perceive-compare/report.json`: theo từng `name` entity → `llm_count`, `rules_count`, `both`,
  `rules_recall_vs_llm = both / llm_count`.
- In bảng ra màn hình. Đặt `--limit N` để chạy thử ít câu.

Ngưỡng: các key **code dùng trong lượt** (`phone_ref`, `sku`, `size`, `color`, `qty`, `budget_vnd`, `room_area_m2`, `payment`)
cần `rules_recall_vs_llm ≥ 0.9`. Key nào thấp hơn: ghi vào PR, kèm 5 câu ví dụ bị luật bỏ sót. **Không** tự viết thêm luật trong plan này
nếu không chắc; quyết định thêm luật để PR review.

### Bước 6 — Test

`tests/test_perceive_rules.py`:
1. Câu chat có SĐT `0912345678` → `perceive_rules` có `phone_ref` dạng token (dựng vault + `mask_input` như `tests/test_perception.py`).
2. "lấy cho chị AirPure X size M màu trắng 2 cái" → có `sku`, `size`, `color`, `qty`, đúng như luật.
3. Không gọi client nào (truyền client giả raise nếu bị gọi; `perceive_rules` không nhận client nên chỉ cần đảm bảo không lỗi).
4. `uncertainties` không chứa "regex fallback".

`tests/test_parallel_extraction.py` (runtime với client LLM giả, theo mẫu `tests/test_agent_loop.py`):
1. `SUDO_PERCEIVE=parallel`: client giả của extractor **ngủ 1 s** rồi trả entity `blocker`. Đo thời gian tới `reply_ready`
   (dùng `run_stream`): không chậm hơn 1 s so với cùng lượt khi extractor trả ngay. Sau `final`, bộ nhớ có fact `blocker`
   (dùng `MemoryServices` thật trên SQLite tạm).
2. Extractor ngủ lâu hơn `SUDO_EXTRACT_WAIT_S` → lượt vẫn completed; fact cứng (giá đã báo, SĐT) vẫn ghi; fact `blocker` không ghi;
   capture trace có `timeout_or_error`.
3. Extractor raise → lượt vẫn completed.
4. `merge_extraction`: rules có `budget_vnd=4500000`, llm có `budget_vnd=5000000` cùng lượt → giữ 4.500.000; llm có `blocker` → được thêm.
5. `SUDO_PERCEIVE` không đặt → số lần gọi client giống trước plan (perceive LLM vẫn chạy trước graph).

```
uv run python -m unittest tests.test_perceive_rules tests.test_parallel_extraction tests.test_perception tests.test_chat_normalize
uv run python -m unittest discover -s tests
```

### Bước 7 — Cổng chặn eval

Chạy với `SUDO_STREAM=1` cho **cả hai** `SUDO_PERCEIVE=llm` và `SUDO_PERCEIVE=parallel`. Bảng PR: 4 chỉ số, TTFT/Total p95,
và bảng recall theo key từ bước 5.

**Chỉ chuyển mặc định sang `parallel`** (đổi giá trị mặc định trong `_perceive_mode`) khi: RQR/CCR/TSR/HR không tụt **và** Total p95 giảm.
Nếu tụt thì giữ mặc định `llm`, merge code với cờ tắt, và ghi rõ key nào gây tụt.

## Tiêu chí hoàn thành

- [x] Test xanh (`test_perceive_rules` 7, `test_parallel_extraction` 12, `test_compare_perceive_modes` 4; `unittest discover` (`PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`): 2317 test, chỉ còn 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), không lỗi mới); `SUDO_PERCEIVE` mặc định (`llm`) không đổi hành vi (có test: mặc định vẫn gọi perceive LLM một lần trước graph).
- [ ] Có `runs/perceive-compare/report.json` và bảng trong PR. *(script `scripts/dev/compare_perceive_modes.py` đã có và test phần tổng hợp; chưa chạy với model thật)*
- [ ] `parallel` giảm Total p95 khoảng 1 lần gọi LLM, chỉ số không tụt (hoặc có giải thích vì sao chưa bật mặc định). *(chưa đo: cần chạy eval thật với OpenAI, tài khoản đang hết credit)*

## Rủi ro

- **SKU ở chat:** LLM đang chọn SKU từ `catalog_candidates` khi khách nói gần đúng tên. Luật chỉ bắt khi alias xuất hiện nguyên văn.
  Lượt bị bỏ sót sẽ chậm thêm 1 vòng (model tự gọi `catalog.search`) chứ không sai. Theo dõi `sku` trong bảng recall.
- **`speaker_changed`** chỉ LLM sinh ra. Runtime đã có regex riêng (`runtime.py:180`), nên phần quan trọng vẫn được giữ.
