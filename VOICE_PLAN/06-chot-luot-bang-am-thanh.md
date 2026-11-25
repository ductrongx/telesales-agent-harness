# Bước 06 — Chốt lượt bằng âm thanh + khử nhiễu (A3, A7)

## Mục tiêu
Từ luồng âm thanh của khách, biết **lúc nào khách nói xong** (không cắt lời, không chờ thừa) và cho bản nhận giọng
tạm để hiển thị phụ đề và phân loại ngắt lời.

## Điều kiện trước
Bước 03. Đọc API Pipecat 1.17 trong `.venv` (Silero VAD analyzer, `LocalSmartTurnAnalyzerV3`, frame types).

## Việc cần làm
1. `voice/turn.py` thêm `TurnManager` (phần âm thanh; phần luật đã có):
   - Nhận frame 20 ms 16 kHz; Silero VAD (`vad_min_silence_ms`); khi im lặng → Smart Turn v3 trên 8 s cuối →
     `endpoint_wait_ms(hold_signal(partial), prob, cfg)` → `TurnDecision(commit|wait)`.
   - Mỗi `stt.partial_interval_ms` khi đang có tiếng: gửi partial cho `PhoWhisperSTT` (generation tăng dần) →
     `transcript.partial` với `stable_until` (`stable_prefix_words`).
   - Đánh dấu `speech_end` = khung có tiếng cuối cùng (mốc t0).
2. `voice/denoise.py`: RNNoise (`pyrnnoise`) chạy trong luồng; cấu hình `denoise.method`.
3. **Đo để chọn cấu hình duy nhất** (`scripts/voice/bench_asr.py --denoise none|rnnoise`, `scripts/voice/bench_turn.py`):
   - Khử nhiễu: WER/CER + Entity Accuracy trên audio nhiễu tổng hợp và audio BTC (nếu có trong máy).
   - Smart Turn: lượt khách TTS có chèn ngập ngừng 300–900 ms (ranh giới biết trước), chia 3 miền → tỷ lệ cắt lời
     nhầm, endpoint p50/p95; hiệu chỉnh `commit_confident_ms`, `commit_max_ms`, `smart_turn_threshold`.

## Test
- `tests/voice/test_turn_manager.py`: âm thanh tổng hợp (nói – im – nói) → không commit trong khoảng ngập ngừng có
  từ treo; commit sau câu có tiểu từ cuối; partial có `stable_until` tăng dần.
- Khử nhiễu: đầu ra cùng độ dài, cùng tần số lấy mẫu.

## Xong khi
Có số đo và cấu hình đã chọn ghi vào `configs/voice.yaml` + thiết kế §7.1, §7.2; test qua.
