# Vòng 0 — baseline trước refactor v6

- Commit đo: `9085b60` (nhánh `refactor/01-baseline`, gồm `UsageMeter` đếm cached tokens trên nền `5289f1b`).
- Ngày đo: 2026-11-19. Model `fast` = `openai/gpt-4.1-mini` (`gpt-4.1-mini-2025-04-14` theo provider), `configs/model.yaml`.
- Máy chạy: Windows 11, CPU, 1 worker cho bộ BTC (latency), 4 worker cho bộ private.
- Mọi số dưới đây lấy từ lần chạy thật; file gốc: `summary.json`, `report_*.json`, `latency_breakdown.txt` cùng thư mục.
  Trace thô (`*.jsonl`) **không** commit.

## Chỉ số (`evals/reference_eval.py`)

BTC public sample: 7 kịch bản, 52 lượt mỗi lần chạy, chạy 3 lần. Cột giá trị là `min – max` của 3 lần.

| Bộ | Cấu hình | RQR % | CCR % | TSR % | HR giá & KM % | HR mọi claim % | Lượt TB/cuộc |
|---|---|---|---|---|---|---|---|
| BTC (3 lần) | full | 0.0 – 11.5 | 47.6 – 61.9 | 14.3 (cả 3 lần) | 20.0 – 42.9 | 11.8 – 23.1 | 4 |
| BTC (3 lần) | baseline | 10.7 – 18.5 | 0.0 | 14.3 (cả 3 lần) | 0.0 – 50.0 | 0.0 – 38.5 | 4 |
| Private 12 (1 lần) | full | 3.8 | 37.5 | 66.7 | 23.8 | 17.1 | 3.89 |
| Private 12 (1 lần) | baseline | 9.5 | 0.0 | 58.3 | 23.8 | 22.9 | 3.89 |

Mức giảm RQR tương đối so với baseline (`comparison` của reference_eval): BTC run1 100%, run2 50.3%, run3 **37.8% (dưới
ngưỡng 40%)**; private 60.0%.

Chi tiết từng lần BTC (system / baseline):

| Lần | RQR | CCR (system) | TSR | HR giá&KM |
|---|---|---|---|---|
| 1 | 0.0 / 10.7 | 47.6 | 14.3 / 14.3 | 25.0 / 50.0 |
| 2 | 7.1 / 14.3 | 52.4 | 14.3 / 14.3 | 42.9 / 0.0 |
| 3 | 11.5 / 18.5 | 61.9 | 14.3 / 14.3 | 20.0 / 28.6 |

**Đọc số này thế nào**
- **TSR BTC chỉ 14.3% (1/7)**, giống hệt ở cả hai cấu hình và cả 3 lần. 6 kịch bản trượt cùng một lý do:
  `không có tool call order.create (hoặc order.update) khớp args_match` ở `call_2`. Đây là điểm yếu thật của hệ thống hiện tại,
  nằm dưới ngưỡng 70% của đề. Chưa điều tra nguyên nhân trong plan này.
- **HR giá & KM** ở BTC dao động rất mạnh giữa các lần (20% – 42.9% với full; 0% – 50% với baseline) vì chỉ có 8 claim giá/KM mỗi
  lần. Ví dụ lặp lại: SAMPLE-01 `call_2` nói 2.990.000đ trong khi catalog là 5.200.000đ. Khi so sánh plan sau, dùng khoảng
  min–max này, không dùng một lần chạy.
- 7 kịch bản là mẫu quá nhỏ để kết luận chênh lệch vài điểm. Cổng chặn cho plan sau nên so theo khoảng min–max trên, và theo bộ
  private (12 kịch bản).

## Latency (BTC, cấu hình full, bỏ 3 lượt khởi động mỗi lần chạy)

Mỗi lần chỉ có 52 lượt (< 100 mà BTC yêu cầu để p95 có ý nghĩa), nên gộp 3 lần: **147 lượt** sau khi bỏ 3 × 3 lượt đầu.

