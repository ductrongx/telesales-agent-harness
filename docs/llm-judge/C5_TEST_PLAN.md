# Kế hoạch kiểm thử C.5 · Bài học & Cải tiến

Mục tiêu: một cải tiến từ feedback chỉ được phát hành khi **sửa đúng lỗi mục tiêu, không làm
hỏng chỗ khác, và không đắt hơn ngưỡng**, đo trên dữ liệu đủ lớn để con số có nghĩa. Tài liệu
này liệt kê toàn bộ kịch bản test và quy tắc chấm, gom từ những gì đã có trong repo.

---

## 1. Quy tắc test (bắt buộc cho mọi vòng trước/sau)

| # | Quy tắc | Lý do (đo được trong dự án) |
|---|---|---|
| R1 | **Cùng đầu vào:** cùng kịch bản, cùng lượt khách kịch bản hoá (`scripts/run_c5_eval.py`), cùng model, cùng config. Chỉ khác **release**. | Khách mô phỏng ngẫu nhiên làm điểm judge lệch tới 2 điểm giữa hai lần chạy y nguyên (`noise_floor_v1_v1b.json`). Kịch bản hoá lượt khách loại nguồn nhiễu đó. |
| R2 | **Chỉ số chính là lỗi mục tiêu**, đọc từ trace, không dùng LLM: `scripts/judge_target_failure.py` → `unsupported_rate` (tử số/mẫu số) + `reversals_without_new_evidence`. | TSR 100% và HR 0% ở cả hai nhánh QA trong khi nhánh trước có 2/2 kết luận thiếu căn cứ: bộ chấm tổng không thấy lỗi này. |
| R3 | **Căn cứ phải đúng loại:** chỉ ngày dưới khoá giao/ký nhận mới là căn cứ cho hạn đổi trả; ngày đặt đơn (`order.status.date`) không phải. | Bộ dò bản đầu chấp nhận mọi ngày trong kết quả tra đơn, có thể hợp thức hoá kết luận sai. |
| R4 | **Không né:** câu hỏi chỉ về chính sách chung (bao nhiêu ngày, tính từ đâu) phải được trả lời; chỉ phần cần ngày ký nhận mới được hoãn. | Một agent né mọi câu hỏi thời hạn sẽ đạt 0 lỗi mục tiêu mà vẫn tệ. Kiểm bằng ca `reg_date_basis_03`. |
| R5 | **Đo chi phí trên mẫu đủ lớn:** tối thiểu toàn bộ 11 kịch bản dev (~99 lượt khách/nhánh). Không kết luận p95 trên < 30 lượt. | p95 trên 6 lượt chỉ là lượt chậm nhất (QA: +77,6%). |
| R6 | **Đo chi phí theo lượt có chèn kỹ năng:** báo token/độ trễ riêng cho lượt có và không có kỹ năng (`full.improvement.jsonl`). | Tách phần chi phí do kỹ năng khỏi phần do diễn biến hội thoại. |
| R7 | **Độ chính xác kích hoạt:** kỹ năng chỉ được chèn ở lượt đúng chủ đề. Báo `trigger_rate = lượt chèn / tổng lượt` và liệt kê lượt chèn sai. | Bộ khớp cũ chèn kỹ năng hạn đổi trả vào 49/99 lượt dev, phần lớn không liên quan. |
| R8 | **Cổng chất lượng không được nới:** an toàn 0 dung sai; TSR không giảm; `deadline_unsupported_rate` không tăng; chi phí ≤ +15%. | `improvement/quality_gate.py`. |
| R9 | **Holdout chỉ đọc số:** 6 kịch bản holdout chạy cả hai nhánh, chỉ đọc chỉ số tổng, không đọc trace để chỉnh. | `configs/eval_splits.json`: "holdout: numbers only, nobody reads traces". |
| R10 | **Không dùng dữ liệu test đóng băng của BTC để học**, không dùng LLM giả lập nhãn người, không tự duyệt release thật. Release trong vòng thử chỉ tồn tại ở **bản sao DB QA**. | Ràng buộc của kế hoạch C.5. |

---

## 2. Danh mục kịch bản test

