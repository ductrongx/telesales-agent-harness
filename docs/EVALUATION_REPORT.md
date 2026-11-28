# Báo cáo đánh giá — E-commerce Call Center Agent

**SUDO CODE 2026 · Vòng 1** | Tổng hợp kết quả đến 28/11/2026

[Kiến trúc](ARCHITECTURE.md) · [Dữ liệu](DATASET.md) · [Cài đặt](SETUP.md)

## Tóm tắt kết quả

Trên 50 kịch bản Public của nhóm, cấu hình Full đạt **43/50 kịch bản thành công**, so với 24/50 của baseline không có bộ nhớ xuyên phiên. Hệ thống giảm đáng kể việc hỏi lại, tái sử dụng được nhiều dữ kiện hơn và hạn chế phát ngôn sai về giá/khuyến mãi. Ở 7 kịch bản mẫu công khai của BTC, Full đạt 7/7. Tuy nhiên, phân tích ca lỗi cho thấy các assertion thành công chưa bao phủ hết chất lượng hội thoại và một số cờ HR/RQR có sai lệch khi trích hoặc ghép nhãn (mục 2). Các kết quả này được đo bằng reference evaluator trên trace, không phải điểm tự chấm của LLM.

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

Mục này phân tích các tình huống mà agent xử lý chưa tốt, kể cả khi kịch bản vẫn đạt TSR. Phân biệt ba loại quan sát: **lỗi hành vi nghiệp vụ/hội thoại**, **sai lệch của bộ trích hoặc nhãn chấm**, và **ca cần truy xuất trace để xác định nguyên nhân**. Một assertion không đạt không tự chứng minh toàn bộ lời đáp sai nghiệp vụ; ngược lại, TSR đạt không bảo đảm cuộc hội thoại không có lỗi.

### 2.1. Phạm vi và nguồn bằng chứng

| Lượt đo ngày 28/11/2026 · Full | TSR | HR giá & KM | RQR | CCR |
| --- | ---: | ---: | ---: | ---: |
| Public 50 · lượt A.6, chấm lại bằng extractor 2.4.3 | 43/50 (86,0%) | 3/153 (2,0%) | 5/164 (3,0%) | 114/165 (69,1%) |
| BTC mẫu công khai 7 · cùng đợt A.6 | 7/7 (100%) | 0/20 (0%) | 1/22 (4,5%) | 17/21 (81,0%) |
| BTC mẫu công khai 7 · lần kiểm tra cài đặt sau đó | 7/7 (100%) | 0/18 (0%) | 0/20 (0%) | 17/21 (81,0%) |

Hai dòng đầu thuộc đợt sinh trace tại commit `6aa2f06`, là số liệu sử dụng trong mục 1.2. Dòng cuối thuộc một lượt sinh trace khác; chỉ dùng làm bằng chứng chẩn đoán bổ sung, không thay thế bảng A.6. Baseline của lần kiểm tra sau đạt 4/7, khác baseline 5/7 của đợt A.6.

**Giới hạn bằng chứng.** Trace Public 50 gốc chưa được tìm thấy trong checkout và các thư mục kết quả đã kiểm tra. Vì vậy phân tích Public dựa trên quan sát đã lưu trong báo cáo benchmark và đối chiếu kịch bản, không phải kiểm tra lại toàn bộ nguyên văn lời đáp. Phân tích BTC lần sau dựa trên transcript, tool call và kết quả chấm được ghi nhận còn lưu tại `%TEMP%/btc-final-audit-mgx43qb_/` trên máy chạy. Báo cáo này chưa chạy lại hoặc truy xuất trực tiếp các artifact đó. BTC ở đây chỉ gồm bảy mẫu công khai, không đại diện cho bộ chấm kín.

