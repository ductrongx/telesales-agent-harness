# Đánh giá Memio

Chạy lệnh từ thư mục gốc sau khi hoàn tất [cài đặt](../SETUP.md). Đặt kết quả của mỗi lần đo trong thư mục mới dưới `runs/`. Agent, simulator và LLM Judge có thể gọi dịch vụ trả phí. Trace có thể chứa tham số nghiệp vụ và định danh khách, nên chỉ dùng dữ liệu thử được phép chia sẻ.

## 1. So sánh tác động của bộ nhớ

`full` nạp lại thông tin khách giữa các cuộc. `baseline_no_memory` giữ nguyên model và công cụ nhưng bắt đầu mỗi cuộc với bộ nhớ khách trống. Ví dụ sau chạy 7 kịch bản mẫu của ban tổ chức.

```sh
uv run --no-sync python run_eval.py --scenarios dataset/btc/test_set/public_sample --configs full baseline_no_memory --model fast --workers 1 --out runs/demo
uv run --no-sync python -X utf8 evals/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace runs/demo/full.jsonl --baseline runs/demo/baseline_no_memory.jsonl --out runs/demo/report.json
```

Mở `runs/demo/report.json` và so sánh tỷ lệ hoàn thành (TSR), hỏi lại (RQR), sử dụng dữ kiện trước đó (CCR) và phát ngôn sai (HR). Để chạy trên 50 ca của nhóm, thay đường dẫn kịch bản ở **cả hai lệnh** bằng `dataset/generated/test_set/public`, đồng thời đổi thư mục đầu ra. Từng lần sinh câu trả lời có thể khác nhau. [Báo cáo gốc](../EVALUATION_REPORT.md) ghi phiên bản và mẫu số của đợt đo trên README.

Bản [reference_eval.py của BTC](../../dataset/btc/eval/reference_eval.py) được giữ cùng dữ liệu gốc. [Bản dùng trong repo](../../evals/reference_eval.py) có điều chỉnh cho môi trường chạy. Ghi rõ bản đã dùng khi công bố kết quả. Khi đo độ trễ, xem [quy tắc chọn mẫu](../../dataset/btc/eval/huong-dan-do-latency.md).

## 2. Chấm ngữ nghĩa và mô phỏng khách

Dùng trace đã sinh ở mục 1 để xem xét câu trả lời theo từng tiêu chí. Lệnh thứ hai mở một lần chạy độc lập với khách mô phỏng.

```sh
uv run --no-sync python scripts/judge/run_judge_eval.py --run-dir runs/demo --variant full --scenarios dataset/btc/test_set/public_sample
uv run --no-sync python run_simulator.py --scenarios dataset/btc/test_set/public_sample --scenario-ids SAMPLE-01 --seeds 1 --config full --model fast --sim-model fast --out runs/simulator-demo
```

Bộ chấm ngữ nghĩa phân tích hội thoại và chỉ ra bằng chứng. Kết quả này được báo cáo riêng với điểm nghiệp vụ từ bộ chấm tham chiếu. Xem [thiết kế Judge](../evaluation/judge/DESIGN.md) và [simulator](../../src/ecommerce_callcenter_agent/simulator/README.md).

## 3. Truy xuất chính sách

```sh
uv run --no-sync python scripts/eval/run_rag_eval.py --qa rag/qa_labeled.json --call-date 2026-10-15 --model jina-v3 --mode hybrid --audit-evidence --out runs/rag-demo
uv run --no-sync python evals/reference_eval.py --rag runs/rag-demo/results/rag_results.json --out runs/rag-demo/report.json
```

Đọc Recall@3, Recall@5 và kết quả từ chối. `--audit-evidence` giữ mã đoạn đã truy xuất để kiểm tra cả những câu agent từ chối trả lời.

## 4. Nhận dạng giọng nói và hotline

Bốn bản ghi D01–D04 là âm thanh tổng hợp theo mẫu công khai. Tên file phải trùng ID trong ground truth.

```sh
uv run --no-sync python scripts/eval/run_asr_eval.py --ground-truth dataset/btc/asr/ground_truth.json --audio-dir dataset/btc/asr/synthetic_audio --out runs/asr-demo
uv run --no-sync python evals/reference_eval.py --asr runs/asr-demo --out runs/asr-demo/report.json
```

Để kiểm tra nhanh WebRTC sau khi [cài voice](../SETUP.md#voice-realtime), chạy hai cuộc giới hạn hai lượt.

```sh
uv run --no-sync python scripts/eval/run_voice_eval.py --max-calls 2 --max-turns 2 --concurrency 1 --skip 0 --out runs/voice-demo
```

Đây là kiểm tra loopback. Khi thử thiết bị thật, mở trang khách và dùng micro. Phân biệt thời gian đến âm thanh đầu tiên với thời gian đến câu trả lời có nội dung.

## 5. Duyệt thay đổi và kiểm thử

Xem [quy trình cải tiến](improvement.md) để tạo phiên bản ứng viên, chạy so sánh A/B và duyệt thay đổi. Các lệnh sau kiểm tra hành vi phần mềm, độc lập với việc tính điểm hội thoại.

```sh
uv run --no-sync python -X utf8 -m unittest discover -s tests -t .
node ui/tests/run.cjs
```

Một số test khởi động MCP qua tiến trình con hoặc cần tài nguyên model. Bộ kiểm thử UI dùng dữ liệu mô phỏng theo mặc định. Xem [cách kết nối backend thật](../../ui/tests/README.md).
