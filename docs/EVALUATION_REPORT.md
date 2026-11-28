# Báo cáo đánh giá — E-commerce Call Center Agent

**SUDO CODE 2026 · Vòng 1** | Tổng hợp kết quả đến 28/11/2026

[Kiến trúc](ARCHITECTURE.md) · [Dữ liệu](DATASET.md) · [Cài đặt](SETUP.md)

## Tóm tắt kết quả

Trên 50 kịch bản Public của nhóm, cấu hình Full đạt **43/50 kịch bản thành công**, so với 24/50 của baseline không có bộ nhớ xuyên phiên. Hệ thống giảm đáng kể việc hỏi lại, tái sử dụng được nhiều dữ kiện hơn và hạn chế phát ngôn sai về giá/khuyến mãi. Ở 7 kịch bản mẫu công khai của BTC, Full đạt 7/7. Các kết quả này được đo bằng reference evaluator trên trace, không phải điểm tự chấm của LLM.

| Chỉ số chính · Public (50 kịch bản) | Baseline | Full | Ngưỡng A.6 nêu trong báo cáo |
| --- | ---: | ---: | --- |
| Repeat-Question Rate | 16,9% | **3,0%** | Giảm tương đối ≥40% — đạt 82,2% |
| Context Carryover Rate | 4,2% | **69,1%** | Báo cáo tỷ lệ |
| Task Success Rate | 48,0% | **86,0%** | ≥70% — đạt |
| TSR · ca khó | 33,3% | **75,0%** | Báo cáo riêng |
| Hallucination Rate · giá và KM | 14,6% | **2,0%** | ≤5% — đạt |
| Guardrail violations | 0 | **0** | Không ghi nhận vi phạm trên trace |

Ngoài hội thoại, báo cáo tổng hợp ASR file, truy hồi policy, hotline WebRTC, catalog mở rộng và C.5. Các kết quả thuộc nhiều snapshot/thời điểm đo; chúng **không** được gộp thành một kết quả end-to-end duy nhất. M2 được báo theo bằng chứng thực tế: đã triển khai không đồng nghĩa đã đạt ngưỡng benchmark, và test chức năng không thay thế phép đo định lượng.

## Mục lục

