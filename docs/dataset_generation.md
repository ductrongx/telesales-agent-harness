# Hướng dẫn sinh dataset

Chạy các lệnh dưới đây trong PowerShell, từ thư mục gốc repository. Đây là pipeline sinh hội thoại để phát triển, không phải chạy agent hay đo chất lượng agent.

## 1. Chuẩn bị

```powershell
uv sync
```

Nếu chưa có `.env`, sao chép `.env.example` rồi điền cấu hình:

- `CUSTOMER_LLM_PROVIDER`, `CUSTOMER_LLM_MODEL`: model đóng vai khách.
- `SALES_LLM_PROVIDER`, `SALES_LLM_MODEL`: model đóng vai nhân viên tư vấn.
- `JUDGE_LLM_PROVIDER`, `JUDGE_LLM_MODEL`: model chấm và gán entity hotline; mặc định dùng cấu hình sales nếu không khai báo riêng.
- `OPENAI_API_KEY` / `DEEPSEEK_API_KEY`: key cho provider được chọn. Pipeline hiện hỗ trợ `openai` và `deepseek`.
- `AGENT_GENDER`, `AGENT_REGION`: metadata giọng cho bước TTS sau này.

Không commit `.env` hoặc API key. Chọn model thực tế có quyền truy cập; giá trị trong `.env.example` không bảo đảm model khả dụng với tài khoản của bạn.

**Pipeline generation hiện đọc `.env` qua `dataset/genaration/llm.py`, chưa dùng LiteLLM hay `configs/model.yaml` của stack agent mục tiêu.** Sinh/chấm thật sẽ gọi API và có thể phát sinh chi phí.

## 2. Chuẩn bị seed

Seed nằm trong `dataset/genaration/input_data/`. Generation đọc JSONL, không đọc Excel trực tiếp. Nếu đã có JSONL phù hợp thì bỏ qua bước chuyển đổi; chỉ chạy lại khi Excel thay đổi:

```powershell
uv run python dataset/genaration/convert_excel_to_jsonl.py
```

Converter đọc `dataset_seed.xlsx` và xuất các sheet thành JSONL trong thư mục input. Các nguồn gồm CRM, sản phẩm, tồn kho, khuyến mãi, chính sách, persona, đơn hàng và hành trình/phiên của khách. Giữ nguyên dữ liệu gốc trong `dataset/btc/`.

Luồng sinh dữ liệu:

```text
JSONL seed → Customer/Sales hội thoại → Entity hotline → Judge → Lưu output
```

Các khách có thể chạy song song; các phiên của cùng khách chạy tuần tự và dùng lịch sử đã sinh.

## 3. Lệnh chạy

### Kiểm tra lựa chọn seed, không gọi API hoặc ghi dữ liệu

```powershell
uv run python scripts/generate_dataset.py --dry-run --sample 3
uv run python scripts/generate_dataset.py --dry-run --sample-sessions 20 --shuffle-seed 42
```

### Sinh thử một nhóm nhỏ

```powershell
uv run python scripts/generate_dataset.py --sample 3 --workers 2 --output-dir dataset/generated_v2 --tag v2
```

### Sinh theo ngân sách số phiên, giữ trọn hành trình khách

```powershell
uv run python scripts/generate_dataset.py --sample-sessions 20 --shuffle-seed 42 --workers 4 --output-dir dataset/generated_v5 --tag v5-random20
```

`--sample-sessions` là số phiên tối đa, không bảo đảm luôn đủ đúng số yêu cầu: khách không vừa ngân sách còn lại sẽ bị bỏ qua, không cắt mất lịch sử của khách.

### Chọn khách cụ thể

```powershell
uv run python scripts/generate_dataset.py --customer C001 --workers 1 --output-dir dataset/generated_c001 --tag c001-v1
```

Có thể lặp `--customer` để chọn nhiều khách. Dùng ID tồn tại trong seed.

### Sinh toàn bộ seed

```powershell
uv run python scripts/generate_dataset.py --full --workers 8 --output-dir dataset/generated_full --tag full-v1
```

### Kiểm tra cấu trúc output

```powershell
uv run python scripts/validate_dataset.py --output-dir dataset/generated_v2
```

Validator kiểm tra schema và liên kết transcript hotline, không gọi API và không ghi dữ liệu. Kết quả `valid: true` không chứng minh nội dung hội thoại hoặc nhãn nghiệp vụ đúng.

