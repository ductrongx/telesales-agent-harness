# Kiểm tra mã nguồn

Main: `75df92c0349ff507a62154bab315f5442e5dfaa1`; nhánh audio cũ: `ce9bb0a4e0cf7e7f0df2d2a37721221f20945a2e`.

- Recognizer đọc toàn bộ file, chuyển mono 16 kHz, dùng faster-whisper small CPU int8, VAD và timestamp từng từ.
- Timestamp từ không hợp lệ bị loại; tác động đến phần xử lý sau cần đo thêm.
- Runner cũ khởi tạo LLM; scorer bỏ qua ID thiếu prediction. Runner mới tạo prediction cho cả file lỗi.
- BTC yêu cầu ASR local cho M1, audio BTC cộng ít nhất 20 file nhóm. M2 yêu cầu diarization, ít nhất hai phiên demo đồng thời; TTFA 2,5 giây là độ trễ hệ thống thoại, không phải ngưỡng ASR riêng.

