# SUDO Call-Center AI

Repository Python 3.12 cho agent chăm sóc khách hàng thương mại điện tử và quá trình đánh giá theo bộ dữ liệu BTC. Dự án hiện ở giai đoạn dựng cấu trúc: agent, sinh dataset và eval harness của team chưa được triển khai.

## Cấu trúc hiện tại

| Đường dẫn | Vai trò |
| --- | --- |
| `src/` | Code agent: điều phối hội thoại, memory, tools, RAG, guardrails, prompts và config. Các package hiện mới có `__init__.py`. |
| `run_eval.py` | Entrypoint eval harness của team; hiện là placeholder. |
| `scripts/generate_dataset.py` | Entrypoint sinh dataset bằng hai LLM đóng vai; hiện là placeholder. |
| `scripts/validate_dataset.py` | Entrypoint kiểm tra dataset tự sinh; hiện là placeholder. |
| `dataset/btc/` | Gói dữ liệu BTC gốc: catalog, policy, schemas, simulator, ASR và test set mẫu. Giữ nguyên nội dung gói này. |
| `dataset/generated/` | Nơi dành cho dataset do team sinh. |
| `evals/` | Khu vực code đánh giá: nơi phát triển eval harness của team, cùng script chấm tham chiếu, mock tools và trace mẫu của BTC. Hiện mới có phần tham chiếu BTC; bản gốc vẫn ở `dataset/btc/eval/`. |
| `evals/runs/` | Trace mẫu và báo cáo chạy thử. |
| `tests/` | Nơi dành cho test code của team. |
| `docs/` | Tài liệu kiến trúc, dữ liệu và tool contract. |
| `outputs/` | Kết quả chạy cục bộ; thư mục này được Git bỏ qua. |

## Cài đặt

Yêu cầu Python 3.12 và `uv` (phiên bản Python được khai báo trong `.python-version` và `pyproject.toml`). Từ thư mục gốc repository:

```powershell
uv sync
```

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
