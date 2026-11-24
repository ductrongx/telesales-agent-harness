# Bước 09 — Bot đệm "dạ" (A9); prefetch sớm bị bỏ (A8)

## Mục tiêu
Làm hội thoại tự nhiên hơn khi khách nói dài, **mà không làm tăng** cắt lời nhầm hay WER.

## Quyết định đã đổi so với kế hoạch đầu
**Bỏ prefetch tool đọc theo partial.** Agent đã có prefetch của riêng nó (`agent/prefetch.py`: gọi trước các tool đọc
khi lượt bắt đầu, không tính vào vòng tool của model). Thêm một đường prefetch thứ hai ở phía voice chỉ gọi tool hai
lần cho cùng một sản phẩm, thêm một danh sách tool đọc phải bảo trì, và chỉ có lợi khi tool có cache. Nếu số đo bước 10
cho thấy tool đọc là chỗ chậm, cách đúng là cho agent bắt đầu lượt sớm hơn (bước 11), không thêm đường gọi thứ hai.

## Đã làm
- `voice/turn.py`: sự kiện `Cue` — một khoảng ngừng ≤ `cue_max_pause_ms` (400) trong lượt nói đã dài ≥ `cue_min_speech_ms`
  (6000) mà Smart Turn < `cue_max_smart_turn` (0,5): khách chưa nói xong. Mỗi khoảng ngừng một `Cue`.
- `voice/backchannel.py`: `BackchannelPolicy` — tối đa một lần / `min_gap_ms` (5000), không lặp từ liên tiếp.
- `voice/pipeline.py`: "Dạ"/"Vâng" tổng hợp một lần rồi giữ lại, trộn vào kênh riêng của `BotVoiceTrack`
  (`push_overlay`, nhỏ hơn giọng `gain` 0,5), không tính vào `played_ms`, không giữ `drained`. Chỉ phát khi bot không
  đang trả lời. Phát ra sự kiện `backchannel{by: "bot"}`.
- Tiếng đệm không tạo lượt agent, không vào lịch sử hội thoại, không vào transcript khách.
- Cấu hình: `configs/voice.yaml` mục `backchannel` và `turn.cue_*`.

## Test
- `tests/voice/test_backchannel.py`: chính sách, `Cue` (dài/ngắn/Smart Turn cao/mỗi khoảng ngừng một lần), trộn kênh,
  và qua WebRTC thật: có "dạ", không có câu agent mới, không vào transcript.
- Bước 10: so bật/tắt trên loopback — tỷ lệ cắt lời nhầm và WER không được tăng; nếu tăng thì sửa thông số, không giữ hai
  cấu hình.
