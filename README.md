# SUDO Call-Center AI

Repository Python 3.12 cho agent chăm sóc khách hàng thương mại điện tử và quá trình đánh giá theo bộ dữ liệu BTC. Luồng sinh dataset đọc seed đã chuẩn bị, dùng customer/sales LLM tạo hội thoại và LLM judge nhận xét để chỉnh prompt dần. Agent và eval harness của team vẫn ở giai đoạn dựng cấu trúc.

## Cấu trúc hiện tại

| Đường dẫn | Vai trò |
| --- | --- |
| `src/` | Code agent: điều phối hội thoại, memory, tools, RAG, guardrails, prompts và config. Các package hiện mới có `__init__.py`. |
| `run_eval.py` | Entrypoint eval harness của team; hiện là placeholder. |
| `scripts/generate_dataset.py` | Sinh hội thoại bằng hai LLM đóng vai, gán nhãn hotline và kiểm tra bằng LLM judge. Xem [hướng dẫn](dataset/genaration/README.md). |
| `scripts/validate_dataset.py` | Kiểm tra cấu trúc JSON và liên kết transcript hotline, không ghi dữ liệu. |
| `dataset/btc/` | Gói dữ liệu BTC gốc: catalog, policy, schemas, simulator, ASR và test set mẫu. Giữ nguyên nội dung gói này. |
| `dataset/generated/` | Nơi dành cho dataset do team sinh. |
| `evals/` | Khu vực code đánh giá: nơi phát triển eval harness của team, cùng script chấm tham chiếu, mock tools và trace mẫu của BTC. Hiện mới có phần tham chiếu BTC; bản gốc vẫn ở `dataset/btc/eval/`. |
| `evals/runs/` | Trace mẫu và báo cáo chạy thử. |
| `tests/` | Test offline cho context, sinh hội thoại, lưu output và judge; không gọi API thật. |
| `docs/` | Tài liệu kiến trúc, dữ liệu và tool contract. |
| `outputs/` | Kết quả chạy cục bộ; thư mục này được Git bỏ qua. |

## Cài đặt

Yêu cầu Python 3.12 và `uv` (phiên bản Python được khai báo trong `.python-version` và `pyproject.toml`). Từ thư mục gốc repository:

```powershell
uv sync
```

## Chuẩn bị seed và sinh dataset

Chạy từ thư mục gốc repository:

```powershell
uv run python dataset/genaration/convert_excel_to_jsonl.py
uv run python scripts/generate_dataset.py --dry-run --sample 8
uv run python scripts/generate_dataset.py --sample 3 --output-dir dataset/generated_v2 --tag v2
uv run python scripts/generate_dataset.py --sample-sessions 20 --shuffle-seed 42 --workers 4 --output-dir dataset/generated_v5 --tag v5-random20
uv run python scripts/generate_dataset.py --full --workers 8 --output-dir dataset/generated_full --tag full-v1
uv run python scripts/validate_dataset.py --output-dir dataset/generated_v2
```

Converter đọc `dataset/genaration/input_data/dataset_seed.xlsx`, xuất mỗi sheet thành JSONL và kiểm tra tên file không trùng. Các sheet đầu vào gồm `CRM`, `Inventory`, `Products`, `Promotions`, `Policy`, `Personal`, `source_order`, `customer_journey`, `session`. Generation chỉ đọc JSONL; chỉ chạy converter khi Excel thay đổi. `--workers` chạy nhiều khách đồng thời (mặc định 8), có thanh tiến độ; các phiên của từng khách vẫn đúng thứ tự. `--sample-sessions` chọn theo số hội thoại, giữ trọn hành trình khách. Xem [hướng dẫn generation](dataset/genaration/README.md) về chọn seed, đọc judge và chỉnh prompt.

Khi cần cấu hình môi trường, sao chép `.env.example` thành `.env` và điền giá trị phù hợp. File `.env` không được commit.

## Chạy thử bộ chấm tham chiếu

Các lệnh sau dùng **trace ví dụ có sẵn**, không chạy agent của team. Chạy trong PowerShell từ thư mục gốc repository:

```powershell
$env:PYTHONIOENCODING = "utf-8"
uv run python evals/mock_tools.py --selftest
uv run python evals/reference_eval.py `
  --scenarios dataset/btc/test_set/public_sample `
  --trace evals/runs/full.jsonl `
  --baseline evals/runs/baseline.jsonl `
  --out evals/runs/report.json
```

`--out` ghi đúng đường dẫn được truyền vào, tính từ thư mục chạy lệnh. Báo cáo ví dụ ở `evals/runs/report.json` không phải kết quả của agent thật.

## Giao diện BTC cần hoàn thiện

Theo `dataset/btc/README.md`, BTC sẽ gọi `python run_eval.py --scenarios <dir> --config full|baseline_no_memory --out trace.jsonl` với test set cùng định dạng `dataset/btc/test_set/public_sample/`. Harness của team phải xuất trace JSONL theo `dataset/btc/schemas/trace_log.schema.json` để `evals/reference_eval.py` chấm. `run_eval.py` hiện chưa hỗ trợ lệnh này.

Dataset tự sinh phục vụ phát triển là một luồng riêng trong `scripts/generate_dataset.py`; bộ chấm tham chiếu BTC không thay thế eval harness của team.
