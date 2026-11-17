# Plan triển khai kiến trúc v2: giảm số lời gọi LLM mỗi lượt

> Plan để giao cho model khác thực hiện. Bối cảnh và số đo: `ARCHITECTURE_REVIEW.md`.
> Mục tiêu cuối: Total p95 ≤ 8 s, TTFT p95 ≤ 3 s (BTC), **không làm tụt TSR quá 4 điểm**, HR giá/KM không tăng.
> Hiện tại: Total p95 ≈ 20–21 s, p50 ≈ 10–11 s, TTFT = Total.

---

## 0. Quy tắc bắt buộc (đọc trước khi làm)

1. **Làm đúng thứ tự giai đoạn GĐ0 → GĐ5.** Mỗi giai đoạn có "Cổng" (gate). Không sang giai đoạn sau khi
 cổng chưa qua. Nếu cổng không qua: dừng, ghi lại số đo, báo người dùng; không tự "sửa cho qua".
2. **Mỗi thay đổi hành vi phải có cờ bật/tắt (feature flag)** qua biến môi trường, để chạy A/B và lùi lại
 được. Danh sách cờ ở mục 1. Mặc định của cờ mới là **tắt** cho tới khi cổng của giai đoạn đó qua; khi
 qua mới đổi mặc định sang bật (một commit riêng).
3. **Không sửa** `evals/reference_eval.py` (file chấm của BTC), các file trong `dataset/btc/`, nhãn trong
 `dataset/generated/test_set/**`, và `.env` của người dùng.
4. **Không viết luật theo tên kịch bản** (không có chuỗi `C029`, `Chicco`... trong `src/`). Bộ private là holdout.
5. Phong cách code của repo: docstring giải thích *vì sao*; không thêm comment thừa.
6. Test chạy bằng `unittest` (repo **không** có pytest):
   ```bash
    uv run python -m unittest discover -s tests -t .
   ```

    Trước GĐ0, chụp danh sách lỗi có sẵn làm mốc (hiện có 2 fail + 16 error có sẵn, không phải do plan này):

    Sau mỗi giai đoạn: chạy lại, `comm -13 runs/unit-baseline-fail.txt <mới>` phải **rỗng** (không có lỗi mới).
7. Commit: mỗi bước con một commit, message kiểu `perf(agent): ...`, `feat(eval): ...`, `fix(...)`.
 **Không thêm dòng `Co-Authored-By`** (quy tắc của người dùng). Làm trên nhánh mới
 `feat/architecture-v2` tách từ `main`; không push, không merge nếu người dùng chưa yêu cầu.
8. Đường dẫn dưới đây tính từ gốc repo; `src/.../` viết tắt cho `src/ecommerce_callcenter_agent/`.
 Số dòng chỉ để tham khảo: **tìm theo tên hàm hoặc chuỗi được trích**. Không tìm thấy thì dừng và báo.
9. Máy dev từng hết RAM khi chạy 4 worker cùng lúc với tác vụ khác: chạy eval với `--workers 2`, **không**
 chạy hai eval song song, không chạy eval cùng lúc với bộ unit test.

---

## 1. Cờ (feature flags) dùng trong plan

Đọc bằng `os.environ.get(...)` **tại thời điểm dùng** (không đọc lúc import), để test đổi được bằng
`unittest.mock.patch.dict(os.environ, ...)`. Tạo một module nhỏ để gom:

**File mới `src/.../agent/flags.py`:**

```python
"""Switches for the v2 latency changes, read when used so an A/B run sets them per process."""
import os


def _on(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in {"1", "true", "yes", "on"}


def rewrite_policy() -> str:
    """"all": every guard may ask the model to rewrite (v1). "critical": only guards that need a
    tool (grounding, a required transfer) rewrite; the rest are fixed in place."""
    value = os.environ.get("SUDO_REWRITE_POLICY", "all").strip().lower()
    return value if value in {"all", "critical"} else "all"


def prefetch_enabled() -> bool:
    return _on("SUDO_PREFETCH", "0")


def extract_concurrent() -> bool:
    return _on("SUDO_EXTRACT_CONCURRENT", "0")


def api_warmup_enabled() -> bool:
    return _on("API_WARMUP", "1")
```


| Cờ                           | Giá trị          | Giai đoạn | Mặc định ban đầu          |
| ---------------------------- | ---------------- | --------- | ------------------------- |
| `API_WARMUP`                 | `1`/`0`          | GĐ0       | `1` (an toàn)             |
| `SUDO_REWRITE_POLICY`        | `all`/`critical` | GĐ1       | `all`                     |
| `SUDO_PREFETCH`              | `1`/`0`          | GĐ2       | `0`                       |
| `SUDO_EXTRACT_CONCURRENT`    | `1`/`0`          | GĐ3       | `0`                       |
| `--stream` của `run_eval.py` | bật/tắt          | GĐ4       | theo `PLAN_LATENCY.md` L3 |


Ghi các cờ vào manifest để biết lượt chạy nào dùng cấu hình nào: trong `run_eval.py`, hàm `_conditions(args)`,
thêm vào dict trả về:

```python
"flags": {name: os.environ.get(name) for name in (
    "SUDO_REWRITE_POLICY", "SUDO_PREFETCH", "SUDO_EXTRACT_CONCURRENT")},
```

Test `tests/test_flags.py`: mỗi hàm trả đúng giá trị mặc định; đổi bằng `patch.dict(os.environ, ...)` thì đổi theo;
giá trị lạ của `SUDO_REWRITE_POLICY` trả `"all"`.