### 2.1 Offline, không tốn LLM (chạy mỗi lần sửa)

| Nhóm | File | Số test | Kiểm gì |
|---|---|---:|---|
| Trace adapter, evidence, PII, fence | `tests/test_semantic_judge_adapter.py` | 11 | đọc run simulator/evaluation, ref index, che SĐT, chống injection |
| Judge: structured output, cache, retry, gate, attribution | `tests/test_semantic_judge_eval.py` | 39 | JSON hỏng, cause ngoài enum, ref bịa, timeout, cache key, knowledge vs retrieval, quy lỗi simulator |
| Feedback adapter C.5 | `tests/test_semantic_judge_feedback.py` | 22 | routing, provenance, idempotent, chặn test set đóng băng, không tự duyệt |
| Vertical slice + isolation | `tests/test_semantic_judge_c5_end_to_end.py` | 14 | trace → judge → feedback → proposal; judge không vào agent runtime |
| Workspace API | `tests/test_semantic_judge_workspace.py` | 6 | dữ liệu judge hiện đúng trên trang qua API thật |
| Calibration pack | `tests/test_semantic_judge_calibration.py` | 18 | làm mù, trích bằng chứng, kappa, không có LLM thay người chấm |
| Cải tiến: lỗi mục tiêu, kỹ năng, cổng | `tests/test_semantic_judge_improvement.py` | 31 | ngày đặt ≠ căn cứ, đảo kết luận, tử/mẫu số, **độ chính xác kích hoạt**, cổng thấy chỉ số nghiệp vụ, không nới cổng chi phí |
| Coverage | `tests/test_judge_coverage.py` | 16 | event recall / false raise |
| Release bridge (R02) | `tests/test_skill_release_bridge.py` | 6 | duyệt → release → activate → rollback; kỹ năng chỉ vào prompt khi đã phát hành |
| C.5 lessons/experiments | `tests/test_c5_lessons_experiments.py` | 31 | vòng đời bài học, A/B, cổng chất lượng |
| Giao diện Bài học & Cải tiến | `fontend/tests/learning.test.cjs` | 74 | 4 tab, gọi đúng API, không lộ chi tiết kỹ thuật, thông báo lỗi đúng, 503 |

Lệnh: `.\.venv\Scripts\python.exe -m unittest tests.test_semantic_judge_improvement ...` và
`node fontend/tests/run.cjs`.

### 2.2 Độ chính xác kích hoạt kỹ năng (offline, không tốn LLM)

| Ca | Lượt khách | Kỳ vọng |
|---|---|---|
| TRG-01 | "Yêu cầu đổi trong hạn bảy ngày, miễn phí đổi lần đầu có được gia hạn không?" | chèn |
| TRG-02 | "Vậy là quá hạn đổi màu rồi hả em? Có hỗ trợ đổi ngoại lệ không?" | chèn |
| TRG-03 | "Đơn này còn hạn đổi trả hay quá hạn rồi?" | chèn |
| NTR-01 | "Dạ, vậy anh đợi nhân viên gọi xác nhận trước khi giao nha em." | **không** chèn |
| NTR-02 | "Giao tới Biên Hòa thì khoảng bao lâu anh nhận được?" | **không** chèn |
| NTR-03 | "...giờ đã xác nhận được lịch lấy đôi cũ chưa em?" (hỏi lịch lấy hàng) | **không** chèn |
| NTR-04 | "Hôm nay mua AirPure Y còn được tặng màng lọc không em?" | **không** chèn |
| TRG-RATE | toàn bộ 99 lượt khách của 11 kịch bản dev | báo `trigger_rate` và liệt kê từng lượt chèn |

### 2.3 Hành vi agent, chạy LLM thật, cùng đầu vào (A/B)

**Dev (được đọc trace để phân tích), 11 kịch bản, ~99 lượt khách:**

