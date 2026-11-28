# Đề xuất: thu gọn ngữ cảnh và tăng cache để giảm chi phí, độ trễ

Ngày: 2026-11-22. Model đo: `deepseek-flash`. Chi phí: theo bảng giá LiteLLM (hoá đơn DeepSeek thật thường khoảng 1/2).

## Hiện trạng (bộ public, 50 kịch bản, 510 lượt)

| Mỗi lượt khách | Giá trị |
|---|---:|
| Số lần gọi model | 2,2 (1,49 lượt chính + 0,73 trích xuất) |
| Token gửi đi | khoảng 25.600 |
| Tỷ lệ cache | 80% |
| Token không được cache | khoảng 5.100 (chiếm 74% chi phí) |
| Token nhận về | khoảng 340 |
| Chi phí | 0,0021 USD |
| TTFT p50 / p95, lượt 1 vòng | 0,87 / 1,36 s |
| TTFT p50 / p95, lượt ≥2 vòng | 1,99 / 3,89 s |

Thành phần của một lần gọi lượt chính (đo trên BTC): prompt hệ thống 38%, mô tả tool 29%, khối dữ liệu 18%, kết quả tool 8%, lịch sử 4%, ghi chú lượt 3%.

## Việc sẽ làm

| # | Việc | Trạng thái |
|---|---|---|
| 1 | Bỏ sổ sách nội bộ khỏi khối dữ liệu: đường dẫn file, danh sách nguồn trùng, ngân sách token, turn id; thông tin định danh trùng; kết quả retrieval trùng; báo giá cũ ghi trùng | Đã làm |
| 2 | Vòng 2 nối tool call và kết quả tool vào cuối nội dung vòng 1, thay vì ghép lại từ đầu, để phần đầu được cache | Đã làm (`continue_request`, phần dữ liệu thay đổi gửi sau kết quả tool) |
| 3 | Rút gọn kết quả trả về của trích xuất (khoá ngắn, bỏ trường rỗng) | Hoãn: phải đổi hợp đồng JSON đã kiểm chặt (mọi trường bắt buộc), tiết kiệm khoảng 0,1 USD trên lần chạy bàn giao |
| 4 | Chính sách và tóm tắt cuộc gọi chỉ gửi một lần khi có thay đổi, không gửi lại mỗi lượt | Hoãn: phải đổi cấu trúc lịch sử đang lưu; với `gpt-4o-mini` (cache rẻ 50%) chỉ tiết kiệm khoảng 0,1 USD |
| 5 | Khi chạy OpenAI: gửi `prompt_cache_key` theo mã cuộc gọi | Đã làm (khoá là hash của session, không lộ mã phiên) |
| 6 | Chạy lại BTC, so sánh với kết quả trước | Đã làm, xem mục "Kết quả đo trên BTC" |

## Kết quả đo trên BTC (DeepSeek, 7 kịch bản, 52 lượt, 1 worker)

| | Trước | Sau bước 1, 2, 5, E, F, G | Sau thêm C, D, H, I |
|---|---:|---:|---:|
| TSR / RQR / CCR / HR giá | 100 / 0 / 71,4 / 0 | 100 / 0 / 71,4 / 0 | 100 / 4,3 / 66,7 / 0 |
| Số lần gọi model | 134 | 134 | 126 |
| Token vào | 1.304.915 | 1.217.244 | 1.127.053 |
| Tỷ lệ cache | 83,6% | 87,8% | 85,0% |
| Chi phí (bảng giá LiteLLM) | 0,0885 USD | 0,0682 USD (−23%) | 0,0733 USD (−17%) |
| TTFT p50 lượt 1 vòng | 0,83 s | 0,67 s | — |
| Thời gian cả lượt p50 / p95 | 2,14 / 4,64 s | 1,40 / 3,48 s | — |

