# Báo cáo benchmark ASR Zipformer

## Kết quả cuối

Báo cáo này trình bày hai tập đánh giá cuối: **Team 100** gồm 75 audio sạch và 25 audio nhiễu; **BTC public D01–D04** gồm bốn audio WAV tổng hợp theo kịch bản công khai. WER/CER và entity được chấm trên toàn hội thoại. Diarization được trình bày riêng để không trộn các cấu hình và mẫu số khác nhau.

### ASR, entity và tốc độ xử lý

| Tập | Audio | WER | CER | WER sạch | WER nhiễu | Entity hội thoại | Entity tiền | Điện thoại | Diarization turn | Giây ASR / phút audio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Team 100 (75 sạch, 25 nhiễu) | 100 | **10,8%** | **6,1%** | 10,6% | 9,9% | **85,6% (267/312)** | **85,0% (51/60)** | 100% (1/1) | **82,0% (341/416)** | 0,975 |
| BTC public D01–D04 | 4 | **9,0%** | **5,6%** | 8,9% | 9,0% | **89,7% (26/29)** | **100% (8/8)** | 100% (1/1) | **91,2% (31/34)** | 1,228 |

Tập BTC có một audio nhiễu (D02); ba audio còn lại sạch. Mẫu số entity chỉ gồm các trường có ground truth. Điểm điện thoại đạt 100% nhưng chỉ dựa trên một trường trong mỗi tập, nên chưa đại diện cho độ chính xác trên tập điện thoại lớn. Điểm diarization ở bảng này là con số tổng; cách tính và bảng chi tiết được trình bày riêng bên dưới.

### WER/CER theo audio BTC

| Audio | Điều kiện | WER | CER |
| --- | --- | ---: | ---: |
| D01 | Sạch | 10,2% | 5,2% |
| D02 | Nhiễu | 9,0% | 4,9% |
| D03 | Sạch | 6,4% | 4,0% |
| D04 | Sạch | 10,2% | 8,8% |

## Kết quả diarization

Độ chính xác vai được tính trên 70 audio Team có nhãn thời gian, gồm 416 lượt tham chiếu. Kết quả cuối của Team dùng cấu hình diarization hiện tại của giao diện.

| Chỉ số Team 100 | Kết quả cuối |
| --- | ---: |
| Vai đúng tại điểm giữa lượt | **341/416 (82,0%)** |
| Vai nhân viên đúng | 176/208 |
| Vai khách hàng đúng | 165/208 |
| Gán sai / chưa rõ vai / không có lượt phủ | 6 / 67 / 2 |
| F1 ranh giới đổi giọng (dung sai 0,5 giây) | **85,8%** |
| F1 ranh giới đổi vai (dung sai 0,5 giây) | **80,0%** |
| Thời lượng lời thoại tham chiếu gán đúng vai | **80,3%** |

Lượt kiểm tra ngày 28/11/2026 đối chiếu **vai do pipeline xuất** tại trung điểm lượt tham chiếu.
Trên Team 100, chạy lại tách giọng và gán vai trên đủ 100 WAV (75 sạch, 25 nhiễu), đối chiếu SHA-256
và dùng checkpoint nhận dạng của từng WAV. Các chỉ số trên 416 lượt có nhãn giữ nguyên.
So với checkpoint đối chứng, 7 bản transcript Team khác ở đầu ra sau hiệu chỉnh tên sản phẩm.
Transcript của cả 4 file BTC public giữ nguyên. Kết quả Team nằm trong
`runs/local-asr/diar-dominant-full-team100-20261128-113019`.

| Chỉ số BTC public | Trước sửa | Sau sửa |
| --- | ---: | ---: |
| Đúng vai tại trung điểm trên D01–D04 | 24/34 (70,6%) | **31/34 (91,2%)** |
| Riêng D03 | 0/9 | **7/9 (77,8%)** |
| Gán sai / chưa rõ vai / không có lượt phủ | 1 / 9 / 0 | **1 / 2 / 0** |
| F1 ranh giới đổi giọng (dung sai 0,5 giây) | 94,7% | **94,7%** |
| F1 ranh giới đổi vai (dung sai 0,5 giây) | 80,0% | **90,9%** |

Điểm 94,1% trước đây của BTC public thuộc checkpoint chấm khác. Bảng tổng hợp dùng điểm
91,2% của vai xuất từ pipeline hiện tại. WER/CER, entity và thời gian ASR trong bảng vẫn lấy từ lượt benchmark đã lưu.

## Entity theo trường

Entity được tổng hợp trên toàn hội thoại, không yêu cầu giá trị dự đoán nằm đúng lượt nói chứa ground truth. Bảng dưới ghi số trường đúng, sai, thiếu và dự đoán nhưng không có nhãn tham chiếu của Team 100.