---

## 2. Quy trình đo (dùng cho mọi cổng)

Tên thư mục chạy: `runs/<split>/v2-gd<N>-<mô tả>-<YYYYMMDD>`.

```bash
# 1 lượt chạy (đặt cờ trước lệnh; PowerShell: $env:SUDO_PREFETCH="1"; bash: SUDO_PREFETCH=1 ...)
uv run python run_eval.py --scenarios dataset/generated/test_set/private --configs full --workers 2 \
    --out runs/private/v2-gd[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3CN%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cmo-ta%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cngay%3E]]
uv run python evals/reference_eval.py --scenarios dataset/generated/test_set/private \
    --trace runs/private/v2-gd[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3CN%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cmo-ta%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cngay%3E]]/full.jsonl --out runs/private/v2-gd[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3CN%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cmo-ta%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cngay%3E]]/report.json
uv run python scripts/eval/trace_latency.py runs/private/v2-gd[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3CN%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cmo-ta%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cngay%3E]]/full.jsonl
uv run python scripts/eval/turn_stats_summary.py runs/private/v2-gd[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3CN%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cmo-ta%3E]]-[[ORCA_RICH_MD:e037c7e53efe55a0eeaa70075629ce5e:inline-html:%3Cngay%3E]]/full.turn_stats.jsonl   # có từ GĐ0
```

Mỗi cổng cần:

- **Private chạy 2 lần** (mẫu nhỏ, dao động lớn), **public chạy 1 lần**, cùng cờ.
- So với **mốc A** (chạy ở GĐ0, cờ cũ). Ghi bảng vào `BENCHMARK.md` mục "Kiến trúc v2":
TSR, ca khó, HR giá/KM, RQR, CCR, chuyển thừa, p50/p95 Total, p50/p95 TTFT, số vòng LLM trung bình,
tỷ lệ lượt có viết lại.
- Nếu `run_eval.py` thoát mã 1 vì một lượt lỗi (ví dụ `ContentPolicyViolationError`), vẫn chấm trên
`full.jsonl` và ghi rõ lượt lỗi trong báo cáo.

**Cổng chung cho mọi giai đoạn:** TSR (trung bình 2 lần private, và public) không thấp hơn mốc quá 4 điểm;
HR giá/KM không cao hơn mốc quá 2 điểm; không có lỗi unit test mới; không có ghi chú nội bộ lọt ra
(`grep "CHUYỂN NHÂN VIÊN\|\[handoff" full.jsonl` trên trường `agent_text` bằng 0).

---

## GĐ0: Đo được và hết cold start ở UI (rủi ro thấp)

### 0.1 Warm-up dùng chung cho eval và API

**Mục tiêu:** UI/API không còn lượt đầu 37–70 s (model embedding RAG nạp lười).

1. Tạo `src/.../agent/warmup.py`:
   ```python
    """Load what the first customer turn would otherwise pay for, before it arrives.
   
    The RAG server loads its embedding model on the first policy search (20-50 s). Both the
    evaluation and the API call this right after connecting, outside any timed turn.
    """
    import logging
    import time
   
    _log = logging.getLogger(__name__)
   
   
    async def warm_up(rag_client, llm_client, model: str) -> dict:
        """Never raises: a failed warm-up only means the first turn pays instead."""
        report = {}
        started = time.perf_counter()
        try:
            result = await rag_client.call_tool(
                "policy_search",
                {"query": "chính sách đổi trả", "source_query": "chính sách đổi trả",
                 "call_date": "2026-10-15"},
                timeout=180)
            report["rag_ok"] = bool(result.ok)
        except Exception as error:  # noqa: BLE001
            report["rag_error"] = type(error).__name__
        report["rag_s"] = round(time.perf_counter() - started, 1)
        started = time.perf_counter()
        try:
            await llm_client.acompletion(model=model, messages=[{"role": "user", "content": "ping"}])
        except Exception as error:  # noqa: BLE001
            report["llm_error"] = type(error).__name__
        report["llm_s"] = round(time.perf_counter() - started, 1)
        _log.info("warm-up: %s", report)
        return report
   ```
2. `run_eval.py`: hàm `_warm_up(rag, model, console)` hiện có → thay thân hàm bằng gọi
 `warm_up(rag, LLMClient(), model)` rồi in `report` như cũ (giữ cờ `--no-warmup`).
3. `src/.../api/services.py`: tìm đoạn
   ```python
    rag = CommerceMCPClient.from_config(settings.mcp_config_path, server="rag")
    resources.push_async_callback(rag.aclose)
    await rag.__aenter__()
   ```

    Thêm **sau khi** `runtime = AgentRuntime(...)` được tạo (vì cần `client` và `settings.model`):

    (`client` là biến LLM client đã có trong hàm; kiểm tra tên biến thực tế.)
4. Test `tests/test_warmup.py`: rag giả có `call_tool` async trả object `.ok=True`; llm giả có `acompletion`
 async → `report` có `rag_ok=True`, `rag_s`, `llm_s`. Rag giả ném lỗi → hàm **không ném**, có `rag_error`.
 Kiểm tra các test API hiện có (`tests/test_api_*.py`) vẫn pass; nếu test dựng services với client giả mà
 warm-up gây lỗi, đặt `API_WARMUP=0` trong test đó bằng `patch.dict`.

### 0.2 Ghi số vòng LLM và lý do viết lại cho từng lượt

**Mục tiêu:** đo được số lời gọi LLM, lần viết lại và lý do, cho mọi giai đoạn sau.