RQR 4,3 ở cột cuối là 1 câu trên 23 (SAMPLE-01, cuộc gọi 2: model nhắc cả hai máy từ memory rồi hỏi khách chốt máy nào); 7 kịch bản một lần chạy dao động cỡ này, cần đo trên bộ lớn.

## Kết quả mong đợi (ước tính ban đầu)

| | Hiện tại | Sau khi làm 1–4 |
|---|---:|---:|
| Token không được cache mỗi lượt | khoảng 5.100 | khoảng 1.800–2.200 |
| Tỷ lệ cache | 80% | khoảng 91–93% |
| Chi phí mỗi lượt | 0,0021 USD | khoảng 0,0011 USD (giảm khoảng 45%) |
| Cả bộ đánh giá (full + baseline, 4 bộ) | khoảng 4,3 USD | khoảng 2,3 USD |
| TTFT | — | nhanh hơn khoảng 0,1–0,3 s |
| TSR, HR | — | giữ nguyên |

## Không làm

- **Routing sang model rẻ hơn** (ví dụ `gemini-2.5-flash-lite` cho lượt đơn giản): theo hoá đơn thật thì gần như không giảm chi phí so với `deepseek-flash`, cache bị tách theo nhà cung cấp, và TTFT chỉ giảm khoảng 0–0,4 s.
- **Lọc tool theo giai đoạn**: danh sách tool nằm ở đầu nội dung gửi đi, thay đổi theo giai đoạn sẽ làm mất cache.

## Việc khác cần làm

