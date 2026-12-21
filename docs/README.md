# Tài liệu Memio

Memio là trợ lý bán hàng tiếng Việt hỗ trợ tiếp nối hội thoại và chuyển phiên cho nhân viên. Nếu lần đầu xem dự án, hãy [mở giao diện mẫu](../ui/README.md) và chọn phiên Zalo OA đang chờ tiếp nhận. Khung bên phải cho biết thông tin khách đã cung cấp và câu hỏi nhân viên cần xử lý.

## Bắt đầu

| Mục tiêu | Tài liệu |
| --- | --- |
| Xem thử mà chưa cài model | [Giao diện khách và Workspace](../ui/README.md) |
| Chạy agent, tải model hoặc khắc phục lỗi | [Cài đặt trên máy cá nhân](SETUP.md) |
| Theo dõi một lượt hội thoại từ API đến công cụ | [Kiến trúc hệ thống](ARCHITECTURE.md) |
| Hiểu dữ liệu nào dùng để đánh giá | [Nguồn dữ liệu và giới hạn](DATASET.md) · [Cấu trúc dữ liệu](../dataset/README.md) |
| Chạy lại phép so sánh có và không có bộ nhớ | [Hướng dẫn đánh giá](guides/evaluation.md) · [Báo cáo kết quả](EVALUATION_REPORT.md) |

## Thiết kế theo thành phần

- [Bộ nhớ và nhận diện khách](specs/memory-architecture.md) giải thích cách dùng lại dữ kiện và xử lý trường hợp nhiều người dùng chung số điện thoại.
- [Công cụ MCP](specs/mcp-tools.md) mô tả dữ liệu đầu vào, đầu ra và quyền thực hiện thao tác nghiệp vụ.
- [Truy xuất chính sách](specs/policy-rag.md) trình bày cách chọn tài liệu theo hiệu lực và quyền đọc.
- [Hotline và Copilot](specs/voice-and-copilot.md) mô tả âm thanh hai chiều, bàn giao và hỗ trợ nhân viên.
- [Cải tiến từ phản hồi](specs/self-improvement.md) mô tả quy tắc duyệt thay đổi. [Hướng dẫn thao tác](guides/improvement.md) trình bày các bước trên Workspace và dòng lệnh.

## Đọc kết quả cuộc thi

Các ký hiệu BTC, M1, M2 và C.1–C.6 trong tài liệu kỹ thuật xuất phát từ đề bài SUDO CODE 2026. BTC là ban tổ chức. M1 và M2 là các mốc đánh giá của cuộc thi. Hãy đối chiếu đúng phiên bản model, bộ dữ liệu và thời điểm đo khi so sánh kết quả.

- [Số liệu và phân tích lỗi](EVALUATION_REPORT.md) · [Các ca hội thoại chưa đạt](evaluation/failure-analysis.md) · [Mở rộng catalog](evaluation/catalog.md)
- [Thiết kế LLM Judge](evaluation/judge/DESIGN.md) · [Tệp đối chiếu](evidence/README.md)
- [Nhật ký và đặc tả cũ](archive/README.md) ghi lại các thử nghiệm trước đây. Dùng [danh mục lệnh](../scripts/README.md) để chạy phiên bản hiện tại.
