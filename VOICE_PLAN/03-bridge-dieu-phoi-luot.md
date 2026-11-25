# Bước 03 — Bộ điều phối lượt `bridge.py` (A2)

## Mục tiêu
Trái tim của voice: nhận một lượt khách đã chốt (văn bản), chạy agent, và biến các câu trả lời thành âm thanh đúng
thứ tự, có câu đệm khi chờ, đọc đúng số, dừng được khi khách chen lời. Làm với **STT/TTS giả** (chỉ trong test) để
logic xong trước khi có âm thanh thật.

## Điều kiện trước
Bước 01, 02.

## Việc cần làm
File mới: `src/ecommerce_callcenter_agent/voice/bridge.py`.

1. Interface đầu ra âm thanh `AudioSink` (`send(chunk)`, `flush()`, `position_ms()`), để bước 07 cắm WebRTC thật và
   test cắm bản giả.
2. `HarnessBridge.open(call)` → `ChatService.open_voice_call` → phát lời chào.
3. `HarnessBridge.customer_turn(call, transcript, clock: TurnClock)`:
   - `turn.commit` → `voice_turn(..., on_event=...)`.
   - Sự kiện `tool_planned` (L2) → `FillerComposer.compose(...)` (loại việc từ tên tool, sản phẩm từ `sku` tra
     catalog) → phát câu đệm ngay.
   - Đồng hồ dự phòng: chưa có câu nào sau `filler.first_after_ms` → câu đệm; tới `second_after_ms` → câu đệm thứ hai
     (`long_wait=True`).
   - Sự kiện `sentence` → `tts_text.to_spoken(..., product_name=<catalog>)` → `speak_with_lead(..., lead_ms)` →
     `AudioSink`; xếp hàng theo thứ tự câu, câu sau tổng hợp trong lúc câu trước đang phát.
   - Đánh dấu `TurnClock`: `first_sentence`, `tts_first_chunk`, `audio_started(kind)`; phát `agent.sentence`,
     `agent.audio`, `latency.turn`.
4. `HarnessBridge.interrupt(call)` (gọi từ barge-in): đặt `cancel` cho TTS, `AudioSink.flush()`, bỏ câu chưa phát,
   tính `split_heard` theo `position_ms`, phát `barge_in{heard, unheard}`. **Không hủy lượt agent** (chưa có L4):
   lượt chạy xong ở nền.
5. Transcript rác (`SttResult.is_garbage`) → câu xin nói lại (biến thể theo ngữ cảnh), không gọi agent; lần 3 → đề
   nghị gọi lại / chuyển người.

## Test (`tests/voice/test_bridge.py`, runtime + model giả, TTS giả có độ trễ)
- Lượt có tool: câu đệm phát **trước** câu nội dung; `ttfa_ms ≤ ttfa_content_ms`.
- Lượt không tool và agent trả lời nhanh: **không** chèn câu đệm.
- Số trong câu trả lời được đọc bằng chữ (không còn chữ số tới TTS).
- Ngắt lời giữa câu: TTS dừng, `heard`/`unheard` đúng theo vị trí phát, câu sau không phát.
- Hai câu đệm trong một cuộc gọi không trùng nhau.
- Transcript rác không tới agent.

## Xong khi
Test qua; một kịch bản 3 lượt chạy trọn với STT/TTS giả, trace có `latency.voice.*` đầy đủ.
