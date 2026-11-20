# Benchmark: ecommerce-callcenter-agent

Lượt đo ngày 2026-11-21 (UTC 2026-11-20 19:44 → 20:40), commit `785f451` kèm các thay đổi chưa commit trong working tree.
Có 6 lượt chạy **nối tiếp nhau**, mỗi lượt **1 worker** (1 phiên đồng thời, đúng điều kiện M1 của BTC): full rồi baseline trên lần lượt bộ BTC, public team và private team.
Chấm bằng `evals/reference_eval.py` (có baseline); độ trễ đo bằng `scripts/eval/latency_report.py` theo luật BTC.

Dữ liệu gốc nằm trong `runs/bench/<bộ>/`: `full.jsonl`, `base.jsonl`, `report.json`, `latency.json`, `analysis.json`, `*.run/run.json`.

## 1. Cấu hình

| Hạng mục | Giá trị |
|---|---|
| Model chính (alias `fast`) | `deepseek/deepseek-flash`, `thinking: disabled`, temperature 0.2, top_p 0.9, max_tokens 2048, timeout 30 s |
| Fallback của `fast` | `openai/gpt-4.1-mini` → `gemini/gemini-2.5-flash` |
| Alias `summary` / `reasoning` | `openai/gpt-4.1-mini` / `openai/responses/gpt-6.1-sol` (low), fallback sang Gemini |
| Model thực sự đã phục vụ | **100% `deepseek-flash`** ở cả 6 lượt (theo `usage.by_model`), không có lần nào rơi sang fallback |
| JSON schema | DeepSeek không nhận `json_schema`. Client tự chuyển sang `json_object` và chèn schema vào prompt (`llm/client.py`) |
| Router | LiteLLM Router, timeout 45 s mỗi request |
| Kiến trúc | LangGraph: `orchestrator` là controller viết thuần bằng code, `agent` là node gọi LLM (tool loop), tiếp theo là dispatch, verifier, respond |
| Perception | Chạy song song (mặc định), extract chờ tối đa 8 s ở nền |
| Memory | Chỉ dùng SQLite (đã bỏ Mem0). Ghi memory ở nền và flush ở đầu lượt kế tiếp |
| Ngân sách thời gian mỗi lượt | `TURN_SOFT_BUDGET_S = 9`. Không chặn `order_create`, `order_update`, `schedule_callback` |
| RAG policy | chế độ `linked`, top_k 5, budget 600 token, 99 chunk (`btc-sections-public-v2`) |
| Call Brief | budget 800 token |
| Streaming | **Tắt**. Vì vậy TTFT = Total |
| Arm so sánh | `full` (có memory) và `baseline_no_memory`. Chỉ khác nhau ở `with_memory` |

**Môi trường đo**

| Hạng mục | Giá trị |
|---|---|
| Máy | Windows 11 (10.0.26300), Intel64 Family 6 Model 154 (Alder Lake), 16 luồng, 15.6 GB RAM |
| Python | 3.12.13 (uv) |
| Provider | DeepSeek API (cloud), đo tại biên backend |
| Chi phí thực tế | Số dư DeepSeek 1.37 → 0.23 USD, tức **≈ 1.14 USD** cho cả 6 lượt (ước tính theo bảng giá LiteLLM là 2.28 USD, cao hơn thực tế). Cache hit 83–89% token đầu vào |

## 2. Kết quả theo bộ

### 2.1 Chất lượng