1. `src/.../agent/context.py`, dataclass `LLMContext`: thêm **cuối class**
   ```python
    # Per turn: how many model calls the orchestrator made, which guards asked for a rewrite,
    # what the host prefetched. Measurement only; nothing reads it back into the turn.
    turn_stats: dict = field(default_factory=dict, repr=False)
    rewrites: int = 0
   ```
2. `src/.../agent/runtime.py`, trong `_run_turn`, chỗ tạo `context = LLMContext(...)` (có `deadline=...`):
 không cần truyền gì (mặc định rỗng). Ngay sau khi tạo `response = AgentResponse(... status="completed" ...)`,
 thêm:
   ```python
    self.last_turn_stats[(request.session_id, request.turn_id)] = dict(context.turn_stats)
   ```

    và trong `__init__`: `self.last_turn_stats: dict[tuple[str, str], dict] = {}`.
3. `src/.../agent/nodes/orchestrator.py`, hàm `orchestrator_node`:
   - Ngay **trước** lời gọi chính `response = await context.client.acompletion(...)`, thêm:
   - Ở lời gọi `again = ...` (khi model trả rỗng) và `retry = ...` (viết lại): tăng `llm_rounds` thêm 1 trước mỗi lời gọi.
   - Đổi danh sách `notes` thành danh sách cặp `(code, text)` để biết guard nào bắt. Các code:
   `grounding` (GROUNDING\_RETRY\_PROMPT), `unsupported_number` (verifier `retry_feedback`),
   `handoff_required` (REQUIRED\_RETRY), `followup_handoff` (FOLLOWUP\_RETRY),
   `redundant_question` (`ask_retry_feedback`), `internal_words` (INTERNAL\_RETRY\_PROMPT).
   Chỗ ghép feedback đổi thành `feedback = " ".join(text for _, text in notes) if notes else None`.
   - Khi có feedback (sắp viết lại), thêm:
     ```python
     stats.setdefault("rewrites", []).append(
         {"codes": [code for code, _ in notes], "draft": draft[:300]})
     ```
4. `src/.../evaluation/runner.py`: thêm sidecar `full.turn_stats.jsonl`, làm **giống hệt** `_write_rejections`:
   - Chỗ mở file rejections (tìm `trace_path.with_suffix(".rejections.jsonl").open("w", encoding="utf-8")`),
    mở thêm `trace_path.with_suffix(".turn_stats.jsonl")` và lưu vào `self._turn_stats_file`
    (khởi tạo `self._turn_stats_file = None` cạnh `self._rejections = None`).
   - Viết `async def _write_turn_stats(self, plan, call, index, runtime)` lấy
   `runtime.last_turn_stats.pop((call.session_id, f"{call.call}-t{index}"), {})`, ghi một dòng JSON gồm
   `scenario_id, call, turn, total_ms` (lấy từ row vừa ghi) và mọi khóa của stats.
   - Gọi nó ngay sau `await self._write_rejections(plan, call, index, runtime)`; truyền `total_ms` của row.
5. File mới `scripts/eval/turn_stats_summary.py`: đọc sidecar, in: số lượt; số vòng LLM trung bình, p50, max;
 phân bố số vòng (1, 2, 3, 4, 5+); tỷ lệ lượt có viết lại; đếm theo `codes`; nếu có `prefetch` thì đếm số lượt
 prefetch và số tool tra trước. Ép stdout UTF-8 như `scripts/eval/trace_latency.py`.
6. Test: `tests/test_turn_stats.py` dùng `ScriptedClient` (xem `tests/test_harness.py`): một lượt trả lời thẳng →
 `runtime.last_turn_stats[...]["llm_rounds"] == 1`; một lượt có tool call rồi trả lời → `== 2`.

### 0.3 Timeout của UI

`.env` của người dùng đặt `API_AGENT_TIMEOUT=8`, làm lượt tư vấn (10–19 s) bị cắt (HTTP 504). **Không sửa `.env`.**
Chỉ thêm vào `docs/SETUP.md`, dòng `API_AGENT_TIMEOUT` trong bảng biến môi trường: *"Đặt thấp hơn thời gian
một lượt thật (hiện 10–19 s ở lượt tư vấn) sẽ làm lượt bị cắt và trả 504; khuyên 30 cho tới khi xong kiến trúc v2."*
Báo người dùng trong tin nhắn cuối giai đoạn.

### Cổng GĐ0 (tạo **mốc A**)

- Unit test không có lỗi mới.
- Chạy mốc A với cờ mặc định: private ×2, public ×1, theo mục 2. Ghi bảng mốc vào `BENCHMARK.md`.
- `turn_stats_summary.py` chạy được và có phân bố số vòng. Lưu ý: số này là **căn cứ** cho các cổng sau.

---

## GĐ1: Bỏ vòng lặp viết lại (rủi ro thấp–vừa)

**Mục tiêu:** một lượt **chỉ được viết lại tối đa 1 lần**; lần viết lại **không gọi tool** trừ khi guard cần tool;
các guard không cần tool thì **sửa tại chỗ** ở bước respond thay vì bắt model viết lại.

Hiện tại (`ARCHITECTURE_REVIEW.md` mục 4.1): lần viết lại dùng `tool_choice="auto"`, model gọi lại tool, ra bản
nháp mới, bị kiểm lại → 6 vòng thay vì 3.

### 1.1 Giới hạn viết lại và cấm tool trong lần viết lại

