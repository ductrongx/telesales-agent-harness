# Báo cáo benchmark ASR Zipformer

## Kết quả theo chỉ số M1 và M2

WER, CER, entity tổng, entity tiền, entity số điện thoại và thời gian xử lý ASR áp dụng cho M1 và M2. WER sạch và nhiễu được trình bày theo từng nhóm dữ liệu. Độ chính xác phân vai theo lượt áp dụng cho M2.

| Chỉ số | Team sạch (220) | Team nhiễu (55) | Team hybrid (100) | BTC tổng hợp (4) |
| --- | ---: | ---: | ---: | ---: |
| WER | 10,5% | 11,6% | 10,7% | 8,8% |
| CER | 5,3% | 6,4% | 5,4% | 5,4% |
| Độ chính xác entity tổng | — | — | **77,0% (228/296)** | 48,3% (14/29) |
| Độ chính xác entity tiền | — | — | **83,1% (49/59)** | 75,0% (6/8) |
| Độ chính xác entity số điện thoại | — | — | **100% (1/1)** | 100% (1/1) |
| Thời gian ASR trên mỗi phút audio | 1,55 giây | 1,16 giây | 1,58 giây | 1,48 giây |
| WER sạch (`wer_clean`) | 10,9% | — | 11,1% | 8,8% |
| WER nhiễu (`wer_noisy`) | — | 12,1% | — | 9,0% |
| Độ chính xác phân vai theo lượt | — | — | **92,1% (394/428)** | 61,8% (21/34) |

Hai lượt Team sạch và Team nhiễu chỉ chạy nhận dạng. Dấu — chỉ ô chưa đo hoặc không có nhóm dữ liệu tương ứng. Bộ nhiễu gồm 55 bản ghép cặp với bản sạch. D01–D04 là WAV tổng hợp theo kịch bản công khai. Điểm chính thức cần audio chấm riêng của BTC.

## Cách tính và phạm vi đo

- **WER/CER.** Chuẩn hoá NFC, chữ thường, dấu câu, khoảng trắng và cách biểu diễn số giống nhau cho transcript và bản tham chiếu. WER/CER tổng gộp số lỗi trên tổng số từ/ký tự. `wer_clean` và `wer_noisy` là trung bình WER từng bản ghi.
- **Entity.** Extractor nhận transcript đã hiệu chỉnh từ vựng và chuẩn hoá giá trị nghiệp vụ. Điểm cấp hội thoại tính khớp chính xác sau ITN, mỗi trường có nhãn tính một lần. Nếu trường có nhiều giá trị tham chiếu, khớp một giá trị là đủ. Điểm này không trừ trường dự đoán thêm. Entity tiền gộp các trường `*_vnd`, entity số điện thoại dùng trường `phone`. Mỗi tập có chấm entity chỉ có một trường số điện thoại có nhãn.
- **Thời gian ASR.** Lấy 60 nhân tổng số giây nhận dạng chia tổng số giây audio. Trên 220 bản sạch, ASR xử lý 11.715,42 giây audio trong 301,86 giây, RTF 0,0258, p95 là 3,90 giây mỗi bản. Số đo chỉ tính nhận dạng và cho thấy tốc độ nhanh hơn thời gian thực trong lượt offline. Các mốc TTFT, TTFA và độ trễ toàn phản hồi của BTC cần đo tại ranh giới ứng dụng.
- **Phân vai.** Ánh xạ cụm người nói sang vai A/C theo thời gian chồng lấn trong từng bản, rồi kiểm tra vai tại điểm giữa mỗi lượt có nhãn. Có 72 cuộc gọi Team với 428 lượt tham chiếu, trong đó gán được 421 lượt và đúng vai 394 lượt. Bộ D01–D04 gán được 33/34 lượt và đúng vai 21 lượt.

Trước hiệu chỉnh từ vựng, WER/CER trên Team sạch là 11,1%/5,5%, trên Team nhiễu là 12,2%/6,6% và trên D01–D04 là 9,7%/5,6%. Trong 55 cặp sạch và nhiễu, WER trung bình tăng 0,75 điểm phần trăm khi thêm nhiễu.

## Phân tích entity trên 100 cuộc gọi

Gemini 3.5 Flash-Lite xử lý đủ 100 bản ghi dựa trên checkpoint ASR và diarization. Lượt đầu có 20 bản gặp giới hạn tốc độ. Sau khi gửi lại riêng 20 bản với khoảng nghỉ, kết quả cuối có đủ 100 bản và không còn bản nào dùng fallback do lỗi nhà cung cấp. Điểm cấp hội thoại tăng từ 34,1% (101/296) ở lượt cũ lên 77,0% (228/296). Lượt chỉ dùng quy tắc cục bộ đạt 53,4% (158/296).

| Trường | Khớp / có nhãn |
| --- | ---: |
| Giá bán (`price_vnd`) | 38/42 |
| Ngân sách (`budget_vnd`) | 6/8 |
| Phí đổi trả (`exchange_fee_vnd`) | 3/4 |
| Ngưỡng miễn phí vận chuyển (`min_free_ship_vnd`) | 2/4 |
| Phụ phí hàng cồng kềnh (`bulky_fee_vnd`) | 0/1 |
| SKU | 56/92 |
| Hạn khuyến mãi | 32/34 |
| Phương thức thanh toán | 16/20 |
| Bảo hành | 9/10 |
| Trở ngại mua hàng (`blocker`) | 18/23 |

Bộ chuẩn hoá SKU hỗ trợ đọc liền hoặc đánh vần theo catalog, với các chế độ `both`, `spelled` và `joined`. Việc tăng danh sách ứng viên từ 6 lên 10 nâng độ bao phủ SKU tham chiếu từ 103/122 lên 112/122 trên transcript đã lưu. Quy tắc cục bộ nhận thời hạn bảo hành theo tháng hoặc năm và phân biệt ngưỡng miễn phí vận chuyển với cước vận chuyển.

