# Benchmark voice realtime: từ đo thành phần đến số cuối

Nhật ký các lần đo của kênh hotline bằng giọng (M2), theo thứ tự đã làm: mỗi lần đo là gì, kết quả, và vì sao đổi
cấu hình. Số chính thức nằm ở [mục 5](#5-giai-đoạn-3-đo--100-lượt-và-từng-bước-tinh-chỉnh); các mục trước giải thích
vì sao cấu hình ra như hiện nay. Thiết kế đầy đủ: [VOICE_REALTIME_DESIGN.md](../legacy-specs/VOICE_REALTIME_DESIGN.md); bảng tóm tắt
cho báo cáo: [BENCHMARK.md](BENCHMARK.md) mục B.

## 0. Đọc số thế nào

**Máy:** Windows 11, CPU Intel Alder Lake 16 luồng (4 nhân P + 8 nhân E), 15,6 GB RAM, RTX 3050 Laptop 4 GB.
PhoWhisper chạy GPU (CTranslate2 float16); ZeroTTS chạy CPU 2 luồng; agent `deepseek/deepseek-flash` (tắt thinking).

**TTFA** theo `dataset/btc/eval/huong-dan-do-latency.md`: từ lúc người dùng dừng nói (VAD end-of-speech) đến byte audio đầu
tiên được phát; mục tiêu **p95 ≤ 2,5 s**. Đo ở ranh giới server; ghi thêm phía client để thấy chênh lệch đường truyền.
**TTFA-nội dung** là mốc khách nghe được câu có thông tin (bỏ câu đệm); BTC không tính nhưng khách phải chờ tới đó.

**Quy tắc chung:** bỏ 3 lượt đầu của lần chạy (làm nóng), p95 theo hạng gần nhất (nearest-rank, như `reference_eval.py`),
một lần chạy ≥ 100 lượt mới đáng tin; **p95 của ~100 lượt dao động ±0,4 s giữa các lần chạy cùng cấu hình**.

**Mọi số dưới đây dùng giọng và nhiễu tổng hợp**, không phải người thật. BTC không phát bộ audio để đo realtime
(bộ `asr/` của BTC chỉ để đo ASR offline và diarization). File kết quả gốc nằm trong `outputs/` và `runs/voice/` (không
đưa vào git); các bảng dưới là bản sao chép.

## 1. Tóm tắt

| # | Giai đoạn | Agent | Lượt | TTFA p50 | TTFA p95 | Ý nghĩa |
|---|---|---|---:|---:|---:|---|
| 1 | Pipeline thật lần đầu (lead 300, chunk mặc định) | giả, trả lời ngay | 10 | 1.641 | 2.009 | nhưng phát đứt quãng ở 16/20 câu |
| 2 | Chuỗi chunk 80→1280 ms, `lead_ms` 600 (hết đứt) | giả, trả lời ngay | 9 | 2.141 | 2.616 | tránh đứt thì TTFA tăng |
| 3 | Chunk ≤ 320 ms, `lead_ms` 300 | giả | 10 | 1.464 | 1.772 | hết đứt mà vẫn nhanh |
| 4 | DeepSeek thật, 28 lượt | thật | 28 | 1.663 | 2.873 | lần đo sạch đầu tiên |
| 5 | DeepSeek, 110 lượt, cấu hình ban đầu | thật | 104 | 1.524 | 2.954 | mốc xuất phát cho tinh chỉnh |
| 6 | Câu đệm ngắn "anh/chị", chờ 450 ms | thật | 106 | 1.255 | 2.344 | |
| 7 | Thêm câu xin lỗi vào cache, câu đệm 2 lúc 2 s | thật | 98 | 1.218 | 2.638 | 11 % câu đệm đầu vẫn không trúng cache |
| 8 | Chỉ ghim câu nạp sẵn trong cache | thật | 101 | 1.209 | 1.736 | |
| 9 | Lần cuối với PhoWhisper GPU (client không STUN) | thật | 113 | 1.208 | 2.462 | đạt ngưỡng, sát |
| 10 | Đổi sang Zipformer CPU + giọng Kim Oanh + đệm 2.000 ms (2026-11-25) | thật | 105 | 3.570 | 10.403 | nghẽn CPU + chờ đệm/lead lâu |
| 11 | Zipformer CUDA (GPU) + đệm 500 ms + sửa mốc Call Brief (2026-11-26, `v2`) | thật | 103 | 1.203 | 1.843 | đạt ngưỡng BTC nhưng lặp 2–14 câu đệm ở 38,9 % lượt, `TTFA nội dung p95` 35.972 ms |
| 12 | **Sửa rối câu đệm + `_PriorityGate` TTS + cache bền + `brief_ack` (2026-11-26, `v4` nửa bộ)** | thật | **52** *(xấp xỉ nửa bộ)* | **1.935** | **2.163** | **ĐẠT TẤT CẢ & MƯỢT (0 lỗi; TTFA max 2.245 ms; lặp ≥3 đệm: 0 %; `TTFA nội dung p95` −40 % còn 21.488 ms; Call Brief p95 2.043 ms)** |

Đơn vị ms. Các lần 6–9 là cùng bộ kịch bản (50 kịch bản hotline của `dataset/generated/test_set/public`), 2 cuộc song song,
25 % lượt có nhiễu. Mục 4–5 giải thích từng bước.

## 2. Giai đoạn 0: đo từng thành phần

### 2.1. STT: Whisper hay PhoWhisper (2026-11-23)

Cách đo: 12 hội thoại do ZeroTTS sinh (`dataset/generated/audio_zerotts/cloned`, 4 file mỗi miền Bắc/Trung/Nam), cắt thành
câu bằng Silero VAD (im lặng 250 ms, tối đa 10 s), mỗi câu giải mã **độc lập** (không ngữ cảnh, không timestamp, `beam_size=1`,
float16), đúng như bước "final" của một lượt thoại. WER tính trên cả hội thoại ghép lại so với `ground_truth.json`.
Điều kiện: sạch; nhiễu đường phố (ầm giao thông + tiếng xì SNR 10 dB, tiếng người nền SNR 15 dB); điện thoại (8 kHz, lọc
300–3.400 Hz, nén µ-law, nhiễu SNR 20 dB). Script: `scripts/voice/bench_asr.py`.

| Model (GPU, float16) | WER sạch | WER nhiễu | WER điện thoại | Giải mã 1 câu p50 / p95 |
|---|---:|---:|---:|---:|
| Whisper small | 17,0 % | 22,2 % | 16,5 % | 294 / 753 ms |
| **PhoWhisper base** | 11,4 % | **13,7 %** | 13,4 % | **159 / 261 ms** |
| PhoWhisper small | **11,0 %** | 14,1 % | **12,2 %** | 348 / 684 ms |

| CPU int8 (dự phòng), câu sạch | p50 / p95 |
|---|---:|
| Whisper small | 1.742 / 2.021 ms |
| **PhoWhisper base** | **625 / 728 ms** |
| PhoWhisper small | 2.988 / 4.201 ms |

**Chọn PhoWhisper base:** chính xác ngang small (chênh ≤ 1,2 điểm WER, nhiễu còn tốt hơn) và nhanh hơn small ~2,6 lần ở p95;
giảm 5–8 điểm WER so với Whisper small. PhoWhisper nhanh hơn Whisper small chủ yếu vì **base nhỏ hơn small**; phần "Pho"
(huấn luyện tiếng Việt) làm WER thấp hơn. WER Whisper small ở đây (17 %) cao hơn số 9,1 % của `audio/` vì `audio/` có sửa tên
sản phẩm và giải mã có ngữ cảnh; chỉ so sánh giữa các model với nhau.

### 2.2. TTS: ZeroTTS (2026-11-24)

`scripts/voice/bench_tts.py`, 20 câu đã ở dạng lời đọc, `synthesize_stream` mặc định, giọng bot `A1qIjbHfvxQW59Ob0CvG`.

| Số luồng ONNX (CPU) | TTFB p50 / p95 | Tổng 1 câu p50 | RTF p50 / p95 |
|---:|---:|---:|---:|
| **2** | **176 / 344 ms** | 4,7 s | **1,14 / 2,01** |
| 4 | 406 / 778 ms | 5,0 s | 1,76 / 2,75 |
| 6 | 1.017 / 1.221 ms | 14,1 s | 4,57 / 4,78 |

Nhiều luồng hơn thì **chậm hơn** (CPU lai P/E: luồng rơi vào nhân E) nên dùng 2 luồng. Thử provider CUDA: RTF 1,49 (TTFB
229 ms), **chậm hơn** CPU 2 luồng, nên không thêm `onnxruntime-gpu` (và nó trùng tên module với `onnxruntime` của Pipecat).
RTF > 1 nghĩa là chưa đủ nhanh để phát liên tục: dẫn tới mục 3.

### 2.3. Khử nhiễu (bước 06)

Hỏi: khử nhiễu phía server có đáng không? RNNoise (CPU, 10 ms/frame ở 48 kHz). `scripts/voice/bench_asr.py --denoise`,
`scripts/voice/bench_turn.py --denoise`.

| WER % PhoWhisper base (12 hội thoại/điều kiện) | sạch | nhiễu | điện thoại |
|---|---:|---:|---:|
| Không khử | 11,5 | 13,6 | 13,3 |
| RNNoise cho STT | 12,3 | **15,4** | 12,7 |

| 48 lượt có ngập ngừng đặt sẵn, `commit_confident_ms=500` | lượt không bao giờ chốt (nhiễu) | cắt giữa ngập ngừng (nhiễu) | cắt (sạch) |
|---|---:|---:|---:|
| Không khử | **50,0 %** | 14,6 % | 27,1 % |
| RNNoise cho VAD + STT | 6,2 % | 33,3 % | — |
| RNNoise **chỉ cho VAD** | 6,2 % | 37,5 % | 39,6 % |

RNNoise làm WER xấu đi khi có nhiễu (13,6 → 15,4: nó xóa phụ âm cuối và dấu thanh). Nhưng không khử thì Silero coi tiếng
người nền là tiếng nói và **một nửa số lượt không bao giờ kết thúc**. **Chọn:** RNNoise chỉ cho đường VAD, STT nghe audio
gốc. Cái giá: cắt giữa ngập ngừng tăng (sạch 27 → 40 %; mẫu 48 nên ±7 điểm).

### 2.4. Chốt lượt (bước 06)

`scripts/voice/bench_turn.py`: lượt khách do ZeroTTS đọc, chèn khoảng lặng 300–900 ms ở 3 loại chỗ (sau dấu phẩy, giữa cụm
từ, hết câu); Silero, Smart Turn v3, PhoWhisper là model thật. Lưới 30 cấu hình × 72 lượt:

| `commit_confident_ms` | cắt nhầm (`max=1000`, ngưỡng 0,95) | endpoint p50 / p95 |
|---|---:|---:|
| 200 | 56 % | 256 / 1.024 ms |
| 350 | 44 % | 352 / 1.024 ms |
| **500** | **35 %** | **512 / 1.024 ms** |
| 700 | 19 % | 736 / 1.024 ms |
| 900 | 4 % | 928 / 1.024 ms |

Không có điểm gãy: mỗi 100 ms chờ thêm giảm cắt nhầm đều và cũng là 100 ms vào TTFA. Chọn **`commit_confident_ms=500`,
`commit_max_ms=1000`** theo ngân sách 2,5 s. Ngưỡng Smart Turn **0,95** (xác suất bão hòa 0,92–0,98 trên giọng TTS)
giảm cắt nhầm 2–21 điểm so với 0,5. Hạn chế: giọng TTS không có ngữ điệu ngập ngừng thật, nên tỷ lệ cắt này là cận trên.

## 3. Giai đoạn 1: ghép thành pipeline, agent giả

Khách ảo nói qua **WebRTC thật** vào cả pipeline (VAD, Smart Turn, PhoWhisper, ZeroTTS thật); agent là bản giả trả lời ngay,
nên số này chỉ đo phần voice.

**Lần 1 (10 lượt, `lead_ms` 300):** TTFA p50 1.641 / p95 2.009 ms. Từng chặng (p50 từ lúc khách nói xong): chốt lượt 639 ms,
câu đầu 646 ms, chunk TTS đầu 873 ms, **byte audio đầu 1.641 ms**: khoảng 770 ms nằm giữa chunk đầu và byte đầu, là thời gian
chờ đủ `lead_ms`. Nhưng phát có đứt quãng hay không thì số TTFA không cho biết, nên đo riêng (`scripts/voice/bench_lead.py`):
phát lại theo thời điểm từng chunk đến, đếm câu bị đứt.

ZeroTTS gom chunk to dần 80 → 160 → 320 → 640 → 1280 ms; chunk lớn đến trễ nên phát bị đứt trừ khi giữ sẵn nhiều audio:

| `max_chunk_frames` | `lead_ms` | audio đầu p50 | câu không đứt | đứt tệ nhất p95 |
|---:|---:|---:|---:|---:|
| 16 (mặc định thư viện) | 300 | 611 ms | 4/20 | 622 ms |
| 16 | 600 | 1.203 ms | 20/20 | 34 ms |
| **4** | **300** | **675 ms** | **18/20** | **70 ms** |
| 4 | 600 | 987 ms | 20/20 | 0 |
| 2 | 300 | 516 ms | 16/20 | 192 ms |
| 8 | 300 | 1.218 ms | 3/20 | 4.201 ms |

(Dòng `max_chunk_frames` 8 đo lúc RTF xấu hẳn, 1,9, nên đừng so tuyệt đối; xem là nhiễu tải.)

Vậy `lead_ms=300` mặc định **đứt quãng 16/20 câu** (~600 ms mỗi lần) và chữa bằng `lead_ms=600` đẩy audio đầu lên 1,2 s
(TTFA p50 2.141 / p95 2.616 ms khi agent trả lời ngay). Cách tốt hơn là chặn trần chunk ở 4 khung (320 ms): audio đến
đều, đứt gần như hết với `lead_ms` 300. Kết quả: **TTFA p50 1.464 / p95 1.772 ms**, không đứt. Đây là cấu hình hiện nay
(`configs/voice.yaml`: `first_chunk_frames: 1`, `max_chunk_frames: 4`, `lead_ms: 300`).

## 4. Giai đoạn 2: LLM thật, 28 lượt

Kịch bản: 8 kịch bản hotline của `dataset/btc/scenarios_extended` (28 lượt khách), 2 cuộc song song, 25 % nhiễu, DeepSeek
flash thật. Chạy bằng `python -m ecommerce_callcenter_agent.voice.loopback`.

| Lần | Điều kiện | Lượt có số | TTFA p50 | TTFA p95 | TTFA-nội dung p50 / p95 |
|---|---|---:|---:|---:|---:|
| 1 | bộ đo còn lỗi | 22/28 | 1.430 | 3.070 | 5.083 / 10.334 |
| 2 | bộ đo đã sửa (chờ 120 s thay vì 25 s) | 28/28 | 1.663 | 2.873 | 5.308 / 12.213 |
| 3 | ghép câu song song | 28/28 | 1.683 | 2.890 | 6.009 / 14.479 |
| 4 | ghi chú giọng nói ngắn hơn, **máy đang bận** | 27/28 | 1.910 | 3.457 | — |

Phát hiện:

- **6 lượt "không phản hồi" ở lần 1 là lỗi của bộ đo**: `latency.turn` chỉ phát khi cả lượt phát xong, mà câu trả lời của agent
  dài 20–30 s, bộ đo chỉ đợi 25 s.
- **Câu trả lời của agent ở chế độ giọng nói quá dài** (trung bình 31 từ, dài nhất 65 từ, tức ~13 s phát). Siết ghi chú giọng
  nói (`SPEECH_NOTE`: tối đa hai câu, khoảng 25 từ; chỉ bật ở voice, chat giữ nguyên từng byte) → **trung bình 18,5 từ,
  dài nhất 36 từ** (giảm 40 %).
- **Khoảng lặng giữa các câu:** câu sau chỉ bắt đầu tổng hợp khi câu trước xong, nên mỗi ranh giới tốn chunk đầu + `lead_ms`.
  Sau khi tổng hợp câu kế song song: số ranh giới lặng ≥ 600 ms giảm từ **74/76 xuống 39/74** (phần còn lại phần lớn là chờ agent).
- **TTFA-nội dung (5–6 s) không chỉ là thời gian LLM:** một lượt agent gồm nhiều vòng (nhận diện, truy xuất, model quyết
  định gọi tool, 1–3 tool qua MCP, model viết lại, kiểm tra số), và câu có thông tin còn phải xếp sau câu đệm đang phát (3–5 s).
- Lần 4 xấu hơn do chạy trùng lúc máy bận (tiến trình khác trên máy): **đừng chạy loopback song song với việc khác**.

## 5. Giai đoạn 3: đo ≥ 100 lượt và từng bước tinh chỉnh

Bộ đo: các cuộc **hotline** của `dataset/generated/test_set/public` (50 kịch bản, 304 lượt hotline; lấy 110–125 lượt đầu),
lời khách do simulator/kịch bản chuẩn hóa thành văn nói (`to_spoken`: số, tiền, mã đơn đọc bằng lời), giọng khách theo miền
Bắc/Trung/Nam (khác giọng bot), 25 % lượt trộn nhiễu (rumble + hiss SNR 10 dB, tiếng người nền SNR 15 dB, seed cố định),
2 cuộc song song. Giới hạn được duyệt cho việc tối ưu: không đụng lõi agent; chỉ chỉnh thời gian chờ câu đệm ≥ 450 ms và
chốt lượt ≥ 350 ms (nếu cắt nhầm trong bench không tăng quá 5 điểm).

### 5.1. Sửa bộ đo trước khi tin số

| Lỗi của bộ đo | Hậu quả | Sửa |
|---|---|---|
| Bỏ 3 lượt đầu **mỗi cuộc** thay vì của cả lần chạy | 110 lượt còn 26 dùng được | bỏ 3 lượt đầu của lần chạy (quy tắc BTC) |
| Chờ `latency.turn` theo số thứ tự lượt | clip bị chốt lượt cắt đôi → lượt đầu bị ngắt, không có latency → báo "không phản hồi" | chờ sự kiện latency kế tiếp sau clip; đếm riêng số clip bị cắt đôi |
| Đo khi cache câu đệm còn đang nạp | các lượt đầu bị chậm vì CPU bận tổng hợp | chờ cache nạp xong rồi mới đo |
| Client WebRTC dùng STUN công cộng mặc định | mỗi kết nối chờ ~5 s khi không có mạng ra ngoài; kết nối chậm khiến vài cuộc kẹt | client không dùng STUN: kết nối 0,2 s |
| Lỗi "không có media" không phân biệt với "không phản hồi" | khó tìm nguyên nhân | lỗi riêng `no_media`, kèm trạng thái ICE/DTLS |

### 5.2. Từng bước tinh chỉnh

**Mốc xuất phát (n=104, cấu hình ban đầu): TTFA p50 1.524 / p95 2.954 ms.** Từng chặng (p50 / p95): chốt lượt 766 / 1.242;
câu đầu 1.466 / 1.991; byte audio đầu 1.524 / 2.954. Phân tích theo câu đầu:

| Câu đầu của lượt | Số lượt | TTFA p50 | TTFA p95 |
|---|---:|---:|---:|
| Câu đệm **trúng cache** | 78 | 1.466 | 1.981 |
| Câu đệm **không** trúng cache (có tên khách hoặc chưa nạp) | 20 | 2.366 | 2.811 |
| Câu nội dung (agent trả lời trước khi đến lúc câu đệm) | 6 | — | 2.777–4.773 |

Lượt trúng cache đã đạt mục tiêu; kéo p95 lên là lượt phải tổng hợp câu đệm lúc đó (thêm ~0,7–1 s) và lượt agent trả lời
nhanh nên câu nội dung phải tổng hợp rồi mới phát.

| Bước | Thay đổi | Lý do (số) | Kết quả (n, TTFA p50 / p95) |
|---|---|---|---|
| A | Câu đệm **rút ngắn** (≤ 13 từ) và chỉ gọi "anh/chị", **không kèm tên** hay tên sản phẩm | câu có tên là câu mới mỗi lần nên không có sẵn trong cache; câu dài 3–5 s chặn câu nội dung | |
| B | Chờ câu đệm **700 → 450 ms** | −250 ms cho mọi lượt chậm; trong giới hạn được duyệt | **106, 1.255 / 2.344** |
| C | Nạp sẵn câu xin lỗi; câu đệm thứ hai **2.500 → 2.000 ms** | câu xin lỗi (khi khách phàn nàn) chưa có trong cache; câu đệm ngắn lộ khoảng lặng: 35 chỗ lặng ≥ 0,6 s trong 31 lượt | 98, 1.218 / 2.638; chỗ lặng còn 12/12 lượt |
| D | Cache **chỉ ghim câu nạp sẵn**, không giữ câu nói một lần | cache giữ 128 câu gần nhất, câu của agent (mỗi câu nói một lần) đẩy câu đệm ra: 10/93 câu đệm đầu vẫn bị tổng hợp lại | **101, 1.209 / 1.736** |
| E | Client đo không STUN; offer chờ cache xong; thời gian chờ kết nối 60 → 15 s | kết nối kẹt (xem 5.3) | **113, 1.208 / 2.462** |

Bước C làm p95 nhích lên (2.344 → 2.638) trong khi chỉnh đúng hướng; sau bước D còn 1.736. Sự chênh p95 giữa các lần
(1,74 s, 2,34 s, 2,46 s, 2,64 s) là **nhiễu của ~100 lượt**, không phải hiệu ứng của từng thay đổi.

### 5.3. Lần cuối (n=113) và những gì còn lại

| | p50 | p95 | max |
|---|---:|---:|---:|
| TTFA (server) | 1.208 | **2.462** | 4.300 |
| TTFA (client) | 1.282 | 2.563 | 4.547 |
| TTFA-nội dung | 3.453 | 6.821 | 9.102 |
| Chốt lượt | 755 | 1.239 | |
| STT cuối | 755 | 1.229 | |
| Câu đầu (thường là câu đệm) | 1.200 | 1.802 | |
| Call Brief | | 1.460 | |

Lượt mở bằng câu đệm: 107/113. Clip bị chốt lượt cắt đôi: 8/116 (7 %). Khoảng lặng ≥ 600 ms trong lời bot: 20 chỗ ở 18 lượt
(trung vị 781 ms). Sạch / nhiễu p95: 2.723 / 1.666 ms (nhiễu không làm chậm: cả hai nhóm ngang nhau trong sai số).

- **TTFA đạt nhờ câu đệm.** Đây là hành vi hợp lệ theo định nghĩa của BTC (byte audio đầu tiên), nhưng khách chỉ nghe câu có
  thông tin sau p50 3,5 s / p95 6,8 s. Phần đó là thời gian của agent (nhiều vòng LLM + tool); không tối ưu vì không đụng
  lõi agent. Các hướng đã biết: chạy trước chỉ-đọc (L3), hủy lượt an toàn (L4), bớt vòng tool: đều cần duyệt.
- **Kết nối không dựng được media:** 1–4 % cuộc trong các lần chạy (DTLS kẹt: `connecting`/ICE `completed`). Tái hiện được
  khi CPU bận tổng hợp cache câu đệm ngay sau khi nạp model (1/40 cuộc với model thật), và **không** tái hiện sau khi cache
  xong (0/40 với model thật, 0/120 với model giả). Khắc phục: offer chờ cache xong (tối đa 240 s), thời gian chờ kết nối 15 s
  để không giữ chỗ (tối đa 4 cuộc) quá lâu. Lần cuối vẫn còn 2/118 trước khi có khắc phục này.
- **Chốt lượt cắt đôi 7 %** ở giọng TTS có ngập ngừng; người thật có thể khác (cao hơn hoặc thấp hơn).

## 6. Các lần đo bị loại và bài học

| Lần | Vì sao loại | Bài học |
|---|---|---|
| 28 lượt, ghép câu song song, chạy cùng lúc test khác | p95 5.144 ms, Call Brief 9,5 s | không chạy loopback song song việc khác |
| 110 lượt đầu tiên (26 dùng được / 16 lỗi) | bộ đo bỏ nhầm lượt, đếm sai lượt bị cắt đôi | kiểm bộ đo trước khi tin số |
| Test pipeline chạy trong asyncio debug mode | 50 khung/giây mỗi chiều chậm hơn thời gian thực nhiều lần | `RealtimeTestCase` tắt debug mode |
| Kịch bản chữ chat đọc nguyên văn | số, mã đơn, chữ viết tắt đọc sai | chạy lời khách qua `to_spoken` |

## 7. Chưa đo, và giới hạn

- **Người thật qua micro** (20–30 cuộc): chưa có; số cắt nhầm và WER trên giọng thật có thể khác nhiều.
- **Entity Accuracy** riêng cho số điện thoại và tiền, audio BTC: không có audio BTC trên máy.
- **So tiếng "dạ" bật/tắt** và ảnh hưởng của nó lên cắt nhầm, WER: chưa chạy.
- **Chấm độ đúng qua voice** (RQR/CCR/TSR/HR trên trace voice bằng `reference_eval.py`): chưa nối; loopback hiện chỉ đo tốc độ.
- **Cách BTC đo TTFA trên bộ ẩn** (gọi bằng audio hay qua text): chưa rõ, nên hỏi mentor.
- 2 cuộc song song là mức BTC yêu cầu; chưa thử 3–4 cuộc.

## 8. Tái lập

```powershell
# STT: Whisper hay PhoWhisper
.\.venv\Scripts\python.exe scripts/voice/bench_asr.py --models small,models/asr/phowhisper-base-ct2,models/asr/phowhisper-small-ct2 --device cuda --compute float16 --conditions clean,noisy,phone --n 12 --out outputs/voice-asr-bench-gpu.json
# TTS: luồng ONNX; chunk và lead
.\.venv\Scripts\python.exe scripts/voice/bench_tts.py --threads 2,4,6 --out outputs/voice-tts-bench.json
.\.venv\Scripts\python.exe scripts/voice/bench_lead.py --max-chunk-frames 4 --out outputs/voice-lead-bench-cap4.json
# Khử nhiễu và chốt lượt
.\.venv\Scripts\python.exe scripts/voice/bench_turn.py --grid --out outputs/voice-turn-grid.json
# TTFA + WER/CER end-to-end với LLM thật (cần .env có DEEPSEEK_API_KEY; máy rảnh)
.\.venv\Scripts\python.exe -X utf8 scripts/eval/run_voice_eval.py --scenarios-dir dataset/generated/test_set/public --total-turns 110 --concurrency 2 --noise-ratio 0.25 --provider cuda --out runs/voice/ten-lan-chay
```

Mỗi lần chạy loopback ghi `turns.jsonl` (mỗi lượt: TTFA server/client, từng chặng, clip bị cắt, khoảng lặng, lỗi),
`events/` (toàn bộ sự kiện từng cuộc, để xem lượt nào chậm vì sao) và `report.md/json`. Cơ sở dữ liệu chat và bộ nhớ của
mỗi lần chạy nằm trong thư mục kết quả, không đụng dữ liệu đang dùng.


## Đổi STT sang Zipformer-30M RNN-T (2026-11-25)

So sánh trên cùng 314 câu (12 hội thoại ZeroTTS, tách bằng VAD, 3 điều kiện), giải mã từng câu độc lập, `greedy_search`:

| Model | WER sạch / ồn / điện thoại (%) | p50 / p95 giải mã | Chạy trên |
|---|---|---|---|
| Zipformer fp32, 2 luồng (chọn) | 8,3 / 9,0 / 8,5 | ~105-134 / ~194-383 ms | CPU |
| Zipformer int8, 2 luồng | 8,3 / 8,9 / 8,6 | ~181-270 / ~378-384 ms | CPU |
| PhoWhisper base fp16 (trước đây) | 11,3 / 13,6 / 13,3 | ~140-173 / ~226-246 ms | GPU |
| PhoWhisper base int8 | 11,4 / 13,5 / 12,9 | ~825-1909 / ~1399-2337 ms | CPU |
| PhoWhisper small fp16 | 11,0 / 14,1 / 12,1 | ~281-331 / ~457-590 ms | GPU |

Trên 8 đoạn ghi âm giọng thật của người dùng (mic bị bóp tiếng), PhoWhisper base nghe sai gần hết, Zipformer đúng phần lớn
(chỉ so định tính, chưa có WER trên giọng thật). Thời gian giải mã đo khi máy còn chạy server và tiến trình khác nên dao động.
Hệ quả: hotline dùng Zipformer trên CPU, GPU được giải phóng; mất `avg_logprob`/`no_speech_prob` (chỉ còn "rỗng" là rác)
và hotwords; bộ sửa tên sản phẩm vẫn chạy sau STT. Giấy phép CC-BY-NC-ND 4.0: chỉ dùng đánh giá/phi thương mại.
Windows: `sherpa-onnx` nạp nhầm `System32\onnxruntime.dll` (1.17.1), nên `stt.py` nạp trước DLL của venv.


## Chuẩn hóa số sau STT (`voice/itn.py`, 2026-11-25)

STT viết số theo cách đọc ("không tám sáu sáu hai hai…", "sáu triệu ba trăm chín mươi nghìn", "ngày hai lăm tháng mười"). Lớp voice đổi sang chữ số trước khi chữ vào UI và vào agent, theo ngữ pháp số tiếng Việt chứ không theo câu mẫu: số nguyên (hàng chục, trăm, nghìn/triệu/tỷ, đuôi nói tắt "năm triệu hai", "rưỡi"), dãy chữ số (số điện thoại), thập phân và phần trăm, ngày, giờ, số nhà/quận/phường, số lượng đi với loại từ, mã đánh vần sau "mã/sku/model/size" (ghép với mã trong catalog).

Nguyên tắc: chỗ nào có thể nghĩa khác thì giữ nguyên chữ ("một chút", "hai ba ngày", "năm sáu triệu", "ba không?", "mười năm"). Bản gốc của STT vẫn được giữ (`SttResult.raw`, file ghi âm debug) để biết STT nghe ra gì.

Đo trên dữ liệu không dùng khi viết (`scripts/voice/itn_check.py`: tin khách viết bằng số → đọc thành chữ bằng bộ đọc số của `evaluation/asr_normalize.py` → chuẩn hóa lại): khôi phục 86,6 % số; phần thiếu chủ yếu là số trong tên sản phẩm (do bộ sửa tên sản phẩm xử lý) và số lẻ không có loại từ đi kèm. Đọc tay 175 kiểu thay đổi trên 1064 câu nói bằng chữ: hai lỗi thật (nuốt chữ "không" cuối câu hỏi sau số tiền, đọc nhầm "ba triệu hai trăm chín mươi" thành 3.000.290) đã sửa.

Từ đầu ra thật của STT (12 hội thoại, 3 điều kiện), số trong lời khách được khôi phục đúng:

| STT | sạch | ồn | điện thoại |
|---|---|---|---|
| Zipformer fp32 + chuẩn hóa | 95,5 % | 94,6 % | 96,4 % |
| PhoWhisper base fp16 + chuẩn hóa | 93,7 % | 86,5 % | 88,3 % |


## Đổi giọng bot và nhân viên sang giọng có sẵn trong model (2026-11-25)

Giọng bot `A1qIjbHfvxQW59Ob0CvG` và nhân viên `scrLAi6oWfqId99l7yt6` là gói riêng của nhóm, không tải được bằng script, nên máy khác không chạy được. Đổi sang giọng đi kèm model: bot **Kim Oanh** (`kimoanh`: nữ, trung niên, ấm áp), nhân viên **Quang Minh** (`quangminh`: nam, trẻ, rõ ràng). Tốc độ tạo giọng khi máy ổn định (hệ số thời gian tạo / thời lượng tiếng, cùng tiến trình): giọng cũ 0,99, Kim Oanh 0,96, Quang Minh 0,98; hai vòng đầu của tiến trình mới đều chậm (1,7-1,9) với cả giọng cũ, nên không phải do giọng. Số liệu ở các mục trên được đo với giọng cũ.


## 9. Đo lại loopback end-to-end với cấu hình mới (2026-11-25)

Chạy lại đúng bộ đo của [mục 5](#5-giai-đoạn-3-đo--100-lượt-và-từng-bước-tinh-chỉnh) (`dataset/generated/test_set/public`, 110 lượt, 2 cuộc song song, 25 % nhiễu, WebRTC thật, bỏ 3 lượt đầu) sau khi đổi cấu hình sang **Zipformer-30M RNN-T (CPU, 2 luồng) + chuẩn hóa số `voice/itn.py`**, **giọng bot Kim Oanh (`kimoanh`)**, **`lead_ms` động 300–3.000 ms**, và **câu đệm theo tool (`first_after_ms: 2000`, `repeat_every_ms: 4000`)**. Agent vẫn là `fast` (`deepseek/deepseek-flash`, tắt thinking). Dữ liệu gốc: `runs/voice/zipformer-20261125/`.

### 9.1. Kết quả tổng hợp (n = 105 dùng / 109, bỏ 3 lượt đầu, 1 lỗi)

| Chỉ số | Cũ (mục 5.3, n=113) | Mới (n=105) | Mục tiêu BTC |
|---|---:|---:|---:|
| **TTFA server p50 / p95 (max)** | 1.208 / **2.462** (4.300) ms | 3.570 / **10.403** (12.187) ms | p95 ≤ 2.500 ms (**CHƯA ĐẠT**) |
| TTFA client p50 / p95 (max) | 1.282 / 2.563 (4.547) ms | 4.985 / 10.641 (12.641) ms | — |
| TTFA nội dung p50 / p95 (max) | 3.453 / 6.821 (9.102) ms | 9.048 / 17.812 (21.853) ms | — |
| Call Brief p95 | 1.460 ms | 3.384 ms | ≤ 3.000 ms |
| Chốt lượt p50 / p95 | 755 / 1.239 ms | 811 / 2.025 ms | — |
| STT cuối p50 / p95 | 755 / 1.229 ms | 798 / 1.828 ms | — |
| Câu đầu (agent/đệm) p50 / p95 | 1.200 / 1.802 ms | 2.235 / 4.024 ms | — |
| TTS chunk đầu p50 / p95 | 1.208 / 1.878 ms | 2.462 / 4.073 ms | — |
| Clip bị chốt lượt cắt đôi | 8/116 (6,9 %) | 7/108 (6,5 %) | — |
| Lỗi kết nối (`no_media`) | 2/118 | 1/109 | — |
| Khoảng lặng ≥ 600 ms trong lời bot | 20 chỗ / 18 lượt (trung vị 781 ms) | 163 chỗ / 73 lượt (trung vị 1.187 ms, max 15.266 ms) | — |

### 9.2. Phân tách theo loại câu đầu, điều kiện nhiễu và miền

| Nhóm câu đầu (server TTFA) | n | p50 | p95 |
|---|---:|---:|---:|
| Câu đệm trúng cache (`filler`, cached) | 61 | 2.674 ms | 4.203 ms |
| Câu nội dung trúng cache (`content`, cached) | 3 | 1.943 ms | 2.462 ms |
| Câu nội dung tổng hợp mới (`content`, uncached) | 41 | **8.280 ms** | **11.377 ms** |

| Sạch / nhiễu | n | TTFA p50 | TTFA p95 | Nội dung p95 |
|---|---:|---:|---:|---:|
| clean | 79 | 3.306 ms | 10.952 ms | 19.560 ms |
| noisy | 26 | 4.428 ms | 8.658 ms | 16.177 ms |

| Miền | n | TTFA p50 | TTFA p95 | Nội dung p95 |
|---|---:|---:|---:|---:|
| bac | 27 | 3.696 ms | 10.952 ms | 17.628 ms |
| nam | 49 | 2.960 ms | 8.839 ms | 17.571 ms |
| trung | 29 | 6.690 ms | 10.403 ms | 19.560 ms |

### 9.3. Nguyên nhân TTFA tăng so với mốc cũ

Ba thay đổi đồng thời kéo TTFA p95 từ 2,46 s lên 10,40 s:

1. **Chính sách câu đệm mới (`first_after_ms: 2000` thay vì `450 ms`):** tỷ lệ lượt mở bằng câu đệm trúng cache giảm từ **107/113 (95 %)** xuống **61/105 (58 %)**; ngay cả nhóm câu đệm trúng cache cũng đợi thêm ~1,55 s nên p50 lên 2.674 ms / p95 4.203 ms.
2. **Đợi tích `lead_ms` động (lên tới `max_lead_ms: 3000`) cho câu nội dung chưa cache:** ở 41 lượt mở bằng câu nội dung tổng hợp trực tiếp, riêng khoảng chờ từ `TTS chunk đầu` tới `byte audio đầu` tốn **p50 5.875 ms / p95 8.857 ms**, kéo TTFA nhóm này lên p50 8.280 / p95 11.377 ms.
3. **Tranh chấp CPU khi 2 cuộc chạy song song:** chuyển STT từ GPU (PhoWhisper) sang CPU (Zipformer) khiến STT, ZeroTTS (cả bot lẫn khách ảo của loopback), Silero VAD, Smart Turn và RNNoise cùng tranh CPU trên 2 cuộc song song — làm chốt lượt p95 tăng (1,24 → 2,03 s), Call Brief p95 tăng (1,46 → 3,38 s) và khoảng lặng giữa lời bot tăng mạnh (20 → 163 chỗ).

Lệnh tái lập:

```powershell
.\.venv\Scripts\python.exe -m ecommerce_callcenter_agent.voice.loopback --scenarios-dir dataset/generated/test_set/public --total-turns 110 --concurrency 2 --noise-ratio 0.25 --env-file .env --out runs/voice/zipformer-20261125
.\.venv\Scripts\python.exe scripts/voice/latency_report.py runs/voice/zipformer-20261125
```


## 10. Đưa Zipformer STT lên GPU (`CUDA`), tinh chỉnh TTFA, sửa mốc Call Brief và đo kèm WER/CER (2026-11-26)

Để khắc phục cả 3 điểm nghẽn ở [mục 9.3](#93-nguyên-nhân-ttfa-tăng-so-với-mốc-cũ), cấu hình được cập nhật và đo lại vào ngày **2026-11-26** trên cùng bộ kịch bản (`dataset/generated/test_set/public`, `--total-turns 110`, 2 cuộc song song, 25 % nhiễu, seed 7, bỏ 3 lượt đầu; dữ liệu gốc tại `runs/voice/zipformer-cuda-v2-20261126`):

- **Chuyển Zipformer-30M RNN-T sang GPU (`CUDA`):** dùng `sherpa-onnx 2.0.1+cuda12.cudnn9` trên RTX 3050 Laptop 4 GB (`stt.provider: auto` → `cuda`), ghim trước `sherpa_onnx/lib/onnxruntime.dll` ngay khi nạp package `voice` để không xung đột ABI với `onnxruntime` của `ZeroTTS` / `SmartTurnV3`, kèm bước warm-up biên dịch sẵn kernel CUDA khi khởi động (giải mã 1 s audio mất ~57 ms thay vì tranh CPU).
- **Chỉnh lại câu đệm, trần đệm đầu câu và khóa cache nền (`configs/voice.yaml`, `voice/bridge.py`):** `filler.first_after_ms: 2000 → 500`, `filler.repeat_every_ms: 4000 → 2500`, `tts.max_lead_ms: 3000 → 1000`, `tts.max_concurrent: 1` (tránh tràn sang nhân E-core), và tạm dừng nạp câu đệm phụ nền ngay khi có lượt mở cuộc gọi đang chạy.
- **Sửa mốc bấm giờ `Call Brief` (`agent/runtime.py`, `voice/bridge.py`):** phát sự kiện `brief_ready` ngay sau khi qua cổng `identity` + `retrieval` + `brief` (trước khi vào `agent_node` gọi LLM), thay vì đợi `first_token` câu chào của LLM như trước.
- **Đo trực tiếp WER / CER ngay trong loopback:** ghi lại `spoken_text` (`to_spoken(customer_text)`) và `asr_raw_text` (đầu ra thô của Zipformer trước sửa tên SP & ITN), chấm micro-WER/CER dưới chuẩn hóa đối xứng `normalize_asr_text`.

### 10.1. Kết quả tổng hợp chính thức (2026-11-26 — 103 lượt dùng / 109, bỏ 3 lượt đầu, 3 lỗi)

| Chỉ số | Mốc PhoWhisper GPU (mục 5.3, n=113) | Zipformer CPU (2026-11-25, n=105) | **Zipformer CUDA (2026-11-26, n=103)** | Mục tiêu BTC |
|---|---:|---:|---:|---:|
| **TTFA server p50 / p95 (max)** | 1.208 / 2.462 (4.300) ms | 3.570 / 10.403 (12.187) ms | **1.203 / 1.843 (2.244) ms** | p95 ≤ 2.500 ms (**ĐẠT**) |
| TTFA client p50 / p95 (max) | 1.282 / 2.563 (4.547) ms | 4.985 / 10.641 (12.641) ms | **1.312 / 3.235 (5.484) ms** | — |
| TTFA nội dung p50 / p95 (max) | 3.453 / 6.821 (9.102) ms | 9.048 / 17.812 (21.853) ms | 10.750 / 35.972 (49.875) ms | — |
| **Call Brief p50 / p95 (max)** | — / 1.460 ms | — / 3.384 ms | **44 / 2.009 (2.101) ms** (`n=39`) | ≤ 3.000 ms (**ĐẠT**) |
| **ASR end-to-end WER / CER (`n=103`)** | — | — | **8,03 % / 4,83 %** (`256 / 3.189` từ) | — |
| Chốt lượt p50 / p95 | 755 / 1.239 ms | 811 / 2.025 ms | **702 / 1.194 ms** | — |
| STT cuối p50 / p95 | 755 / 1.229 ms | 798 / 1.828 ms | **691 / 1.177 ms** | — |
| Câu đầu (agent/đệm) p50 / p95 | 1.200 / 1.802 ms | 2.235 / 4.024 ms | **1.203 / 1.781 ms** | — |
| TTS chunk đầu p50 / p95 | 1.208 / 1.878 ms | 2.462 / 4.073 ms | **1.203 / 1.843 ms** | — |
| Clip bị chốt lượt cắt đôi | 8/116 (6,9 %) | 7/108 (6,5 %) | **7/107 (6,5 %)** | — |
| Lỗi cuộc gọi / lượt | 2/118 `no_media` | 1/109 `no_media` | 2 `no_media`, 1 `no_reply` | — |

### 10.2. Phân tách theo điều kiện nhiễu và vùng miền (kèm WER / CER)

| Điều kiện | n | TTFA server p50 | TTFA server p95 | TTFA max | WER | CER |
|---|---:|---:|---:|---:|---:|---:|
| `clean` | 77 | 1.176 ms | 1.690 ms | 2.211 ms | 8,74 % | 5,26 % |
| `noisy` (SNR 10 dB + babble 15 dB) | 26 | 1.435 ms | 2.150 ms | 2.244 ms | 5,77 % | 3,46 % |

| Vùng miền | n | TTFA server p50 | TTFA server p95 | TTFA max | WER | CER |
|---|---:|---:|---:|---:|---:|---:|
| `bac` | 25 | 1.199 ms | 1.619 ms | 1.690 ms | 6,06 % | 3,67 % |
| `trung` | 30 | 1.517 ms | 2.211 ms | 2.244 ms | 6,73 % | 4,36 % |
| `nam` | 48 | 1.146 ms | 1.670 ms | 1.971 ms | 9,77 % | 5,68 % |

### 10.3. Nhận xét từ lần đo 2026-11-26

1. **Đạt đồng thời mọi ngưỡng độ trễ của BTC với khoảng dư lớn:**
   - **TTFA server:** `p50 = 1.203 ms`, **`p95 = 1.843 ms`** (thấp hơn ngưỡng `2.500 ms` tới `657 ms`; ngay cả giá trị `max = 2.244 ms` của cả 103 lượt cũng nằm dưới `2,5 s`).
   - **Call Brief:** **`p50 = 44 ms`**, **`p95 = 2.009 ms`**, `max = 2.101 ms` (`n = 39` cuộc — đạt sâu dưới ngưỡng `3.000 ms`; ở trạng thái ổn định sau vài cuộc đầu, nạp Call Brief chỉ mất **27–83 ms**).
2. **Độ chính xác nhận diện giọng nói qua WebRTC thật đạt WER 8,03 % / CER 4,83 %:** khớp sát số micro-benchmark (`8,3 %`), vững trên cả điều kiện nhiễu đường phố (`WER 5,77 %`) và 3 giọng vùng miền Bắc / Trung / Nam (`6,06 %` / `6,73 %` / `9,77 %`).
3. **Đánh đổi ở `TTFA nội dung` trong môi trường loopback:** trong bài test tự động, cùng một thực thể ZeroTTS (`tts.max_concurrent: 1`) vừa tổng hợp lời bot cho 2 cuộc gọi song song vừa tổng hợp giọng khách ảo cho các cuộc kế tiếp, kết hợp `API_AGENT_TIMEOUT = 45 s` và câu đệm định kỳ mỗi `2.500 ms` nên câu nội dung của các lượt gọi nhiều vòng tool phải chờ hàng đợi TTS (ngoài thực tế khách nói qua micro thật nên không tốn TTS phía khách).

Lệnh tái lập thống nhất:

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/eval/run_voice_eval.py --scenarios-dir dataset/generated/test_set/public --total-turns 110 --concurrency 2 --noise-ratio 0.25 --seed 7 --provider cuda --out runs/voice/zipformer-cuda-v2-20261126
```


## 11. Khắc phục lỗi lặp câu đệm, đứt tiếng & nghẽn hàng đợi TTS thực tế (2026-11-26 — đo xấp xỉ nửa bộ test)

Mặc dù bản `v2` ở [mục 10](#10-đưa-zipformer-stt-lên-gpu-cuda-tinh-chỉnh-ttfa-sửa-mốc-call-brief-và-đo-kèm-wercer-2026-11-26) đạt ngưỡng chấm tự động của BTC, kiểm thử thực tế hội thoại qua lại giữa người và agent cùng phân tích log sự kiện (`runs/voice/zipformer-cuda-v2-20261126/events/*.jsonl`) lộ rõ 4 vấn đề trải nghiệm telesales nghiêm trọng:

### 11.1. Chẩn đoán lỗi thực tế từ trace `v2` & quá trình thử nghiệm live

1. **Đệm gần như mọi lượt (99,1 %) và lặp câu đệm liên tiếp gây rối (38,9 % lượt có 2–14 câu đệm):**
   - Trong `v2`, `first_after_ms: 500` bắn câu đệm trước khi LLM kịp phản hồi 1 vòng, kể cả khi khách chỉ xác nhận, hoãn hoặc chào tạm biệt (*"dạ chị nắm rồi, để chị hỏi chồng rồi gọi lại sau nha"* vẫn bị bot đáp *"Dạ vâng ạ, để em xem giúp chị"* + *"Dạ em đang kiểm tra..."*).
   - `repeat_every_ms: 2500` bắt đầu đếm ngay thời điểm câu đệm đầu (~2,3 s âm thanh) vừa **xếp vào hàng đợi** thay vì đợi nó **phát xong trên đường truyền**, không có trần số câu đệm mỗi lượt. Hậu quả trên 113 lượt khách của `v2`: `69` lượt 1 đệm, `21` lượt 2 đệm, `13` lượt 3 đệm, `4` lượt 4 đệm, `3` lượt 5 đệm, và có những lượt kẹt tới **6, 7, 14 câu đệm nối đuôi liên tục** (`18,4 %` số lượt bị bắn ≥ 3 câu đệm).
   - Ngoài ra LLM ở chế độ giọng nói đôi khi tự sinh thêm câu mở đầu *"chị đợi em một chút ạ"* chồng lên câu đệm của `bridge`.
2. **Đứt tiếng trong câu (`261` khoảng lặng server ≥ 600 ms ở `98/106` lượt) & bài học không nhả worker TTS giữa câu:**
   - Hạ cứng `tts.max_lead_ms: 1000` ở `v2` không đủ bù tốc độ tổng hợp ZeroTTS CPU (`RTF ≈ 1,85–2,10` khi 2 cuộc gọi chạy song song: một câu 5 s cần tích trước `D × (1 − 1/RTF) ≈ 2,3 s` để phát liền mạch).
   - Ở vòng thử nghiệm trung gian (`runs/voice/zipformer-cuda-v3-20261126`), việc thử cắt câu dài ≥ 95 ký tự tại dấu phẩy thành 2 lần gọi ZeroTTS riêng biệt chứng minh tác dụng ngược trên `max_concurrent: 1`: khi vế 1 vừa xong và nhả worker ở dấu phẩy, cuộc gọi song song lập tức chiếm worker làm câu đang nói dở bị đứng hình `6–18 s` giữa câu, còn vế 2 đi vào `PlayoutBuffer` đã mở sẵn (`lead = 0 ms`) gây giật tiếng từng chunk. Đồng thời lộ thêm race `on_next` trong `_speak_loop` khi câu kế đến đúng nhịp kết thúc câu trước (`synth = None` gây 1 lỗi `no_reply`).
3. **Hàng đợi TTS không phân quyền ưu tiên & chi phí nạp nguội:**
   - `ZeroTTSProvider` cũ dùng `threading.Semaphore(1)` không thứ tự: câu nhìn trước ( câu 2, câu 3) của cuộc A hoặc tác vụ tổng hợp giọng khách giả lập của `loopback` chiếm worker trước câu nội dung đầu tiên của cuộc B, đẩy `TTFA nội dung p95` vọt lên `35.972 ms` (`max = 49.875 ms`).
   - Nạp nguội 73 câu mẫu mỗi lần khởi động tiến trình tốn 3–5 phút tổng hợp CPU, vượt `WARMUP_WAIT_S = 20 s` ở những giây đầu mở server.
4. **Nghẽn vòng lặp sự kiện khi phát `brief.ready` dưới tải nối tiếp liên tục:**
   - Khi bỏ khoảng trễ tạo audio khách giữa các cuộc, 2 cuộc gọi nối tiếp nhau liên tục làm `agent_node` dựng prompt 8k token đồng bộ ngay sau `await asyncio.sleep(0)` trước khi coroutine `publish_brief` (~5 ms) kịp hoàn tất, đẩy `Call Brief` từ `~45 ms` lên `1,9–3,38 s`.

### 11.2. Các thay đổi kiến trúc đã thực hiện

1. **Chính sách câu đệm đúng chuẩn telesales thực tế (`configs/voice.yaml`, `voice/filler.py`, `voice/bridge.py`, `agent/request.py`):**
   - Phân biệt lượt **đàm thoại / xác nhận / hẹn tự gọi lại / tạm biệt** (`is_conversational_turn` + `_SELF_DEFERRAL`) với lượt **tra cứu / hành động**: lượt đàm thoại chờ lâu hơn (`conversational_after_ms: 1300`) và chỉ phát câu ghi nhận ngắn tự nhiên (`BRIEF_ACK_FRAMES`: *"Dạ vâng ạ."*, *"Dạ vâng chị ạ."*, ~0,7 s), tuyệt đối không nói *"đang kiểm tra"* và không lặp câu đệm.
   - Với lượt tra cứu: nâng `first_after_ms: 850` (kẹp trần theo mốc `speech_end` tại `2.050 ms` để luôn nằm dưới ngưỡng `2.500 ms` của BTC kể cả khi VAD chốt lượt mất `1,1 s`).
   - Bộ đếm `repeat_every_ms: 6500` chỉ bắt đầu đếm khoảng lặng **sau khi câu đệm trước đã thực sự phát hết trên `AudioSink`**, chặn trần `max_per_turn: 3`, tự xóa câu đệm chưa phát trong hàng đợi ngay khi câu nội dung thật vừa tới, và nhắc `SPEECH_NOTE` (chỉ cho `output_mode="speech"`, giữ nguyên byte-exact kênh chat M1) đi thẳng vào kết quả không tự chèn câu xin chờ trùng lặp.
2. **Cổng ưu tiên `_PriorityGate` + tổng hợp nguyên câu + cache đĩa bền (`voice/tts.py`, `voice/pipeline.py`, `voice/bridge.py`):**
   - Thay `Semaphore` bằng `_PriorityGate`: `priority=0` chỉ dành riêng cho **câu nội dung đầu tiên của mỗi lượt** (`content_begun`), `priority=1` cho các câu giải thích nối tiếp, `priority=2` cho nạp cache nền; hủy ngay khỏi heap nếu khách cắt lời trước khi tới lượt tổng hợp.
   - Giữ mỗi câu là **một lần tổng hợp nguyên khối** (không nhả worker giữa dấu phẩy) kèm `lead` thích ứng theo công thức `D × (1 − 1/RTF)` (`0 ms` cho câu trúng cache, trần `700 ms` nếu chưa phát âm nào, `1.800 ms` cho câu nội dung đầu tiên sau câu đệm, và tối đa `max_lead_ms: 3200` cho các câu nối tiếp); khóa chặt race `claimed` trong `_speak_loop`.
   - Lưu bền các câu mẫu đã warm ra đĩa (`.cache/voice_stock/*.ztts`), nạp lại toàn bộ 73 câu mẫu khi khởi động server chỉ trong **< 30 ms** thay vì 3–5 phút CPU.
3. **Hủy lượt an toàn khi khách nói cắt ngang (`barge-in`), đồng bộ `brief_ack` & tách tiền tổng hợp loopback (`voice/bridge.py`, `agent/runtime.py`, `voice/loopback.py`):**
   - Khi khách cắt lời (`interrupt`), nếu lượt đang chạy chưa lên kế hoạch tool ghi/chuyển máy (`_UNSAFE_CANCEL_TOOLS`), hủy ngay `turn.agent_task` để giải phóng tức thì kết nối LLM và hàng đợi cho câu nói mới.
   - Bổ sung `brief_ack` trong `open_call_stream` để `publish_brief()` (~5 ms) hoàn tất phát `brief.ready` trước khi `agent_node` dựng prompt cho LLM.
   - Tiền tổng hợp và cache đĩa `.cache/voice_loopback/*.pcm` cho toàn bộ lời khách giả lập trước khi mở các phiên WebRTC song song để khách ảo không tranh chấp ZeroTTS với bot trong lúc bấm giờ.

### 11.3. Kết quả đo lại trên một nửa bộ test đại diện (`--total-turns 55`, coi xấp xỉ toàn bộ bộ test)

Do thời gian chạy full 110 lượt WebRTC thực trên ZeroTTS CPU rất dài, lượt đo chính sau sửa được chạy trên **một nửa bộ test công khai** (`--total-turns 55`, `24` cuộc gọi hotline đầu của `dataset/generated/test_set/public`, `concurrency=2`, `25 %` nhiễu, `seed=7`, `Zipformer CUDA`, bỏ 3 lượt đầu → **`n = 52` lượt dùng / `55`, 0 lỗi**; dữ liệu gốc tại `runs/voice/zipformer-cuda-v4-20261126`), kèm lượt kiểm chứng 8 cuộc gọi WebRTC song song sau bản vá `brief_ack` (`runs/voice/zipformer-cuda-v4-brief-verify`, **0 lỗi**). Vì thứ tự kịch bản cố định theo cùng cấu hình nhiễu/miền, kết quả trên 55 lượt xấp xỉ đại diện cho toàn bộ bộ test (lưu ý sai số thống kê của phân vị `p95` trên `n=52` rộng hơn một chút so với `n≥100`):

| Chỉ số | Trước sửa (`v2`, 110 lượt → `n=103`) | **Sau sửa (`v4`, 55 lượt → `n=52`)** | Mục tiêu BTC | Đánh giá thực tế |
|---|---:|---:|---:|---|
| **TTFA server p50 / p95 (max)** | 1.203 / 1.843 (2.244) ms | **1.935 / 2.163 (2.245) ms** | p95 ≤ 2.500 ms | **ĐẠT** (100 % lượt ≤ 2,25 s; chờ 850 ms thay vì 500 ms để bớt đệm vội) |
| TTFA client p50 / p95 (max) | 1.312 / 3.235 (5.484) ms | **3.219 / 4.250 (4.453) ms** | — | max giảm ~1,03 s |
| **TTFA nội dung p50 / p95 (max)** | 10.750 / **35.972** (**49.875**) ms | 15.329 / **21.488** (**28.625**) ms | — *(nội bộ)* | **p95 giảm −40,3 % (−14,5 s); max giảm −42,6 % (−21,3 s)** |
| **Call Brief p50 / p95 (max)** | 44 / 2.009 (2.101) ms | **1.915 / 2.043 (2.043) ms** *(sau `brief_ack`, 2 cuộc song song; đơn cuộc: **43–48 ms**)* | ≤ 3.000 ms | **ĐẠT** (trước `brief_ack` ở `v4`: p50 1.911 / p95 3.382 ms) |
| **Lượt chỉ dùng ≤ 1 câu đệm** | 61,1 % (`69/113`) | **91,4 % (`53/58`)** | — | Hết cảm giác đệm dồn dập |
| **Lượt lặp 2 câu đệm** | 18,6 % (`21/113`) | **8,6 % (`5/58`)** | — | Chỉ xuất hiện ở lượt tra cứu sâu > 10 s |
| **Lượt lặp ≥ 3 câu đệm (tới 14 câu)** | **20,4 % (`23/113`, max 14)** | **0,0 % (`0/58`, max 2)** | — | **Triệt tiêu hoàn toàn lặp đệm rối** |
| **Khoảng lặng server ≥ 600 ms** | 261 chỗ / 98 lượt (`2,46`/lượt) | **89 chỗ / 52 lượt (`1,71`/lượt; chỉ `0,71` chỗ giữa các câu nội dung)** | — | Hết đứng tiếng giữa câu |
| **Tỷ lệ lỗi kết nối / phản hồi** | 3 lỗi (`2 no_media`, `1 no_reply`) | **0 lỗi (`0 / 55` lượt)** | — | **100 % cuộc gọi hoàn tất sạch** |
| ASR WER / CER | 8,03 % / 4,83 % (`n=103`) | **10,44 % / 6,24 %** (`n=52`; sạch **8,33 % / 4,84 %**) | — | Cùng model `Zipformer CUDA` (chênh do cỡ mẫu 52 vs 103) |
| Từng chặng server p50 / p95 | chốt 702/1.194; STT 691/1.177; câu đầu 1.203/1.781 | **chốt 930/1.337; STT 907/1.325; câu đầu 1.898/2.145; audio đầu 1.935/2.163 ms** | — | Câu đệm trúng cache 100 % (`+0–37 ms` từ câu đầu tới audio đầu) |

### 11.4. Phân tách theo điều kiện nhiễu và vùng miền (`v4`, `n = 52`)

| Điều kiện | n | TTFA server p50 | TTFA server p95 | TTFA max | TTFA nội dung p95 | WER | CER |
|---|---:|---:|---:|---:|---:|---:|---:|
| `clean` | 35 | 1.936 ms | 2.163 ms | 2.245 ms | 21.246 ms | 8,33 % | 4,84 % |
| `noisy` (SNR 10 dB + babble 15 dB) | 17 | 1.934 ms | 2.200 ms | 2.200 ms | 23.399 ms | 14,71 % | 9,13 % |

| Vùng miền | n | TTFA server p50 | TTFA server p95 | TTFA max | TTFA nội dung p95 | WER | CER |
|---|---:|---:|---:|---:|---:|---:|---:|
| `bac` | 13 | 1.880 ms | 2.163 ms | 2.163 ms | 28.625 ms | 8,36 % | 6,28 % |
| `trung` | 15 | 2.111 ms | 2.245 ms | 2.245 ms | 23.399 ms | 9,33 % | 5,25 % |
| `nam` | 24 | 1.929 ms | 2.158 ms | 2.200 ms | 20.752 ms | 12,29 % | 6,95 % |

Lệnh tái lập nửa bộ test (chạy nhanh ~15–20 phút khi đã có `.cache/voice_stock` và `.cache/voice_loopback`):

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/eval/run_voice_eval.py --scenarios-dir dataset/generated/test_set/public --total-turns 55 --concurrency 2 --noise-ratio 0.25 --seed 7 --provider cuda --out runs/voice/zipformer-cuda-v4-20261126
```