File `src/.../agent/nodes/orchestrator.py`, đoạn sau khi có `draft` (tìm comment
`# One rewrite covers every problem found` và lời gọi `retry = await context.client.acompletion(`).

1. Thêm hằng ở đầu module: `MAX_REWRITES_PER_TURN = 1`.
2. Phân loại code (từ 0.2): `NEEDS_TOOLS = {"grounding", "handoff_required", "followup_handoff"}`.
3. Áp `rewrite_policy()` từ `agent/flags.py`:
   ```python
    from ecommerce_callcenter_agent.agent.flags import rewrite_policy
   
    if rewrite_policy() == "critical":
        # Guards that need no tool are fixed in place at respond (see respond.finalize_reply).
        notes = [(code, text) for code, text in notes if code in NEEDS_TOOLS]
    if notes and context.rewrites >= MAX_REWRITES_PER_TURN:
        notes = []   # already rewrote once this turn: respond fixes what is left
    feedback = " ".join(text for _, text in notes) if notes else None
   ```

    (Giữ nguyên hành vi cũ khi `rewrite_policy() == "all"`, **trừ** giới hạn 1 lần: áp giới hạn ở **cả hai** chế độ.)
4. Ngay trước lời gọi `retry`, tăng `context.rewrites += 1` và tính tham số:
   ```python
    codes = {code for code, _ in notes}
    retry_kwargs = kwargs if (codes & NEEDS_TOOLS) else {**kwargs, "tool_choice": "none"}
   ```

    Thay `**kwargs` trong lời gọi `retry` bằng `**retry_kwargs`.
    Lưu ý: khi `kwargs` rỗng (không có tool) thì `{**kwargs, "tool_choice": "none"}` sẽ gửi `tool_choice` mà không
    có `tools` → **chỉ thêm `tool_choice` khi `kwargs` có `"tools"`**.

### 1.2 Sửa tại chỗ cho các guard không cần tool

File `src/.../agent/nodes/respond.py`, hàm `finalize_reply`:

- `drop_unsupported` (con số chưa có nguồn) và `scrub_internal` (từ nội bộ) **đã** sửa tại chỗ. Giữ nguyên.
- Guard "hỏi lại điều đã biết": hàm `drop_redundant_questions(reply, state)` trong `src/.../agent/ask_guard.py`
đã có nhưng **chưa được gọi ở đâu**. Thêm vào `finalize_reply`, sau `drop_unsupported`, **chỉ khi**
`rewrite_policy() == "critical"`:
  ```python
  from ecommerce_callcenter_agent.agent.ask_guard import drop_redundant_questions
  if rewrite_policy() == "critical":
      reply_after = drop_redundant_questions(checked, state)
      checked = reply_after if reply_after.strip() else checked
  ```
  (Đặt đúng chỗ biến trung gian thực tế trong hàm; nếu bỏ hết câu thì giữ bản cũ thay vì trả rỗng.)

### 1.3 Kiểm tra guard "hỏi lại điều đã biết" có bắt nhầm không

Sau khi có sidecar GĐ0 của mốc A:

1. Lọc các lượt có `rewrites[].codes` chứa `redundant_question`, đọc `draft`. Ghi vào `BENCHMARK.md` bao nhiêu
 bản nháp **thật sự hỏi lại** (có câu hỏi về slot đã biết) và bao nhiêu **chỉ nhắc lại** (ví dụ "phòng 25 m² thì...").
2. Nếu có bắt nhầm: hàm `extract_questions` (nơi định nghĩa: tìm `def extract_questions` trong `src/`) đang coi
 câu nhắc lại là câu hỏi. Sửa để chỉ tính câu có dấu hỏi hoặc từ hỏi (`không`, `chưa`, `bao nhiêu`, `nào`, `ạ?`...)
 **trong cùng câu với slot**. Thêm test với câu nhắc lại (không được bắt) và câu hỏi thật (phải bắt).
3. Không có bắt nhầm thì bỏ qua bước 2, chỉ ghi kết luận.

### 1.4 Test

`tests/test_rewrite_policy.py` (dùng client giả đếm số lời gọi và ghi lại `tool_choice` mỗi lời gọi):

- Nháp có câu hỏi lại slot đã biết, chế độ `critical` → **không** có lời gọi viết lại; câu hỏi bị xóa ở câu trả lời cuối.
- Nháp khẳng định giá chưa tra (grounding), chế độ `critical` → có 1 lời gọi viết lại **giữ** `tools`.
- Chế độ `all`, nháp có lỗi `unsupported_number` → lời gọi viết lại có `tool_choice == "none"`.
- Hai bản nháp lỗi liên tiếp trong cùng lượt → chỉ **1** lần viết lại.
- Các test cũ trong `tests/test_turn_contracts.py`, `tests/test_agent_loop.py`, `tests/test_harness.py` vẫn pass.

### Cổng GĐ1

Chạy theo mục 2 với `SUDO_REWRITE_POLICY=all` (đã có giới hạn 1 lần) **và** `SUDO_REWRITE_POLICY=critical`.

- Chọn chế độ có latency tốt hơn **và** qua cổng chung. Kỳ vọng (ước tính): tỷ lệ lượt ≥ 5 vòng về gần 0;
p95 giảm 3–6 s.
- Đọc tay 10 câu trả lời đã bị "sửa tại chỗ" ở chế độ `critical`: không có câu cụt/vô nghĩa.
- Qua cổng: một commit đổi mặc định `SUDO_REWRITE_POLICY` sang chế độ đã chọn.

---

