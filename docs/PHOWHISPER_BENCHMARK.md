# PhoWhisper ASR: kết quả kiểm chứng cục bộ

Ngày chạy: 2026-11-22. Model `vinai/PhoWhisper-small` đã chuyển sang
CTranslate2 int8 và nạp bằng `faster-whisper` trên CPU. Baseline `small` và
profile `legacy` vẫn là mặc định.

## Trạng thái dữ liệu và kết quả

Trong stash đã khôi phục 81 file WAV vào `dataset/generated/asr/audio/`;
61 tên file trùng ID của `dataset/generated/asr/ground_truth.json`. Kiểm tra
trực tiếp file `S012-3.wav` cho thấy transcript audio và `full_text` của cùng ID
khác câu chữ và chi tiết hội thoại: bản nhãn 262 ký tự, transcript Whisper 531
ký tự. Đây là file khác bản Drive cùng ID (kích thước 1.635.148 so với
1.526.444 byte). Do đó **không dùng điểm trên bộ audio stash để chọn model mặc định**.

Ba lượt pilot sau dùng cùng file `S012-3.wav` (34,065 giây), cùng ground truth,
CPU int8 và scorer BTC hiện có. Đây là số liệu thực tế của lệnh eval đầy đủ;
chúng chỉ xác nhận tích hợp chạy hết pipeline.

| Cấu hình | WER | CER | Entity Accuracy | ASR giây | Tổng giây |
|---|---:|---:|---:|---:|---:|
| Whisper-small + rules cũ | 195,3% | 176,9% | 50,0% | 25,430 | 43,882 |
| PhoWhisper-small + rules cũ | 281,2% | 257,8% | 50,0% | 168,485 | 181,998 |
| PhoWhisper-small + rules v2 | 353,1% | 317,1% | 50,0% | 189,623 | 207,996 |

Mỗi cấu hình có 2 entity nhãn: `sku` đúng 1/1, `price_vnd` sai 1/1.
Bản phân tích per entity và latency theo file nằm
trong `report.json` của từng thư mục run.

Các lượt pilot trên được chạy với nhiệt độ giải mã mặc định. Raw PhoWhisper
khác nhau giữa hai lượt của cùng model/file, nên chênh lệch WER/CER giữa
`legacy` và `v2` **không thể quy riêng cho rule**. Runner hiện có tùy chọn
`--asr-temperature 0` để khóa giải mã khi chạy lại trên tập audio/nhãn đã khớp.

Lượt eval đầy đủ đầu tiên bị lỗi Windows nạp ONNX Runtime DLL 1.17 thay vì
package 1.31. Đã sửa thứ tự tìm DLL trong `audio/diarization.py`; lượt sau
chạy được diarization và extraction.

Đã chạy 3 cấu hình ASR thuần trên cùng file, không dùng LLM; Entity Accuracy
ở chế độ này là `null` theo thiết kế. Kết quả đầy đủ có trong
`runs/asr-pilot-full-comparison-final-20261122.md`. Khi có audio và nhãn đã đối chiếu, dùng lệnh
trong [PHOWHISPER_ASR.md](PHOWHISPER_ASR.md) để chạy đủ tập và xuất báo cáo.

## So sánh trên audio gốc từ Drive

Đã tải bốn file `S004-3`, `S012-3`, `S065-1`, `S081-1` từ thư mục Drive
`audio_sale` mà `docs/SETUP.md` dẫn tới, đặt tại
`dataset/generated/audio_zerotts/cloned/`. ID Drive và kích thước file nằm ở
`runs/asr-drive-source-index-20261122.json`. Cả ba cấu hình dùng cùng bốn WAV,
cùng `ground_truth.json`, `call_date` mặc định, CPU int8, 4 worker và
`--asr-temperature 0`; đã chạy diarization và trích xuất entity bằng model
`fast`. Bốn file đều hoàn tất không lỗi.

