# Audit audio và chia lượt nói (23/11/2026)

## Cập nhật P1 (23/11/2026)

- **IMPLEMENTED:** runner có `--mode asr-only|full-pipeline`, lưu riêng raw/lexical/business ITN và raw segments/word timestamps; lỗi sau ASR không xóa transcript. Manifest ghi commit, hashes, model/decoder, ngày gọi từng file, split, coverage và latency. `configs/asr_eval_splits.json` giữ 30 file đã xem trong dev; validation/holdout chưa được chứng nhận hoàn toàn chưa xem trước đây.
- **IMPLEMENTED:** strict entity scorer đo TP/FP/FN, P/R/F1, exact slot, list nhiều giá trị, extra/missing/wrong, SKU false-positive; per-turn entity chỉ tính khi có alignment 1:1 được cung cấp. BTC scorer gốc giữ nguyên. `score_turns.py` được tích hợp trong full runner khi diarization hoàn tất.
- **TESTED:** budget có dấu câu và ngưỡng miễn phí ship hai thứ tự đã có regression tests. Catalog linking nhận brand + biến thể số duy nhất như `RunLite 2` (SKU-SN-RUN2), nhưng không đoán từ brand trần hoặc cụm số lượng `RunLite 2 đôi`. Các case nguy hiểm được tách thành bộ text synthetic để kiểm tra scorer; không coi đó là audio benchmark.
- **IMPLEMENTED:** TTS offline từ chối cùng voice cho khách/agent, sidecar mới ghi frames, voice ID, pause, sample rate và WAV SHA. Voice pack thay thế chưa có, nên generation cho cặp trùng voice bị chặn rõ ràng.
- **IMPLEMENTED:** API upload offline mặc định timeout 1200 giây, giới hạn 1 xử lý + 2 chờ; queue đầy trả 503 và file upload được đóng trong `finally`. Run 30 file mới có file đơn lẻ ~850 giây, nên mức 600 giây vẫn chưa đủ ở máy này. Đây không phải endpoint voice streaming.
- **BLOCKED:** run full paired30 mới có ASR 30/30 nhưng LLM extraction bị lỗi kết nối trên 28/30 và chạy fallback. Artifact cũ của run này ghi `status=completed` do logic trước khi sửa; xem `docs/AUDIO_BENCHMARK.md` để đọc đúng. Entity score 55,1% của run đó **không** so sánh trực tiếp với 82,7% cũ vì coverage LLM khác.
- **VERIFIED:** run ASR-only 30/30 với decoder mặc định cũ cũng ra 11,0%/5,2%; vậy `temperature=0` không giải thích chênh lệch với artifact cũ 9,8%/4,2%. 18/30 raw transcript khác nhau sau normalization; run lịch sử không có model artifact hash/version nên chưa quy nguyên nhân chính xác. S027-2 vẫn mất 3,6 giây đầu khi tắt VAD; chunk 10 giây làm WER/CER tăng từ 28,6%/17,0% lên 54,9%/47,1%. Hai câu hallucination cuối file S004-1/S057-3 dài 15 từ trong 0,08–0,12 giây. Lọc riêng hai đoạn không thể là lời nói thật trong artifact dev hạ WER/CER 11,0%/5,2% xuống 10,5%/4,7%, nhưng chưa bật mặc định vì chưa chạy validation.
- **NOT DONE:** benchmark validation cho ablation VAD/decoder, thời gian DER/JER trên nhãn speaker thật, và benchmark BTC đủ 12 WAV (checkout chỉ có 4 nhãn public, thiếu WAV). Không thay model mặc định khi chưa có chứng cứ.
- **SOURCE LIMITATION:** đã đọc `DIEU-CHINH-DE.md`, `GIAI-DAP-MENTOR.md`, hướng dẫn latency, BTC GT/scorer và tài liệu kiến trúc tóm tắt PDF. File PDF gốc có trong repo nhưng môi trường không có trình trích xuất PDF; cài `pypdf` trong sandbox cũng không tìm được gói. Vì vậy chưa xác minh trực tiếp từng trang PDF gốc; các yêu cầu M1/M2 trong tài liệu này dựa trên bản đính chính BTC và kiến trúc repo.

## Dữ liệu và kết quả đã đo

