# Báo cáo benchmark ASR Zipformer

## Kết quả cuối cùng: main và bản hiện tại

Đánh giá được chấm lại trên audio có cùng SHA-256 giữa main và bản hiện tại. Team clean có 165 audio ghép cặp; team noisy có 55. Bản hiện tại cũng chạy/chấm đủ 220 audio clean. Money accuracy gộp các trường `*_vnd`; phone accuracy dùng trường `phone`. Denominator loại trường không có ground truth (`unscored`).

| Tập | Phiên bản | Số audio | WER | CER | Entity overall | Money entity | Phone entity | Diarization turn |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Team clean, cùng hash | Main | 165 | 12,1% | 6,9% | 56,2% (264/470) | 72,0% (67/93) | 100% (1/1) | 94,1% |
| Team clean, cùng hash | Hiện tại | 165 | 12,0% | 6,9% | 59,8% (281/470) | 72,0% (67/93) | 100% (1/1) | 94,1% |
| Team noisy, cùng hash | Main | 55 | 11,6% | 6,4% | 51,1% (89/174) | 83,9% (26/31) | 100% (1/1) | 87,0% |
| Team noisy, cùng hash | Hiện tại | 55 | 11,6% | 6,4% | 51,7% (90/174) | 83,9% (26/31) | 100% (1/1) | 87,0% |
| Team clean, toàn bộ | Hiện tại | 220 | 11,8% | 6,7% | 57,8% (372/644) | 75,0% (93/124) | 100% (2/2) | 92,6% |
| BTC | Main | 4 | 8,8% | 5,4% | 86,2% (25/29) | 100% (8/8) | 100% (1/1) | 91,2% |
| BTC | Hiện tại | 4 | 8,8% | 5,4% | 86,2% (25/29) | 100% (8/8) | 100% (1/1) | 91,2% |

Trên cohort clean cùng hash, entity overall tăng 3,6 điểm phần trăm; WER giảm 0,1 điểm. Trên noisy cùng hash, entity overall tăng 0,6 điểm; WER/CER không đổi. Money và phone entity đã được tính riêng cho cả hai cohort. Mẫu phone nhỏ (1 trường ở mỗi cohort ghép cặp; 2 trường ở clean 220), nên 100% không đại diện độ chính xác trên tập phone lớn.

**Đã đủ 220 audio clean:** report xác nhận 220/220 hoàn tất, ASR hoàn tất 220, lỗi 0. So sánh main clean 165 với hiện tại clean 220 là lệch cohort; so sánh hash-matched 165 mới là đối chiếu trực tiếp. Số main 220 cũ (WER 12,0%, CER 6,8%, entity overall 54,8%) là tập trộn 165 clean + 55 noisy; không nên so trực tiếp entity của tập trộn đó với clean 220. Vì vậy việc entity main trông cao/thấp hơn có thể đến từ thành phần clean/noisy và cohort khác nhau, không phải do bản hiện tại mới chạy thiếu audio.

### Timing ASR cuối cùng

| Phần trong kết quả clean 220 | Audio | ASR seconds | Audio seconds | Nguồn timing |
| --- | ---: | ---: | ---: | --- |
| Audio clean reuse | 165 | 383,183 | 8.386,720 | Giữ timing checkpoint cũ theo hash |
| Audio clean inference mới | 55 | 215,729 | 3.328,700 | Timing lần inference hiện tại |
| **Tổng clean 220** | **220** | **598,912** | **11.715,420** | Reuse timing cũ + inference mới |
| Audio noisy reuse | 55 | 172,793 | 3.328,700 | Giữ timing cũ; không chạy ASR mới |

Tốc độ clean gộp là 3,07 giây ASR trên mỗi phút audio. Các audio reuse giữ nguyên số timing cũ, kể cả khi lượt cũ nhanh hơn. Không thay timing cũ bằng thời gian của lượt đánh giá mới.

Artifacts chi tiết nằm trong thư mục local `runs/local-asr` và không được commit; kết quả tổng hợp ở `team-final-comparison.json`. Chuẩn hóa WER/CER áp dụng đối xứng NFC, chữ thường và biểu diễn số/mã tiếng Việt; không dùng thay thế theo đáp án hoặc sửa lỗi từ vựng dựa trên reference. Bộ noisy là 55 bản ghép cặp và được chấm riêng.

## Cách tính và phạm vi đo

