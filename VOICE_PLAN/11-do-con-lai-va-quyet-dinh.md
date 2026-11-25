# Bước 11 — Đo bù và các quyết định còn mở (C, D)

## Mục tiêu
Khóa các lựa chọn bằng số đo sạch, rồi làm những thay đổi số đo chứng minh là cần.

## Điều kiện trước
Bước 10 (có số TTFA đầu tiên).

## Đo bù đã làm (máy này: RTX 3050 4 GB, CPU lai P/E, ZeroTTS 2 luồng)
1. **ZeroTTS** (`scripts/voice/bench_lead.py`, 20 câu, giả lập phát lại theo thời điểm chunk đến):
   | `max_chunk_frames` | `lead_ms` | audio đầu (p50) | câu không đứt | đứt tệ nhất (p95) |
   |---:|---:|---:|---:|---:|
   | 16 (mặc định thư viện) | 300 | 611 ms | 4/20 | 622 ms |
   | 16 | 600 | 1.203 ms | 20/20 | 34 ms |
   | 4 | 300 | 675 ms | 18/20 | 70 ms |
   | 4 | 600 | 987 ms | 20/20 | 0 |
   | 2 | 300 | 516 ms | 16/20 | 192 ms |
   RTF ≈ 1,05–1,1 (CPU 2 luồng), TTFB chunk đầu ≈ 150–170 ms. Nguyên nhân đứt quãng: thư viện gom chunk to dần
   (80 → 1280 ms) nên chunk lớn đến trễ; chặn trần chunk ở 4 khung (320 ms) giữ audio đến đều.
   ZeroTTS trên GPU (`outputs/voice-tts-bench-gpu.json`, CUDA provider): RTF 1,49 — **chậm hơn** CPU 2 luồng (1,14).
2. PhoWhisper: Entity Accuracy SĐT/số tiền, audio 8 kHz, audio BTC — **chưa đo** (không có audio BTC trên máy;
   phone-band đã có trong bước 06: WER 13,3 %).
3. 20–30 cuộc giọng người thật — **chưa làm** (cần người thật và tai nghe).

## Quyết định
| # | Quyết định | Lý do / số |
|---|---|---|
| D1 | Giữ ZeroTTS trên CPU. `max_chunk_frames: 4`, `lead_ms: 300`; thêm `CachedSpeech` (câu đệm, câu nói lại, "dạ" tổng hợp một lần và khởi động sẵn lúc nạp model). Chưa dùng TTS cloud | Bảng trên: audio đầu 1,2 s → 0,68 s mà không đứt quãng; câu đệm có cache phát ngay khi đồng hồ kích. Loopback agent giả, câu nội dung chưa cache: TTFA p50 1.464 / p95 1.772 ms (trước đó 1.641 / 2.009 ms và đứt quãng) |
| D2 | **Không** thêm `onnxruntime-gpu` | GPU chậm hơn CPU cho ZeroTTS (RTF 1,49 so với 1,14) và trùng tên module với `onnxruntime` Pipecat cần |
| D3 | **Chưa làm L3** (chạy trước chỉ-đọc + `promote`/`discard`) | Sửa lõi agent. Chưa có TTFA-nội dung với LLM thật; câu đệm đã giữ TTFA ~1,4 s khi agent chậm. Làm khi số đo LLM thật cho thấy TTFA-nội dung p95 là vấn đề, và chỉ khi được duyệt |
| D4 | **Chưa làm L4** (hủy lượt an toàn + `record_heard`) | Sửa lõi agent. Hiện chen lời: phần bot chưa nói vẫn có thể vào lịch sử vì agent chạy nốt; chưa đo mức ảnh hưởng. Cần duyệt trước |
| D5 | Chưa chạy eval chat/BTC với LLM thật | Tốn phí API; không bắt buộc vì chưa sửa lõi (L3/L4). Snapshot prompt chat và toàn bộ unit test là cổng thay thế |

## Cập nhật sau khi có LLM thật (bước 10)
- D1 (đã chốt): giữ ZeroTTS CPU; thêm vào cache chỉ các câu **nạp sẵn** (câu đệm ngắn gọi "anh/chị" không kèm tên); chunk ≤ 320 ms,
  `lead_ms` 300; câu kế được tổng hợp khi câu trước đang phát. Chờ câu đệm 450 ms (từ 700) trong giới hạn được duyệt.
- D3/D4: **không làm** L3, L4 (không được duyệt đụng lõi). TTFA-nội dung p50 3,5 s / p95 6,8 s là số để cân nhắc về sau.
- D5: không chạy eval chat/BTC (không sửa lõi); cổng thay thế là snapshot prompt chat + toàn bộ unit test.

## Xong khi
Mọi quyết định D1–D5 có câu trả lời ghi ở trên. TTFA p95 ≤ 2,5 s trên loopback có nhiễu, 2 cuộc song song, LLM thật, 113 lượt:
**2.462 ms** (p50 1.208 ms), các lần chạy trước 1,7–2,9 s. Sát ngưỡng, dao động ±0,4 s giữa các lần; TTFA-nội dung
(câu có thông tin) p95 6,8 s do agent. Chi tiết ở `VOICE_PLAN/10-*.md` và `BENCHMARK.md` mục B.
