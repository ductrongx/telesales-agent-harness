# Đặc tả Voice Realtime, ASR Offline & Copilot Đa kênh

> Đặc tả kỹ thuật chi tiết cho phân hệ thoại thời gian thực (`src/ecommerce_callcenter_agent/voice/`), phân hệ xử lý băng ghi âm (`src/ecommerce_callcenter_agent/audio/`) và trợ lý Copilot hỗ trợ nhân viên trên cả **Zalo OA, Facebook Fanpage và Hotline**, bổ trợ cho [ARCHITECTURE.md](../ARCHITECTURE.md) và [EVALUATION_REPORT.md](../EVALUATION_REPORT.md).

---

## 1. Tách biệt Kiến trúc: Thoại Thời gian thực vs Xử lý Ghi âm Offline

Hệ thống chủ động tách thành **hai đường ống âm thanh độc lập** thay vì dùng chung một cấu hình duy nhất vì mục tiêu tối ưu của hai bài toán hoàn toàn khác nhau:

| Tiêu chí kỹ thuật | `voice/` — Hotline Voice Realtime (M2) | `audio/` — Xử lý File Ghi âm Offline (M1/M2) |
| :--- | :--- | :--- |
| **Đầu vào âm thanh** | Luồng âm thanh trực tiếp 2 chiều qua `SmallWebRTC` (48 kHz) | Tệp ghi âm `.wav`/`.mp3` đã thu sẵn nhiều người nói |
| **Ràng buộc thời gian** | Nghiêm ngặt: `TTFA p95 ≤ 2,5 s`, phản hồi tức thì khi khách ngắt lời | Xử lý theo lô tốc độ cao (~`3,07 s` xử lý / `1 phút` audio trên CPU) |
| **Nhận diện người nói** | Tách theo kênh truyền của khách và nhân viên | `sherpa-onnx-adaptive` mặc định, có tùy chọn `pyannote`, kết hợp với gióng hàng mức từ |
| **Mô hình STT chính** | **Whisper Large-v3 Turbo** qua faster-whisper, `int8_float16` mặc định trên CUDA hoặc INT8 trên CPU | **Zipformer 30M RNN-T** qua Sherpa-ONNX cho cả upload và benchmark ASR. API mặc định dùng LLM để trích entity, có chế độ luật cục bộ. |

---

## 2. Đường ống Hotline Voice Realtime & Xử lý Ngắt lời (`voice/`)

```mermaid
flowchart TB
    MIC["Trình duyệt WebRTC (48 kHz)<br/>echoCancellation: true · noiseSuppression: false"] --> RES["Hạ mẫu 48 kHz → 16 kHz PCM"]
    RES --> RN["RNNoise (Chỉ lọc cho nhánh VAD)"]
    RN --> VAD["Silero VAD + Smart Turn v3<br/>(Ngưỡng 0,95 · Chốt 500–1000 ms)"]
    RES -- "PCM gốc không biến dạng phổ" --> STT["Whisper Large-v3-Turbo (CUDA int8_float16)<br/>+ Phonetic Product Resolver + ITN"]
    VAD -- "Tín hiệu kết thúc lượt / Barge-in" --> STT
    STT --> BR["HarnessBridge<br/>(output_mode = speech · run_stream)"]
    BR --> FILL["FillerComposer<br/>(Câu đệm ngữ cảnh khi chờ tool)"]
    BR --> TN["Chuẩn hóa lời đọc (TN) + ZeroTTS<br/>(Giọng kimoanh: AI · quangminh: Nhân viên)"]
    FILL & TN --> OUT["BotVoiceTrack WebRTC<br/>(Cắt tức thì khi Barge-in, ghi nhận đúng phần đã nghe)"]
```

