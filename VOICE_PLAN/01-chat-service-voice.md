# Bước 01 — Chat service: lối vào cho cuộc gọi voice (A1)

## Mục tiêu
Một cuộc gọi là một conversation kênh `hotline` trong `chat.sqlite`, nên hàng chờ, lịch sử, bàn giao, timeline bộ
nhớ trên giao diện hiện có thấy luôn. Voice cần hai lối vào mà `send_message` không có: lượt **mở đầu** (bot nói
trước, L5) và lượt **lời nói** nhận sự kiện từng câu **ngay trong tiến trình** (không qua SQLite như `message_delta`).

## Điều kiện trước
L1, L5 đã có trong lõi (`open_call_stream`, `output_mode`).

## Việc cần làm
File: `src/ecommerce_callcenter_agent/chat/service.py` (thêm, **không sửa** `send_message`).

1. `async def open_voice_call(conversation_id, *, client_message_id, on_event) -> dict`
   - Cùng khóa hội thoại, cùng kiểm chủ phiên (`owner/version`) như `send_message`.
   - Gọi `runtime.open_call_stream(CallOpeningRequest(..., identifiers=<từ conversation>, output_mode="speech"))`.
   - Chuyển mọi sự kiện runtime cho `on_event` (callback async trong tiến trình); vẫn ghi `message_delta` vào store
     như chat để màn hình cũ hiển thị được.
   - Ghi tin nhắn agent bằng `store.finish_message`. Lượt mở đầu **không có tin nhắn khách**: cần một cách ghi
     receipt không kèm tin khách (xem store: `begin_message` hiện bắt buộc `sender_type="customer"`; thêm
     `begin_agent_opening` hoặc tham số tương đương trong `chat/store.py`, có test).
2. `async def voice_turn(conversation_id, *, client_message_id, content, on_event) -> dict`
   - Như `send_message` nhưng `AgentRequest(input_mode="speech", output_mode="speech")` và chuyển sự kiện cho `on_event`.
   - Tách phần chung với `send_message` thành hàm riêng **chỉ khi** không đổi hành vi `send_message`; nếu không chắc,
     chấp nhận lặp lại có chú thích.
3. Trả về cùng dạng receipt như `send_message` (`status`, `agent_message`…).

## Test (`tests/test_chat_voice_entry.py`)
- Mở đầu: conversation mới kênh `hotline` → có đúng một tin nhắn agent, không có tin khách; `on_event` nhận `final`.
- Lượt lời nói: request tới runtime có `input_mode="speech"`, `output_mode="speech"`; `on_event` nhận `sentence` theo thứ tự.
- Nhân viên đang giữ phiên → `voice_turn` trả `staff_owned`, bot không nói.
- Idempotent theo `client_message_id` như chat.
- **Không hồi quy:** toàn bộ test `tests/test_chat_*`, `tests/test_api_*` và snapshot prompt chat.

## Xong khi
Các test trên qua; `send_message` không đổi một dòng hành vi (test chat cũ qua nguyên vẹn).

## Rủi ro
`store.begin_message` gắn chặt với tin khách; đổi nó có thể chạm SSE/receipt của chat → thêm hàm mới thay vì sửa.