Chấm trên cùng 30 WAV TTS của hai lượt chạy `runs/asr-rand30-whisper-v2-20261122/`
và `runs/asr-rand30-pho-v2-20261122/`. Cả hai hoàn tất 30/30, CPU int8, cùng
ground truth, cùng rules v2. File nhãn lượt nói riêng:
`dataset/generated/asr/turn_ground_truth.json` gồm 100 hội thoại, 528 lượt, lấy
trực tiếp từ `ground_truth.json`. Mỗi lượt có `idx`, `speaker` A/C và `text`.
`start`/`end` của các WAV đã có là `null`: lúc tổng hợp audio trước đây không
ghi mốc từng lượt. Không suy mốc từ transcript hoặc dự đoán model.

| Chỉ số trên 30 WAV | Whisper-small | PhoWhisper-small |
|---|---:|---:|
| WER / CER | 9,8% / 4,2% | 55,9% / 49,1% |
| Entity Accuracy theo BTC | 81/98 = 82,7% | 66/98 = 67,3% |
| Lượt tham chiếu / dự đoán | 162 / 175 | 162 / 255 |
| Hội thoại đúng số lượt | 11/30 | 3/30 |
| Hội thoại bị gộp còn một lượt | 8/30 | 5/30 |
| Lexical boundary precision / recall / F1 | 73,1% / 80,3% / 76,5% | 46,2% / 78,8% / 58,3% |
| Speaker accuracy trên từ khớp | 84,2% | 82,6% |

Chỉ số chia lượt là **audit theo transcript**, không phải DER/JER. Scorer căn
chuỗi từ ASR với kịch bản, cho phép lệch tối đa 3 từ ở biên, rồi ghép speaker
ID ẩn danh với A/C theo phép ánh xạ tốt nhất trong từng hội thoại. Tỷ lệ từ
tham chiếu khớp là 90,7% với Whisper và 89,4% với PhoWhisper. Do đó WER và
chữ bịa của ASR có thể ảnh hưởng điểm chia lượt; đây không phải thước đo thời
gian hay khả năng xử lý nói chồng. Mốc thời gian thực chỉ chấm được khi có
sidecar tạo cùng audio hoặc gán nhãn thủ công.

## Vị trí lỗi

1. **Dữ liệu TTS che lấp khác biệt người nói.** Trong
   `dataset/genaration/tts/config.yml`, `customer_nam_female` và
   `agent_nam_female` cùng ID giọng `A1qIjbHfvxQW59Ob0CvG`. Cả 7/7 hội thoại
   khách nữ miền Nam trong mẫu Whisper bị gộp về một lượt. Cùng một giọng
   không chứa tín hiệu âm học để mô hình phân biệt hai vai. Một file nữ miền
   Bắc cũng bị gộp, nên vẫn còn lỗi model/alignment ngoài vấn đề dữ liệu.
2. **Mô hình diarization cũng bị tách dư.** S005-1 có 12 lượt chuẩn nhưng 20
   lượt dự đoán; S057-3 có 10 so với 17. `align_words()` đổi turn khi speaker
   thay đổi hoặc khoảng cách từ trên 1 giây; nhãn `unknown` giữa các từ cũng
   gây thêm turn. Cần chấm trên dữ liệu có hai giọng thật khác nhau trước khi
   chỉnh ngưỡng/gap hoặc đổi Sherpa sang Pyannote.
3. **ASR PhoWhisper có vòng lặp và thêm lời ở cuối audio.** Nó chép dài hơn lời
   thật ở S015-1, S015-2, S020-3, S062-3. Trên cùng 30 WAV, WER cao hơn
   Whisper ở 29/30. Ưu tiên giữ Whisper-small làm baseline; thử giới hạn đoạn,
   kiểm tra silence/VAD và ngưỡng no-speech trước khi cân nhắc thay model.