### Các kỹ thuật tối ưu độ trễ và độ chính xác cốt lõi
1. **Khử nhiễu tách nhánh (`VAD-only RNNoise`)**: Thực nghiệm cho thấy nếu đưa âm thanh đã qua lọc nhiễu mạnh trực tiếp vào Whisper, phổ âm phụ âm cuối tiếng Việt bị bẹt làm tăng lỗi từ. Do đó, `RNNoise` chỉ cấp cho nhánh `Silero VAD + Smart Turn v3` (giúp dập tắt hiện tượng nhiễu nền quán cà phê giữ mở lượt nói vô tận), còn nhánh STT nhận trực tiếp luồng PCM 16 kHz nguyên bản của đoạn tiếng nói đã cắt.
2. **Chốt lượt nói thông minh (`Smart Turn v3`)**: Đánh giá ngữ điệu kết thúc câu với ngưỡng tin cậy `0.95` — cho phép chốt lượt nhanh ở `500 ms` khi khách đã dứt ý rõ ràng và giới hạn chờ tối đa `1.000 ms` khi khách ngập ngừng giữa câu.
3. **`Whisper Large-v3-Turbo` trên CUDA + Đối chiếu âm vị sản phẩm (`voice/phonetics.py`)**:
   - Giải mã mỗi câu thoại chỉ mất **`450–530 ms`** trên GPU phổ thông (~`3,25 GB` VRAM ở `float16`).
   - Lớp `phonetics.py` đối chiếu khoảng cách âm vị với từ điển SKU/thương hiệu trong `configs/asr_product_patterns.json` và `configs/asr_name_phonetics.json` để sửa chuẩn các tên pha Anh – Việt (*AirPure X*, *RunLite 2 Pro*, *Combi Sugocal*), đồng thời **khóa bảo vệ tuyệt đối** các chuỗi chữ số, giá tiền và mã đơn hàng để không bao giờ sửa nhầm số liệu.
4. **Cầu nối Streaming & Câu đệm ngữ cảnh (`FillerComposer`)**: Ngay khi phát hiện lượt nói cần tra cứu công cụ mất hơn vài trăm mili-giây, hệ thống phát trước một câu đệm ngắn được cache sẵn âm thanh phù hợp đúng ý định (*"Dạ anh chị chờ em kiểm tra tồn kho một chút nhé"*) trong lúc `AgentRuntime` đang gọi MCP tool và tổng hợp câu trả lời chính bằng `ZeroTTS`.
5. **Xử lý khách ngắt lời (*Barge-in*) trung thực với lịch sử**:
   - Phân biệt tiếng chêm ngắn của người nghe (*"dạ"*, *"vâng"*, *"ừ"*) với lượt nói cắt ngang thực sự.
   - Khi khách ngắt lời thật, `BotVoiceTrack` xóa hàng đợi khung âm thanh ngay lập tức và tính toán từ số khung âm thanh đã phát ra để **chỉ lưu phần văn bản khách thực sự đã nghe** vào transcript (phần bị cắt được đánh dấu riêng trên giao diện vận hành), giúp lượt suy luận tiếp theo không hiểu nhầm rằng khách đã nghe hết câu trước.
6. **Đồng bộ tự động tắt micro khi kiểm thử một máy**: Qua `BroadcastChannel('sudo.voice.mic.v1')`, khi nhân viên bật micro ở trang `/workspace/calls/:id`, micro phía trang khách `/chat` trên cùng trình duyệt tự động tạm tắt để triệt tiêu vọng âm chéo và tự khôi phục khi cuộc gọi kết thúc.

---

## 3. Đường ống Xử lý Ghi âm Offline & Quy tắc Chuẩn hóa Đánh giá (`audio/`)

1. **Tách người nói và gióng hàng mức từ (`Speaker Diarization & Alignment`)**: Kết hợp phân đoạn giọng nói (`sherpa-onnx` / `pyannote`) với dấu thời gian từng từ của ASR để gán nhãn người nói; **không đoán mò vai Khách / Nhân viên chỉ dựa vào ai nói câu đầu tiên** mà phân tích tín hiệu vai hội thoại xuyên suốt các lượt.
2. **Bảo vệ PII trong văn nói**: Trước khi lưu transcript, các chuỗi số điện thoại đọc rời bằng chữ (*"không chín không…"* ) được chuẩn hóa qua ITN và đưa ngay vào `PIIVault`.
3. **Chuẩn hóa đối xứng cho phép đo `WER` / `CER` và `Entity Accuracy`**:
   - Phép đo `WER`/`CER` chuẩn hóa Unicode NFC, chữ thường, giữ nguyên dấu thanh tiếng Việt, bỏ dấu câu và **giữ nguyên dạng chữ đọc của con số** (khớp 100% quy tắc trong `evals/reference_eval.py`).
   - Các thực thể quan trọng (`price_vnd`, `phone`, `sku`, `order_id`, `quantity`) được chuyển đổi qua ITN tiếng Việt và chấm khớp chính xác tuyệt đối (`exact match`), đi kèm đoạn trích dẫn nguyên văn trong transcript.