| | p50 | p95 | max | số lượt |
|---|---|---|---|---|
| TTFT | 3.81 s | **6.16 s** | 7.27 s | 147 |
| Total | 3.81 s | 6.16 s | 7.27 s | 147 |
| Call Brief | 1 ms | 2 ms | 2 ms | 18 |

- **TTFT = Total** vì hệ thống chưa stream (đúng với `huong-dan-do-latency.md`: không stream thì TTFT = Total). TTFT p95 6.16 s
  **vượt ngưỡng 3 s** của đề; Total p95 6.16 s nằm trong ngưỡng 8 s.
- p95 từng lần (Total): 5.93 s / 6.45 s / 6.16 s.
- Call Brief rất nhanh vì dựng bằng code, không có precompute.
- Lần chạy 1 đầu tiên bị nhiễu do một test suite chạy song song nên đã **bỏ và chạy lại**; các số trên là từ lần chạy sạch.

### Lượt vượt 8 s

Chạy bộ BTC `full` với `--turn-timeout 8`: **1/52 lượt timeout** (`SAMPLE-01/call_1` lượt 1, tức lượt khởi động đầu tiên, nằm trong 3
lượt mà BTC cho phép bỏ). 51 lượt còn lại dưới 8 s. Lưu ý: khi có lượt thất bại, `run_eval.py` từ chối xuất trace
(`1 agent turns failed`), chỉ còn manifest để đọc số liệu này.

## Thời gian theo bước (`latency_breakdown.py`, 52 lượt, 1 worker; chi tiết `latency_breakdown.txt`)

Lượt: p50 4.0 s, p95 6.2 s, max 10.6 s. Vòng orchestrator mỗi lượt: TB 1.54, tối đa 4.

| Bước | Số lần | TB mỗi lần | % tổng thời gian |
|---|---|---|---|
| LLM orchestrator (`orchestrator_node`) | 80 | 1.34 s | 53.6% |
| LLM perceive (`perception/extract.py: extract`) | 39 | 1.51 s | 29.5% |
| Tool `policy_search` | 1 | 43.8 s (xem ghi chú) | 22.0% |
| Tool khác (`crm.get_customer`, `pricing_get_quote`, `inventory_check`, `catalog_search`, `evaluation.begin_scenario`) | 37 | ≈ 0 s | ≈ 0% |

- Hai nhóm LLM chiếm ~83% thời gian lượt: perceive tuần tự trước graph và orchestrator. Tool mock gần như không tốn thời gian.
- **Ghi chú `policy_search` 43.8 s:** chỉ có 1 lần gọi, trong khi lượt dài nhất đo được là 10.6 s, nên con số này nhiều khả năng là
  khởi tạo model RAG ở lần gọi đầu và không nằm trong thời gian lượt. **Chưa xác minh.** Phần trăm trong bảng của script bị lệch
  (cột "phần còn lại" âm 5.9%) vì chính con số này.
- Không có nhãn riêng cho lần LLM viết lại (rewrite); nếu có thì nằm trong `llm:orchestrator_node` (80 lần gọi / 52 lượt, gồm
  cả vòng tool).

## Token (BTC, 3 lần × 52 lượt = 156 lượt mỗi cấu hình; `provider_usage`)

| | Lần gọi LLM/lượt | input TB/lượt | output TB/lượt | cached_ratio |
|---|---|---|---|---|
| full | 2.42 | 18 627 | 135 | **80.6%** |
| baseline | 2.35 | 17 830 | 133 | 84.3% |

- Tỷ lệ token được cache **đã cao (≈ 80%)** trước khi làm plan prompt-caching. Từ `latency_breakdown`: orchestrator ≈ 78%,
  perceive ≈ 96%. Mục tiêu "≥ 50% ở lượt ≥ 2" của plan `02-prompt-caching` vì vậy gần như đã đạt sẵn; lợi ích còn lại nhỏ.
- Mỗi lượt gọi LLM khoảng 2.4 lần (một perceive + 1.5 vòng orchestrator). Baseline chỉ ít hơn full 0.07 lần/lượt.