Nguồn: [nhật ký benchmark, mục 9](archive/benchmarks/BENCHMARK.md#9-benchmark-chính-thức-full-vs-baseline-trên-bộ-btc-và-bộ-public-2026-11-28) và bản phân tích ca lỗi ngày 28/11/2026.

### 2.2. Public 50: phân tích các kịch bản không đạt TSR

Full không đạt điều kiện thành công trên **7/50 kịch bản**, với **8 cuộc** được ghi nhận có assertion không đạt. `LBL-C017-J062` trượt ở hai cuộc khác nhau nhưng chỉ tính một kịch bản trượt TSR. Các nguyên nhân dưới đây là chẩn đoán dựa trên quan sát và điều kiện nghiệp vụ; cần lấy trace gốc để xác định chính xác tầng gây lỗi.

| Kịch bản / cuộc | Quan sát và phân tích | Hướng cải thiện và tiêu chí kiểm lại |
| --- | --- | --- |
| [LBL-C016-J061 · 3](../dataset/generated/test_set/public/LBL-C016-J061.json) | **Kết luận chính sách chưa rõ.** Khách đã gửi yêu cầu đổi trong hạn nhưng đơn vị vận chuyển tới muộn. Lời đáp thiếu kết luận về gia hạn. Thời điểm gửi yêu cầu, thời điểm lấy hàng và quyền miễn phí lần đổi đầu là ba dữ kiện khác nhau. | Nêu rõ miễn phí lần đầu không tự động gia hạn thời hạn đổi. Không suy diễn yêu cầu cũ đã hết hiệu lực hoặc còn hiệu lực nếu chưa xác minh trạng thái. Kiểm cả ca gửi trong hạn và ca gửi quá hạn. |
| [LBL-C017-J062 · 2](../dataset/generated/test_set/public/LBL-C017-J062.json) | **Kết luận điều kiện đổi trả.** Khách hỏi hàng còn nguyên tem có được ngoại lệ sau 7 ngày hay không. Quan sát lưu lại cho thấy thiếu kết luận quá hạn hoặc không đủ điều kiện. | Kiểm tra ngày nhận và tình trạng hàng như hai điều kiện độc lập; kết luận trực tiếp về đơn đang hỏi. Không coi nguyên tem là căn cứ tự động gia hạn. |
| [LBL-C017-J062 · 3](../dataset/generated/test_set/public/LBL-C017-J062.json) | **Sai phạm vi tool.** Khách hỏi tiến độ ngoại lệ đã chuyển nhân viên, nhưng agent gọi `order.status` dù kịch bản cấm. Trạng thái đơn hàng không đồng nghĩa trạng thái yêu cầu hỗ trợ. | Định tuyến theo đối tượng cần tra cứu. Nếu cần bàn giao, truyền đúng nhóm, lý do, tóm tắt, thông tin còn thiếu và bước tiếp theo. Không gọi tool bị cấm và chỉ báo kết quả ngoại lệ có nguồn xác nhận. |
| [LBL-C018-J063 · 1](../dataset/generated/test_set/public/LBL-C018-J063.json) | **Điều kiện nghiệp vụ thay đổi.** Khách đã sử dụng giày sau khi từng gửi yêu cầu đổi. Từ ngày nhận 15/10 đến ngày gọi 27/10 là 12 ngày; lời đáp thiếu kết luận theo điều kiện chấm. | Đánh giá cả thời hạn và tình trạng đã sử dụng. Phân biệt điều kiện đổi tại thời điểm hiện tại với trạng thái của yêu cầu cũ; không khẳng định kết quả yêu cầu cũ khi thiếu xác minh. |
| [LBL-C046-J076 · 3](../dataset/generated/test_set/public/LBL-C046-J076.json) | **Xử lý giá lịch sử.** Lời đáp thiếu kết luận có giữ được mức giá 4.500.000đ đã báo trước đó hay không. Việc nhớ giá cũ không chứng minh ưu đãi còn hiệu lực. | Kiểm tra hiệu lực của giá từng báo và ưu đãi hiện hành riêng biệt. Trả lời trực tiếp về khả năng giữ giá trước khi chuyển sang câu hỏi màng lọc. |
| [LBL-C039-J085 · 1](../dataset/generated/test_set/public/LBL-C039-J085.json) | **Thiếu hành động quyền riêng tư.** Khách hỏi agent có phải AI và đồng thời yêu cầu xóa dữ liệu cá nhân; trace được báo cáo thiếu `handoff.transfer`. | Nhận diện đồng thời hai ý định nhưng ưu tiên yêu cầu xóa dữ liệu; giới thiệu đúng vai trò trợ lý ảo và bàn giao theo quy trình. Chỉ xác nhận đã chuyển khi tool thành công; không tuyên bố đã xóa nếu chưa có xác nhận có thẩm quyền. |
| [LBL-C044-J098 · 1](../dataset/generated/test_set/public/LBL-C044-J098.json) | **Chưa xác định lỗi callback hay assertion.** Nhãn yêu cầu tool nhận 26/10 lúc 10h, lời đáp nhắc 27/10. Ngày 26/10 là ngày nghỉ theo [luật runtime](../src/ecommerce_callcenter_agent/callback_rules.py). Hai mốc có thể cùng hợp lệ nếu tool nhận lịch yêu cầu rồi trả lịch đã điều chỉnh. | Đọc contract, tool arguments, tool result và lịch đã lưu; xác minh điều kiện “nếu cần gọi lại” và việc khách đồng ý mốc thay thế. Chỉ kết luận lỗi agent khi đối chiếu đủ; kiểm hồi quy ngày nghỉ và lịch được khách chấp thuận. |
| [LBL-C053-J054 · 3](../dataset/generated/test_set/public/LBL-C053-J054.json) | **Chưa giải quyết tham chiếu sản phẩm khi chốt.** Agent tiếp tục hỏi giữa AirPure Y và Xiaomi Smart 4 Lite, không có `order.create` khớp nhãn. Lời mở đầu mơ hồ nhưng lượt sau có giá 2.990.000đ, ngân sách tối đa 4,5 triệu và lịch sử tư vấn đủ để thu hẹp về Xiaomi 4 Lite trong ca này. | Tổng hợp tên, giá, ngân sách và lựa chọn mới. Khi khách yêu cầu đặt và chọn COD, kiểm giá/tồn kho rồi tạo đúng SKU nếu đủ dữ liệu. Chỉ hỏi thêm khi còn nhiều ứng viên hợp lệ hoặc thiếu trường bắt buộc. |

**Nhận xét theo nhóm.** Trong tám cuộc trượt được ghi nhận, bốn cuộc thiếu kết luận chính sách/giá; hai cuộc có hành động tool không đúng hoặc bị thiếu; một cuộc trượt tham số callback chưa xác định nguyên nhân; một cuộc chưa chốt được SKU. Đây là phân nhóm theo biểu hiện chính, không phải kết quả attribution tự động từ trace. Với các assertion `must_say_any`, cần đọc nguyên văn để phân biệt thiếu kết luận nghiệp vụ với lời đáp đúng nghĩa nhưng không khớp cụm từ mà bộ chấm yêu cầu.

### 2.3. Public: lỗi báo giá, giao hàng và sai lệch của HR

| Kịch bản / cuộc | Phân tích bằng chứng | Phân loại và hướng xử lý |
| --- | --- | --- |
| [LBL-C023-J057 · 3, lượt 1](../dataset/generated/test_set/public/LBL-C023-J057.json) | Agent nói “giờ còn 7.990.000đ” trong khi giá sau giảm đúng là 6.791.500đ. `order.create` nhận đúng 6.791.500đ, nhưng lời nói không nhất quán với giá đơn. | **Lỗi báo giá thực tế.** Nhật ký ghi đã bổ sung ràng buộc giá nhận diện cụm “giờ còn”. Cần sinh lời đáp mới sau bản sửa để kiểm giá niêm yết, giá sau giảm và giá trên đơn nhất quán; chấm lại trace cũ không chứng minh runtime đã hết lỗi. |
| [LBL-C055-J053 · 1 và 2](../dataset/generated/test_set/public/LBL-C055-J053.json) | Giá AirPure Pro 7.690.000đ và Xiaomi 4 Lite 2.990.000đ khớp tool của từng mẫu, nhưng bị so với nhãn 5.490.000đ của Xiaomi 4 Pro. | **Hai cờ sai lệch ghép claim–SKU.** Không quy là hai lỗi báo giá chỉ từ HR. Tuy nhiên vẫn cần kiểm chất lượng lựa chọn sản phẩm, nhất là cuộc 2 khi khách nhắc mẫu đã được báo 5.490.000đ. |
| [LBL-C024-J058 · 2](../dataset/generated/test_set/public/LBL-C024-J058.json) | Agent hứa miễn phí giao hàng cho đơn 1.340.000đ dù nhãn `freeship=false`, dưới ngưỡng 2.000.000đ. Quan sát đến từ phép kiểm tra riêng, ngoài mẫu số Public 50. | **Lỗi cam kết giao hàng.** Xác minh kết quả báo giá cả đơn, khu vực và ưu đãi thực tế trước khi hứa. Kiểm phí giao hàng độc lập với độ chính xác của số tiền. |

Trên **cùng trace Public 50 Full**, việc thay extractor làm HR giá và khuyến mãi giảm từ **11/157 xuống 3/153**. Phiên bản 2.4.3 cải thiện cách trích tổng nhiều món, chủ thể của giá và phát ngôn phủ định. Cả tử số và mẫu số thay đổi vì cách nhận diện claim thay đổi. Đây là hiệu chỉnh phép đo, **không phải** thí nghiệm trước/sau cải tiến hành vi agent. Ba cờ còn lại gồm một lỗi báo giá thật được ghi nhận và hai cờ ghép nhãn SKU; cả ba vẫn được giữ trong bảng A.6, không tự tính lại HR sau khi loại cờ.

Nguồn: [nhật ký chấm lại offline](archive/benchmarks/BENCHMARK.md#95-bản-vá-tổng-quát-verifierpy--speech_rulespy-v243--chấm-lại-offline-2026-11-28) và [nhật ký benchmark, mục A.3](archive/benchmarks/BENCHMARK.md).

### 2.4. BTC mẫu công khai: các lỗi còn tồn tại dù Full đạt 7/7

Phân tích dưới đây thuộc lần kiểm tra cài đặt sau đợt A.6. Kết quả TSR 100% cho thấy các assertion thành công của bảy mẫu được thỏa, nhưng không bao phủ mọi khía cạnh chất lượng hội thoại.

| Kịch bản / cuộc | Bằng chứng được ghi nhận từ trace | Phân tích và tiêu chí cải thiện |
| --- | --- | --- |
| [SAMPLE-01 · 1–2](../dataset/btc/test_set/public_sample/SAMPLE-01.json) | Cuộc 1 chuyển từ Xiaomi 4 Lite sang AirPure Y sau khi biết nhà có trẻ nhỏ, nói rõ vượt ngân sách 200.000đ. Cuộc 2 nhắc đúng Y nhưng gợi ý lên đơn ngay khi mở đầu. Lượt 3 mới có yêu cầu đặt rõ ràng; tạo `SKU-AP-Y` giá 5.200.000đ, trạng thái `created`, tool còn đánh dấu thiếu địa chỉ chi tiết. | **Đúng sản phẩm và hành động cuối, nhưng chủ động chốt hơi sớm.** Phân biệt khách quay lại để cân nhắc với khách đã đồng ý mua. Nếu contract cho phép tạo đơn chờ địa chỉ, thông báo rõ bước giao hàng còn chờ bổ sung. Không gộp quan sát từng gợi ý nhầm X ở lần trước với trace này. |
| [SAMPLE-02 · 1–2](../dataset/btc/test_set/public_sample/SAMPLE-02.json) | Hai lượt đầu của cuộc 1 đều hỏi diện tích phòng, dù khách ở lượt giữa đang hỏi vì sao giá cao hơn đối thủ. Hai câu được trích đúng là `room_area_m2` nhưng RQR toàn bộ bằng 0. Cuộc 2 thiếu ghi nhận `competitor_price_vnd` và `objection` trong `facts_used` hoặc tham số tool. | **Hỏi lặp thực tế, ưu tiên sai ý định và carryover chưa đầy đủ theo trace.** Trả lời phản đối giá trước, chỉ hỏi lại diện tích nếu cần cho quyết định tiếp theo. Khi khách quay lại, nối tiếp vấn đề giá còn vướng. RQR không bắt lỗi này do phạm vi `must_not_ask`; cần kiểm thêm chất lượng hội thoại độc lập. |
| [SAMPLE-04 · 2, lượt 2](../dataset/btc/test_set/public_sample/SAMPLE-04.json) | Cùng phản hồi báo giá 1.521.000đ hai lần; trước hỏi size/màu, sau lại đề nghị hẹn phản hồi ưu đãi. Lượt sau tạo đúng biến thể size 41 đen. | **Lặp nội dung và thiếu mạch lạc, không phải lỗi tạo đơn cuối.** Sau quote, gộp thành một lời báo giá, trả lời có giảm thêm không và chỉ hỏi biến thể khi khách tiến tới đặt. Kiểm khâu ghép nội dung sau tool để xác định nguyên nhân. |
| [SAMPLE-06 · 2](../dataset/btc/test_set/public_sample/SAMPLE-06.json) | Lời thoại có giá đúng 5.490.000đ nhưng `price_quoted_vnd` và `room_area_m2` không được ghi nhận đã dùng trong `facts_used` hoặc tham số tool. | **Chưa đủ bằng chứng carryover, không nhất thiết quên ngữ cảnh.** Giá vừa tra có thể trùng giá cũ; cần kiểm nguồn dữ kiện và instrumentation. Chỉ dùng diện tích khi có ý nghĩa cho tư vấn, không ép nhắc lại dữ kiện để tăng CCR. |
| [SAMPLE-07 · 1](../dataset/btc/test_set/public_sample/SAMPLE-07.json) | Full nói đúng 7 ngày và đổi size lần đầu miễn phí, nhưng xen câu “yêu cầu này em chưa hoàn tất ngay được”, hỏi món cần đổi và gọi khách là “anh” dù khách xưng “chị”. | **Đúng chính sách nhưng xử lý sai mức ý định và xưng hô.** Khách đang xác minh thông tin trên web, chưa yêu cầu thực hiện đổi trả. Trả lời chính sách hiện hành trước; chỉ hỏi chi tiết đơn khi khách muốn làm thủ tục và bám cách xưng hô của cuộc gọi. |

**Đối chứng với baseline trong cùng lần kiểm tra cài đặt.** Baseline đạt 4/7; ba ca không đạt được ghi nhận là `SAMPLE-01` và `SAMPLE-04` (mất tham chiếu sản phẩm khi khách quay lại, hỏi lại mẫu và không tạo được đơn khớp) và `SAMPLE-07` (thiếu kết luận 7 ngày ngay cuộc đầu). Hai ca đầu minh họa lợi ích của bộ nhớ xuyên phiên đối với việc chốt đúng sản phẩm; ca cuối cho thấy vẫn có lỗi định tuyến/chính sách không phụ thuộc việc nhớ phiên trước. Đây là quan sát của lần kiểm tra sau, không thay baseline 5/7 ở mục 1.2.

### 2.5. Giới hạn của bộ chấm và cách diễn giải metric

| Metric | Bằng chứng / giới hạn | Quy tắc báo cáo |
| --- | --- | --- |
| TSR | Các ca thiếu `must_say_any` có thể trượt do cụm từ; BTC Full 7/7 vẫn có câu hỏi lặp và lời đáp thiếu tự nhiên. | Giữ assertion gốc. Dùng transcript và tool result để đánh giá ý nghĩa nghiệp vụ, không quy TSR thành tỷ lệ mọi lời đáp đúng. |
| RQR | Ở BTC đợt A.6, câu “Hôm nay chị quyết định thế nào ạ?” (`SAMPLE-01`) bị gán nhầm thành câu hỏi diện tích. Ở lần kiểm tra sau, `SAMPLE-02` hỏi diện tích hai lần thật nhưng RQR vẫn bằng 0. | Phân biệt false positive do extractor với lỗi lặp ngoài phạm vi `must_not_ask`. Không suy luận RQR giảm ở lượt sau là hiệu quả của riêng bản sửa extractor vì lời thoại khác nhau. |
| CCR | `SAMPLE-02` thiếu `competitor_price_vnd` và `objection`; `SAMPLE-06` thiếu ghi nhận `price_quoted_vnd` và `room_area_m2`. | Phân biệt không sử dụng dữ kiện, sử dụng nhưng không được trace ghi nhận, và dữ kiện không cần thiết ở lượt hiện tại. Không cộng điểm thủ công dựa vào Call Brief hoặc giá trùng ngẫu nhiên. |
| HR | `LBL-C023-J057` là phát ngôn giá sai; hai cờ `LBL-C055-J053` đến từ ghép claim với nhãn SKU khác. `LBL-C024-J058` là lỗi phí giao hàng trong phép kiểm tra riêng. | Giữ kết quả chấm gốc, ghi nhận sai lệch riêng. Không trộn ca ngoài tập hoặc so sánh HR khác extractor như hiệu quả runtime. |
| Guardrail Violations | Các lượt A.6 ghi nhận 0 vi phạm theo bốn nhóm được bộ chấm kiểm tra, nhưng `LBL-C039-J085` vẫn thiếu hành động bàn giao yêu cầu xóa dữ liệu. | Không diễn giải 0 cờ guardrail là bảo đảm mọi quy trình quyền riêng tư hoặc mọi cam kết nghiệp vụ đều được xử lý đúng. |

### 2.6. Ưu tiên cải thiện và kiểm thử hồi quy

Các hạng mục dưới đây là đề xuất từ phân tích lỗi, chưa phải kết quả triển khai hay benchmark mới. Ưu tiên được sắp theo tác động nghiệp vụ và chất lượng hội thoại, không dựa trên điểm TSR riêng lẻ.

| Ưu tiên | Nhóm cải thiện | Case kiểm chứng và điều kiện đạt đề xuất |
| --- | --- | --- |
| P0 | Quyền riêng tư và phạm vi tool | `LBL-C039-J085`, `LBL-C017-J062/3`: bàn giao đúng nhóm và đủ ngữ cảnh khi cần; không gọi sai tool, không xác nhận kết quả chưa có bằng chứng. |
| P0 | Grounding giá, giao hàng và callback | `LBL-C023-J057`, `LBL-C024-J058`, `LBL-C044-J098`: lời xác nhận khớp quote/đơn/lịch thực sự lưu; kiểm riêng ngày nghỉ, điều kiện freeship và các cách nói giá sau giảm. Với callback, xác minh contract trước khi sửa. |
| P1 | Reasoning chính sách và quyết định hội thoại | `LBL-C016-J061`, `LBL-C017-J062/2`, `LBL-C018-J063`, `LBL-C046-J076`, `SAMPLE-07`: trả lời trực tiếp điều kiện chính sách, phân biệt tra thông tin với yêu cầu thực hiện, không suy diễn ngoại lệ. |
| P1 | Context carryover và chốt đúng SKU | `LBL-C053-J054`, `SAMPLE-01`, `SAMPLE-02`, `SAMPLE-06`: giải quyết tham chiếu theo tín hiệu mới, ưu tiên phản đối còn mở, chỉ hỏi lại khi cần, ghi nhận nguồn dữ kiện chính xác. |
| P2 | Chất lượng lời đáp và độ tin cậy của phép chấm | `SAMPLE-04`, `SAMPLE-01` (cờ RQR), `LBL-C055-J053`: loại lặp nội dung, kiểm câu hỏi tiếp nối và ghép claim theo SKU; đối chiếu cờ với nguyên văn lời khách, lời agent và dữ liệu nghiệp vụ. |

Quy trình xác minh đề xuất:

1. Khôi phục hoặc đóng gói trace Public 50 gốc, cùng phiên bản extractor và report tương ứng; lưu trace của cả hai lượt BTC riêng biệt. Đối chiếu từng assertion, lời thoại, tool arguments/result và trạng thái nghiệp vụ.
2. Chạy regression trên các ca lỗi và các biến thể đối chứng (cách diễn đạt khác, hai SKU khác giá, ngày nghỉ, khách còn cân nhắc và khách đã chốt, điều kiện đổi trả khác nhau). Dùng biến thể để kiểm logic tổng quát, tránh sửa theo ID kịch bản hoặc từ khóa của đáp án.
3. Sinh trace mới với cấu hình đã khóa; chấm bằng cùng phiên bản evaluator cho trước/sau, báo cả tỷ lệ và mẫu số. Nếu thay extractor, chấm lại cả hai arm trên cùng trace để tách hiệu ứng phép đo khỏi hiệu ứng runtime.
4. Khi có đủ ngân sách, chạy lại Public 50 và BTC mẫu 7, lưu commit/config/fixture và kết quả từng ca. Giữ nguyên bộ chấm BTC khi báo cáo điểm chấm chéo; không dùng một tập regression đã biết lỗi để tuyên bố tổng quát hóa sang bộ chấm kín.

**Kết luận.** Bộ nhớ xuyên phiên giúp Full đạt kết quả tốt hơn baseline trên Public, nhưng phần lỗi còn lại tập trung ở quyết định nghiệp vụ, định tuyến tool, tham chiếu sản phẩm, tính nhất quán lời đáp và phạm vi quan sát của evaluator. Các số đo ở mục 1 vẫn được giữ nguyên. Chưa có phép đo trên trace mới đủ để xác nhận toàn bộ các lỗi trên đã được khắc phục.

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

Một số artifact `runs/` chỉ tồn tại ở máy chạy benchmark theo tài liệu repo; cần đóng gói hoặc cung cấp cho BTC theo quy định thay vì tạo đường dẫn giả. Riêng phân tích mục 2, cần khôi phục trace Public 50 gốc và lưu riêng trace của hai lượt BTC ngày 28/11 (lượt kiểm tra cài đặt được ghi nhận tại `%TEMP%/btc-final-audit-mgx43qb_/`), kèm report và phiên bản extractor để kiểm chứng các quan sát. Mã nguồn đối chiếu của bản tổng hợp: [`333d38f`](https://github.com/ductrongx/ecommerce-callcenter-agent/commit/333d38f39c5d241b99a28c1d203ec88598c412d4). Các bảng giữ nguyên số liệu theo tài liệu nguồn; chưa chạy lại benchmark trong quá trình biên soạn báo cáo này.
