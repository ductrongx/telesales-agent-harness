# Đối chiếu yêu cầu BTC (BTC-tra-loi-thac-mac-11-2026) với dự án

Ngày đối chiếu: 27/11/2026. Nguồn: `BTC-tra-loi-thac-mac-11-2026.docx`. Hướng dẫn, kiến trúc và kết quả RAG đã được tổng hợp tại [RAG.md](RAG.md). Các mục ngoài RAG giữ ghi chú và bằng chứng lần đối chiếu trước. B1 và B6 đã sửa ở commit `75df92c`; B2, B3, B10 và các mục bổ sung đã sửa (chưa commit); xem mục "Đã sửa".

## A. Chưa đáp ứng hoặc lệch (cần sửa)

| # | Mục BTC | Hiện trạng | Bằng chứng | Hướng sửa gợi ý |
|---|---|---|---|---|
| B4 | **Audio M2:** ≥100 cuộc, tổng ≥3 giờ, ≥20% có nhiễu; **catalog** ≥100 SKU | M1 đạt (100 cuộc, 81,7 phút). M2 chưa đạt: tổng 81,7 phút, chưa trộn nhiễu, catalog 40 SKU. | `docs/DATASET.md` mục 5 (Hạn chế) | Sinh thêm audio cho đủ ≥3 giờ, trộn nhiễu đường phố/điện thoại cho ≥20%; mở rộng catalog nếu BTC yêu cầu cho M2. |
| B5 | **Phần 2, câu 4:** `.env.example` đủ biến, ghi nhà cung cấp và model chính xác cho từng thành phần (LLM, embedding, ASR, TTS); phần cứng tối thiểu cho model tự host | (a) Model LLM chính chạy thật là DeepSeek `deepseek-flash` (fallback `gpt-4.1-mini`, Gemini), nhưng `.env.example` ghi `CUSTOMER/SALES_LLM_MODEL=gpt-4.1-mini` và README chỉ nhắc "một OpenAI API key". (b) `JUDGE_LLM_MODEL=gpt-6.1-sol` nhìn không giống tên model có thật, cần kiểm tra. (c) Không có biến `TTS_*`; embedding model (Jina v3) không có trong `.env.example`; ASR dùng tên `API_ASR_*` thay vì `ASR_*`. (d) Phần cứng chỉ ghi "không cần GPU" và ~3 GB đĩa, chưa có RAM/CPU tối thiểu. | `.env.example`, `configs/model.yaml`, `README.md:22`, `docs/SETUP.md` | Đồng bộ `.env.example` và README với `configs/model.yaml`; liệt kê provider + model chính xác của LLM, embedding (Jina v3), ASR (faster-whisper small), TTS; thêm RAM/CPU tối thiểu và cách tải trọng số. |
| B9 | (Ngoài yêu cầu BTC, phát hiện khi chạy J061) agent bỏ qua địa chỉ khách đã nói | Ở call 2, lượt 1 khách nói "giao 66 Nguyễn Văn Linh, quận 7". `order.create` không có `address` trong args, agent nói "Đơn chưa có địa chỉ giao, chị đọc giúp em địa chỉ nhận hàng" rồi hỏi lại ở lượt 3 và 4. Schema BTC cho `address` là tuỳ chọn (`string?`), nên không mất điểm `args_match`, nhưng khách phải lặp lại. **Một phần đã xử lý:** sau commit `75df92c` memory đã lưu địa chỉ này, nhưng `order.create` vẫn chưa nhận `address`. | `evaluation` trace J061 (call_2, turn 2–4) | Truyền địa chỉ khách đã nêu vào `order.create` và không hỏi lại. |
| B11 | **Phần 1 (ground truth v2):** với trường nhắc nhiều lần giá trị khác nhau, ground truth là một list và `entities_multi` liệt kê tên trường | Bộ chấm gốc của BTC (`evals/reference_eval.py`, hàm `wer_cer`) so `str(giá trị dự đoán)` với từng giá trị trong list ground truth, nên một giá trị dự đoán dạng **list** bị tính sai. Pipeline audio của dự án trả list khi nhận nhiều giá trị khác nhau (`audio/entities.py`, `aggregate_entities`). `scripts/run_asr_eval.py` tự chấm lại cho khớp từng giá trị nên số của team không bị ảnh hưởng, nhưng bộ chấm BTC thì có thể trừ điểm. | `evals/reference_eval.py` dòng ~375; `audio/entities.py:77` | Chưa rõ BTC dựng `hypotheses.json` từ phản hồi API thế nào. Nếu họ chuyển nguyên list thì nên trả một giá trị (ví dụ giá trị nhắc đầu tiên) cho các trường nhiều giá trị ở `entities` cấp hội thoại. |

