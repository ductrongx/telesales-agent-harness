# Mô tả Dataset

Tài liệu này mô tả nguồn dữ liệu, cách sinh hội thoại tiếng Việt và phạm vi phép đo của Memio. [Hướng dẫn sinh dữ liệu](../dataset/generation/README.md) trình bày từng bước.

Bản công khai giữ 50 kịch bản do nhóm sinh để thử nghiệm. Bộ 12 kịch bản đối chứng nội bộ, nhật ký chấm chi tiết và bộ ẩn của ban tổ chức (BTC) không đi kèm. Các thống kê dưới đây mô tả dữ liệu ở thời điểm dự thi.

## 1. Thành phần

| Thành phần | Vị trí | Nguồn |
|---|---|---|
| Catalog, khuyến mãi, tồn kho theo ngày, CRM seed | `dataset/btc/catalog/` | BTC phát, giữ nguyên |
| Catalog M2 (100 SKU cơ sở) | `dataset/generated/catalog/products.json` | 40 SKU BTC và 60 SKU tổng hợp của Team, chia đều cho ba ngành |
| Chính sách, FAQ, playbook (14 tài liệu, 99 chunk) | `dataset/btc/policy/` | BTC phát, giữ nguyên |
| Kịch bản test mẫu BTC (7) | `dataset/btc/test_set/public_sample/` | BTC phát |
| Seed sinh dữ liệu (khách, hành trình, phiên, đơn) | `dataset/generation/input_data/` | Team tự thiết kế |
| Hội thoại đã sinh | `dataset/generated/conversation/conversations.jsonl` | Team sinh bằng LLM |
| Ground truth ASR (transcript dạng nói + entity) | `dataset/generated/asr/ground_truth.json` | Team sinh bằng LLM, LLM thứ hai review |
| Audio ASR (220 sạch + 55 bản nhiễu ghép cặp) | `dataset/generated/asr/audio/{clean,noisy}/` — tải [gói WAV trên Google Drive](https://drive.google.com/file/d/1YP6P9KSG1NSgmJV4iULDqiz7SyOHh6Ez/view?usp=drive_link), giải nén theo hướng dẫn tại [`dataset/generated/README.md`](../dataset/generated/README.md) | WAV tổng hợp từ ground truth; bộ nhiễu được tạo bổ sung |
| Bộ test của team: public (50) / private (12) | `dataset/generated/test_set/` | Gán nhãn từ hội thoại đã sinh |

## 2. Cách sinh

```mermaid
flowchart LR
    SEED["Seed Excel<br/>khách · hành trình · coverage matrix"] --> GEN["LLM đóng 2 vai<br/>khách + nhân viên"]
    BTC["Catalog · KM · chính sách BTC"] --> GEN
    GEN --> JUDGE["LLM judge<br/>rubric từng phiên"]
    JUDGE --> CONV["conversations.jsonl"]
    CONV --> GT["Ground truth ASR<br/>dạng nói + entity"]
    GT --> TTS["ZeroTTS local<br/>giọng clone theo vùng miền"]
    TTS --> WAV["220 WAV sạch"]
    WAV --> NOISE["55 WAV nhiễu ghép cặp"]
    CONV --> LBL["Gán nhãn kịch bản<br/>must_not_ask · must_carry_over · success_if"]
    LBL --> TEST["test_set public / private"]
```

1. **Seed có chủ đích** (`dataset_seed.xlsx`, `coverage_matrix.jsonl`): mỗi khách được gán persona,
   loại kịch bản, kênh từng phiên và chuỗi sự kiện, để **ưu tiên khách đa phiên** đúng như đề yêu cầu.
2. **Sinh hội thoại:** một LLM đóng vai khách, một LLM đóng vai nhân viên, có ranh giới thông tin giữa
   hai vai (vai khách không biết giá nội bộ). Giá/KM/tồn kho bám catalog BTC theo ngày của phiên.
   Pipeline: `scripts/dataset/generate_dataset.py`.
3. **Kiểm định:** LLM judge chấm từng phiên theo rubric (`dataset/generation/ground_truth_rubric.py`).
   Phiên không đạt được sinh lại riêng.
4. **Ground truth ASR:** chuyển hội thoại hotline sang dạng nói tự nhiên (số đọc bằng chữ), kèm entity
   chuẩn (tiền, SĐT, SKU). LLM thứ hai review lại. Kết quả: 100/100 phiên đạt, điểm trung bình 5,0/5
   (`dataset/generated/asr/judge_summary.json`).
5. **Audio:** ZeroTTS chạy local trên CPU, giọng clone theo vùng miền cho từng vai.
   Pipeline: `scripts/dataset/generate_tts.py`, notebook Kaggle: `dataset/generation/tts/kaggle_tts.ipynb`.
6. **Bộ test:** gán nhãn hội thoại thành kịch bản theo định dạng BTC (`scripts/dataset/generate_label_test.py`),
   đáp án giá/tồn kho tính bằng `dataset/btc/eval/mock_tools.py`, không tính tay. Kiểm định bằng
   `scripts/dataset/validate_test_set.py`.

Toàn bộ dữ liệu hội thoại được sinh bằng LLM đóng vai + TTS (đề cho phép, mục C.1).
**Không dùng ghi âm khách hàng thật.**

## 3. Phân bố

Tổng hợp trực tiếp từ `dataset/generated/conversation/conversations.jsonl` và hai manifest WAV sạch, nhiễu trong `dataset/generated/asr/`.

### 3.1. Đối chiếu yêu cầu C.1

| Hạng mục | M1 | M2 | Team | Đạt |
|---|---|---|---|---|
| Số cuộc hội thoại (transcript) | ≥ 120 | ≥ 250 | **282 phiên** (1.536 lượt) | M2 |
| Audio sạch | ≥ 40 cuộc / ≥ 1 giờ | ≥ 100 / ≥ 3 giờ | **220 file / 195,3 phút** | M2 |
| Khách đa phiên (≥ 2 cuộc) | ≥ 30 | ≥ 60, có khách ≥ 3 phiên | **62 khách**, cả 62 có ≥ 3 phiên khi gộp theo mã khách | M2 |
| Khách có cả gọi + chat | ≥ 10 | ≥ 30 | **39 khách** | M2 |
| Ngành hàng · vùng miền | 1 · 2 | 3 · 3 | **3 ngành** (gia dụng, thời trang, mẹ & bé) · Nhãn **3 miền** (Bắc 36, Trung 43, Nam 43 hành trình) | M2 về phân bố nhãn |
| Audio có nhiễu | — | ≥ 20% | **55 bản nhiễu ghép cặp với 220 WAV sạch** (20% trên tổng 275 WAV; cohort Team 100 có 25 audio nhiễu) | M2 |
| Catalog SKU | ≥ 30 | ≥ 100 | **100 SKU cơ sở** trong catalog mở rộng | M2 về số lượng |

Catalog mở rộng giữ nguyên 40 SKU cơ sở của BTC và bổ sung 60 SKU do script sinh, gồm 20 gia dụng,
20 thời trang và 20 mẹ & bé. Kiểm tra JSON xác nhận đủ 100 mã SKU duy nhất và các mục mới có đủ
trường sản phẩm, giá nguyên dương và tồn kho nguyên không âm. Số lượng này tính theo mã sản phẩm
cơ sở, không cộng các biến thể có sẵn trong catalog BTC.

### 3.2. Theo kênh và số phiên

| Kênh | Số phiên |
|---|---|
| Hotline | 220 |
| Zalo OA | 35 |
| Fanpage | 27 |

| Số phiên / hành trình | Số hành trình |
|---|---|
| 1 | 32 |
| 2 | 20 |
| 3 | 70 |

### 3.3. Persona

| Persona | Mức đề | Khách | Hành trình | Phiên |
|---|---|---|---|---|
| Khách do dự cần hỏi người nhà | M1 | 14 | 15 | 41 |
| Khách so giá | M1 | 15 | 23 | 47 |
| Khách đã mua gọi lại đổi size / khiếu nại | M1 | 7 | 21 | 45 |
| Khách hỏi nhiều không mua | M2 | 10 | 14 | 33 |
| Khách gọi lần 3 hết kiên nhẫn | M2 | 10 | 13 | 37 |
| Khách đa kênh có thông tin mâu thuẫn | thêm | 8 | 8 | 22 |
| Khách hỏi ngoài tài liệu | thêm | 8 | 8 | 15 |
| Khách mua nhiều món | thêm | 5 | 6 | 9 |
| Khách đa kênh Fanpage → hotline | thêm | 3 | 4 | 9 |
| Hai người dùng chung SĐT | thêm | 3 | 5 | 14 |
| Khách ngoài phạm vi, cần chuyển máy | thêm | 3 | 3 | 5 |
| Khách quay lại sau 8 tháng (TTL) | thêm | 1 | 2 | 5 |

38 loại kịch bản, trong đó các ca khó theo đề: khách đổi ý, thông tin mâu thuẫn phiên trước, đòi KM
đã hết hạn, hỏi thông tin không có trong tài liệu, cộng thêm SĐT dùng chung, yêu cầu xóa dữ liệu,
thông tin nội bộ không được lộ, ranh giới tư vấn y tế.

### 3.4. Bộ test

| Bộ | Số kịch bản | Dùng để |
|---|---|---|
| BTC public sample | 7 | Kiểm tra script chạy đúng định dạng BTC |
| Team public | 50 (140 cuộc gọi) | Bộ test chính của đội để so full với baseline không bộ nhớ |
| Team private | 12 (35 cuộc gọi) | Holdout của đội |
| Kịch bản mở rộng (`dataset/btc/scenarios_extended/`) | 7 | Tổng hợp để thử hành vi bộ mẫu không có (đổi ý 3 lần, đổi trả); báo cáo riêng |

Số kịch bản khó trong bộ public: **12 kịch bản** (đối chiếu kết quả chi tiết tại [EVALUATION_REPORT.md](EVALUATION_REPORT.md)).

## 4. Xử lý thông tin cá nhân

| Nội dung | Cách xử lý |
|---|---|
| Danh tính khách | Lấy từ CRM seed của BTC (dữ liệu giả lập), không có người thật |
| Giọng nói | TTS từ giọng clone; không dùng ghi âm khách thật |
| Khi chạy hệ thống | SĐT, CCCD, địa chỉ được token hóa trước khi gửi ra model ngoài; log và trace đã che (`guardrails/pii.py`) |
| Bộ nhớ dài hạn | Không lưu CCCD, số tài khoản, nội dung y tế |
| Kiểm tra rò rỉ | `tests/test_evidence_sanitation.py` kiểm không có định danh CRM nằm ngoài dataset; `scripts/dev/check_test_leak.py` kiểm câu thoại test không lọt vào mã nguồn |
| Xóa theo yêu cầu | `memory.erase` xóa toàn bộ bộ nhớ một khách |

## 5. Hạn chế

- **Dữ liệu tổng hợp:** hội thoại do LLM sinh nên mượt và đúng ngữ pháp hơn thực tế; ít câu cụt,
  nói chen, ngập ngừng hơn cuộc gọi thật.
- **Audio tổng hợp:** WAV sạch và các bản nhiễu đều được tạo nhân tạo; nhiễu tổng hợp không bao quát hết điều kiện mạng và môi trường thực tế.
- **Tập audio:** có 220 WAV sạch, tổng thời lượng 195,3 phút và 55 WAV nhiễu ghép cặp. Các bản nhiễu là biến thể của audio sạch, không phải hội thoại độc lập.
- **Phạm vi catalog:** catalog mở rộng đạt 100 SKU cơ sở. Luồng runtime và scorer BTC hiện đọc catalog BTC gốc, nên 60 SKU mới chưa được dùng trong các lượt chạy đã báo cáo.
- **Giọng vùng miền** thể hiện qua giọng TTS, không chèn từ địa phương vào lời thoại.
- **Cùng họ model sinh và chạy:** hội thoại sinh bằng LLM có thể dễ hơn với agent dùng LLM tương tự;
  bộ private giữ riêng để giảm thiên lệch này.

## 6. Tái tạo dữ liệu

Sinh lại catalog mở rộng bằng `python scripts/dataset/generate_catalog.py`.
Script đọc 40 SKU gốc và bổ sung 60 SKU từ dữ liệu giả lập khai báo trong mã.
Giá và tồn kho của các SKU mới là dữ liệu mô phỏng được tạo cục bộ.

```powershell
# Hội thoại (cần API key trong .env)
uv run python scripts/dataset/generate_dataset.py
# Ground truth ASR
uv run python scripts/dataset/generate_ground_truth.py
# Audio (cần model ZeroTTS trong models/zerotts/)
uv run python scripts/dataset/generate_tts.py
# Thống kê phân bố
uv run python dataset/generation/dataset_stats.py
# Kiểm định bộ test
uv run python scripts/dataset/validate_test_set.py --input-dir dataset/generated/test_set
```

Validator đã kiểm tra thành công 50 kịch bản Public và 12 kịch bản Private. Pipeline sinh nhãn dùng `test_set/_reviews/<split>/` để lưu kết quả review và chạy tiếp. [Tham số sinh dữ liệu và cách chạy tiếp](archive/legacy-specs/dataset_generation.md)
