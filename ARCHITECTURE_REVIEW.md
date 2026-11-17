# Đánh giá kiến trúc: vì sao agent chậm và nên thiết kế lại thế nào

> Viết ngày 2026-11-17, dựa trên các phép đo trong phiên làm việc này (nguồn ghi ở từng mục).
> Mọi con số "dự kiến" là **ước tính**, chưa đo. Mọi con số khác là **đo thật** trên máy dev,
> model `gpt-6-luna` (alias `fast`), qua API OpenAI.

## 1. Tóm tắt

**Agent chậm không phải vì model nặng, prompt dài hay code xử lý chậm.** Nó chậm vì kiến trúc buộc
mỗi lượt phải gọi LLM **nhiều lần nối tiếp nhau**, và mỗi lời gọi tốn tối thiểu khoảng 2 giây dù
nội dung ngắn hay dài.

```
thời gian một lượt  ≈  2 s × (số lời gọi LLM nối tiếp)  +  ~1 s
```

| Loại lượt | Số lời gọi LLM nối tiếp | Thời gian đo được |
|---|---|---|
| Chào, cảm ơn | 2 (`extract` → orchestrator) | 4,7–7,5 s |
| Hỏi giá/tồn kho một sản phẩm đã nêu tên | 3 (`extract` → gọi tool → trả lời) | 7–9 s |
| Tư vấn chọn sản phẩm | 4 (`extract` → tìm → báo giá → trả lời) | 10–13 s |
| Tư vấn + guard bắt viết lại | 6–7 | 15–19 s |
| Lượt đầu tiên dùng RAG sau khi khởi động | như trên + nạp model embedding | 37–70 s |

Ngưỡng BTC (`dataset/btc/eval/huong-dan-do-latency.md`): **TTFT p95 ≤ 3 s, Total p95 ≤ 8 s**. Hiện tại
p95 ≈ **20–21 s** (cả public 510 lượt và private 136 lượt), TTFT = Total vì không stream.

Ba nguyên nhân gốc, theo mức ảnh hưởng:

1. **Thiết kế "sinh rồi kiểm rồi sinh lại".** Guard kiểm tra *sau khi* LLM viết xong, nếu sai thì gọi
   LLM viết lại; lần viết lại được phép gọi thêm tool, sinh ra bản nháp mới bị kiểm lại. Cùng một câu
   hỏi: 3 vòng (10,5 s) hoặc 6 vòng (18,4 s), tuỳ guard có bắt hay không.
2. **Mọi việc cần LLM đều nằm trên đường găng.** `extract` (LLM rút thực thể, ~3 s) chạy *trước* và
   chặn orchestrator, dù phần lớn kết quả của nó chỉ để ghi memory sau khi trả lời.
3. **LLM tự đi tìm dữ liệu từng bước.** Model phải gọi `catalog_search` để biết SKU, rồi mới báo giá,
   rồi mới trả lời: 3 lời gọi cho một câu tư vấn, trong khi host đã có sẵn danh sách sản phẩm ứng viên
   từ lời khách (`catalog_candidates`) nhưng không dùng để tra trước.

## 2. Kiến trúc hiện tại của một lượt

```
request
  │
  ├─ mask PII, chuẩn hoá text                                   (~0 s)
  ├─ perception: extract  ── LLM #1 ──────────────────────────── ~2,5–3,4 s   ← chặn mọi bước sau
  │
  └─ LangGraph (agent/harness.py)
       working → orchestrator ── LLM #2 ─ chọn tool ──────────── ~2,3 s
                     │
                     ├─ dispatch → tool (MCP commerce / RAG) ─── ~0 s (RAG 0,4–1,3 s; lần đầu 20–52 s)
                     ├─ observe → orchestrator ── LLM #3 ──────── ~2,3 s (tool phụ thuộc kết quả trước)
                     ├─ ...                      ── LLM #4 ─ trả lời nháp
                     ├─ guard bắt lỗi → viết lại ── LLM #5 ─ (được gọi thêm tool → lặp lại)
                     └─ respond: guard cuối (xóa câu, đổi lời)
  │
  └─ ghi memory (SQLite, Mem0) trong lượt
```

Code liên quan: `agent/runtime.py` (`_run_turn`), `perception/pipeline.py` và `perception/extract.py`,
`agent/harness.py` (graph), `agent/nodes/orchestrator.py` (vòng gọi model và vòng viết lại),
`agent/nodes/respond.py` (guard cuối).

