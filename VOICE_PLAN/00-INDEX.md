# Kế hoạch triển khai Voice Realtime — theo thứ tự thực hiện

Nhánh `feat/voice-realtime`. Thiết kế: [VOICE_REALTIME_DESIGN.md](../VOICE_REALTIME_DESIGN.md).
Mỗi file là **một bước**, làm theo thứ tự số. Một bước chỉ bắt đầu khi bước trước đạt "Xong khi".

Thứ tự đã chốt: backend nối hệ thống (A1 → A5 → A6) với lời khách **gõ thay lời nói** trước, để frontend nối
được sớm → frontend (B) → ghép âm thanh thật (A3, A4) → phần còn lại của backend → đo lường (C) → quyết định (D)
→ tài liệu.

## Đã xong (trước các bước dưới)

| Hạng mục | Kết quả |
|---|---|
| Hạ tầng | extra `voice` trong `pyproject.toml`, `configs/voice.yaml`, `voice/config.py`, `voice/gpu.py`, `scripts/voice/setup_models.py` |
| Đo STT | Chọn PhoWhisper base (WER 11,4% sạch / 13,7% nhiễu, giải mã 1 câu p95 261 ms GPU) — Phụ lục A thiết kế |
| Đo TTS | ZeroTTS CPU 2 luồng: chunk đầu p95 344 ms, **RTF 1,14 (chậm hơn thời gian thực)** — Phụ lục B |
| Cổng chống hồi quy chat | `tests/test_chat_prompt_snapshot.py` + golden; mốc 2457 test OK |
| Lõi agent | L1 `output_mode`, L2 `tool_planned`, L5 `open_call_stream`; cổng 2539 test OK |
| Mô-đun voice thuần | `tts_text`, `filler`, `barge_in`, `turn` (luật), `events`, `metrics`, `stt`, `tts` — 86 test |

## Các bước

| # | File | Nội dung | Trạng thái |
|---|---|---|---|
| 01 | [01-chat-service-voice.md](01-chat-service-voice.md) | `ChatService.open_voice_call` / `voice_turn` (A1) | ⬜ |
| 02 | [02-call-state-va-event-bus.md](02-call-state-va-event-bus.md) | Máy trạng thái cuộc gọi + bus sự kiện (A5) | ⬜ |
| 03 | [03-bridge-dieu-phoi-luot.md](03-bridge-dieu-phoi-luot.md) | Bộ điều phối lượt: agent → câu đệm → TN → TTS, ngắt lời (A2) | ⬜ |
| 04 | [04-api-voice-va-sse.md](04-api-voice-va-sse.md) | API `/voice/*`, SSE, nối `Services` (A6) | ⬜ |
| 05 | [05-frontend-softphone-va-man-cuoc-goi.md](05-frontend-softphone-va-man-cuoc-goi.md) | Softphone `/chat` + màn `/workspace/calls` (B) | ⬜ |
| 06 | [06-chot-luot-bang-am-thanh.md](06-chot-luot-bang-am-thanh.md) | Silero VAD + Smart Turn v3 + khử nhiễu (A3, A7) | ⬜ |
| 07 | [07-pipeline-pipecat-webrtc.md](07-pipeline-pipecat-webrtc.md) | Pipecat + SmallWebRTC, âm thanh thật hai chiều (A4) | ⬜ |
| 08 | [08-nhan-vien-va-copilot.md](08-nhan-vien-va-copilot.md) | Nhân viên nhận cuộc gọi (gõ/nói), trả lại bot, copilot (A10, A11) | ⬜ |
| 09 | [09-prefetch-va-bot-dem-da.md](09-prefetch-va-bot-dem-da.md) | Prefetch tool đọc, bot đệm "dạ" (A8, A9) | ⬜ |
| 10 | [10-loopback-do-ttfa.md](10-loopback-do-ttfa.md) | Khách ảo + báo cáo độ trễ, ≥ 100 lượt, 2 cuộc song song (C) | ⬜ |
| 11 | [11-do-con-lai-va-quyet-dinh.md](11-do-con-lai-va-quyet-dinh.md) | Đo bù giai đoạn 0, chốt TTS, L3/L4, eval LLM thật (C, D) | ⬜ |
| 12 | [12-tai-lieu-va-ban-giao.md](12-tai-lieu-va-ban-giao.md) | Tài liệu, commit, merge về `main` (E) | ⬜ |

## Quy ước áp dụng cho mọi bước

- **Chat không được đổi:** sau mỗi bước có sửa file lõi (`agent/`, `chat/`, `api/`, `perception/`), chạy
  `tests/test_chat_prompt_snapshot.py` và các module test liên quan; cuối bước 04, 07, 11 chạy toàn bộ unit test.
- **Một kiến trúc, không cờ bật/tắt:** provider STT/TTS là implementation của interface, chọn trong
  `configs/voice.yaml`; bản giả chỉ nằm trong test.
- **Luật ngôn ngữ** (tiếng đệm, tiểu từ, cue chủ đề) là lớp chung, chứng minh bằng test diễn đạt lại + tập giữ riêng,
  không khớp câu của bộ test.
- **Không tự commit:** chỉ commit khi người làm chủ dự án bảo.
- Lệnh test: `.\.venv\Scripts\python.exe -m unittest <module>` (đặt `PYTHONUTF8=1`); frontend `node fontend/tests/run.cjs`.
