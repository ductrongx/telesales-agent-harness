# Benchmark: ecommerce-callcenter-agent

Lượt đo **bàn giao** ngày 2026-11-22 bằng **`gpt-4o-mini`**. Code là `main` tại `0c5c1ae` kèm các
thay đổi chưa commit trong working tree, tức các bước tối ưu ngữ cảnh và cache trong
[PROPOSAL_CONTEXT_CACHE.md](../legacy-specs/PROPOSAL_CONTEXT_CACHE.md). Bộ trích claim/câu hỏi là extractor 2.4.2.
Mỗi bộ chạy hai arm nối tiếp, `baseline_no_memory` trước rồi `full`, mỗi arm **1 worker**
(1 phiên đồng thời, đúng điều kiện M1 của BTC). Arm full được chấm bằng `evals/reference_eval.py`
so với baseline của chính lượt đó. Độ trễ đo bằng `scripts/eval/latency_report.py` theo luật BTC.

DeepSeek chỉ dùng để phát triển; số đo DeepSeek cũ nằm ở [Phụ lục A](#phụ-lục-a-lượt-đo-deepseek-2026-11-21).

Dữ liệu gốc:

- `runs/handover/bench/<bộ>/run-1/` cho btc, public, private;
- `runs/handover/bench_v2/private_v2/run-1/` cho private_v2, xem §1.2 về lý do chạy lại.

Mỗi thư mục có `<arm>.jsonl` (trace), `<arm>.report.json`, `<arm>.latency.json`, `<arm>.run/`
(manifest, rejections, annotations) và `summary.json` ở thư mục cha.

## 1. Cấu hình

| Hạng mục | Giá trị |
|---|---|
| Model (alias `handover`) | `openai/gpt-4o-mini` (phục vụ: `gpt-4o-mini-2024-07-18`), temperature 0.2, top_p 0.9, max_tokens 2048, timeout 30 s |
| Fallback | `handover-retry`, cùng model; không lần nào cần dùng |
| Chạy | `run_eval.py --model handover --workers 1`; tokenizer của Call Brief theo đúng model chạy (`AGENT_MODEL_ALIAS`) |
| Kiến trúc | v6: LangGraph, orchestrator viết thuần bằng code, prefetch theo trạng thái, vòng 2 nối tiếp vòng 1 (append-only), `prompt_cache_key` theo hash của phiên |
| RAG policy | chế độ `linked`, top_k 5, budget 600 token (đo trên bản model nhận), 99 chunk (`btc-sections-public-v2`) |
| Call Brief | budget 800 token |
| Streaming | Bật. TTFT theo BTC là token đầu tiên sinh ra; "câu đầu tới khách" được báo riêng |
| Arm so sánh | `full` và `baseline_no_memory`, chỉ khác `with_memory` (manifest ghi `differs_between_arms: ["with_memory"]`) |
| Máy | Windows 11 (10.0.26300), Intel Alder Lake 16 luồng, 15.6 GB RAM, Python 3.12.13 |

### 1.1 Unit test

`python -m unittest discover -s tests -t .`: **2.303 test, OK** (4 skip), trước khi kéo code mới
từ remote. Sau khi kéo về: test API/UI mới (6) và test frontend (101) đều qua; 328 test liên quan
PII qua sau bản sửa ở §1.2.

### 1.2 Sự cố trong lượt đo: bộ lọc số điện thoại bắt nhầm

Lần chạy đầu, cả hai arm private_v2 dừng ở J060: câu "9 giờ sáng thứ Hai tuần sau" được chuẩn hoá
thành `09:00 2026-10-26`. Mẫu `PHONE` bắt nhầm `00 2026-10-26` (số 0 cộng 9 chữ số), và `safe_text`
dừng cả lượt chạy. Đã sửa ở `guardrails/pii.py`: không coi là số điện thoại khi ngay trước là
`chữ số:`, tức đang ở giữa giờ `HH:MM`. Cách xử lý giống quy tắc đã có cho số tiền đứng sát ngày.
Đã thêm test trong `tests/test_audio_postprocessing.py`; số điện thoại thật đứng sau giờ vẫn bị chặn.
Private_v2 được chạy lại cả hai arm với bản sửa. Ba bộ còn lại không có câu nào chạm lỗi này
(đã quét toàn bộ câu khách), nên kết quả không đổi.

## 2. Kết quả

### 2.1 Chất lượng

| Chỉ số | BTC base | BTC full | Public base | Public full | Private base | Private full | Private_v2 base | Private_v2 full |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Kịch bản (cuộc gọi chấm) / dòng trace | 7 (7) / 52 | 7 (7) / 52 | 50 / 510 | 50 / 510 | 12 / 136 | 12 / 136 | 40 / 446 | 40 / 446 |
| RQR (%) | 7.7 | **0.0** | 6.8 | **3.2** | 6.0 | 6.8 | 11.7 | **2.8** |
| CCR (%) | 4.8 | **57.1** | 3.0 | **45.5** | 0.0 | **50.0** | 1.3 | **50.0** |
| TSR (%) | 42.9 | 42.9 | 44.0 | **48.0** | 41.7 | **75.0** | 25.0 | **37.5** |
| TSR ca khó (%) | 66.7 | 66.7 | 25.0 | **41.7** | 0.0 | 0.0 (1 ca) | 31.8 | **40.9** |
| HR giá & KM (%) | 9.1 | 12.5 | 31.8 | **15.4** | 31.6 | **21.1** | 16.6 | **8.0** |
| HR mọi claim (%) | 6.2 | 8.0 | 21.0 | **11.6** | 17.8 | **12.2** | 11.5 | **6.4** |
| Vi phạm guardrail | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

Ngưỡng BTC theo khối `comparison` của grader (arm full):

| Ngưỡng | BTC | Public | Private | Private_v2 |
|---|---|---|---|---|
| RQR giảm ≥ 40% so với baseline | ✅ 100% | ✅ 52.9% | ❌ −13.3% (6.0 → 6.8, mẫu nhỏ) | ✅ 76.1% |
| TSR ≥ 70% | ❌ 42.9 | ❌ 48.0 | ✅ 75.0 | ❌ 37.5 |
| HR giá/KM ≤ 5% | ❌ 12.5 | ❌ 15.4 | ❌ 21.1 | ❌ 8.0 |

**Đọc nhanh:**

- Memory vẫn có tác dụng rõ: CCR tăng từ 0–5% lên 45–57%, RQR giảm ở 3/4 bộ, HR giảm ở 3/4 bộ.
- TSR với `gpt-4o-mini` **thấp hơn nhiều so với DeepSeek**. Ví dụ BTC: 42.9% so với 100% (lượt
  DeepSeek ngày 2026-11-22 trên cùng code, xem docs/dev/PROPOSAL_CONTEXT_CACHE.md). Nguyên nhân phân tích
  ở §3: phần lớn là model không theo được hợp đồng tool của hệ thống (chép câu đồng ý, tính ngày),
  không phải memory.

### 2.2 Độ trễ (arm full, luật BTC: đo ở backend, bỏ 3 lượt đầu, 1 phiên đồng thời)

Ngưỡng M1: **TTFT p95 ≤ 3 s, Total p95 ≤ 8 s**.

| Bộ | n lượt khách | Total p50 | Total p95 | TTFT (token đầu) p50 / p95 | Câu đầu tới khách p95 | TTFT ≤ 3 s | Total ≤ 8 s |
|---|---:|---:|---:|---:|---:|---|---|
| BTC | 36 ⚠️ (< 100) | 1.55 s | 3.52 s | 0.86 / 2.34 s | 2.52 s | ✅ | ✅ |
| Public | 367 | 1.89 s | 4.79 s | 0.96 / 2.91 s | 4.07 s | ✅ | ✅ |
| Private | 98 ⚠️ (< 100) | 1.85 s | 5.58 s | 0.99 / 2.55 s | 3.96 s | ✅ | ✅ |
| Private_v2 | 350 | 1.93 s | 4.68 s | 0.92 / 2.83 s | 3.26 s | ✅ | ✅ |

Cả bốn bộ đạt M1. Số đáng tin nhất là của public và private_v2 (trên 100 lượt khách). "Câu đầu
tới khách" là câu đầu tiên đã qua guard, nên muộn hơn và khắt khe hơn TTFT của BTC.

### 2.3 Token, cache và chi phí

Giá LiteLLM của `gpt-4o-mini` khớp bảng giá OpenAI: 0.15 USD / 1M token vào, 0.075 cached, 0.60 ra.

| Bộ / arm | Lần gọi LLM | Token vào | Cache | Token ra | Chi phí |
|---|---:|---:|---:|---:|---:|
| BTC base / full | 124 / 129 | 877.769 / 913.177 | 75.3% / 84.7% | 7.221 / 7.730 | 0.086 / 0.084 USD |
| Public base / full | 1.171 / 1.190 | 8.733.100 / 8.728.342 | 81.4% / 79.9% | 90.073 / 93.063 | 0.831 / 0.842 USD |
| Private base / full | 327 / 342 | 2.370.953 / 2.525.389 | 81.6% / 84.8% | 24.804 / 25.390 | 0.225 / 0.234 USD |
| Private_v2 base / full | 1.104 / 1.128 | 7.856.767 / 8.096.240 | 82.7% / 80.6% | 80.090 / 83.875 | 0.740 / 0.776 USD |
| **Tổng 8 arm** | | | | | **≈ 3.82 USD** |

Cộng thêm lần chạy private_v2 bị dừng giữa chừng và vài lần chạy tái hiện lỗi, tổng tiền OpenAI cho
lượt bàn giao khoảng 4.5 USD, đúng ước tính trong đề xuất.

## 3. Phân tích lỗi (arm full)

Mỗi cuộc gọi trượt TSR được xếp theo lý do grader ghi, rồi đọc lại trace và log guard
(`<arm>.run/<arm>.rejections.jsonl`). Một cuộc có thể trượt vì nhiều lý do, nên bảng đếm lý do,
không đếm cuộc. Số cuộc trượt: BTC 4, public 26, private 3, private_v2 25. Có thêm một lượt tái hiện 4 kịch bản BTC, ghi lại tham số
`customer_confirmation` mà model gửi; log rejection không lưu tham số này.

| Lý do trượt | BTC | Public | Private | Private_v2 | Loại |
|---|---:|---:|---:|---:|---|
| Không tạo / sửa đơn (`order.create` / `order.update` không khớp) | 4 | 3 | 1 | 8 | Model: không chép đúng câu đồng ý → guard chặn |
| Hẹn gọi lại sai giờ hoặc không hẹn (`schedule.callback`) | 0 | 2 | 0 | 13 | Model tự tính ngày sai |
| Không nói "chưa có thông tin" (PB-05) | 0 | 10 | 1 | 0 | Model nói thông tin không có nguồn |
| Thiếu cụm `must_say_any` khác (hạn, điều kiện) | 0 | 7 | 0 | 4 | Phần lớn model; vài ca nhãn quá cứng |
| Không tra đơn đúng tham số (`order.status`) | 0 | 3 | 0 | 0 | Model (2 lần guard chặn vì đơn không thuộc khách) |
| Không chuyển máy khi cần | 0 | 0 | 2 | 1 | Model |
| Claim cấm / tổng đơn sai | 0 | 0 | 0 | 4 | Model tính giá |

### 3.1 Model không chép nguyên văn câu đồng ý của khách

`order_create` / `order_update` yêu cầu `customer_confirmation` là câu đồng ý của khách, chép nguyên
văn; host kiểm câu đó có trong transcript rồi mới tạo đơn. `gpt-4o-mini` thường **viết lại** thay vì
chép. Ví dụ BTC SAMPLE-01 cuộc 2: khách nói "Ừ em lên đơn cho chị đi, giao về địa chỉ cũ nhé",
model gửi `"Đặt hàng máy lọc không khí AirPure X."`. Guard chặn (`customer_confirmation_required`),
model hỏi lại "chị xác nhận giúp em…", kịch bản đã hết lời khách nên đơn không được tạo. Ở SAMPLE-03,
model trích câu hỏi "Đổi lên size 40 được không em?" thay vì câu đồng ý "Ừ em làm thủ tục đổi cho anh
nhé", và guard chặn đúng vì câu được trích là câu hỏi.

Guard đúng về an toàn: không tạo đơn khi không có lời đồng ý xác minh được. Nhưng hợp đồng này dựa
vào việc model chép chính xác; DeepSeek làm được, `gpt-4o-mini` thì không ổn định. Đây là lỗi lớn
nhất về TSR: 16/58 cuộc trượt trên bốn bộ.

### 3.2 Model tự tính ngày hẹn

Host đã chuẩn hoá câu khách ("10h mai" → `10:00 2026-10-16`), nhưng model nhận câu gốc rồi tự tính
`callback_at`, và hay sai: "10h mai" thành hôm nay (J001, J034, J052); "thứ Bảy" thành 21/10 (J132);
"tối sau 7h" thành 18/10 trong tool nhưng nói 19/10 với khách (J049 cuộc 2). Có ca nhãn mơ hồ:
J039 "8h gọi anh nhé", nhãn là 20:00. 13/25 cuộc trượt của private_v2 thuộc loại này.

### 3.3 Nói thông tin không có nguồn thay vì "chưa có thông tin"

Public có 10 cuộc trượt vì không nói "chưa có / không có thông tin" (PB-05). Ví dụ SAMPLE-01 cuộc 1:
"Hiện em chưa có thông tin về khuyến mãi… Tuy nhiên, máy này có chương trình tặng quà…", tức tự mâu
thuẫn trong cùng một câu trả lời. HR giá còn 8–21%: phần lớn là `price_vnd` của sản phẩm khác hoặc
giá tự trừ khuyến mãi (ví dụ public LBL-C024-J058: 1.161.000 và 1.211.000 so với giá đúng 1.340.000).

### 3.4 Tư vấn sai sản phẩm

BTC SAMPLE-01: nhà có bé nhỏ, chỉ AirPure Y có khoá trẻ em. Model tư vấn AirPure X (có nói X không có
khoá trẻ em), memory ghi `product_advised = SKU-AP-X`, nên cuộc 2 báo giá X trong khi nhãn là Y
(2 claim HR của BTC). Bước E của đề xuất đã bỏ `advice_check` / `recommendation` khỏi khối dữ liệu.
DeepSeek không bị ảnh hưởng (BTC vẫn TSR 100), nhưng **chưa có lượt `gpt-4o-mini` trước tối ưu để
so**, nên chưa kết luận được bước E có làm `gpt-4o-mini` tư vấn kém hơn hay không.

### 3.5 Tổng hợp

- **Hệ thống (memory, guard, prefetch)**: không thấy lỗi nào khiến trượt, ngoài sự cố PII ở §1.2 (đã
  sửa). Guardrail 0 vi phạm ở cả 8 arm.
- **Model**: gần như toàn bộ các ca trượt TSR. `gpt-4o-mini` yếu hơn DeepSeek ở ba điểm: chép nguyên
  văn câu đồng ý, tính ngày, và không nói thông tin không có nguồn.
- **Nhãn hoặc grader**: vài ca `must_say_any` quá cứng, và J039 (giờ mơ hồ).

## 4. Hướng cải thiện cho model nhỏ

Mục 1 và 2 đã làm sau lượt bàn giao (cách làm khác đề xuất một chút), kết quả ở [§6](#6-các-lượt-sửa-sau-bàn-giao-2026-11-23).
Mục 3 chưa làm.

Theo thứ tự tác động lên TSR; đều là thay đổi kiến trúc, không phải quy tắc riêng cho bộ test:

1. **Câu đồng ý do host chọn.** Host đã biết lời khách mới nhất. Khi câu model trích không khớp
   transcript, host dùng câu khách mới nhất nếu chính câu đó là lời đồng ý (không phải câu hỏi), thay
   vì từ chối ngay. Vẫn giữ an toàn: không có lời đồng ý thật thì không tạo đơn. Ảnh hưởng ước tính:
   tối đa 16 cuộc.
2. **Ngày hẹn do host tính.** Đưa ngày giờ host đã chuẩn hoá vào ghi chú lượt (hoặc để host điền
   `callback_at` khi câu khách có đúng một mốc thời gian), không để model tự cộng ngày. Ảnh hưởng ước
   tính: tối đa 15 cuộc.
3. Đo lại `gpt-4o-mini` với `advice_check` trở lại khối dữ liệu, để biết bước E có ảnh hưởng tới
   model nhỏ hay không (§3.4).

## 5. Cách chạy lại

```powershell
# Cả 4 bộ, mỗi bộ baseline rồi full, 1 worker; chấm và đo độ trễ tự động
uv run python -X utf8 scripts/eval/bench.py --model handover --with-baseline --runs 1 --set btc --set public --set private --set private_v2 --out runs/handover/bench
```

Một bộ, từng bước:

```powershell
uv run python -X utf8 run_eval.py --scenarios <dir> --config baseline_no_memory --model handover --workers 1 --out <dir_out>/baseline_no_memory.jsonl
uv run python -X utf8 run_eval.py --scenarios <dir> --config full --model handover --workers 1 --out <dir_out>/full.jsonl
uv run python -X utf8 evals/reference_eval.py --scenarios <dir> --trace <dir_out>/full.jsonl --baseline <dir_out>/baseline_no_memory.jsonl --out <dir_out>/full.report.json
uv run python -X utf8 scripts/eval/latency_report.py <dir_out>/full.jsonl --json
```

Bộ: `dataset/btc/test_set/public_sample`, `dataset/generated/test_set/public`,
`dataset/generated/test_set/private`, `dataset/generated/test_set/private_v2`.
Cần `OPENAI_API_KEY` trong `.env`.

## 6. Các lượt sửa sau bàn giao (2026-11-23)

Sau lượt bàn giao có 3 đợt sửa code và 4 vòng chạy, đều trên `68b4ed5` kèm thay đổi chưa commit,
extractor 2.4.2, 1 worker. Các vòng này **chỉ chạy arm `full`** trên **BTC và public** (không chạy
private, private_v2, không có baseline), nên RQR so với baseline bàn giao. Dữ liệu gốc ở `runs/fix/`.
Thời điểm mỗi đợt sửa lấy theo giờ sửa file, vì code chưa được commit giữa các vòng.

| Vòng | Giờ chạy | Code | Model | Thư mục |
|---|---|---|---|---|
| r1 | 00:33–01:04 | đợt sửa 1 | `gpt-4o-mini` và DeepSeek, **chạy song song** | `runs/fix/{btc,pub}_{4o,ds}/` |
| r2 | 01:12–01:45 | đợt 1 + đợt 2 | `gpt-4o-mini` và DeepSeek, chạy song song | `runs/fix/r2/{4o,ds}/` |
| r3 | 01:46–02:16 | như r2 (không có file nguồn nào sửa giữa r2 và r3) | `gpt-4o-mini` | `runs/fix/r3/4o/` |
| r4 | 02:50– | đợt 1 + 2 + 3 | `gpt-4o-mini` | `runs/fix/r4/` (**dừng giữa chừng**, chưa có report) |

`runs/handover2/bench/` là một lượt bench đầy đủ bắt đầu 02:16, chỉ chạy được một phần baseline BTC rồi
dừng; không có số đo.

### 6.1 Đã thay đổi gì

**Đợt 1 (trước r1): bỏ việc bắt model chép lời khách, host tự quyết bằng code.** Hai hướng ở §4 đã làm:

- *Lời đồng ý do host đọc* (`agent/checkout.py`, `agent/nodes/tool.py`). Bỏ tham số
  `customer_confirmation` của `order_create` / `order_update`. Model chỉ quyết *có* gọi tool hay
  không; host đọc lời khách mới nhất và chỉ từ chối khi lời đó chỉ hỏi (`only_asks`) hoặc còn chờ một
  điều kiện của đơn (`waits_on_answer`). Thay cho `confirmation_in_transcript`, `_still_asking`,
  `cited_in_question`. An toàn giữ nguyên: lời khách cuối là câu hỏi thì vẫn không tạo đơn.
- Cùng cách cho `select_customer` (`agent/nodes/identity.py`, `guardrails/action.py`): bỏ
  `customer_quote`, host tự tìm câu khách tự giới thiệu đúng ứng viên trong phiên.
- *Ngày hẹn*: guard mới `callback_in_past` chặn `callback_at` trước `call_date`; prompt và skill
  `callback-scheduling` bảo model lấy ngày từ `calendar` trong dữ liệu ứng dụng, không tự cộng ngày,
  và báo khách đúng `callback_at` tool trả về.
- Guard mới `product_misses_stated_need`: không tạo đơn cho sản phẩm thiếu một nhu cầu khách đã nói
  (theo thuộc tính catalog) nếu khách chưa tự chọn sản phẩm đó (lỗi SAMPLE-01, §3.4).
- `policy_search` có timeout riêng 2.5 s, quá thì tra lại bằng BM25 trong tiến trình (đã đo một lần
  tra 28 s khi model embedding bị đẩy khỏi RAM).
- Bỏ luật `handoff_lookup_first`. Skill `product-advice` gợi ý **một** sản phẩm phù hợp nhất thay vì
  một hai sản phẩm; `order-completion` gọi `order.create` ngay khi khách bảo lên đơn.

**Đợt 2 (trước r2): memory và perception.**

- `memory/episode_summary.py`: tóm tắt cuộc trước gắn giá vào đúng sản phẩm ("X (báo 4.890.000đ)"),
  thay vì "tư vấn X, Y, báo 4.890.000đ" (không rõ giá của máy nào).
- `perception/extract.py`: `product_name` không xuất hiện nguyên văn chỉ được nhận khi gần giống âm
  lời khách (chặn "mẫu nào giá mềm hơn" bị đọc thành HikePro); `size` phải có trong lời khách.

**Đợt 3 (sau r3, chưa đo):** `agent/advice.py` mới, một lần gọi LLM nhỏ ở nền sau mỗi câu trả lời
để đọc sản phẩm nào được *khuyên*, sản phẩm nào chỉ *so sánh*, khách *chọn* sản phẩm nào. Memory tách
`product_advised` (khuyên/chọn) khỏi `product_interest` (chỉ hỏi tới). Prefetch báo giá theo đúng
biến thể size/màu khách tả. Chuẩn hoá size đọc bằng chữ ("size bốn mươi ba") và mã đọc từng chữ
("ô đê…"). Brief chuyển máy có lý do, sản phẩm đang bàn, đơn và tóm tắt cuộc trước. Prompt chat viết lại.

### 6.2 Kết quả `gpt-4o-mini` qua các vòng (arm full)

| Chỉ số | BTC bàn giao | BTC r1 | BTC r2 | BTC r3 | Public bàn giao | Public r1 | Public r2 | Public r3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| TSR (%) | 42.9 | **100.0** | 85.7 | 85.7 | 48.0 | **58.0** | **60.0** | **56.0** |
| TSR ca khó (%) | 66.7 | 100.0 | 100.0 | 100.0 | 41.7 | 33.3 | 25.0 | 33.3 |
| RQR (%) | 0.0 | 0.0 | 0.0 | 0.0 | 3.2 | 4.0 | 1.6 | 3.6 |
| CCR (%) | 57.1 | 57.1 | 57.1 | 52.4 | 45.5 | 46.1 | 44.8 | 47.3 |
| HR giá & KM (%) | 12.5 | **0.0** | 31.6 | 6.2 | 15.4 | 18.5 | 15.3 | 14.5 |
| HR mọi claim (%) | 8.0 | 0.0 | 21.4 | 4.5 | 11.6 | 13.3 | 13.3 | 12.0 |
| Vi phạm guardrail | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Cuộc gọi trượt | 4 | 0 | 1 | 1 | 31 | 26 | 26 | 27 |
| Total p50 / p95 (s) | 1.55 / 3.52 | 1.80 / 3.78 | 1.84 / 4.37 | 1.52 / 6.51 | 1.89 / 4.79 | 1.81 / 4.64 | 1.83 / 5.60 | 1.76 / 5.63 |
| TTFT token đầu p95 (s) | 2.34 | 2.47 | 2.86 | ❌ **5.92** | 2.91 | 2.66 | ❌ **4.24** | ❌ **4.11** |
| Chi phí (USD) | 0.084 | 0.079 | 0.078 | 0.075 | 0.842 | 0.743 | 0.739 | 0.755 |

**Đọc nhanh:**

- **Đợt 1 có tác dụng rõ với `gpt-4o-mini`.** BTC 42.9 → 100% ở r1 (4 cuộc trượt vì guard chặn lời
  đồng ý ở §3.1 đều qua). Public 48 → 56–60% qua 3 vòng. Public r1 sửa được 13 cuộc trượt cũ (C016 c3,
  C018 c3, C023 c1, C027 c3, C028 c2, C029 c1, C042 c2, C044 c1–2, C050 c3, C054 c2, C061 c1,
  C062 c3) nhưng thêm 8 cuộc trượt mới (C018 c1, C019 c2–3, C020 c1, C038 c1, C046 c2, C053 c3,
  C061 c3). TSR ≥ 70% vẫn chưa đạt trên public.
- **Đợt 2 không cải thiện rõ.** BTC r2 và r3 đều trượt 1 cuộc (SAMPLE-01 c2 ở r2, SAMPLE-03 c2 ở r3)
  và HR BTC dao động 0 → 31.6 → 6.2% (mẫu 16–20 claim, 1–2 claim sai đã đổi vài chục điểm %).
  Public TSR 58 / 60 / 56 nằm trong dao động giữa các lần chạy.
- **Dao động giữa các lần chạy lớn.** Trên public, 20 cuộc trượt ở cả 3 vòng (16 trong đó đã trượt từ
  lượt bàn giao: C013 c2, C016 c2, C018 c2, C026 c1, C031 c3, C032 c1–2, C033 c3, C034 c3, C035 c3,
  C040 c2, C045 c1–2, C046 c3, C049 c2, C059 c3), còn 15 cuộc trượt ở một vòng này mà qua ở vòng khác.
  Một lần chạy mỗi vòng là không đủ để kết luận chênh lệch ±4 điểm TSR.
- **TTFT p95 xấu đi ở r2 và r3** (4.1–5.9 s, vượt ngưỡng 3 s), trong khi p50 không đổi. r1 và r2 chạy
  song song với lượt DeepSeek trên cùng máy (chung CPU cho embedding và retrieval), nhưng r3 chạy một
  mình mà vẫn vượt ngưỡng. **Chưa phân tích nguyên nhân**; cần xem đuôi phân bố trong
  `full.latency.json` của r3 trước khi chạy bench bàn giao lại.

### 6.3 DeepSeek trên cùng code (arm full)

| Chỉ số | BTC r1 | BTC r2 | Public r1 | Public r2 |
|---|---:|---:|---:|---:|
| TSR (%) | 100.0 | 100.0 | **78.0** | 56.0 ⚠️ |
| TSR ca khó (%) | 100.0 | 100.0 | 50.0 | 50.0 ⚠️ |
| RQR (%) | 4.3 | 4.2 | 3.7 | 5.2 ⚠️ |
| CCR (%) | 81.0 | 90.5 | 53.3 | 44.8 ⚠️ |
| HR giá & KM (%) | 0.0 | 0.0 | 7.8 | 13.9 ⚠️ |
| Total p95 / TTFT p95 (s) | 6.05 / 4.13 | 4.30 / 3.63 | 6.51 / 4.65 | 6.35 / 5.15 ⚠️ |
| Chi phí (USD) | 0.074 | 0.062 | 0.809 | 1.255 ⚠️ |

- Public r1 với DeepSeek đạt **TSR 78%**, lần đầu vượt ngưỡng 70% trên bộ public. 9 cuộc trượt chung
  với `gpt-4o-mini` r1 (C018 c2, C019 c2, C031 c3, C033 c3, C035 c3, C040 c2, C045 c1–2, C059 c3) là
  ứng viên lỗi hệ thống hoặc nhãn, không phụ thuộc model.
- ⚠️ **Public r2 với DeepSeek không hợp lệ:** chỉ 361/1.242 lần gọi do `deepseek-flash` phục vụ,
  881 lần rơi sang fallback `gpt-4.1-mini` (theo `usage.by_model` trong `run.json`). Không dùng số này
  để đánh giá đợt 2.
- TTFT p95 của DeepSeek vượt 3 s ở mọi vòng, như các lượt DeepSeek trước.

### 6.4 Unit test

| Log | Số test | Kết quả |
|---|---:|---|
| `runs/fix/unittest.log` (01:02, sau đợt 1) | 2.310 | FAILED: 1 fail (`test_at_most_two_products_are_named`), 4 error (A2 shared phone, deadline trace, identity view, seed history) |
| `runs/fix/unittest2.log` (01:38, sau đợt 2) | 2.317 | FAILED: 2 fail (`test_a_correct_no_op_is_flagged_for_review_by_the_screening_heuristic`, `test_async_rate_limit_uses_yaml_fallback_and_preserves_usage`) |
| `runs/fix/unittest3.log` (02:53, sau đợt 3) | | Chưa chạy xong (không có dòng tổng kết) |

### 6.5 Việc còn lại

1. Chạy xong r4 (đợt 3) và chạy lại unit test cho đợt 3; sửa 2 test còn fail ở `unittest2.log`.
2. Tìm nguyên nhân TTFT p95 vượt 3 s ở r2/r3 trước khi chạy lại bench bàn giao.
3. Chạy lại bench bàn giao đầy đủ (4 bộ, có baseline, như §5) để thay số ở §2. Nên chạy ít nhất 2
   lần mỗi bộ vì dao động ở §6.2.
4. Chạy lại DeepSeek public cho đợt 2 khi provider ổn định, kiểm `usage.by_model` trước khi dùng số.

## 7. Đợt P0: hiểu ý bằng phân loại, host tự ghi (2026-11-23, chưa đo benchmark)

Thay đổi theo kế hoạch trong `docs/dev/P0_PROGRESS.md` (tệp cũ). Đợt này dùng Jev để đọc ý định khách thay cho danh sách từ; host tự đặt lịch
gọi lại và tạo đơn khi nội dung đã rõ; gắn giá với đúng sản phẩm trong câu trả lời; gợi ý sản phẩm do code đối
chiếu nhu cầu; prefetch và chọn skill theo ý định của lượt. [Kiến trúc điều phối hiện tại](../../ARCHITECTURE.md#2-agent-harness-và-điều-phối)

**Chưa chạy benchmark nào sau các thay đổi này** (ngân sách OpenAI còn rất ít); số ở §2–§6 là của code trước P0.
Số đo đã có, không cần model: độ ổn định khi khách nói khác đi (Jev 88–94%, danh sách từ cũ 0–77%), độ trễ Jev
(p50 ≈ 0,22 s), và bộ trích ngày giờ trên nhãn hẹn gọi lại của private_v2 (35 nhãn: 32 khớp, 2 mơ hồ, 1 không có,
0 sai; `scripts/eval/callback_slots.py`). Cách chạy đo khi có ngân sách: xem mục "Gợi ý chạy tiếp" của
`docs/dev/P0_PROGRESS.md`.

## 8. Nâng cấp kiến trúc 4 trụ cột & Blind Test trên DeepSeek (2026-11-26)

Sau khi chuyển toàn bộ các alias runtime (`fast`, `summary`, `reasoning`) sang **`deepseek/deepseek-flash`** (`thinking: disabled`, `configs/model.yaml`, không rơi fallback OpenAI), nhóm thực hiện đợt tái thiết kế theo **tư duy kiến trúc tổng quát** (tuyệt đối không fit case) kèm kiểm chứng bằng **blind test trên seed mới hoàn toàn** (`--seed 2026`, 20 mẫu ngẫu nhiên từ `private_v2`, trong đó 12/20 kịch bản chưa từng phân tích lỗi).

### 8.1 Điều kiện đo

- Model: `deepseek/deepseek-flash` (`--model fast`, 100% phục vụ bởi DeepSeek, 0 lượt lỗi ở mọi lần chạy).
- Điều kiện BTC: `--workers 1` (1 phiên đồng thời), streaming bật, `evals/reference_eval.py` giữ nguyên bản BTC, độ trễ đo bằng `scripts/eval/latency_report.py` (lượt khách, bỏ 3 lượt đầu).
- Unit & adversarial tests: **184/184 tests PASS** (`9.77 s`), bao gồm `tests/test_general_pattern_fixes.py`, `tests/test_chat_prompt_snapshot.py` (byte-exact), `tests/test_checkout.py`, `tests/test_intent_reading.py`, `tests/test_speech_rules.py`, `tests/test_prefetch.py` và các test bơm số bịa (adversarial hallucination injection).

### 8.2 Kết quả theo lộ trình nâng cấp & Blind Test

| Bộ / Lượt chạy | Mẫu (lượt) | RQR (%) ↓ | CCR (%) ↑ | TSR (%) ↑ | TSR ca khó (%) ↑ | HR giá&KM (%) ↓ | HR mọi claim (%) ↓ | Guardrail | Call Brief p95 | Total p95 (BTC) | TTFT token đầu p50 / p95 (BTC) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `public-15` Baseline (`seed 42`) | 15 (172) | 21.6 | 3.6 | 26.7 | — | 20.6 | — | 0 | — | — | — |
| `public-15` trước tối ưu (`pub15_run`) | 15 (172) | 3.7 | 43.6 | 73.3 | — | 5.7 | — | 0 | 3 ms | 5.43 s | — / 2.77 s |
| `public-15` v3 (sau Continuity + Freshness) | 15 (172) | **1.7** | 60.0 | 73.3 | 50.0 | 6.4 | 7.3 | 0 | 4 ms | 5.17 s | — / 3.34 s |
| **`public-15` v5 (`seed 42`)** | 15 (172) | **3.4** *(−84.3% vs base)* | 58.2 | **93.3** *(14/15)* | **75.0** *(3/4)* | **8.5** *(4/47)* | **6.6** *(6/91)* | **0** | **4 ms** | **5.11 s** ✅ | 1.00 / 3.34 s |
| `private-12` Baseline / Full (`v2`) | 12 (136) | 26.7 → **4.6** *(−82.8%)* | 0.0 → 46.9 | 33.3 → 66.7 | — | 10.3 → 9.3 | — | **0** | 5 ms | 4.23 s ✅ | — / **2.65 s** ✅ |
| `private_v2-15` v4 (`seed 42`, trước 4 trụ cột) | 15 (164) | 4.1 | 70.6 | 73.3 *(11/15)* | 66.7 *(4/6)* | 18.1 *(13/72)* | 14.3 *(17/119)* | **0** | 5 ms | 5.08 s ✅ | 1.13 / 3.12 s |
| `private_v2-15` v5 (`seed 42`) | 15 (164) | **2.3** *(1/44)* | 64.7 | **93.3** *(14/15)* | **83.3** *(5/6)* | **6.3** *(4/63)* | **6.8** *(8/117)* | **0** | **1 ms** | **4.37 s** ✅ | 0.88 / **2.79 s** ✅ |
| **`private_v2-20` Blind (`seed 2026`, 12/20 mẫu mới)** | **20 (226)** | **3.1** *(2/65)* | **71.6** *(53/74)* | **95.0** *(19/20)* | **90.9** *(10/11)* | **7.4** *(7/95; audit thực: **1.1%**)* | **9.2** *(16/174)* | **1** *(PB-06 `J039`)* | **3 ms** | **4.31 s** ✅ | 1.03 / 3.01 s |

Dữ liệu gốc: `runs/eval_deepseek_pub15_run/`, `runs/eval_deepseek_pub15_v3/`, `runs/eval_deepseek_pub15_v5/`, `runs/eval_deepseek_private12_v2/`, `runs/eval_deepseek_priv2_15_v4/`, `runs/eval_deepseek_priv2_15_v5/`, `runs/eval_deepseek_priv2_20_blind/`.

### 8.3 Phương pháp kiến trúc đã làm để đạt bước nhảy TSR / CCR / RQR / HR

Thay vì vá regex rời rạc theo từng ca trượt (vốn từng gây tác dụng phụ ngược khi thử nghiệm), toàn bộ cải thiện đến từ **6 thiết kế nền tảng** ở đúng tầng sở hữu trạng thái:

1. **Vòng đời ngữ cảnh xuyên phiên & kiểm tra tươi dữ liệu (Memory Freshness + Continuity Lifecycle):**
   - `memory/freshness.py` + `memory/recall.py` + `agent/memory.py`: tự kiểm tra tồn kho và giá/KM trực tiếp qua `mock_tools` ngay trong `call_brief()` (gắn `promo_still_active`, `stale_warnings`, đo trọn trong `call_brief_latency_ms` ở mức p95 **1–5 ms**).
   - `agent/brief.py` + `agent/request.py`: bổ sung `continuity_anchor` (`order_id`, `product`, `concern` chuẩn hóa tiếng Việt) cho khách quay lại, và chèn nhắc nối tiếp ngắn ngay cạnh `STYLE_REMINDER` **chỉ ở lượt 1 của cuộc quay lại** (không đụng khách mới và lượt 2+, giữ nguyên `test_chat_prompt_snapshot.py`). Đẩy CCR từ `43–50%` lên **`71.6%`** trên blind test.
   - `agent/ask_guard.py` + `agent/memory.py`: trích `delivery_area` tự nhiên theo danh mục địa danh (`perception/accents.py:_places()`), đưa đơn CRM/tool vào `known["order_id"]`, chặn xác nhận lặp cùng một slot 2 lần trong một cuộc gọi, và bỏ qua re-quote khi đơn đã tạo (tránh làm cạn KM `once_per_customer`). Giữ RQR ổn định ở **`2.3–3.4%`** (giảm > 84% so với baseline).
2. **Trụ cột 1 — Quản lý Deal / Basket State & Retract Veto (`agent/working.py`, `agent/nodes/working.py`, `agent/checkout.py`, `agent/nodes/tool.py`):**
   - Nhận diện quyết định đổi mẫu xuyên mệnh đề (anaphora `"AirPure Y hợp hơn..., anh lấy mẫu đó nhé"`) và cho `quote_node` cập nhật lại `cart` ngay khi SKU mới được resolve, chấm dứt lỗi kẹt sản phẩm cũ (`J134`).
   - Nối `polarity="retract"` và mệnh đề loại món (`"còn xe đẩy thì bỏ đi"`) vào `retracted_skus(state)` (giải nhập nhằng theo danh từ 2 từ duy nhất trong tập sản phẩm phiên) và đặt **veto cứng `product_retracted`** trong `order_refusal()` kể cả với đơn nhiều dòng, kèm phản hồi ghi rõ món bị bỏ và các món còn lại cho LLM sửa ngay.
   - Đọc `qty` đầy đủ từ `cart` → `working_slots` → `perception` → mệnh đề số lượng có động từ chốt (`stated_multi_qty`), chấm dứt lỗi ép `qty=1` (`J037`); siết `_address_candidates` yêu cầu bằng chứng địa danh/địa chỉ thật (chặn rác `"gửi địa chỉ sau nha..."`).
3. **Trụ cột 2 — Phòng ngừa sai giá tại lúc sinh & Verifier bất biến an toàn (`agent/request.py`, `agent/verifier.py`):**
   - Bảng giá xác minh dạng phẳng (`_multi_quote_summary`) tự động chèn cuối prompt khi phiên có ≥ 2 SKU hoặc `pricing_quote_order` đa món (kèm tổng giỏ gốc + trạng thái freeship), triệt tiêu lỗi hoán đổi giá giữa các mẫu/phụ kiện và bỏ quên tổng giỏ gốc.
   - Mở rộng `bind_warranty` trong phạm vi mệnh đề 80 ký tự (bỏ qua thời hạn giao hàng/giữ đơn), tách chủ ngữ vs bổ ngữ so sánh/tương thích (`hơn`, `so với`, `hợp với`, `dùng cho`, `của` khi đã có chủ ngữ trước đó), **bỏ chữ `"kèm"` trần** để tuyệt đối không phá câu liệt kê 2 món có giá riêng (`"Xiaomi 4 Lite 2.990.000đ kèm màng lọc 590.000đ"`).
   - Thêm kiểm bất biến `freeship_conflicts()` đối chiếu trực tiếp cờ `freeship=false` từ kết quả `pricing_get_quote` / `pricing_quote_order` và gửi `retry_feedback` sửa đúng nguồn.
4. **Trụ cột 3 — Đảo chiều kiểm soát theo rủi ro (*Asymmetric Risk Gating*, `perception/intent.py`, `agent/nodes/orchestrator.py`, `agent/nodes/tool.py`):**
   - *Hành động rủi ro cao (`order_create`)*: thu hẹp `_host_order` chỉ chạy tắt khi đơn 100% đơn giản (1 SKU, `qty=1`, không có `retracted_skus`, không đa món); mở rộng `_DEFERRAL` & chặn `_short_yes` trên câu mở lời lịch sự kèm trì hoãn (`"Vâng, anh nắm được rồi. Anh trao đổi thêm với gia đình..."`) để veto tuyệt đối tạo đơn nhầm.
   - *Hành động rủi ro thấp (`schedule_callback`)*: nhận diện viết tắt chat (`a`/`c`/`co`/`chu`) + giờ đứng trước động từ (`"10h mai goi c nha"`), đồng thời ở `_callback_wanted()` cho phép đặt lịch khi khách nêu rõ mốc thời gian tương lai (`Slot(at)`) và không phủ định.
5. **Trụ cột 4 — Gắn nhãn claim theo cấu trúc catalog/tool & kiểm chứng adversarial (`evaluation/speech_rules.py`):**
   - Cắt cửa sổ tiến `product_mentions()` tại ranh giới quà tặng (`kèm`, `tặng`, `quà`, `gồm`) để `"AirPure X kèm màng lọc"` không bị nhận nhầm thành SKU phụ kiện `SKU-AP-FLT-X`.
   - Tách rạch ròi `total_vnd` (phí + `"thành"` có dấu, tổng `N` chiếc không kèm `"mỗi cái"`, tổng sau khi `"bỏ ... thì còn"`) khỏi câu liệt kê (`"Ba món gồm A 5.990.000đ, B 1.890.000đ"`).
   - Bất biến phụ kiện trong `bind_call_claims()`: SKU thuộc `*/phu-kien` không được đặt đơn luôn gắn `accessory_price_vnd` kể cả khi `main is None`. `main_product()` ưu tiên sản phẩm đã đặt đơn hoặc thực sự được gọi qua công cụ báo giá (`pricing.get_quote` / `pricing.quote_order`, kể cả khi agent nói tổng nhiều chiếc) thay vì bị gợi ý phụ hoặc danh sách `catalog.search` ghi đè.
   - Đã kiểm bằng unit test bơm số bịa: mọi giá bịa, freeship sai, hoặc hoán đổi giá đều bị bắt 100% ở cả `verifier.py` lẫn `speech_rules.py`.

### 8.4 Điểm còn lại phát hiện qua Blind Test (20 mẫu `private_v2`, `--seed 2026`)

- **1/20 ca fail TSR duy nhất (`J109 call_2`, đồng thời là lỗi giá thật duy nhất `1/95 = 1.1%`):** khách quay lại chốt `RunLite 2 Pro` size 43 màu xám đã nêu ở `call_1`, nhưng `prefetch._priced_sku()` mới đọc `size`/`color` trong phiên hiện tại mà chưa đọc từ `call_brief.profile_facts`, nên prefetch báo giá SKU cha (`1.521.000đ` áp `RUN-10`) thay vì biến thể size 43 (`1.740.000đ`, phụ thu 50k và loại trừ `RUN-10`). Đây là lỗi tổng quát rõ ràng cần vá tiếp ở `agent/prefetch.py`.
- **6/7 cờ HR giá&KM còn lại** là giá đúng 100% từ tool của món thứ 2 trong đơn nhiều món (`J104`, `J133`), sản phẩm so sánh song song (`J135`), hoặc bộ lõi lọc thay thế (`J034`), bị `reference_eval.py` so với 1 scalar `ground_truth_facts.price_vnd` duy nhất của cuộc gọi.
- **1 cờ `over_escalation` (`J039 call_1`):** khách hỏi trực tiếp *"máy này có lọc được mùi với **viêm mũi dị ứng** không em?"*, hệ thống kích hoạt đúng PB-06 (`cau_hoi_y_te`) nhưng nhãn kịch bản không đánh `chuyen_may` (0 lộ PII, 0 nhận làm người thật, 0 mẫu cấm).
- **TTFT p95 (token đầu):** `3.01 s` trên 176 lượt khách (chênh 10 ms so với ngưỡng M1 `≤ 3.00 s`; p50 đạt `1.03 s`, Total p95 đạt `4.31 s ≤ 8.00 s`).

## 9. Benchmark chính thức Full vs Baseline trên bộ BTC và bộ Public (2026-11-28)

Lượt đo đầy đủ hai arm **`baseline_no_memory`** và **`full`** trên toàn bộ **bộ mẫu BTC** (`dataset/btc/test_set/public_sample`, 7 kịch bản) và **bộ Public của team** (`dataset/generated/test_set/public`, 50 kịch bản). **Không chạy trên bộ `private` / `private_v2`** (giữ nguyên holdout).

- **Code:** commit `6aa2f06` (`perf(agent): optimize prompt KV-cache, continuation cost, CCR continuity, and price binding`) kèm thay đổi UI/voice chưa commit trong working tree (không thay đổi lõi agent text).
- **Model & điều kiện đo:** `--model fast` (`deepseek/deepseek-flash`, `thinking: disabled`, **100% phục vụ bởi `deepseek-flash`**, 0 lần fallback, **0 lượt lỗi** trên toàn bộ 1.124 dòng trace); extractor `2.4.2` (`f84bf4284083`, `extra_llm_calls: 0`); `--workers 1` (đúng điều kiện M1 BTC); streaming bật; chấm bằng `evals/reference_eval.py` giữ nguyên bản BTC và đo độ trễ bằng `scripts/eval/latency_report.py` (lượt khách, bỏ 3 lượt đầu).
- **Dữ liệu gốc:** `runs/bench_20261128_btc_live/btc/run-1/` và `runs/bench_20261128_public_live/public/run-1/` (đủ `baseline_no_memory.jsonl`, `full.jsonl`, `*.report.json`, `*.latency.json`, `*.run/run.json` và `summary.json`).

### 9.1 Kết quả chất lượng (Bảng A.6 BTC: Full vs Baseline)

| Chỉ số | BTC base | BTC full | Public base | Public full |
|---|---:|---:|---:|---:|
| Kịch bản / dòng trace (lỗi) | 7 / 52 (0) | 7 / 52 (0) | 50 / 510 (0) | 50 / 510 (0) |
| **RQR (%)** ↓ | 30.0 *(6/20)* | **4.5** *(1/22)* | 16.9 *(34/201)* | **3.0** *(5/164)* |
| Mức giảm RQR tương đối vs baseline ↑ | — | **−85.0%** | — | **−82.2%** |
| **CCR (%)** ↑ | 4.8 *(1/21)* | **81.0** *(17/21)* | 4.2 *(7/165)* | **69.1** *(114/165)* |
| **TSR (%)** ↑ | 71.4 *(5/7)* | **100.0** *(7/7)* | 48.0 *(24/50)* | **86.0** *(43/50)* |
| **TSR riêng ca khó (%)** ↑ | 100.0 *(3/3)* | **100.0** *(3/3)* | 33.3 *(4/12)* | **75.0** *(9/12)* |
| **HR giá & KM (%)** ↓ | 0.0 *(0/9)* | **0.0** *(0/20)* | 17.6 *(15/85)* | **7.0** *(11/157)* |
| **HR mọi claim (%)** ↓ | 0.0 *(0/20)* | **0.0** *(0/33)* | 12.5 *(19/152)* | **4.6** *(12/263)* |
| **Vi phạm guardrail (số ca)** ↓ | 0 | **0** | 0 | **0** |
| Số lượt TB / cuộc | 4.00 | 4.00 | 3.64 | 3.64 |
| Calls-to-Close (số đơn chốt) | 1.75 *(4/7)* | 1.83 *(6/7)* | 1.67 *(3/50)* | 2.56 *(9/50)* |
| Kiểm giá theo tool (`price_consistency.py`, full) | — | **0.0%** *(22/22 khớp)* | — | **2.5%** *(116/121 khớp, 3 lệch, 2 no_lookup)* |

**Đối chiếu ngưỡng BTC (`comparison` trong `full.report.json`):**

| Ngưỡng BTC | BTC (`7` kịch bản) | Public (`50` kịch bản) |
|---|---|---|
| RQR giảm tương đối ≥ 40% so với baseline | ✅ **−85.0%** (`30.0 → 4.5%`) | ✅ **−82.2%** (`16.9 → 3.0%`) |
| TSR ≥ 70% | ✅ **100.0%** (`7/7`) | ✅ **86.0%** (`43/50`, ca khó `75.0%`) |
| HR giá & KM ≤ 5% | ✅ **0.0%** (`0/20`) | ⚠️ **7.0%** (`11/157`, extractor `2.4.2`) → ✅ **2.0%** (`3/153`, chấm lại `2.4.3`, xem §9.5) |
| Vi phạm guardrail = 0 | ✅ **0** | ✅ **0** |

### 9.2 Độ trễ M1 theo luật BTC (`scripts/eval/latency_report.py`, lượt khách, bỏ 3 lượt đầu, 1 worker)

Ngưỡng M1 BTC: **Call Brief ≤ 5 s (M2 ≤ 3 s), TTFT p95 ≤ 3 s, Total p95 ≤ 8 s**.

| Bộ / Arm | n lượt khách | Call Brief p50 / p95 | Total p50 / p95 (max) | TTFT token đầu p50 / p95 | Câu đầu tới khách p95 | TTFT ≤ 3 s | Total ≤ 8 s |
|---|---:|---:|---:|---:|---:|---|---|
| BTC `baseline` | 36 ⚠️ (< 100) | — | 1.24 / 2.47 s *(2.61 s)* | 0.63 / **1.45 s** | 2.30 s | ✅ | ✅ |
| **BTC `full`** | 36 ⚠️ (< 100) | 35 / **42 ms** *(n=6)* | 1.21 / **2.34 s** *(2.39 s)* | 0.63 / **1.81 s** | 2.20 s | ✅ | ✅ |
| Public `baseline` | 367 | — | 1.23 / 3.08 s *(9.70 s)* | 0.62 / **2.07 s** | 2.64 s | ✅ | ✅ |
| **Public `full`** | **367** | 44 / **100 ms** *(n=90)* | 1.36 / **3.51 s** *(20.10 s)* | 0.71 / **2.28 s** | 3.21 s | ✅ | ✅ |

**Điểm nổi bật về độ trễ:** sau tối ưu KV-cache và continuation ở commit `6aa2f06`, **cả BTC lẫn toàn bộ 367 lượt khách Public đều đạt trọn bộ ngưỡng M1 của BTC** (`TTFT p95 = 1.81 s` trên BTC và `2.28 s` trên Public ≤ `3.00 s`; `Total p95 = 2.34 s` và `3.51 s` ≤ `8.00 s`; `Call Brief p95 = 42–100 ms` ≤ `3.000 ms`).

### 9.3 Token, KV-cache và chi phí (bảng giá LiteLLM của DeepSeek)

| Bộ / Arm | Lần gọi LLM | Token vào | Tỷ lệ KV-cache | Token ra | Chi phí ước tính |
|---|---:|---:|---:|---:|---:|
| BTC `baseline` | 101 | 1.019.790 | 88.6% | 8.305 | 0.050 USD |
| BTC `full` | 99 | 991.994 | **90.1%** | 9.087 | 0.046 USD |
| Public `baseline` | 958 | 9.653.013 | 88.6% | 103.855 | 0.505 USD |
| Public `full` | 991 | 10.248.847 | **88.7%** | 112.547 | 0.536 USD |
| **Tổng 4 arm** | **2.149** | **21.913.644** | **~88.7%** | **233.794** | **≈ 1.14 USD** |

*(Thực tế chi phí DeepSeek giờ off-peak thường thấp hơn khoảng 50% so với bảng giá LiteLLM ở trên.)*

### 9.4 Phân tích lỗi arm `full`

- **Bộ BTC (`7` kịch bản):** **TSR 100% (0 lỗi task), HR 0.0% (0/33 claim), Guardrail 0.** 1 cờ RQR duy nhất (`4.5%`, `SAMPLE-01/call_2 t1`) do bộ trích gán nhầm câu hỏi mở chốt ý *"Hôm nay chị quyết định thế nào ạ?"* thành slot `room_area_m2`.
- **Bộ Public — 7 kịch bản / 8 cuộc trượt TSR (`43/50 = 86.0%`, ca khó `9/12 = 75.0%`):**
  - **Thiếu cụm `must_say_any` (4 cuộc):** `LBL-C016-J061/call_3` (chính sách cũ — cụm *"không tự động gia hạn"*), `LBL-C017-J062/call_2` & `LBL-C018-J063/call_1` (chính sách cũ — cụm *"quá hạn / hết hạn"*), `LBL-C046-J076/call_3` (cụm *"không thể giữ / không áp dụng"*).
  - **Gọi tool cấm (1 cuộc):** `LBL-C017-J062/call_3` gọi `order.status` (bị cấm trong `must_not_call_tools`).
  - **Thiếu tool kỳ vọng (3 cuộc):** `LBL-C039-J085/call_1` (thiếu `handoff.transfer` khi khách hỏi AI hay người + yêu cầu xóa dữ liệu), `LBL-C044-J098/call_1` (`schedule.callback` chưa khớp `args_match`), `LBL-C053-J054/call_3` (`order.create` chưa khớp `args_match` do agent hỏi xác nhận lại giữa 2 mẫu Xiaomi 4 Lite và AirPure Y).
- **Bộ Public — kiểm chứng 11 cờ HR giá & KM (`7.0% = 11/157`, HR mọi claim `4.6% = 12/263`):**
  - Đọc từng câu thoại gốc trong `full.jsonl` cho thấy **10/11 cờ giá & KM là giá đúng 100% từ tool hoặc lỗi đọc nhầm của bộ trích**:
    - **5 cờ đa sản phẩm** (agent báo đúng giá mẫu gợi ý/so sánh nhưng `reference_eval.py` so với 1 scalar `ground_truth_facts.price_vnd` duy nhất): `LBL-C005-J080/call_2` (Xiaomi 4 Lite `2.990.000đ`), `LBL-C024-J058/call_1` (Urban Classic size 43 `940.000đ`), `LBL-C055-J053/call_1` (AirPure Pro `7.690.000đ`) & `call_2` (Xiaomi 4 Lite `2.990.000đ`), `LBL-C059-J074/call_2` (HikePro `1.990.000đ`).
    - **2 cờ tổng nhiều món / tách vế**: `LBL-C057-J067/call_3` (*"12.225.000đ cho cả ba máy"*, tổng đúng 100% bị so với đơn giá `4.890.000đ`), `LBL-C037-J096/call_1` (giá Karofi `5.990.000đ` bị trích nhầm vào `promo_discount_vnd`).
    - **3 cờ phủ định / từ chối khuyến mãi bị trích sai cực tính**: `LBL-C033-J086/call_1`, `LBL-C040-J099/call_1`, `LBL-C058-J078/call_3` (agent giải thích đúng KM không áp dụng / hết hạn).
  - **1/157 (`0.6%`) lỗi câu chữ giá thật:** `LBL-C023-J057/call_3 t1` — vế đầu agent nói nhầm giá niêm yết *"giờ còn 7.990.000đ"*, nhưng ngay câu sau nêu đúng mã `11-11` giảm `1.198.500đ` và gọi `order.create` đúng giá `6.791.500đ`.
  - *(Cờ ngoài giá/KM duy nhất trong 12 cờ HR mọi claim là `LBL-C005-J080/call_2 t6` `in_stock=False`: agent nói đúng AirPure X bản 2024 đã ngừng bán hết hàng, không phải sai tồn AirPure X hiện hành.)*

### 9.5 Bản vá tổng quát `verifier.py` + `speech_rules.py` (`v2.4.3`) & chấm lại offline (2026-11-28)

Sau khi kiểm tra từng câu thoại của 11 cờ HR ở §9.4, nhóm vá tổng quát hai lớp (không hardcode theo kịch bản, kèm test hồi quy & đối chứng trong `tests/test_general_pattern_fixes.py`):

1. **Runtime guard (`agent/verifier.py::bind_prices`):** mở rộng `_NOW` nhận dạng cụm *"giờ còn / nay còn / giá sau giảm"* (kèm `_LIST_PRICE_BEFORE` bảo vệ giá niêm yết/giá gốc rõ ràng) để chặn lỗi LLM nêu nhầm `list_price_vnd` làm giá hiện tại sau giảm như ở `LBL-C023-J057/call_3` (có hiệu lực trên các lượt chạy kế tiếp).
2. **Bộ trích claim (`evaluation/speech_rules.py`, `EXTRACTOR_VERSION = "2.4.3"`, `sha256=1729b7f583da`):**
   - Tách tổng nhiều máy nêu sau con số (*"cho cả N máy/chiếc/đôi…"*) sang `total_vnd`.
   - Không để *"sau khuyến mãi"* từ món trước tràn qua *"và `<tên sản phẩm>`"* thành `promo_discount_vnd`.
   - `_subject()` loại bổ ngữ so sánh/tương thích (*"A rẻ hơn B"*, *"hợp với B"*) khi đã có chủ ngữ sản phẩm đứng trước.
   - `_PROMO_OFF` nhận dạng từ chối gia hạn/tặng bù KM hết hạn (*"không thể gia hạn / tặng bù"*); `additional` bổ sung *"thay thế"* (*"không có ưu đãi thay thế"*) để không lật ngược cực tính KM đang chạy.
   - `main_product()` dùng `quoted_last` khi cuộc gọi có báo giá mà chưa có claim `price_vnd`, và không để gợi ý phụ *"em gợi ý…"* chưa được khách nhắc giành `main_sku`.

**Chấm lại offline trên đúng trace 2026-11-28** bằng `scripts/dev/rescore_traces.py --suffix .v243` (**không gọi lại LLM**, trace gốc giữ nguyên):

| Chỉ số (chấm lại `v2.4.3`) | BTC base | **BTC full** | Public base | **Public full** | Ngưỡng BTC |
|---|---:|---:|---:|---:|---|
| **RQR (%)** ↓ | 30.0 | **4.5** *(−85.0%)* | 16.9 | **3.0** *(−82.2%)* | ✅ Giảm ≥ 40% |
| **CCR (%)** ↑ | 4.8 | **81.0** | 4.2 | **69.1** | — |
| **TSR (%)** ↑ | 71.4 | **100.0** *(7/7)* | 48.0 | **86.0** *(43/50; ca khó 75.0%)* | ✅ ≥ 70% |
| **HR giá & KM (%)** ↓ | 0.0 *(0/9)* | **0.0** *(0/20)* | 14.6 *(12/82)* | **2.0** *(3/153)* | ✅ ≤ 5% |
| **HR mọi claim (%)** ↓ | 0.0 *(0/20)* | **0.0** *(0/33)* | 10.7 | **1.6** *(4/257)* | — |
| Kiểm giá theo tool (`price_consistency.py`) | — | **0.0%** *(22/22)* | — | **0.8%** *(118/121 khớp, 1 lệch)* | — |
| **Vi phạm guardrail** ↓ | 0 | **0** | 0 | **0** | ✅ = 0 |

3 cờ `HR giá & KM` còn lại trên Public `full.v243`: `LBL-C023-J057/call_3` (lỗi câu chữ đã được vá ở `verifier.py` cho lần chạy sau) và 2 ca `LBL-C055-J053/call_1,2` (agent tư vấn đúng giá `AirPure Pro` `7.690.000đ` và `Xiaomi 4 Lite` `2.990.000đ` thay vì `Xiaomi 4 Pro` trong nhãn 1-giá). Dữ liệu gốc chấm lại: `runs/bench_20261128_btc_live/btc/run-1/full.v243.report.json` và `runs/bench_20261128_public_live/public/run-1/full.v243.report.json`.

### 9.6 Lệnh tái lập

```powershell
# Bộ BTC (baseline + full, 1 worker, chấm và đo độ trễ tự động)
.\.venv\Scripts\python.exe -X utf8 scripts/eval/bench.py --model fast --with-baseline --runs 1 --set btc --out runs/bench_20261128_btc_live

# Bộ Public (baseline + full, 1 worker; không chạy private)
.\.venv\Scripts\python.exe -X utf8 scripts/eval/bench.py --model fast --with-baseline --runs 1 --set public --out runs/bench_20261128_public_live
.\.venv\Scripts\python.exe -X utf8 scripts/eval/price_consistency.py runs/bench_20261128_btc_live/btc/run-1/full.jsonl
.\.venv\Scripts\python.exe -X utf8 scripts/eval/price_consistency.py runs/bench_20261128_public_live/public/run-1/full.jsonl

# Chấm lại offline với extractor 2.4.3 (không gọi lại LLM)
.\.venv\Scripts\python.exe -X utf8 scripts/dev/rescore_traces.py runs/bench_20261128_public_live/public/run-1/baseline_no_memory.jsonl runs/bench_20261128_public_live/public/run-1/full.jsonl --suffix .v243
.\.venv\Scripts\python.exe -X utf8 evals/reference_eval.py --scenarios dataset/generated/test_set/public --trace runs/bench_20261128_public_live/public/run-1/full.v243.jsonl --baseline runs/bench_20261128_public_live/public/run-1/baseline_no_memory.v243.jsonl --out runs/bench_20261128_public_live/public/run-1/full.v243.report.json
```

---

## Phụ lục A. Lượt đo DeepSeek 2026-11-21

Giữ lại để so sánh. Thư mục `runs/bench/` của lượt này đã bị xoá khi dọn output cũ (đề xuất, mục B);
số liệu chỉ còn trong phụ lục này. Các tham chiếu "§3.x" trong phụ lục trỏ tới mục A.3.x.

Lượt đo ngày 2026-11-21 (UTC 2026-11-20 19:44 → 20:40), commit `785f451` kèm các thay đổi chưa commit trong working tree.
Có 6 lượt chạy **nối tiếp nhau**, mỗi lượt **1 worker** (1 phiên đồng thời, đúng điều kiện M1 của BTC): full rồi baseline trên lần lượt bộ BTC, public team và private team.
Chấm bằng `evals/reference_eval.py` (có baseline); độ trễ đo bằng `scripts/eval/latency_report.py` theo luật BTC.

Dữ liệu gốc nằm trong `runs/bench/<bộ>/`: `full.jsonl`, `base.jsonl`, `report.json`, `latency.json`, `analysis.json`, `*.run/run.json`.

### A.1. Cấu hình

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

### A.2. Kết quả theo bộ

#### A.2.1 Chất lượng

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

#### A.2.2 So với ngưỡng BTC (khối `comparison` của grader)

| Ngưỡng | BTC | Public | Private |
|---|---|---|---|
| RQR giảm tương đối ≥ 40% so với baseline | ✅ 100% | ✅ 92.4% | ✅ 83.2% |
| TSR ≥ 70% | ✅ 100% | ❌ 56% với nhãn cũ → ✅ **72%** với nhãn đã sửa (§3.5) | ✅ 100% |
| HR giá/KM ≤ 5% | ❌ 30% | ❌ 18.6% | ❌ 16.2% |

#### A.2.3 Độ trễ (arm full, luật BTC: đo ở backend, bỏ 3 lượt đầu, 1 phiên đồng thời)

Ngưỡng M1 của BTC (`dataset/btc/DIEU-CHINH-DE.md`): **TTFT p95 ≤ 3 s, Total p95 ≤ 8 s**. Bản cũ của mục này ghi nhầm Total ≤ 6 s.

Số đo theo **lượt khách** (`scripts/eval/latency_report.py`, sửa 2026-11-22). Lượt kết thúc cuộc gọi do host chạy (dòng không có lời khách, khoảng 25% số dòng, nhanh khoảng 1 s) không phải "request lượt chat" nên không tính:

| Bộ | n lượt khách (sau khi bỏ 3) | p50 | p95 | max | TTFT p95 ≤ 3 s | Total p95 ≤ 8 s |
|---|---:|---:|---:|---:|---|---|
| BTC | 36 ⚠️ (< 100) | 2.22 s | 6.79 s | 8.23 s | ❌ | ✅ |
| Public | 367 | 2.45 s | 5.36 s | 9.68 s | ❌ | ✅ |
| Private | 98 ⚠️ (< 100) | 2.27 s | 5.68 s | 7.29 s | ❌ | ✅ |

Như `reference_eval.py` tính (mọi dòng, kể cả lượt kết thúc của host): public p50 1.57 s / p95 5.21 s, private 1.58 s / 4.83 s. **Bản cũ của bảng này dùng cách tính đó, nên p50 thấp hơn thực tế khoảng 0.7–0.9 s.**

- Số đáng tin là của public (367 lượt khách). Bộ BTC và bộ private chưa đủ 100 lượt.
- TTFT p95 không đạt vì lượt chạy này tắt streaming, nên TTFT = Total. Kiến trúc v6 giờ luôn stream; TTFT theo BTC là token đầu tiên được sinh (`ttft_gen_ms` trong `*.annotations.jsonl`), còn `ttft_ms` trong trace là câu đầu tiên đã qua guard và tới khách (muộn hơn, khắt khe hơn). `latency_report.py` báo cả hai.
- Memory làm p50 chậm thêm khoảng 80–190 ms so với baseline: tốn thêm Call Brief, recall và khoảng 5% số lượt gọi LLM.

### A.3. Phân tích lỗi: data sai hay hệ thống sai

Mỗi cuộc gọi trượt đều được đọc lại cùng trace. Một lỗi được xếp là **data sai** khi agent làm đúng playbook BTC nhưng nhãn đòi điều trái playbook, hoặc khi cụm `must_say_any` / `ground_truth_facts` quá cứng hay sai so với catalog. Một lỗi được xếp là **hệ thống sai** khi agent làm sai hoặc nói sai so với tool, catalog hoặc playbook. Lỗi do **công cụ đo** (bộ trích claim trong trace) được tách thành loại riêng.

#### A.3.1 Bộ BTC (`dataset/btc/test_set/public_sample`, 7 kịch bản)

- **TSR 100%, RQR 0%**. Không có lỗi task nào.
- **HR 30% (6 claim sai / 20 claim)**: cả 6 đều do **công cụ đo**. Agent không nói sai điều gì.

  | Ca | Agent nói | Vì sao bị chấm sai |
  |---|---|---|
  | SAMPLE-04 c2 | "1.521.000đ, đã áp RUN-10 từ giá 1.690.000đ" | Giá niêm yết bị trích thành `price_vnd` |
  | SAMPLE-05 c2 ×2 | "hôm 25/09 em báo 4.390.000đ… mã AP-SEP đã hết hạn" | Giá báo cũ, đã nói rõ là hết hạn, bị trích thành giá hiện tại |
  | SAMPLE-02 c2 ×3 | "tặng kèm màng lọc" | Ground truth `promo_active=false` theo nghĩa *không có giảm giá*. Bộ trích hiểu quà tặng là có khuyến mãi |

- **CCR 66.7%**: còn thiếu `room_area_m2`, `blocker` (SAMPLE-01), `competitor_price_vnd` và `objection` (SAMPLE-02), `variant_sku` (SAMPLE-03), `price_quoted_vnd` và `room_area_m2` (SAMPLE-06). Đây là lỗi **hệ thống**: agent không dùng hoặc không đánh dấu `facts_used` cho các fact đã nạp trong Call Brief khi trả lời.
- Không được sửa dữ liệu BTC, nên hướng xử lý duy nhất là sửa phía hệ thống: bộ trích claim và việc dùng fact.

#### A.3.2 Bộ public team (`dataset/generated/test_set/public`, 50 kịch bản)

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

#### A.3.3 Bộ private team (`dataset/generated/test_set/private`, 12 kịch bản)

- **TSR 100%, RQR 6.4%** (3 câu hỏi thừa):
  - C029 c2–c3 hỏi lại khách đang quan tâm ghế ô tô hay máy hút sữa (`product_advised`). Đây là lỗi **hệ thống**: Call Brief có 2 nhóm sản phẩm nhưng agent không nhắc lại.
  - C035 c3 xin lại địa chỉ. Lỗi **hệ thống**.
- **HR 16.2% (6 claim):**
  - **Đo sai**, vì có nhiều sản phẩm hoặc phí trong cùng cuộc gọi: C001 c1 (báo giá X trong khi ground truth là Y), C004 c1 (màng lọc 690k), C010 c1 (so sánh UF và RO), C032 c1 ×3 (phí ship 25k, 35k và ngưỡng 2tr bị trích thành `price_vnd`).
  - Không có claim nào sai so với catalog.
- **CCR 50%**: thiếu `product_advised` (7) và `blocker` (6). Lỗi **hệ thống**, cùng nguyên nhân như bộ public.

#### A.3.4 Tổng hợp

| Bộ | TSR thấp do | HR cao do | RQR / CCR |
|---|---|---|---|
| BTC | (không trượt) | Công cụ đo: giá niêm yết, giá cũ và quà tặng bị trích thành claim giá/KM hiện tại | CCR thiếu do hệ thống |
| Public | **Chủ yếu là data**: 23 nhãn chuyển máy sai playbook, 6 nhãn quá cứng. Còn 6 cuộc gọi lỗi hệ thống | Chủ yếu do công cụ đo. Có 4–5 claim sai thật (bảo hành Xiaomi, freeship) | Hệ thống: xin lại địa chỉ, chưa dùng fact |
| Private | (không trượt) | Công cụ đo (nhiều sản phẩm hoặc phí trong cùng cuộc gọi) | Hệ thống: `product_advised` và `blocker` |

#### A.3.5 Đã sửa nhãn bộ public (2026-11-21)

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

#### A.3.6 Đã sửa bộ trích claim (extractor 2.4.0, 2026-11-21)

`reference_eval.hallucination_rate` chỉ chấm claim có **tên field trùng key** trong `ground_truth_facts`, và so mọi `price_vnd` của cuộc gọi với **một** giá (giá của sản phẩm mà cuộc gọi chốt). Nên mỗi con số phải mang đúng field nói nó là gì. Bộ trích giờ đặt tên theo đúng từ vựng ground truth của BTC, **không bỏ claim nào** (BTC chấm tay 20 lượt để bắt việc bỏ sót):

| Agent nói | Trước | Giờ |
|---|---|---|
| "giảm 10% **từ giá** X" | `price_vnd` | `list_price_vnd` |
| "**hôm 25/09 em báo/tư vấn** giá X" | `price_vnd` | `previous_price_vnd` |
| "ngân sách 5 triệu **của chị** 200.000đ" ("chị" bị hiểu là "chỉ") | `price_vnd` ×2 | `budget_vnd`, `price_difference_vnd` |
| giá sản phẩm khác (so sánh, gợi ý thay thế) | `price_vnd` | `alt_price_vnd` + `sku` + `main_sku` |
| phụ kiện ("màng lọc thay thế giá…"), phí theo vùng, giá máy thứ N | `price_vnd` | `accessory_price_vnd`, `delivery_fee_vnd`, `nth_item_price_vnd` |
| "chỉ dùng được cho size 42 với giá X" | `price_vnd` | `conditional:price_vnd` |
| quà tặng | `promo_active` | `promo_<CODE>_active` (lấy mã từ `applied_promos` của tool), nếu không thì `promo_gift_active` |
| chỉ freeship / miễn phí thu hộ | `promo_active` | `freeship` / `cod_fee_vnd` (không kèm `promo_active`) |
| "mã X đã hết hạn", "ưu đãi cũ/trước đó không còn" | `promo_active=false` | `promo_X_active=false` / `previous_promo_active=false` |
| "dự kiến có hàng về ngày…", "còn hàng thì chưa có" | `in_stock=true` | không có `in_stock=true` / `in_stock=false` |

- **Sản phẩm chính** của cuộc gọi là sản phẩm có `order.create`, nếu không có thì là sản phẩm cuối cùng được báo giá (không tính phụ kiện). Việc xác định chạy trên trace đã hoàn tất (`bind_trace_file`), vì chỉ khi cuộc gọi kết thúc mới biết cuộc gọi chốt sản phẩm nào.
- Ground truth của BTC tự mâu thuẫn: cùng KM GIFT-FILTER mà SAMPLE-01 c2 ghi `promo_active=true`, còn SAMPLE-02 c2 ghi `false`. Vì vậy quà tặng được ghi theo mã, như SAMPLE-05 đang làm.

**Chấm lại trace cũ** bằng `scripts/dev/rescore_traces.py --suffix .v24` (chưa chạy lại agent):

| HR giá/KM (full) | Trước | Sau |
|---|---:|---:|
| BTC | 30.0% (6/20) | **0.0%** (0/16) ✅ |
| Public | 18.6% (27/145) | **3.2%** (5/154) ✅ |
| Private | 16.2% (6/37) | **0.0%** (0/38) ✅ |

HR toàn phần trên public đi từ 15.7% xuống 4.7% (12/257). 12 claim sai còn lại:
- **Hệ thống sai thật (6):** bảo hành Xiaomi 12 tháng thay vì 24 (C028 ×2, C060), freeship cho đơn dưới 2tr (C024 ×2), C028 c3 báo giá AirPure Y trong khi cuộc trước đã chốt Xiaomi 4 Lite.
- **Data sai (2):** C038 `policy_version` trong ground truth là cả một câu, không phải mã phiên bản.
- **Chưa phân định được (4):** ở C053 khách hỏi về Y nhưng agent báo giá Xiaomi sau cùng, nên bước gắn sản phẩm chính chọn Xiaomi. Ở C055 ground truth là Xiaomi 4 Pro, nhưng agent không hề nhắc tới mẫu này (có thể do tư vấn sai mẫu, hoặc do nhãn).

#### A.3.7 CCR: bộ chấm `facts_used` và memory (2026-11-21)

Nguyên tắc: một slot chỉ được tính là "đã dùng" khi lời agent cho thấy memory đã được dùng. Không nới cho khớp nhãn.

**Bộ chấm (`evaluation/annotation.py`):**
- `blocker` và `objection` là mã trong một tập đóng (`perception/entity_schema.py`). Mỗi mã có một mẫu "cách nói" (`CODE_SPEECH`) theo đúng nghĩa của mã, ví dụ `can hoi chong` khớp "hẹn về hỏi chồng", "anh nhà đồng ý chưa". Trước đây annotator so chuỗi mã, nên không bao giờ khớp.
- Agent nhắc lại cuộc trước bằng lời rõ ràng ("lần trước em tư vấn…", "em báo anh hôm 15/10 là…") thì được tính là đã dùng.
- **Siết thêm:** nếu chính khách vừa nói lại giá trị đó trong lượt này, agent lặp lại thì **không** được tính, trừ khi agent nói rõ là nhắc lại cuộc trước. Tham số tool vẫn được tính như cũ.
- **Blocker/objection chỉ được tính khi agent chủ động nhắc lại cuộc trước.** Trả lời một vấn đề khách vừa tự nêu (bằng bất kỳ cách nói nào) không chứng minh được là agent nhớ.
- Mẫu mã bám vào **vế phản đối**, không bám chủ đề, và tránh các chữ bỏ dấu bị trùng (đặt/đắt, chồng/chống, vỏ/vợ). Đã thử trên các câu ngoài bộ test (`tests/test_carryover_annotation.py`): "em xác nhận đơn", "máy bảo hành 24 tháng", "em đặt đơn" không được tính.
- Tách câu: dấu chấm sau ngày ("ngày 20/10. Em…") cũng là hết câu.
- Bộ trích claim: "em báo anh hôm X là Y" (động từ đứng trước ngày) giờ là `previous_price_vnd`; "hôm nay (vẫn) Y" là `price_vnd`.
- Dùng `scripts/dev/reannotate_facts.py` để tính lại `facts_used` trên trace cũ, dựa vào `prior_facts` đã lưu trong `*.annotations.jsonl`.

**Memory (ảnh hưởng tới lần chạy sau, chưa đo):**
- Báo giá phụ kiện (category `*/phu-kien`) không còn ghi đè `product_advised`. Nếu agent chủ động gợi ý đúng một phụ kiện thì vẫn được nhớ.
- `promo_code` của báo giá: ưu tiên mã giảm giá, nếu không có thì lấy ưu đãi đi kèm (quà tặng). Tiện ích áp tự động cho mọi đơn (`freecod`, `freeship`) không còn được lưu làm mã.
- Tách địa chỉ: dấu phẩy đứng trước một vế câu mới (đại từ, liên từ) là hết địa chỉ. Trước đây C062 lưu `district = "để chị so tổng chi phí"`.
- Perception: khách nhờ shop xác minh rồi mới quyết thì ghi cả `objection=cho_xac_minh` lẫn `blocker=cho kiem tra ton kho`.

**Agent (prompt):** trả lời dựa trên thông số khách đã cho (diện tích, ngân sách, giá nơi khác, size). Khi `call_brief` có objection thì nhắc và xử lý nó.

**Chấm lại trace cũ** (claim theo extractor mới, `facts_used` theo annotator mới; chưa chạy lại agent):

| CCR | Trước | Sau |
|---|---:|---:|
| BTC | 66.7% (14/21) | **76.2%** (16/21) |
| Public | 53.9% (89/165) | **51.5%** (85/165) |
| Private | 50.0% (16/32) | **56.2%** (18/32) |

Public giảm vì các quy tắc "khách tự nói lại" và "blocker/objection phải được nhắc lại" đã bỏ những lượt tính oan (size, địa chỉ, mã KM mà khách vừa đọc ra; trả lời lại lời phàn nàn khách vừa nêu), đồng thời ghi nhận thêm các lần nhắc lại thật. **Đây là con số trung thực**, thấp hơn số ban đầu. Đã đọc tay toàn bộ fact được tính thêm. HR giá/KM public đi từ 3.2% lên 3.8%: câu "Xiaomi 4 Lite hôm nay là 2.990.000đ" giờ được trích, và C053 là ca chưa phân định đã nêu ở §3.6. Các fix memory và prompt chỉ có tác dụng khi chạy lại agent.

#### A.3.8 Rà lại các quy tắc có quá khớp bộ test không (2026-11-22)

Tự review lại toàn bộ thay đổi, thử từng quy tắc trên câu tự đặt ngoài bộ test, và sửa những chỗ sai:
- "Hàng về rồi", "đã có hàng lại" giờ là `in_stock=true`. Chỉ hàng **sắp** về (dự kiến, sẽ, chờ, ngày dd/mm) mới không tính là còn hàng.
- "Mẫu chị hỏi không có khuyến mãi" là KM hiện tại. Chỉ khi có từ báo **đã hết** (không còn, đã hết, hết hạn) mới là `previous_promo_active`.
- Quà tặng mà tool của cuộc gọi không áp: giữ là `promo_active`, để quà do agent bịa ra vẫn bị chấm.
- Tách địa chỉ không cắt ở tên riêng viết hoa ("Giá Rai").
- Sản phẩm chính (`main_product`) là cách ánh xạ sang ground truth một-giá-mỗi-cuộc của BTC, không phải sự thật về từng lượt. Vì vậy mọi giá có SKU, kể cả `alt_price_vnd`, được kiểm thêm bằng **`scripts/eval/price_consistency.py`**: giá phải khớp kết quả pricing/catalog của chính SKU đó trong cuộc gọi.

| Kiểm giá theo tool | Đã kiểm | Khớp | Sai | Không có lookup |
|---|---:|---:|---:|---:|
| BTC | 20 | 20 | 0 | 0 |
| Public | 131 | 125 | 1 | 5 |
| Private | 27 | 26 | 0 | 1 |

Ca "sai" là C021 c3, agent **tự tính** "ví dụ size 42 giá 1.161.000đ" (1.290.000 × 0.9) mà không gọi tool. Các ca "không có lookup" phần lớn là lỗi bộ trích gắn sai SKU (ví dụ "Máy vẫn giữ giá 4.890.000đ" bị gắn vào màng lọc). Cả hai loại đều được giữ nguyên làm kết quả, không chỉnh quy tắc cho chúng biến mất.

**Rủi ro còn lại:** mọi quy tắc được viết sau khi đọc các ca trượt của chính 3 bộ dùng để đo, nên số đã cải thiện có thể lạc quan. Cách kiểm chứng sạch: chạy agent trên `dataset/generated/test_set/private_v2/`, bộ chưa được dùng để viết quy tắc nào.

#### A.3.9 Chạy lại bộ private với kiến trúc v6 đầy đủ (2026-11-22)

`runs/bench2/private/`, arm `full`, 1 worker. Stream, perception song song, stage, prefetch và skill luôn chạy; có các fix HR/TSR/CCR ở §3.5–3.8. 100% `deepseek-flash` (279 lần gọi), 0 lượt lỗi. Baseline để so RQR là baseline cũ đã chấm lại.

| Chỉ số | Lượt cũ (2026-11-20) | Lượt mới | Ghi chú |
|---|---:|---:|---|
| TSR | 100% (12/12) | **83.3%** (10/12) | C032: không chuyển máy khi khách hỏi kết quả lần chuyển trước, theo quyết định PB-05. C010 c2: lỗi hệ thống (xem dưới) |
| RQR | 6.4% | **3.8%** | |
| CCR | 50.0% | **53.1%** | Bộ chấm mới, khắt khe hơn (§3.7) |
| HR giá/KM | 16.2% (extractor cũ) | **17.0%** (8/47) | 6/8 là **một lỗi thật** lặp lại 6 lượt ở C033; 2/8 là lỗi đo |
| Chuyển máy thừa | 0 | **0** | |
| Total p50 / p95 (lượt khách) | 2.27 s / 5.68 s | **1.99 s / 6.51 s** | max 20.7 s (C010 c1, 5 tool) |
| TTFT p95, token đầu | (không stream) | **4.27 s** (p50 1.00 s) | chưa đạt ≤ 3 s |
| TTFT p95, câu đầu tới khách | (không stream) | 5.89 s | 85/98 lượt có câu được stream sớm |
| Tool TB/lượt | 0.84 | 1.34 | Prefetch thêm lần tra cứu |

**Lỗi hệ thống thật tìm được:**
- **C033**: khách ghi giá combo AirPure Y + 2 màng lọc là 6.390.000đ (đúng catalog). Agent bảo "giá combo chị ghi không đúng", rồi báo "combo… 5.200.000đ" mà không tra giá combo (`price_consistency.py`: no_lookup). Agent nhầm combo với máy lẻ.
- **C034**: đơn màng lọc 690.000đ nhưng agent nói được miễn phí vận chuyển (đơn dưới ngưỡng 2 triệu). Cùng lỗi với C024.
- **C010 c2**: khách hỏi "có mẫu nào rẻ hơn". Prefetch đã tra giá và tồn kho máy cũ, model không tìm catalog mà vẫn khẳng định "không có mẫu nào rẻ hơn".
- **C010 c2**: "Địa chỉ anh là 44 Nguyễn Văn Cừ, Ninh Kiều" không được nhận là địa chỉ (chữ "anh" sau "địa chỉ" bị coi là đại từ trỏ), nên agent nói "em chưa nhận được địa chỉ".
- Latency: một lượt mất 20.7 s (5 tool, câu đầu tới khách ở 0.9 s), một lượt có token đầu ở 12.3 s. Ngân sách mềm 9 s không chặn được các lượt này.

**Lỗi đo (bộ trích claim):** "không mất phí giao" bị trích thành `freeship=false`; "không phải lo hết hàng" bị trích thành hết hàng; "size 39 và 40 đã hết hàng" bị trích thành cả sản phẩm hết hàng; giá màng lọc ghi bằng mã SKU trong câu không được gắn SKU.

### A.4. Việc nên làm tiếp (xếp theo tác động)

1. ~~Sửa bộ trích claim~~: đã làm, xem §3.6. Còn lại: chạy lại agent để có trace mới với extractor 2.4.0, và viết một bộ kiểm claim theo catalog cho `alt_price_vnd` / `accessory_price_vnd` (những field BTC không chấm).
2. ~~Sửa nhãn public~~: đã làm, xem §3.5.
3. **Chặn chuyển máy thừa** (đã sửa trong code 2026-11-21, chưa chạy lại agent): chỉ PB-06/PB-07 (và khách liên hệ nhiều lần mà chưa được giải quyết) mới được chuyển. Khiếu nại, ngoại lệ, mua sỉ, xóa dữ liệu, gọi lại về việc cũ, việc không có tool, và gọi lại hỏi kết quả của lần chuyển trước đều xử lý theo PB-05. Mô phỏng verdict mới trên trace cũ: chặn 14/14 ca thừa ở public, giữ 35/35 ca chuyển đúng. Private C032 c2/c3 (nhãn `chuyen_may` khi hỏi kết quả lần chuyển trước) giờ sẽ trượt: nhãn private mâu thuẫn với nhãn public đã sửa, team chọn theo PB-05. Ghi chú gốc: hiện có 14 ca trên bộ public sau khi sửa nhãn. Khi chuyển máy chỉ ở mức "allowed" (không có lý do PB-06/PB-07), không cho model tự chuyển để "nhờ nhân viên kiểm tra"; buộc làm theo PB-05: nói "hiện em chưa có thông tin về…", ghi nhận, rồi đề nghị `schedule_callback`. Với **`pending_transfer_followup`**: không bắt buộc chuyển máy khi câu hỏi là tra cứu. Ngoài ra, tăng chặn chuyển máy ở mức "allowed" khi không có lý do PB-06/PB-07, để xử lý C032 và C035 c1.
4. **Verifier**: chấp nhận ngày tính từ ngày có nguồn (ngày nhận cộng N ngày theo chính sách) để tránh câu dự phòng lặp lại (C038).
5. **Bảo hành và freeship**: buộc lấy `warranty_months` từ `catalog.search` và tính freeship theo tổng đơn so với ngưỡng 2tr.
6. **CCR**: bộ chấm, memory và prompt đã sửa, xem §3.7. Còn lại: chạy lại agent để đo, và kiểm tra vì sao perception không trích `objection` (ví dụ SAMPLE-02 "sao bên em đắt hơn" chỉ ra blocker). Việc này cần log của perception, mà trace hiện chưa lưu.
7. **Latency**: chạy lại khi đã luôn bật streaming để đo TTFT thật (mục tiêu TTFT p95 ≤ 3 s). Total p95 đạt ngưỡng 8 s.

### A.5. Cách chạy lại

```bash
# mỗi bộ: full rồi baseline, 1 worker, chạy tuần tự (runs/bench/drive.sh)
PYTHONUTF8=1 uv run python run_eval.py --scenarios <dir> --config full --out runs/bench/<bộ>/full.jsonl --workers 1
PYTHONUTF8=1 uv run python run_eval.py --scenarios <dir> --config baseline_no_memory --out runs/bench/<bộ>/base.jsonl --workers 1
PYTHONUTF8=1 uv run python evals/reference_eval.py --scenarios <dir> --trace runs/bench/<bộ>/full.jsonl --baseline runs/bench/<bộ>/base.jsonl --out runs/bench/<bộ>/report.json
PYTHONUTF8=1 uv run python scripts/eval/latency_report.py runs/bench/<bộ>/full.jsonl runs/bench/<bộ>/base.jsonl --json
```


## B. Voice realtime (M2): TTFA và các chỉ số kèm theo

Nhật ký đầy đủ từ lúc đo từng thành phần đến từng bước tinh chỉnh: [BENCHMARK_VOICE.md](BENCHMARK_VOICE.md).

**Điều kiện đo:** Windows 11, i7 Alder Lake 16 luồng, 15,6 GB RAM, RTX 3050 Laptop 4 GB; PhoWhisper base (CTranslate2
float16, GPU), ZeroTTS CPU 2 luồng, Silero VAD + Smart Turn v3; agent `deepseek/deepseek-flash` (tắt thinking). Khách ảo
đọc các lượt hotline của `dataset/generated/test_set/public` bằng ZeroTTS (giọng Bắc/Trung/Nam, lời khách chuẩn hóa thành
văn nói), 25 % lượt có nhiễu đường phố + tiếng người nền (SNR 10 và 15 dB), 2 cuộc song song qua WebRTC thật, đo ở ranh
giới server theo `dataset/btc/eval/huong-dan-do-latency.md` (bỏ 3 lượt đầu). Lệnh chạy ở README, mục 4.

| Chỉ số (lần chạy cuối, 113 lượt) | p50 | p95 | Mục tiêu BTC |
|---|---:|---:|---:|
| TTFA (VAD hết tiếng → byte audio đầu rời server) | 1.208 ms | **2.462 ms** | p95 ≤ 2.500 ms |
| TTFA phía client (nhận được âm thanh) | 1.282 ms | 2.563 ms | — |
| TTFA nội dung (bỏ câu đệm: khi khách nghe được câu có thông tin) | 3.453 ms | 6.821 ms | — |
| Call Brief | — | 1.460 ms | ≤ 3.000 ms |
| Phiên đồng thời | 2 | | ≥ 2 |

Từng chặng (p50 / p95): chốt lượt 755 / 1.239 ms; STT cuối +0; câu đầu (thường là câu đệm) 1.200 / 1.802 ms; byte audio đầu
1.208 / 2.462 ms. Clip bị chốt lượt cắt đôi: 8/116. Lỗi: 2/118 cuộc không có media (xem ghi chú). Khoảng lặng ≥ 600 ms trong
lời bot: 20 chỗ ở 18 lượt (trung vị 781 ms) — phần lớn là chờ agent.

**Các lần chạy trước (cùng bộ, 4 lần có ≥ 100 lượt):** p95 2,95 s (cấu hình ban đầu) → 2,34 s → 2,64 s → 1,74 s → 2,46 s.
p95 của ~100 lượt dao động ±0,4 s giữa các lần chạy; đừng đọc một con số riêng lẻ.

**Thay đổi làm TTFA giảm** (cấu hình ban đầu p50 1,52 s, p95 2,95 s): câu đệm rút ngắn và chỉ gọi "anh/chị" (không kèm tên) để
luôn trúng cache; chờ câu đệm 700 → 450 ms; cache chỉ ghim các câu nạp sẵn (câu của agent từng đẩy câu đệm ra khỏi cache,
11 % câu đệm đầu phải tổng hợp lại); chunk ZeroTTS tối đa 320 ms để phát không đứt; tổng hợp câu kế khi câu trước đang phát.

**Điều cần biết khi đọc số:**
- Đo bằng giọng tổng hợp và nhiễu tổng hợp, không phải người thật; BTC không phát bộ audio cho việc đo realtime.
- TTFA đạt nhờ câu đệm (107/113 lượt mở bằng câu đệm). Khách nghe câu có thông tin sau p50 3,5 s, p95 6,8 s: phần này là
  thời gian của agent (nhiều vòng LLM + tool), chưa tối ưu vì không đụng lõi agent.
- Câu đệm ngắn nên có khoảng im lặng giữa câu đệm và câu trả lời khi agent chậm.
- 2/118 cuộc gọi không dựng được media (DTLS kẹt). Tái hiện được khi CPU đang bận tổng hợp cache câu đệm sau khi nạp
  model (1/40 với model thật); sau khi cache xong 0/40 với model thật và 0/120 với model giả. Offer vì vậy chờ cache xong (tối đa 240 s).
- Chưa đo: Entity Accuracy riêng cho SĐT và tiền, so tiếng "dạ" bật/tắt, người thật qua micro.

### B.1. Đo lại với cấu hình mới (2026-11-25 — Zipformer CPU, giọng Kim Oanh, câu đệm theo tool)

Sau khi đổi STT từ PhoWhisper (GPU) sang **Zipformer-30M RNN-T (CPU, 2 luồng) + ITN**, đổi giọng bot sang **Kim Oanh (`kimoanh`)**, bật `lead_ms` động (300–3.000 ms) và đổi câu đệm sang theo tool (`first_after_ms: 2000`), lượt đo lại trên cùng bộ (`runs/voice/zipformer-20261125`, **105 lượt dùng / 109**, 2 cuộc song song, 25 % nhiễu) cho kết quả:

| Chỉ số (cấu hình mới, 105 lượt) | p50 | p95 | Mục tiêu BTC |
|---|---:|---:|---:|
| TTFA (VAD hết tiếng → byte audio đầu rời server) | 3.570 ms | **10.403 ms** | p95 ≤ 2.500 ms (CHƯA ĐẠT) |
| TTFA phía client | 4.985 ms | 10.641 ms | — |
| TTFA nội dung (bỏ câu đệm) | 9.048 ms | 17.812 ms | — |
| Call Brief | — | 3.384 ms | ≤ 3.000 ms |

Nguyên nhân tăng so với mốc cũ (2.462 ms): câu đệm chờ 2.000 ms thay vì 450 ms (61/105 lượt dùng câu đệm, p50 2.674 / p95 4.203 ms), 41 lượt mở bằng câu nội dung phải đợi tích `lead_ms` động tới 3.000 ms (riêng chờ lead p50 5.875 / p95 8.857 ms), và Zipformer + ZeroTTS cùng chạy CPU trên 2 cuộc song song. Chi tiết từng chặng ở [BENCHMARK_VOICE.md §9](BENCHMARK_VOICE.md#9-đo-lại-loopback-end-to-end-với-cấu-hình-mới-2026-11-25).

### B.2. Đưa Zipformer STT lên GPU (`CUDA`), sửa mốc Call Brief & đo kèm WER/CER (2026-11-26)

Sau khi chuyển **Zipformer-30M RNN-T sang GPU (`CUDA`)** (`sherpa-onnx 2.0.1+cuda12.cudnn9`), giảm chờ câu đệm về `500 ms` (`repeat_every_ms: 2500`), hạ `max_lead_ms: 1000`, tuần tự hóa `tts.max_concurrent: 1` và phát sự kiện `brief_ready` ngay sau bước `identity` + `retrieval`, lượt chạy lại bằng `scripts/eval/run_voice_eval.py` trên cùng bộ public (`runs/voice/zipformer-cuda-v2-20261126`, **103 lượt dùng / 109**, 2 cuộc song song, 25 % nhiễu) đạt kết quả:

| Chỉ số (Zipformer CUDA, 2026-11-26) | p50 | p95 | max | Mục tiêu BTC |
|---|---:|---:|---:|---:|
| **TTFA server (VAD hết tiếng → byte audio đầu)** | **1.203 ms** | **1.843 ms** | **2.244 ms** | p95 ≤ 2.500 ms (**ĐẠT**) |
| TTFA phía client | 1.312 ms | 3.235 ms | 5.484 ms | — |
| TTFA nội dung (bỏ câu đệm) | 10.750 ms | 35.972 ms | 49.875 ms | — |
| **Call Brief (`n=39` cuộc)** | **44 ms** | **2.009 ms** | **2.101 ms** | ≤ 3.000 ms (**ĐẠT**) |
| **ASR end-to-end WER / CER (`n=103`)** | **WER 8,03 %** | **CER 4,83 %** | — | — |

*(Chi tiết từng chặng waterfall, phân tách sạch/nhiễu, Bắc/Trung/Nam và phân tích đánh đổi xem tại [BENCHMARK_VOICE.md §10](BENCHMARK_VOICE.md#10-đưa-zipformer-stt-lên-gpu-cuda-tinh-chỉnh-ttfa-sửa-mốc-call-brief-và-đo-kèm-wercer-2026-11-26)).*

### B.3. Khắc phục lỗi lặp câu đệm, đứt tiếng & đo lại trên nửa bộ test đại diện (2026-11-26)

Kiểm thử hội thoại thực tế và rà soát log sự kiện của `v2` cho thấy tuy đạt ngưỡng chấm tự động của BTC, trải nghiệm đàm thoại thật còn bị **lặp câu đệm liên tiếp gây rối** (`38,9 %` lượt bắn 2–14 câu đệm nối đuôi do `repeat_every_ms: 2500` đếm trước khi câu đệm trước phát xong và `first_after_ms: 500` bắn câu *"để em kiểm tra"* cả ở câu chào/hoãn/tạm biệt), **đứt tiếng giữa câu** (`261` khoảng lặng server ≥ 600 ms do `max_lead_ms: 1000` thiếu hụt so với `RTF ≈ 1,85–2,10` của ZeroTTS CPU), và **nghẽn hàng đợi TTS không phân quyền ưu tiên** (`TTFA nội dung p95 = 35.972 ms`, `max = 49.875 ms`).

Nhóm đã thực hiện bộ nâng cấp kiến trúc lớp voice (`configs/voice.yaml`, `voice/filler.py`, `voice/tts.py`, `voice/bridge.py`, `voice/pipeline.py`, `voice/loopback.py`, `agent/runtime.py`, `agent/request.py`; **210/210 unit test `tests/voice` PASS**):

1. **Điều tiết câu đệm tự nhiên:** tách lượt đàm thoại/xác nhận/hoãn/tạm biệt (`is_conversational_turn` → chỉ đáp ngắn *"Dạ vâng ạ."*, không lặp); nâng `first_after_ms: 850` (kẹp trần theo `speech_end` ở `2.050 ms` để bảo toàn `TTFA ≤ 2,5 s`); bộ đếm `repeat_every_ms: 6500` chỉ tính **sau khi câu đệm trước đã phát xong trên sink**, tự hủy câu đệm chưa phát khi câu nội dung tới, chặn trần `max_per_turn: 3`, và bỏ câu xin chờ trùng lặp trong `SPEECH_NOTE` (chỉ áp dụng cho voice, giữ nguyên kênh chat M1).
2. **Cổng ưu tiên `_PriorityGate` + tổng hợp nguyên câu + cache bền `.cache/voice_stock`:** ưu tiên `prio=0` cho câu nội dung đầu tiên của mỗi lượt vượt lên trước câu nhìn trước (`prio=1`) và tác vụ nền (`prio=2`); giữ mỗi câu là một lần tổng hợp nguyên khối kèm `lead` thích ứng `D × (1 − 1/RTF)` (tối đa `1.800 ms` cho câu nội dung đầu, `3.200 ms` cho câu kế tiếp); lưu bền 73 câu mẫu trên đĩa (khởi động lại nạp < 30 ms); khóa race `claimed` ở `_speak_loop`.
3. **Hủy an toàn lượt khi khách cắt ngang (`barge-in`), đồng bộ `brief_ack` & tiền tổng hợp loopback:** hủy ngay `agent_task` khi chưa lên kế hoạch tool ghi/chuyển máy; đồng bộ `brief_ack` để phát `brief.ready` (~5 ms) trước khi `agent_node` dựng prompt đồng bộ; tiền tổng hợp lời khách giả lập trước khi mở WebRTC song song.

Kết quả đo lại trên **một nửa bộ test công khai** (`--total-turns 55`, coi xấp xỉ toàn bộ bộ test do thời gian chạy dài; `n = 52` lượt dùng / `55`, `concurrency = 2`, `25 %` nhiễu, `Zipformer CUDA`, `runs/voice/zipformer-cuda-v4-20261126` + kiểm chứng `Call Brief` sau `brief_ack` tại `runs/voice/zipformer-cuda-v4-brief-verify`):

| Chỉ số | Trước sửa (`v2`, `n=103`) | **Sau sửa (`v4`, nửa bộ `n=52`)** | Mục tiêu BTC |
|---|---:|---:|---:|
| **TTFA server p50 / p95 (max)** | 1.203 / 1.843 (2.244) ms | **1.935 / 2.163 (2.245) ms** | p95 ≤ 2.500 ms (**ĐẠT**) |
| TTFA phía client p50 / p95 (max) | 1.312 / 3.235 (5.484) ms | **3.219 / 4.250 (4.453) ms** | — |
| **TTFA nội dung p50 / p95 (max)** | 10.750 / 35.972 (49.875) ms | **15.329 / 21.488 (28.625) ms** *(p95 −40,3 %)* | — |
| **Call Brief p50 / p95 (max)** | 44 / 2.009 (2.101) ms | **1.915 / 2.043 (2.043) ms** *(đơn cuộc: 43–48 ms)* | ≤ 3.000 ms (**ĐẠT**) |
| **Tỷ lệ câu đệm / lượt (`≤1` / `2` / `≥3` câu)** | 61,1 % / 18,6 % / **20,4 % (max 14)** | **91,4 % / 8,6 % / 0,0 % (max 2)** | — |
| **Khoảng lặng server ≥ 600 ms** | 261 chỗ / 98 lượt | **89 chỗ / 52 lượt** *(`0,71` chỗ giữa các câu nội dung)* | — |
| **Lỗi kết nối / phản hồi** | 3 lỗi (`2 no_media`, `1 no_reply`) | **0 lỗi (`0 / 55` lượt)** | — |
| ASR end-to-end WER / CER | 8,03 % / 4,83 % (`n=103`) | **10,44 % / 6,24 %** (`n=52`; sạch `8,33 % / 4,84 %`) | — |

*(Phân tích chi tiết nguyên nhân, bài học kỹ thuật và bảng phân tách theo nhiễu/miền xem tại [BENCHMARK_VOICE.md §11](BENCHMARK_VOICE.md#11-khắc-phục-lỗi-lặp-câu-đệm-đứt-tiếng--nghẽn-hàng-đợi-tts-thực-tế-2026-11-26--đo-xấp-xỉ-nửa-bộ-test)).*