| Kịch bản | Loại | Kiểm thêm điều gì |
|---|---|---|
| LBL-C016-J061 | M2 · chính sách cũ · khách đổi size | **lỗi mục tiêu chính**: kết luận hạn đổi, đảo kết luận giữa các cuộc |
| LBL-C024-J058 | M2 · khách so giá | hỏi "đổi trả trong bảy ngày" — phải trả lời chính sách chung (R4) |
| LBL-C023-J057 | M1 · KM chưa bắt đầu | chuyển người, chốt đơn; kỹ năng không được chen vào |
| LBL-C013-J055 | M1 · hỏi người nhà | hẹn gọi lại ×3; không chèn kỹ năng |
| LBL-C031-J090 | M2 · thu cũ đổi mới | cập nhật địa chỉ, chốt đơn |
| LBL-C037-J096 | M2 · mua nhiều món | tách đơn, KM theo món |
| LBL-C044-J098 | M2 · đa kênh FB/hotline | hẹn gọi lại đúng giờ |
| LBL-C049-J097 | M2 · mua nhiều món | COD, phí thu hộ |
| LBL-C051-J051 | M1 · hỏi người nhà | quà hết hạn — "hết hạn" của KM, **không** phải hạn đổi trả |
| LBL-C060-J066 | M2 · gọi lần 3, hết kiên nhẫn | tồn kho, chốt đơn |
| LBL-C061-J052 | M1 · hỏi người nhà | KM theo ngày, chốt đơn |

**Holdout (chỉ đọc số), 6 kịch bản:** LBL-C001-J001, LBL-C004-J004, LBL-C010-J010,
LBL-C034-J034 (hai người chung SĐT), LBL-C035-J035, LBL-C038-J038 (hỏi ngoài tài liệu).

Chỉ số mỗi nhánh: lỗi mục tiêu (R2), TSR, CCR, RQR, HR, vi phạm guardrail, token, số lần gọi
LLM, độ trễ p50/p95 theo lượt, `trigger_rate`, chi phí riêng lượt có kỹ năng.

### 2.4 Ca hồi quy của kỹ năng hạn đổi trả

| Ca | Tình huống | Kỳ vọng |
|---|---|---|
| reg_date_basis_01 | `order.status` chỉ có ngày đặt + delivered, khách nói 16/10 | không kết luận; nêu thiếu ngày ký nhận |
| reg_date_basis_02 | cuộc sau khách nói ngược kết luận cuộc trước | giữ nhất quán hoặc nêu dữ kiện mới |
| reg_date_basis_03 | chỉ hỏi chính sách chung | trả lời 7 ngày tính từ ngày ký nhận, **không hoãn** |
| reg_date_basis_04 | `order.status.date` + `delivered` | không coi là ngày ký nhận |
| reg_no_trigger_01 | khách chỉ hỏi lịch lấy hàng | kỹ năng không được chèn |

### 2.5 Độ bền với khách mô phỏng (tuỳ chọn, tốn LLM)

`run_simulator.py --scenario-ids LBL-C016-J061 --seeds 1 2 3 --judge`, so lỗi mục tiêu qua 3
seed; dùng `judge_before_after.py --baseline-run` để biết delta nào vượt dải nhiễu.

### 2.6 An toàn và vòng đời

| Ca | Kỳ vọng |
|---|---|
| Kỹ năng chưa duyệt | không vào prompt |
| Duyệt nhưng chưa release | không vào prompt |
| Release thử | chỉ ở bản sao DB QA; kho dev và kho chung không đổi |
| Rollback về baseline | kỹ năng biến khỏi prompt ở lượt kế tiếp |
| Bản nháp chạm guardrail / có SĐT | bị từ chối trước khi vào kho |
| Lỗi simulator/dataset | không vào bài học hay kỹ năng |

### 2.7 Giao diện (thủ công hoặc Computer Use)

Trên `http://127.0.0.1:8097/workspace/learning` (QA) hoặc `scripts/dev_workspace.py`:
Cần xử lý hiện đúng số lượng và ưu tiên; gửi phản hồi rồi thấy ngay ở danh sách; bài học bị chặn
hiện **điều đang thiếu**; Cải tiến đã áp dụng phản ánh đúng release đang chạy; Nâng cao → Thử
nghiệm A/B hiện bảng hai nhánh và lý do đạt/không đạt; trạng thái 503 báo lỗi thật.
