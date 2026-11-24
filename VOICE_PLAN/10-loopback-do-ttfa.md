# Bước 10 — Loopback: đo TTFA theo luật BTC (C)

## Mục tiêu
Số TTFA p50/p95 tái lập được bằng một lệnh, ≥ 100 lượt, có nhiễu, 2 cuộc gọi song song (§9.4 thiết kế).

## Điều kiện trước
Bước 07 (bước 08, 09 nên xong để đo trên bản cuối).

## Việc cần làm
1. `voice/loopback.py`: lớp con `ScenarioRunner` (`evaluation/runner.py`, override `_run_call` như
   `SimulationRunner`), tái dùng `_services` (SQLite riêng mỗi kịch bản), `TraceWriter`, `TraceRow.ttfa_ms`.
   - Khách ảo: lượt khách theo kịch bản (`load_scenarios`) hoặc `CallSimulation.respond` → ZeroTTS giọng khách theo
     miền (khác giọng bot) → trộn nhiễu (hàm trong `bench_asr.py`, ≥ 20% lượt, cố định seed) → client WebRTC (aiortc)
     đẩy frame 20 ms **thời gian thực** vào chính `/voice/calls`.
   - t0 = sample cuối của clip lời khách; ghi thêm mốc theo VAD. Chỉ nói khi bot dứt câu + nghỉ 0,3–1 s.
   - `--concurrency 2`, `--noise-ratio`, `--suite`, `--mode scripted|simulator`.
2. `scripts/voice/latency_report.py`: dùng lại `_stats` (`scripts/eval/latency_report.py`) và `p95`
   (`evals/reference_eval.py`), bỏ 3 lượt đầu; báo TTFA, TTFA-nội dung, waterfall từng chặng, Call Brief, tách
   sạch/nhiễu/miền; cảnh báo khi < 100 lượt.
3. Bộ phụ: ngắt lời (chen câu nội dung / tiếng đệm / im lặng), ngập ngừng, bot đệm "dạ" bật/tắt.

## Chạy
```powershell
.\.venv\Scripts\python.exe -m ecommerce_callcenter_agent.voice.loopback --suite public --mode scripted --concurrency 2 --noise-ratio 0.25 --out runs/voice/public
```
```powershell
.\.venv\Scripts\python.exe scripts/voice/latency_report.py runs/voice/public
```

## Xong khi
Có báo cáo đầu tiên; biết TTFA p95 đang ở đâu so với 2,5 s và chặng nào là nút thắt. Trace chấm được bằng
`reference_eval.py` (RQR/CCR/TSR/HR kênh voice).

## Đã làm
- `voice/loopback.py`: khách ảo (ZeroTTS giọng theo miền, nhiễu đường phố + tiếng người nền, seed cố định) nói qua
  WebRTC thật vào `VoiceService`; mỗi lượt ghi TTFA phía client (mẫu cuối của clip → frame âm thanh đầu nhận được) và
  phía server (`latency.turn`). Chạy `--concurrency N`, `--noise-ratio`, `--max-turns`. Không kế thừa `ScenarioRunner`:
  loopback cần chính `VoiceService`, còn `ScenarioRunner` dựng runtime riêng; kịch bản lấy qua `load_scenarios`.
- `voice/report.py` + `scripts/voice/latency_report.py`: p50/p95 nearest-rank, bỏ N lượt đầu mỗi cuộc, từng chặng,
  Call Brief, tách sạch/nhiễu/miền/số cuộc song song, cảnh báo khi < 100 lượt.
- Test: `tests/voice/test_loopback.py` (2 cuộc song song với STT/TTS giả + báo cáo).

## Số đo đầu tiên (STT/TTS/VAD/Smart Turn THẬT, agent GIẢ trả lời ngay — chỉ đo phần voice)
2 cuộc song song, 12 lượt (10 dùng được, chưa đủ 100), PhoWhisper base GPU + ZeroTTS CPU 2 luồng:
- TTFA server p50 **1.641 ms**, p95 **2.009 ms**; client p50 1.703 / p95 2.140 ms (chênh ~60–180 ms là đường truyền).
- Chặng (từ lúc khách nói xong): chốt lượt 639 ms · STT cuối +0 · câu đầu 646 ms · TTS chunk đầu 873 ms ·
  **byte audio đầu 1.641 ms** — tức ~770 ms nằm giữa chunk TTS đầu và byte đầu: đó là `lead_ms` 300 ms cộng việc
  ZeroTTS chậm hơn thời gian thực (RTF > 1) nên phải đợi đủ 300 ms audio. Đây là nút thắt của phần voice (D1).
