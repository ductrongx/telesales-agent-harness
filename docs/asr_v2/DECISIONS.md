# Quyết định kỹ thuật

- Giữ faster-whisper CPU int8 trên main làm baseline; thay đổi cần có số đo đối chiếu.
- Giữ scorer và ground truth chính thức. Runner riêng xuất prediction cho mọi ID, kể cả khi thất bại.
- Dùng CTranslate2 4.6.0 và ONNX Runtime 1.20.1 sau khi các phiên bản mới cài sẵn gây lỗi native trên máy này; đây là thay đổi môi trường, cần ghi rõ khi so sánh.
- Dừng Zipformer r3 screening sau smoke lỗi reshape lặp lại ở cả encoder int8 và fp32; model file khớp checksum. Đã tái thử trên S004-1 theo đúng `OfflineRecognizer.from_transducer` trong README của model và sherpa-onnx 2.0.3; lỗi reshape vẫn tái hiện. Chưa chạy 10 ID vì smoke chưa qua.
- Không chọn PhoASR-whisper-small: pipeline model card với Transformers 4.48.0 chạy đủ 10 ID nhưng normalized WER/CER 14,01%/9,60%, chậm hơn baseline. Model card giới hạn mục đích nghiên cứu/giáo dục và có Qualcomm Responsible AI License; cần review pháp lý trước mọi mục đích thương mại.
- Không chọn Vietnamese Wav2Vec2 base (`dragonSwing`): trên fixed 10 ID đạt normalized WER/CER 24,01%/11,65%, xấu hơn baseline dù RTF nhanh. Apache-2.0; model card báo WER 31,35% Common Voice.
- Không promote VietASR Zipformer2 int8: normalized WER/CER 14,09%/10,46% trên fixed 10 ID, vẫn kém baseline dù RTF 0,060. SDK native không chạy trên Windows (DLL init 1114); đã benchmark ONNX qua sherpa-onnx, dùng Silero VAD để giới hạn độ dài đoạn. Chưa kết luận về streaming.