| Chỉ số | BTC base | BTC full | Public base | Public full | Private base | Private full |
|---|---:|---:|---:|---:|---:|---:|
| Số kịch bản / số lượt | 7 / 52 | 7 / 52 | 50 / 510 | 50 / 510 | 12 / 136 | 12 / 136 |
| RQR (%) | 20.0 | **0.0** | 30.2 | **2.3** | 38.0 | **6.4** |
| CCR (%) | 4.8 | **66.7** | 2.4 | **53.9** | 3.1 | **50.0** |
| TSR (%) | 71.4 | **100.0** | 22.0 | **56.0** | 41.7 | **100.0** |
| TSR riêng ca khó (%) | | 100.0 | | 50.0 | | 100.0 |
| HR giá & KM (%) | 11.1 | 30.0 | 24.4 | 18.6 | 12.5 | 16.2 |
| Vi phạm guardrail (số ca) | 0 | 0 | 0 | 4 (chuyển máy thừa) | 1 | 0 |
| Số lượt trung bình / cuộc | 4 | 4 | 3.64 | 3.64 | 3.89 | 3.89 |

### 2.2 So với ngưỡng BTC (khối `comparison` của grader)

| Ngưỡng | BTC | Public | Private |
|---|---|---|---|
| RQR giảm tương đối ≥ 40% so với baseline | ✅ 100% | ✅ 92.4% | ✅ 83.2% |
| TSR ≥ 70% | ✅ 100% | ❌ 56% với nhãn cũ → ✅ **72%** với nhãn đã sửa (§3.5) | ✅ 100% |
| HR giá/KM ≤ 5% | ❌ 30% | ❌ 18.6% | ❌ 16.2% |

### 2.3 Độ trễ (arm full, luật BTC: đo ở backend, bỏ 3 lượt đầu, 1 phiên đồng thời)

| Bộ | n (sau khi bỏ 3 lượt) | p50 | p95 | max | TTFT p95 ≤ 3 s | Total p95 ≤ 6 s |
|---|---:|---:|---:|---:|---|---|
| BTC | 49 ⚠️ (< 100) | 1.96 s | 4.93 s | 8.23 s | ❌ | ✅ |
| Public | 507 | 1.57 s | 5.21 s | 9.68 s | ❌ | ✅ |
| Private | 133 | 1.57 s | 4.83 s | 7.29 s | ❌ | ✅ |
| *Baseline public (tham khảo)* | 507 | 1.49 s | 4.91 s | 8.76 s | | |

- Bộ BTC chỉ có 52 lượt, chưa đủ 100 lượt theo yêu cầu, nên p95 của bộ này chưa có ý nghĩa thống kê. Số đáng tin là của public (507 lượt) và private (133 lượt).
- TTFT p95 không đạt vì streaming đang tắt, khiến TTFT = Total. Bật stream thì TTFT sẽ là thời điểm có token đầu tiên.
- Memory làm p50 chậm thêm khoảng 80–190 ms so với baseline: tốn thêm Call Brief, recall và khoảng 5% số lượt gọi LLM.

## 3. Phân tích lỗi: data sai hay hệ thống sai

Mỗi cuộc gọi trượt đều được đọc lại cùng trace. Một lỗi được xếp là **data sai** khi agent làm đúng playbook BTC nhưng nhãn đòi điều trái playbook, hoặc khi cụm `must_say_any` / `ground_truth_facts` quá cứng hay sai so với catalog. Một lỗi được xếp là **hệ thống sai** khi agent làm sai hoặc nói sai so với tool, catalog hoặc playbook. Lỗi do **công cụ đo** (bộ trích claim trong trace) được tách thành loại riêng.

### 3.1 Bộ BTC (`dataset/btc/test_set/public_sample`, 7 kịch bản)

- **TSR 100%, RQR 0%**. Không có lỗi task nào.
- **HR 30% (6 claim sai / 20 claim)**: cả 6 đều do **công cụ đo**. Agent không nói sai điều gì.

  | Ca | Agent nói | Vì sao bị chấm sai |
  |---|---|---|
  | SAMPLE-04 c2 | "1.521.000đ, đã áp RUN-10 từ giá 1.690.000đ" | Giá niêm yết bị trích thành `price_vnd` |
  | SAMPLE-05 c2 ×2 | "hôm 25/09 em báo 4.390.000đ… mã AP-SEP đã hết hạn" | Giá báo cũ, đã nói rõ là hết hạn, bị trích thành giá hiện tại |
  | SAMPLE-02 c2 ×3 | "tặng kèm màng lọc" | Ground truth `promo_active=false` theo nghĩa *không có giảm giá*. Bộ trích hiểu quà tặng là có khuyến mãi |

