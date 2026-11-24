# Bước 07 — Pipeline Pipecat + SmallWebRTC: âm thanh thật hai chiều (A4)

## Mục tiêu
Gọi bằng **micro thật** trên trình duyệt: khách nói → PhoWhisper → agent → ZeroTTS → loa, ngắt lời được, 2 cuộc gọi
cùng lúc. Phần rủi ro nhất của kế hoạch (API Pipecat chưa kiểm).

## Điều kiện trước
Bước 05, 06.

## Việc cần làm
1. `voice/pipeline.py`: mỗi cuộc gọi một pipeline Pipecat với `SmallWebRTCTransport` (aiortc) trong cùng tiến trình
   FastAPI: input transport (48 kHz → 16 kHz) → denoise → `TurnManager` → `HarnessBridge` → `AudioSink` WebRTC
   (resample 48 kHz) → output transport.
2. `POST /voice/calls/{id}/offer`: SDP offer → answer (thay khung 501). Data channel: server gửi sự kiện cho softphone;
   client gửi `playback{position_ms}` và nhận `flush`.
3. Ngắt lời với âm thanh: VAD thấy tiếng khi bot đang phát → `barge_in.classify(partial, speech_ms, recently_played)`
   → `interrupt` thì `bridge.interrupt`; `echo`/`backchannel` thì tiếp tục.
4. STT/TTS thật: `PhoWhisperSTT` (GPU, hàng đợi ưu tiên) và `ZeroTTSProvider` (2 luồng, `lead_ms`) dựng một lần trong
   `VoiceService`; mọi việc nặng ngoài event loop.
5. Frontend: softphone cắm `getUserMedia({echoCancellation, noiseSuppression, autoGainControl})`,
   `RTCPeerConnection`, phát audio bot qua track WebRTC (để AEC trình duyệt có tham chiếu); nguồn âm **File kịch bản**
   qua WebAudio → `MediaStreamDestination`.

## Test
- `tests/voice/test_pipeline.py`: client aiortc trong test đẩy file WAV vào, nhận audio ra, kiểm có sự kiện đủ chuỗi.
- **Chat không chậm đi khi có 2 cuộc gọi chạy:** đo độ trễ `send_message` (model giả) khi 2 pipeline đang giải mã.
- Thủ công: localhost, 2 cửa sổ, tai nghe; kịch bản demo C.6 Cuộc 1–3 bằng giọng.
- **Cổng:** toàn bộ unit test + snapshot prompt chat.

## Xong khi
Gọi được bằng micro, nghe bot trả lời, chen lời được; 2 cuộc gọi song song không lỗi; toàn bộ test qua.

## Rủi ro
API Pipecat khác giả định → đọc mã nguồn gói trước khi viết; ZeroTTS RTF > 1 → câu dài có thể đứt quãng (xử lý ở bước 11).
