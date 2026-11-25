# So sánh model

Bảng chỉ xếp hạng bằng **WER normalized** và **CER normalized** từ `normalize_asr_text` của dự án. Hàm được áp dụng đối xứng cho reference và hypothesis; không dùng LLM. Chỉ so trực tiếp khi cùng ID, audio hash, ground-truth hash và phiên bản normalizer. Ground truth sau main `abd4b97` có SHA256 `4eab847b1a375b864d2058321215d8da2c0e7a3a9b7aa40568ada2f93c205dbd`.

| Model / cấu hình | Backend / precision | Tập | WER normalized | CER normalized | RTF | RSS lấy mẫu | Hoàn tất | Kết luận |
|---|---|---|---:|---:|---:|---:|---:|---|
| Whisper small, baseline main bật VAD | faster-whisper / CT2 4.6 int8 | Development 10 ID, seed 20261124 | 11,61% | 5,27% | 0,319 | 536 MiB | 10/10 | Baseline hiện tại |
| Whisper base | faster-whisper / CT2 4.6 int8 | Cùng 10 ID, chấm theo GT `abd4b97` | 23,91% | 11,25% | 0,148 | 202 MiB | 10/10 | Nhanh hơn nhưng kém chính xác trên tập này |
| Whisper tiny | faster-whisper / CT2 4.6 int8 | Cùng 10 ID fixed, GT `abd4b97` | 37,23% | 19,77% | 0,110 | 333 MiB | 10/10 | Nhanh nhất trong các model Whisper đã thử nhưng sai nhiều; không chọn làm baseline |
| Small, tắt previous-text conditioning | faster-whisper / CT2 4.6 int8 | Development 10 ID | 11,17% | 4,63% | 0,249 | 388 MiB | 10/10 | Ứng viên tốt nhất trên development |
| Small, prompt thuật ngữ bán hàng chung | faster-whisper / CT2 4.6 int8 | Cùng 10 ID, GT `abd4b97` | 12,63% | 6,14% | 0,366 | 526 MiB | 10/10 | Xấu hơn baseline; lỗi từ tăng ở 4 ID, giảm ở 3, giữ nguyên ở 3 |
| Small, beam 1 + tắt conditioning | faster-whisper / CT2 4.6 int8 | Development 10 ID | 12,85% | 5,46% | 0,159 | 373 MiB | 10/10 | Nhanh hơn nhưng chất lượng giảm |
| Small, beam 3 | faster-whisper / CT2 4.6 int8 | Development 10 ID | 11,79% | 5,12% | 0,248 | 388 MiB | 10/10 | Không cải thiện nhất quán |
| Small, beam 5 | faster-whisper / CT2 4.6 int8 | Development 10 ID | 11,61% | 5,27% | 0,322 | 530 MiB | 10/10 | Transcript trùng baseline |
| Small, VAD tắt | faster-whisper / CT2 4.6 int8 | Development 10 ID | 11,61% | 5,27% | 0,316 | 521 MiB | 10/10 | Transcript trùng baseline |
| Small, CPU threads=4 | faster-whisper / CT2 4.6 int8 | Development 10 ID | 11,61% | 5,27% | 0,361 | 535 MiB | 10/10 | Transcript trùng baseline; chậm hơn trong một lần đo |
| Small, 2 worker × 2 threads | faster-whisper / CT2 4.6 int8 | Development 10 ID, 2 lượt | 11,61% | 5,27% | 0,280* (0,292/0,268) | peak đồng thời 1,53 GiB | 10/10 ×2 | Transcript trùng baseline; nhanh hơn trung bình 14,2% theo hai lần đo |
| Small, baseline main bật VAD | faster-whisper / CT2 4.6 int8 | Holdout 10 ID, 10 nhóm C chưa dùng | 11,38% | 5,13% | 0,342 | 551 MiB | 10/10 | Mốc holdout |
| Small, tắt previous-text conditioning | faster-whisper / CT2 4.6 int8 | Cùng holdout 10 ID | 11,35% | 4,77% | 0,280 | 550 MiB | 10/10 | Chênh 1 lỗi từ và 31 ký tự; hiệu quả nhỏ, chưa promote |
| PhoWhisper base | Transformers 4.57.6 / Torch 2.6 CPU | Development 10 ID; chunk 30 giây | 17,01% | 11,94% | 0,655 | — | 10/10 | Kém small; chunk seq2seq còn experimental |
| PhoWhisper-small chính thức | faster-whisper / CT2 4.6 int8 | Development 10 ID | 32,19% | 27,90% | 1,250 | 546 MiB | 10/10 | Kém rõ trong cấu hình hiện tại; không promote |
| PhoWhisper-small source checkpoint (3 ID dài: S006/S024/S011) | Transformers 4.57.6 / Torch 2.6 CPU float32, chunk 30s, không VAD | Cùng 3 ID, GT `abd4b97` | 13,11% | 6,05% | 102,24* | 2,0 GiB | 3/3 | Tốt hơn CT2 trên các ID này; khác backend/VAD/chunk nên chưa kết luận lỗi chuyển đổi; quá chậm |
| PhoASR-whisper-small, pipeline model card | Transformers 4.48.0 / Torch 2.6 CPU float32 | Cùng fixed 10 ID, GT `abd4b97` | 14,01% | 9,60% | 0,441 | 3,07 GiB | 10/10 | Kém baseline; tốc độ chậm hơn; không promote |
| PhoASR-whisper-small, cửa sổ chồng lấn 5 giây (diagnostic) | Transformers 4.57.6 / Torch 2.6 CPU float32 | Cùng fixed 10 ID, GT `abd4b97` | 13,94% | 9,26% | 0,398 | 4,78 GiB | 10/10 | Cấu hình tự chia chunk không thắng; chỉ giữ làm diagnostic, không dùng production |
| Vietnamese Wav2Vec2 base (`dragonSwing`) | Transformers AutoModelForCTC / Torch 2.6 CPU float32 | Cùng fixed 10 ID, GT `abd4b97` | 24,01% | 11,65% | 0,113 | 908 MiB | 10/10 | Nhanh, nhẹ nhưng lỗi tăng trên 9/10 ID; không promote |
| VietASR int8 Zipformer2 | sherpa-onnx 2.0.3 / ONNX Runtime 1.20.1 CPU, modified beam search 4 | Cùng fixed 10 ID, GT `abd4b97` | 14,09% | 10,46% | 0,060 | 783 MiB | 10/10 | Nhanh nhất; accuracy vẫn kém baseline; SDK native Windows không nạp, dùng ONNX qua sherpa |
| Small, screening cũ | faster-whisper / CT2 4.6 int8 | 10 ID khác, chấm lại GT mới | 9,35% | 4,35% | 0,349 | 379 MiB | 10/10 | Tập đã xem, không so trực tiếp với seed 20261124 |