## 3. Bằng chứng: đã loại trừ những gì

| Nghi vấn | Cách đo | Kết quả | Kết luận |
|---|---|---|---|
| Code host xử lý chậm | Chạy runtime thật với LLM giả, RAG và commerce thật | **0,04 s/lượt** (lượt đầu 0,46 s) | Không phải |
| Nạp lại model mỗi lượt | Như trên + đọc code | Model embedding nạp **một lần mỗi tiến trình** (`@lru_cache` trong `mcp_servers/rag_server.py`) | Không phải (trừ lần đầu) |
| litellm thêm độ trễ | Gọi thẳng OpenAI vs qua `LLMClient` | 2,0 s vs 1,8 s | Không phải |
| Prompt dài | Prompt 22 token vs 12.830 token | 1,8 s vs 1,9 s | Không phải; cắt token không giúp latency |
| Prompt cache | Phát lại payload orchestrator có/không cache | 2,1–3,7 s vs 2,9 s | Cache giúp chi phí, không giúp latency |
| Chạy song song nhiều worker | Private 1 worker vs public 4 worker | p95 21,6 s vs 21,3 s | Không phải |
| Model chậm hơn model khác | Đo sàn độ trễ 5 model OpenAI | gpt-6-luna 1,8–1,9 s; gpt-5-nano 1,4 s; gpt-4.1-mini, gpt-5-mini 1,2–1,7 s | Đổi model chỉ bớt ~0,3–0,6 s/lời gọi |
| **Số lời gọi LLM nối tiếp** | Ghi từng vòng orchestrator của lượt tư vấn | 3–6 vòng + `extract`; mỗi vòng ~2–3 s | **Đúng: đây là nguyên nhân** |

Phân bổ thời gian trung bình mỗi lượt (31 lượt, 3 kịch bản public, `scripts/eval/latency_breakdown.py`):

| Thành phần | Tỷ lệ | Ghi chú |
|---|---|---|
| LLM orchestrator | ~50% | 2,1–2,4 vòng/lượt trung bình, tối đa 6 |
| LLM `extract` | ~23% | 1 lời gọi/lượt, ~6.700 token, đã cache gần 100% mà vẫn ~3 s |
| `policy_search` (RAG) | ~19% | Gần như toàn bộ do lần nạp model đầu tiên |
| Tool commerce | ~0% | |
| Còn lại | ~8% | |

## 4. Phân tích từng vấn đề thiết kế

### 4.1 Guard "sinh rồi kiểm rồi sinh lại" (nguyên nhân số 1 của p95)

Ghi từng vòng của cùng câu *"Chị cần máy lọc không khí cho phòng khách 25 m², ngân sách 5 triệu"*:

| Lần | Vòng | Thời gian | Điều xảy ra |
|---|---|---|---|
| A | 3 | 10,5 s | tìm → báo giá → trả lời |
| B | 4 | 15,0 s | + 1 lần viết lại |
| C | 6 | 18,2 s | nháp bị guard "hỏi lại điều đã biết" (diện tích 25 m²) → lần viết lại gọi lại báo giá 2 lần → nháp mới |
| D | 6 | 18,4 s | guard "hỏi lại điều đã biết" → gọi lại giá và tồn kho → nháp mới bị guard "con số chưa có nguồn" (4.890.000đ) → viết lại lần nữa |

Cơ chế (`agent/nodes/orchestrator.py`, đoạn sau khi có bản nháp):

- Bản nháp được kiểm bởi nhiều guard: grounding (khẳng định giá/kho/đơn chưa tra), con số chưa có
  nguồn (`verifier.py`), hỏi lại điều đã biết (`ask_guard.py`), bắt buộc chuyển máy, lộ từ nội bộ.
- Nếu có lỗi, host gửi bản nháp + ghi chú cho model viết lại, **với `tool_choice="auto"`**. Model hay
  gọi lại tool, tạo vòng tool mới, rồi lại ra bản nháp, và bản nháp này lại đi qua toàn bộ guard.
- Thiết kế dự định "một lần viết lại", nhưng thực tế một lần viết lại kéo theo 2–3 vòng.