| Cấu hình | WER ↓ | CER ↓ | Entity Accuracy ↑ | Thời gian ASR cộng dồn |
|---|---:|---:|---:|---:|
| Whisper-small + rules cũ | 5,0% | 2,2% | 75,0% (9/12) | 175,73 giây |
| PhoWhisper-small + rules cũ | 53,2% | 52,2% | 75,0% (9/12) | 810,24 giây |
| PhoWhisper-small + rules v2 | 53,2% | 52,2% | 75,0% (9/12) | 787,60 giây |

Hai transcript raw của PhoWhisper giống hệt nhau trên từng file giữa hai lượt,
nên điểm rules cũ và v2 so trực tiếp được ở đây. Cả ba cấu hình đều thiếu
`sku` ở `S004-3` và `S065-1`; `S012-3` nhận được SKU nhưng giá 560.000 đồng
không vào `price_vnd` (Whisper phân loại thành `budget_vnd`, Pho bỏ sót).
`promo_expiry` ngày 22/10, `phone` 0957990659 và size M→L đều đúng ở ba lượt.

Lỗi WER/CER PhoWhisper chủ yếu do transcript thô sinh thêm văn bản lặp sau
nội dung thật: `S065-1` WER 156,2%, `S012-3` WER 120,3%. Đây là lỗi nhận diện/giải mã,
không thể khắc phục bằng rule từ vựng mà không có nguy cơ xóa lời nói thật.
Tên sản phẩm xen tiếng Anh/Việt vẫn bị nghe sai: Whisper `Winbrick`, Pho
`in break` cho Windbreak; Pho `airasia` cho AirPure. Do đó **chưa xác nhận đã
sửa lỗi code-switching**. Ngày được trích đúng trong mẫu có nhãn ngày này,
nhưng bốn file không chứng minh mọi cách đọc ngày đều đã ổn.

Kết quả này là một tập 4 file mới, **không so trực tiếp với số 10,9%/4,7%/85,4%
của báo cáo 30 file ngày 14/11**: artifact và danh sách 30 ID cũ không có
trong checkout. Cần đúng 30 ID và audio cùng phiên bản để so với mốc đó.
Trên 4 file đã chạy, PhoWhisper kém baseline rõ rệt; giữ Whisper-small làm mặc
định. Chi tiết từng entity và file:
`runs/asr-drive4-comparison-20261122.md` cùng `report.json` trong ba thư mục
`runs/asr-drive4-{whisper-legacy,pho-legacy,pho-v2}-20261122/`.

## Cải thiện Whisper-small: biến thể phát âm Windbreak

Mẫu `S065-1` cho thấy ASR ghi “Winbrick”, trong khi rule `Windbreak` trước đó
không bắt được cách viết này. Mở rộng regex phát âm để nhận “Winbrick” và
“Win brik”; vẫn giữ nguyên tên không khớp. Đây là rule chuẩn hóa transcript,
không đổi model hay transcript raw.

Chạy lại Whisper-small + v2 trên cùng bốn WAV và decode `temperature=0`:

| Trước sửa | Sau sửa | Thay đổi |
|---:|---:|---:|
| WER 5,0% | WER 5,0% | không đổi |
| CER 2,2% | CER 2,1% | giảm 0,1 điểm phần trăm |
| Entity 9/12 (75,0%) | Entity 10/12 (83,3%) | tăng 1 entity |

SKU `SKU-JK-WND` được trích đúng ở `S065-1`; hai slot còn sai thuộc `S004-3`
(SKU thiếu) và `S012-3` (560.000 đồng phân loại thành `budget_vnd`). Các file
trước/sau nằm ở `runs/asr-drive4-whisper-v2-20261122/` và
`runs/asr-drive4-whisper-v2-windbreak-20261122/`. 13 test correction đều pass.
Đây mới là kết quả trên bốn file đã dùng để chẩn đoán, cần xác minh trên audio
khác trước khi coi pattern này đã tổng quát.
