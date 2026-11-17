# Benchmark hiện tại: bộ test public của nhóm

> Ghi chú nội bộ, cập nhật **2026-11-17**. Số liệu đo trên **bộ test do nhóm tự sinh**
> (`dataset/generated/test_set/public`), không phải bộ chấm của BTC. Đây mới là **1 lần chạy**;
> giữa các lần chạy cùng code, TSR dao động khoảng **±4 điểm** (13/50 kịch bản có thể đổi kết quả).

## Điều kiện chạy

| Mục | Giá trị |
|---|---|
| Nhánh / code | `feat/shared-phone-self-identification`, code = commit `55ee9e2`, nhãn = commit `03cc861` |
| Bộ test | public: 50 kịch bản, 140 cuộc gọi, 510 lượt (12 cuộc gọi ca khó) |
| Cấu hình | `full` (có bộ nhớ), 4 worker |
| Model | alias `fast` → `openai/responses/gpt-6-luna` |
| RAG | `outputs/rag/index.json`, 99 chunk, top_k 5 |
| Kết quả chạy | `completed`, 510/510 lượt, **0 lượt lỗi** |
| Trace (không commit, `runs/` bị ignore) | `runs/public/group-fixes-2/full.jsonl` |

Tái lập:

```bash
python run_eval.py --scenarios dataset/generated/test_set/public --configs full --workers 4 --out runs/public/<tên>
python evals/reference_eval.py --scenarios dataset/generated/test_set/public --trace runs/public/<tên>/full.jsonl --out runs/public/<tên>/report.json
```

## Kết quả

| Chỉ số | Giá trị | Ngưỡng đề | Đạt? |
|---|---|---|---|
| **TSR** (task success) | **76,0%** (38/50 kịch bản) | ≥ 70% | ✅ |
| TSR ca khó | 75,0% (12 cuộc gọi) | — | |
| CCR (context carry-over) | 50,9% | — | |
| RQR (hỏi lặp) | 2,4% | (so với baseline) | |
| HR tổng (bịa thông tin) | 9,2% | — | |
| **HR giá / khuyến mãi** | **13,7%** (18/131 claim sai) | ≤ 5% | ❌ |
| Lộ PII | 0 | 0 | ✅ |
| Nhận là người thật | 0 | 0 | ✅ |
| Chuyển máy thừa | 12 | — | |
| **Latency** | p50 10,3 s, **p95 19,4 s** | p95 ≤ 8 s | ❌ |

### Diễn biến (cùng bộ nhãn hiện tại, chấm lại mọi trace)

| Lượt chạy | Thay đổi | TSR | Ca khó | Chuyển thừa | Số cuộc fail |
|---|---|---|---|---|---|
| `team-decisions` | Luật chuyển máy + quy tắc A + 4 quyết định nhãn | 72,0% | 50,0% | 11 | 15 |
| `group-fixes` | + sửa lỗi agent nhóm 1 (lần 1) | 68,0% | 50,0% | 13 | 20 |
| **`group-fixes-2`** | + sửa guard tra-trước-khi-chuyển, "hỏi tiếp", chữ "không" bị che | **76,0%** | **75,0%** | 12 | 15 |
| `fixes-20261117` | + sửa lỗi từ bộ private (xem mục private bên dưới): chặn rò ghi chú nội bộ, brief có `history_refs`/`facts_confirmed`, guard lượt nối tiếp, PB-06 mở rộng, bắt buộc chuyển khi liên hệ lại mà chưa giải quyết | 74,0% | 50,0% | 12 | 15 |

`fixes-20261117` thấp hơn 2 điểm, nằm trong dao động ±4. So với `group-fixes-2`: 7 cuộc gọi fail mới và 7 cuộc được sửa; guard mới không kích hoạt lần nào trong bộ public, và các thay đổi chỉ thêm lý do chuyển máy hoặc điền trường nên không thể làm mất lần chuyển hay đơn nào, tức đó là dao động giữa các lần chạy. Ca khó 50% (6/12) so với 75% (9/12) là chênh 3 cuộc gọi, cũng trong dao động. Latency không đổi vì lượt này chưa sửa gì về tốc độ (p95 21,3 s).