| # | Vấn đề | Việc sẽ làm | Đạt được |
|---|---|---|---|
| A ✅ | Chi phí trong báo cáo cao gấp khoảng 2 lần hoá đơn thật của DeepSeek | Khai báo giá thật cho từng model trong `configs/model.yaml`. Đã làm: bảng giá LiteLLM là giá giờ cao điểm của DeepSeek, giờ thấp điểm bằng một nửa (ghi chú trong `model.yaml`); thêm alias `handover` = `gpt-4o-mini` cho benchmark bàn giao, giá LiteLLM khớp giá OpenAI | Báo cáo chi phí khớp hoá đơn |
| B ✅ | Khoảng 0,9 GB output cũ (`runs/` 508 MB, `outputs/` 428 MB) | Xoá `runs/`, `outputs/eval`, `outputs/mem0`, `outputs/verification`, `outputs/diarization-*.json`, `report.json` ở gốc; giữ `outputs/rag`, `outputs/samples`, `outputs/tts_supplied_voice_samples` (chờ xác nhận, xoá là vĩnh viễn) | Dự án gọn, benchmark bàn giao chạy trên thư mục sạch |
| C ✅ | Xác định "sản phẩm đang bàn" quá phức tạp: `_focus_product` thử 8 nguồn theo thứ tự ưu tiên, `prefetch` và `advice` mỗi nơi có một bản riêng | Gom về một hàm dùng chung cho checkout, prefetch và advice. Đã làm: prefetch dùng đúng định nghĩa của checkout (nguồn advice là một trong các nguồn của nó); chỉ ưu tiên SKU khách vừa nêu | Các phần không lệch nhau, dễ kiểm, ít lỗi báo giá sai sản phẩm |
| D ◐ | Prompt hệ thống khoảng 4.200 token, mô tả tool khoảng 3.100 token, nhiều quy tắc chồng nhau | Rút gọn, bỏ quy tắc trùng, mô tả tool ngắn lại. Đã làm phần an toàn: bỏ câu trùng và phần nhắc `recommendation` / `advice_check` (4.155 → 4.078 token). Không rút mô tả tool: là hợp đồng gọi tool, đã được cache, chỉ tiết kiệm khoảng 0,03 USD | Model tập trung hơn, nhanh hơn; giữ nguyên TSR và HR |
| E ✅ | Host gửi lại cho model những gì rút ra từ chính câu khách (`working.stated` / `confirmed`, `recommendation`, `advice_check`), trong khi câu nguyên văn đã có trong lịch sử. `recommendation` và `advice_check` còn phụ thuộc trích xuất LLM của lượt đó, mà trích xuất xong trước vòng 1 ở 0/370 lượt và trước vòng 2 ở 47/172 lượt (đo trên public) | Tách vai trò: trích xuất LLM chỉ để ghi memory; lớp luật chỉ phục vụ prefetch, guard và verifier ở tầng code; khối dữ liệu chỉ giữ thứ model không tự thấy (kết quả tool, chính sách, memory cuộc trước, giỏ hàng, báo giá, giai đoạn, danh tính). `working` chỉ gửi khi lịch sử bị cắt bớt. Đo RQR trên BTC và public; nếu tăng thì giữ riêng danh sách "không được hỏi lại" | Không còn hai bản thông tin có thể mâu thuẫn; cùng một câu luôn cho cùng một đầu vào; khối dữ liệu bớt khoảng 100–150 token mỗi lần gọi |
| F ✅ | Model vẫn tự gọi tool đọc ở 101/510 lượt dù có prefetch (TTFT p50 2,45 s, p95 4,18 s, so với 0,87 / 1,36 s khi trả lời 1 vòng). Prefetch đoán ý câu hỏi bằng danh sách cụm từ (`PRICE_ASK`, `STOCK_ASK`…), dễ trượt khi khách nói khác | Prefetch đọc theo trạng thái, không đoán ý: có sản phẩm đang bàn thì luôn tra giá (đúng biến thể khách chọn) và tồn kho; có giỏ hàng thì báo giá đơn; khách nói về đơn của mình thì tra đơn. Bỏ các danh sách cụm từ. Xem mục G | Phần lớn lượt đọc còn 1 vòng, nhanh hơn khoảng 1,5 s mỗi lượt; hoạt động giống nhau với mọi cách diễn đạt; đổi lại khoảng 200–400 token kết quả tool mỗi lượt |
| G ✅ | Lớp luật trượt khi khách diễn đạt khác: thử 29 câu tự viết chỉ 14/29 câu bắt đúng hoàn toàn. Tên sản phẩm, định danh, số có đơn vị thì ổn; ý hỏi, ngân sách nói tự nhiên, số viết bằng chữ thì hay trượt | Thu hẹp vai trò: lớp luật chỉ nhận ra sản phẩm, định danh (SĐT, mã đơn) và số có đơn vị, dùng cho nhận diện khách, prefetch, guard, verifier. Không mở rộng thêm regex. Hiểu ý khách để model chính (đọc câu nguyên văn) và trích xuất LLM (chỉ cho memory) làm. Prefetch không chờ trích xuất LLM | Không fit theo câu trong dataset; lớp luật chỉ làm việc nó làm chắc |
| H ◐ | 96/510 lượt phải gọi model thêm một lần để viết lại (verifier bắt lỗi hoặc model trả rỗng), khoảng 13% số lần gọi model | Thống kê verifier hay bắt loại câu nào nhất; sửa hướng dẫn trong prompt để model viết đúng ngay từ đầu. Đã làm: trên BTC phần lớn là verifier bắt nhầm; sửa phần con số (tổng / hiệu của hai số của shop, kể cả giá đã báo lần trước, được coi là có nguồn). Chưa sửa phần "hỏi lại điều đã biết" (câu xác nhận có nêu giá trị, câu hỏi tiến độ về rào cản) vì verifier dùng chung bộ đọc câu hỏi với bộ chấm RQR | Bớt lần gọi viết lại, giảm chi phí |
| I ◐ | Chính sách: retrieval đầu lượt chỉ giữ 3/5 đoạn (giới hạn 600 token) nên model tự gọi lại `policy_search` ở 27 lượt, mà `policy_search` qua model chậm (p50 0,48 s, p95 1,46 s, so với khoảng 33 ms ở retrieval) | Chọn đoạn sát câu hỏi hơn hoặc nới giới hạn; tìm hiểu vì sao `policy_search` qua model chậm. Đã làm: ngân sách 600 token giờ đo trên bản model nhận (đã bỏ đường dẫn, phân loại), nên chứa được nhiều đoạn hơn mà không tăng token. Nguyên nhân chậm: `policy_search` mã hoá câu hỏi bằng jina-v3 trên CPU (khoảng 0,5 s mỗi lần); chưa sửa | Ít lượt phải tìm lại chính sách, nhanh hơn |

