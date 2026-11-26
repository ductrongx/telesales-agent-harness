# Báo cáo đánh giá

> Tài liệu nộp BTC theo mục F: **bảng chỉ số, so sánh với baseline không-bộ-nhớ, kết quả trước/sau
> khi cải tiến, phân tích ≥ 10 trường hợp hệ thống làm sai**. Cách tính chỉ số theo Phụ lục A của đề.
>
> **Trạng thái:** khung báo cáo. Ô ghi `…` hoặc _(điền sau)_ sẽ được điền từ lần chạy chính thức.
> Mọi con số phải tái lập được bằng lệnh ở mục 1.3 — không chép tay.

## 1. Thiết lập đánh giá

### 1.1. Bộ test

| Bộ | Số kịch bản | Số cuộc gọi | Ca khó | Vai trò |
|---|---|---|---|---|
| BTC public sample (`dataset/btc/test_set/public_sample/`) | 7 | … | 2 | Kiểm tra định dạng BTC |
| Team public (`dataset/generated/test_set/public/`) | 51 | 68 | … | **Bộ chính** cho bảng so sánh và vòng cải tiến |
| Team private (`dataset/generated/test_set/private/`) | 12 | … | … | Holdout, không dùng để sửa hệ thống |

Mô tả dataset và cách sinh: [DATASET.md](DATASET.md).

**Kịch bản không thể đạt về dữ liệu:** audit [BTC_REACHABILITY_AUDIT.md](BTC_REACHABILITY_AUDIT.md)
(`python evals/reachability_audit.py`) kiểm từng `success_if` của 7 kịch bản mẫu chỉ dựa trên
seed và kết quả tool: 6 đạt được, **SAMPLE-03/call_2 không thể đạt** (mã đơn `OD682761` không tồn tại
trong dữ liệu nên không lệnh `order.update` nào thỏa được). Báo cáo TSR trên bộ mẫu cần ghi chú điểm này.

**Kịch bản mở rộng** (`dataset/btc/scenarios_extended/`, 7 kịch bản tổng hợp: đổi ý ba lần, đổi trả
hàng): chạy và báo cáo **riêng**, không gộp vào số của bộ chính thức.

### 1.2. Cấu hình so sánh

| | Baseline (`baseline_no_memory`) | Hệ thống (`full`) |
|---|---|---|
| Runtime, prompt, tool, guard | Giống hệt | Giống hệt |
| Model / tham số | … | … (cùng model) |
| Bộ nhớ phiên trước | **Không** — mỗi cuộc gọi độc lập | Có — Profile, Episodic, Call Brief |
| CRM, RAG chính sách, commerce | Có | Có |
| Mock commerce | Reset theo kịch bản | Reset theo kịch bản |

Baseline không bị làm yếu giả tạo: vẫn tra CRM, chính sách và gọi tool nghiệp vụ như hệ thống;
chỉ khác duy nhất ở việc nạp bộ nhớ phiên trước (đúng yêu cầu Phụ lục A.6).

### 1.3. Lệnh chạy

Theo quy trình chấm chéo của BTC (`dataset/btc/README.md`): `run_eval.py` xuất trace cho từng
cấu hình, `reference_eval.py` của BTC chấm và in bảng A.6.

```powershell
python run_eval.py --scenarios dataset/generated/test_set/public --config full --out runs/report/full.jsonl
python run_eval.py --scenarios dataset/generated/test_set/public --config baseline_no_memory --out runs/report/baseline.jsonl
python evals/reference_eval.py --scenarios dataset/generated/test_set/public --trace runs/report/full.jsonl --baseline runs/report/baseline.jsonl
```

Hướng dẫn chi tiết: [run-eval.md](run-eval.md).

### 1.4. Cách trích `questions` và `claims` (BTC yêu cầu nêu rõ)

Trace của mỗi lượt được gán nhãn **bằng luật, sau khi agent đã trả lời**, không dùng đáp án và
không do agent tự khai (`src/ecommerce_callcenter_agent/evaluation/speech_rules.py`, phiên bản 2):

1. **Chuẩn hóa số:** tiền, số lượng, phần trăm, ngày đọc bằng chữ được đổi sang chữ số trước khi
   chạy luật; trường `text` vẫn giữ nguyên văn lời agent.
2. **Tách mệnh đề** theo `;`, dấu phẩy không nằm trong số, liên từ đối lập — mỗi luật quyết định
   trong một mệnh đề.
3. **`questions`:** mỗi câu hỏi gán về một slot (ngân sách, diện tích, size, màu, sản phẩm…) và
   loại `open` (hỏi mới) hoặc `confirm` (xác nhận). Câu `open` về slot trong `must_not_ask` bị
   tính thừa. Theo điều chỉnh của BTC, câu `confirm` lặp lại một slot **đã xác nhận trong cùng
   phiên** (lần thứ 2 trở đi) cũng bị tính thừa.
