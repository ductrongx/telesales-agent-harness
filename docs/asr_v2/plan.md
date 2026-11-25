# Kế hoạch cải tiến ASR từ baseline main

## Mục tiêu và mốc so sánh

Lấy `LocalRecognizer` trên main làm baseline: faster-whisper small, CTranslate2 CPU int8, tiếng Việt, VAD và word timestamps bật, một worker, decoder theo mặc định của phiên bản đã ghi. Giữ bản transcript gốc; chấm thêm bằng `normalize_asr_text` của dự án, chạy cục bộ và không gọi LLM. Báo cáo normalized riêng vì có quy tắc phiên âm tên và mã.

### Quy tắc so sánh accuracy

Trong bảng so sánh model, chỉ xếp hạng bằng **WER normalized** và **CER normalized** sau khi áp dụng `normalize_asr_text` đối xứng cho reference và hypothesis. Không dùng WER/CER raw hay basic để xếp hạng model. Lưu cả các phép đo phụ trong run artifacts để phân tích. Chỉ so sánh trực tiếp khi evaluation ID, audio hash, ground truth hash và chính sách chuẩn hóa giống nhau. Thay đổi ground truth làm mất hiệu lực mọi chỉ số xếp hạng cũ; cần chấm lại hypothesis đã lưu hoặc chạy lại baseline trước khi kết luận.

Bộ phát triển ban đầu gồm 10 ID seed 20261124, được ghi cùng hash trong manifest của `runs/asr-v2/main-abd4b97-small-random10-seed20261124`. Từ yêu cầu mới, các lượt model tiếp theo tiếp tục dùng đúng 10 ID cố định: S004-1, S028-1, S081-1, S006-1, S062-1, S011-1, S024-1, S082-1, S014-1, S020-1; không lấy thêm ID mới. Kết quả baseline: WER normalized 11,61%, CER normalized 5,27%, RTF tổng 0,319, hoàn thành 10/10. Các thử nghiệm so trực tiếp phải dùng cùng ID, hash và cách chấm. Bộ này đã được xem xét nên không phải holdout.

Whisper `base` và `small` là hai checkpoint có kích thước khác nhau: tài liệu OpenAI liệt kê lần lượt 74 triệu và 244 triệu tham số ([bảng model chính thức](https://github.com/openai/whisper)). Vì phép đo ở đây giữ nguyên 10 audio, ground truth, decoder và chuẩn hóa, chênh lệch 23,91% so với 11,61% không phải do chọn tập audio khác. Đây là kết quả của hai checkpoint trên dữ liệu này; kích thước lớn hơn có thể giúp biểu diễn tốt hơn nhưng không tự đảm bảo thắng trên mọi ngôn ngữ/tập. Base nhanh hơn trong phép đo CPU này (RTF 0,148 so với 0,319).

Whisper base là một thử nghiệm so sánh model riêng: cùng 10 file đạt WER 23,91%, CER 11,25%, RTF 0,148. Nó có kích thước nhỏ hơn, chạy nhanh hơn và sai nhiều hơn trong mẫu này; kết quả không chứng minh lý do cụ thể của từng lỗi. Các cải tiến sau lấy small làm mốc, không thay baseline bằng base.

## Thứ tự thực hiện

- [x] Chạy baseline small trên 10 audio mới và ghi kết quả.
- [x] Đối chiếu Whisper base trên cùng 10 audio.
- [x] Lập bảng lỗi theo từng audio (S024-1 có WER cao nhất; S006-1 nhiều lỗi từ nhất). Còn nghe thủ công để xác minh audio-ground truth.
- [x] Thử decoder trên small: tắt previous-text conditioning và beam size 1, 3, 5 trên từng run. Tắt previous-text tốt nhất ở tập phát triển (11,17% / 4,63%); beam 1+no-prev kém hơn, beam 3 và 5 không cải thiện nhất quán.
- [x] Thử VAD bật/tắt trên cùng 10 ID; transcript và WER/CER normalized không đổi. Giữ VAD bật theo main; chưa có bằng chứng cần chỉnh segmentation/chunking.
- [x] Đã dò CPU threads=4 trên cùng 10 ID: transcript/accuracy không đổi, RTF 0,361 so với 0,319 mặc định. Chưa có cơ sở đổi cấu hình.
- [x] Đo 2 worker song song, mỗi worker 2 CPU threads trên cùng development 10 ID: transcript và accuracy giống baseline; wall RTF 0,292 so với serial 0,319 (nhanh hơn 9,6% trong một lần đo). RSS maximum-sample từng worker khoảng 523/532 MiB.
- [x] Lặp phép đo 2 worker: wall RTF hai lượt 0,292 và 0,268; transcript giống baseline cả hai lượt. Lượt lặp lấy mẫu peak RSS đồng thời 1.638.875.136 byte (~1,53 GiB). Cấu hình song song nhanh hơn nhưng dùng thêm RAM.
- [x] Sàng lọc Whisper tiny/base, PhoWhisper base/small CT2 int8, PhoASR-whisper-small và Zipformer vi r3 trên cùng 10 ID. Tiny, PhoWhisper và PhoASR kém baseline; Zipformer smoke lỗi encoder. Không thử PhoWhisper-medium vì PhoWhisper-small không cải thiện theo điều kiện trong đề gốc.
- [x] Thử `initial_prompt` với thuật ngữ bán hàng chung, không dùng transcript hay tên/mã từ ground truth. Kết quả normalized WER/CER xấu hơn baseline; không dùng prompt này.
- [ ] Thử true streaming sau khi sàng lọc offline; không dùng file-first simulation để tuyên bố realtime. VietASR native SDK hiện lỗi DLL 1114 trên Windows, chưa có kết quả streaming.
- [x] Chạy baseline và tắt previous-text trên holdout 10 ID thuộc 10 nhóm C chưa dùng. WER hơn 1 lỗi từ, CER hơn 31 lỗi ký tự; chưa đủ để promote.
- [ ] Chạy BTC khi có audio chính thức (chưa có trong checkout).
- [x] Sàng lọc P1 Vietnamese Wav2Vec2-base Apache 2.0 trên fixed 10 ID: normalized WER/CER 24,01%/11,65%, không promote.
- [x] Sàng lọc VietASR int8 Zipformer2 qua sherpa-onnx trên fixed 10 ID: nhanh (RTF 0,060) nhưng WER/CER normalized 14,09%/10,46%, không promote.
- [x] Chẩn đoán chênh lệch PhoWhisper-small CT2 trên ba ID dài bằng checkpoint Transformers gốc; source tốt hơn rõ nhưng backend/VAD/chunk khác nhau nên chưa đủ kết luận lỗi chuyển đổi. RTF source rất kém; xem `MODEL_COMPARISON.md`.
- [ ] Đánh giá khả năng chạy CPU và điều khoản sử dụng trước khi quyết định có thử ChunkFormer-CTC-Large-Vie (model card hiện ghi CC-BY-NC-4.0).
- [ ] Hoàn tất audit dữ liệu, tests, phân tích lỗi và báo cáo cuối; ghi rõ các giới hạn chưa xác minh.

Sau từng run, lưu checkpoint và artifacts, cập nhật `PROGRESS.md`, `EXPERIMENT_LEDGER.md`, so sánh và lý do lựa chọn. Không dùng LLM, expected transcript hay ground truth trong inference; không sửa official scorer. Chỉ promote thay đổi khi có bằng chứng paired và kiểm định phù hợp.
