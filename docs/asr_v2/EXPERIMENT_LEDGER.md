# Nhật ký thử nghiệm

| Mã chạy | Model | Backend | Tập | WER | CER | RTF | Trạng thái | Kết luận |
|---|---|---|---|---|---|---|---|---|
| main-small-screening-20261124 | small | CT2 4.9.1 | 10 file | — | — | — | Gián đoạn | Lỗi native khi nạp model. |
| main-small-screening-ct2-460-20261124 | small | CT2 4.6, ORT 1.32 | 10 file | — | — | — | Gián đoạn | Lỗi native khi nạp VAD. |
| main-small-screening-ct2-460-ort-120-20261124 | small | CT2 4.6, ORT 1.20 | 10 file | 21,54% | 16,43% | 0,349 | 10/10 | WER/CER sau chữ thường, NFC và bỏ dấu câu; chuẩn hóa mở rộng lần lượt 9,35% và 4,35%. RSS lấy mẫu sau file tối đa 397.737.984 byte; không phải peak. |
| main-abd4b97-small-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | development 10 ID, seed 20261124, GT mới | 11,61% | 5,27% | 0,319 | 10/10 | Baseline main tái chạy sau khi merge ground truth; RSS maximum-sample 561.709.056 byte. |
| main-small-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | 10 file mới | 11,61% | 5,27% | 0,317 | 10/10 | WER/CER theo ASR normalized dự án; RSS sau file tối đa 391.319.552 byte. |
| whisper-tiny-systran-int8-abd4b97-random10-seed20261124 | Whisper tiny | CT2 4.6 int8 | fixed 10 ID, GT abd4b97 | 37,23% | 19,77% | 0,110 | 10/10 | Revision d90ca5fe; MIT; model.bin SHA256 dcb76c65…; nhanh nhưng accuracy thấp. |
| small-domain-prompt-abd4b97-random10-seed20261124 | small + initial_prompt thuật ngữ bán hàng chung | CT2 4.6, ORT 1.20 | cùng fixed 10 ID, cùng GT/audio/model hash | 12,63% | 6,14% | 0,366 | 10/10 | Prompt không có transcript/tên/mã riêng; kém baseline (11,61%/5,27%). Lỗi từ theo ID: tăng 4, giảm 3, bằng 3. |
| base-random10-seed20261124 | base | CT2 4.6, ORT 1.20 | cùng 10 file mới | 23,91% | 11,25% | 0,148 | 10/10 | Normalized; nhanh hơn small nhưng sai nhiều hơn trên cùng ID. RSS lấy mẫu tối đa 211.406.848 byte. |
| small-no-previous-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | cùng 10 file mới | 11,17% | 4,63% | 0,249 | 10/10 | Normalized; tắt previous-text conditioning, các tùy chọn khác giữ theo main. WER giảm 0,44 điểm phần trăm, CER giảm 0,62 điểm so với baseline; cần kiểm định độc lập và lặp phép đo. |
| small-beam3-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | cùng 10 file mới | 11,79% | 5,12% | 0,248 | 10/10 | Beam size 3 mặc định; WER tăng 0,17 điểm, CER giảm 0,15 điểm so với baseline. Không có cải thiện nhất quán. |
| small-no-previous-beam1-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | cùng 10 file mới | 12,85% | 5,46% | 0,159 | 10/10 | Beam 1 và tắt previous-text conditioning. Nhanh hơn; WER/CER xấu hơn baseline. |
| small-no-vad-abd4b97-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | development 10 ID, GT abd4b97 | 11,61% | 5,27% | 0,316 | 10/10 | Tắt VAD; raw transcript giống baseline bật VAD; không cải thiện. |
| small-beam5-abd4b97-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | development 10 ID, GT abd4b97 | 11,61% | 5,27% | 0,322 | 10/10 | Beam 5; transcript giống baseline. RSS lấy mẫu 555.786.240 byte. |
| small-threads4-abd4b97-random10-seed20261124 | small | CT2 4.6, ORT 1.20 | development 10 ID, GT abd4b97 | 11,61% | 5,27% | 0,361 | 10/10 | CPU threads=4; transcript giống baseline, một lần đo chậm hơn. |
| phowhisper-base-abd4b97-random10-seed20261124 | PhoWhisper base | Transformers 4.57.6 / Torch 2.6 CPU | development 10 ID, GT abd4b97, chunk 30s | 17,01% | 11,94% | 0,655 | 10/10 | Revision 7ebdb9e; BSD-3-Clause. Seq2seq chunking experimental. |
| phowhisper-small-ct2-int8-abd4b97-random10-seed20261124 | PhoWhisper-small | CT2 4.6 int8 | development 10 ID, GT abd4b97 | 32,19% | 27,90% | 1,250 | 10/10 | Revision a86b604c; BSD-3-Clause; model.bin SHA256 25c9e770…; kém baseline. |
| phoasr-whisper-small-da2d9ae-abd4b97-random10-seed20261124 | PhoASR-whisper-small | Transformers 4.57.6 / Torch 2.6 CPU float32, cửa sổ 30s overlap 5s | fixed 10 ID, GT abd4b97 | 13,94% | 9,26% | 0,398 | 10/10 | Diagnostic tự chia cửa sổ; kém baseline. Revision da2d9ae; model SHA256 06fb9b6f…; RSS sample max 5.137.133.568 byte. Không xếp hạng production vì không phải pipeline được khuyến nghị. |
| phoasr-whisper-small-pipeline448-da2d9ae-abd4b97-random10-seed20261124 | PhoASR-whisper-small | Transformers 4.48.0 / Torch 2.6 CPU float32, pipeline model card, chunk 30s | cùng fixed 10 ID, GT/audio hash | 14,01% | 9,60% | 0,441 | 10/10 | Cấu hình model card; 384 lỗi từ/2.740, 853 lỗi ký tự/8.881; baseline 318/2.740, 468/8.881; RSS sampled max 3.291.705.344 byte (~3,07 GiB); RTF chậm hơn 38%. Không promote. |
| phoasr-pipeline448-smoke-S004-1-da2d9ae | PhoASR-whisper-small | Transformers 4.48.0 / CPU float32, pipeline model card | smoke S004-1 | 10,69% | 5,41% | 0,468 | 1/1 | Đầu ra full-length; lỗi thấp hơn baseline trên ID này nhưng chậm hơn; được tiếp tục full 10. |
| wav2vec2-dragonSwing-2d658ec-abd4b97-random10-seed20261124 | Vietnamese Wav2Vec2 base | Transformers AutoModelForCTC / Torch 2.6 CPU float32, greedy CTC | fixed 10 ID, GT/audio hash | 24,01% | 11,65% | 0,113 | 10/10 | Revision 2d658ec; Apache-2.0; 658 lỗi từ/2.740, 1.035 lỗi ký tự/8.881; baseline 318/2.740, 468/8.881. Model SHA256 b8e45e6f…; RSS max sampled 951.816.192 byte. Không promote. |
| vietasr-sherpa-46adacf-abd4b97-random10-seed20261124 | VietASR Zipformer2 int8 | sherpa-onnx 2.0.3 / ORT 1.20.1 CPU; Silero VAD; modified beam search 4 | fixed 10 ID, GT/audio hash | 14,09% | 10,46% | 0,060 | 10/10 | Revision 46adacf; Apache-2.0; 386 lỗi từ/2.740, 929 lỗi ký tự/8.881; baseline 318/2.740, 468/8.881. 4 ONNX/tokens SHA khớp models.json. RSS max sampled 820.342.784 byte. SDK Windows native lỗi 1114; dùng ONNX qua sherpa. Không promote. |
| small-holdout-main-abd4b97-customer-disjoint-seed20261125 | small | CT2 4.6, ORT 1.20 | holdout 10 ID/nhóm C, GT abd4b97 | 11,38% | 5,13% | 0,342 | 10/10 | Baseline holdout; 305 lỗi từ/2.679, 452 lỗi ký tự/8.818. |
| small-no-previous-holdout-abd4b97-customer-disjoint-seed20261125 | small | CT2 4.6, ORT 1.20 | cùng holdout 10 ID | 11,35% | 4,77% | 0,280 | 10/10 | 304 lỗi từ/2.679, 421 lỗi ký tự/8.818; chưa đủ để promote. |
| small-concurrency2-abd4b97 | small | CT2 4.6, ORT 1.20; 2 process × 2 threads | development 10 ID, GT abd4b97 | 11,61% | 5,27% | 0,292 wall | 10/10 | Transcript trùng serial baseline; wall 197,99s/679,08s audio, nhanh hơn 9,6%. RSS maximum-sample riêng từng worker 548.134.912/557.645.824 byte; chưa đo peak đồng thời. |
| small-concurrency2-repeat-abd4b97 | small | CT2 4.6, ORT 1.20; 2 process × 2 threads | fixed development 10 ID, lượt lặp | 11,61% | 5,27% | 0,268 wall | 10/10 | Transcript trùng baseline; 181,96 giây/679,08 giây audio; peak RSS đồng thời lấy mẫu 1.638.875.136 byte. |
| zipformer-r3-smoke-20261124 | Zipformer vi r3 | sherpa-onnx 2.0.3 / ONNX Runtime CPU | S004-1 | greedy, 2 threads, package int8 và fp32 | — | — | — | — | Thất bại smoke | Encoder ném lỗi reshape ({1,2059,16} sang {-1,8117,4,4}) trên int8 lẫn fp32; không chạy tập. Hash ONNX khớp `SHA256SUMS.txt`; tái thử theo đúng `OfflineRecognizer.from_transducer` trong README vẫn lỗi reshape trên S004-1. |