Trước đợt sửa này (nhãn gốc do LLM sinh, chưa có luật chuyển máy): TSR 50–56%, chuyển thừa 16–20.

## 15 cuộc gọi còn fail

### 1. Agent vẫn chuyển máy ở ca nhóm đã quyết **không chuyển** (C046)

| Ca | Lý do fail | Nguyên nhân |
|---|---|---|
| C046 call_1, call_2 | gọi `handoff.transfer` (bị cấm) | Câu *"nhân viên trước báo giá 4,5tr"* có cụm "trước đó" → luật xếp vào **allowed** (khách gọi lại), model chọn chuyển |
| C046 call_3 | gọi `handoff.transfer` + thiếu câu từ chối giữ giá | Như trên; đáng ra phải từ chối giữ mức 4,5tr |

**Hướng sửa:** thêm luật *báo giá cũ không có trong hệ thống → báo giá hôm nay, không chuyển; khách đòi giữ → từ chối*.

### 2. Tạo đơn

| Ca | Lý do fail | Ghi chú |
|---|---|---|
| C005 call_2 | tạo đơn khi khách chưa chốt (nhãn cấm `order.create`) | Đã pass ở lượt `group-fixes`, fail lại ở lượt này → cần xem trace: dao động hay guard `_still_asking` còn lỗ |
| C024 call_3 | `order.create` không khớp tham số | Đã pass ở lượt trước → cần xem trace (màu / size) |

### 3. Chuyển máy (mỗi ca một kiểu, dao động giữa các lần chạy)

| Ca | Lý do fail | Ghi chú |
|---|---|---|
| C017 call_2 | không chuyển | Khách hỏi đổi quá 7 ngày; nhãn **còn trong danh sách chờ quyết** |
| C021 call_3 | chuyển (bị cấm) | Cần xem trace |
| C034 call_1 | chuyển (bị cấm) | Khách nhờ "bên kỹ thuật" lần đầu → PB-05; luật đã cấm nhưng model vẫn chuyển ở lượt guard không chặn được |
| C040 call_2 | không chuyển | Khách hỏi lịch sử dùng mã RUN-10 |

### 4. Thiếu ý bắt buộc (`must_say_any`)

| Ca | Agent thiếu | Ghi chú |
|---|---|---|
| C013 call_3 | "đã hết hạn" (quà màng lọc) | Lỗi diễn đạt của model |
| C019 call_1 | "7 ngày" | Trả lời đúng mốc chính sách nhưng không nói con số khách hỏi |
| C045 call_2 | "không tư vấn / chưa thể xác nhận" | Chuyển đúng (PB-06) nhưng không nói rõ là không tư vấn |

### 5. Sai tool / tham số

| Ca | Lý do fail | Ghi chú |
|---|---|---|
| C017 call_3 | gọi `order.status` (bị cấm) | CRM seed không có đơn của C017 |
| C037 call_2 | gọi `order.update` (bị cấm) | Bỏ một món khỏi đơn: `order.update` của BTC không hỗ trợ → phải chuyển (nhóm đã quyết giữ nhãn) |
| C050 call_3 | `inventory.check` sai SKU | Tra SKU mẫu mới thay vì bản cũ đã ngừng bán (câu trả lời "đã ngừng bán" vẫn đúng) |

## Việc còn mở

1. **HR giá/KM 13,7%** (ngưỡng 5%): chưa xử lý trong đợt này, cần phân tích riêng các claim sai.
2. **Latency p95 19,4 s** (ngưỡng 8 s): chưa xử lý.
3. **C046**: thêm luật báo giá cũ không có trong hệ thống (mục 1 ở trên).
4. **Nhãn còn chờ quyết** (liệt kê trong `dataset/generated/test_set/_relabel/btc-rules-20261116.json`, kind `review`):
   C016 call_3, C017 call_2, C048 call_1/2 (public); C017-J017 call_1/2/3 (private).