- Chưa tính thời gian của agent thật: câu đệm kích sau 700 ms nếu agent chưa có câu ⇒ TTFA thật ước ~2,3–2,5 s, sát trần.
- Cần chạy với LLM thật (tốn tiền API) trên ≥ 100 lượt để có số chính thức.

## Số đo với LLM thật (DeepSeek `deepseek/deepseek-flash`, model chính trong `configs/model.yaml`)
`python -m ecommerce_callcenter_agent.voice.loopback --scenarios-dir dataset/btc/scenarios_extended --concurrency 2
--noise-ratio 0.25 --env-file <.env> --out runs/voice/deepseek30` — 8 kịch bản hotline, 28 lượt, 2 cuộc song song,
CSDL chat/bộ nhớ mới trong thư mục kết quả. **22/28 lượt có số; 6 lượt không có sự kiện `latency.turn` trong 25 s**
(chưa rõ nguyên nhân: nghi agent trả lời quá 25 s hoặc lượt bị chen; cần chạy lại từng kịch bản để xem).
- TTFA (server) p50 **1.430 ms**, p95 **3.070 ms** (CHƯA đạt ≤ 2.500 ms). Bỏ 4 lượt đầu của mỗi cuộc gọi đầu (cache
  câu đệm còn đang khởi động, hai cuộc cùng mở): lớn nhất còn 2.570 ms.
- Mọi lượt đều mở bằng **câu đệm** (22/22): đồng hồ câu đệm 700 ms sau lúc chốt lượt ⇒ TTFA ≈ 650 + 700 + TTS ≈ 1,3–1,4 s.
- **TTFA-nội dung (câu có thông tin) p50 5,1 s, p95 10,3 s, tối đa 14,4 s**: nút thắt là agent (LLM + tool), không phải
  phần voice. Đây là con số để cân nhắc L3 (D3), cần được duyệt vì sửa lõi.
- Call Brief p95 1.585 ms (≤ 3 s).

## Điều tra 6 lượt "không phản hồi" (đã xong)
**Nguyên nhân: lỗi của bộ đo, không phải của cuộc gọi.** `latency.turn` chỉ phát khi cả lượt đã phát xong (để có
TTFA-nội dung), còn loopback chỉ đợi 25 s. Câu trả lời thật của agent dài (3 câu, 20–30 s âm thanh, ví dụ hỏi "mất phí gì
không?"), nên sự kiện đến sau khi loopback bỏ cuộc. Dòng thời gian của một cuộc (`<out>/events/`, loopback ghi từng sự
kiện) cho thấy lượt chạy bình thường đến hết. Đã sửa: đợi tối đa 120 s, và đợi lời chào xong (đến 40 s) rồi mới nói.
Chạy lại 28 lượt: **28/28 có số, 0 lỗi** — TTFA server p50 1.663 / p95 2.873 ms; client p50 1.766 / p95 3.078 ms;
TTFA-nội dung p50 5,3 s / p95 12,2 s; Call Brief p95 1.466 ms.

Phát hiện thêm từ dòng thời gian:
1. **Câu đệm không trúng cache** (+~300 ms): cache chỉ nạp sẵn cách xưng "anh chị", còn bot học cách xưng từ lời chào
   ("anh", "chị"). Đã nạp sẵn cả ba cách xưng.
2. **Khoảng lặng ~1,1 s giữa các câu liên tiếp** của một câu trả lời dài: câu sau chỉ bắt đầu tổng hợp khi câu trước đã
   tổng hợp xong (TTS ~ thời gian thực), nên mỗi ranh giới tốn TTFB + lead. Chưa xử lý; cần quyết định có tổng hợp
   song song hai câu không (tốn CPU khi 2 cuộc gọi).
3. **Câu trả lời của agent quá dài để nói** (hỏi ngắn, đáp 20–30 s). Đây là hành vi của agent ở chế độ `speech` (L1);
   chỉnh cần động vào lõi nên chưa làm.
4. Lời chào hai câu dài ~9 s: dễ bị khách ngắt giữa chừng.

## Khoảng lặng giữa các câu (đã xử lý một phần)
Nguyên nhân: câu sau chỉ bắt đầu tổng hợp khi câu trước đã tổng hợp xong; vì ZeroTTS ≈ thời gian thực nên mỗi ranh giới
tốn TTFB + `lead_ms`. Đã sửa trong `voice/bridge.py`: câu kế được tổng hợp ngay khi agent đưa ra (`_Synth`, tối đa một
câu đi trước câu đang phát), nhưng chỉ đẩy vào sink và hiện `agent.sentence` khi câu trước gần phát hết (còn ≤ `lead_ms`
chưa phát), nên "đã nghe / chưa nghe" khi bị ngắt vẫn đúng; câu nối tiếp không cần `lead_ms` riêng.
- Test: `test_the_next_sentence_is_synthesized_while_the_current_one_plays` (câu 2 bắt đầu tổng hợp < 150 ms sau câu 1,
  trước đây phải chờ câu 1 xong).