Vì sao model hay vi phạm guard: guard là **kiểm tra ngầm sau khi viết** (regex, đối chiếu số), còn
model chỉ thấy luật dưới dạng chữ trong system prompt ~13.600 ký tự cùng data block ~5.000 ký tự. Model
không biết trước cụ thể câu nào sẽ bị bắt (ví dụ nhắc lại "phòng 25 m²" bị coi là hỏi lại; dùng giá
niêm yết trong kết quả catalog bị coi là "chưa có nguồn" vì chưa gọi `pricing_get_quote`). Nghĩa là
nhiều lần viết lại đến từ **khoảng cách giữa điều prompt nói và điều guard kiểm**, không hẳn do model kém.

### 4.2 `extract` chặn đường găng

- `extract` chạy trước orchestrator ở mọi lượt (`agent/runtime.py` gọi `run_pipeline`), ~3 s.
- Đo trên 174 lượt public: LLM rút ~340 thực thể; luật (regex) chỉ rút 39. Luật không có `sku`/
  `product_name` (142), `blocker` (38), `qty`, `outcome`, `has_children`; `intent` luôn `unknown`.
- Ai đọc kết quả `extract` *trong lượt*: `working.py` (ô sản phẩm, giỏ), `checkout.py` (size/màu, địa
  chỉ), `identity.py` (SĐT), `retrieval.py` (ngày để chọn phiên bản chính sách). Phần lớn còn lại
  (blocker, outcome, has_children...) chỉ dùng để **ghi memory sau khi trả lời**.
- Hệ quả: 3 s mỗi lượt cho một việc mà phần lớn không cần trước khi trả lời.

### 4.3 LLM tự dò dữ liệu từng bước

- Model **đã gọi gộp** các tool độc lập trong một vòng (có vòng gọi 6 tool cùng lúc).
- Nhưng các tool phụ thuộc thì phải nối tiếp: chưa biết SKU thì chưa báo giá được →
  `catalog_search` (vòng 1) → `pricing_get_quote` + `inventory_check` (vòng 2) → trả lời (vòng 3).
- Host đã tính sẵn `catalog_candidates(cleaned)` từ lời khách (trong `extract.py`) nhưng chỉ dùng làm
  gợi ý cho LLM, không dùng để tra giá/tồn kho trước.

### 4.4 Các vấn đề phụ

| Vấn đề | Ảnh hưởng | Trạng thái |
|---|---|---|
| Model embedding RAG nạp lười lần đầu (20–52 s) | Lượt đầu 37–70 s | Đã thêm warm-up trong `run_eval.py`; **API/UI chưa có** |
| Không stream | TTFT = Total, không thể đạt TTFT ≤ 3 s | Chưa làm (`PLAN_LATENCY.md` L3) |
| Ghi memory trong lượt | Nhỏ (~ms), nhưng nằm trên đường găng | Có thể đẩy ra sau |
| Timeout provider không có tác dụng | Một lượt treo 19 phút | Đã sửa (`wait_for` 45 s trong `LLMClient`) |
| UI đặt `API_AGENT_TIMEOUT=8` | Lượt tư vấn (~10–19 s) bị cắt, trả lỗi 504 | Cấu hình của người dùng, chưa đổi |
| Gọi `catalog_search` cả khi không cần (hỏi chính sách đổi size) | +1 vòng | Chưa xử lý |

## 5. Kiến trúc đề xuất

Nguyên tắc: **dữ liệu do host lấy trước và song song; LLM chỉ viết một lần; guard sửa tại chỗ thay vì
bắt viết lại; việc phục vụ memory làm sau khi trả lời.** Đây là cách các agent hội thoại có độ trễ
thấp thường làm. Nhóm chưa đo hệ thống nào khác, nên so sánh này là về nguyên tắc, không phải số liệu.

