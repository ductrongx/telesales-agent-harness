# Bước 04 — API `/voice/*`, SSE, nối vào `Services` (A6)

## Mục tiêu
Frontend có đủ endpoint để làm giao diện **trước khi có âm thanh thật**: tạo cuộc gọi, nghe sự kiện, gửi lời khách
dạng chữ (gõ thay lời nói — cũng là cách demo một máy và cách nhân viên thử kịch bản), kết thúc.

## Điều kiện trước
Bước 01–03.

## Việc cần làm
1. File mới `src/ecommerce_callcenter_agent/voice/app.py` (router `/voice`):

   | Method | Path | Bước này |
   |---|---|---|
   | `POST` | `/voice/calls` | Tạo conversation `hotline` + `VoiceCall`, chạy lượt mở đầu |
   | `GET` | `/voice/calls` | Cuộc gọi đang diễn ra |
   | `GET` | `/voice/calls/{id}/events` | SSE đẩy từ `EventBus` (không poll SQLite), hỗ trợ `Last-Event-ID` |
   | `POST` | `/voice/calls/{id}/utterance` | Lời khách dạng chữ → `bridge.customer_turn` (cùng đường với STT) |
   | `POST` | `/voice/calls/{id}/hangup` | Kết thúc, đóng phiên (ghi episodic) |
   | `POST` | `/voice/calls/{id}/offer` | **Khung** SDP — trả 501 tới bước 07 |
   | `POST` | `/voice/calls/{id}/takeover`, `/staff/say`, `/staff/offer`, `/release` | **Khung** — làm ở bước 08 |

2. `src/ecommerce_callcenter_agent/api/services.py`: thêm `voice` vào `Services`; dựng `VoiceService` khi khởi động
   (registry, bridge, STT/TTS thật nếu model sẵn sàng); model thiếu → endpoint cần âm thanh trả **503
   `voice_unavailable`**, endpoint chữ vẫn chạy.
3. `src/ecommerce_callcenter_agent/api/app.py`: `include_router` trước `mount_ui`; thêm route UI `/workspace/calls/...`
   nếu cần phục vụ.
4. `tests/test_api_ui.py`: cập nhật số operation (đang 28) và danh sách route UI.

## Test (`tests/test_api_voice.py`, `TestClient`/httpx + runtime giả)
- Tạo cuộc gọi → SSE nhận `call.state`, `brief.ready`, `agent.sentence` của lời chào.
- Gửi `utterance` → SSE nhận `transcript.final`, `turn.commit`, câu trả lời, `latency.turn`.
- `hangup` → `call.state=ended`, conversation đóng.
- Model thiếu → `offer` trả 503 có mã lỗi; `utterance` vẫn chạy.
- **Cổng:** toàn bộ unit test (≈ 30 phút) + snapshot prompt chat.

## Xong khi
Có thể "gọi" bằng chữ qua curl/OpenAPI và thấy sự kiện trên SSE; toàn bộ unit test qua.
