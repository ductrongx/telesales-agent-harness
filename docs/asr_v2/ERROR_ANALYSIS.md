# Phân tích lỗi

Điểm theo từng audio dưới đây lấy từ baseline small sau main `abd4b97`, đã chấm bằng normalizer dự án. Đây là thống kê lỗi scorer, chưa xác nhận nguyên nhân bằng nghe thủ công.

| ID | Lỗi từ / từ tham chiếu | WER normalized | Lỗi ký tự / ký tự tham chiếu | CER normalized |
|---|---:|---:|---:|---:|
| S006-1 | 81 / 490 | 16,5% | 139 / 1.571 | 8,8% |
| S028-1 | 41 / 283 | 14,5% | 47 / 885 | 5,3% |
| S011-1 | 38 / 282 | 13,5% | 63 / 898 | 7,0% |
| S014-1 | 39 / 429 | 9,1% | 45 / 1.454 | 3,1% |
| S004-1 | 31 / 318 | 9,7% | 44 / 1.054 | 4,2% |
| S024-1 | 30 / 105 | 28,6% | 45 / 324 | 13,9% |
| S062-1 | 15 / 151 | 9,9% | 24 / 495 | 4,8% |
| S020-1 | 14 / 206 | 6,8% | 20 / 647 | 3,1% |
| S082-1 | 26 / 372 | 7,0% | 37 / 1.217 | 3,0% |
| S081-1 | 3 / 104 | 2,9% | 4 / 336 | 1,2% |

S006-1 đóng góp nhiều lỗi từ nhất (81); S024-1 có WER cao nhất do câu tham chiếu ngắn (30/105). Nên nghe hai file này trước, sau đó S028-1 và S011-1. Chưa thể quy lỗi cho âm thanh, model hay ground truth nếu chưa đối chiếu audio.

Thử VAD tắt tạo transcript giống baseline trên cả 10 ID. Beam size 5 cũng cho transcript giống baseline. Do đó các hướng này không giải thích lỗi đang thấy.

## Holdout và PhoWhisper

Holdout 10 ID theo nhóm C không dùng trong development: previous-text tắt giảm 1 lỗi từ (305 xuống 304/2.679) và 31 lỗi ký tự (452 xuống 421/8.818). Theo ID, WER cải thiện ở 3 file, xấu đi ở 3 file, giữ nguyên ở 4 file; hiệu quả tổng nhỏ, chưa đủ để promote.

PhoWhisper-small CT2 int8 có 882 lỗi từ / 2.740 (WER 32,19%) và 2.478 lỗi ký tự / 8.881 (CER 27,90%) trên development. S024-1 đạt 99/105 lỗi từ; S011-1 164/282; S006-1 258/490. Đây là kết quả rõ ràng kém baseline trong cấu hình hiện tại, không chỉ do một audio khó.

Whisper tiny có WER cao nhất ở S024-1 (53/105), S011-1 (142/282), S014-1 (181/429) và S006-1 (182/490). Đây là cùng 10 audio như baseline; kết quả cho thấy tiny nhanh hơn nhưng lỗi tăng trên nhiều ID, không chỉ một file khó.

Prompt thuật ngữ bán hàng chung làm tổng lỗi từ normalized tăng 318 lên 346/2.740; lỗi ký tự tăng 468 lên 545/8.881. Theo ID, lỗi từ tăng ở S004-1, S028-1, S006-1, S014-1; giảm ở S011-1, S024-1, S082-1; không đổi ở S081-1, S062-1, S020-1. Kết quả không ủng hộ thêm prompt chung cho cấu hình hiện tại.

PhoASR pipeline 4.48 tăng lỗi từ normalized từ 318 lên 384/2.740 và lỗi ký tự từ 468 lên 853/8.881. WER tăng trên 6 ID, giảm trên 4; S082-1 tăng 71 lỗi từ (26→97), S014-1 tăng 21 (39→60). PhoASR cải thiện WER ở S028-1 (41→18), S006-1 (81→60), S062-1 (15→9), S024-1 (30→11), nhưng các tăng lớn hơn làm tổng thể kém. Transcript S082-1 có lặp nội dung/nhầm thực thể; nguyên nhân chưa xác minh bằng nghe.

Wav2Vec2 base có 658 lỗi từ/2.740 so với baseline 318; lỗi tăng ở 9/10 ID và chỉ giảm 1 lỗi ở S024-1 (30→29). S006-1 tăng từ 81 lên 200 lỗi, S014-1 từ 39 lên 104 và S020-1 từ 14 lên 55. Lỗi ký tự tăng từ 468 lên 1.035/8.881. Model card tự báo WER 31,35% trên Common Voice; kết quả nội bộ cùng chiều.

VietASR có 386 lỗi từ/2.740 và 929 lỗi ký tự/8.881 so với baseline 318 và 468. Lỗi từ giảm ở S081-1 (3→0) và S024-1 (30→19), bằng ở S082-1 (26), tăng ở 7 ID còn lại. Sai số ký tự vẫn tăng ở cả 10 ID. RTF nhanh nhưng điểm chuẩn hóa không đủ để chọn làm baseline.

## Chẩn đoán PhoWhisper-small source trên các audio dài

S006-1: source 59 lỗi từ so với CT2 258; S024-1: 13 so với 99; S011-1: 43 so với 164 (WER normalized gộp source 13,11%, CT2 59,41%). Điều này không chỉ do chọn audio khó, vì cả hai chạy trên cùng ID/GT. Tuy nhiên, source pipeline và CT2 dùng segmentation/VAD/decoder khác nhau; chưa thể gán nguyên nhân cho conversion. Audio dài cũng là nơi source pipeline mất thời gian bất thường, nên không thể lấy điểm source làm phương án thay thế. Giữ PhoWhisper-small CT2 ở trạng thái không promote; nếu tiếp tục model này, cần phép so parity dùng cùng cách chia audio.
