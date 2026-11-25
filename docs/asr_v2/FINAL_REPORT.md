# Báo cáo kết quả hiện tại

Cập nhật: 25/11/2026. Đây là kết quả kỹ thuật hiện tại; chưa phải xác nhận production. Nhánh đã fast-forward `main` đến `abd4b97`, gồm cập nhật ground truth. So sánh accuracy dùng duy nhất WER/CER normalized của dự án trên cùng reference và hypothesis.

## Kết luận

Giữ **Whisper small / faster-whisper / CTranslate2 CPU int8** làm baseline. Trên development 10 ID đạt WER 11,61%, CER 5,27%, RTF 0,319. Whisper base trên cùng ID nhanh hơn (RTF 0,148) nhưng WER/CER cao hơn (23,91% / 11,25%). Whisper tiny còn nhanh hơn (RTF 0,110) nhưng WER/CER tăng lên 37,23% / 19,77%; không phù hợp làm baseline. Hai model không cùng checkpoint: OpenAI liệt kê base 74M và small 244M tham số ([nguồn chính thức](https://github.com/openai/whisper)). Vì dùng chung ID/config/normalizer, khác biệt không do lấy audio khó hơn cho base; kết quả phản ánh độ phù hợp khác nhau của hai checkpoint trong tập này, không chứng minh kích thước là nguyên nhân duy nhất.

Tắt `condition_on_previous_text` tốt hơn trên development (11,17% / 4,63%). Trên holdout 10 nhóm khách chưa dùng, WER chỉ giảm 1 lỗi từ (11,38% xuống 11,35%); CER giảm 31 lỗi ký tự (5,13% xuống 4,77%). Chưa đủ để kết luận cải thiện tổng quát hoặc thay mặc định.

PhoWhisper-small chính thức đã chuyển sang CT2 int8 và chạy đủ development 10 ID, nhưng đạt WER 32,19%, CER 27,90%, RTF 1,250; không chọn cho cấu hình hiện tại. Trên một audio ngắn, checkpoint Transformers gốc cho gần kết quả CT2 (S081-1: WER 1,92% vs 2,88%), cho thấy chuyển đổi chạy được ở mẫu ngắn. Chưa xác minh nguyên nhân suy giảm trên audio dài. PhoWhisper base pipeline đạt 17,01% / 11,94%, nhưng dùng chunk 30 giây mà Transformers cảnh báo còn experimental cho seq2seq. Whisper tiny đạt 37,23%/19,77% nhưng RTF 0,110; nhanh nhất nhưng không chọn. Zipformer vi r3 không qua smoke do lỗi reshape encoder, kể cả khi dùng đúng API README.

PhoASR-whisper-small official pipeline (Transformers 4.48.0 theo model card) chạy đủ 10 ID nhưng đạt normalized WER 14,01%, CER 9,60%, RTF 0,441 và RSS sample tối đa 3,07 GiB; kém Whisper small baseline. Cấu hình diagnostic tự chia chunk cũng không cải thiện (13,94%/9,26%). Không promote. Model card có BSD 3-Clause Clear và Qualcomm Responsible AI License, intended use nghiên cứu/giáo dục.

P1 Vietnamese Wav2Vec2 base (`dragonSwing`) chạy đủ fixed 10 ID đạt normalized WER 24,01%, CER 11,65%, RTF 0,113, RSS sampled max 908 MiB. Nhanh nhưng sai nhiều hơn Whisper small trên 9/10 ID; không promote.

VietASR Zipformer2 int8 (Apache-2.0) qua sherpa-onnx đạt normalized WER 14,09%, CER 10,46%, RTF 0,060 và RSS sampled max 783 MiB. Model rất nhanh nhưng kém baseline về accuracy. SDK native không khởi tạo được trên Windows; đã dùng ONNX int8 qua sherpa-onnx với Silero VAD/beam 4. Chưa benchmark streaming.

Whisper small với prompt thuật ngữ bán hàng chung đạt normalized WER 12,63% / CER 6,14%, kém baseline 11,61% / 5,27%; RTF cũng tăng từ 0,319 lên 0,366. Không áp dụng prompt này.

## Dữ liệu và đánh giá

Đã tải toàn bộ 100 WAV từ Drive (~449 MiB) và xác minh kích thước mỗi file khớp metadata; cả 100 ID có ground truth. Development 10 ID fixed dùng cho decoder/model ablation và mọi lượt thử model kế tiếp: S004-1, S028-1, S081-1, S006-1, S062-1, S011-1, S024-1, S082-1, S014-1, S020-1. Holdout 10 ID được chọn theo 10 nhóm `C` không có trong các run trước holdout; manifest và seed nằm tại `runs/asr-v2/holdout-selection-seed20261125.json`. Các tập đã xem không dùng lại làm holdout.

Bảng đầy đủ, revision, backend, latency và run IDs nằm trong [so sánh model](MODEL_COMPARISON.md) và [nhật ký](EXPERIMENT_LEDGER.md). Artifact gốc giữ trong `runs/asr-v2/`.

## Giới hạn và việc còn lại

Chưa nghe thủ công đối chiếu audio-ground truth; ưu tiên S006-1 và S024-1. Chưa đo entity accuracy/diarization. Hai lần đo 2 worker ×2 threads cho wall RTF 0,292 và 0,268 so với serial 0,319; transcript giống baseline, peak RSS đồng thời khoảng 1,53 GiB trong lượt lặp. True streaming theo đề gốc vẫn đang chờ benchmark; không dùng file-first simulation để tuyên bố realtime. VietASR SDK Windows chưa khởi tạo được. BTC audio chính thức chưa có trong checkout; chưa chạy bộ đó. Chưa chạy unit tests trong lượt này.

## Chẩn đoán bổ sung PhoWhisper-small

Trên ba audio dài cố định, checkpoint gốc qua Transformers đạt WER normalized 13,11% so với 59,41% của CT2 trên cùng ID; nhưng pipeline source chạy rất chậm (RTF ghi nhận 102,24) và khác VAD/chunk/decoder. Đây là dấu hiệu cấu hình/backend cần điều tra, chưa phải bằng chứng conversion sai. PhoWhisper-small CT2 hiện vẫn không đạt baseline và không được promote. Artifact cùng chi tiết ở `MODEL_COMPARISON.md`.