## GĐ2: Host tra dữ liệu trước (prefetch) (rủi ro vừa)

**Mục tiêu:** bỏ vòng "đi tìm SKU" và vòng "báo giá": host tra sẵn thông tin sản phẩm khách nhắc tới, model chỉ
cần viết câu trả lời. Lượt tư vấn từ 3 vòng xuống 1–2.

### Thiết kế

Thêm node `prefetch` vào graph, chạy **sau `working`, trước `orchestrator`**. Node tạo một `AIMessage` của host
có `tool_calls` (các tool **chỉ đọc**: `catalog_search`, `pricing_get_quote`, `inventory_check`) rồi đi qua đường
tool sẵn có `dispatch → tool → quote → observe → orchestrator`. Nhờ vậy mọi thứ đang có tự hoạt động: guard,
verifier (đọc bằng chứng qua `tool_events(state)` trong `agent/checkout.py`), `quote_node`, trace
(`context.executed_calls`), sidecar.

### 2.1 Node prefetch

File mới `src/.../agent/nodes/prefetch.py`:

```python
"""Look up the products the customer named before the model is asked anything.

The model otherwise spends a round finding the SKU and another pricing it, about 2-3 s each,
before it writes a word. The host already knows which products the customer's words point to;
it looks them up the same way the model would, through the same tools and guards, so the
model's first call has the data. Read-only tools only: nothing is created or changed here.
"""
```

Hàm `async def prefetch_node(state, runtime) -> dict`:

1. Trả `{}` (không làm gì) nếu: `not prefetch_enabled()`; hoặc `runtime.context.final_continuation`; hoặc
 `state["turn"]["kind"]` thuộc `{"acknowledgement", "closing", "continuation"}` (tên kind trong
 `agent/turn_kind.py`, hàm `classify_turn`; `working_node` đã ghi `state["turn"]`); hoặc không có `crm_client`.
2. Chọn tối đa **3 SKU cha** (`MAX_PREFETCH_PRODUCTS = 3`), theo thứ tự ưu tiên:
 a. Thực thể `sku` của lượt này trong `state["perception"]["entities"]` (`source_turn_id == state["turn_id"]`),
    đã nằm trong catalog (`default_resolver().parent_of(value)` khác rỗng; `default_resolver` trong
    `agent/catalog_resolver.py`).
 b. Thực thể `product_name` → `resolve_product_name_to_sku(name)` (trong `perception/entity_schema.py`).
 c. Nếu chưa có SKU nào **và** kind là `question` hoặc `statement`: `catalog_candidates(text)` (cùng file) với
    `text` là lời khách lượt này; lấy các ứng viên có `score >= PREFETCH_MIN_SCORE` (bắt đầu với `3.0`, chỉnh theo
    số đo; ghi giá trị cuối vào docstring), gộp theo SKU cha, tối đa 3.
3. Bỏ SKU đã có báo giá hợp lệ trong lượt/cuộc gọi này (xem `quote_status(state)` trong `agent/working.py`, và
 các sự kiện `pricing_get_quote` ok trong `tool_events(state)` cùng `on` = `state["call_date"]`).
4. Với mỗi SKU còn lại, tạo tool call:
   - `catalog_search` với `{"sku": sku}` (để có thông số tư vấn);
   - `pricing_get_quote` với `{"sku": sku, "on": state["call_date"]}`;
   - `inventory_check` với `{"sku": sku, "on": state["call_date"]}` **chỉ khi** `default_resolver().is_variant(sku)`
   (sản phẩm có biến thể như giày: không tra tồn kho SKU cha).
    ID: `f"call_{uuid4().hex}"` (giống `orchestrator.py`). Tham số thêm (địa chỉ, SĐT) để `tool_node` tự điền như
    khi model gọi; **không** tự thêm `customer_phone`.
5. Nếu không có tool call nào: trả `{}`. Ngược lại trả:
   ```python
    {"messages": [AIMessage(content="", tool_calls=calls, additional_kwargs={
         "turn_id": state["turn_id"], "host_prefetch": True,
         "visibility": "private" if state["identity"]["status"] == "resolved" else "conversation"})],
     "orchestration": {**state["orchestration"], "next_action": "tools"}}
   ```

    và ghi `runtime.context.turn_stats["prefetch"] = [{"name": c["name"], "args": c["args"]} for c in calls]`.

### 2.2 Nối vào graph

File `src/.../agent/harness.py`, hàm `build_graph`:

1. Thêm `("prefetch", prefetch_node)` vào danh sách node.
2. Đổi `graph.add_conditional_edges("working", _next_node("orchestrator"))` thành `..._next_node("prefetch")`.
3. Thêm hàm:
   ```python
    def _after_prefetch(state: AgentState):
        if not _active(state):
            return END
        return "dispatch" if state["orchestration"].get("next_action") == "tools" else "orchestrator"
   ```

    và `graph.add_conditional_edges("prefetch", _after_prefetch)`.
4. Kiểm tra `dispatch_node` (`agent/nodes/dispatch.py`) lấy tool call từ **message AI cuối**: message prefetch là
 message cuối nên dùng được. Nếu dispatch đòi điều kiện khác (ví dụ `next_action`), đọc code và đáp ứng; không
 đoán.

### 2.3 Không tính vòng prefetch vào giới hạn vòng tool