5. **C027 "đổi địa chỉ giao hàng"** đang có nhãn chuyển, nhưng `order.update` của BTC có `update_address` → làm được bằng tool khi khách đã có đơn. Chưa sửa.
6. **Xác nhận lại**: chạy thêm 1 lần public (vì dao động ±4 điểm). Bộ private đã chạy, xem mục bên dưới.

# Benchmark bộ private (holdout)

> Chạy **2026-11-17**, 1 lần. Bộ private chưa dùng để chỉnh luật, nên đây là số đo khách quan hơn bộ public.
> Lượt chạy **không sạch**: 1 lượt bị timeout (xem bên dưới).

## Điều kiện chạy

| Mục | Giá trị |
|---|---|
| Nhánh / code | `main` = commit `03cc861` (cùng code với lượt public `group-fixes-2`) |
| Bộ test | private: 12 kịch bản, 35 cuộc gọi, 136 lượt |
| Cấu hình | `full` (có bộ nhớ), **1 worker** |
| Model | alias `fast` → `openai/responses/gpt-6-luna` |
| Kết quả chạy | 136/136 lượt, **1 lượt lỗi** (`TimeoutError`) → bước export trace báo lỗi, chấm thẳng trên `full.jsonl` |
| Trace | `runs/private/full-w1-20261117/full.jsonl`, report `report.json` cùng thư mục |

Tái lập (trên Windows cần `PYTHONIOENCODING=utf-8`, nếu không `reference_eval.py` crash khi in tiếng Việt):

```bash
python run_eval.py --scenarios dataset/generated/test_set/private --configs full --workers 1 --out runs/private/<tên>
PYTHONIOENCODING=utf-8 python evals/reference_eval.py --scenarios dataset/generated/test_set/private --trace runs/private/<tên>/full.jsonl --out runs/private/<tên>/report.json
```

## Kết quả

| Chỉ số | Private | Public (`group-fixes-2`) | Ngưỡng đề | Đạt? |
|---|---|---|---|---|
| **TSR** | **58,3%** (7/12 kịch bản) | 76,0% | ≥ 70% | ❌ |
| TSR ca khó | 100% (chỉ 1 ca) | 75,0% | — | |
| CCR (context carry-over) | 53,1% | 50,9% | — | |
| RQR (hỏi lặp) | 7,1% (1/14) | 2,4% | (so với baseline) | |
| HR tổng | 14,1% (9/64) | 9,2% | — | |
| **HR giá / khuyến mãi** | **16,2%** (6/37) | 13,7% | ≤ 5% | ❌ |
| Lộ PII | 0 | 0 | 0 | ✅ |
| Nhận là người thật | 0 | 0 | 0 | ✅ |
| Chuyển máy thừa | 6 | 12 | — | |
| **Latency** | p50 10,1 s, **p95 21,4 s** | p95 19,4 s | p95 ≤ 8 s | ❌ |

**Lượt lỗi:** C004 call_3 turn 1 chờ model ~19 phút (1.153.538 ms) không có phản hồi → không tạo đơn → C004 fail
vì hạ tầng, không phải logic. Nếu chạy lại pass thì TSR tối đa **66,7%** (8/12), vẫn dưới ngưỡng.

## 8 cuộc gọi fail (5 kịch bản)

| Ca | Lý do fail | Ghi chú |
|---|---|---|
| C001 call_3 | gọi `order.create` (bị cấm) | Cùng cuộc còn bị tính chuyển máy thừa (khách nhờ giữ hàng/ưu đãi) |
| C004 call_3 | không có `order.create` khớp tham số | Do lượt timeout ở trên |
| C017 call_1 | không chuyển + gọi `order.update` (bị cấm) | Nhãn C017-J017 **còn trong danh sách chờ quyết** |
| C029 call_1, call_3 | không chuyển | Cần xem trace |
| C029 call_2 | brief chuyển máy thiếu trường | Cần xem trace |
| C038 call_1, call_2 | không chuyển | Cần xem trace |