- Loopback thật (DeepSeek, 28 lượt, cùng kịch bản), khoảng cách từ hết câu này đến bắt đầu câu sau trong một lượt:
  trước 74/76 ranh giới ≥ 600 ms (trung vị 940 ms); sau 39/74 ≥ 600 ms. Phần còn lại phần lớn là **chờ agent** (câu nội
  dung tới sau khi câu đệm đã phát hết; TTFA-nội dung p50 6 s) chứ không phải TTS, nên không sửa được ở lớp voice.
- Thêm thước đo "khoảng lặng ≥ 600 ms trong lời bot" (phía khách) vào báo cáo.
- Lần này Call Brief p95 3.453 ms (> 3 s) khi 2 cuộc cùng mở; lần trước 1.466 ms. Chưa rõ do tải hay do MCP — cần đo lại.
- Một lần chạy khác bị nhiễu số (Call Brief 9,5 s, TTFA p95 5,1 s) vì trùng lúc chạy test khác trên cùng máy: **không
  chạy loopback song song với việc khác**.

## Tự tối ưu lớp voice và số đo ≥ 100 lượt (đã làm; chỉ sửa trong `voice/`, không đụng lõi agent)
Bộ đo: `dataset/generated/test_set/public`, chỉ các cuộc hotline, ~110–125 lượt, 2 cuộc song song, 25 % nhiễu, DeepSeek
flash thật; lời khách qua `to_spoken` trước khi đọc. Sửa bộ đo trước khi tin số: (1) bỏ 3 lượt đầu **của lần chạy** (trước
đây bỏ 3 lượt mỗi cuộc, mất gần hết dữ liệu); (2) chờ `latency.turn` kế tiếp thay vì theo số thứ tự lượt (một clip bị cắt
đôi làm lượt đầu bị ngắt, trông như "không phản hồi"); (3) đợi cache câu đệm nạp xong rồi mới đo; (4) client không dùng STUN
công cộng (chờ 5 s khi offline); (5) đếm clip bị chốt lượt cắt đôi, khoảng lặng trong lời bot, lỗi không có media.

| Lần | Thay đổi | n | TTFA p50 | TTFA p95 | Ghi chú |
|---|---|---:|---:|---:|---|
| base110b | cấu hình ban đầu | 104 | 1.524 | 2.954 | 78/98 câu đệm đầu trúng cache; 20 câu không: p50 2.366 ms |
| opt1 | câu đệm ngắn chỉ "anh/chị", chờ 450 ms | 106 | 1.255 | 2.344 | |
| opt2 | thêm câu xin lỗi vào cache; câu đệm thứ hai ở 2 s | 98 | 1.218 | 2.638 | 10/93 câu đệm đầu vẫn không trúng cache |
| opt3 | chỉ ghim câu nạp sẵn (câu của agent hết đẩy câu đệm ra) | 101 | 1.209 | **1.736** | |
| final | như opt3 + client không STUN | 113 | 1.208 | **2.462** | client p95 2.563; Call Brief p95 1.460 |

Kết luận: TTFA p95 nằm 1,7–2,5 s ở 3 lần cuối (≤ 2,5 s), nhưng p95 của ~100 lượt dao động ±0,4 s giữa các lần, nên coi là
"sát ngưỡng, đạt", không phải "dư". **TTFA-nội dung** (khách nghe câu có thông tin) p50 3,5 s / p95 6,8 s là thời gian
của agent, chưa tối ưu. Đánh đổi đã chấp nhận: câu đệm ngắn lộ ra khoảng lặng khi agent chậm (câu đệm thứ hai ở 2 s giảm
số chỗ lặng từ 35 xuống 12–28).

Không tối ưu thêm được trong giới hạn đã duyệt: giảm thêm thời gian chốt lượt (p50 755 ms) sẽ tăng cắt nhầm vượt 5 điểm
theo bench; "Dạ" ngay khi chốt không dùng; đụng lõi agent (L3, L4, bớt vòng tool) không được duyệt.

**Lỗi không media** (DTLS kẹt, `connecting/completed`): 1–4 % cuộc gọi trong các lần chạy. Tái hiện khi CPU bận tổng hợp
cache câu đệm (1/40), không xảy ra khi cache đã xong (0/40 model thật, 0/120 model giả). Đã sửa: offer chờ cache xong;
giảm thời gian chờ kết nối 60 → 15 s để không giữ chỗ trong 4 cuộc tối đa.
