# Các vấn đề cần xử lý trước khi nộp BTC

**Trạng thái.** Mục 5, 6, 8, 9 và 12 đã xử lý. Mục 6, 8 và 9 có trong commit `511de8d`. Các mục còn lại đang mở hoặc cần thêm bằng chứng.

Căn cứ kiểm tra gồm [đề gốc](SUDO%20CODE%202026%20-%20%C4%90%E1%BB%81%20B%C3%A0i%20D%E1%BB%B1%20%C3%81n%20Cu%E1%BB%91i%20K%C3%AC.pdf), [Điều chỉnh đề](../dataset/btc/DIEU-CHINH-DE.md), [giải đáp gói v2](../dataset/btc/BTC-tra-loi-thac-mac-11-2026.docx) và [quy trình chấm chéo](../dataset/btc/README.md#quy-trình-chấm-chéo). Số mục cũ được giữ để tiện đối chiếu.

| Phần | Các mục đang mở |
| --- | --- |
| Hồ sơ nộp và quyền tải | 1, 7 |
| ASR | 2, 3 |
| RAG | 4 |
| C.5 và Judge | 10 |
| Dataset | 11 |
| Website và bằng chứng M2 | 13, 14 |

## Hồ sơ nộp và quyền tải

### Mục 1. BTC cần quyền tải repo

**Đang mở.** Repo GitHub ở chế độ private. Thử tải qua HTTPS với credential helper bị vô hiệu hóa thì GitHub yêu cầu xác thực. Clone bằng tài khoản có quyền và cài `uv sync --locked` trên Windows thành công.

**Cách kiểm tra sau khi xử lý.** Dùng tài khoản được cấp cho người chấm để clone đúng commit nộp. Nếu nộp ZIP qua cổng BTC, giải nén vào thư mục mới và chạy lại quy trình từ gói đó. [Repo GitHub](https://github.com/ductrongx/ecommerce-callcenter-agent)

### Mục 7. README và hồ sơ demo chưa đồng bộ

**Đang mở.** README còn 16 đường dẫn tệp hỏng ở lần rà, gồm `docs/run-eval.md`. Lệnh Streamlit trỏ tới `apps/streamlit_app.py` đã xóa. Link video demo và slide còn trống.

**Cách kiểm tra sau khi xử lý.** Các link mở được, lệnh demo trỏ tới web hiện tại, và BTC xem được video **5–8 phút** có kịch bản hai cuộc gọi ở C.6 cùng slide **tối đa 15 trang**. Nếu đã nộp video và slide riêng, kiểm tra quyền xem trên cổng nộp. [README](../README.md) · [Hướng dẫn web](../fontend/README.md)

## ASR

### Mục 2. Hypotheses và nhãn thời gian chưa đúng định dạng bộ chấm

**Đang mở.** Chạy đủ 4 mẫu D01–D04 với WAV và ground truth đặt ngoài repo. Bộ chấm đọc được transcript nhưng kết quả entity và diarization lệch với báo cáo nội bộ. [Runner ASR](../scripts/run_asr_eval.py) · [Bộ chấm gốc](../dataset/btc/eval/reference_eval.py)

| Bộ chấm đọc | Runner đang xuất | Ảnh hưởng đã đo |
| --- | --- | --- |
| `ground_truth.json`, `hypotheses.json` ngay trong thư mục `--asr` | Có cả hai | WER 9,0% và CER 5,6% ở cả hai bộ chấm trên 4 mẫu |
| `turns[].idx` để ghép lượt | `turn_id` | Entity theo lượt ra 0% |
| `turns[].speaker` và `audio/<id>.segments.json` | `role`, `speaker_id` và nhãn thời gian ở thư mục WAV đầu vào | Diarization ra `null`. Chỉ chép nhãn sang vẫn ra 0% |
| Entity dạng giá trị đơn cho phép so exact-match | Một số trường như `price_vnd` xuất danh sách | Entity Accuracy **93,1%** nội bộ và **89,7%** trên bộ chấm BTC, tính trên cùng 4 mẫu |

**Cách kiểm tra sau khi sửa.** Dùng đầu ra trực tiếp từ runner với `--asr`. Bộ chấm tính đúng entity và diarization khi đầu vào có nhãn. Kiểm thử riêng D01 đã cho diarization 100% sau khi bổ sung `idx`, quy đổi `speaker` sang `A`/`C` và đặt nhãn thời gian đúng thư mục trên bản sao kết quả.

### Mục 3. Lệnh ASR mẫu trỏ sai thư mục và model

**Đang mở.** README trỏ `dataset/btc/asr/audio` trong khi WAV mẫu ở `dataset/btc/asr/synthetic_audio`. Cài theo lệnh cũ rồi chạy ví dụ có thể thoát mã 1. SETUP còn hướng dẫn Whisper và cờ `--asr-model`, trong khi runner chấm dùng Zipformer và không có cờ này. Lệnh cho WAV của đội cũng trỏ thư mục cũ `dataset/generated/audio_zerotts/cloned`. [README](../README.md) · [SETUP](SETUP.md) · [Gói WAV hiện tại](../dataset/generated/README.md)

**Cách kiểm tra sau khi sửa.** Cài bằng `python scripts/voice/setup_models.py --stt-only` và `python scripts/download_diarization_models.py`, rồi chạy mẫu trên bản clone mới. Chỉ rõ thư mục WAV của đội tại `dataset/generated/asr/audio/clean` hoặc `noisy` và hướng dẫn dùng `--ground-truth` cùng `--audio-dir` cho bộ BTC.

## RAG

### Mục 4. Lệnh README thiếu chế độ xuất bằng chứng để chấm

**Đang mở.** Chạy đủ 60 câu BTC theo README cho Recall@3/@5 **84,7% / 89,8%**. Thêm `--audit-evidence` cho runner thì bộ chấm gốc cho **93,2% / 100%**, khớp báo cáo. Chế độ này xuất cả ID truy hồi ở câu bị từ chối. [Runner RAG](../scripts/run_rag_eval.py) · [Báo cáo](EVALUATION_REPORT.md)

**Bố trí khi chấm.** Khi dùng `--rag`, bộ chấm tìm `../rag/qa_labeled.json` tính từ vị trí script. Giữ `dataset/btc/eval/` và `dataset/btc/rag/` cùng thư mục cha. `rag_results.json` có thể đặt ở bất kỳ đâu và truyền qua `--rag`. [Bộ chấm gốc](../dataset/btc/eval/reference_eval.py)

**Cách kiểm tra sau khi sửa.** Thực hiện nguyên văn lệnh README trên bộ nhãn BTC và tái lập được Recall@3/@5 đã nộp.

## C.5 và Judge

### Mục 10. Hồ sơ M1 thiếu bảng trước và sau cải tiến có thể tái lập

**Đang mở.** Code có thu feedback, đề xuất và quy trình người duyệt. Báo cáo chính có bảng full/baseline để đo tác động của bộ nhớ. Phần C.5 còn cần bảng vòng 0 và vòng 1 trên cùng bộ test đóng băng. Thí nghiệm lưu trong repo trên 65 ca ghi TSR **15,4% → 9,2%** sau khi áp dụng ứng viên cũ.

Commit GitHub mới có thêm C.5 và Semantic Judge. Báo cáo mới ghi lần đo V2 đang chờ duyệt. Tài liệu C.5 ở gốc repo dẫn tới một số đường dẫn code và báo cáo không có trong bản clone. [Báo cáo chính](EVALUATION_REPORT.md) · [Thí nghiệm 65 ca](archive/benchmarks/evidence/issue-23/expanded-20261116-report.md) · [Báo cáo C.5/Judge trên GitHub](https://github.com/ductrongx/ecommerce-callcenter-agent/blob/333d38f39c5d241b99a28c1d203ec88598c412d4/docs/llm-judge/FINAL_REPORT.md#L553)

**Cách kiểm tra sau khi xử lý.** Báo cáo nộp ghi nguồn feedback, ứng viên được người duyệt, phiên bản thay đổi, bảng trước/sau chạy trên cùng bộ test và kết quả cải thiện hoặc hồi quy. Kèm lệnh cùng tệp bằng chứng có thể truy cập trên commit nộp.

## Dataset

### Mục 11. Số liệu và bước kiểm định chưa đồng bộ với file nộp

**Đang mở.** Đếm trực tiếp được **282 phiên transcript, 62 khách đa phiên, 39 khách gọi lẫn chat**, đạt số lượng M1. Văn bản cũ ghi 260 phiên. Bộ Public có **50 kịch bản đa phiên / 140 cuộc / 12 ca khó**. Bộ Private có **12 kịch bản / 35 cuộc**. Một số chỗ trong tài liệu vẫn ghi Public **51 / 68**.

Lệnh `validate_test_set.py` trả mã 1 do thư mục `_reviews` trong hai split. Script chống lọt dữ liệu test báo cả mã SKU và khuyến mãi có trong catalog BTC công khai. Cần phân biệt mã catalog dùng chung và nội dung riêng của bộ test khi đọc kết quả này. [Dataset](DATASET.md) · [Validator](../scripts/dataset/validate_test_set.py) · [Kiểm tra rò tập test](../scripts/dev/check_test_leak.py)

**Cách kiểm tra sau khi sửa.** Số liệu trong README, tài liệu dataset và báo cáo cùng khớp file nộp. Lệnh kiểm định đội ghi trong tài liệu chạy thành công. Trang tải ZIP hiện mở được khi không đăng nhập. Toàn bộ ZIP và checksum chưa được kiểm tra. [Gói WAV](../dataset/generated/README.md)

## Website và bằng chứng M2

### Mục 13. Hai ca hiển thị diarization chưa qua

**Đang mở.** Chat, workspace và trang bản ghi trả HTTP 200 khi thử FastAPI. Test UI trên GitHub qua **455/457**. Hai ca đỏ kiểm tra cách hiển thị số người nói và trạng thái chưa xác định vai. Cần chạy lại bản ghi thật trên UI và trình diễn trọn hai cuộc gọi theo C.6 trước khi quay video nộp. [Test UI](../fontend/tests/ui.test.cjs) · [Hướng dẫn web](../fontend/README.md)

### Mục 14. Thiếu số đo cho một số hạng mục M2

**Chưa đủ bằng chứng.** Repo có WebRTC, copilot, RAG, catalog mở rộng 100 SKU, simulator và Judge. Báo cáo nộp còn thiếu **Tool-Call Accuracy**, đối chiếu người chấm trên **ít nhất 20 mẫu** kèm Cohen’s kappa, phép đo simulator **3 seed** và **3 vòng C.5** trên cùng bộ test. M2 là phần nâng cao. [Phạm vi đo M2](EVALUATION_REPORT.md#phạm-vi-các-phép-đo-m2) · [Điều chỉnh đề](../dataset/btc/DIEU-CHINH-DE.md)

## Đã xử lý

### Mục 5. Endpoint và tracing trong cấu hình chấm

**Đã sửa.** Các deployment DeepSeek dùng `DEEPSEEK_BASE_URL` khi biến này có giá trị. Runner chấm mặc định tắt LangSmith kể cả khi biến tracing cũ đang bật. Có thể bật bằng `--langsmith` khi đã cấu hình `LANGSMITH_API_KEY`. [Runner](../run_eval.py) · [Cấu hình mẫu](../.env.example)

**Đã kiểm chứng.** Test HTTP gửi yêu cầu DeepSeek đến endpoint cục bộ đã đặt trong biến môi trường. Chạy thật `SAMPLE-01` với hai biến tracing bật và thiếu key LangSmith vẫn xuất được cả hai file chấm, mỗi file 9 lượt.

### Mục 6. TTFT trong trace dùng sai mốc

**Đã sửa và push.** Trace ghi thời gian đến token đầu tiên. Lượt không streaming dùng `total_ms`. Mốc câu đầu tiên vẫn được lưu trong log nội bộ khi giữ dữ liệu chẩn đoán. [Runner](../src/ecommerce_callcenter_agent/evaluation/runner.py) · [Quy tắc đo BTC](../dataset/btc/eval/huong-dan-do-latency.md)

**Đã kiểm chứng.** Test có token đầu ở 1.200 ms, câu đầu ở 2.800 ms và total ở 5.000 ms cho TTFT 1.200 ms. Lượt không streaming cho TTFT bằng total. Chạy thật `SAMPLE-01` xác nhận cả 7 lượt streaming và 2 lượt không streaming. Cần đo lại p95 trên commit nộp với một worker và đủ số lượt theo quy định. Trace cũ giữ số đo của lần xuất trước.

### Mục 8. Runner để lại thư mục cạnh file trace

**Đã sửa và push.** Hai lệnh chấm mặc định chỉ để lại `full.jsonl` và `baseline.jsonl`. Dùng `--keep-run-artifacts` để lưu manifest, log và dữ liệu nội bộ. Chế độ `--sample` giữ bản sao các kịch bản đã chọn để chấm lại. [Lệnh trong README](../README.md#2-đánh-giá-agent-lệnh-chấm-chéo-của-btc)

**Đã kiểm chứng.** Chạy cả hai cấu hình với 7 kịch bản BTC đặt ngoài repo. Hai file đầu ra mỗi file có 52 dòng hợp lệ và bộ chấm gốc in được bảng A.6. `--scenarios`, `--trace` và `--baseline` nhận đường dẫn tùy chọn. Thư mục kịch bản có thể nằm ngoài gói bộ chấm. [Runner](../run_eval.py) · [Bộ chấm gốc](../dataset/btc/eval/reference_eval.py)

### Mục 9. Bản GitHub thiếu các sửa đổi đã chạy ở local

**Đã tích hợp và kiểm chứng.** Nhánh `main` đã cập nhật phần C.5/Judge từ `333d38f`. Commit local `511de8d` giữ cả phần đó và hai sửa đổi về TTFT, file trace ở mục 6 và 8. Nhóm kiểm tra Agent, trace, C.5 và Judge chạy qua 51/51 bài. Clone mới từ commit local, cài bằng `uv sync --locked` và chạy `SAMPLE-01` từ thư mục ngoài repo. Thư mục đầu ra chỉ có `full.jsonl` và `baseline.jsonl`, mỗi file 9 dòng, và bộ chấm gốc đọc được cả hai.

**Đã có trên GitHub.** Đã push và xác nhận `origin/main` trỏ tới `511de8d`. Quyền tải của BTC theo dõi riêng ở mục 1. [Commit đã push](https://github.com/ductrongx/ecommerce-callcenter-agent/commit/511de8d5e3937c9b06eb6beb7d966fa76692279a)

### Mục 12. Kiểm thử dữ liệu lịch sử và định danh

**Đã sửa.** Runner che định danh trong tóm tắt trước khi trích xuất và lưu. Địa chỉ trong `facts` được che trong prompt và log chẩn đoán. Ba fixture dùng định danh trùng CRM đã được chỉnh. [Test seed history](../tests/test_evaluation_seed_history.py) · [Test dữ liệu bằng chứng](../tests/test_evidence_sanitation.py)

**Đã kiểm chứng.** Cả `facts` và `summary` được nạp đúng phiên ở cấu hình full. Lịch sử không xuất hiện ở phiên trước, kịch bản kế tiếp hoặc baseline. Nhóm 121 test liên quan đều qua. Bộ chấm gốc đọc được trace `SAMPLE-01` và tham số tool trong trace chấm giữ giá trị thực thi theo giải đáp v2. [Giải đáp v2](../dataset/btc/BTC-tra-loi-thac-mac-11-2026.docx)

## Giới hạn kiểm chứng

- Đợt chạy đủ 7 mẫu text trên local dùng DeepSeek, Jina v3 và ba worker để xác nhận định dạng và khả năng chấm. Kết quả độ trễ của lượt này chưa dùng để so ngưỡng M1.
- Audio D01–D04 là bộ mẫu đội tự tạo. BTC giữ riêng audio chính thức và bộ ẩn 41 kịch bản. Hai bộ đó và môi trường Linux của BTC chưa được kiểm chứng.