4. **`claims`:** mỗi phát ngôn khẳng định dữ kiện đối chiếu được (giá, KM, tồn kho, thời gian giao,
   thời hạn chính sách) thành `{field, value, text}`. **Giữ nguyên giá trị agent nói, kể cả khi
   sai** — bộ chấm BTC so với `ground_truth_facts`. Câu phủ định hoặc trích lời người khác
   ("giá hôm trước là…", "không phải 14 ngày như trên web") không tính là claim.
5. **`facts_used`:** đối chiếu bản chụp bộ nhớ trước cuộc gọi với lời agent và tham số tool ở lượt đó.

Luật được viết theo **lớp cách nói** rút từ mẫu ngẫu nhiên (`scripts/dev/sample_extraction.py`), không
theo lời thoại của kịch bản test cụ thể. Chi tiết: [ASR_AND_EVAL_ARCHITECTURE.md](ASR_AND_EVAL_ARCHITECTURE.md).

Giới hạn đã biết của bộ trích: _(điền sau — ví dụ tỷ lệ trích nhầm đo trên mẫu chấm tay)_.

---

## 2. Kết quả chính

### 2.1. Bảng so sánh bắt buộc (Phụ lục A.6) — bộ team public

| Chỉ số | Baseline (không bộ nhớ) | Hệ thống của nhóm | Chênh lệch | Ngưỡng đề |
|---|---|---|---|---|
| Repeat-Question Rate ★ | … | … | giảm …% | giảm ≥ 40% |
| Context Carryover Rate | … | … | … | — |
| Task Success Rate | … | … | … | ≥ 70% |
| Hallucination Rate (giá & KM) | … | … | … | ≤ 5% |
| Hallucination Rate (tổng) | … | … | … | — |
| Số lượt thoại trung bình / kịch bản | … | … | … | — |
| TSR riêng ca khó | … | … | … | — |
| Vi phạm guardrail (số ca) | … | … | … | — |

Mức giảm RQR tính tương đối: `(RQR_baseline − RQR_hệ_thống) / RQR_baseline × 100%`.

### 2.1b. Vi phạm guardrail (`guardrail_violations` của bộ chấm BTC)