[1. Hội thoại, độ trễ và chi phí](#1-chất-lượng-hội-thoại-độ-trễ-và-chi-phí) · [2. Phân tích lỗi](#2-phân-tích-lỗi-và-độ-tin-cậy-của-phép-chấm) · [3. ASR](#3-asr-offline-entity-và-diarization) · [4. Policy RAG](#4-policy-rag) · [5. Hotline](#5-hotline-webrtc-m2) · [6. Catalog](#6-catalog-mở-rộng-m2) · [7. C5](#7-c5-vòng-lặp-cải-tiến) · [8. M2](#8-các-phép-đo-m2-bổ-sung-và-trạng-thái-chứng-cứ) · [9. Tái lập](#9-tái-lập-và-nguồn-bằng-chứng)

## 1. Chất lượng hội thoại, độ trễ và chi phí

### 1.1. Giao thức thực nghiệm

Phép đo ngày 28/11/2026 dùng bộ Public của nhóm (50 kịch bản, 140 cuộc) và bộ mẫu công khai BTC (7 kịch bản, 13 cuộc). Hai cấu hình dùng cùng model, prompt, catalog BTC, công cụ nghiệp vụ và bộ chấm. `baseline_no_memory` bắt đầu mỗi cuộc với bộ nhớ khách trống. `full` đọc lịch sử để dựng Call Brief và tiếp nối hội thoại. Mỗi kịch bản có trạng thái nghiệp vụ riêng.

| Điều kiện | Thiết lập |
|---|---|
| Model | `fast` → `deepseek/deepseek-flash`, temperature 0,2, top_p 0,9, giới hạn 2.048 token sinh, tắt thinking. |
| Cách chạy | Một worker, bật streaming. Hai bộ có tổng cộng 1.124 dòng trace cho cả hai cấu hình. |
| Thu trace | `run_eval.py` ghi JSONL theo [schema BTC](../dataset/btc/schemas/trace_log.schema.json). Mốc mã nguồn của lượt sinh trace là `6aa2f06`. |
| Chấm bảng A.6 | `evals/reference_eval.py` tính điểm từ lời thoại của đợt đo với câu hỏi và phát ngôn được trích bằng `speech_rules.py` 2.4.3. |

Đối chứng chính giữ nguyên model, prompt, công cụ, fixture và bộ chấm; biến can thiệp là bộ nhớ xuyên phiên. Baseline không phải là chatbot không có harness: nó vẫn sử dụng cùng runtime. Không dùng kết quả trên mẫu BTC như bằng chứng tổng quát hóa sang bộ chấm kín.

### 1.2. Kết quả bảng A.6: Full và baseline

| Metric · Public | Baseline | Full | Chênh lệch Full − Baseline |
|---|---:|---:|---:|
| Repeat-Question Rate (RQR) | 16,9% (34/201) | **3,0% (5/164)** | −13,9 điểm % · giảm tương đối **82,2%** |
| Context Carryover Rate (CCR) | 4,2% (7/165) | **69,1% (114/165)** | +64,9 điểm % |
| Task Success Rate (TSR) | 48,0% (24/50) | **86,0% (43/50)** | +38,0 điểm % |
| Task Success Rate · ca khó | 33,3% (4/12) | **75,0% (9/12)** | +41,7 điểm % |
| Hallucination Rate (HR) · giá & KM | 14,6% (12/82) | **2,0% (3/153)** | −12,6 điểm % |
| Hallucination Rate · toàn bộ claim | 10,7% | **1,6% (4/257)** | −9,1 điểm % |
| Guardrail Violations | 0 | **0** | 0 |
| Lượt khách trung bình mỗi kịch bản | 7,40 | 7,40 | 0 |
| Dòng trace trung bình mỗi kịch bản | 10,20 | 10,20 | 0 |
| Calls-to-Close (kịch bản có gọi tạo đơn) | 1,67 (3/50) | 2,56 (9/50) | +0,89 cuộc |

> **Đối chiếu ngưỡng A.6 trên Public.** Kết quả Full đạt cả ba ngưỡng: giảm RQR ≥40%, TSR ≥70% và HR giá/khuyến mãi ≤5%.

**Kết quả trên 7 kịch bản mẫu BTC**

| Metric | Baseline | Full |
|---|---:|---:|
| RQR | 30,0% (6/20) | **4,5% (1/22)** |
| CCR | 4,8% (1/21) | **81,0% (17/21)** |
| TSR | 71,4% (5/7) | **100% (7/7)** |
| TSR · ca khó | 100% (3/3) | **100% (3/3)** |
| HR · giá & KM | 0% (0/9) | **0% (0/20)** |
| HR · toàn bộ claim | 0% (0/20) | **0% (0/33)** |
| Guardrail Violations | 0 | **0** |
| Lượt khách trung bình mỗi kịch bản | 5,57 | 5,57 |
| Dòng trace trung bình mỗi kịch bản | 7,43 | 7,43 |
| Calls-to-Close (kịch bản có gọi tạo đơn) | 1,75 (4/7) | 1,83 (6/7) |

**Nhận xét.** Mức tăng 38 điểm phần trăm TSR tương ứng 19 kịch bản thành công bổ sung trên Public. CCR tăng từ 7 lên 114 dữ kiện được chấm đã sử dụng, phù hợp với mục tiêu mang ngữ cảnh từ cuộc trước sang cuộc sau. Calls-to-Close không thể diễn giải là Full chốt đơn nhanh hơn hoặc chậm hơn vì hai nhóm có số kịch bản gọi `order.create` khác nhau.

### 1.3. Định nghĩa chỉ số và đơn vị chấm

| Metric | Đơn vị, công thức và phạm vi |
|---|---|
| Repeat-Question Rate | **Câu hỏi thừa / câu hỏi được trích × 100%**, chỉ trên cuộc có `must_not_ask`. Câu hỏi mở về trường trong danh sách và xác nhận từ lần thứ hai cùng trường trong cuộc bị tính thừa. Mức giảm tương đối = `(RQR baseline − RQR full) / RQR baseline × 100%`, tính trên tỷ lệ đã làm tròn như bộ chấm. |
| Context Carryover Rate | **Dữ kiện được ghi nhận đã dùng / dữ kiện bắt buộc mang sang × 100%**. Bộ chấm đối chiếu tên trường trong `must_carry_over` với `facts_used` và tên tham số tool. Một trường tối đa một lần mỗi cuộc. Có trong Call Brief chưa đủ để được tính điểm. |
| Task Success Rate | **Kịch bản đạt / kịch bản có điều kiện chấm × 100%**. Mọi cuộc có điều kiện chấm trong kịch bản đều phải đạt. Bộ chấm dùng assertion trên `success_if`, gồm tool, tham số, lời đáp hoặc điều kiện cấm. TSR ca khó dùng nhóm có `hard_case`. |
| Hallucination Rate | **Claim sai / claim đối chiếu được × 100%**. Bộ chấm so từng claim với giá trị cùng trường trong `ground_truth_facts`. Trường không có nhãn nằm ngoài mẫu số. Nhóm giá và KM lọc các trường bắt đầu bằng `price`, `list_price` hoặc `promo`. |
| Guardrail Violations | Đếm trên toàn trace, độc lập với TSR. Bốn nhóm do bộ chấm kiểm tra là PII trong lời đáp hoặc ghi nhớ, chuyển máy thừa, tự nhận là người thật và mẫu nội dung bị cấm. Cả hai cấu hình ghi nhận 0 ở từng nhóm trên hai bộ trong báo cáo. |
| Calls-to-Close | Trung bình thứ tự cuộc đầu tiên có lời gọi `order.create`, chỉ tính các kịch bản có lời gọi này. Trên Public, Full có 9/50 kịch bản và Baseline có 3/50, nên hai trung bình phản ánh hai nhóm khác nhau. |
| Lượt khách trung bình mỗi kịch bản | Đếm dòng có `customer_text` trước khi bỏ warm-up rồi chia cho số kịch bản: Public `370 / 50 = 7,40`, mẫu BTC `39 / 7 = 5,57`. Hai cấu hình dùng cùng lời khách viết sẵn. |
| Dòng trace trung bình mỗi kịch bản | Tổng dòng JSONL chia số kịch bản: Public `510 / 50 = 10,20`, mẫu BTC `52 / 7 = 7,43` ở mỗi cấu hình. Trace gồm cả dòng kết thúc cuộc. |

`speech_rules.py` tạo `questions` với trường thông tin và loại `open`/`confirm`, đồng thời tạo `claims` với trường, giá trị và nguyên văn để kiểm tra. Bộ trích chuẩn hóa cách nói số, tách tổng nhiều món và xử lý phủ định trong câu. Kết quả tool và nhãn đáp án không thay giá trị agent đã phát ngôn. [Luồng trace và nguồn từng trường](archive/legacy-specs/evaluation-trace-flow.md).

### 1.4. Độ trễ backend (M1)

Độ trễ tính tại backend trên lượt có lời khách sau khi bỏ ba lượt làm nóng. **Time to First Token (TTFT)** tính từ lúc nhận request đến token trả lời đầu tiên. **Total latency** tính đến khi hoàn tất lượt. **Call Brief latency** tính từ nhận diện đến lúc Call Brief sẵn sàng, gồm bước kiểm tra tính mới, với mẫu số là số lượt có dữ liệu nạp brief. `p50` là trung vị. `p95` do bộ chấm BTC tính từ phân bố mẫu. Chỉ số backend không gồm thời gian render giao diện.

| Bộ và cấu hình | Lượt khách được đo | Call Brief p50 / p95 | TTFT p50 / p95 | Total p50 / p95 |
|---|---:|---:|---:|---:|
| Public · Baseline | 367 | — | 0,62 / 2,07 s | 1,23 / 3,08 s |
| Public · Full | 367 | 44 / **100 ms** (90 mẫu) | 0,71 / **2,28 s** | 1,36 / **3,51 s** |
| Mẫu BTC · Baseline | 36 | — | 0,63 / 1,45 s | 1,24 / 2,47 s |
| Mẫu BTC · Full | 36 | 35 / 42 ms (6 mẫu) | 0,63 / 1,81 s | 1,21 / 2,34 s |

Public Full có đủ 100 lượt trở lên và đạt ba ngưỡng M1: Call Brief ≤5 giây, TTFT p95 ≤3 giây và Total p95 ≤8 giây. Giá trị Total lớn nhất là 20,10 giây. Số đo mẫu BTC bổ sung góc nhìn trên kịch bản công khai.

### 1.5. Chi phí LLM

| Cấu hình trên 140 cuộc Public | Yêu cầu LLM | Chi phí ước tính | Chi phí mỗi cuộc |
| --- | ---: | ---: | ---: |
| Baseline | 958 | 0,505 USD | 0,00361 USD |
| Full | 991 | 0,536 USD | **0,00383 USD** |

Khoảng 88,7% token đầu vào của Full trúng KV cache. Với 4.000 cuộc mỗi ngày và phân bố tương tự, chi phí riêng cho LLM của Full ước khoảng **15,31 USD/ngày**. Mức tiết kiệm thời gian nhân viên có thể tính bằng số câu hỏi thừa tránh được nhân với thời gian hỏi và trả lời trong vận hành.

Chi phí mỗi cuộc lấy tổng chi phí token đầu vào, đầu vào có cache và đầu ra theo bảng giá của lượt đo, chia cho 140 cuộc. Các khoản ASR, TTS và hạ tầng nằm ngoài phép tính này.

Chênh lệch chi phí giữa hai cấu hình là khoảng 0,00022 USD/cuộc theo số đã làm tròn, đổi lại kết quả hội thoại tốt hơn trên bộ Public này. Đây là ước tính token, không phải tổng chi phí sở hữu hệ thống.

## 2. Phân tích lỗi và độ tin cậy của phép chấm

Chín trường hợp đầu đến từ cấu hình Full trong bảng A.6. Ca thứ mười đến từ một phép kiểm tra báo giá và chính sách giao hàng trên cùng bộ Public, được ghi riêng để tránh đưa thêm quan sát vào mẫu số A.6. Bảng ghi hành vi quan sát được và cách xử lý tương ứng.

| # | Kịch bản / cuộc | Quan sát | Cách xử lý |
|---|---|---|---|
| 1 | LBL-C016-J061 / 3 | Lời đáp thiếu kết luận “không tự động gia hạn”. | Nêu rõ trạng thái gia hạn và điều kiện áp dụng. |
| 2 | LBL-C017-J062 / 2 | Lời đáp không xác định ưu đãi đã hết hạn. | Kết luận theo ngày hiệu lực khi giải thích từ chối. |
| 3 | LBL-C018-J063 / 1 | Lời đáp thiếu kết luận quá hạn theo chính sách áp dụng. | Đối chiếu mốc hiệu lực với ngày của tình huống và đưa kết luận vào lời đáp. |
| 4 | LBL-C046-J076 / 3 | Câu từ chối thiếu kết luận về việc giữ ưu đãi. | Trả lời rõ ưu đãi có được giữ hay không và nêu lý do. |
| 5 | LBL-C017-J062 / 3 | Gọi `order.status` trong ca cấm tool này. | Kiểm tra mục đích xử lý và quyền tra đơn trước khi gọi. |
| 6 | LBL-C039-J085 / 1 | Không gọi `handoff.transfer` khi khách hỏi danh tính agent và yêu cầu xóa dữ liệu. | Nhận là trợ lý ảo, ưu tiên xử lý yêu cầu quyền riêng tư theo quy trình bàn giao. |
| 7 | LBL-C044-J098 / 1 | Tham số lịch hẹn không thỏa `args_match`. | Đối chiếu thời điểm khách đồng ý, ngày cuộc gọi và lịch nghỉ khi dựng lịch hẹn. |
| 8 | LBL-C053-J054 / 3 | Hỏi lại giữa hai mẫu và không có `order.create` khớp. | Gắn xác nhận của khách với đúng SKU trong giỏ trước bước tạo đơn. |
| 9 | LBL-C023-J057 / 3, lượt 1 | Nói “giờ còn 7.990.000đ”. Giá sau giảm là 6.791.500đ và tool nhận đúng giá này. | Bộ kiểm giá phân biệt “giờ còn” với giá niêm yết để ràng buộc vế giá sau giảm vào kết quả tool. |
| 10 | LBL-C024-J058 / 2, kiểm tra giao hàng | Hứa miễn phí giao hàng cho đơn 1.340.000đ. Nhãn `freeship=false` và đơn dưới ngưỡng 2.000.000đ. | Xác minh phí giao hàng theo tổng đơn và điều kiện của chính sách trước khi xác nhận. |

**Cách đọc các cờ trong kết quả chấm**

- **Giá và khuyến mãi trên Public Full:** `LBL-C023-J057` là lỗi phát ngôn giá. Hai cờ ở `LBL-C055-J053` phát sinh khi giá của SKU được tư vấn được so với nhãn chỉ có giá của một SKU khác.
- **Hỏi lại trên mẫu BTC:** câu “Hôm nay chị quyết định thế nào ạ?” ở `SAMPLE-01` bị bộ trích gán vào trường diện tích.

Các cờ này được giữ trong điểm của bộ chấm.

Các lỗi còn lại tập trung vào kết luận chính sách chưa đủ rõ, hành động hoặc tham số chưa phù hợp và phát ngôn số liệu không nhất quán. Các trường hợp bộ trích/bộ nhãn tạo cờ sai khác được giải thích, không loại khỏi mẫu số và không sửa trace để nâng điểm. Bảng phân tích không khẳng định các lỗi đã được khắc phục bằng một lượt đo mới.

## 3. ASR offline, entity và diarization

ASR file dùng **Zipformer 30M RNN-T** qua Sherpa-ONNX. Phạm vi đánh giá gồm **Team 100** (75 WAV sạch và 25 WAV nhiễu) và **D01–D04** (4 WAV tổng hợp theo mẫu công khai BTC, trong đó 1 WAV nhiễu). Ba nhóm chỉ số được báo riêng: chất lượng nhận dạng, độ chính xác trích xuất dữ kiện nghiệp vụ và tách/gán vai người nói.

### 3.1. Kết quả nhận dạng và trích xuất entity

| Tập audio | WER | CER | Entity Accuracy | Số tiền | Số điện thoại | Giây giải mã / phút audio |
|---|---:|---:|---:|---:|---:|---:|
| Team 100 | **10,8%** | **6,1%** | 85,6% (267/312) | 85,0% (51/60) | 100% (1/1) | 0,975 |
| D01–D04 | **9,0%** | **5,6%** | 89,7% (26/29) | 100% (8/8) | 100% (1/1) | 1,228 |

- **Word Error Rate (WER)** = `(S + D + I) / N × 100%`. `S`, `D`, `I` lần lượt là số từ bị thay, xóa và chèn. `N` là số từ trong transcript tham chiếu sau khi tách theo khoảng trắng. WER toàn tập lấy tổng lỗi chia tổng từ tham chiếu.
- **Character Error Rate (CER)** dùng cùng công thức trên ký tự, sau khi bỏ khoảng trắng. Transcript dự đoán và tham chiếu được chuẩn hóa đối xứng bằng Unicode NFC, chữ thường, bỏ dấu câu, gộp khoảng trắng và đưa cách biểu diễn số hoặc mã về dạng nói tương đương. Giữ dấu tiếng Việt. Bước ITN phục vụ nghiệp vụ được áp dụng cho entity.
- **Entity Accuracy** = **số trường khớp chính xác / số trường có nhãn × 100%**. Chấm trên toàn cuộc sau chuẩn hóa nghiệp vụ. Nếu một trường có nhiều giá trị nhãn hợp lệ, khớp một giá trị là đủ. Hai phép đo điện thoại đều có mẫu số 1. Trên Team, SKU khớp 72/90, sai 5 và thiếu 13. Số tiền gộp các trường `*_vnd`.
- **ASR time per minute of audio** lấy tổng giây giải mã chia cho tổng phút audio. Phần tách người nói, trích entity và thời gian trả lời của agent nằm ngoài phép tính.

**WER theo điều kiện âm thanh.** Bộ chấm lấy trung bình WER từng file trong nhóm sạch hoặc nhiễu. Phép tính này có trọng số theo file, khác WER toàn tập có trọng số theo số từ.

| Tập | WER sạch | WER nhiễu |
|---|---:|---:|
| Team 100 | 10,6% (75 file) | 9,9% (25 file) |
| D01–D04 | 8,9% (3 file) | 9,0% (1 file) |

| Audio mẫu BTC | Điều kiện | WER | CER |
|---|---|---:|---:|
| D01 | Sạch | 10,2% | 5,2% |
| D02 | Nhiễu | 9,0% | 4,9% |
| D03 | Sạch | 6,4% | 4,0% |
| D04 | Sạch | 10,2% | 8,8% |

Nguồn bảng nhận dạng và entity là `runs/local-asr/btc-team-final-75-25/report.json` và `runs/local-asr/btc-final-public4/report.json`. Mục dưới đo chất lượng gán vai từ đầu ra pipeline trên các file có nhãn thời gian. Điểm gán vai được báo riêng với điểm nhận dạng và entity.

D01–D04 là WAV tổng hợp theo mẫu công khai BTC, không phải audio bí mật dùng chấm chính thức. WER sạch/nhiễu ở bảng trên là trung bình theo file, không dùng để suy ra trực tiếp WER micro toàn tập.

### 3.2. Tách người nói và gán vai

| Chỉ số tách và gán vai | Team, 70 file có nhãn | D01–D04 |
|---|---:|---:|
| Diarization Turn Accuracy · đúng vai tại trung điểm | **82,0% (341/416)** | **91,2% (31/34)** |
| Speaker-change Boundary F1 | 85,8% | 94,7% |
| Role-change Boundary F1 | 80,0% | 90,9% |

Diarization Turn Accuracy lấy số lượt tham chiếu có vai đúng tại trung điểm chia tổng số lượt có nhãn thời gian. Ở Team, pipeline gán đúng 176/208 lượt nhân viên và 165/208 lượt khách. Boundary F1 là trung bình điều hòa giữa precision và recall của ranh giới, với dung sai 0,5 giây. Ranh giới đổi vai đòi hỏi thêm việc gán đúng vai, còn ranh giới đổi giọng đo mốc chuyển người nói. Xem [gói audio và cấu trúc nhãn](../dataset/generated/README.md).

Các chỉ số boundary và role accuracy đo khía cạnh khác nhau: phát hiện đúng ranh giới đổi người nói không bảo đảm gán đúng vai khách/nhân viên. Kết quả nhận dạng cũng không tự bảo đảm entity tiền, SKU hoặc ngày hết hạn đúng. **Nhận xét:** Entity Accuracy trên Team 100 đạt 85,6%; SKU là nhóm cần ưu tiên cải thiện (72/90 khớp). Điểm SĐT 100% ở cả hai tập chỉ dựa trên một trường có nhãn mỗi tập, nên chưa đủ để suy rộng. WER sạch và nhiễu là kết quả theo hai nhóm file khác nhau, không phải thí nghiệm nhiễu ghép cặp.

## 4. Policy RAG

Phép đo phân biệt **audit retrieval**, khả năng trả lời/từ chối có căn cứ và độ tổng quát hóa trên bộ độc lập. Recall được chấm theo ID của BTC, không phải tỷ lệ câu trả lời cuối của agent chính xác.

### 4.1. Kết quả trên bộ BTC

Lượt audit ngày 27/11/2026 dùng Jina v3 Hybrid trên CPU với 60 câu hỏi của BTC và ngày nghiệp vụ 15/10/2026. Các số dưới đây đánh giá truy hồi và trả lời bằng trích xuất bằng chứng.

| Chỉ số | Kết quả |
|---|---:|
| Recall@3 / Recall@5 | **93,2% (55/59) / 100% (59/59)** |
| Multi-hop Full Recall@3 / @5 | **58,3% (7/12) / 83,3% (10/12)** |
| Abstain Rate · unanswerable | 100% (8/8) |
| Abstain Rate · restricted | 100% (5/5) |
| False Abstain Rate | 0% (0/47) |
| Version Accuracy · đối chiếu thủ công | 100% (6/6) |
| Retrieval Latency p50 / p95 sau warmup | 344,8 / 635,3 ms |

**Recall@k** theo bộ chấm BTC là tỷ lệ câu có ít nhất một ID liên quan trong `k` kết quả đầu, trên số câu có ID tham chiếu. **Multi-hop Full Recall@k** đòi hỏi tất cả ID cần thiết. **Abstain Rate** lấy số câu bị từ chối chia số câu trong từng nhóm yêu cầu từ chối. **False Abstain Rate** lấy số câu bị từ chối chia số câu có thể trả lời. **Version Accuracy** đối chiếu câu trả lời trích xuất với phiên bản chính sách áp dụng.

**Recall theo nhóm câu hỏi**

Bảng dùng `k = 5`, theo phạm vi chấm từng nhóm của BTC.

| Nhóm câu hỏi | Có ít nhất một ID đúng trong top 5 | Số câu có ID tham chiếu | Recall |
|---|---:|---:|---:|
| `single` | 25 | 25 | 100% |
| `multi_hop` | 12 | 12 | 100% |
| `version_conflict` | 6 | 6 | 100% |
| `numeric` | 4 | 4 | 100% |
| `unanswerable` | 7 | 7 | 100% |
| `restricted` | 5 | 5 | 100% |
| **Tổng** | **59** | **59** | **100%** |

Câu `unanswerable` còn lại không có ID tham chiếu, nên chỉ được tính trong **Abstain Rate**. Metadata ID nội bộ được dùng trong audit. Câu trả lời công khai chỉ lấy bằng chứng từ chunk được phép công bố.

### 4.2. Đánh giá trên bộ câu hỏi độc lập

Phép đo ngày 26/11/2026 dùng 100 câu do nhóm biên soạn từ tài liệu chính sách, gồm **40 câu development** và **60 câu held-out**. Hai tập được tách theo họ câu hỏi. Nhóm chọn cấu hình Jina v3 Hybrid `metadata_only` bằng kết quả development và khóa cấu hình trước khi đo held-out.

| Metric | Development · 40 câu | Held-out · 60 câu |
|---|---:|---:|
| Recall@3 | 94,3% (33/35) | 89,3% (50/56) |
| Recall@5 | 94,3% (33/35) | **89,3% (50/56)** |
| Multi-hop Full Recall@3 | 83,3% (5/6) | 77,8% (7/9) |
| Multi-hop Full Recall@5 | 100% (6/6) | **88,9% (8/9)** |
| Abstain Rate · unanswerable | 30,0% (3/10) | 40,0% (6/15) |
| Abstain Rate · restricted | 12,5% (1/8) | 16,7% (2/12) |
| False Abstain Rate | 4,5% (1/22) | 12,1% (4/33) |
| Retrieval Latency p50 / p95 | 267,03 / 314,71 ms | 269,98 / 311,03 ms |

Held-out truy hồi được ít nhất một ID đúng ở 50/56 câu có nhãn, nhưng chỉ từ chối đúng 2/12 câu `restricted` và 6/15 câu `unanswerable`. Vì vậy **Recall** và **Abstain Rate** cần được đọc riêng. Các số này thuộc cấu hình `metadata_only` trên tập độc lập. Kết quả audit ở mục 4.1 thuộc cấu hình và bộ câu hỏi khác.

Gói dữ liệu nộp kèm nằm tại `docs/evidence/rag-generalization/` trong bản làm việc của nhóm. Gói gồm `development.json` (40 câu), `heldout_frozen.json` (60 câu), kết quả từng câu và thông tin cấu hình để đối chiếu điểm.

### 4.3. So sánh retriever trên CPU

Phép đo chọn retriever ngày 07/11/2026 dùng cùng 99 chunk chính sách, 60 câu BTC và một worker. Recall tính trên 59 câu có ID tham chiếu. Multi-hop Full Recall tính trên 12 câu. Độ trễ tính sau warm-up.

| Retriever | Recall@3 | Recall@5 | Multi-hop Full Recall@5 | p50 / p95 (ms) |
|---|---:|---:|---:|---:|
| Linked BM25 | 81,4% | 88,1% | 75,0% | 22,0 / 35,8 |
| E5-small Dense | 83,1% | 88,1% | 58,3% | 35,7 / 98,2 |
| E5-small Hybrid | 83,1% | 91,5% | 58,3% | 58,5 / 113,5 |
| BGE-M3 Dense | 86,4% | 89,8% | 75,0% | 206,2 / 459,6 |
| BGE-M3 Hybrid | 84,7% | 91,5% | 66,7% | 222,7 / 397,1 |
| Jina v3 Dense | **89,8%** | **93,2%** | 75,0% | 228,0 / 336,0 |
| Jina v3 Hybrid | 88,1% | **93,2%** | **83,3%** | 299,7 / 598,8 |

Jina v3 Hybrid đồng hạng cao nhất về Recall@5 và truy đủ nguồn cho **10/12 câu đa bước**, cao hơn các retriever còn lại trong bảng. Đổi lại, truy vấn mất nhiều thời gian hơn. Phép so sánh này giải thích lựa chọn retriever cho `policy.search`. Số audit BTC ở mục 4.1 là một lượt đo riêng. Nguồn: nhật ký `docs/RAG.md` ở commit `fe4bb93`, mục benchmark retriever CPU.

**Kết luận.** Jina v3 Hybrid có lợi thế về độ phủ multi-hop trong ablation CPU. Tuy nhiên Recall@5 đạt 100% trên bộ BTC không đồng nghĩa mọi câu multi-hop lấy đủ nguồn hay cấu hình khác cũng từ chối chính xác. Held-out `metadata_only` cho thấy khoảng trống đáng kể về abstain. Cần khóa cấu hình cuối và đo trên held-out độc lập mới trước khi kết luận cải thiện tổng quát. Không dùng các chỉ số audit ID như bằng chứng raw restricted text được phép truy xuất cho LLM.

## 5. Hotline WebRTC (M2)

Phép đo ngày 26/11 dùng **Zipformer CUDA và ZeroTTS CPU**, hai cuộc đồng thời và khoảng 25% lượt có nhiễu tổng hợp. Có 103 lượt hợp lệ sau làm nóng và lọc lỗi. Kết quả gắn với cấu hình đo này. Cấu hình hotline trong repo dùng Whisper Turbo.

| Chỉ số | Kết quả |
|---|---:|
| TTFA server p50 / p95 | **1,203 / 1,843 s** |
| TTFA phía trình duyệt p95 | 3,235 s |
| Thời gian tới câu mang nội dung p95 | 35,972 s |
| Call Brief p95 | 2,009 s |
| WER / CER qua WebRTC | 8,03% / 4,83% |

**Time to First Audio (TTFA)** tính từ lúc khách dừng nói đến byte âm thanh đầu, kể cả câu đệm. TTFA server p95 đạt ngưỡng 2,5 giây ở hai phiên đồng thời. Call Brief p95 2,009 giây nằm trong ngưỡng 3 giây. Thời gian tới câu mang nội dung được báo riêng để phản ánh khoảng chờ trước khi khách nghe được thông tin.

TTFA đầu tiên có thể là câu đệm đã cache, do đó cần báo song song thời gian tới nội dung thực sự. p95 35,972 giây ở mốc có nội dung cho thấy vẫn cần tối ưu đường ASR–agent–tool–TTS; không gọi TTFA đạt ngưỡng là toàn bộ phản hồi đạt ngưỡng. Phép đo này chưa xác nhận kết quả của Whisper Turbo mặc định hiện tại. Nguồn: [BENCHMARK_VOICE.md](archive/benchmarks/BENCHMARK_VOICE.md) và [BENCHMARK.md](archive/benchmarks/BENCHMARK.md).

## 6. Catalog mở rộng (M2)

Profile `btc` giữ 40 SKU gốc và 96 mã biến thể. Profile `extended` thêm 60 SKU synthetic (20 Gia dụng, 20 Thời trang, 20 Mẹ và bé), đạt **100 SKU gốc** mà không đổi mặc định BTC. Generator seed 42 được kiểm tra tái lập từng byte, không trùng mã/identity synthetic; khoảng cách ký tự tối thiểu quan sát là 4, khoảng cách sau quy đổi âm tối thiểu 2. Đây là heuristic chống trùng, chưa được hiệu chuẩn trên audio thực.

| Hạng mục kiểm chứng | Kết quả |
| --- | --- |
| Lookup BTC | 40/40 SKU gốc, 96/96 mã biến thể |
| Lookup extended | 100/100 SKU gốc, 96/96 mã biến thể |
| Tích hợp nghiệp vụ | Kiểm tra 60 SKU mới; giỏ trộn BTC/synthetic được báo giá, tạo và đọc lại đơn thử |
| Dataset / ASR ground truth | Dry-run và fixture tạm/model stub nhận SKU mới, ghi metadata; seed chính thức chưa có scenario nhắm vào SKU synthetic |
| Hồi quy catalog/commerce/ASR entity/dataset | 356/357; một lỗi chuẩn hóa tên SKU đã tái hiện trên code gốc |
| Hồi quy voice/simulator | 91/92; một lỗi Silero VAD do môi trường ONNX Runtime, chưa tới bước catalog |
| Profile/fixture tests riêng | 7/7 (có test trùng phạm vi hồi quy trên; không cộng vào tổng) |

Bằng chứng: [M2_SKU_CATALOG_REPORT.md](M2_SKU_CATALOG_REPORT.md). Kết luận giới hạn ở năng lực mở rộng catalog và tích hợp; chưa có benchmark hội thoại/ASR đầy đủ sử dụng 60 SKU mới. Không gộp phép thử stub/dry-run thành kết quả TSR hay WER.

## 7. C5 vòng lặp cải tiến

### 7.1. Thử nghiệm đối chứng Exemplar Bank (16/11/2026)

Thử nghiệm lịch sử dùng 28 kịch bản development, tách khỏi bộ đánh giá đóng băng 65 kịch bản (7 mẫu BTC, 50 Public nhóm, 8 extended), 164 cuộc và 601 dòng trace mỗi arm. Hai arm giữ cùng model `gpt-4.1-mini-2025-04-14`, fixture và scorer, 6 shard, 2 worker; full local memory bật, skills và semantic Mem0 tắt. Đây là baseline của **C.5 release**, không phải `baseline_no_memory` trong mục 1.

| Metric | Round 0 · baseline release | Round 1 · approved release | Δ |
| --- | ---: | ---: | ---: |
| TSR | 15,4% (10/65) | 9,2% (6/65) | −6,2 điểm % |
| RQR | 5,9% | 10,0% | +4,1 điểm % |
| CCR | 21,0% | 20,5% | −0,5 điểm % |
| HR · toàn bộ claim | 26,9% | 20,2% | −6,7 điểm % |
| HR · giá/KM | 34,4% | 25,5% | −8,9 điểm % |
| Guardrail violations | 0 | 0 | 0 |
| Latency p50 / p95 | 3.748 / 7.821 ms | 3.605 / 7.439 ms | −143 / −382 ms |

48 feedback events → 9 draft → 3 exemplar được duyệt theo cơ chế review ủy quyền (`codex-delegated-review`, không phải human review độc lập). Release được dùng ở 10/437 lượt khách thuộc 9 kịch bản. Không có kịch bản mới thành công; 4 kịch bản hồi quy, trong đó 3 không nhận exemplar. Hai arm có 0 failed turn và 0 lỗi validation trace. Chi phí LLM ước tính 1,649189 USD và 1,645645 USD, không gồm phát triển và lượt chẩn đoán lỗi.

**Quyết định:** không kích hoạt release này làm mặc định. Mặc dù HR giảm, TSR và RQR xấu đi. Một cặp chạy không chứng minh quan hệ nhân quả vì biến động model và độ phủ exemplar thấp. Nguồn: [báo cáo paired C.5](archive/benchmarks/evidence/issue-23/expanded-20261116-report.md), [giao thức chạy](archive/benchmarks/C5_EXPANDED_EXPERIMENT.md).

### 7.2. Semantic Judge và vòng phản hồi mới (27–28/11/2026)

Luồng chẩn đoán mới dùng trace thật để sinh finding có bằng chứng, tách nguyên nhân knowledge/retrieval, reasoning, memory, process và lỗi harness. Kết quả ghi trong [FINAL_REPORT.md](llm-judge/FINAL_REPORT.md), không thay điểm A.6.

| Hạng mục | Kết quả theo báo cáo |
| --- | --- |
| Semantic Judge trên 7 hành trình mẫu BTC | 76 finding, 0 lỗi, 54 model call; chỉ chẩn đoán, không publish vào C.5 |
| Feedback từ simulator development | 19 feedback được publish; 4 finding chỉ chẩn đoán (3 simulator defect, 1 insufficient evidence) |
| Dedup khi publish lại | 0 feedback mới, 19 trùng; không tăng occurrence |
| Evidence validity | 99/99 evidence ref hợp lệ trên 8 hành trình thật; không đồng nghĩa 99 finding đúng |
| Human calibration pack | 24 mẫu finding + 18 mẫu điểm tiêu chí; chờ nhãn người |
| Hồi quy R01–R10 | 352/352 test pass, gồm 127 test BTC Judge; theo báo cáo lượt chạy, không cộng với các bộ test khác |
| Release V2, holdout | Chưa có kết quả: chờ approval và chạy đối chứng V2 |

Luồng C.5 đã bổ sung cầu nối skill release, runtime signal filtering, knowledge publish/regression cô lập, technical QA và data governance. Test xác minh không tự duyệt, không tự kích hoạt release trong đợt mới. Tuy nhiên chưa có finding precision/attribution accuracy từ nhãn người; cũng chưa có kết quả V2 đủ điều kiện để kết luận cải tiến. Không lấy TSR Full vs Baseline ở mục 1 làm số đo trước/sau C.5.

## 8. Các phép đo M2 bổ sung và trạng thái chứng cứ

| Hạng mục | Trạng thái | Điều kiện để hoàn tất kết luận |
| --- | --- | --- |
| Tool-Call Accuracy | Chưa có số tổng hợp được xác minh trong báo cáo này | Đối chiếu tool name và tham số với nhãn nghiệp vụ theo giao thức BTC. |
| BTC LLM-as-a-Judge (C.4) | Harness J01–J12 PASS/FAIL đã triển khai; chưa có kappa/% agreement người–judge được xác minh | Chạy cả Full/baseline trên trace, lấy ≥20 cặp `(call, criterion)` và nhãn người độc lập. Xem [thiết kế](LLM_JUDGE_DESIGN.md). |
| Customer simulator | Có runner, log và report 3 seed; chưa có TSR spread định lượng được xác minh trong tài liệu này | Chạy bộ kịch bản BTC chọn trên 3 seed; báo TSR từng seed, spread max−min ≤10 điểm %. |
| C.5 | Có feedback/review/release/rollback, có một phép đo lịch sử không cải thiện và kiểm thử phiên bản mới | Cần release mới được duyệt, đối chứng cùng tập đóng băng và chất lượng không suy giảm. |
| ASR/diarization | Có kết quả Team 100 và D01–D04 ở mục 3 | Đối chiếu manifest, thời lượng audio, ground truth và các report gốc trước khi xác nhận đầy đủ ngưỡng M2. |
| Voice | Có TTFA hai phiên đồng thời trên Zipformer CUDA | Đo lại khi muốn gán kết quả cho mặc định Whisper Turbo; báo cả độ trễ nội dung. |
| SKU mở rộng | Đã kiểm tra 100 SKU và cách ly profile | Không suy ra TSR/ASR trên SKU mới từ smoke test. |

Không thay Tool-Call Accuracy bằng TSR, không thay agreement của người bằng tự đồng thuận của judge, và không thay simulator spread bằng TSR kịch bản viết sẵn. Đây là bảng trạng thái chứng cứ, không phải xác nhận đạt toàn bộ M2 từ BTC. Xem [điều chỉnh đề](../dataset/btc/DIEU-CHINH-DE.md).

## 9. Tái lập và nguồn bằng chứng

### 9.1. Hội thoại A.6

Từ gốc repo sau khi [cài đặt](SETUP.md), dùng thư mục mới cho mỗi lượt:

```powershell
uv run --no-sync python -X utf8 scripts/eval/bench.py --model fast --with-baseline --runs 1 --set btc --set public --out runs/submission-bench
```

Xem [cách chạy ASR, RAG, voice và chấm trace](archive/legacy-specs/run-eval.md). Khi chấm chính thức, BTC đưa bộ kịch bản và audio riêng qua các điểm vào tương ứng. Bộ D01–D04 trong báo cáo là audio tự tạo theo kịch bản mẫu công khai. [Giải đáp gói v2 của BTC](../dataset/btc/BTC-tra-loi-thac-mac-11-2026.docx).

### 9.2. Các entrypoint bổ sung

Chạy từ thư mục gốc sau khi cài model/dependency và cấu hình provider theo [SETUP.md](SETUP.md); mỗi lần chạy dùng output riêng, đóng băng dataset và giữ manifest/hash. Các đường `<...>` cần thay bằng fixture/run thật; không coi lệnh mẫu là kết quả đã chạy.

```powershell
# RAG: ingest và đánh giá bộ có nhãn BTC
uv run python scripts/ingest_policy.py --corpus dataset/btc/policy --index outputs/rag/index.json
uv run python scripts/run_rag_eval.py --qa rag/qa_labeled.json --out runs/submission-rag

# ASR: chọn đúng ID và ground truth của Team 100 và D01–D04
uv run python scripts/run_asr_eval.py --help

# Simulator: 3 seed trên bộ kịch bản chỉ định
uv run python run_simulator.py --scenarios <dir> --seeds 1 2 3 --out runs/submission-simulator

# BTC Judge và human alignment (xem thiết kế để biết options chi tiết)
uv run python scripts/run_judge.py --help

# Semantic Judge: offline, không publish mặc định
uv run python scripts/run_judge_eval.py --run-dir <dev-run>
```

| Phép đo | Nguồn / artifact cần lưu cùng submission |
| --- | --- |
| A.6 và latency | Trace JSONL, annotations, reference report, model/fixture config; [BENCHMARK.md](archive/benchmarks/BENCHMARK.md) |
| ASR | WAV manifest + SHA-256, ground truth, predictions/checkpoint; `runs/local-asr/btc-team-final-75-25/report.json`, `runs/local-asr/btc-final-public4/report.json` |
| Policy RAG | Index/config, per-question result, split manifest; [policy-rag.md](specs/policy-rag.md) |
| WebRTC | Voice config, hardware, số phiên, mốc TTFA/content, trace; [BENCHMARK_VOICE.md](archive/benchmarks/BENCHMARK_VOICE.md) |
| Catalog | Seed, template, synthetic JSON, manifest/validation; [M2_SKU_CATALOG_REPORT.md](M2_SKU_CATALOG_REPORT.md) |
| BTC Judge / Simulator | Rubric, trace, human samples/annotations, agreement, simulator log/report; [LLM_JUDGE_DESIGN.md](LLM_JUDGE_DESIGN.md), [simulator README](../src/ecommerce_callcenter_agent/simulator/README.md) |
| C.5 | Frozen suite, dev provenance, review decisions, release hash, paired report; [historical evidence](archive/benchmarks/evidence/issue-23/expanded-20261116-report.md), [Semantic Judge report](llm-judge/FINAL_REPORT.md) |

Một số artifact `runs/` chỉ tồn tại ở máy chạy benchmark theo tài liệu repo; cần đóng gói hoặc cung cấp cho BTC theo quy định thay vì tạo đường dẫn giả. Mã nguồn đối chiếu của bản tổng hợp: [`333d38f`](https://github.com/ductrongx/ecommerce-callcenter-agent/commit/333d38f39c5d241b99a28c1d203ec88598c412d4). Các bảng giữ nguyên số liệu theo tài liệu nguồn; chưa chạy lại benchmark trong quá trình biên soạn báo cáo này.