4. **Entity lỗi chủ yếu ở SKU, không phải giá `price_vnd`.** Whisper sai/thiếu
   SKU 9/26 slot (7 thiếu, 2 sai); `price_vnd` đúng 16/16. `budget_vnd`
   thiếu 3/5; `min_free_ship_vnd` thiếu 2/2. S002-2: ASR nói “EPI”, rule
   sửa thành “AirPure” nhưng extractor vẫn bỏ SKU. S017-1 và S062-3 có
   “RunLite” sau lexical rule nhưng cũng thiếu SKU. Đây là bằng chứng cần
   sửa catalog linking/extraction. S020-3 vẫn là “Wilburic” sau rule, thuộc
   lỗi nhận dạng tên sản phẩm/lexical. S057-3 là “Epipro”; S077-3 trả sai SKU.
   Một số nhãn SKU có thể cần ngữ cảnh cuộc gọi trước; cần xem từng case trước
   khi mở rộng rule. Scorer entity hiện chỉ chấm các slot có trong nhãn và
   chấp nhận một giá trị trùng trong list; chưa đo false positive.
5. **VAD hiện tại chỉ chạy khi ASR xử lý file hoàn chỉnh.**
   `LocalRecognizer.transcribe(... vad_filter=True)` lọc khoảng lặng cho
   faster-whisper. API `/audio/recordings` nhận upload offline; SSE ở chat
   phát sự kiện text, chưa có luồng microphone/TTS có thể bị ngắt. Vì vậy
   chưa có cơ chế ngắt lời trực tiếp để chấm hay bật bằng một cờ VAD.

## Thứ tự sửa đề xuất

1. Dùng **hai giọng khác nhau** cho khách và agent khi sinh bộ TTS mới;
   thêm ít nhất một giọng nữ miền Nam thứ hai, rồi lưu sidecar
   `<id>.turns.json` chứa mốc sample-frame. Code sinh TTS hiện đã ghi sidecar
   cho WAV mới; không tạo lại mốc cho file cũ. Thêm bộ ghi âm thật có nhãn
   speaker/time và trường hợp nói chồng để kiểm tra tổng quát hóa.
2. Chạy lại benchmark diarization với cùng WAV, một cấu hình Sherpa hiện tại,
   một cấu hình `num_speakers=2`, sau đó Pyannote nếu model có sẵn. So boundary
   F1 và speaker accuracy trên nhóm hai giọng khác nhau; với sidecar mới thì
   so thêm boundary F1 theo thời gian ±0,5 giây. Chỉ đổi mặc định khi có số liệu.
3. Sửa entity theo bằng chứng: map tên sản phẩm vào catalog/SKU với ràng buộc
   ngữ cảnh; tách lỗi “đã nghe đúng nhưng extractor bỏ” khỏi “ASR nghe sai
   tên”; mở rộng ITN/rule cho budget và ngưỡng miễn phí ship. Không lấy ground
   truth của bộ chấm làm từ điển sửa dự đoán.
4. Để ngắt lời trực tiếp, cần thêm đường audio streaming riêng. VAD theo dõi
   mic trong lúc phát TTS, xác nhận tiếng khách qua vài frame liên tiếp và
   chống vọng từ loa; khi xác nhận, dừng playback, xóa buffer audio/chunk chưa
   phát, hủy generation task và đánh dấu `generation_id` cũ để bỏ mọi token
   tới muộn. Sau đó mới nhận utterance mới vào ASR. Chấm detection latency,
   false interruption, lượng audio phát dư và tỷ lệ câu khách bị mất.

## Lệnh PowerShell

```powershell
# Tạo nhãn lượt nói cho toàn bộ 100 kịch bản hiện có.
.\.venv\Scripts\python.exe scripts/audio/score_turns.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --reference-out dataset/generated/asr/turn_ground_truth.json

# Chấm lượt nói của một lần chạy ASR; --turn-labels-dir đọc mốc thời gian nếu có.
.\.venv\Scripts\python.exe scripts/audio/score_turns.py `
  --ground-truth dataset/generated/asr/ground_truth.json `
  --turn-labels-dir dataset/generated/audio_zerotts/cloned `
  --reference-out runs/turn-reference.json `
  --hypotheses runs/asr-rand30-whisper-v2-20261122/hypotheses.json `
  --report-out runs/turn-score-whisper.json
```

Không cần API key để tạo nhãn/chấm file dự đoán có sẵn. Sinh audio mới cần
model ZeroTTS; lượt benchmark end-to-end có extraction hiện cần key của LLM
được cấu hình. Mọi chỉ số WER/CER và entity ở bảng là từ scorer hiện có; phần
chia lượt là scorer mới, độc lập.
