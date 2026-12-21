# Memio UI

Giao diện dùng HTML, CSS và JavaScript thuần. Trình duyệt tải trực tiếp các tệp trong [assets](assets/). Không cần bước biên dịch.

## Xem dữ liệu mẫu

Từ thư mục gốc repo, chạy lệnh sau với Python 3.12.

```sh
python ui/serve.py 5173
```

1. Mở [Workspace](http://127.0.0.1:5173/workspace?demo=1). Dải **Dữ liệu mẫu** xác nhận giao diện đang mô phỏng trong trình duyệt.
2. Chọn cuộc hội thoại Zalo OA đang chờ tiếp nhận. Đọc câu hỏi bảo hành của khách và xem **Bàn giao** để biết báo giá trước đó.
3. Mở **Hồ sơ** để đối chiếu ngân sách và diện tích phòng. Có thể thử **Tiếp nhận** trên dữ liệu mẫu.
4. Xem [trang khách](http://127.0.0.1:5173/chat?demo=1) hoặc [hàng đợi](http://127.0.0.1:5173/workspace/queue?demo=1).

Dữ liệu mô phỏng nằm trong bộ nhớ của từng trang. Tải lại trang để bắt đầu lại. Hai tab demo có trạng thái riêng. Dùng chế độ có backend nếu cần kiểm tra việc đồng bộ giữa khách và nhân viên.

![Phiên Zalo OA đang chờ nhân viên tiếp nhận](../docs/assets/workspace.png)

## Dùng cùng FastAPI

Sau khi [cài đặt](../docs/SETUP.md), khởi động ứng dụng từ thư mục gốc.

```sh
uv run --no-sync python -m ecommerce_callcenter_agent.main
```

FastAPI phục vụ [trang khách](http://127.0.0.1:8000/chat), [Workspace](http://127.0.0.1:8000/workspace) và [API](http://127.0.0.1:8000/docs) trên cùng cổng. Để trống địa chỉ API trong cài đặt khi chạy cùng máy chủ. Bỏ `?demo=1` để sử dụng backend.

- **Hội thoại và bàn giao** dùng cùng trạng thái phiên trên máy chủ. Server-Sent Events cập nhật tin nhắn và hàng đợi.
- **Hotline** cần các extra `voice` và `tts`, model đã tải, micro và tai nghe. Xem [hướng dẫn voice](../docs/SETUP.md#voice-realtime).
- **Bài học và cải tiến** cần `API_IMPROVEMENT_DB` trong `.env`. Xem [quy trình duyệt](../docs/guides/improvement.md).

`staff_id` là mã nghiệp vụ do người dùng tự khai. Hệ thống chưa xác thực tài khoản hoặc phân quyền. Chỉ dùng trên localhost với dữ liệu thử. Chế độ chạy thật có thể ghi dữ liệu và phát sinh phí LLM.

## Mã nguồn

[Trình phục vụ tĩnh](serve.py) xử lý đường dẫn lồng của ứng dụng. [app.js](assets/app.js) quản lý điều hướng và trạng thái, [demo.js](assets/demo.js) cung cấp dữ liệu mẫu, [copilot.js](assets/copilot.js) xử lý gợi ý cho nhân viên. Xem [hướng dẫn kiểm thử](tests/README.md).