Điểm audit entity theo lượt của Team là **39,3% (220/560)**. Lượt dự đoán được gán vào lượt tham chiếu có thời lượng chồng lấn lớn nhất. Trong 340 trường không khớp, 162 trường thiếu hoặc sai ngay ở cấp hội thoại, 124 trường có giá trị đúng trong hội thoại nhưng lệch lượt, và 54 trường thuộc lượt tham chiếu không có lượt dự đoán được gán. D01–D04 đạt 25,7% (9/35) theo cách này. Scorer BTC chấm bổ sung theo `idx` khi dự đoán có `turns[]`.

## Dữ liệu WAV và nhiễu

Bộ Team gồm 100 bản từ đợt trước và 120 bản VieNeu. Đặt `dataset.input_file` trỏ đến ground truth tương ứng và truyền một `--dialogue-id` cho mỗi hội thoại cần sinh. Cấu hình mặc định chọn hội thoại khách miền Trung. Tool sinh WAV mono 48 kHz và file thời gian theo lượt.

```powershell
uv sync --project dataset/genaration/tts/vieneu_env
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py --dialogues-only
```

Giữ WAV sạch và file thời gian cùng nhau. Tool thêm nhiễu giữ nguyên số mẫu và ghi SHA-256, loại nhiễu, SNR vào manifest. Có thể dùng lại mốc thời gian bản sạch cho bản nhiễu tương ứng.

```powershell
python scripts/dataset/noise_batch_augment.py --clean-dir archive/clean --noise-dir archive/final_input/noise --dialogue-ids archive/noise_ids.txt --metadata archive/final_input/noise_preview_manifest.json --output-dir runs/team-noisy
```

D01, D02 và D04 dùng Trúc Ly cho vai khách nữ miền Bắc. D03 dùng Quang Sơn cho vai khách nam miền Trung theo nhãn BTC. Vai nhân viên dùng Đoan Trang cho D01 và D03, Thục Đoan cho D02 và D04. D02 có nhiễu quán cà phê, SNR mục tiêu 15 dB. Bốn WAV và file thời gian nằm trong `dataset/btc/asr/synthetic_audio/`.

```powershell
uv run --project dataset/genaration/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py --config dataset/genaration/tts/vieneu_btc_smoke.yml --dialogue-id D01 --dialogue-id D02 --dialogue-id D03 --dialogue-id D04 --dialogues-only
uv run --with av --with soundfile python scripts/dataset/prepare_btc_audio.py --clean runs/btc-vieneu-regional/clean --noise archive/final_input/noise/cafe.wav --out runs/btc-vieneu-regional/audio
```

## Tái lập benchmark

Cài bằng `uv sync`. Đặt bốn file ONNX được liệt kê trong `MODEL_FILES` của module STT vào `models/asr/zipformer-30m-rnnt-6000h`. Model nguồn là `hynt/Zipformer-30M-RNNT-6000h`. API upload và runner dùng Zipformer qua cấu hình voice.

Trên Windows, Silero VAD qua faster-whisper có thể xung đột DLL ONNX Runtime với Sherpa. Runner dùng bộ lọc năng lượng RMS theo khung 30 ms, nối khoảng ngắt ngắn, đệm rìa đoạn nói và kéo đoạn quá ngắn lên ít nhất 1,5 giây trước khi giải mã. Trình chạy nạp DLL từ gói Sherpa tương ứng.

Dùng bản dataset cục bộ hoặc tải [dataset Kaggle riêng](https://www.kaggle.com/datasets/phuongthao205/sudo-asr-final-zipformer-input) bằng tài khoản có quyền. Chép `dataset/generated/asr_final/`, `selection.json` và `manifest.json` vào repo. Dùng thư mục đầu ra mới cho mỗi lượt.

```powershell
$selection = Get-Content selection.json -Raw | ConvertFrom-Json
foreach ($batch in @('team_asr_only_remaining', 'team_full_100')) {
    $ids = $selection.$batch
    uv run python scripts/run_asr_eval.py --mode asr-only --ground-truth dataset/generated/asr_final/ground_truth.json --audio-dir dataset/generated/asr_final/audio --ids $ids --out "runs/local-asr/$batch"
    if ($LASTEXITCODE -ne 0) { throw "ASR failed for $batch" }
}
```

Mỗi bản chạy thành công lưu lại checkpoint nhận dạng. Có thể dùng cùng WAV và truyền thư mục `predictions` vào `--replay-asr` với `--mode full-pipeline`. Để chỉ chạy lại extractor trên cả transcript và lượt nói đã lưu, dùng lệnh dưới đây từ worktree benchmark.

```powershell
python scripts/reextract_entities_checkpoint.py --source-run runs/zipformer-team100-extractor-diarization --ground-truth runs/zipformer-team100-extractor-diarization/ground_truth.json --audio-dir ../../archive/clean --out runs/zipformer-team100-entity-gemini35lite --env-file ../../.env --model fast-fallback-gemini --sku-reading-mode both
```

Nếu lượt chạy có lỗi nhà cung cấp, runner ghi trạng thái `degraded`. Dùng `--retry-from` trỏ tới lượt đó, một thư mục đầu ra mới và `--delay-seconds` nếu cần giãn cách. Runner chỉ gọi lại extractor cho những bản bị fallback rồi chấm lại toàn bộ tập.

Các artifact cục bộ nằm trong `runs/zipformer-team220-current/`, `runs/zipformer-team55-current/`, `runs/zipformer-team100-entity-gemini35lite-retry/` và `runs/btc-vieneu-regional/final/`.
