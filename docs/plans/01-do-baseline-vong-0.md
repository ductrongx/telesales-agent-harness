# 01 — Đo vòng 0 (baseline cho refactor)

Thiết kế: mục 17 bước 0, mục 18.4 (đo `cached_tokens`). Song song được với `01-audio-offline-tach-luong-rieng`.
Branch: `refactor/01-baseline`.

## Mục tiêu

Có **một bộ số chuẩn** trước khi đổi bất kỳ logic chat nào. Mọi plan sau so với bộ số này:

1. 4 chỉ số BTC (RQR, CCR, TSR, HR) cho `full` và `baseline_no_memory`.
2. Latency theo hướng dẫn BTC (bỏ 3 lượt khởi động): TTFT, Total p50/p95, Call Brief.
3. Thời gian theo từng bước (perceive, từng lần LLM, tool) bằng `scripts/eval/latency_breakdown.py`.
4. Token và **token được cache** của mỗi lần gọi LLM (mới).

Code chỉ đổi đúng một chỗ: đồng hồ đo token cache trong `llm/usage.py`.

## File được sửa / tạo

| File | Việc |
|---|---|
| `llm/usage.py` | Thêm đếm `cached_input_tokens` |
| `tests/test_llm.py` (hoặc file test usage hiện có, tìm bằng `grep -rn "UsageMeter" tests`) | Test cho trường mới |
| `docs/evidence/baseline-v0/README.md` (mới) | Bảng số và lệnh đã chạy |
| `docs/evidence/baseline-v0/*.json` (mới) | Báo cáo đã chạy (chỉ báo cáo tổng hợp, **không** commit trace thô có hội thoại) |

## Bước 1 — Đếm token được cache

Trong `llm/usage.py`:

1. `ModelUsage`: thêm trường `cached_input_tokens: int = 0`; thêm vào `as_dict()`.
2. `UsageMeter.record()`: sau dòng cộng `input_tokens`, thêm:
   ```python
   details = getattr(usage, "prompt_tokens_details", None)
   cached = getattr(details, "cached_tokens", None) if details is not None else None
   if cached is None and isinstance(details, dict):
       cached = details.get("cached_tokens")
   entry.cached_input_tokens += int(cached or 0)
   ```
   (Đặt trong khối `with self._lock:` hiện có. Hàm vẫn **không bao giờ raise**.)
3. `UsageMeter.snapshot()`: thêm tổng `"cached_input_tokens"` và tỷ lệ
   `"cached_ratio": round(cached / input, 4) if input else 0.0`.
4. Test: dựng `ModelResponse` giả (xem cách các test hiện có dựng `ModelResponse`) có
   `usage.prompt_tokens=2000`, `usage.prompt_tokens_details={"cached_tokens": 1536}` → snapshot có `cached_input_tokens == 1536`,
   `cached_ratio == 0.768`. Thêm 1 test không có `prompt_tokens_details` → `0`.

Kiểm tra snapshot có được ghi vào manifest/report của run không: `grep -rn "METER.snapshot\|snapshot()" run_eval.py src/ecommerce_callcenter_agent/evaluation`.
Nếu có thì trường mới tự xuất hiện. Nếu không thì **không** thêm ở plan này; ghi chú vào README kết quả.

## Bước 2 — Chạy eval vòng 0

Chạy trên commit đã merge bước 1, **không đổi gì khác**. Ghi rõ commit hash vào README kết quả.

```
uv run python run_eval.py --scenarios dataset/btc/test_set/public_sample --config full --out runs/baseline-v0/btc/full.jsonl
uv run python run_eval.py --scenarios dataset/btc/test_set/public_sample --config baseline_no_memory --out runs/baseline-v0/btc/baseline.jsonl
uv run python evals/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace runs/baseline-v0/btc/full.jsonl --baseline runs/baseline-v0/btc/baseline.jsonl

uv run python run_eval.py --scenarios dataset/generated/test_set/private --config full --out runs/baseline-v0/private/full.jsonl --workers 4
uv run python run_eval.py --scenarios dataset/generated/test_set/private --config baseline_no_memory --out runs/baseline-v0/private/baseline.jsonl --workers 4
uv run python evals/reference_eval.py --scenarios dataset/generated/test_set/private --trace runs/baseline-v0/private/full.jsonl --baseline runs/baseline-v0/private/baseline.jsonl
```

Chạy bộ BTC **3 lần** (3 thư mục `run1/2/3`) để thấy độ dao động. Ghi min / max của mỗi chỉ số.

## Bước 3 — Latency

1. Theo hướng dẫn BTC (bỏ 3 lượt khởi động):
   ```
   uv run python scripts/eval/trace_latency.py runs/baseline-v0/btc/full.jsonl --skip 3
   ```
2. Theo từng bước (chạy **1 worker**, như docstring của script yêu cầu):
   ```
   uv run python scripts/eval/latency_breakdown.py --log runs/baseline-v0/timing/timing.jsonl -- --scenarios dataset/btc/test_set/public_sample --configs full --workers 1 --out runs/baseline-v0/timing
   uv run python scripts/eval/latency_breakdown.py --summary runs/baseline-v0/timing/timing.jsonl
   ```
3. `run_eval.py` mặc định `--turn-timeout 120`, tức **không** áp hạn 8 s như runtime thật. Chạy thêm một lần bộ BTC với
   `--turn-timeout 8` và ghi **số lượt bị timeout**. Đây là con số thật của "vượt 8 s".

## Bước 4 — Viết `docs/evidence/baseline-v0/README.md`

Mẫu:

```markdown
# Vòng 0 — commit <hash>, ngày <YYYY-MM-DD>, model fast = <tên model trong configs/model.yaml>

## Chỉ số (reference_eval)
| Bộ | Cấu hình | RQR | CCR | TSR | HR giá & KM | Lượt TB/kịch bản |
|---|---|---|---|---|---|---|
| BTC (min–max 3 lần) | full | | | | | |
| BTC | baseline | | | | | |
| Private 12 | full | | | | | |
| Private 12 | baseline | | | | | |

## Latency (bỏ 3 lượt đầu)
| | p50 | p95 | số lượt |
| TTFT | | | |
| Total | | | |
| Call Brief | | | |
| Lượt timeout khi --turn-timeout 8 | | | |

## Thời gian theo bước (latency_breakdown, p50/p95)
| Bước | p50 | p95 | số lần/lượt TB |
| perceive (LLM) | | | |
| orchestrator LLM | | | |
| rewrite LLM | | | |
| tool | | | |

## Token
| input TB/lượt | output TB/lượt | cached_ratio |
```

Copy các file `report.json`/output tổng hợp (không chứa hội thoại) vào `docs/evidence/baseline-v0/`. **Không** commit `*.jsonl` trace.

## Tiêu chí hoàn thành

- [x] Test mới của `UsageMeter` xanh (6 test, `tests.test_llm_usage`).
- [x] `uv run python -m unittest discover -s tests`: đạt trừ 4 lỗi có sẵn từ baseline (`test_no_test_leak`, `A2SharedPhoneTests...refusal_is_recorded`, `CLITests...timeout_is_distinguished`, `test_evidence_sanitation`), chạy với `PYTHONUTF8=1 SUDO_MEM0_RUNTIME=0`: 2098 test, 3 failure, 1 error, không lỗi mới sau merge.
- [x] `docs/evidence/baseline-v0/README.md` đủ các bảng, có commit hash.
- [x] Có số lượt timeout khi chạy với `--turn-timeout 8`.
