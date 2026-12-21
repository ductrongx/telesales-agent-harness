# Dữ liệu của Memio

| Thư mục | Nguồn và vai trò |
| --- | --- |
| [btc/](btc/README.md) | Gói của ban tổ chức SUDO CODE 2026. Catalog, chính sách, CRM mẫu, schema và nghiệp vụ tham chiếu được dùng khi chạy backend. |
| [generation/](generation/README.md) | Mã sinh hội thoại, nhãn, dữ liệu giọng nói và đầu vào do nhóm chuẩn bị. Các lệnh được tập hợp tại [scripts/dataset](../scripts/dataset/). |
| [generated/](generated/README.md) | Dữ liệu tổng hợp, nhãn ASR, catalog mở rộng và kịch bản đánh giá. Các gói âm thanh lớn được lưu riêng. |

## Chọn đầu vào

- **Thử nhanh** với [7 kịch bản mẫu](btc/test_set/public_sample/). Đây là đầu vào mặc định của trình đánh giá hội thoại.
- **So sánh bộ nhớ** với [50 kịch bản công khai](generated/test_set/public/) của nhóm. Chạy hai cấu hình trên cùng thư mục và cùng phiên bản bộ chấm.
- **Kiểm tra ASR** với [4 tệp WAV tổng hợp](btc/asr/synthetic_audio/) do nhóm tạo theo kịch bản công khai.
- **Kiểm tra truy xuất** với [bộ câu hỏi chính sách](btc/rag/qa_labeled.json). Bộ chấm trong `evals/` cũng sử dụng bản tương ứng tại [rag/qa_labeled.json](../rag/qa_labeled.json).

Bộ 12 kịch bản nội bộ của nhóm được lưu riêng. Các tệp gốc dùng để sinh dữ liệu có thể chứa cùng tình huống, vì vậy hãy dùng một tập độc lập nếu cần đo khả năng tổng quát hóa. Không trộn dữ liệu khách thật vào fixture, log, notebook hoặc ảnh minh họa.

Xem [phương pháp tạo dữ liệu](../docs/DATASET.md) và [cách chạy đánh giá](../docs/guides/evaluation.md).