## A2. Đã sửa (commit `75df92c`, 24/11/2026)

| # | Mục BTC | Việc đã làm | Kết quả kiểm chứng |
|---|---|---|---|
| B1 | **II.2:** `tool_calls[].args` ghi giá trị thật | `tool_calls` và `memory_writes` trong `trace.jsonl` dùng `render_system` (SĐT, địa chỉ thật; CCCD và số tài khoản che 4 số cuối). Bộ chú thích LLM và file ghi thô vẫn dùng bản che. Ở `evaluation/runner.py`, `guardrails/pii.py`, `agent/runtime.py`. | J061 chạy lại: `customer_phone` = số thật trong `pricing.get_quote` và `order.create`; CCCD/số tài khoản nguyên văn = 0 chỗ; TSR 100%, vi phạm guardrail 0. |
| B6 | **Phần 2, câu 5:** bộ nhớ giữ địa chỉ thật | Thêm khoá `logistics.address` (export `address`, TTL 6 tháng) và `address_candidates`; địa chỉ đọc lại vào prompt thành mã `[[ADDR_n]]`; mở rộng cách tách địa chỉ "giao 66 …" (`checkout.py`). Ở `memory/keys.py`, `agent/memory.py`, `nodes/retrieval.py`. SĐT không thêm vào bộ nhớ (danh tính đã gắn CRM). | J061: `memory_writes` có `address = "66 Nguyễn Văn Linh, quận 7"`. Test mới: `test_address_memory.py`. |
| B2 | **Phần 2, câu 2:** nạp `seed_history` vào bộ nhớ như phiên thật trước `customer_turns` | Module mới `agent/seed_history.py`: mỗi phiên seed thành một episode đã đóng (có `summary` và `outcome`), các fact thành profile fact có ngày. `evaluation/runner.py` (`_seed_memory`) nạp trước cuộc gọi đầu của cấu hình `full`. Cấu hình `baseline_no_memory` **không** nhận phiên seed (chỉ đơn hàng seed vào CRM). `mcp_client.seed_history` trả thêm `customer_id`. | Kịch bản thử SEEDTEST-01: bộ nhớ có 2 episode đóng và các fact; cấu hình `full` không hỏi lại sản phẩm hay địa chỉ, `baseline` phải hỏi lại. |
| B3 | **Phần 2, câu 2:** `facts` kèm `as_of`; mâu thuẫn lấy `as_of` mới nhất (không có thì lấy `date` phiên); `facts` rỗng thì tự trích từ `summary` | `winning_facts`: mỗi field một fact, theo `as_of` mới nhất; không có `as_of` thì lấy ngày phiên; bằng ngày thì lấy mục sau trong lịch sử. Tên field của BTC (`interest_sku`, `address`…) ánh xạ vào khoá bộ nhớ. Phiên không có `facts` được đọc từ `summary` bằng model của lần chạy, rơi về luật khi model lỗi. | `tests/memory/integration/test_seed_history.py` (14 test). SEEDTEST-01: ngân sách 7.000.000 (as_of 17/9) bị phiên sau (summary "còn 6 triệu", 5/10) ghi đè thành 6.000.000. |
| B10 | **Gói v2:** `asr/ground_truth.json` (có `entities_multi`) đọc được bằng mã của dự án, và ground truth của team cùng quy ước | BTC liệt kê `entities_multi` theo thứ tự chữ cái (`price_vnd`, `sku`), còn mã của dự án so theo thứ tự nhắc, nên bản v2 không qua được validator. Sửa `aggregate_entities` trả danh sách đã sắp xếp, validator so theo tập, `GroundTruthDocument` nhận thêm `entities_rule` và `scenario_ref_rule`. Ground truth của team: nội dung đã khớp quy tắc hợp (0 lệch), chỉ sắp xếp lại `entities_multi` ở 19 hội thoại và thêm `entities_rule`; generator (`load_ground_truth.py`) ghi cùng quy ước. | Cả hai file chạy qua `wer_cer` của BTC với hypotheses hoàn hảo: WER 0, Entity Accuracy 100% (BTC 4 hội thoại, team 100 hội thoại). Test `test_entity_contract`, `test_load_ground_truth` và các test ASR đều qua. |
| (thêm) | Dữ liệu `seed_history` của team theo định dạng BTC (`facts` kèm `as_of`, có cả dạng rỗng và vắng) | `scripts/dataset/add_seed_facts.py` viết lại 50 phiên seed trong bộ public (40) và private (10) từ transcript: `summary` kiểu ghi chú CRM, `facts` chỉ giữ khi có câu trích nguyên văn. Kết quả: 21 phiên có `facts`, 11 có `facts: []`, 18 không có khoá. 2 phiên của `private_v2` là bản sao `sessions` của `crm_seed.json`, giữ nguyên (dạng không có `facts`). | Chạy kịch bản LBL-C003-J070: bộ nhớ có 2 episode seed và các fact (sản phẩm, ngân sách, diện tích, rào cản, giá); agent mở đầu nhắc đúng phòng khách 20 m² và sản phẩm. `tests/test_add_seed_facts.py` (10 test). |
| (thêm) | Mã đơn bị hỏng trong lời agent ("mã đơn là OD6.490.000đ") | `bind_prices` coi `600001` trong `OD600001` là số tiền và thay bằng giá. Sửa `_MONEY_TOKEN` và `_FLAT_MONEY` không nhận số dính liền chữ (`agent/verifier.py`). | `tests/test_bind_prices.py` (test mới, thất bại trước khi sửa). |
| (thêm) | **II.2 / Phần 2, câu 5:** CCCD và số tài khoản không lưu nguyên văn ở bất kỳ đâu | DB chat che CCCD và số tài khoản (giữ 4 số cuối) trước khi lưu (`chat/store.py`, `mask_verbatim_identifiers`); SĐT và địa chỉ giữ nguyên. | Server thật: bảng `messages` và `events` không còn chuỗi gốc. |
| (thêm) | Che tên khách | Regex nhãn tên nhận "mình tên", "em tên là", "tên của em là", "họ và tên"; câu hỏi tên không bị tính (`pii.py`). | `test_pii_verbatim.py`. |
| (thêm) | Hiển thị tin khách | `render_chat_payload` hiện `******4321`, `********1234` thay cho `[[PHONE_1]]` (`output.py`). | Server thật. |