Thứ tự đề xuất: 1–4 (cache) → F + G → E → H → I → C → D. Mỗi bước chạy lại BTC, so TSR, HR, RQR, chi phí và TTFT với lần trước.

## Bước cuối: chạy benchmark bàn giao

Làm sau khi mọi bước tối ưu ở trên đã xong và đã qua kiểm tra trên BTC.

**Đã làm (2026-11-22).** Kết quả và phân tích lỗi trong [BENCHMARK.md](../benchmarks/BENCHMARK.md):

- Unit test 2.303 OK.
- 8 arm chạy hết khoảng 3,82 USD; tính cả lần chạy hỏng và các lần tái hiện lỗi là khoảng 4,5 USD.
- Cả 4 bộ đạt M1 về độ trễ.
- Memory giữ được CCR 45–57% (baseline 0–5%).
- TSR của `gpt-4o-mini` thấp: 37,5–75%, BTC 42,9%. Nguyên nhân chính là model không chép nguyên văn
  câu đồng ý (guard chặn tạo đơn) và tự tính ngày hẹn sai.
- Phát sinh và đã sửa lỗi bộ lọc số điện thoại bắt nhầm `09:00 2026-10-26`; private_v2 chạy lại cả
  hai arm.

| # | Việc |
|---|---|
| 1 | Chạy toàn bộ unit test (`python -X utf8 -m unittest discover -s tests -t .`), phải qua hết |
| 2 | Dọn output cũ theo mục B |
| 3 | Bổ sung `scripts/eval/bench.py`: thêm bộ `private_v2`, nhận tham số model |
| 4 | Chạy bằng `openai/gpt-4o-mini` (khai báo trong `configs/model.yaml`, dùng cho cả lượt chính, trích xuất và đọc máy được khuyên), 1 worker, lần lượt từng bộ, cả hai bản `full` và `baseline_no_memory`, trên 4 bộ: BTC (`dataset/btc/test_set/public_sample`), public, private, private_v2 (`dataset/generated/test_set/...`) |
| 5 | Chấm bằng `evals/reference_eval.py`, cùng một phiên bản bộ trích claim cho cả hai bản |
| 6 | Ghi kết quả vào `BENCHMARK.md` để bàn giao: cấu hình (model, commit, phiên bản bộ trích claim, môi trường); TSR, RQR, CCR, HR, guardrail của từng bộ so với baseline; latency (p50, p95, TTFT); token, tỷ lệ cache, chi phí theo hoá đơn thật; phân loại case sai (lỗi hệ thống / nhãn mơ hồ / giới hạn của cách chấm); cách chạy lại |

Model bàn giao: `gpt-4o-mini` (DeepSeek chỉ dùng khi dev). Giá theo bảng LiteLLM: 0,15 USD / 1 triệu token vào, 0,075 có cache, 0,60 ra.

Ước tính khoảng 2.290 lượt, 3–4 giờ:

| | Chi phí |
|---|---:|
| Nếu chưa tối ưu (khoảng 55 triệu token vào, cache 80%) | khoảng 5,4 USD |
| Sau khi tối ưu (khoảng 50 triệu token vào, cache khoảng 92%) | khoảng 4,5 USD |

Với `gpt-4o-mini`, token có cache chỉ rẻ hơn 50% (DeepSeek rẻ hơn khoảng 98%), nên phần cố định (prompt hệ thống, mô tả tool) chiếm phần lớn chi phí: mục D (rút gọn prompt) và mục 5 (`prompt_cache_key`) có tác dụng nhiều hơn khi chạy bằng OpenAI.
