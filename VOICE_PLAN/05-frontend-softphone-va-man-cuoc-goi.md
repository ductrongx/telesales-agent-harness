# Bước 05 — Frontend: softphone `/chat` và màn `/workspace/calls` (B)

## Mục tiêu
Demo được luồng cuộc gọi trên trình duyệt bằng **lời khách gõ** (bước 04), giao diện đã sẵn chỗ cho âm thanh thật
(bước 07 chỉ cắm WebRTC vào).

## Điều kiện trước
Bước 04.

## Việc cần làm (`fontend/assets/app.js`, `styles.css`, `demo.js`)
1. **Softphone trên `/chat`** (`renderCustomer`, khoảng `app.js:1048`): nút "Gọi hotline" cạnh nút mở hội thoại và trong
   header; panel: ô SĐT (thay caller ID), trạng thái cuộc gọi, phụ đề hai chiều, ô "nói bằng chữ" (gửi `utterance`),
   nút cúp. Chỗ trống cho: chọn nguồn âm Micro / File kịch bản, sóng âm.
2. **Màn `/workspace/calls`** thay `renderV10Calls` (đang ghi "chưa có realtime"): danh sách cuộc gọi đang diễn ra từ
   `GET /voice/calls`.
3. **Màn `/workspace/calls/:id`**: nhánh `route.startsWith('/workspace/calls/')` trong `render()`; sửa
   `getActive`/`sideLink` nhận tiền tố. Bố cục §10.4: trái Call Brief (kèm ms), giữa transcript (partial xám / final
   đen, câu đệm có nhãn, vạch ngắt lời heard/unheard), phải tool + cảnh báo, dưới waterfall độ trễ từng lượt + p50/p95.
   Cập nhật **từng phần**, không render lại cả trang mỗi sự kiện.
4. SSE `/voice/calls/{id}/events` với `EventSource`; mất kết nối thì nối lại có `Last-Event-ID`.
5. Chế độ demo (`demo.js`): kịch bản sự kiện giả để xem giao diện không cần backend.

## Test (`fontend/tests/`)
- `harness.cjs`: thêm bản giả `navigator.mediaDevices`, `RTCPeerConnection`, `AudioContext` (cho bước 07).
- Suite mới `voice.test.cjs` đăng ký ở `run.cjs`: gọi → nhận sự kiện → hiển thị phụ đề, Call Brief, waterfall; cúp.
- `contract.test.cjs`: thêm endpoint `/voice/*` vào `ENDPOINTS` (đang `=== 21`) và regex `known`; `fixtures.cjs`.

## Xong khi
`node fontend/tests/run.cjs` qua; demo một máy (2 cửa sổ) chạy kịch bản Cuộc 1 → Cuộc 2 bằng chữ, thấy Call Brief và
câu mở đầu tiếp nối trên màn nhân viên.