| Trường | Đúng | Sai | Thiếu | Không có nhãn |
| --- | ---: | ---: | ---: | ---: |
| `blocker` | 26 | 2 | 1 | 8 |
| `budget_vnd` | 6 | 0 | 0 | 1 |
| `callback_date` | 0 | 0 | 0 | 7 |
| `callback_period` | 0 | 0 | 0 | 4 |
| `color` | 5 | 0 | 0 | 1 |
| `customer_name` | 0 | 0 | 0 | 1 |
| `delivery_date` | 0 | 0 | 0 | 3 |
| `delivery_days` | 5 | 0 | 1 | 0 |
| `delivery_fee_vnd` | 0 | 0 | 0 | 8 |
| `discount_vnd` | 0 | 0 | 0 | 3 |
| `exchange_fee_vnd` | 5 | 0 | 1 | 7 |
| `has_children` | 1 | 0 | 0 | 0 |
| `in_stock` | 18 | 0 | 2 | 10 |
| `min_free_ship_vnd` | 3 | 0 | 3 | 1 |
| `order_id` | 5 | 1 | 1 | 0 |
| `payment` | 23 | 0 | 0 | 4 |
| `payment_fee_vnd` | 0 | 0 | 0 | 2 |
| `phone` | 1 | 0 | 0 | 0 |
| `price_difference_vnd` | 0 | 0 | 0 | 4 |
| `price_vnd` | 37 | 3 | 2 | 4 |
| `product_name` | 0 | 0 | 0 | 43 |
| `promo_code` | 0 | 0 | 0 | 1 |
| `promo_expiry` | 29 | 1 | 0 | 1 |
| `promo_gift` | 0 | 0 | 0 | 4 |
| `qty` | 0 | 0 | 0 | 9 |
| `return_days` | 13 | 1 | 2 | 0 |
| `room_area_m2` | 6 | 1 | 0 | 0 |
| `size` | 0 | 0 | 0 | 7 |
| `size_new` | 1 | 0 | 3 | 1 |
| `size_old` | 1 | 0 | 1 | 0 |
| `sku` | 72 | 5 | 13 | 0 |
| `total_vnd` | 0 | 0 | 0 | 12 |
| `warranty_months` | 10 | 0 | 1 | 1 |
| **Tổng** | **267** | **14** | **31** | **147** |

Team 100 không có ground truth cho `product_name`; 43 dự đoán ở trường này vì vậy được ghi nhận là không có nhãn và không tính vào độ chính xác. SKU có 72 trường đúng trên 90 trường tham chiếu. Entity tiền gộp các trường kết thúc bằng `_vnd`; entity số điện thoại dùng trường `phone`.

## Phương pháp chấm

- **WER/CER:** chuẩn hóa transcript và reference đối xứng bằng NFC, chữ thường, bỏ dấu câu và gộp khoảng trắng. Biểu diễn số và số điện thoại được chuẩn hóa trước khi so khớp. Chấm transcript ASR trước bước chuẩn hóa nghiệp vụ, tìm SKU và trích xuất entity; không sửa từ theo reference.
- **WER/CER tổng:** tổng số phép thay thế, xóa và chèn chia tổng số từ hoặc ký tự tham chiếu. WER sạch/nhiễu được báo riêng theo nhóm audio.
- **Entity:** chấm exact-match sau ITN trên toàn hội thoại. Với trường có nhiều giá trị tham chiếu, khớp một giá trị là đủ. Trường không có ground truth (`unscored`) nằm ngoài mẫu số; dự đoán thêm không bị tính thành trường sai.
- **Money:** gộp mọi trường `*_vnd`. **Phone:** dùng riêng trường `phone`.
- **Tốc độ ASR:** tổng giây giải mã chia tổng thời lượng audio tính theo phút. Chỉ số này không bao gồm diarization, chuẩn hóa, trích xuất entity hoặc độ trễ toàn ứng dụng.
- **Diarization:** ánh xạ cụm người nói sang hai vai A/C theo phần thời gian chồng lấn, đánh giá vai tại điểm giữa lượt và đo F1 ranh giới với dung sai 0,5 giây. Chỉ audio có sidecar nhãn thời gian được đưa vào đánh giá ranh giới.

## Dữ liệu và tái lập

Team 100 gồm 75 audio sạch và 25 audio nhiễu ghép cặp. Bộ WAV Team gồm 220 audio sạch và 55 bản nhiễu; link tải, cấu trúc thư mục và checksum được ghi trong [`dataset/generated/README.md`](../dataset/generated/README.md). Sau giải nén, các WAV nằm trong `dataset/generated/asr/audio/clean/` và `dataset/generated/asr/audio/noisy/`.

BTC public D01–D04 là WAV tổng hợp theo kịch bản công khai và nằm trong `dataset/btc/asr/synthetic_audio/`. D01, D03, D04 sạch; D02 có nhiễu quán cà phê ở SNR mục tiêu 15 dB. File sidecar đi kèm WAV cung cấp nhãn người nói và thời điểm lượt nói.

Mô hình ASR là `hynt/Zipformer-30M-RNNT-6000h`, chạy bằng Sherpa-ONNX. Các artifact chi tiết của lần đánh giá cuối được lưu cục bộ trong `runs/local-asr`; chúng không được commit cùng mã nguồn. Các con số trong báo cáo là kết quả cuối trên đúng hai cohort nêu trên.
