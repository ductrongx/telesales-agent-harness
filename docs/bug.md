# Các vấn đề cần xử lý trước khi nộp BTC

**Trạng thái.** Mục 2, 3, 4, 5, 6, 8, 9 và 12 đã xử lý. Các mục 1, 7, 10, 11, 13 và 14 còn mở hoặc cần thêm bằng chứng.

Căn cứ kiểm tra gồm [đề gốc](SUDO%20CODE%202026%20-%20%C4%90%E1%BB%81%20B%C3%A0i%20D%E1%BB%B1%20%C3%81n%20Cu%E1%BB%91i%20K%C3%AC.pdf), [Điều chỉnh đề](../dataset/btc/DIEU-CHINH-DE.md), [giải đáp gói v2](../dataset/btc/BTC-tra-loi-thac-mac-11-2026.docx) và [quy trình chấm chéo](../dataset/btc/README.md#quy-trình-chấm-chéo). Số mục cũ được giữ để tiện đối chiếu.

| Phần | Các mục đang mở |
| --- | --- |
| Hồ sơ nộp và quyền tải | 1, 7 |
| ASR | Đã xử lý: 2, 3 |
| RAG | Đã xử lý: 4 |
| C.5 và Judge | 10 |
| Dataset | 11 |
| Website và bằng chứng M2 | 13, 14 |

## Hồ sơ nộp và quyền tải

### Mục 1. BTC cần quyền tải repo

**Đang mở.** Repo GitHub ở chế độ private. Thử tải qua HTTPS với credential helper bị vô hiệu hóa thì GitHub yêu cầu xác thực. Clone bằng tài khoản có quyền và cài `uv sync --locked` trên Windows thành công.

**Cách kiểm tra sau khi xử lý.** Dùng tài khoản được cấp cho người chấm để clone đúng commit nộp. Nếu nộp ZIP qua cổng BTC, giải nén vào thư mục mới và chạy lại quy trình từ gói đó. [Repo GitHub](https://github.com/ductrongx/ecommerce-callcenter-agent)

### Mục 7. README và hồ sơ demo chưa đồng bộ

**Đang mở.** README còn 16 đường dẫn tệp hỏng ở lần rà, gồm `docs/run-eval.md`. Lệnh Streamlit trỏ tới `apps/streamlit_app.py` đã xóa. Link video demo và slide còn trống.

**Cách kiểm tra sau khi xử lý.** Các link mở được, lệnh demo trỏ tới web hiện tại, và BTC xem được video **5–8 phút** có kịch bản hai cuộc gọi ở C.6 cùng slide **tối đa 15 trang**. Nếu đã nộp video và slide riêng, kiểm tra quyền xem trên cổng nộp. [README](../README.md) · [Hướng dẫn web](../frontend/README.md)

## ASR

### Mục 2. Hypotheses và nhãn thời gian chưa đúng định dạng bộ chấm

**Đã sửa.** Runner xuất adapter theo contract BTC: `turns[].idx`, speaker `A`/`C`, thời gian, entity theo lượt; sidecar `audio/<id>.segments.json` được đặt cạnh hypotheses để scorer tìm thấy. Entity Accuracy và diarization trong report runner dùng cùng cách tính của scorer BTC. Ví dụ chạy mặc định dùng thư mục WAV BTC hiện có. [Runner ASR](../scripts/run_asr_eval.py) · [Bộ chấm gốc](../dataset/btc/eval/reference_eval.py)

| Metric BTC trên D01–D04 | Kết quả lần chạy 2026-11-28 |
| --- | ---: |
| WER / CER | **9,0% / 5,6%** |
| Entity Accuracy | **89,7% (26/29)** |
| Entity Accuracy per turn | **62,9% (22/35)** |
| Diarization turn accuracy | **91,2% (31/34)** |
| Lượt chạy lỗi | **0/4** |

**Kiểm chứng.** Chạy full-pipeline với Zipformer và local entity extractor trên D01–D04. Kết quả được đối chiếu bằng hàm `wer_cer()` từ scorer BTC trong `dataset/btc/eval/reference_eval.py` và `evals/reference_eval.py`; hai bên khớp toàn bộ metric. Diarization đạt 91,2%; adapter đúng định dạng nhưng phân loại còn sai 3/34 lượt. Artifact local: `runs/asr-btc-d01-d04-verified-20261128/`.

### Mục 3. Lệnh ASR mẫu trỏ sai thư mục và model

**Đã sửa.** README dùng `dataset/btc/asr/synthetic_audio`; hướng dẫn phân biệt Zipformer của benchmark với Whisper cấu hình cho API; đường dẫn Team audio theo archive hiện hành `dataset/generated/asr/audio/clean` và `audio/noisy`. [README](../README.md) · [SETUP](SETUP.md) · [Gói WAV](../dataset/generated/README.md)

**Kiểm chứng.** Lệnh BTC D01–D04 ở mục 2 chạy thành công với đúng đường dẫn, không cần cờ `--asr-model`. Team audio chỉ được tải ngoài Git theo checksum trong hướng dẫn dataset.

## RAG

### Mục 4. Lệnh README thiếu chế độ xuất bằng chứng để chấm

**Đã sửa.** Lệnh benchmark ghi rõ `--audit-evidence`, ngày nghiệp vụ `2026-10-15`, `jina-v3` và `hybrid`. Scorer có thể chạy độc lập với `--rag`, không cần trace Agent; runner lưu thêm `scores.json`. Chế độ audit lưu ID metadata để chấm câu restricted/abstain; nội dung restricted không được lưu vào index.

**Bố trí khi chấm.** Khi dùng `--rag`, bộ chấm tìm `../rag/qa_labeled.json` tính từ vị trí script. Giữ `dataset/btc/eval/` và `dataset/btc/rag/` cùng thư mục cha. `rag_results.json` có thể đặt ở bất kỳ đâu và truyền qua `--rag`. [Bộ chấm gốc](../dataset/btc/eval/reference_eval.py)

**Kiểm chứng.** Chạy đủ **60/60**, 0 query lỗi. Các metric khớp hàm `rag_eval()` của scorer BTC trên đúng file nhãn (SHA-256 giống nhau): Recall@3 **93,2%**, Recall@5 **100%**, Multi-hop Full Recall@3/@5 **58,3% / 83,3%**, Abstain Rate unanswerable/restricted **100% / 100%**, False-Abstain Rate **0%**; Recall@5 từng nhóm đều 100%. Rà nhất quán thủ công 6 câu version-conflict đạt **6/6** trên evidence extractive; đây là kiểm tra riêng, không phải metric do scorer tự tính. Corpus manifest ghi `raw_restricted_content_stored: false`. Artifact local: `runs/rag-btc-audit-20261128-retry/`.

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

**Đang mở.** Chat, workspace và trang bản ghi trả HTTP 200 khi thử FastAPI. Test UI trên GitHub qua **455/457**. Hai ca đỏ kiểm tra cách hiển thị số người nói và trạng thái chưa xác định vai. Cần chạy lại bản ghi thật trên UI và trình diễn trọn hai cuộc gọi theo C.6 trước khi quay video nộp. [Test UI](../frontend/tests/ui.test.cjs) · [Hướng dẫn web](../frontend/README.md)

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