---

## 4. Kiến trúc Copilot Đa kênh Thời gian thực (`voice/copilot.py`)

Khi cuộc gọi hoặc cuộc trò chuyện chat chuyển sang nhân viên (`handoff.transfer`), module `Copilot` khởi tạo một phiên `CommerceMCPClient` riêng biệt (không tranh chấp trạng thái với Agent) để hỗ trợ nhân viên đồng nhất trên cả **3 kênh: Hotline (`/workspace/calls/:id`), Zalo OA và Facebook Fanpage (`/workspace`)**.

Trên giao diện chat của nhân viên, Copilot xuất hiện trong tab **Bàn giao**. Cuộc gọi thoại hiển thị Copilot tại trang chi tiết cuộc gọi.

```mermaid
flowchart LR
    CTX["Handoff Brief + Call Brief<br/>+ Lịch sử lượt gần nhất"] --> OPEN["1. suggest_opening<br/>(Câu chào tiếp nối đúng ngữ cảnh)"]
    TURN["Tin nhắn gõ / Lời nói<br/>của Nhân viên hoặc Khách"] --> CHK["2. check (extract_claims)<br/>Đối chiếu trực tiếp pricing.get_quote"]
    CHK -- "Nhân viên gõ sai giá trên Chat/Ô thoại" --> HOLD["Giữ tin nhắn trước khi gửi<br/>⚠️ Kiểm tra giá vừa gõ (Vẫn gửi / Sửa)"]
    CHK -- "Nhân viên nói sai giá qua Micro" --> WARN_S["Thẻ cảnh báo tức thời<br/>⚠️ Kiểm tra giá vừa nói + Câu đính chính"]
    CHK -- "Khách nêu/hỏi mức giá lệch hệ thống" --> WARN_C["Thẻ cảnh báo liên kênh<br/>⚠️ Khách nêu giá lệch hệ thống"]
    TURN & CHK --> REP["3. suggest_reply<br/>(Gợi ý câu trả lời kèm nhãn SP & giá chuẩn)"]
```

### Ba cơ chế hỗ trợ trọng tâm của Copilot
1. **Gợi ý mở đầu tiếp nối (`suggest_opening`)**: Ngay khi nhân viên bấm nhận phiên bàn giao (hoặc ngay khi vào phòng chat/cuộc gọi đã chuyển máy), Copilot kết hợp `Handoff Brief`, `Call Brief` và các câu trao đổi cuối cùng để sinh 1–2 câu chào tiếp nối tự nhiên (nêu đúng tên mẫu hàng, mức giá đã báo và vấn đề khách đang cần xử lý) kèm nút điền nhanh vào ô nhập. Có nhánh tổng hợp tất định dự phòng khi LLM chậm hoặc chưa có `Handoff Brief`.
2. **Kiểm chứng số liệu hai chiều (`check`)**:
   - Trích xuất mọi mệnh đề giá tiền và phần trăm giảm giá từ cả lượt của nhân viên lẫn lượt của khách (bật `allow_questions=True` ở phía khách để bắt cả các câu hỏi nghi vấn như *"bên fanpage báo mẫu này 1 triệu đúng không?"*).
   - Đối chiếu thời gian thực với `pricing.get_quote` của các SKU đang có trong ngữ cảnh cuộc gọi/phiên chat.
   - **Trên kênh Chat (Zalo OA / Facebook) và ô nhập thoại**: Chặn giữ trước khi gửi (`pre-send hold`) nếu nhân viên gõ nhầm giá, hiển thị rõ **tên sản phẩm**, **con số vừa gõ** và **mức giá chuẩn trên hệ thống** (gồm cả giá sau ưu đãi và giá niêm yết gốc).
   - **Trên kênh Micro trực tiếp**: Đẩy thẻ cảnh báo nổi ngay trên bảng `COPILOT CUỘC GỌI` kèm câu đính chính chuẩn xác để nhân viên nói lại ngay với khách.
3. **Gợi ý trả lời đã kiểm chứng (`suggest_reply`)**: Sinh các thẻ câu trả lời ngắn gọn theo sát câu nói mới nhất của khách; mọi con số trong câu gợi ý của Copilot đều bắt buộc đi qua cùng bộ kiểm chứng giá trước khi hiển thị lên màn hình nhân viên.