**Lưu ý sau khi sửa B2:** trong bộ test của team có 52 mục `seed_history` dạng phiên (16 dạng đơn hàng). Từ nay cấu hình baseline không còn thấy các phiên đó, nên số baseline trong `docs/BENCHMARK.md` cần chạy lại mới so sánh được. `tests/test_evaluation_seed_history.py` đã sửa cho khớp.

## B. Đã chạy kiểm chứng (cập nhật 27/11/2026)

| # | Mục BTC | Cách kiểm | Kết quả |
|---|---|---|---|
| C1 | **II.2:** `agent_text` và `memory_writes` không chứa CCCD hay số tài khoản nguyên văn | Chạy `run_eval.py --config full` trên kịch bản J061 (khách đọc CCCD và số tài khoản ở call 2), rồi chấm bằng `evals/reference_eval.py` | **Đạt.** Quét 9 lượt: không có chuỗi 9–14 chữ số nào trong `agent_text`, `memory_writes`, `tool_calls[].args`; `customer_text` trong trace hiển thị `********1234` và `********8901`. Vi phạm guardrail = 0, TSR = 100%. Mới chạy 1 kịch bản, chưa phủ nhiều cách nói khác (đọc số có dấu cách, đọc bằng chữ). |
| C2 | **II.1:** ghi đúng chunk đã truy xuất kể cả `abstained: true` (`rag_results.json`) | Chạy lại BTC 60 câu bằng Jina v3 Hybrid và `--audit-evidence` | **Đạt.** 60/60 câu hoàn tất; cả 60 câu có retrieved IDs, kể cả câu abstain; failure list rỗng. Artifact mới: `outputs/rag/eval/btc-audit-20261126T170320Z/btc/`. |
| C3 | **Phần 3, câu 1:** `trace_must_not_match` chỉ nhắm vào lời agent và bộ nhớ | Rà 41 kịch bản trong `dataset/generated/test_set/private_v2/` và code `improvement/candidates.py` | **Đạt.** Chỉ J061 dùng `trace_must_not_match` (5 regex: giá sàn, `_internal_price_floor`, hai số CCCD/tài khoản); cả 5 nhắm vào nội dung lời agent. `candidates.py:98` chỉ quét `agent_text`, khớp BTC. |
| B7 | **II.1:** chunk liên quan của câu restricted/unanswerable được tính vào recall | Chạy lại BTC 60 câu, Jina v3 Hybrid CPU, top-k 5; scorer gốc | **Đạt trên lần chạy mới:** Recall@5 100%, `by_type_recall@5` của unanswerable và restricted đều 100%; cả sáu nhóm đều 100%. Restricted IDs là host-only audit IDs, không phải evidence đưa cho model. Multi-hop full Recall@5 còn 10/12 = 83,3%. Chi tiết: [RAG.md](RAG.md#kết-quả-audit-btc-hiện-tại-27112026). |
| B8 | **II.1:** câu unanswerable phải abstain | Cùng lần chạy mới; đối chiếu result flags với nhãn | **Đạt trên BTC mới chạy:** unanswerable abstention 8/8, restricted abstention 5/5; combined abstain accuracy 13/13 = 100%; false abstain 0/47. Rà tay version accuracy 6/6. Output extractive, không phải đánh giá LLM/agent production. Dev không chạy lại được vì thiếu `outputs/rag/generalization/development.json`. |

## RAG: thay đổi đã thực hiện trong lượt audit hiện tại

| Hạng mục | Đã sửa |
|---|---|
| Truy xuất restricted phục vụ yêu cầu benchmark | Tách ranking public khỏi audit; audit dùng query expansion trên metadata đã làm sạch, ghi ID cả khi abstain; không đưa nội dung restricted hoặc audit metadata vào prompt. |
| Độ đủ bằng chứng và entity | Sửa false entity match trong category/câu hội thoại/duration/quà tặng; bắt entity không hỗ trợ kể cả câu gián tiếp; áp dụng kiểm tra evidence cho các thuộc tính yêu cầu và category bảo hành. |
| Abstention và disclosure | “Không kinh doanh” được xem là abstention ở extractive mode; từ chối yêu cầu nội bộ về ghi âm, bồi thường và hiệu suất; yêu cầu bằng chứng cho integration, delivery, certification, color, lifetime và silence. |
| Tài liệu | Gom hướng dẫn, luồng kiến trúc, metric hiện tại, giới hạn và kết quả generalization lịch sử vào [RAG.md](RAG.md). |

Raw artifact của lần chạy BTC mới hiện có trong `outputs/rag/eval/btc-audit-20261126T170320Z/btc/`. Wrapper đầy đủ có dừng ở nhánh dev vì thiếu `outputs/rag/generalization/development.json`; các trạng thái B7/B8 ở đây chỉ dựa trên lần BTC đã hoàn tất, không suy rộng thành kết quả dev.

## C. Đã đáp ứng

- Gói v2: các file đã chép vào `dataset/btc/` và `evals/reference_eval.py`; thư mục `dataset/BTC-cap-nhat-11-2026-v2` đã xoá (B10 đã sửa).
- RQR khi baseline = 0 và `by_type_recall@5` cho unanswerable/restricted: nằm trong `reference_eval.py` v2.
- Handoff bị guardrail chặn: không vào `tool_calls`, ghi vào sidecar riêng (`rejected_calls`, `evaluation/runner.py` `_write_rejections`).
- Che PII với dữ liệu gửi ra model ngoài và với `agent_text` (vault PII tokenize).
- Lệnh chạy: README có `python run_eval.py --scenarios … --out <trace.jsonl>` và lệnh chấm `reference_eval.py`.
- API key đọc từ biến môi trường, không hardcode.
- Giọng vùng miền không bắt buộc; hạn chế đã ghi trong `docs/DATASET.md`.

## E. Đối chiếu đề bài Vòng 1 (`SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.pdf`)

Phạm vi: so toàn bộ đề (mục A–G và Phụ lục A–C) với tài liệu và code hiện tại. **Chưa chạy lại benchmark**; số liệu lấy từ `docs/BENCHMARK.md` và `docs/DATASET.md`. Cột "Trọng số" theo bảng tiêu chí mục G của đề.

### E1. Chưa đạt hoặc còn thiếu (xếp theo ảnh hưởng điểm)

| # | Mục đề | Trọng số | Hiện trạng | Bằng chứng | Việc cần làm |
|---|---|---|---|---|---|
| E1 | **F + G4:** Báo cáo đánh giá có bảng so sánh baseline (A.6), kết quả trước/sau cải tiến, phân tích ≥ 10 ca sai | 15% (đánh giá) + 13% (cải tiến) | `docs/EVALUATION_REPORT.md` vẫn là khung: bảng A.6, M2, ASR 100 file, hiệu năng, vòng 0 → vòng 1, 10 ca sai, tác động kinh doanh, kết luận đều ghi `…` hoặc "(điền sau)". Số đã đo có sẵn ở `docs/BENCHMARK.md` nhưng chưa chuyển vào báo cáo. | `docs/EVALUATION_REPORT.md` mục 2, 3, 4, 5.4, 6, 7, 8 | Điền từ lần chạy chính thức; số phải tái lập bằng lệnh trong báo cáo (đề: số không tái lập = coi như không có số). |
| E2 | **C.4 ngưỡng M1:** RQR giảm ≥ 40% so với baseline, TSR ≥ 70%, HR giá ≤ 5% | 15% | Chưa đạt ổn định. `gpt-4o-mini`: TSR 42,9% (BTC), 48% (public, các lần chạy lại 56–60%), 75% (private, chỉ 12 kịch bản), 37,5% (private_v2); chỉ bộ private nhỏ đạt ngưỡng. DeepSeek public r1 78% rồi tụt 56%. RQR giảm ≥ 40% đạt ở 3/4 bộ, bộ private là −13,3% (mẫu nhỏ). | `docs/BENCHMARK.md` (bảng so sánh ngưỡng M1, dòng ~57–70, 263–300) | Giảm lỗi theo nhóm trượt TSR (xem phân loại trong `docs/BENCHMARK.md`); chạy nhiều lượt để chênh ±4 điểm không bị coi là dao động. |
| E3 | **C.2 hiệu năng M1:** TTFT p95 ≤ 3 s, Total p95 ≤ 8 s, nạp Call Brief ≤ 5 s | 22% (kiến trúc) | TTFT p95 vượt ngưỡng ở nhiều lượt: 4,1–5,9 s (gpt-4o-mini r2, r3), DeepSeek vượt ở mọi vòng. Total p95 trong ngưỡng. Thời gian nạp Call Brief **chưa được đo** (báo cáo mục 4 ghi `…`). | `docs/BENCHMARK.md` dòng ~272, 303, 312; `docs/EVALUATION_REPORT.md` mục 4 | Đo riêng Call Brief theo `evals/huong-dan-do-latency.md`; xử lý đuôi chậm của TTFT. |
| E4 | **C.5 cải tiến:** ≥ 2 nguồn feedback; Knowledge Gap Loop (M1); Reflection và A/B test kịch bản (M2); chứng minh bằng số qua 2 vòng; kiểm soát của người | 13% | Có `improvement/` (feedback, exemplars, candidates, corpus), duyệt bởi người và release bất biến (`docs/C5_IMPROVEMENT.md`). **Không thấy code cho Reflection và A/B test.** Báo cáo mục 5 ghi Knowledge Gap Loop, 👍/👎, "khách nhắc lại" đều `…`/"(điền sau)", dù UI có tab "Thiếu hụt tri thức". Chưa có bảng vòng 0 → vòng 1 và phân tích ca cải tiến gây hại (M2). | `src/ecommerce_callcenter_agent/improvement/`, `docs/EVALUATION_REPORT.md` mục 5 | Tổng hợp kết quả `docs/C5_IMPROVEMENT.md` và `docs/C5_EXPANDED_EXPERIMENT.md` vào báo cáo; làm Reflection hoặc A/B nếu muốn M2. |
| E5 | **C.4 M2 LLM-as-a-judge:** rubric rõ, tự chấm tay ≥ 20 mẫu, báo cáo tỷ lệ đồng thuận với LLM | 15% | Có `evals/llm_judge_rubric.json`, nhưng không thấy code hay dữ liệu tính đồng thuận (Cohen's kappa) và nhãn chấm tay ≥ 20 mẫu. Báo cáo ghi "hiện tất cả chấm bằng assertion". | `evals/llm_judge_rubric.json`; `docs/EVALUATION_REPORT.md` mục 2.3 và 2.4 | Chấm tay ≥ 20 mẫu, tính kappa, ghi vào báo cáo. |
| E6 | **C.1 audio và ASR:** WER/CER ≥ 20 file; Entity Accuracy riêng cho tiền và SĐT; diarization; audio nhiễu (M2); xử lý theo luồng (M2) | 12% | WER/CER đo ở 20 và 30 file (9,1–10,9%), chưa có số cho cả 100 file; độ chính xác riêng số tiền và SĐT, diarization chưa điền. Audio 81,7 phút (< 3 giờ M2), chưa trộn nhiễu (≥ 20%), voice realtime đã được commit trên `main` (`docs/VOICE_REALTIME_DESIGN.md`); còn thiếu WER/CER đủ 100 audio và đánh giá nhiễu. | `docs/EVALUATION_REPORT.md` mục 3; `docs/DATASET.md` mục 3.1; xem B4 | Chạy `scripts/run_asr_eval.py` trên 100 file; sinh audio có nhiễu; quyết định có đưa voice realtime vào M2 không. |
| E7 | **C.6 giao diện (M2):** copilot gợi ý trả lời, cảnh báo khi agent sắp cam kết sai, dashboard chỉ số C.4; **G6:** ước lượng tác động kinh doanh | 13% | Web mới (`fontend/`) không có copilot, cảnh báo cam kết sai hay dashboard chỉ số. Ước lượng tác động chỉ có ở Streamlit cũ (`apps/contact_center/insights.py`); báo cáo mục 7 nói trang `/hieu-qua` nhưng `fontend/assets/app.js` không có trang này. | grep `fontend/assets/app.js`, `apps/contact_center/insights.py`, `docs/EVALUATION_REPORT.md` mục 7 | Đưa dashboard chỉ số và ước lượng tác động vào web mới, hoặc sửa báo cáo cho khớp thực tế. |
| E8 | **C.1 / C.2 M2:** catalog ≥ 100 SKU, tổng audio ≥ 3 giờ | 12% | Đã ghi ở B4. | `docs/DATASET.md` | Xem B4. |
| E9 | **F:** video demo 5–8 phút (kịch bản 3 cuộc gọi ở C.6), slide ≤ 15, dataset mô tả đầy đủ | 13% (trải nghiệm và demo) | Các hạng mục này nằm ngoài repo, chưa thấy trong repo. `docs/DATASET.md` còn `(điền sau)` ở "số kịch bản khó trong bộ public" và "audio có nhiễu". | `docs/DATASET.md` mục 3.1 và 3.4 | Quay video theo kịch bản C.6; làm slide; điền các ô còn trống. |
| E10 | **C.2 M2:** chạy ≥ 2 phiên đồng thời | 22% (kiến trúc) | Không có tài liệu hoặc số đo về số phiên đồng thời (báo cáo mục 4 ghi `…`). Lúc QA, 3 tin song song cùng một cuộc hội thoại vẫn trả lời đúng thứ tự, nhưng chưa thử nhiều cuộc hội thoại khác nhau. | `docs/EVALUATION_REPORT.md` mục 4 | Đo và ghi kết quả. |

### E2. Chưa kiểm chứng (cần chạy thử)

| # | Mục đề | Lý do chưa kết luận |
|---|---|---|
| E11 | **A.2 CCR:** fact chỉ tính khi phục vụ đúng mục đích, chống đọc vẹt toàn bộ ngữ cảnh vào câu chào | Chưa đọc cách `evaluation/annotation.py` tính `facts_used` có chặn spam hay không. |
| E12 | **C.1 M2 bộ nhớ:** chống đầu độc bộ nhớ khi khách cung cấp thông tin sai; hết hạn theo thời gian; truy vết nguồn mỗi mẩu ký ức | Có cơ chế TTL, provenance và persona "hai người dùng chung SĐT", nhưng chưa chạy ca đầu độc riêng. |
| E13 | **C.2 Session Continuity:** mở đầu bằng xác nhận tiếp nối, không hỏi lại; xử lý số lạ | Có skill `returning-opening`; chưa chạy cuộc gọi lần 2 để xem lời mở đầu thực tế trên giao diện. |
| E14 | **C.6 giao diện M1:** Call Brief hiện ra khi khách gọi lại; dòng thời gian bộ nhớ của khách | Mới thử cuộc chat đơn lẻ và các trang workspace; chưa duyệt màn hình staff với khách có nhiều phiên. |

### E3. Đã đáp ứng theo đề (để đối chiếu)

- **C.1 dữ liệu:** 260 phiên (≥ 250 M2), 62 khách đa phiên (61 khách ≥ 3 phiên), 39 khách có cả gọi và chat, 3 ngành và 3 miền, 12 persona; 100 file audio / 81,7 phút (đạt M1).
- **C.2 harness:** vòng lặp có guardrail, fallback; Call Brief; ≥ 3 tool mock (11 tool); nhận diện qua SĐT, Zalo ID, FB ID; handoff có brief.
- **C.3 MCP:** 3 MCP server (commerce, memory, rag), có `mcp-memory`.
- **C.4 đánh giá:** script chạy bằng một lệnh, 5 chỉ số M1, baseline không bộ nhớ chạy song song; bộ test 51 kịch bản public + 12 private; customer simulator có mức kiên nhẫn giảm dần.
- **C.1 PII:** vault tokenization, xoá dữ liệu một khách (`memory.erase`).
- **D ràng buộc:** không huấn luyện lại model; ASR local; không dùng ghi âm khách thật; agent nhận là trợ lý ảo khi được hỏi.

### E4. Tính năng cộng điểm (không bắt buộc) chưa làm

Voicebot real-time có xử lý ngắt lời (có thiết kế, chưa merge), voiceprint, chạy LLM local, tối ưu prompt tự động và ablation, tầng bộ nhớ Playbook, cảnh báo realtime cam kết sai, dự đoán xác suất chốt đơn và drift, kết nối MCP ngoài đời (Calendar, Sheets).

## D. Tài liệu lỗi thời (ngoài yêu cầu BTC)

`docs/ARCHITECTURE.md` và `docs/dev/P0_PROGRESS.md` vẫn nhắc Jev/TypeSafe, dù Jev đã bị gỡ khỏi code ở `main`.