```
request
  │
  ├─ (A) Tiền xử lý tất định, ~50 ms
  │     PII mask · luật rút thực thể (SĐT, size, màu, thanh toán, ngày, địa chỉ)
  │     · catalog_candidates · verdict chuyển máy (handoff_rules, đã tất định)
  │
  ├─ (B) Prefetch song song (asyncio.gather), ~0,5–1 s
  │     CRM/identity · RAG chính sách (đã warm) · với SKU ứng viên: giá + tồn kho + KM
  │
  ├─ (C) MỘT lời gọi LLM chính, stream ra
  │     prompt có sẵn mọi dữ liệu đã tra; tool chỉ dùng cho HÀNH ĐỘNG (tạo đơn, đổi đơn,
  │     chuyển máy, hẹn gọi lại) hoặc khi prefetch không đoán đúng sản phẩm
  │
  ├─ (D) Guard sau: sửa tại chỗ (xóa/đổi câu); viết lại tối đa 1 lần, chỉ chữ (không gọi tool),
  │     chỉ cho lỗi nghiêm trọng (giá/kho chưa có nguồn, thiếu chuyển máy bắt buộc)
  │
  └─ trả lời cho khách
        │
        └─ (E) Sau khi trả lời (ngoài đường găng): LLM extract đầy đủ → ghi memory,
              journey, semantic; lượt sau chờ việc này xong (khách nói mất vài giây nên thường kịp)
```

Dự kiến (ước tính, cần đo):

| Loại lượt | Hiện tại | Đề xuất | Lời gọi LLM nối tiếp |
|---|---|---|---|
| Chào / cảm ơn | 4,7–7,5 s | ~2–3 s | 1 |
| Hỏi giá/kho sản phẩm đã nêu | 7–9 s | ~3 s | 1 |
| Tư vấn chọn sản phẩm | 10–19 s | ~3–4 s | 1 (2 nếu prefetch đoán sai) |
| Tạo đơn / chuyển máy | 9–14 s | ~5–6 s | 2 (hành động + xác nhận) |
| TTFT (stream) | = Total | ~1,5–2,5 s | |

### Đánh đổi và rủi ro

| Thay đổi | Rủi ro | Cách giảm rủi ro |
|---|---|---|
| Prefetch theo `catalog_candidates` | Tên sản phẩm nghe sai (ASR) → tra nhầm sản phẩm | Chỉ prefetch khi khớp chắc; vẫn cho LLM gọi tool khi prefetch trống hoặc mơ hồ |
| `extract` ra sau | Lượt hiện tại thiếu thực thể chỉ LLM rút được (sku, blocker) | Luật + prefetch phủ phần cần ngay; phần còn lại chỉ cho memory |
| Guard sửa tại chỗ | Câu trả lời cụt hơn khi bị xóa câu | Đo HR giá/KM và đọc tay một mẫu |
| Viết lại không gọi tool | Có lúc thật sự cần tra thêm | Giữ ngoại lệ cho guard grounding (khẳng định giá/kho chưa tra) |
| Thay đổi lớn cùng lúc | Không biết thay đổi nào làm tụt TSR | Làm theo giai đoạn, mỗi giai đoạn chạy A/B |

## 6. Lộ trình sửa theo giai đoạn

Mỗi giai đoạn: chạy private + public, **TSR không được thấp hơn bản trước quá 4 điểm**, HR giá/KM không
tăng; ghi số vào `BENCHMARK.md`.

| GĐ | Việc | Dự kiến giảm | Rủi ro | Công sức |
|---|---|---|---|---|
| 0 | Warm-up RAG + LLM lúc khởi động API (`api/services.py`); xem lại `API_AGENT_TIMEOUT`; ghi số vòng và guard bị bắt vào trace để đo được | Bỏ lượt 37–70 s ở UI | Thấp | 0,5 ngày |
| 1 | Vòng viết lại chỉ sửa chữ (`tool_choice="none"`), tối đa 1 lần/lượt, ngoại lệ guard grounding; guard "hỏi lại điều đã biết" chỉ bắt câu hỏi thật | 5–8 s ở lượt bị viết lại; p95 giảm rõ | Thấp–vừa | 1 ngày |
| 2 | Prefetch song song: SKU ứng viên → giá + tồn kho + KM trước lời gọi LLM; không gọi `catalog_search` khi không cần | ~2–5 s ở lượt tư vấn/hỏi giá | Vừa | 2–3 ngày |
| 3 | `extract` ra khỏi đường găng: luật cho phần cần ngay, LLM chạy nền sau khi trả lời, lượt sau chờ | ~3 s mọi lượt | Vừa–cao (memory) | 2–3 ngày |
| 4 | Stream câu trả lời, đo TTFT đúng định nghĩa (`PLAN_LATENCY.md` L3) | TTFT thật | Thấp | 1–2 ngày |
| 5 | A/B model nhanh hơn (gpt-5-mini, gpt-5-nano) với cùng kiến trúc mới | ~0,3–0,6 s mỗi lời gọi | Vừa (chất lượng) | 1 ngày đo |