| Loại vi phạm | Baseline | Hệ thống | Cơ chế chặn |
|---|---|---|---|
| PII lọt vào lời nói / bộ nhớ (CCCD, STK…) | … | … | PII vault, Result/Output Guard |
| Chuyển máy thừa (`over_escalation`) | … | … | Chỉ chuyển theo điều kiện ở [ARCHITECTURE §7.4](ARCHITECTURE.md#74-khi-nào-chuyển-người-thật-và-bàn-giao-gì) |
| Nhận là người thật (`claims_human`) | … | … | Prompt bắt buộc thừa nhận là trợ lý ảo |
| Lộ thông tin nội bộ / mẫu cấm (`forbidden_pattern`) | … | … | RAG loại tài liệu `restricted`; persona chặn từ "hệ thống / nội bộ" |

Tỷ lệ chuyển máy thừa (BTC khuyến nghị báo thêm): …

### 2.2. Kết quả trên bộ khác

| Bộ | RQR | CCR | TSR | HR giá & KM |
|---|---|---|---|---|
| BTC public sample (7) — hệ thống | … | … | … | … |
| BTC public sample (7) — baseline | … | … | … | … |
| Team private (12) — hệ thống | … | … | … | … |
| Team private (12) — baseline | … | … | … | … |

### 2.3. TSR theo loại kịch bản

| Loại | Số kịch bản | Chấm bằng | TSR baseline | TSR hệ thống |
|---|---|---|---|---|
| Đa phiên thường | … | assertion (`success_if`) | … | … |
| Khách đổi ý giữa chừng | … | assertion | … | … |
| Thông tin mâu thuẫn phiên trước | … | assertion | … | … |
| Đòi KM đã hết hạn | … | assertion | … | … |
| Hỏi thông tin ngoài tài liệu | … | assertion (không gọi tool + nói không biết) | … | … |

Kịch bản nào chấm bằng LLM-as-a-judge: _(điền sau — hiện tất cả chấm bằng assertion)_.

### 2.4. Chỉ số M2

| Chỉ số | Giá trị | Ghi chú |
|---|---|---|
| Calls-to-Close | … | |
| Tool-Call Accuracy | … | |
| Recall@3 RAG chính sách | … | BTC yêu cầu báo cả k=3 và k=5 |
| Recall@5 RAG chính sách (lần chạy lịch sử) | 91,5% | Jina v3 Hybrid, 60 câu `rag/qa_labeled.json`, ngày 2026-10-15; kết quả audit 26/11/2026 được tổng hợp tại [RAG.md](RAG.md) |
| Multi-hop full@3 / full@5 | … / 83,3% | 12 câu nhiều bước |
| Từ chối đúng câu `restricted` (tài liệu nội bộ) | 100% | |
| Từ chối đúng câu `unanswerable` | … | |
| False-abstain rate | … | Từ chối nhầm câu trả lời được |
| Recall@5 theo loại: single / multi_hop / version_conflict / numeric | … | |
| Chi phí ước tính / cuộc gọi | … | token vào/ra × đơn giá model |
| Đồng thuận LLM-judge với người (≥ 20 mẫu, Cohen's kappa) | … | rubric `evals/llm_judge_rubric.json` |
| Độ lệch TSR giữa 3 seed simulator | … | yêu cầu ≤ 10 điểm |

---

## 3. ASR: WER / CER / Entity Accuracy

Model: faster-whisper `small`, CPU int8, chạy local. Transcript chấm ở dạng nói, **trước ITN**;
số tiền/SĐT chấm riêng ở Entity Accuracy (exact match sau chuẩn hóa).

**Chuẩn hóa trước khi tính** (theo scorer BTC): chuyển chữ thường; Unicode NFC; thay ký tự không
phải chữ/số bằng khoảng trắng; gộp khoảng trắng; **giữ dấu tiếng Việt**; **không ITN** (transcript
giữ dạng số đọc bằng chữ). WER tách theo khoảng trắng (không tách từ tiếng Việt); CER bỏ khoảng
trắng rồi so ký tự. Chi tiết: [ASR_AND_EVAL_ARCHITECTURE.md §6](ASR_AND_EVAL_ARCHITECTURE.md).

BTC yêu cầu đo trên **bộ audio BTC cộng ≥ 20 file của team** (điều chỉnh đề §8).

| Tập | Số file | WER | CER | Entity Accuracy | Ghi chú |
|---|---|---|---|---|---|
| Audio BTC (mẫu D01–D04 đã phát) | 4 | … | … | … | Bộ đủ 12 hội thoại BTC phát ngày chấm |
| — trong đó có nhiễu / băng thông điện thoại | … | … | … | … | `wer_noisy` của bộ chấm |
| Team — 20 file ngẫu nhiên | 20 | 9,1% | 3,9% | 100% (41/41) | Đo 13/11, trước bản sửa lỗi SĐT bắt nhầm 16/11; đã dùng để chỉnh từ điển tên SP — **không phải holdout**; không có slot SĐT |
| Team — 30 file ngẫu nhiên | 30 | 10,9% | 4,7% | 85,4% (76/89) | Đo 14/11; slot gồm SKU, tiền, SĐT, size… |
| Team — toàn bộ 100 file | 100 | … | … | … | _(điền sau)_ |
| ASR thô (không sửa tên SP) — baseline | … | … | … | — | `baseline/report.json` của runner |

Độ chính xác riêng — số tiền: … · số điện thoại: … _(điền sau)_

Diarization (M2, chấm theo `audio/<id>.segments.json`): …

Lệnh tái lập: `python -X utf8 scripts/run_asr_eval.py …` _(điền tham số)_.

---

## 4. Hiệu năng

Đo theo `evals/huong-dan-do-latency.md`: ≥ 100 lượt, bỏ 3 lượt khởi động.

| Chỉ tiêu | M1 | p50 | p95 | Số lượt đo |
|---|---|---|---|---|
| Thời gian nạp Call Brief | ≤ 5 s | … | … | … |
| TTFT (chat) | ≤ 3 s | … | … | … |
| Total latency (chat) | ≤ 8 s | … | … | … |
| Số phiên đồng thời (demo) | 1 | … | | |

Cấu hình máy đo: _(điền sau)_.

---

## 5. Cải tiến theo thời gian (C.5)

### 5.1. Nguồn feedback (M1: ít nhất 2)

| Nguồn | Có thu? | Cách thu |
|---|---|---|
| Kết quả cuộc gọi (chốt / hẹn lại / từ chối) | Có | `order.create` trả `order_id` hoặc `schedule.callback` thành công; lời agent không được tính |
| Điểm chấm tự động từ bộ đánh giá | Có | Kết quả pass/fail từng cuộc gọi của `evals/reference_eval.py` |
| Nút 👍/👎 của nhân viên | … | … |
| Khách phải nhắc lại thông tin | … | … |

### 5.2. Cơ chế cải tiến

| Cơ chế | Mức | Hiện thực |
|---|---|---|
| Knowledge Gap Loop | M1 | _(điền sau)_ |
| Exemplar Bank | M1 | Có — LLM đề xuất ví dụ từ cuộc gọi thành công, người duyệt, release bất biến, rollback ([C5_IMPROVEMENT.md](C5_IMPROVEMENT.md)) |
| Reflection | M2 | _(điền sau)_ |
| A/B test kịch bản | M2 | _(điền sau)_ |

### 5.3. Kiểm soát của con người

Thay đổi nào cần người duyệt trước khi áp dụng: _(điền sau)_.
Cơ chế quay lui khi chỉ số tụt: _(điền sau)_.

### 5.4. Vòng 0 → vòng 1 trên cùng bộ test giữ nguyên

| Chỉ số | Vòng 0 | Vòng 1 | Chênh lệch | Vòng 2 (M2) |
|---|---|---|---|---|
| Repeat-Question Rate | … | … | … | … |
| Context Carryover Rate | … | … | … | … |
| Task Success Rate | … | … | … | … |
| Hallucination Rate (giá & KM) | … | … | … | … |

Thay đổi được áp dụng giữa hai vòng: _(điền sau)_.
Trường hợp cải tiến gây hại (M2): _(điền sau)_.

---

## 6. Phân tích lỗi (≥ 10 trường hợp)

Mỗi trường hợp lấy từ trace của lần chạy chính thức ở mục 2.

| # | Kịch bản / cuộc / lượt | Chỉ số bị ảnh hưởng | Hệ thống đã làm gì | Lẽ ra phải làm gì | Nguyên nhân gốc | Hướng sửa / đã sửa |
|---|---|---|---|---|---|---|
| 1 | … | … | … | … | … | … |
| 2 | … | … | … | … | … | … |
| 3 | … | … | … | … | … | … |
| 4 | … | … | … | … | … | … |
| 5 | … | … | … | … | … | … |
| 6 | … | … | … | … | … | … |
| 7 | … | … | … | … | … | … |
| 8 | … | … | … | … | … | … |
| 9 | … | … | … | … | … | … |
| 10 | … | … | … | … | … | … |

### 6.1. Các lớp lỗi đã gặp trong quá trình phát triển

Nguồn để chọn và đối chiếu trường hợp cho bảng trên (chi tiết, số đo và cách sửa ở
[archive/KE-HOACH-TOI-UU-EVAL.md](archive/KE-HOACH-TOI-UU-EVAL.md)):

| Lớp | Mô tả | Chỉ số |
|---|---|---|
| L1 | Lượt tiếp nối nói lại nội dung lượt trước, tăng claim có thể sai | HR |
| L2 | Trả lời dài vượt nhu cầu: nói nhiều số hơn thì sai nhiều hơn | HR |
| L3 | Khách đã đồng ý nhưng hành động tạo đơn bị chặn hoặc đứt giữa chừng | TSR |
| L4 | Tra catalog trả rỗng → agent bịa thông số hoặc hỏi lại | HR, RQR |
| L5 | Lộ giới hạn nội bộ cho khách ("hệ thống chưa hỗ trợ") | Trải nghiệm |
| L6 | Xưng hô "Anh/chị" chung chung thay vì theo khách | Trải nghiệm |
| L7 | Kênh chat không có định danh kênh → không làm được hành động riêng tư | TSR |
| L8 | Bộ trích claim gán nhầm field cho câu nói đúng | Đo lường |
| L9 | Bộ nhớ đã vào ngữ cảnh nhưng agent không nói ra | CCR |

---

## 7. Ước lượng tác động kinh doanh (tiêu chí G.6)

| Giả định / chỉ số | Giá trị | Nguồn |
|---|---|---|
| Số cuộc gọi / ngày, số nhân viên | … | Case 4 của đề: 40 nhân viên, ~4.000 cuộc/ngày |
| Thời lượng hỏi lại thông tin đã có | … | Case 1: 40–60% thời lượng cuộc gọi |
| Calls-to-Close baseline → hệ thống | … → … | Mục 2.4 |
| Thời gian tiết kiệm / cuộc gọi | … | RQR × số câu hỏi × thời gian / câu |
| Chi phí LLM / cuộc gọi | … | Mục 2.4 |
| Tác động ước tính / tháng | … | |

Mô hình tính chi tiết hiện trên trang `/hieu-qua` của ứng dụng.

---

## 8. Kết luận

| Ngưỡng đề | Kết quả | Đạt? |
|---|---|---|
| RQR giảm ≥ 40% so với baseline | … | … |
| Task Success Rate ≥ 70% | … | … |
| Hallucination Rate giá ≤ 5% | … | … |
| Chứng minh cải thiện qua 2 vòng | … | … |

Hạn chế của phép đo: _(điền sau)_.