File `src/.../agent/nodes/observe.py`: `tool_rounds=orchestration["tool_rounds"] + 1` → không cộng khi lượt tool
vừa xong là của prefetch. Tìm message AI có tool call tương ứng (message AI cuối trước các ToolMessage vừa thêm);
nếu `additional_kwargs.get("host_prefetch")` thì giữ nguyên `tool_rounds`. (Giới hạn `MAX_TOOL_ROUNDS = 4` trong
`guardrails/action.py` là cho vòng của model.)

### 2.4 Cho model biết dữ liệu đã có

File `src/.../agent/request.py`, hàm `turn_contract(state, context)`: nếu có message AI `host_prefetch` trong lượt
này, thêm vào `parts` câu:
`"Thông tin các sản phẩm khách vừa nhắc đã được tra sẵn ở kết quả công cụ phía trên; dùng luôn, chỉ gọi thêm công cụ khi cần sản phẩm khác hoặc cần thao tác (tạo/đổi đơn, hẹn gọi lại, chuyển nhân viên)."`
**Không** sửa `prompts/chat.py`.

### 2.5 Kiểm tra xung đột nhãn

Prefetch tạo thêm lời gọi tool chỉ đọc trong trace (grader đọc trace). Chạy:

```bash
grep -l '"must_not_call_tools"' dataset/generated/test_set/*/*.json | xargs grep -l 'catalog.search\|pricing.get_quote\|inventory.check'
```

Nếu có nhãn **cấm** các tool này: liệt kê trong báo cáo cho người dùng quyết; **không sửa nhãn**.

### 2.6 Test

`tests/test_prefetch.py`:

- Lượt nêu tên sản phẩm có trong catalog → message AI `host_prefetch` có `catalog_search` + `pricing_get_quote`
cho đúng SKU; không có `inventory_check` cho SKU cha có biến thể.
- Lượt "Cảm ơn em" (kind acknowledgement) → không prefetch.
- `SUDO_PREFETCH=0` → không prefetch (mặc định).
- Lượt nối tiếp (`final_continuation`) → không prefetch.
- Đã có báo giá hợp lệ cùng ngày cho SKU → không tra lại.
- Tích hợp với `CommerceMCPClient` thật (theo mẫu `tests/test_btc_order_integration.py`) và client LLM giả: lời gọi
LLM **đầu tiên** của orchestrator đã chứa ToolMessage kết quả báo giá; model giả trả lời ngay → lượt chỉ có
**1** lời gọi orchestrator; `tool_rounds` vẫn 0.

### Cổng GĐ2

Chạy theo mục 2 với `SUDO_PREFETCH=1` (cùng `SUDO_REWRITE_POLICY` đã chọn ở GĐ1) so với `SUDO_PREFETCH=0`.

- Cổng chung.
- `turn_stats_summary`: số vòng LLM trung bình của lượt có prefetch giảm; tỷ lệ prefetch "trúng" (model **không**
gọi lại `catalog_search`/`pricing_get_quote` cho cùng SKU) ≥ 70%. Nếu thấp: chỉnh `PREFETCH_MIN_SCORE`,
không thêm luật theo kịch bản.
- HR giá/KM không tăng (prefetch phải làm giảm, vì model có giá thật trong tay).
- Qua cổng: commit đổi mặc định `SUDO_PREFETCH` sang `1`.

---

## GĐ3: Đưa `extract` ra khỏi đường găng (rủi ro vừa–cao)

**Mục tiêu:** `extract` (~3 s) chạy **song song** với graph thay vì chặn trước. Trong lượt, graph dùng kết quả
**luật** (tức thì); kết quả LLM đầy đủ được gộp trước khi ghi memory. Thời gian lượt ≈ max(extract, graph) thay vì
tổng. **Phụ thuộc GĐ2** (prefetch thay phần sản phẩm mà luật không rút được).

### 3.1 Perception bằng luật

`extract` (trong `src/.../perception/extract.py`) khi lời gọi model lỗi sẽ trả kết quả "regex fallback" từ
`_draft_entities`. Dùng đúng đường đó:

File `src/.../agent/runtime.py`, thêm ở mức module:

```python
class _RulesOnlyClient:
    """A client that always fails, so perception returns its deterministic draft at once."""

    async def acompletion(self, **kwargs):
        raise RuntimeError("rules-only perception")
```

### 3.2 Chạy song song trong `_run_turn`

Tìm đoạn:

```python
perception = await run_pipeline(
    add_messages(state["messages"], turn["messages"]),
    request.turn_id, request.call_date,
    channel=request.channel, spoken=request.spoken(), vault=trust.vault,
    client=context.client, model=context.model,
)
```

Thay bằng (giữ nguyên phần `turn.update(check_result({"perception": ...}))` phía sau, dùng `perception` mới):

```python
pipeline_args = (add_messages(state["messages"], turn["messages"]), request.turn_id, request.call_date)
pipeline_kwargs = dict(channel=request.channel, spoken=request.spoken(), vault=trust.vault,
                       model=context.model)
llm_perception = None
if extract_concurrent():
    llm_perception = asyncio.create_task(
        run_pipeline(*pipeline_args, client=context.client, **pipeline_kwargs))
    perception = await run_pipeline(*pipeline_args, client=_RulesOnlyClient(), **pipeline_kwargs)
else:
    perception = await run_pipeline(*pipeline_args, client=context.client, **pipeline_kwargs)
```

**Kiểm tra trước:** `run_pipeline` dùng `vault` (PII): gọi hai lần với cùng `vault` phải cho token giống nhau (vault
cấp token theo giá trị). Viết test xác nhận; nếu không giống, tạo vault bản sao cho lần chạy luật.