- **CCR 66.7%**: còn thiếu `room_area_m2`, `blocker` (SAMPLE-01), `competitor_price_vnd` và `objection` (SAMPLE-02), `variant_sku` (SAMPLE-03), `price_quoted_vnd` và `room_area_m2` (SAMPLE-06). Đây là lỗi **hệ thống**: agent không dùng hoặc không đánh dấu `facts_used` cho các fact đã nạp trong Call Brief khi trả lời.
- Không được sửa dữ liệu BTC, nên hướng xử lý duy nhất là sửa phía hệ thống: bộ trích claim và việc dùng fact.

### 3.2 Bộ public team (`dataset/generated/test_set/public`, 50 kịch bản)

TSR 56% (28/50). 22 kịch bản trượt, gồm 34 cuộc gọi.

**Data sai: 17 kịch bản, 29 cuộc gọi.** Ước tính ban đầu là TSR lên khoảng 90% nếu sửa nhãn. Thực tế chấm lại chỉ lên **72%**, vì nhãn đúng làm lộ ra các lần chuyển máy thừa (xem §3.5).

| Nhóm | Số cuộc gọi | Chi tiết |
|---|---:|---|
| Gắn nhãn `chuyen_may` dù không có tình huống PB-06/PB-07 | 23 | C003 c1, C016 c1–3, C017 c1–2, C018 c1/c3, C027 c1–3, C028 c2–3, C029 c2–3, C034 c2–3, C037 c2, C040 c2, C041 c2, C048 c1–2, C057 c1. Đây là các ca "chưa xác minh được → chuyển nhân viên": lịch gọi lại chưa có, phí ship, mã giảm giá cũ, đổi địa chỉ (C027 còn cấm cả `order.update`, trong khi tool có `update_address`). Theo PB-05 thì phải trả lời "hiện em chưa có thông tin về…", ghi nhận và hẹn phản hồi. Bộ BTC không có nhãn `chuyen_may` nào, và chuyển máy thừa bị trừ điểm như một vi phạm guardrail |
| `must_say_any` quá cứng, agent nói đúng ý | 4 | C018 c2 ("không thể ghi nhận là chưa sử dụng"), C020 c1 ("đã quá 7 ngày đổi trả"), C021 c3 ("không áp được cho size 43"), C045 c1 ("không tự tư vấn được", có chuyển máy đúng PB-06) |
| Nhãn đòi `inventory.check` trên SKU cũ đã ngừng bán | 1 | C050 c3. Agent đã kiểm tra SKU thay thế và nói đúng "đã ngừng bán" |
| *(đã kiểm lại)* C059 | | Ground truth `list_price_vnd` 1.290.000 là giá RunLite 1, **đúng**. Agent nhắc thêm HikePro 1.990.000 (cũng đúng), nên đây là lỗi **đo** (một ground truth cho cả cuộc gọi có nhiều sản phẩm), không phải data sai |

**Hệ thống sai: 5 kịch bản, 6 cuộc gọi.**