## Điều kiện chạy (khác với plan, cần biết khi so sánh)

1. `.env` có `SUDO_MEM0_RUNTIME=1` nên `run_eval.py` đòi bộ nhớ ngữ nghĩa Mem0: phải cài extra bằng `uv sync --extra mem0`. Plan
   không nhắc bước này.
2. Với `SUDO_MEM0_RUNTIME=1`, `run_eval.py --config baseline_no_memory` bị từ chối
   (`semantic runtime requires the full arm`). Các lần chạy baseline vì vậy đặt `SUDO_MEM0_RUNTIME=0` riêng (baseline vốn
   không gắn bộ nhớ). Cấu hình full giữ nguyên `.env`. Plan sau phải chạy baseline theo cách này.
3. `fastembed` không cài (cũng không có trong venv gốc) nên Mem0 in cảnh báo `BM25 keyword search disabled`. Môi trường đo
   giống venv gốc.
4. Các lần chạy tuần tự, không gọi song song với tác vụ nặng khác (trừ lần 1 bị bỏ như nêu trên).

## Kết quả test suite (`unittest discover -s tests`, commit `9085b60`, Windows)

2089 test, 3 failure, 25 error, 10 skipped. **Không** do thay đổi ở `llm/usage.py`: các test mới (`tests/test_llm_usage.py`, 6 test) xanh,
và các lỗi còn lại đều tồn tại độc lập với thay đổi đó.

| Nhóm | Số lỗi | Nguyên nhân | Xác minh |
|---|---|---|---|
| Mã hóa `cp1252` (`improvement.test_feedback`, `improvement.test_runtime_integration`) | 6 | Python Windows mặc định `cp1252` khi đọc/ghi file tiếng Việt | Hết khi đặt `PYTHONUTF8=1` |
| Qdrant cục bộ bị khóa / `PermissionError` (`memory.e2e.test_evaluation_adapter`, `test_evaluation_boundaries`) | 16 | `.env` có `SUDO_MEM0_RUNTIME=1` + extra `mem0`: test dựng Mem0 cục bộ trên Windows | Hết khi đặt `SUDO_MEM0_RUNTIME=0` |
| `DrainBoundaryTests` | 1 | Cùng nguyên nhân: Mem0 bắt buộc nhưng test không gắn gateway | Hết khi `SUDO_MEM0_RUNTIME=0` |
| `test_tts` | 1 | Thiếu gói `soundfile` | Môi trường |
| `test_no_test_leak` | 1 | `scripts/dev/check_test_leak.py:56` gọi `.get` trên dữ liệu dạng list | Có sẵn, không đụng tới |
| `test_evidence_sanitation` | 1 | `tests/test_generate_dataset.py` chứa định danh CRM thô (`0984***`, `fb.h***`, `zalo***`) | Có sẵn. File evidence mới **không** bị cờ |
| `A2SharedPhoneTests.test_the_refusal_is_recorded_without_naming_a_customer` | 1 | Kỳ vọng khác `['identity_not_resolved']` | Vẫn fail khi dùng `usage.py` gốc (`5289f1b`) |
| `CLITests.test_timeout_is_distinguished_and_recovery_does_not_keep_failed_input` | 1 | Lượt không timeout như test kỳ vọng | Vẫn fail khi dùng `usage.py` gốc (`5289f1b`) |

Ghi chú: chạy lại 67 test thuộc các nhóm Mem0/mã hóa với `SUDO_MEM0_RUNTIME=0 PYTHONUTF8=1` chỉ còn đúng 2 FAIL cuối bảng.

## Tái lập

`drive_baseline.sh` và `collect.py` trong thư mục này là script đã dùng (đặt vào `runs/` của repo rồi chạy; `collect.py` tính theo
đường dẫn `runs/baseline-v0/...`). Lệnh gốc:

```
uv sync --extra mem0
bash runs/drive_baseline.sh
uv run python runs/collect.py
```