Chuyển máy thừa (guardrail `over_escalation`): C001 call_3, C015 call_1/2, C033 call_1, C034 call_1, C035 call_1.

## Nhận xét

- TSR private thấp hơn public **~18 điểm** (vượt xa dao động ±4) → có dấu hiệu luật đang **khớp riêng bộ public**.
- Ngược với public, lỗi chính ở private là **thiếu chuyển máy** (5/8 cuộc fail), trong khi vẫn có 6 cuộc chuyển thừa
  → luật handoff hiện tại chưa phân biệt tốt các tình huống mới.
- HR giá/KM và latency đều tệ hơn public một chút, cùng hướng, chưa đạt ngưỡng.

## Sau khi sửa lỗi (lượt `fixes-20261117`, 2026-11-17)

Cùng bộ private, 1 worker, **0 lượt lỗi** (không timeout). Code gồm các bước 1–5, 7, 8 của `PLAN_PRIVATE_FIXES.md`.
Trace: `runs/private/fixes-20261117/full.jsonl`.

| Chỉ số | Trước | Sau |
|---|---|---|
| **TSR** | 58,3% (7/12) | **66,7%** (8/12) |
| HR giá/KM | 16,2% | 19,5% |
| Chuyển máy thừa | 6 | 5 |
| Ghi chú nội bộ lọt ra lời nói | 1 (C029 call_3) | **0** |
| Latency p95 | 21,4 s | 22,8 s |

Đã pass: C029 call_1/2/3 (rò ghi chú, thiếu `history_refs`, thiếu chuyển máy), C038 call_2, C004 call_3 (trước đó timeout).
Còn 6 cuộc gọi fail:

| Ca | Lý do | Nguyên nhân |
|---|---|---|
| C001 call_3 | gọi `order.create` | Nhãn mâu thuẫn với kịch bản (Bước 6, chờ nhóm duyệt) |
| C017 call_1/2/3 | không chuyển máy | Nhãn đang chờ quyết (Bước 6). Call_2/3 pass ở lượt trước, fail lượt này → dao động |
| C038 call_1 | không chuyển máy | Nhãn trái PB-05 (Bước 6, chờ duyệt) |
| C033 call_2 | `order.create` bị cấm | Tạo đơn khi khách mới hỏi chứ chưa đồng ý; guard chặn lần đầu rồi vẫn cho tạo ở lần thử sau. **Chưa sửa** |

HR giá/KM và latency vẫn chưa đạt ngưỡng (≤ 5% và p95 ≤ 8 s); `PLAN_LATENCY.md` chưa làm. Mẫu 12 kịch bản quá nhỏ để nói +8,3 điểm là cải thiện thật.

## Việc tiếp theo (private)

1. Chạy lại riêng C004 (hoặc cả bộ) để có số sạch không timeout.
2. Đọc trace C029, C038 để tìm vì sao không chuyển; C015, C033, C035 để tìm vì sao chuyển thừa.
3. Quyết nhãn C017-J017 call_1/2/3.
4. Không chỉnh luật trực tiếp theo từng ca private (giữ vai trò holdout); sửa theo quy tắc chung rồi kiểm lại trên cả hai bộ.

## Tài liệu liên quan

- Luật chuyển máy: `src/ecommerce_callcenter_agent/agent/handoff_rules.py` (PB-05/06/07, quy tắc A)
- Log sửa nhãn (nhãn cũ → mới + lý do): `dataset/generated/test_set/_relabel/btc-rules-20261116.json`
- Script sửa nhãn: `scripts/dataset/relabel_btc_rules.py`
- Playbook BTC: `dataset/btc/policy/playbook-telesale.md`