Ground truth sau main `abd4b97` có SHA256 `4eab847b1a375b864d2058321215d8da2c0e7a3a9b7aa40568ada2f93c205dbd`. Baseline model revision `536b0662742c02347bc0e980a01041f333bce120`, SHA256 `model.bin` `3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671`. Bảng xếp hạng chỉ dùng WER/CER sau `normalize_asr_text` đối xứng.

## Chẩn đoán PhoWhisper-small source vs CT2 trên audio dài

- Cùng ba ID cố định S006-1, S024-1, S011-1 và cùng ground truth/audio; chấm bằng normalizer dự án.
- Transformers source: 115/877 lỗi từ, 169/2793 lỗi ký tự (WER 13,11%, CER 6,05%); CT2: 521/877 lỗi từ, 1501/2793 lỗi ký tự (WER 59,41%, CER 53,74%).
- Source dùng Transformers 4.57.6/Torch 2.6, chunk 30s, không VAD; CT2 dùng faster-whisper 1.2.1, int8, VAD bật, decoder mặc định. Chưa thể kết luận conversion bug vì khác cách chia chunk/giải mã.
- Source RTF báo 102,24; S006 là 178,15. Quá chậm, không dùng làm candidate. Artifact: `runs/asr-v2/phowhisper-small-source-diagnostic-abd4b97-long3`.
- Source: Transformers 4.57.6/Torch 2.6, chunk 30s, kh?ng VAD; CT2: faster-whisper 1.2.1, int8, VAD b?t, default decoder. Do kh?c ???ng decode/segmentation, ch?a th? k?t lu?n conversion bug.
- Source RTF b?o 102,24; S006 178,15. Qu? ch?m v? b?t th??ng; kh?ng d?ng c?u h?nh n?y l?m candidate.
- Artifact: `runs/asr-v2/phowhisper-small-source-diagnostic-abd4b97-long3`.
