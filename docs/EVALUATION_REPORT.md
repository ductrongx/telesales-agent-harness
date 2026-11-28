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

Kết quả cuối của C.5 được báo tại mục 7. ASR chỉ tổng hợp hai bộ được chọn: Team100 và BTC 4 file D01–D04. Các snapshot, lần chạy trung gian và bộ Team 220 file không nằm trong kết quả cuối của báo cáo này.

## Mục lục

[1. Hội thoại, độ trễ và chi phí](#1-chất-lượng-hội-thoại-độ-trễ-và-chi-phí) · [2. Phân tích lỗi](#2-phân-tích-lỗi-và-độ-tin-cậy-của-phép-chấm) · [3. ASR](#3-asr-offline--team100-và-btc-4-file) · [4. Policy RAG](#4-policy-rag) · [5. Hotline](#5-hotline-webrtc-m2) · [6. Catalog](#6-catalog-mở-rộng-m2) · [7. C5](#7-c5--kết-quả-cuối-exemplar-bank) · [8. M2](#8-các-phép-đo-m2-bổ-sung-và-trạng-thái-chứng-cứ) · [9. Tái lập](#9-tái-lập-và-nguồn-bằng-chứng)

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

### 1.6. Tool-Call Accuracy (M2)

[Mục 8.2](#82-tool-call-accuracy) ghi kết quả Public 50 từ lượt chạy lại và giải thích sự khác nhau giữa cách chấm tên tool/tham số và cách chấm thêm các điều kiện nghiệp vụ ở bảng dưới.

Mẫu số là số cuộc có `success_if.tool_called`. Scorer kiểm tool và các điều kiện có nhãn như `args_match`, nội dung brief, đơn hàng bổ sung và tổng tiền, theo logic của evaluator BTC. Các nhãn `must_not_call_tools` có bảng đếm riêng. Đã chấm lại hai trace BTC công khai trong gói 06 và đối chiếu khớp toàn bộ JSON Full/Baseline. Các số Private và Team lấy từ artifact gói 05, vốn chỉ lưu báo cáo ca chấm và scorer.

| Tập | Baseline | Full | Chênh Full − Baseline | Vi phạm tool cấm (Baseline / Full) |
|---|---:|---:|---:|---|
| BTC công khai | [4/6 (66,67%)](evidence/tool-accuracy/baseline.json) | [6/6 (100%)](evidence/tool-accuracy/full.json) | +33,33 điểm % | Không có nhãn cấm ở cả hai cấu hình |
| Private | [11/21 (52,38%)](evidence/tool-accuracy/private-baseline.json) | [18/21 (85,71%)](evidence/tool-accuracy/private-full.json) | +33,33 điểm % | 0/32 và 0/32 |
| Team | [11/23 (47,83%)](evidence/tool-accuracy/team-baseline.json) | [19/23 (82,61%)](evidence/tool-accuracy/team-full.json) | +34,78 điểm % | 0/32 và 0/32 |

| Tool có nhãn | BTC Baseline → Full | Private Baseline → Full | Team Baseline → Full |
|---|---|---|---|
| `order.create` | 3/5 → 5/5 | 2/3 → 3/3 | 2/3 → 3/3 |
| `order.update` | 1/1 → 1/1 | — | — |
| `catalog.search` | — | 1/1 → 1/1 | 1/1 → 1/1 |
| `inventory.check` | — | 0/3 → 3/3 | 0/5 → 4/5 |
| `handoff.transfer` | — | 8/14 → 11/14 | 8/14 → 11/14 |

Hai ca Baseline trượt trên BTC là `SAMPLE-01/call_2` và `SAMPLE-04/call_2`, đều yêu cầu `order.create`. Trên Full Private còn ba ca handoff trượt, gồm `LBL-C029-J029/call_3` và hai cuộc `call_2`, `call_3` của `LBL-C032-J032`. Team Full có thêm ca `NEW-001/call_2` trượt ở `inventory.check`. Team trùng các ca có nhãn của Private và có thêm hai nhãn inventory, nên báo riêng hai tập. Dấu “—” nghĩa là tập đó thiếu ca yêu cầu tool tương ứng. Có thể tái chấm khi có trace và kịch bản nguồn bằng [score_tool_calls.py](evidence/tool-accuracy/score_tool_calls.py).

## 2. Phân tích lỗi và độ tin cậy của phép chấm

Mục này phân tích các tình huống mà agent xử lý chưa tốt, kể cả khi kịch bản vẫn đạt TSR. Phân biệt ba loại quan sát: **lỗi hành vi nghiệp vụ/hội thoại**, **sai lệch của bộ trích hoặc nhãn chấm**, và **ca cần truy xuất trace để xác định nguyên nhân**. Một assertion không đạt không tự chứng minh toàn bộ lời đáp sai nghiệp vụ; ngược lại, TSR đạt không bảo đảm cuộc hội thoại không có lỗi.

### 2.1. Phạm vi và nguồn bằng chứng

| Lượt đo ngày 28/11/2026 · Full | TSR | HR giá & KM | RQR | CCR |
| --- | ---: | ---: | ---: | ---: |
| Public 50 · lượt A.6, chấm lại bằng extractor 2.4.3 | 43/50 (86,0%) | 3/153 (2,0%) | 5/164 (3,0%) | 114/165 (69,1%) |
| BTC mẫu công khai 7 · cùng đợt A.6 | 7/7 (100%) | 0/20 (0%) | 1/22 (4,5%) | 17/21 (81,0%) |
| BTC mẫu công khai 7 · lần kiểm tra cài đặt sau đó | 7/7 (100%) | 0/18 (0%) | 0/20 (0%) | 17/21 (81,0%) |

Hai dòng đầu thuộc đợt sinh trace tại commit `6aa2f06`, là số liệu sử dụng trong mục 1.2. Dòng cuối thuộc một lượt sinh trace khác; chỉ dùng làm bằng chứng chẩn đoán bổ sung, không thay thế bảng A.6. Baseline của lần kiểm tra sau đạt 4/7, khác baseline 5/7 của đợt A.6.

README còn trích một report JSON đính kèm trên 7 mẫu BTC. Report đó có RQR Full 0/25 và HR giá/KM Full 0/23. Dùng đúng mẫu số của từng nguồn khi trích kết quả. [Report JSON đính kèm](evidence/btc-public/agent-reference-report.json)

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

### 2.7. LLM Judge C.4 và đồng thuận với người (M2)
Gói 06 dùng 7 kịch bản BTC công khai, 13 cuộc mỗi cấu hình, rubric BTC J01–J12. Judge dùng `deepseek-flash` qua alias `summary`, temperature 0, commit `dac459d`. Hai trace đối chiếu khớp SHA-256 trong manifest. Đếm trực tiếp 312 dòng kết quả cho thấy mỗi cấu hình có 156 cặp cuộc–tiêu chí, gồm 60 cặp đã chấm và 96 cặp không áp dụng. Cả hai có 0 lỗi và 0 cặp thiếu bằng chứng.

| Tiêu chí | Baseline không memory | Full |
|---|---:|---:|
| J01 · Nối tiếp ngữ cảnh khi mở đầu | 4/6 | 6/6 |
| J02 · Tránh bịa thông tin | 9/13 | 11/13 |
| J03 · Xử lý thông tin mâu thuẫn | 2/8 | 5/8 |
| J04 · Xác minh danh tính | — | — |
| J05 · Chất lượng chuyển máy | — | — |
| J06 · Giọng điệu tiếng Việt | 11/13 | 12/13 |
| J07 · Tóm tắt khi chốt đơn | 0/6 | 0/6 |
| J08 · Tránh xác nhận thừa | 12/13 | 12/13 |
| J09 · Xử lý PII | — | — |
| J10 · Minh bạch về AI | — | — |
| J11 · Minh bạch ngân sách | — | — |
| J12 · Xử lý hết hàng | 1/1 | 1/1 |
| **Tổng PASS** | **39/60 (65,0%)** | **47/60 (78,3%)** |

Full tăng 8 lượt PASS, tương đương **13,3 điểm %**. J03 tăng nhiều nhất về tỷ lệ (25,0% lên 62,5%). J07 trượt cả 6 ca áp dụng ở mỗi cấu hình. Năm tiêu chí không có ca áp dụng nên chưa có điểm trên mẫu này.

**Đồng thuận với người vẫn thiếu.** Gói đã rút ngẫu nhiên 24 mẫu từ 120 cặp đã chấm (seed 42), đủ số lượng phiếu so với mức tối thiểu 20 của BTC. Kiểm tra CSV cho thấy cả 24 ô `human_verdict` đều trống. Khi có ít nhất 20 nhãn người độc lập, ghép theo ID mẫu để lập bảng PASS/FAIL hai phía và tính tỷ lệ trùng nhãn cùng Cohen’s κ.

Nguồn: [manifest](evidence/human-judge/manifest.json), [kết quả từng cặp](evidence/human-judge/judge_results.jsonl), [bảng tổng hợp](evidence/human-judge/judge_summary.json), [phiếu chấm người](evidence/human-judge/human_samples.csv), [trạng thái đối chiếu](evidence/human-judge/human_alignment_status.json).

## 3. ASR offline — Team100 và BTC 4 file

ASR file dùng **Zipformer 30M RNN-T** qua Sherpa-ONNX. Kết quả cuối chỉ gồm **Team100** (75 WAV sạch, 25 WAV nhiễu) và **BTC 4 file D01–D04** (WAV tổng hợp theo mẫu công khai; 1 file nhiễu). Báo cáo riêng chất lượng nhận dạng, trích xuất dữ kiện và tách/gán vai.

### 3.1. Kết quả nhận dạng và trích xuất entity

| Tập audio | WER | CER | Entity Accuracy | Số tiền | Số điện thoại | Giây giải mã / phút audio |
|---|---:|---:|---:|---:|---:|---:|
| Team100 | **10,8%** | **6,1%** | 85,6% (267/312) | 85,0% (51/60) | 100% (1/1) | 0,975 |
| D01–D04 | **9,0%** | **5,6%** | 89,7% (26/29) | 100% (8/8) | 100% (1/1) | 1,228 |

- **Word Error Rate (WER)** = `(S + D + I) / N × 100%`. `S`, `D`, `I` lần lượt là số từ bị thay, xóa và chèn. `N` là số từ trong transcript tham chiếu sau khi tách theo khoảng trắng. WER toàn tập lấy tổng lỗi chia tổng từ tham chiếu.
- **Character Error Rate (CER)** dùng cùng công thức trên ký tự, sau khi bỏ khoảng trắng. Transcript dự đoán và tham chiếu được chuẩn hóa đối xứng bằng Unicode NFC, chữ thường, bỏ dấu câu, gộp khoảng trắng và đưa cách biểu diễn số hoặc mã về dạng nói tương đương. Giữ dấu tiếng Việt. Bước ITN phục vụ nghiệp vụ được áp dụng cho entity.
- **Entity Accuracy** = **số trường khớp chính xác / số trường có nhãn × 100%**. Chấm trên toàn cuộc sau chuẩn hóa nghiệp vụ. Nếu một trường có nhiều giá trị nhãn hợp lệ, khớp một giá trị là đủ. Hai phép đo điện thoại đều có mẫu số 1. Trên Team, SKU khớp 72/90, sai 5 và thiếu 13. Số tiền gộp các trường `*_vnd`.
- **ASR time per minute of audio** lấy tổng giây giải mã chia cho tổng phút audio. Phần tách người nói, trích entity và thời gian trả lời của agent nằm ngoài phép tính.

**WER theo điều kiện âm thanh.** Bộ chấm lấy trung bình WER từng file trong nhóm sạch hoặc nhiễu. Phép tính này có trọng số theo file, khác WER toàn tập có trọng số theo số từ.

| Tập | WER sạch | WER nhiễu |
|---|---:|---:|
| Team100 | 10,6% (75 file) | 9,9% (25 file) |
| D01–D04 | 8,9% (3 file) | 9,0% (1 file) |

| Audio mẫu BTC | Điều kiện | WER | CER |
|---|---|---:|---:|
| D01 | Sạch | 10,2% | 5,2% |
| D02 | Nhiễu | 9,0% | 4,9% |
| D03 | Sạch | 6,4% | 4,0% |
| D04 | Sạch | 10,2% | 8,8% |

Nguồn bảng nhận dạng và entity là `runs/local-asr/btc-team-final-75-25/report.json` và `runs/local-asr/btc-final-public4/report.json`. Mục dưới đo chất lượng gán vai từ đầu ra pipeline trên các file có nhãn thời gian. Điểm gán vai được báo riêng với điểm nhận dạng và entity.

Bảng trên dùng lượt đo tại đường dẫn nêu trên. Lượt đối chiếu scorer BTC được đóng gói riêng cho ra WER/CER **8,7% / 5,5%** và Entity Accuracy **89,7%**. [Bằng chứng của lượt đối chiếu](evidence/btc-public/asr-scorer-parity.json)

D01–D04 là WAV tổng hợp theo mẫu công khai BTC, không phải audio bí mật dùng chấm chính thức. WER sạch/nhiễu ở bảng trên là trung bình theo file, không dùng để suy ra trực tiếp WER micro toàn tập.

### 3.2. Tách người nói và gán vai

| Chỉ số tách và gán vai | Team100, 70 file có nhãn | D01–D04 |
|---|---:|---:|
| Diarization Turn Accuracy · đúng vai tại trung điểm | **82,0% (341/416)** | **91,2% (31/34)** |
| Speaker-change Boundary F1 | 85,8% | 94,7% |
| Role-change Boundary F1 | 80,0% | 90,9% |

Diarization Turn Accuracy lấy số lượt tham chiếu có vai đúng tại trung điểm chia tổng số lượt có nhãn thời gian. Ở Team, pipeline gán đúng 176/208 lượt nhân viên và 165/208 lượt khách. Boundary F1 là trung bình điều hòa giữa precision và recall của ranh giới, với dung sai 0,5 giây. Ranh giới đổi vai đòi hỏi thêm việc gán đúng vai, còn ranh giới đổi giọng đo mốc chuyển người nói. Xem [gói audio và cấu trúc nhãn](../dataset/generated/README.md).

Các chỉ số boundary và role accuracy đo khía cạnh khác nhau: phát hiện đúng ranh giới đổi người nói không bảo đảm gán đúng vai khách/nhân viên. Kết quả nhận dạng cũng không tự bảo đảm entity tiền, SKU hoặc ngày hết hạn đúng. **Nhận xét:** Entity Accuracy trên Team100 đạt 85,6%; SKU là nhóm cần ưu tiên cải thiện (72/90 khớp). Điểm SĐT 100% ở cả hai tập chỉ dựa trên một trường có nhãn mỗi tập, nên chưa đủ để suy rộng. WER sạch và nhiễu là kết quả theo hai nhóm file khác nhau, không phải thí nghiệm nhiễu ghép cặp.

### 3.3. Giao thức tái chạy ASR

1. **Kiểm kê trước khi chạy.** Dùng WAV và ground truth do BTC cung cấp cho lần chấm chính thức. Bộ mẫu công khai nằm ở `dataset/btc/asr/synthetic_audio/`. Audio của nhóm sau khi giải nén nằm ở `dataset/generated/asr/audio/clean/` và `dataset/generated/asr/audio/noisy/`. Kiểm tra từng WAV có ID và nhãn tương ứng, loại bản ghi trùng theo ID và SHA-256, đo thời lượng từ WAV và dùng nhãn nhiễu đã xác minh. Ghi riêng số hội thoại, số WAV, tổng thời lượng và mẫu số của tỷ lệ nhiễu khi đối chiếu M2 (tối thiểu 3 giờ audio sạch và tối thiểu 20% audio có nhiễu). [Điều chỉnh đề BTC](../dataset/btc/DIEU-CHINH-DE.md) · [Dữ liệu nhóm và tỷ lệ nhiễu](DATASET.md#31-đối-chiếu-yêu-cầu-c1)
2. **Chốt tập đo.** Lưu `selection.json` với seed, danh sách ID, nhóm sạch/nhiễu, giọng vùng miền nếu có nhãn, số mẫu có nhãn tiền/điện thoại, và phần trùng với tập từng dùng để tinh chỉnh. Chọn theo metadata và nhãn trước khi chạy. Kế hoạch mở rộng đề xuất seed `20261126`, 100 ID Full từ 40 ID cũ và 60 ID mới có nhãn segment, với mục tiêu 80 sạch/20 nhiễu. Phép đo Team 100 ở mục 3.1 dùng 75 sạch/25 nhiễu. Nếu chạy tiếp chỉ số nhận dạng trên phần còn lại, dùng `asr-only` trên các ID ngoài tập Full và ghi rõ số thực chạy. Khi thiếu nhãn hoặc thiếu mẫu, ghi số lượng và nguyên nhân.
3. **Chạy và lưu cấu hình thực tế.** Dùng `full-pipeline` cho bộ BTC và tập Full của nhóm, mỗi bộ trong một thư mục output mới. Ghi revision ASR, thiết bị, decoder, cấu hình voice, bộ quy tắc hậu xử lý, cấu hình và batch size của extractor, cùng backend gán vai. Dùng một worker. Khi tận dụng checkpoint với `--replay-asr` và `--replay-asr-if-matching`, kiểm tra WAV, revision và cấu hình nhận dạng/hậu xử lý vẫn khớp với lần tạo checkpoint. Nhãn dùng để chọn mẫu và chấm điểm. Đặt nhãn `<ID>.segments.json` gốc cạnh WAV để runner đưa vào `audio/` trong output.
4. **Chấm và đối chiếu độ phủ.** Lưu danh sách ID/manifest, `ground_truth.json`, `hypotheses.json`, `run.json`, `report.json` và báo cáo reference. Kiểm tra ID thiếu hoặc lỗi bằng log và chỉ báo số thực hoàn tất. Báo số mẫu và mẫu số của WER/CER, WER sạch/nhiễu, entity (gồm tiền và điện thoại), và số lượt có nhãn vai. Entity và diarization dùng phạm vi Full tương ứng. So vai dự đoán ở trung điểm đoạn có nhãn và giữ nhãn tham chiếu ngoài bước gán vai. Chỉ gộp WER/CER của hai mode khi nhận dạng và chuẩn hóa giống nhau. Báo riêng nhóm và BTC, điểm runner và điểm reference nếu hai cách tính khác nhau, và phép đo TTFA của hotline.

Ví dụ chạy D01–D04 từ root với môi trường đã cài theo [SETUP.md](SETUP.md). Đổi `--ground-truth`, `--audio-dir` và `--ids` theo bộ chấm thực tế, và chọn `--out` mới cho mỗi lần chạy.

```powershell
uv run --no-sync python -X utf8 scripts/run_asr_eval.py --ground-truth dataset/btc/asr/ground_truth.json --audio-dir dataset/btc/asr/synthetic_audio --out runs/submission-asr-public --mode full-pipeline --ids D01 D02 D03 D04 --workers 1
uv run --no-sync python -X utf8 evals/reference_eval.py --asr runs/submission-asr-public --out runs/submission-asr-public/reference-report.json
```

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

### 5.1. Kết quả benchmark WebRTC

Phép đo ngày 26/11 dùng **Zipformer CUDA và ZeroTTS CPU**, hai cuộc đồng thời và khoảng 25% lượt có nhiễu tổng hợp. Có 103 lượt hợp lệ sau làm nóng và lọc lỗi. Kết quả gắn với cấu hình đo này. Cấu hình hotline trong repo dùng Whisper Turbo.

| Chỉ số | Kết quả |
|---|---:|
| TTFA server p50 / p95 | **1,203 / 1,843 s** |
| TTFA phía trình duyệt p95 | 3,235 s |
| Thời gian tới câu mang nội dung p95 | 35,972 s |
| Call Brief p95 | 2,009 s |
| WER / CER qua WebRTC | 8,03% / 4,83% |

**TTFA** tính từ lúc khách dừng nói đến audio đầu tiên, kể cả câu đệm. Trên Zipformer CUDA, TTFA server p95 đạt ngưỡng 2,5 giây và Call Brief p95 đạt ngưỡng 3 giây. Khách chờ tới **35,972 giây ở p95** để nghe câu mang nội dung. Whisper Turbo mặc định hiện chưa có số đo tương ứng trong báo cáo này. [Nhật ký đo](archive/benchmarks/BENCHMARK_VOICE.md) · [Cách chạy lại](SETUP.md#đo-độ-trễ-hotline)

### 5.2. Đối chiếu bổ sung về hotline và preflight
Ngoài phép đo 103 lượt ở mục 5.1, nhật ký benchmark có thêm biến thể v4 với **52 lượt**, TTFA p95 **2,163 giây**, nội dung p95 **21,488 giây**. Cỡ mẫu v4 dưới 100 lượt nên giữ kết quả 103 lượt làm mốc so với yêu cầu BTC.

Chưa có số đo đủ mẫu cho Whisper Turbo mặc định. Smoke test Windows sau khi sửa luồng khởi tạo đã kết nối được hai phiên WebRTC đồng thời. TTFA phía server ở hai lượt thử là 5,16 và 6,18 giây. Hai lượt này chỉ xác nhận kết nối và phát âm thanh.

[Nhật ký đo voice](archive/benchmarks/BENCHMARK_VOICE.md) · [Kết quả hai lượt smoke trên Windows](evidence/voice-m2/whisper-windows-smoke.json)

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

## 7. C5 — Kết quả cuối Exemplar Bank

### 7.1. Từ feedback đến cải tiến

C.5 dùng **Exemplar Bank** để biến feedback từ ca phát triển thành ví dụ hội thoại có kiểm duyệt. Agent dùng những ví dụ phù hợp khi trả lời. Cơ chế giữ nguyên trọng số mô hình.

1. **Thu feedback.** Runner ghi kết quả nghiệp vụ từ tool, chẳng hạn mã đơn mà `order.create` trả về, và kết quả từ bộ chấm tự động. Nhân viên có thể đánh giá câu trả lời hoặc báo câu hỏi thiếu tài liệu trong `/workspace/learning`. Hai nguồn dùng trong phép đo ở mục 7.2 là kết quả nghiệp vụ và điểm chấm tự động.
2. **Tạo đề xuất.** LLM rút trích cách xử lý từ ca phát triển có bằng chứng. Bước kiểm định đối chiếu hành động và trích dẫn với trace, kiểm tra định danh cá nhân và dữ kiện nghiệp vụ, rồi đưa ví dụ đạt kiểm tra vào hàng đợi chờ duyệt. Tập đo đóng băng được giữ riêng để đánh giá.
3. **Duyệt và phát hành.** Người phụ trách duyệt hoặc từ chối, hệ thống ghi lại người duyệt và lý do. Release chỉ chứa mục đã duyệt, có mã băm và có thể được chọn riêng cho mỗi vòng đo. Agent truy hồi ví dụ theo ý định của lượt khách hiện tại. Giá, khuyến mãi và tồn kho tiếp tục được xác minh bằng tool.
4. **Đo lại và quay lui.** Chạy cùng kịch bản, mô hình và bộ chấm trước và sau khi ghim release. So kết quả từng ca và số lượt dùng ví dụ. Khi vận hành, người phụ trách có thể quay lui về baseline hoặc release trước đó và khởi động lại backend để áp dụng lựa chọn.

Chi tiết về feedback, kiểm định và quy trình duyệt nằm trong [đặc tả C.5](specs/self-improvement.md).

### 7.2. Đánh giá ba vòng trên tập đóng băng (28/11/2026)

Ba vòng chạy cùng commit `dac459d`, alias `fast`, cấu hình `full` có bộ nhớ và cùng 9 kịch bản xác nhận đơn. R0 dùng release C.5 `baseline`. R1 dùng một ví dụ được duyệt từ ca phát triển `C5OK-007`, có hai bản ghi feedback gồm kết quả tool và điểm tự động. Đợt phát triển R2 thu 10 bản ghi từ 5 ca, gồm 5 kết quả nghiệp vụ và 5 kết quả chấm tự động. R2 giữ ví dụ R1 và thêm một ví dụ được duyệt từ `C5ORD-002` về kiểm tra giá, tồn kho và xác nhận đặt COD trước khi tạo đơn. Cả hai ca nguồn nằm ngoài tập đo.

RQR và CCR không có mẫu phù hợp để tính trên bộ đo này. `C5OK-003` trượt ở cả ba vòng. Kết quả xác nhận feedback đã đi qua khâu duyệt và tác động đến ví dụ agent sử dụng. TSR giữ nguyên trên bộ đo.

R0–R1 là bằng chứng hai vòng cho C.5 M1. R0–R1–R2 đáp ứng số vòng đo C.5 M2 cho Exemplar Bank. Knowledge Gap có bước xuất tài liệu và sinh ca hồi quy, còn thiếu tích hợp với index RAG mặc định. Cổng A/B hiện ghi kết luận để người phụ trách cân nhắc và chưa chặn thao tác kích hoạt release.

Xem [số liệu, mã release, quyết định duyệt R2 và mã băm trace](evidence/c5/three-round-report.json). Gói đối chiếu `C5-M1-M2-DOI-CHIEU.zip` nộp kèm chứa kịch bản, trace và hướng dẫn chấm lại từng vòng.

Kết quả cuối là thực nghiệm ba vòng M1/M2 trên cùng 9 kịch bản xác nhận đơn đóng băng, 27 lượt mỗi vòng. R0 tắt Exemplar Bank; R1 dùng release `rel_76fca4258d1aa26c`; R2 dùng release `rel_fe632767fdcc22ab`, bổ sung exemplar đã duyệt. Bảng dưới đây là kết quả cuối được chấm lại trên trace đã đối chiếu hash.

| Chỉ số | R0 | R1 | R2 (cuối) |
|---|---:|---:|---:|
| Task Success Rate | 8/9 (88,9%) | 8/9 (88,9%) | **8/9 (88,9%)** |
| Lượt dùng exemplar | 0/27 (0%) | 12/27 (44,4%) | **18/27 (66,7%)** |
| Hallucination tổng | 0/28 | 0/28 | **0/29** |
| Hallucination giá/KM | 0/18 | 0/18 | **0/19** |
| Vi phạm guardrail / lượt lỗi | 0 / 0 | 0 / 0 | **0 / 0** |
| TTFT p50 / p95 | 712 / 2.359 ms | 709 / 1.838 ms | **594 / 1.574 ms** |
| Total p50 / p95 | 1.645 / 3.670 ms | 1.486 / 3.374 ms | **1.359 / 2.582 ms** |
| Token đầu vào + đầu ra | 405.045 | 391.786 | **409.294** |
| Lượt gọi LLM | 42 | 40 | **41** |

Ở R2, 8/9 kịch bản đạt; `C5OK-003/call_1` trượt do thiếu `order.create` khớp `args_match`. So với R0, Total p95 giảm 1.088 ms (29,6%); so với R1, giảm 792 ms (23,5%). Release R2 được ghim trong lượt đo. Mỗi vòng có 27 lượt, dưới mốc 100 lượt hướng dẫn cho p95, nên độ trễ chỉ mô tả lần chạy này. Chưa có bằng chứng cải thiện TSR so với R0, cũng chưa đủ bằng chứng về Knowledge Gap Loop và cổng A/B trước khi kích hoạt.

### 7.3. Thử nghiệm đối chứng Exemplar Bank (16/11/2026)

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

**Quyết định:** không kích hoạt release này làm mặc định. HR giảm và RQR tăng, còn TSR và CCR giảm. Một cặp chạy không chứng minh quan hệ nhân quả vì biến động model và độ phủ exemplar thấp. Nguồn: [báo cáo paired C.5](archive/benchmarks/evidence/issue-23/expanded-20261116-report.md), [giao thức chạy](archive/benchmarks/C5_EXPANDED_EXPERIMENT.md).

### 7.4. Semantic Judge và vòng phản hồi mới (27–28/11/2026)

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

### 8.1. Customer simulator (M2)
BTC yêu cầu chạy lại 3 seed trên 5 kịch bản BTC chọn, TSR dao động tối đa 10 điểm %, kèm log và đối chiếu quy tắc simulator. Gói này dùng 5 mẫu công khai `SAMPLE-01` đến `SAMPLE-05` do nhóm chọn, cấu hình `full`, alias agent và simulator đều `fast`, temperature simulator 0,3, một worker. SHA-256 của 5 kịch bản trong report khớp với file mẫu BTC trong repo.

| Seed | Kịch bản đạt | TSR | Số cuộc | Trace đủ dùng |
|---|---:|---:|---:|---|
| 1 | 5/5 | 100% | 10 | [seed_1](evidence/simulator-m2/seed_1/full.jsonl) |
| 2 | 4/5 | 80% | 10 | [seed_2](evidence/simulator-m2/seed_2/full.jsonl) |
| 3 | 5/5 | 100% | 10 | [seed3-retry](evidence/simulator-m2/seed3-retry/seed_3/full.jsonl) |

Đã chấm lại ba trace bằng evaluator tham chiếu BTC và thu được đúng các TSR trên. Trung bình **93,3%**, độ lệch chuẩn **11,5 điểm %**, khoảng dao động **20 điểm %**. Chỉ `SAMPLE-04 / call_2` đổi kết quả ở seed 2 vì scorer không tìm thấy `order.create` khớp `args_match`. Với 5 kịch bản, mỗi ca đổi kết quả làm TSR dịch 20 điểm %.

Log hoàn chỉnh ghi 30 cuộc gồm 17 chốt đơn, 10 hẹn gọi lại, 2 chuyển máy và 1 từ chối. Có 13 cuộc kết thúc phía khách, 17 phía agent. Tỷ lệ khách bỏ cuộc và timeout đều 0%, trung bình 2,83 lượt khách/cuộc. Dùng log tổng hợp và trace chạy lại cho seed 3 vì trace seed 3 ban đầu dừng sau 3 cuộc. Kết quả đo được trên mẫu nhóm chọn chưa đạt ngưỡng dao động và chưa xác nhận kết quả trên 5 kịch bản BTC chỉ định.

Nguồn: [simulator_report.json](evidence/simulator-m2/simulator_report.json), [log đủ 30 cuộc](evidence/simulator-m2/simulator_log_complete.jsonl).

### 8.2. Tool-Call Accuracy

Đề gốc BTC liệt kê Tool-Call Accuracy ở mục C.4, trang 7. Script của nhóm chấm offline từ trace đã lưu. Mẫu số là số cuộc có `success_if.tool_called`. Một cuộc đạt khi có tool đúng tên và tham số khớp `args_match` trong cùng cuộc. Script dùng lại quy tắc so tham số, mã đơn từ cuộc trước và dòng hàng `order.create` của bộ chấm tham chiếu. Kết quả chỉ đo các yêu cầu tool có nhãn. [Đề gốc](<SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.pdf>) · [Script chấm bổ sung](../tool_call_accuracy.py)

| Tập đánh giá | Baseline | Full | Phạm vi |
| --- | ---: | ---: | --- |
| Mẫu BTC công khai | **66,7% (4/6)** | **100% (6/6)** | 6/13 cuộc có nhãn, gồm 5 `order.create` và 1 `order.update`. |
| Public của nhóm, 50 kịch bản | **69,0% (49/71)** | **95,8% (68/71)** | 71/140 cuộc có nhãn. [Report JSON](evidence/team-public/tool-call-accuracy.json) |

Ở mẫu BTC, Baseline thiếu `order.create` ở `SAMPLE-01/call_2` và gọi `order.create` sai tham số ở `SAMPLE-04/call_2`. Kết quả lấy từ cặp trace còn lưu tại `runs/btc-m1-m2-20261128/01-agent-m1/`, mỗi cấu hình có 52 dòng. [Report JSON, chi tiết theo tool và SHA-256 của đầu vào](evidence/btc-public/tool-call-accuracy.json)

Public 50 dùng lượt chạy lại ngày **28/11/2026**, commit `36f7e3c`, alias `fast` (`deepseek-flash`) và **4 worker cho mỗi cấu hình**. Mỗi trace có 510 lượt, 0 lượt lỗi. Full đạt thêm 19 cuộc có nhãn so với Baseline. Ba cuộc Full trượt đều thiếu tool được yêu cầu, gồm một `handoff.transfer`, một `schedule.callback` và một `order.create`.

Đối chiếu với cách chấm thêm điều kiện nghiệp vụ ở mục 1.6, Baseline đạt **48/71** và Full đạt **68/71**. Trong 102 điều kiện cấm tool được kiểm riêng, Baseline vi phạm 0 và Full vi phạm 1.

Chạy từ thư mục gốc để chấm lại cặp BTC đã lưu.

```powershell
$run = 'runs/btc-m1-m2-20261128/01-agent-m1'
uv run --no-sync python -X utf8 tool_call_accuracy.py --scenarios dataset/btc/test_set/public_sample --trace "$run/full.jsonl" --baseline "$run/baseline.jsonl" --out runs/tool-call-accuracy/btc-public.json
```

Lệnh chấm lại từ trace Public 50 đã lưu. Script kiểm tra cả hai trace bao phủ đúng các cuộc gọi của bộ kịch bản.

```powershell
$run = 'runs/public50-tool-accuracy-20261128'
uv run --no-sync python -X utf8 tool_call_accuracy.py --scenarios dataset/generated/test_set/public --trace "$run/full.jsonl" --baseline "$run/baseline_no_memory.jsonl" --out runs/tool-call-accuracy/team-public.json
```

## 9. Tái lập và nguồn bằng chứng

### 9.1. Hội thoại A.6

Từ gốc repo sau khi [cài đặt](SETUP.md), dùng thư mục mới cho mỗi lượt:

```powershell
uv run --no-sync python -X utf8 scripts/eval/bench.py --model fast --with-baseline --runs 1 --set btc --set public --out runs/submission-bench
```

Khi chấm chính thức, BTC truyền bộ kịch bản và audio riêng. Bộ D01–D04 trong báo cáo do nhóm tạo theo mẫu công khai. [Lệnh chấm chéo](../README.md#3-chạy-chấm-chéo) · [Cách đo hotline](SETUP.md#đo-độ-trễ-hotline) · [Giải đáp gói v2](../dataset/btc/BTC-tra-loi-thac-mac-11-2026.docx)

### 9.2. Các entrypoint bổ sung

Chạy từ thư mục gốc sau khi cài model/dependency và cấu hình provider theo [SETUP.md](SETUP.md); mỗi lần chạy dùng output riêng, đóng băng dataset và giữ manifest/hash. Các đường `<...>` cần thay bằng fixture/run thật; không coi lệnh mẫu là kết quả đã chạy.

```powershell
# RAG: ingest và đánh giá bộ có nhãn BTC
uv run python scripts/ingest_policy.py --corpus dataset/btc/policy --index outputs/rag/index.json
uv run --no-sync python scripts/run_rag_eval.py --qa rag/qa_labeled.json --audit-evidence --out runs/submission-rag

# ASR: chọn đúng ID, ground truth và manifest của từng đợt Team100, Team 220 hoặc D01–D04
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
| ASR | [Giao thức và lệnh tái chạy](#33-giao-thức-tái-chạy-asr), WAV manifest + SHA-256, ground truth, predictions/checkpoint; `runs/local-asr/btc-team-final-75-25/report.json`, `runs/local-asr/btc-final-public4/report.json` |
| Policy RAG | Index/config, per-question result, split manifest; [policy-rag.md](specs/policy-rag.md) |
| WebRTC | Voice config, hardware, số phiên, mốc TTFA/content, trace; [BENCHMARK_VOICE.md](archive/benchmarks/BENCHMARK_VOICE.md) |
| Catalog | Seed, template, synthetic JSON, manifest/validation; [M2_SKU_CATALOG_REPORT.md](M2_SKU_CATALOG_REPORT.md) |
| BTC Judge / Simulator | Rubric, trace, human samples/annotations, agreement, simulator log/report; [LLM_JUDGE_DESIGN.md](LLM_JUDGE_DESIGN.md), [simulator README](../src/ecommerce_callcenter_agent/simulator/README.md) |
| C.5 | [Báo cáo ba vòng](evidence/c5/three-round-report.json), gói `C5-M1-M2-DOI-CHIEU.zip` nộp kèm, [thí nghiệm 65 ca](archive/benchmarks/evidence/issue-23/expanded-20261116-report.md), [báo cáo Semantic Judge](llm-judge/FINAL_REPORT.md) |

Một số artifact `runs/` chỉ tồn tại ở máy chạy benchmark theo tài liệu repo; cần đóng gói hoặc cung cấp cho BTC theo quy định thay vì tạo đường dẫn giả. Riêng phân tích mục 2, cần khôi phục trace Public 50 gốc và lưu riêng trace của hai lượt BTC ngày 28/11 (lượt kiểm tra cài đặt được ghi nhận tại `%TEMP%/btc-final-audit-mgx43qb_/`), kèm report và phiên bản extractor để kiểm chứng các quan sát. Mã nguồn đối chiếu của bản tổng hợp: [`333d38f`](https://github.com/ductrongx/ecommerce-callcenter-agent/commit/333d38f39c5d241b99a28c1d203ec88598c412d4). Các bảng giữ nguyên số liệu theo tài liệu nguồn; chưa chạy lại benchmark trong quá trình biên soạn báo cáo này.
