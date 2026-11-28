# Frontend — SUDO CODE 2026

Giao diện Customer Operations cho khách hàng và nhân viên, xây dựng bằng HTML, CSS và JavaScript thuần. Thư mục có tên `frontend/` theo cấu trúc hiện tại của dự án.

> **Báo cáo tích hợp đầy đủ** (bảng mapping từng màn hình ↔ endpoint ↔ bằng chứng kiểm thử):
> [INTEGRATION_REPORT.md](INTEGRATION_REPORT.md). Kiểm thử: [tests/README.md](tests/README.md).

## Trạng thái hiện tại

- **Đã làm:** giao diện khách (`/chat`) và nhân viên (`/workspace`), hội thoại, hàng đợi, cuộc gọi, kênh, liên hệ, audio, tài liệu Policy, skills, cải tiến và Playground. Có chế độ demo cục bộ với dữ liệu mẫu.
- **Đã nối một phần với FastAPI:** mã frontend gọi các endpoint hội thoại, bàn giao, audio và đề xuất cải tiến. FastAPI và Agent Harness đã có mã nguồn trong repo; việc có mã tích hợp không có nghĩa là toàn bộ luồng đã được kiểm thử đầu-cuối.
- **Chưa hoàn thiện:** tổng đài / thoại thời gian thực; API xuất bản tài liệu Policy, skills và tiếp nhận phản hồi. Trang cuộc gọi, kênh và liên hệ hiện tổng hợp từ hội thoại đã tải; không phải công cụ quản trị riêng.
- **Đã nghiệm thu đầu-cuối với FastAPI thật (2026-11-22):** khách nhắn tin → Agent trả lời có dùng commerce/RAG; Identity Resolver nhận ra khách có hồ sơ trong CRM và Memory trả hồ sơ, lịch sử, giá đã báo; **AI tự tạo bàn giao** → nhân viên nhận phiên → trả lời → kết thúc; SSE thật đẩy sự kiện `conversation.closed`; phân trang trên 61 hội thoại; duyệt đề xuất C.5 ghi đúng người duyệt và lý do.
- **Chạy chung với backend bằng một lệnh (2026-11-22):** FastAPI phục vụ luôn HTML/CSS/JS và mọi route `/chat`, `/workspace/*`; giao diện gọi API cùng origin nên không cần `serve.py` và không cần CORS.
- **Audio:** trang Bản ghi dùng pipeline ASR local của benchmark. Xem [Phân tích bản ghi](#phân-tích-bản-ghi) để cài model và chạy.
- **Giới hạn còn lại:** Playground chạy thật và `POST /improvement/c5-demo` không nối vì tốn chi phí mô hình; phản hồi, xuất bản RAG/Skills, release C.5 chưa có endpoint.
- **Bộ kiểm thử:** `node frontend/tests/run.cjs` — 98 trường hợp ngoại tuyến, 121 khi có backend thật kèm dữ liệu kiểm thử.

Trong Playground, **xem trước cục bộ** phân tích bằng luật, không phải câu trả lời của Agent. Chế độ chạy thật dùng API, chỉ chạy sau khi bật cho phép ghi và có thể tạo dữ liệu, phát sinh chi phí.

## Phạm vi: không có đăng nhập và phân quyền

Chốt ngày 2026-11-22: đợt phát triển này **không làm Authentication/Authorization** — không đăng
nhập/đăng xuất, không tài khoản và vai trò (Admin / Staff / Manager), không JWT, OAuth hay RBAC,
không thêm API, bảng database hay middleware xác thực. Đây là quyết định phạm vi, không phải việc
còn thiếu, nên nó không nằm trong điều kiện hoàn thành của đợt này.

`staff_id` tiếp tục dùng như **định danh nghiệp vụ**: nhận bàn giao, phân công, gửi tin của nhân
viên. Backend vẫn kiểm `assigned_staff_id` nên hai nhân viên không thể cùng tiếp nhận một phiên
(lần nhận thứ hai trả 409 và giao diện báo người khác đã nhận).

`staff_id` không phải bằng chứng danh tính. Khi chưa có lớp bảo vệ truy cập nào khác, chạy hệ
thống trong môi trường phát triển hoặc mạng nội bộ đáng tin cậy.

## Chạy cả UI và API bằng một lệnh

FastAPI phục vụ luôn `index.html`, `assets/` và mọi route của giao diện, nên **một tiến trình,
một cổng** là đủ. Tại thư mục gốc dự án:

```powershell
$env:API_CHAT_DB = "data/chat.sqlite3"
$env:API_MEMORY_DB = "data/memory.sqlite3"
.\.venv\Scripts\python.exe -m ecommerce_callcenter_agent.main
```

Rồi mở:

- Giao diện nhân viên: [http://127.0.0.1:8000/workspace](http://127.0.0.1:8000/workspace)
- Giao diện khách: [http://127.0.0.1:8000/chat](http://127.0.0.1:8000/chat)
- OpenAPI: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

Ô **Địa chỉ API** trong Cài đặt để trống nghĩa là dùng cùng origin với trang đang mở — không cần
nhập gì, và không cần `API_CORS_ORIGINS`. Chỉ nhập địa chỉ khi backend nằm ở origin khác. Mã nhân
viên vẫn phải tự khai: theo phạm vi đã chốt, hệ thống không có đăng nhập (xem **Phạm vi** bên dưới).

Phần phục vụ tĩnh nằm trong `api/app.py` (`mount_ui`): route nghiệp vụ đăng ký trước nên giao diện
không che endpoint nào, `/openapi.json` vẫn đúng 20 operation, và đường dẫn asset không tồn tại
trả 404 chứ không trả HTML.

## Phân tích bản ghi

Tại thư mục gốc, cài model upload bằng PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\voice\setup_models.py --stt-only
.\.venv\Scripts\python.exe scripts\download_diarization_models.py
```

Khởi động lại backend và mở `/workspace/recordings`. Chọn tệp, kênh và ngày cuộc gọi rồi gửi để xem transcript, người nói và mốc thời gian từng lượt, cùng các entity đã trích. Mặc định dùng Zipformer, Sherpa adaptive và luật trích xuất cục bộ như benchmark `--local-extractor`. Biến `API_AUDIO_EXTRACTOR=llm` bật trích xuất qua model đã cấu hình.

## Xem UI không cần backend

Chỉ để xem bố cục, không có dữ liệu:

```powershell
python .ontend\serve.py 5173
```

Ở chế độ này trang nằm trên cổng 5173 còn API ở cổng khác, nên phải vào **Cài đặt & Giao diện**
nhập `http://127.0.0.1:8000`, và backend phải bật `API_CORS_ORIGINS=http://127.0.0.1:5173`.

## Xem demo UI có dữ liệu mẫu

Thêm `?demo=1` vào đường dẫn, dùng được với cả hai cách chạy ở trên:

- Nhân viên: [http://127.0.0.1:8000/workspace?demo=1](http://127.0.0.1:8000/workspace?demo=1)
- Khách: [http://127.0.0.1:8000/chat?demo=1](http://127.0.0.1:8000/chat?demo=1)

## Chạy tách hai cổng (không bắt buộc)

Chỉ cần khi muốn sửa frontend mà không khởi động lại backend; chạy hai terminal riêng. Ví dụ dưới đây dùng database cục bộ tại `data/`; nếu đã có database cần sử dụng, thay bằng đường dẫn phù hợp. Backend cũng đọc cấu hình từ `.env`; các biến PowerShell bên dưới có ưu tiên trong terminal đang chạy.

```powershell
# Terminal 1 — từ thư mục gốc dự án
$env:API_CHAT_DB = "data/chat.sqlite3"
$env:API_MEMORY_DB = "data/memory.sqlite3"
$env:API_CORS_ORIGINS = "http://127.0.0.1:5173"
.\.venv\Scripts\python.exe -m ecommerce_callcenter_agent.main
```

```powershell
# Terminal 2 — từ thư mục gốc dự án
python .\frontend\serve.py 5173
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
| `serve.py` | Server tĩnh tuỳ chọn khi muốn chạy frontend tách khỏi backend |
| `tests/` | Bộ kiểm thử chạy bằng Node: giao diện, hợp đồng API, trạng thái, Demo Mode, backend thật |
| `INTEGRATION_REPORT.md` | Bảng mapping UI ↔ endpoint ↔ module ↔ bằng chứng kiểm thử |

## Lưu phiên bản và bước tiếp theo

Có thể đưa mã frontend, FastAPI, Agent, Memory/MCP, dữ liệu mock được phép chia sẻ, test và tài liệu lên GitHub trước khi hoàn thiện. Không đưa `.env`, API key, database thật hoặc log chứa dữ liệu nhạy cảm vào repository. Kiểm tra `git status` và `.gitignore` trước khi chọn file; `.gitignore` không tự loại bỏ dữ liệu nhạy cảm đã được Git theo dõi.

Các bước tiếp theo là kiểm thử các luồng `UI → FastAPI → dịch vụ mock / Agent` với dữ liệu kiểm thử phù hợp; hoàn thiện các tích hợp còn thiếu; sau đó kiểm thử đầu-cuối. Chế độ `?demo=1` hiện chạy mock **trong trình duyệt**, không phải mock service phía FastAPI.