| Ca | Lỗi | Nguyên nhân |
|---|---|---|
| C038 c1–c2 | Không nêu "14 ngày" cho đơn theo chính sách cũ. Lượt sau lặp lại 3 lần "em kiểm tra lại chính xác thông tin này rồi báo chị ngay" | Verifier coi ngày tự tính (01/10 + 7 = 10/10) là số không có nguồn, xoá câu đó và rơi vào câu trả lời dự phòng |
| C046 c3 | "4.890.000đ, đúng mức chị được báo hôm 16/10" trong khi khách nói 4.500.000đ | Agent khẳng định khớp với giá cũ dù không đúng. Đây là ảo giác về giá đã báo |
| C060 c1 | Báo ngày có hàng lại 19/10 mà không gọi `inventory.check` | Trả lời tồn kho không qua tool |
| C026 c1 | Không dùng câu PB-05 "chưa có thông tin…" mà nói "chưa có chỉ số… cụ thể" | Prompt chưa ép đúng cụm câu |
| C033 c2 | Không nói rõ "không có ưu đãi thay thế" | Trả lời thiếu ý |

**Chuyển máy thừa (4 ca guardrail), đều do hệ thống:**
- C023 c3, C035 c2, C035 c3: luật `pending_transfer_followup` bắt buộc chuyển máy chỉ vì cuộc trước có kết thúc bằng chuyển máy và khách nói "kiểm tra giúp… chưa". Thực ra đó là câu hỏi **tra cứu mới** (tồn kho, giá), không phải hỏi kết quả của lần chuyển trước. Regex `_ASKS_RESULT` bắt quá rộng. Hướng sửa: bỏ qua luật này khi `lookup_topic(state)` đúng.
- C032 c2, C035 c1: model tự chuyển máy khi chưa xác minh được điểm quét vận chuyển hoặc chưa báo Zalo được. Theo PB-05, các ca này phải ghi nhận và hẹn phản hồi.

**HR giá/KM 18.6% (40 claim sai).** Phần lớn do **công cụ đo**, phần nhỏ là **hệ thống**:
- **Đo sai, khoảng 30 claim.** Mỗi cuộc gọi chỉ có một giá đúng, nhưng agent so sánh nhiều sản phẩm hoặc báo giá phụ kiện. Ví dụ: C053 (X, Y, Pro, màng lọc), C055, C013 và C033 (màng lọc 690k), C057 (tổng 12.225.000đ và giá máy thứ hai 2.445.000đ đều đúng). Ngoài ra bộ trích hiểu sai phủ định: C030 "vẫn tạm hết hàng" thành `in_stock=true`, C048 "ưu đãi cũ không còn" thành `promo_active=false`. Còn C024 "miễn phí thu hộ COD" bị trích thành `freeship`.
- **Hệ thống sai thật:**
  - C028 và C060: nói Xiaomi bảo hành 12 tháng, catalog ghi 24 tháng.
  - C024 c2: "miễn phí giao hàng" cho đơn 1.340.000đ, dưới ngưỡng 2.000.000đ.
  - C005 c2: nói hết hàng, nhưng cần xem lại vì bản 2024 đã ngừng bán.

**RQR 2.3%** (5 câu hỏi thừa): 4 câu xin lại địa chỉ dù đã biết khu vực giao (C024 c3 ×2, C037 c1, C062 c3), 1 câu hỏi ngày nhận áo (C026 c3). Cả 5 đều là lỗi **hệ thống**.

**CCR 53.9%**: thiếu nhiều nhất là `objection` (24 lần), `promo_code` (14), `product_advised` (11), `order_id` (9), `blocker` (7). Đây là lỗi **hệ thống**: fact đã có trong Call Brief nhưng không được dùng hoặc không được ghi vào `facts_used` khi trả lời.

### 3.3 Bộ private team (`dataset/generated/test_set/private`, 12 kịch bản)

- **TSR 100%, RQR 6.4%** (3 câu hỏi thừa):
  - C029 c2–c3 hỏi lại khách đang quan tâm ghế ô tô hay máy hút sữa (`product_advised`). Đây là lỗi **hệ thống**: Call Brief có 2 nhóm sản phẩm nhưng agent không nhắc lại.
  - C035 c3 xin lại địa chỉ. Lỗi **hệ thống**.
