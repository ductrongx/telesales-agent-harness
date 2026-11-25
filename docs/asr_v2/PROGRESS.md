# Tiến độ ASR v2

Cập nhật: 25/11/2026 (giờ Việt Nam).

## Baseline sau khi đồng bộ main

Từ các lượt tiếp theo, giữ đúng 10 ID fixed trong baseline manifest: S004-1, S028-1, S081-1, S006-1, S062-1, S011-1, S024-1, S082-1, S014-1, S020-1. Không mở rộng tập ID.

Nhánh đã fast-forward `main` tới `abd4b97` (ground truth cập nhật các trường `entities_rule` và `entities_multi`). Ground truth hiện tại SHA256 `4eab847b1a375b864d2058321215d8da2c0e7a3a9b7aa40568ada2f93c205dbd`. Bảng model xếp hạng bằng WER/CER sau `normalize_asr_text` đối xứng trên reference và hypothesis; raw/basic chỉ dùng phân tích.

Whisper small baseline, 10 ID seed 20261124: WER 11,61%, CER 5,27%, RTF 0,319. Whisper base trên cùng ID: 23,91% / 11,25%, RTF 0,148. Base có 74M tham số và small 244M theo [bảng OpenAI](https://github.com/openai/whisper); do cùng ID/config nên chênh lệch không đến từ audio khó khác nhau. Hypothesis cũ đã chấm lại theo ground truth mới.

## Decoder, VAD và CPU

Tắt previous-text conditioning trên development 10 ID: WER 11,17%, CER 4,63%, RTF 0,249. Beam 1 + no-prev kém baseline; beam 3/5 không cải thiện nhất quán. Tắt VAD và beam 5 cho transcript giống baseline.

CPU threads=4 cũng cho transcript/accuracy giống baseline nhưng RTF 0,361 trong một lần đo. Cấu hình 2 worker ×2 threads hoàn thành development 10 ID ở hai lượt; transcript giống baseline cả hai. Wall RTF là 0,292 và 0,268 so với serial 0,319, tăng throughput trung bình khoảng 14,2%. Lượt lặp lấy mẫu peak RSS đồng thời 1.638.875.136 byte (~1,53 GiB).

## PhoWhisper và Zipformer

PhoWhisper base, Transformers 4.57.6 / Torch 2.6 CPU, cùng 10 ID, chunk 30 giây: WER 17,01%, CER 11,94%, RTF 0,655. S062-1 có 162 lỗi từ trên reference 151 từ; Transformers cảnh báo chunking 30 giây còn experimental cho seq2seq.

PhoWhisper-small chính thức đã tải theo revision `a86b604c346caf7148c37512eafe783a16420adb`, chuyển sang CT2 int8 và chạy cùng 10 ID: WER 32,19%, CER 27,90%, RTF 1,250. Smoke S006-1 cũng kém. Không chọn PhoWhisper-small cho cấu hình hiện tại. License BSD-3-Clause; SHA256 model.bin CT2 `25c9e77010ce22372d6c12831d2f33fb1a86bdceb9fa9cd41f4596fd37b71db1`.

Whisper tiny Systran CT2 int8 chạy trên đúng 10 ID fixed: WER 37,23%, CER 19,77%, RTF 0,110, RSS sample 333 MiB. Nhanh nhưng không phù hợp làm baseline. Revision d90ca5fe, MIT. Zipformer vi r3 tiếp tục lỗi reshape với package int8 khi gọi đúng API trong README trên S004-1; run dừng ở smoke, không chấm accuracy.

Đã thử Whisper small với `initial_prompt` chỉ chứa thuật ngữ bán hàng chung, không có transcript hay tên/mã từ ground truth. Trên cùng 10 ID/hash, normalized WER/CER là 12,63%/6,14%, RTF 0,366 so với baseline 11,61%/5,27% và 0,319. Lỗi từ tăng ở 4 ID, giảm ở 3, không đổi ở 3; không giữ prompt này.

Đã tải và pin PhoASR-whisper-small từ revision `da2d9ae0ac0a6a6faba20add61c2e980ccd85037` (model SHA256 `06fb9b6f…`). Đầu tiên thử inference thủ công trên 30 giây đầu nhưng phát hiện bị cắt; sau đó thử cửa sổ chồng lấn 5 giây trên 10 ID (13,94%/9,26%, RTF 0,398) và đúng pipeline model card với Transformers 4.48.0 trên 10 ID (WER/CER normalized 14,01%/9,60%, RTF 0,441, RSS sampled max 3,07 GiB). Pipeline model card nhận đủ audio; cùng ground truth/audio hashes với baseline. Model không cải thiện so với Whisper small; không promote. Model card ghi BSD 3-Clause Clear và Qualcomm Responsible AI License, intended use nghiên cứu/giáo dục.

P1 Vietnamese Wav2Vec2 base (`dragonSwing`, Apache-2.0, 94,4M tham số, revision `2d658ec1a90820fee04e9d2edc3cf31ededa4886`) chạy đủ fixed 10 ID với Transformers/Torch CPU float32 và greedy CTC: normalized WER/CER 24,01%/11,65%, RTF 0,113, RSS sampled max 908 MiB. Kém baseline; WER xấu hơn ở 9/10 ID, cải thiện nhẹ ở S024-1. Không promote.

Đã thử VietASR Zipformer2 int8 revision `46adacf22d379e3d6b860d5d08e9fb02cbc122ea` qua sherpa-onnx 2.0.3/ORT 1.20.1, dùng Silero VAD tách câu tối đa 25 giây và modified beam search 4: normalized WER/CER 14,09%/10,46%, RTF 0,060, RSS sampled max 783 MiB trên cùng 10 ID. Nhanh nhất nhưng vẫn kém baseline; WER tốt hơn baseline ở 2 ID, bằng 1, xấu hơn 7. SDK C++ Windows gặp lỗi DLL initialization 1114; model ONNX đọc được qua sherpa sau VAD segmentation. License Apache-2.0; không dùng TEN-VAD.

## Holdout và dữ liệu

Drive folder `audio_sale` có 100 WAV (~449 MiB). Đã tải đủ 100/100 vào `dataset/generated/audio_zerotts/cloned`; tất cả tên/kích thước khớp inventory Drive và có ground truth. Mười ID holdout được lấy từ 10 nhóm `C` chưa xuất hiện trong các run cũ, seed 20261125: S015-1, S026-1, S005-1, S003-1, S072-1, S010-1, S029-1, S007-1, S023-1, S055-1.

Trên holdout, Whisper small main đạt WER 11,38%, CER 5,13%, RTF 0,342. Cùng 10 ID với previous-text tắt đạt 11,35% / 4,77%, RTF 0,280. Chênh lệch WER chỉ 1 lỗi từ trên 2.679 từ; CER giảm 31 lỗi ký tự. Đây là lợi ích nhỏ trên một holdout 10 ID, chưa đủ để promote cấu hình.

## Còn phải làm

Còn nghe thủ công audio với ground truth (ưu tiên S006-1, S024-1, PhoWhisper S062-1), hoàn tất audit/report, và benchmark true streaming theo đề gốc (không mô phỏng file-first). VietASR native streaming chưa chạy được do DLL Windows lỗi; BTC audio chính thức chưa có trong checkout. Không chạy inference có LLM; Entity Accuracy chưa được đo.

- Đã chẩn đoán 3 ID dài PhoWhisper source vs CT2; source tốt hơn nhưng khác đường decode và cực chậm, chưa cô lập nguyên nhân. Chi tiết trong `MODEL_COMPARISON.md`.