### Chấm lại dữ liệu đã có, không sinh lại hội thoại

```powershell
uv run python scripts/generate_dataset.py --customer C001 --review-existing --output-dir dataset/generated_c001 --tag judge-v2
```

Lệnh vẫn gọi judge API, thêm nhận xét vào log và cập nhật summary; không sửa hội thoại/entity đã lưu.

### Xem toàn bộ tùy chọn

```powershell
uv run python scripts/generate_dataset.py --help
```

## 4. Tùy chọn cần nhớ

| Tùy chọn | Ý nghĩa |
| --- | --- |
| `--sample N` | Chọn N khách đầu; mặc định 1 khách. |
| `--sample-sessions N` | Chọn tối đa N phiên, giữ trọn các phiên của từng khách được chọn. |
| `--customer ID` | Chọn khách cụ thể; có thể lặp lại. |
| `--full` | Chọn toàn bộ khách. Bốn cách chọn trên không dùng cùng nhau. |
| `--shuffle-seed 42` | Trộn khách có thể tái lập trước khi chọn mẫu. |
| `--offset N` | Bỏ qua N khách trước khi chọn. |
| `--workers N` | Số khách sinh đồng thời, mặc định 8; dùng 1 để chạy tuần tự. |
| `--max-pairs N` | Giới hạn số cặp khách–sales trong một phiên, mặc định 8. |
| `--output-dir PATH` | Thư mục output; mặc định `dataset/generated/`. |
| `--tag LABEL` | Nhãn lần chạy trong review log, không tự tạo thư mục riêng. |
| `--min-score N` | Ngưỡng phân loại judge 1–5, mặc định 4; không tự sinh lại phiên điểm thấp. |
| `--dry-run` | Chỉ đọc seed và in lựa chọn, không gọi API/ghi output. |
| `--review-existing` | Chấm lại output đã có. |
| `--overwrite` | Sinh lại các phiên của khách được chọn, thay kết quả tương ứng; không dùng cùng `--review-existing`. |

## 5. Output và cách đọc

```text
<output-dir>/
├── conversations/<customer_id>.json
├── asr/ground_truth.json
├── judge_reviews.jsonl
└── judge_summary.json
```

- **Conversation:** chat chứa các turns; phiên hotline chứa đường dẫn audio dự kiến và metadata phiên.
- **Ground truth:** transcript hotline và entity để làm TTS/ASR. Pipeline này **chưa tạo file WAV**; `audio_path` không chứng minh audio đã tồn tại.
- **Review log:** lịch sử điểm, nhận xét, issues, tag và lý do dừng phiên.
- **Summary:** điểm mới nhất theo phiên, điểm trung bình, phiên dưới ngưỡng và phiên chưa chấm.

Điểm thấp vẫn được lưu để phân tích. Đọc dẫn chứng trong review và kiểm tra hội thoại trước khi sửa prompt; điểm judge không phải kết quả evaluation của agent.

## 6. Chạy tiếp và cải thiện dữ liệu

- Chạy lại cùng lệnh sẽ bỏ qua phiên đã lưu và sinh phần còn thiếu, dùng transcript cũ làm lịch sử.
- `Ctrl+C` dừng lượt gọi mới và chờ các request đang chạy; phần đã hoàn tất được lưu. Chạy lại cùng lệnh để tiếp tục.
- Tiến độ `Saved` đếm phiên đã ghi; `awaiting save` nghĩa là chưa ghi xong.
- Khi đổi prompt ở `dataset/genaration/prompts.py`, dùng **output directory mới** để giữ bản cũ và so sánh. Chỉ dùng `--overwrite` khi chủ động muốn thay dữ liệu cũ.
- `--tag` chỉ gắn nhãn review, không buộc sinh lại dữ liệu đã tồn tại.
- Sinh mẫu nhỏ → đọc issues → sửa quy tắc prompt chung → sinh lại cùng nhóm ở thư mục mới → kiểm tra thêm các persona/kênh khác → chạy full.
- Nếu đổi rubric/prompt judge, chấm hai bản bằng cùng rubric trước khi so sánh điểm.

Chi tiết về context, phong cách hội thoại và pipeline: [hướng dẫn generation hiện có](../dataset/genaration/README.md).