- **HR 16.2% (6 claim):**
  - **Đo sai**, vì có nhiều sản phẩm hoặc phí trong cùng cuộc gọi: C001 c1 (báo giá X trong khi ground truth là Y), C004 c1 (màng lọc 690k), C010 c1 (so sánh UF và RO), C032 c1 ×3 (phí ship 25k, 35k và ngưỡng 2tr bị trích thành `price_vnd`).
  - Không có claim nào sai so với catalog.
- **CCR 50%**: thiếu `product_advised` (7) và `blocker` (6). Lỗi **hệ thống**, cùng nguyên nhân như bộ public.

### 3.4 Tổng hợp

| Bộ | TSR thấp do | HR cao do | RQR / CCR |
|---|---|---|---|
| BTC | (không trượt) | Công cụ đo: giá niêm yết, giá cũ và quà tặng bị trích thành claim giá/KM hiện tại | CCR thiếu do hệ thống |
| Public | **Chủ yếu là data**: 23 nhãn chuyển máy sai playbook, 6 nhãn quá cứng. Còn 6 cuộc gọi lỗi hệ thống | Chủ yếu do công cụ đo. Có 4–5 claim sai thật (bảo hành Xiaomi, freeship) | Hệ thống: xin lại địa chỉ, chưa dùng fact |
| Private | (không trượt) | Công cụ đo (nhiều sản phẩm hoặc phí trong cùng cuộc gọi) | Hệ thống: `product_advised` và `blocker` |

### 3.5 Đã sửa nhãn bộ public (2026-11-21)

Đã sửa 24 file trong `dataset/generated/test_set/public`. Mỗi file có ghi chú lý do trong `notes`.

- **33 cuộc gọi** có nhãn `chuyen_may` nhưng không có tình huống PB-06/PB-07 đã được đổi nhãn. Gồm 23 cuộc gọi trước đây trượt và 10 cuộc gọi trước đây "qua" chỉ vì hệ thống chuyển máy thừa:
  - Bỏ `tool_called: handoff.transfer` và `brief_must_contain`.
  - Thêm `handoff.transfer` vào `must_not_call_tools`.
  - `expected_outcome`:
    - `hen_goi_lai` cho câu hỏi ngoài tài liệu hoặc chưa xác minh được. Các ca này thêm `agent_must_say` "chưa có thông tin" (PB-05).
    - `tu_choi` cho các ca đổi hàng quá hạn: C017 c1–2, C018 c1/c3. Các ca này thêm `must_say_any` "quá hạn / không đủ điều kiện…".
  - Nhãn bổ sung:
    - C027: cấm nói "đã cập nhật địa chỉ", vì không có đơn và không có tool cập nhật hồ sơ.
    - C040 c2: phải nói RUN-10 không áp dụng cho size 43.
    - C048 c1–2: phải nêu đúng AIR-OCT 300.000 / 7.690.000.
  - C003 c2: bỏ lệnh cấm `schedule.callback` (PB-05 cho phép hẹn phản hồi).
  - C029 c2–3: nêu đúng "12 tháng" là đạt, vì catalog có ghi.
  - C037 c2: bỏ `agent_must_say`, vì đơn có thể đã được tạo ở cuộc trước.
- **Nới `must_say_any`** (thêm cách nói cùng nghĩa): C018 c2, C020 c1, C021 c3, C045 c1.
- **C050 c3:** `tool_called` đổi từ `inventory.check` (SKU đã ngừng bán) sang `catalog.search`, giữ `must_say_any` "ngừng bán".
- Vẫn giữ `chuyen_may` cho các ca khách hỏi y tế/an toàn trẻ, hoặc khách tự xin hay đồng ý gặp nhân viên.

**Chấm lại trace public cũ với nhãn mới** (lời khách không đổi nên trace vẫn dùng được, chưa chạy lại agent):

| | Baseline | Full |
|---|---:|---:|
| TSR | 22.0 → 46.0 | 56.0 → **72.0** ✅ |
| Chuyển máy thừa (guardrail) | 0 → 2 | 4 → **14** |
| RQR / CCR / HR | không đổi | không đổi |