- **WER/CER cuối.** Chuẩn hoá đối xứng NFC, chữ thường và cách biểu diễn số/mã tiếng Việt; sau đó bỏ dấu câu và gộp khoảng trắng. Tổng WER/CER gộp số lỗi trên tổng số từ/ký tự. Không dùng thay thế theo đáp án, ITN nghiệp vụ hay sửa lỗi từ vựng dựa trên reference.
- **Entity cuối.** Extractor nhận kết quả pipeline trên transcript ASR, không sửa transcript theo từ vựng reference. Điểm tính khớp chính xác sau ITN, mỗi trường có nhãn tính một lần; nếu trường có nhiều giá trị tham chiếu, khớp một giá trị là đủ. Điểm không trừ trường dự đoán thêm. Entity tiền gộp các trường `*_vnd`; entity số điện thoại dùng trường `phone`. Ô `unscored` không tính vào mẫu số.
- **Thời gian ASR cuối.** Lấy 60 nhân tổng giây nhận dạng chia tổng giây audio. Team clean 220 có 11.715,42 giây audio và 598,912 giây ASR (3,07 giây ASR/phút audio). Gồm 165 timing cũ được giữ nguyên theo audio hash và 55 timing inference mới. Đây chỉ là thời gian nhận dạng; các mốc TTFT, TTFA và độ trễ toàn phản hồi cần đo tại ranh giới ứng dụng.
- **Phân vai.** Ánh xạ cụm người nói sang vai A/C theo thời gian chồng lấn trong từng bản, rồi kiểm tra vai tại điểm giữa mỗi lượt có nhãn. Có 72 cuộc gọi Team với 428 lượt tham chiếu, trong đó gán được 421 lượt và đúng vai 394 lượt. Bộ D01–D04 gán được 33/34 lượt và đúng vai 21 lượt.

Trước hiệu chỉnh từ vựng, WER/CER trên Team sạch là 11,1%/5,5%, trên Team nhiễu là 12,2%/6,6% và trên D01–D04 là 9,7%/5,6%. Trong 55 cặp sạch và nhiễu, WER trung bình tăng 0,75 điểm phần trăm khi thêm nhiễu.

## Phân tích entity lịch sử trên 100 cuộc gọi

Phần này là kết quả của lượt Team hybrid 100 trước đây, dùng checkpoint và cấu hình extractor khác với bảng kết quả cuối ở trên. Không so trực tiếp tỷ lệ 77,0% với cohort final 165/220; dùng các cohort hash-matched trong bảng final để so sánh main và bản hiện tại.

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
uv sync --project dataset/generation/tts/vieneu_env
uv run --project dataset/generation/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py --dialogues-only
```

Giữ WAV sạch và file thời gian cùng nhau. Tool thêm nhiễu giữ nguyên số mẫu và ghi SHA-256, loại nhiễu, SNR vào manifest. Có thể dùng lại mốc thời gian bản sạch cho bản nhiễu tương ứng.

```powershell
python scripts/dataset/noise_batch_augment.py --clean-dir archive/clean --noise-dir archive/final_input/noise --dialogue-ids archive/noise_ids.txt --metadata archive/final_input/noise_preview_manifest.json --output-dir runs/team-noisy
```

D01, D02 và D04 dùng Trúc Ly cho vai khách nữ miền Bắc. D03 dùng Quang Sơn cho vai khách nam miền Trung theo nhãn BTC. Vai nhân viên dùng Đoan Trang cho D01 và D03, Thục Đoan cho D02 và D04. D02 có nhiễu quán cà phê, SNR mục tiêu 15 dB. Bốn WAV và file thời gian nằm trong `dataset/btc/asr/synthetic_audio/`.

```powershell
uv run --project dataset/generation/tts/vieneu_env python scripts/dataset/generate_vieneu_tts.py --config dataset/generation/tts/vieneu_btc_smoke.yml --dialogue-id D01 --dialogue-id D02 --dialogue-id D03 --dialogue-id D04 --dialogues-only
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
    uv run python scripts/eval/run_asr_eval.py --mode asr-only --ground-truth dataset/generated/asr_final/ground_truth.json --audio-dir dataset/generated/asr_final/audio --ids $ids --out "runs/local-asr/$batch"
    if ($LASTEXITCODE -ne 0) { throw "ASR failed for $batch" }
}
```

Mỗi bản chạy thành công lưu lại checkpoint nhận dạng. Có thể dùng cùng WAV và truyền thư mục `predictions` vào `--replay-asr` với `--mode full-pipeline`. Để chỉ chạy lại extractor trên cả transcript và lượt nói đã lưu, dùng lệnh dưới đây từ worktree benchmark.

```powershell
python scripts/audio/reextract_entities_checkpoint.py --source-run runs/zipformer-team100-extractor-diarization --ground-truth runs/zipformer-team100-extractor-diarization/ground_truth.json --audio-dir ../../archive/clean --out runs/zipformer-team100-entity-gemini35lite --env-file ../../.env --model fast-fallback-gemini --sku-reading-mode both
```

Nếu lượt chạy có lỗi nhà cung cấp, runner ghi trạng thái `degraded`. Dùng `--retry-from` trỏ tới lượt đó, một thư mục đầu ra mới và `--delay-seconds` nếu cần giãn cách. Runner chỉ gọi lại extractor cho những bản bị fallback rồi chấm lại toàn bộ tập.

Các artifact của kết quả cuối nằm cục bộ trong `runs/local-asr/team-final-220-clean-v1/`, `runs/local-asr/team-final-55-noisy-v1/`, `runs/local-asr/team-main-clean165-comparison/`, `runs/local-asr/team-main-noisy55-comparison/` và `runs/local-asr/btc-final-after-entityfix-v1/`. Các lần chạy cũ nêu trong phần lịch sử lưu ở thư mục benchmark tương ứng trên máy.
