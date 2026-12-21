# Lệnh vận hành và kiểm thử

Chạy các lệnh từ thư mục gốc sau khi [cài đặt môi trường](../docs/SETUP.md). Dùng `uv run --no-sync python <đường-dẫn> --help` để xem tham số của từng trình chạy. Việc chạy agent, simulator hoặc LLM Judge có thể phát sinh phí nhà cung cấp.

| Thư mục | Điểm bắt đầu | Mục đích |
| --- | --- | --- |
| [setup.py](setup.py) | `uv run --no-sync python scripts/setup.py --check` | Kiểm tra cấu hình và model mà không tải thêm |
| [dataset/](dataset/) | [generate_dataset.py](dataset/generate_dataset.py), [generate_label_test.py](dataset/generate_label_test.py) | Sinh hội thoại và gán nhãn theo hợp đồng nghiệp vụ |
| [eval/](eval/) | [run_asr_eval.py](eval/run_asr_eval.py), [run_rag_eval.py](eval/run_rag_eval.py), [run_voice_eval.py](eval/run_voice_eval.py) | Đo nhận dạng giọng nói, truy xuất chính sách và hotline |
| [judge/](judge/) | [run_judge_eval.py](judge/run_judge_eval.py) | Chấm ngữ nghĩa và xem bằng chứng từ trace |
| [improvement/](improvement/) | [run_c5_eval.py](improvement/run_c5_eval.py), [c5_ab_report.py](improvement/c5_ab_report.py) | So sánh hai phiên bản trên cùng tập kịch bản |
| [audio/](audio/) | [extract_recording.py](audio/extract_recording.py) | Xử lý bản ghi và kiểm tra tách người nói |
| [voice/](voice/) | [setup_models.py](voice/setup_models.py) | Chuẩn bị STT, TTS và đo từng thành phần realtime |
| [dev/](dev/) | [chat_memory.py](dev/chat_memory.py), [dev_workspace.py](dev/dev_workspace.py) | Thử bộ nhớ và Workspace với dữ liệu phát triển |

## Hội thoại và simulator

[run_eval.py](../run_eval.py) chạy kịch bản có sẵn. [run_simulator.py](../run_simulator.py) tạo lượt khách bằng mô hình. Cả hai giữ nguyên đường dẫn ở gốc repo. Xem [hướng dẫn đánh giá](../docs/guides/evaluation.md) để chọn đầu vào và bộ chấm.

Trên PowerShell, [run_btc_eval.ps1](eval/run_btc_eval.ps1) chạy hai cấu hình và chấm điểm, [run_simulator.ps1](eval/run_simulator.ps1) chạy simulator, [run_usage.ps1](eval/run_usage.ps1) tóm tắt token. [run_llm_judge.ps1](eval/run_llm_judge.ps1) nhận `-RunDir` hoặc `-Trace`. Ví dụ sau dùng thư mục đã có trace.

```powershell
./scripts/eval/run_llm_judge.ps1 -RunDir runs/demo
```

Mỗi lần đo nên dùng một thư mục mới trong `runs/`. Các chỉ mục và tệp trung gian nằm trong `outputs/`. Giữ cơ sở dữ liệu, khóa và trace thô trên máy cá nhân.