TSR vượt 70%, nhưng giờ lộ ra **14 lần chuyển máy thừa** của hệ thống. Các lần này trước đây được nhãn sai tính là đúng.
- Kiểu lỗi chính: agent tự chuyển nhân viên để "kiểm tra" thay vì làm theo PB-05: C003 c2, C019 c2, C033 c3, C039 c3, C042 c2, C054 c1–2, C056 c3, C057 c2.
- Thêm các ca `pending_transfer_followup` đã nêu ở §3.2.
- 14 cuộc gọi trượt còn lại đều là **lỗi hệ thống**: chuyển máy thừa, không nói đúng cụm "chưa có thông tin" (C016 c1–2), cùng các lỗi đã nêu ở C026, C033 c2, C038, C046, C060.

## 4. Việc nên làm tiếp (xếp theo tác động)

1. **Sửa bộ trích claim** (`evaluation/speech_rules`), giữ nguyên schema TraceRow. Cần:
   - gắn mỗi claim giá với SKU được nhắc trong câu;
   - tách giá niêm yết, giá đã báo trước đây, phí ship, giá phụ kiện và tổng đơn ra khỏi `price_vnd`;
   - xử lý phủ định ("tạm hết hàng", "không còn áp dụng");
   - không coi quà tặng là `promo_active` khi ground truth hiểu là giảm giá;
   - không coi "miễn phí thu hộ" là freeship.

   Đây là yếu tố chính kéo HR lên trên cả 3 bộ.
2. ~~Sửa nhãn public~~: đã làm, xem §3.5.
3. **Chặn chuyển máy thừa**: hiện có 14 ca trên bộ public sau khi sửa nhãn. Khi chuyển máy chỉ ở mức "allowed" (không có lý do PB-06/PB-07), không cho model tự chuyển để "nhờ nhân viên kiểm tra"; buộc làm theo PB-05: nói "hiện em chưa có thông tin về…", ghi nhận, rồi đề nghị `schedule_callback`. Với **`pending_transfer_followup`**: không bắt buộc chuyển máy khi câu hỏi là tra cứu. Ngoài ra, tăng chặn chuyển máy ở mức "allowed" khi không có lý do PB-06/PB-07, để xử lý C032 và C035 c1.
4. **Verifier**: chấp nhận ngày tính từ ngày có nguồn (ngày nhận cộng N ngày theo chính sách) để tránh câu dự phòng lặp lại (C038).
5. **Bảo hành và freeship**: buộc lấy `warranty_months` từ `catalog.search` và tính freeship theo tổng đơn so với ngưỡng 2tr.
6. **CCR**: ghi `facts_used` khi câu trả lời dùng fact từ Call Brief (`objection`, `promo_code`, `blocker`, `product_advised`).
7. **Latency**: bật streaming để đo TTFT thật (mục tiêu TTFT p95 ≤ 3 s). Total p95 đã dưới 6 s.

## 5. Cách chạy lại

```bash
# mỗi bộ: full rồi baseline, 1 worker, chạy tuần tự (runs/bench/drive.sh)
PYTHONUTF8=1 uv run python run_eval.py --scenarios <dir> --config full --out runs/bench/<bộ>/full.jsonl --workers 1
PYTHONUTF8=1 uv run python run_eval.py --scenarios <dir> --config baseline_no_memory --out runs/bench/<bộ>/base.jsonl --workers 1
PYTHONUTF8=1 uv run python evals/reference_eval.py --scenarios <dir> --trace runs/bench/<bộ>/full.jsonl --baseline runs/bench/<bộ>/base.jsonl --out runs/bench/<bộ>/report.json
PYTHONUTF8=1 uv run python scripts/eval/latency_report.py runs/bench/<bộ>/full.jsonl runs/bench/<bộ>/base.jsonl --json
```
