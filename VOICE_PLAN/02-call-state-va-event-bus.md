# Bước 02 — Máy trạng thái cuộc gọi và bus sự kiện (A5)

## Mục tiêu
Một đối tượng `VoiceCall` giữ toàn bộ vòng đời một cuộc gọi (§6.2 thiết kế) và phát sự kiện (§10.3) cho nhiều
người nghe cùng lúc: data channel của khách, SSE của nhân viên, trace.

## Điều kiện trước
Bước 01.

## Việc cần làm
File mới: `src/ecommerce_callcenter_agent/voice/call.py`.

1. `CallState` theo `events.CALL_STATES`; bảng chuyển trạng thái hợp lệ (connecting → identifying → greeting →
   listening ⇄ thinking ⇄ speaking; → handoff_pending → staff_active; mọi trạng thái → ended). Chuyển sai = lỗi
   tại chỗ, không âm thầm.
2. `EventBus`: `subscribe() -> asyncio.Queue`, `publish(event)` (qua `events.make_event`), giữ ~200 sự kiện gần nhất
   để người vào muộn (nhân viên mở màn hình giữa chừng) nhận lại được; hàng đợi người nghe chậm bị giới hạn kích thước
   (bỏ cũ nhất, không chặn cuộc gọi).
3. `VoiceCall`: `call_id`, `conversation_id`, `phone`, `call_date`, `state`, `bus`, `turns` (lịch sử `TurnClock`),
   `filler` (`FillerComposer` riêng mỗi cuộc gọi), `created_at`; `transition(state)` phát `call.state`.
4. `CallRegistry`: tạo / lấy / liệt kê / kết thúc cuộc gọi; giới hạn số cuộc gọi đồng thời (cấu hình, mặc định 4).

## Test (`tests/voice/test_call.py`)
- Chuyển trạng thái hợp lệ / không hợp lệ.
- Hai người nghe cùng nhận một sự kiện; người vào muộn nhận lại phần đã phát; người nghe chậm không làm nghẽn.
- Registry từ chối khi vượt giới hạn; `ended` gỡ cuộc gọi khỏi danh sách đang diễn ra.

## Xong khi
Test qua; không phụ thuộc mạng hay model.