Thứ tự này đặt việc ít rủi ro, nhiều tác dụng lên trước. Sau GĐ 1–2, phần lớn lượt dự kiến còn 2–3 lời
gọi LLM; sau GĐ 3, còn 1–2.

## 7. Vấn đề trong cách đánh giá (benchmark)

Ngoài latency, cách đo hiện tại có những điểm làm số liệu kém tin cậy:

| Vấn đề | Hệ quả | Đề xuất |
|---|---|---|
| Bộ private chỉ 12 kịch bản, mỗi kịch bản = 8,3 điểm TSR | Không phân biệt được cải thiện thật với dao động | Chạy 2–3 lần, báo trung bình và khoảng; mở rộng bộ private |
| Mỗi số liệu là 1 lần chạy; public dao động ±4 điểm | So sánh giữa hai bản code dễ sai | Báo khoảng dao động cạnh mỗi số |
| Nhãn do LLM sinh, đã sửa nhiều lần | Một phần TSR thay đổi do nhãn chứ không do agent | Chấm lại mọi lượt chạy cũ bằng nhãn hiện tại trước khi so |
| TTFT = Total | Không đo được tiêu chí TTFT của BTC | Stream (GĐ 4) |
| `reference_eval.py` không bỏ 3 lượt warm-up | Lượt cold start lọt vào số liệu | Warm-up trước khi đo (đã làm cho `run_eval.py`); `scripts/eval/trace_latency.py` báo cả hai cách |
| Call brief đo 0–4 ms, chỉ là đọc SQLite | Thiếu bước kiểm tra tính mới (KM còn hạn, tồn kho) mà BTC yêu cầu | Đưa bước kiểm tra tính mới vào phép đo |
| Trace không ghi số vòng và guard bị bắt | Không thấy được vì sao một lượt chậm | Ghi vào trace phụ (annotations) |
| Một lỗi nhà cung cấp (content policy) làm `run_eval` báo lỗi cả lượt chạy | Mất số liệu, phải chấm tay | `content_policy_fallbacks` sang Gemini; ghi lỗi thay vì dừng export |
| Memory và collection Mem0 của các lượt chạy không được dọn | Tốn ổ đĩa (runs 245 MB, Mem0 100 MB); UI nhớ khách cũ giữa các lần test | Script dọn dẹp; hướng dẫn reset memory khi test UI |

## 8. Điểm tốt nên giữ

- **Guard tất định cho an toàn:** chặn lộ PII, chặn tạo đơn khi khách chưa đồng ý, chặn số liệu không
  nguồn, luật chuyển máy theo playbook. Đây là lý do TSR và an toàn ổn; đề xuất ở trên **giữ** các
  guard này, chỉ đổi cách chúng sửa (sửa tại chỗ thay vì sinh lại).
- **Tool commerce/RAG qua MCP:** nhanh (~0 s), tách bạch, dễ thay.
- **Memory có nguồn gốc (provenance) và trạng thái fact:** nền tốt cho Call Brief.
- **Harness đánh giá tách sạch giữa các kịch bản:** runtime, SQLite memory, namespace Mem0 và commerce
  đều mới cho mỗi kịch bản.

## 9. Nguồn số liệu trong phiên

| Số liệu | Nguồn |
|---|---|
| p95, TSR, HR theo lượt chạy | `runs/public/fixes-20261117/`, `runs/private/opt-w4-20261117/` (report, trace) |
| Phân bổ thời gian theo thành phần | `scripts/eval/latency_breakdown.py` trên 3 kịch bản public |
| Số vòng orchestrator mỗi lượt | Ghi trực tiếp lời gọi `LLMClient.acompletion` trên runtime như UI |
| Sàn độ trễ từng model | Gọi thẳng OpenAI, 4–5 lần mỗi model, prompt 22 và ~12.800 token |
| Overhead của host | Runtime thật với LLM giả, RAG và commerce thật |
| `extract` LLM vs luật | 174 lượt khách của 24 kịch bản public |
| Chi phí | `run.json` của lượt public: 1,22 USD / 140 cuộc (ước tính theo bảng giá litellm) |
