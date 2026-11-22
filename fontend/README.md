# Frontend — SUDO CODE 2026

Giao diện Customer Operations cho khách hàng và nhân viên, xây dựng bằng HTML, CSS và JavaScript thuần. Thư mục có tên `fontend/` theo cấu trúc hiện tại của dự án.

> **Báo cáo tích hợp đầy đủ** (bảng mapping từng màn hình ↔ endpoint ↔ bằng chứng kiểm thử):
> [INTEGRATION_REPORT.md](INTEGRATION_REPORT.md). Kiểm thử: [tests/README.md](tests/README.md).

## Trạng thái hiện tại

- **Đã làm:** giao diện khách (`/chat`) và nhân viên (`/workspace`), hội thoại, hàng đợi, cuộc gọi, kênh, liên hệ, audio, tài liệu RAG, skills, cải tiến và Playground. Có chế độ demo cục bộ với dữ liệu mẫu.
- **Đã nối một phần với FastAPI:** mã frontend gọi các endpoint hội thoại, bàn giao, audio và đề xuất cải tiến. FastAPI và Agent Harness đã có mã nguồn trong repo; việc có mã tích hợp không có nghĩa là toàn bộ luồng đã được kiểm thử đầu-cuối.
- **Chưa hoàn thiện:** xác thực và phân quyền thực sự; tổng đài / thoại thời gian thực; API xuất bản tài liệu RAG, skills và tiếp nhận phản hồi. Trang cuộc gọi, kênh và liên hệ hiện tổng hợp từ hội thoại đã tải; không phải công cụ quản trị riêng.
- **Đã nghiệm thu đầu-cuối với FastAPI thật (2026-11-22):** khách nhắn tin → Agent trả lời có dùng commerce/RAG; Identity Resolver nhận ra khách trong CRM (`C001`) và Memory trả hồ sơ, lịch sử, giá đã báo; **AI tự tạo bàn giao** → nhân viên nhận phiên → trả lời → kết thúc; SSE thật đẩy sự kiện `conversation.closed`; phân trang trên 61 hội thoại; duyệt đề xuất C.5 ghi đúng người duyệt và lý do.
- **Audio đã chạy trọn pipeline (2026-11-22):** cài `sherpa-onnx==1.13.8` và chạy `scripts/download_diarization_models.py` là đủ — một bản ghi 61 giây hai người nói đi qua Upload → ASR (`small`, `vi`) → Diarization → Alignment → Perception → 200 `completed` trong 50,3 giây, UI hiện số người nói, 17 lượt kèm `speaker_id` và bảng thời gian. Cách bật và hai chỗ chặn gặp phải: [INTEGRATION_REPORT.md §5b](INTEGRATION_REPORT.md).
- **Giới hạn còn lại:** độ chính xác ASR/Perception trên tiếng Việt **chưa kiểm chứng** (bản ghi kiểm thử là TTS giọng tiếng Anh, transcript sai nặng nên không trích được dữ kiện); Playground chạy thật và `POST /improvement/c5-demo` không nối vì tốn chi phí mô hình; ghi chú nội bộ, phản hồi, xuất bản RAG/Skills, release C.5 chưa có endpoint; **chưa có xác thực nên chưa sẵn sàng production**.
- **Bộ kiểm thử:** `node fontend/tests/run.cjs` — 98 trường hợp ngoại tuyến, 121 khi có backend thật kèm dữ liệu kiểm thử.

Trong Playground, **xem trước cục bộ** phân tích bằng luật, không phải câu trả lời của Agent. Chế độ chạy thật dùng API, chỉ chạy sau khi bật cho phép ghi và có thể tạo dữ liệu, phát sinh chi phí.

## Xem UI không cần backend

Tại thư mục gốc dự án, chạy trong PowerShell:

```powershell
cd "D:\Research\Sudo_Code_2026\ecommerce-callcenter-agent"
python .\fontend\serve.py 5173
```

Giữ terminal chạy và mở:

- Giao diện nhân viên: [http://127.0.0.1:5173/workspace](http://127.0.0.1:5173/workspace)
- Giao diện khách: [http://127.0.0.1:5173/chat](http://127.0.0.1:5173/chat)

Không cần FastAPI để xem bố cục. Khi chưa cấu hình hoặc chưa chạy backend, các vùng cần dữ liệu sẽ trống hoặc báo lỗi kết nối.

## Xem demo UI có dữ liệu mẫu

Chạy cùng lệnh frontend ở trên, sau đó mở:

- Nhân viên: [http://127.0.0.1:5173/workspace?demo=1](http://127.0.0.1:5173/workspace?demo=1)
- Khách: [http://127.0.0.1:5173/chat?demo=1](http://127.0.0.1:5173/chat?demo=1)

Chế độ này dùng bộ mẫu trong `assets/demo.js`, **không phải dataset BTC**. Hội thoại, phản hồi, bàn giao và kết quả audio là mô phỏng trong trình duyệt; không gọi Agent hoặc ghi database. Tải lại trang sẽ khôi phục dữ liệu mẫu. Để quay lại chế độ FastAPI, mở đường dẫn không có `?demo=1`.

## Kết nối FastAPI cục bộ

Chạy backend và frontend trong **hai terminal riêng**. Ví dụ dưới đây dùng database cục bộ tại `data/`; nếu đã có database cần sử dụng, thay bằng đường dẫn phù hợp. Backend cũng đọc cấu hình từ `.env`; các biến PowerShell bên dưới có ưu tiên trong terminal đang chạy.

```powershell
# Terminal 1 — từ thư mục gốc dự án
$env:API_CHAT_DB = "data/chat.sqlite3"
$env:API_MEMORY_DB = "data/memory.sqlite3"
$env:API_CORS_ORIGINS = "http://127.0.0.1:5173"
.\.venv\Scripts\python.exe -m ecommerce_callcenter_agent.main
```

```powershell
# Terminal 2 — từ thư mục gốc dự án
python .\fontend\serve.py 5173
```

Mở [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) để kiểm tra FastAPI. Trong UI nhân viên, vào **Cài đặt & Giao diện**, nhập địa chỉ `http://127.0.0.1:8000`, mã nhân viên và bấm **Lưu & kết nối**. Dùng đúng origin frontend đã cấu hình CORS. Mã nhân viên hiện chỉ là mã tự khai, không phải đăng nhập.

Nếu báo `WinError 10048`, cổng đã có tiến trình sử dụng; kiểm tra backend đang chạy trước khi mở thêm một phiên. Dừng từng server bằng `Ctrl+C` trong terminal tương ứng.

## Cấu trúc chính

| File | Vai trò |
|---|---|
| `index.html` | Điểm vào ứng dụng |
| `assets/app.js` | Điều hướng, giao diện và kết nối FastAPI |
| `assets/styles.css` | Giao diện và bố cục responsive |
| `assets/demo.js` | Dữ liệu và thao tác mô phỏng của chế độ demo |
| `serve.py` | Server frontend cục bộ, hỗ trợ mở trực tiếp và tải lại route |
| `tests/` | Bộ kiểm thử chạy bằng Node: giao diện, hợp đồng API, trạng thái, Demo Mode, backend thật |
| `INTEGRATION_REPORT.md` | Bảng mapping UI ↔ endpoint ↔ module ↔ bằng chứng kiểm thử |

## Lưu phiên bản và bước tiếp theo

Có thể đưa mã frontend, FastAPI, Agent, Memory/MCP, dữ liệu mock được phép chia sẻ, test và tài liệu lên GitHub trước khi hoàn thiện. Không đưa `.env`, API key, database thật hoặc log chứa dữ liệu nhạy cảm vào repository. Kiểm tra `git status` và `.gitignore` trước khi chọn file; `.gitignore` không tự loại bỏ dữ liệu nhạy cảm đã được Git theo dõi.

Các bước tiếp theo là kiểm thử các luồng `UI → FastAPI → dịch vụ mock / Agent` với dữ liệu kiểm thử phù hợp; hoàn thiện các tích hợp còn thiếu; sau đó kiểm thử đầu-cuối và bổ sung xác thực, phân quyền trước khi triển khai. Chế độ `?demo=1` hiện chạy mock **trong trình duyệt**, không phải mock service phía FastAPI.