Sau `result = await self.graph.ainvoke(turn, config=config, context=context)` và **trước**
`memory_patch = self._remember(result)`:

```python
if llm_perception is not None:
    try:
        full = await asyncio.wait_for(llm_perception, timeout=max(1.0, remaining_time(context)))
        merged = check_result({"perception": full.model_dump(mode="json")}, context)["perception"]
        await self.graph.aupdate_state(config, {"perception": merged}, as_node="orchestrator")
        result = {**result, "perception": merged}
        context.turn_stats["extract"] = "merged"
    except Exception as error:  # noqa: BLE001
        context.turn_stats["extract"] = f"rules_only:{type(error).__name__}"
```

(Kiểm tra `remaining_time` trả số giây; nếu nó ném khi hết hạn thì bắt và dùng `1.0`. Kiểm tra `as_node`: dùng
cùng node mà code hiện có dùng khi `aupdate_state` ở hàm này.)

Ở nhánh lỗi/timeout của `_run_turn` (khối `except Exception`), hủy task: `if llm_perception: llm_perception.cancel()`.

### 3.3 Những chỗ đọc perception trong lượt: kiểm tra từng chỗ

Chạy lại toàn bộ test và đọc kỹ các test của các file sau, vì trong lượt giờ chỉ có thực thể của luật:


| File                       | Đọc gì từ perception                     | Rủi ro khi chỉ có luật                                                                 | Việc cần làm                                                                                                                                                                              |
| -------------------------- | ---------------------------------------- | -------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `agent/nodes/identity.py`  | `phone_ref`                              | Thấp (luật có `phone_ref`)                                                             | Không                                                                                                                                                                                     |
| `agent/working.py`         | `sku`, `product_name`, size, màu         | Mất sản phẩm của lượt này                                                              | Nhờ prefetch (GĐ2): kiểm tra `working` có nhận sản phẩm từ sự kiện báo giá (`checkout_view` / `_focus_product`); nếu không, thêm nhánh lấy SKU từ sự kiện `pricing_get_quote` ok của lượt |
| `agent/checkout.py`        | size, màu, địa chỉ (`_ADDRESS_ENTITIES`) | Luật có size/màu một phần; địa chỉ đã có `stated_delivery_address` đọc thẳng lời khách | Đo `variant_not_chosen` trong `full.rejections.jsonl` trước/sau                                                                                                                           |
| `agent/nodes/retrieval.py` | ngày (`_explicit_perception_dates`)      | Mất ngày luật không rút                                                                | Đo HR và các ca chính sách theo ngày                                                                                                                                                      |
| `agent/brief.py`           | `intent` để xếp hạng fact                | `intent` = `unknown`                                                                   | Chấp nhận (chỉ ảnh hưởng thứ tự)                                                                                                                                                          |


### 3.4 Test

- `tests/test_extract_concurrent.py`: client LLM giả `extract` chậm 2 s, orchestrator giả trả ngay; với
`SUDO_EXTRACT_CONCURRENT=1` thời gian lượt ≈ 2 s (không phải 2 s + phần graph); state cuối có thực thể của LLM;
memory nhận thực thể của LLM (đọc store giống `tests/memory/...`).
- `extract` LLM ném lỗi → lượt vẫn hoàn tất, `turn_stats["extract"]` bắt đầu bằng `rules_only`.
- `SUDO_EXTRACT_CONCURRENT=0` → hành vi y như cũ (chạy lại các test perception/memory hiện có).

### Cổng GĐ3

Chạy theo mục 2 với `SUDO_EXTRACT_CONCURRENT=1` (cùng cờ đã chọn ở GĐ1–2) so với `0`.

- Cổng chung, **thêm:** CCR (context carry-over) không thấp hơn quá 3 điểm; `memory_checks` trong `report.json`
không xấu đi (đếm `likely_ok`).
- p50 giảm ≥ 1,5 s (ước tính 2–3 s).
- Qua cổng: commit đổi mặc định sang `1`.

---

## GĐ4: Stream câu trả lời và đo TTFT (rủi ro thấp)

Làm theo **`PLAN_LATENCY.md` task L3** (đã có code mẫu kiểm chứng cho `LLMClient`, `LLMContext`, orchestrator,
runtime, runner, cờ `--stream`). Điều chỉnh cho v2:

1. Chỉ stream lời gọi orchestrator; **không** stream `extract`.
2. `stream_options={"include_usage": True}` **chỉ gửi khi model là OpenAI**: litellm báo Gemini (fallback hiện
 tại) không nhận `stream_options`. Kiểm tra `model` của deployment (alias `fast` → `openai/...`); với fallback
 litellm tự xử lý, nhưng phải chạy thử một lời gọi stream qua alias `fast-fallback-gemini` (cần
 `GEMINI_API_KEY`; không có khóa thì ghi "chưa kiểm") .
3. TTFT = thời điểm model sinh token văn bản đầu của **lần gọi được dùng làm câu trả lời** (bản viết lại nếu có).
 Không gửi token chưa qua guard tới khách.
4. `BENCHMARK.md`: tách dòng TTFT và Total; ghi cách đo.

### Cổng GĐ4

- `report.json`: `latency.ttft.p95_ms < latency.total.p95_ms`; `--no-stream` cho `ttft == total`.
- Câu trả lời giữa `--stream` và `--no-stream` cùng chất lượng (đọc tay 10 lượt); cổng chung.

---

## GĐ5: A/B model nhanh hơn (tùy chọn)