Chẩn đoán thêm trên cùng 3 ID dài: checkpoint PhoWhisper-small gốc qua Transformers có 115/877 lỗi từ (WER normalized 13,11%; CER 6,05%), còn CT2 có 521/877 lỗi từ (59,41%; CER 53,74%) trên chính các ID đó. Theo từng ID, lỗi từ source/CT2 lần lượt là S006 59/258, S024 13/99, S011 43/164. Source dùng pipeline Transformers `chunk_length_s=30`, không VAD; CT2 dùng faster-whisper, VAD bật và decoder mặc định. Vì backend và segmentation khác nhau, đây là dấu hiệu cần điều tra cấu hình/đường decode hoặc chuyển đổi, chưa cô lập được nguyên nhân. Source RTF báo 102,24 (S006 riêng 178,15) và RSS khoảng 2,0 GiB; thời gian chạy bất thường, không dùng để đánh giá hiệu năng sản phẩm. Artifact: `runs/asr-v2/phowhisper-small-source-diagnostic-abd4b97-long3`.

PhoWhisper base dùng pipeline `chunk_length_s=30`; Transformers cảnh báo chunking này còn experimental cho seq2seq. Model base revision `7ebdb9e88f5cc5271fb88f4d642c82ff9388650e`, license BSD-3-Clause, SHA256 weights `910b9e8875497078efa83dc506ea7ee378e4e759a206ceecbf23e088aec9b9f8`. PhoWhisper-small revision `a86b604c346caf7148c37512eafe783a16420adb`, license BSD-3-Clause, SHA256 CT2 model.bin `25c9e77010ce22372d6c12831d2f33fb1a86bdceb9fa9cd41f4596fd37b71db1`.

PhoASR-whisper-small là checkpoint ~0,2B tham số ở [model card chính thức](https://huggingface.co/Qualcomm-AI-Research/PhoASR-whisper-small), revision `da2d9ae0ac0a6a6faba20add61c2e980ccd85037`, SHA256 `model.safetensors` `06fb9b6f5cfceba06c20edeea15fccb7e96c3912af0c5f90791efcff7cad8013`. Model card ghi BSD 3-Clause Clear và Qualcomm Responsible AI License, đồng thời nêu mục đích nghiên cứu/giáo dục; cần rà điều khoản trước khi triển khai thương mại.

Vietnamese Wav2Vec2 base theo [model card `dragonSwing`](https://huggingface.co/dragonSwing/wav2vec2-base-vietnamese) có 94,4M tham số, Apache-2.0, fine-tuned trên khoảng 100 giờ dữ liệu tiếng Việt và cần audio 16 kHz. Card báo WER 31,35% trên Common Voice; phép thử nội bộ cũng kém baseline. Revision `2d658ec1a90820fee04e9d2edc3cf31ededa4886`, SHA256 safetensors `b8e45e6f9c55f6e509f63e6d227fc1aa83f693eee9fdbbdbeb4760b62685551e`.

VietASR theo [model card chính thức](https://huggingface.co/dangvansam/viet-asr) là Zipformer2 transducer ~85,8M, int8, Apache-2.0, có offline và streaming mode. Benchmark model card công khai raw written-form WER, không đối chiếu trực tiếp với bảng normalized này. ONNX int8 revision `46adacf22d379e3d6b860d5d08e9fb02cbc122ea`; runner dùng sherpa-onnx 2.0.3 với Silero VAD vì SDK native DLL bị lỗi khởi tạo trên Windows. Không dùng TEN-VAD.

* RTF song song là wall time/679,08 giây audio; hai lượt đạt 0,292 và 0,268, trung bình 0,280. Serial wall RTF là 0,319. Peak RSS đồng thời được lấy mẫu mỗi 0,5 giây trong lượt lặp.

`RTF` và `RSS` là thông tin hiệu năng phụ. RSS được lấy mẫu sau từng file, không phải peak liên tục. Baseline, decoder, VAD, số luồng và PhoWhisper nhỏ dùng cùng 10 ID development; holdout có manifest riêng. Mọi điểm xếp hạng trong bảng dùng normalizer dự án.
