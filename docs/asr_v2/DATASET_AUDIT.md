# Kiểm tra dữ liệu

Drive folder `audio_sale` có 100 file WAV (~449 MiB). Đã tải đủ 100 file vào `dataset/generated/audio_zerotts/cloned`; kích thước từng file khớp metadata Drive. Toàn bộ 100 ID có mặt trong `dataset/generated/asr/ground_truth.json`. WAV mono 48 kHz. Manifest từng lần chạy lưu hash của các audio đã dùng.

Mười ID đầu dùng cho screening và 10 ID seed 20261124 dùng cho phát triển/ablation; cả hai nhóm đã được xem trong quá trình thử nên không phải holdout. Chưa nghe xác minh từng file với ground truth; chưa xác nhận audio nhiễu và các trường nghi ngờ trong judge labels cần rà thủ công. Audio BTC ẩn chưa có trong checkout.