Sàn độ trễ đo được: `gpt-6-luna` ~1,8–1,9 s; `gpt-5-nano` ~1,4 s; `gpt-4.1-mini`, `gpt-5-mini` ~1,2–1,7 s
(`gpt-4.1-nano` đã bị OpenAI ngừng). Chỉ làm khi GĐ1–4 xong.

1. `configs/model.yaml`: thêm alias, ví dụ:
   ```yaml
    - model_name: fast-g5mini
      litellm_params:
        model: openai/gpt-5-mini
        api_key: OPENAI_API_KEY
        reasoning_effort: minimal
        max_tokens: 2048
        timeout: 30
   ```

    và route fallback cho alias mới (giống `fast`).
2. Chạy theo mục 2 với `--model fast-g5mini`. **BTC yêu cầu baseline và hệ thống cùng model + tham số**: nếu đổi
 model chính thì phải chạy lại cả hai arm (`--configs full baseline_no_memory`).
3. Báo bảng: TSR, HR, p95, chi phí mỗi cuộc (`run.json` → `runs.full.usage.estimated_cost_usd` / số cuộc).

### Cổng GĐ5

Cổng chung; chỉ đổi model chính nếu p95 giảm ≥ 1 s **và** TSR/HR không xấu đi. Người dùng quyết định cuối.

---

## 3. Kết quả mong đợi (ước tính, phải đo)


| Sau giai đoạn | Lời gọi LLM nối tiếp (lượt tư vấn) | Total p95 dự kiến | TTFT    |
| ------------- | ---------------------------------- | ----------------- | ------- |
| Hiện tại      | 4–7                                | \~20 s            | = Total |
| GĐ1           | 4                                  | \~14–16 s         | = Total |
| GĐ2           | 2–3                                | \~9–11 s          | = Total |
| GĐ3           | 1–2 (extract song song)            | \~6–8 s           | = Total |
| GĐ4           | như trên                           | như trên          | \~2–3 s |


Nếu sau GĐ3 p95 vẫn > 8 s, dùng `turn_stats_summary` tìm loại lượt còn nhiều vòng và báo người dùng trước khi
làm thêm.

## 4. Báo cáo cuối mỗi giai đoạn (gửi người dùng)

- Commit đã tạo (hash, message).
- Bảng số đo so với mốc (mục 2), kèm số lần chạy.
- Cổng qua hay không; nếu không, dừng ở đó.
- Các điểm lệch so với plan (file/hàm khác tên, quyết định khác) và lý do.
- Việc người dùng cần làm (ví dụ đổi `API_AGENT_TIMEOUT`, điền `GEMINI_API_KEY`, quyết nhãn).

Đã viết, chưa commit, chưa chạy trên bộ eval

- GĐ1: mỗi lượt viết lại tối đa 1 lần; lần viết lại chỉ sửa chữ (không gọi tool) trừ khi cần tra giá hay chuyển máy; chế độ SUDO\_REWRITE\_POLICY=critical sửa tại chỗ lỗi hỏi lại điều đã biết.

- Prompt: thêm hai mục trong prompts/[chat.py](http://chat.py): gọi gộp tool ít vòng nhất, và viết đúng ngay lần đầu theo đúng các lỗi guard hay bắt.

- GĐ2: agent/[prefetch.py](http://prefetch.py) tra trước sản phẩm khách nêu tên chính xác (cờ SUDO\_PREFETCH). Mình đổi cách chọn sản phẩm sang khớp tên chính xác vì điểm số catalog\_candidates không đáng tin. Prefetch gắn vào orchestrator\_node chứ không thêm node mới vào graph, khác với plan.

- GĐ3: extract chạy song song (cờ SUDO\_EXTRACT\_CONCURRENT), kết quả LLM gộp vào trước khi ghi memory, có giới hạn thời gian chờ.

- GĐ4 (dở): streaming on\_first\_text trong LLMClient, các điểm đo TTFT trong orchestrator, runtime và runner, cờ --stream. Chưa có test cho phần này và chưa chạy lần nào.

Test đã chạy pass: 36 test của v2 (rewrite, prefetch, extract, turn stats) cùng các test liên quan. Bộ test đầy đủ chưa chạy lại sau các thay đổi này.

Chưa làm

- Test GĐ4 và kiểm tra Gemini với stream\_options.

- GĐ5 (A/B model nhanh hơn).

- Toàn bộ các cổng đo. Chưa có số p95 hay TSR nào cho GĐ1 đến GĐ3, nên chưa thể nói latency đã giảm bao nhiêu.

- Mốc public: lượt chạy mồ côi có thể đã xong, mình chưa kiểm tra và chưa chấm điểm.

- Commit các giai đoạn, và cập nhật [BENCHMARK.md](http://BENCHMARK.md).

Không có tiến trình nào của mình đang chạy ngầm, ngoài lượt chạy public mồ côi có thể còn sót (nếu còn, nó đang chiếm khoảng 3,3 GB RAM). Cả ba cờ mới (SUDO_REWRITE_POLICY, SUDO_PREFETCH, SUDO_EXTRACT_CONCURRENT) đang để mặc định tắt, nên code mới chưa đổi hành vi nào cho tới khi bạn bật. Riêng hai thay đổi chạy luôn không cần cờ: giới hạn viết lại một lần mỗi lượt và các mục mới trong prompt.

Phiên tiếp theo nên: chạy test nhẹ, commit từng giai đoạn, rồi chạy cổng đo bằng scripts/eval/gate\_[run.sh](http://run.sh) (private với 2 worker, đóng bớt trình duyệt trước) để so với mốc A.