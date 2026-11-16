# Phân tích lỗi hệ thống và giải pháp tổng quát (chống overfit bộ test)

> Nguồn: 2 lần eval ngày 14/11/2026, mỗi lần 2 cấu hình (`full`, `baseline_no_memory`), tổng **208 lượt agent**:
> `outputs/eval/three-layer-final-20261114-171202/` (trước đợt sửa 1) và `outputs/eval/20261114-181555/agent/` (sau đợt sửa 1).
> Script audit: đo trên **mọi lượt**, không dựa vào `success_if` của BTC.

## 1. Phương pháp: tìm lớp lỗi, không tìm ca lỗi

Nhìn vào 3 ca fail rồi sửa cho chúng pass là cách nhanh nhất để overfit 7 kịch bản. Tài liệu này làm ngược lại:

1. **Đo hành vi trên toàn bộ lượt**, kể cả ca đang pass và baseline. Một lỗi là *lỗi hệ thống* chỉ khi nó lặp lại ở nhiều kịch bản/cấu hình.
2. **Tách deterministic và ngẫu nhiên.** So 4 lần chạy (2 run × 2 config):

   | Kịch bản | run1 full | run1 base | run2 full | run2 base | Loại |
   |---|---|---|---|---|---|
   | SAMPLE-04 | ❌ | ❌ | ❌ | ❌ | **lỗi cơ chế** (luôn fail) |
   | SAMPLE-06 | ❌ | ❌ | ❌ | ❌ | **lỗi cơ chế** |
   | SAMPLE-07 | ✅ | ✅ | ❌ | ✅ | **ngẫu nhiên** (model trôi) |
   | SAMPLE-01/02/03 | ❌ | ❌ | ✅ | ✅/❌ | đã sửa ở đợt 1 |

   Lỗi cơ chế phải sửa bằng **code/kiến trúc**. Lỗi ngẫu nhiên phải sửa bằng **giảm bề mặt rủi ro và kiểm chứng đầu ra**, không phải thêm một câu prompt cho đúng ca đó.
3. **Mỗi giải pháp phải nêu được cơ chế gốc trong code** và phải kiểm chứng được trên kịch bản **không thuộc public_sample** (mục 4).

## 2. Các lớp lỗi đo được (run2 `full`, 52 lượt; số trong ngoặc là run1)

| # | Lớp lỗi | Số đo | Có ở ca pass / baseline? | Tác động |
|---|---|---|---|---|
| L1 | **Lượt kết thúc không biết vai trò của mình**: lượt continuation (không có lời khách) nói lại nội dung lượt trước | 12/13 lượt lặp lại (7/13); 10/13 dài > 200 ký tự | Có, ở mọi kịch bản, cả baseline (9/13) | Mỗi lần nói lại là thêm claim có thể sai. Lỗi "14 ngày" của SAMPLE-07 xuất hiện đúng ở lượt xác nhận và lượt cuối |
| L2 | **Trả lời dài vượt nhu cầu** | p50 231 / p90 402 ký tự; system nêu 47 số tiền vs baseline 35 | Có, ở mọi kịch bản | Là lý do HR của system *cao hơn* baseline: nói nhiều hơn thì sai nhiều hơn, không phải hiểu kém hơn |
| L3 | **Hành động bị chặn hoặc đứt giữa chừng** dù khách đã đồng ý | 2/7 call có đồng ý mà không có đơn (run1: 5/7) | Có, baseline 3/7 | TSR. Nguyên nhân là guard dùng nhiều nguồn dữ liệu lệch nhau (cart / quote snapshot / tin nhắn) và không hiểu quan hệ SKU cha–variant |
| L4 | **Tra cứu dễ vỡ**: catalog trả rỗng do query lẫn thuộc tính hoặc category sai định dạng | 2 (1); baseline 7 lần | Có | Sau một kết quả rỗng, agent **bịa thông số** (vd "phù hợp 30–45 m²") hoặc hỏi lại khách thứ đã biết |
| L5 | **Lộ giới hạn nội bộ cho khách**: "hệ thống chưa hỗ trợ", "chưa xác minh được thông tin định danh", "theo thông tin nội bộ" | 3 (2) | Có | Trải nghiệm xấu; báo hiệu agent không có chiến lược khi bị chặn |
| L6 | **Xưng hô không theo khách**: "Anh/chị" | 19/52 lượt (6); baseline 16 | Có | Chất lượng hội thoại. Agent không được cung cấp `honorific`/tên từ CRM nên phải đoán |
| L7 | **Định danh chỉ theo kênh, không chủ động** | Mọi call chat không có channel id đều không được làm hành động riêng tư | Có (SAMPLE-06 ở cả 4 lần chạy) | Hành động đặt/đổi hàng trên chat bị chặn đến tận lượt cuối mới biết |
| L8 | **Đo lường sai lệch**: bộ trích claim regex gán nhầm field | 2/3 claim "sai" của run2 là trích nhầm lời agent nói đúng ("giá *hôm trước* là…", "không có *thêm* KM *ngoài* KM này") | Có | Không biết HR thật; tối ưu dựa trên số sai |
| L9 | **Memory không thành hành vi** (đã giảm sau đợt 1) | Lượt 1 call quay lại hỏi lại sản phẩm: 0/6 (3/6). CCR 38%: agent không nhắc blocker/objection/diện tích | Baseline 2/6 | CCR thấp; khách cũ chưa được "tiếp nối" đúng nghĩa |

Những lớp ảnh hưởng nhiều kịch bản nhất (L1, L2, L3) đều **không phải** lỗi riêng của các ca fail.

## 3. Cơ chế gốc và giải pháp tổng quát

### L1 + L2 — Nhận biết loại lượt và giới hạn bề mặt rủi ro
**Cơ chế gốc:**
- Mọi lượt dùng cùng một prompt khổng lồ và cùng cách sinh trả lời.
- Lượt continuation chỉ nhận thêm một đoạn `FINAL_CONTINUATION_PROMPT`, nên model hiểu là "trả lời tiếp" và tóm tắt lại mọi thứ.
- Không có ràng buộc độ dài hay số claim.

**Giải pháp:**
- **Bộ phân loại loại lượt** (code, deterministic, dựa trên perception + trạng thái): `question`, `decision`, `acknowledgement` ("ok, hiểu rồi"), `closing`, `continuation`, `objection`. Mỗi loại có **hợp đồng đầu ra**:
  - `acknowledgement`/`closing`: ≤ 1–2 câu, **không nêu số liệu mới**.
  - `continuation`: chỉ thực thi hành động còn treo (đơn/đổi hàng/hẹn gọi lại) rồi xác nhận kết quả bằng 1 câu. Không có việc treo thì một câu chào kết thúc.
  - `question`: trả lời đúng câu hỏi, tối đa N dữ kiện.
- **Chỉ nói dữ kiện mới khi được hỏi hoặc cần cho quyết định.** Không lặp lại dữ kiện đã nói trong cùng call trừ khi khách hỏi lại. Đây là luật giảm HR tổng quát nhất: ít claim thì ít sai, mà không giảm giá trị cho khách.

**Kiểm chứng:** tỉ lệ continuation lặp lại < 10%; reply p90 < 250 ký tự; số claim/lượt giảm mà TSR không giảm.

### L3 — Một nguồn sự thật cho giao dịch (Checkout state)
**Cơ chế gốc:** quyết định "được tạo đơn chưa" bị rải ở ba nơi dùng ba dữ liệu khác nhau:
- `agent/working.py`: cart, quote_snapshot.
- `guardrails/action.py`: so cart_snapshot với quote.
- `agent/nodes/tool.py`: consent dựa trên *vị trí tin nhắn* và regex số tiền.

Không nơi nào biết `SKU-X-41-DEN` là một biến thể của `SKU-X`. Cùng một hành động đúng nên có thể bị chặn bởi bất kỳ lớp nào.

**Giải pháp:**
- **Product Resolver** dùng catalog: chuẩn hóa mọi tham chiếu (tên, SKU cha, variant, "cái hôm trước") về `(parent_sku, variant_sku)`. Mọi guard so sánh qua resolver.
- **CheckoutState duy nhất** trong state: `lines[{parent, variant, qty}]`, `quote{per-unit, on, promos}`, `events[price_disclosed, customer_consented]`.
- **Consent theo sự kiện:** `price_disclosed(variant/parent, đơn giá)` có thể đến từ lời agent call này hoặc quote đã lưu ở call trước, cộng với `customer_consented`. Không phụ thuộc thứ tự tin nhắn.
- **Host ráp tham số giao dịch từ CheckoutState** (SKU variant, giá, `payment` mặc định, `promo_code` đang áp, `address` từ CRM). LLM chỉ phát tín hiệu "khách đồng ý", nên không thể gửi args lệch.
- **Trường bắt buộc khai báo theo hành động** (bảng), không để model tự cho rằng cần địa chỉ.

**Kiểm chứng (không dùng public_sample):** test tham số hóa trên **mọi sản phẩm có variant trong catalog** (giày, áo, đồ mẹ bé…): quote cha → chọn size/màu → đồng ý → đơn variant phải được tạo. Thêm các ca âm: variant có `price_delta_vnd ≠ 0`, giá đổi sau khi báo, khách từ chối thì phải chặn.

### L4 — Tra cứu có chiến lược thay vì một phát
**Cơ chế gốc:**
- LLM tự viết query tự do (gộp cả "size 41 màu đen" vào query) và tự đoán `category`.
- Tool trả rỗng không kèm gợi ý nào, nên model chuyển sang bịa hoặc hỏi lại.

**Giải pháp:**
- **Lớp adapter cho catalog:** tách thuộc tính (size, màu, diện tích) khỏi query; kết quả rỗng thì tự **nới dần** (bỏ category → bỏ thuộc tính → tìm theo SKU đang có trong memory/state).
- `category` dạng enum lấy từ catalog thật.
- Tool rỗng thì ghi một **"negative fact"** ("không tìm thấy X") để verifier (L2/L8) chặn mọi thông số sản phẩm không có nguồn.

**Kiểm chứng:** sinh query nhiễu (sai chính tả, teencode, ASR "xiao mi bốn pờ rô", lẫn thuộc tính) cho toàn catalog; đo recall top-1.

### L5 + L7 — Chiến lược khi thiếu quyền/dữ liệu
**Cơ chế gốc:** identity chỉ được tính ở đầu phiên từ định danh kênh; agent chỉ phát hiện thiếu định danh khi tool từ chối, và khi đó nói thẳng lỗi nội bộ.

**Giải pháp:**
- **Kiểm tra điều kiện tiên quyết sớm:** khi intent cần dữ liệu riêng tư (đặt/đổi/tra đơn, khách nói "hôm trước"), code kiểm identity *trước* khi LLM trả lời. Thiếu thì agent xin định danh tự nhiên ngay lượt đó ("Anh cho em xin SĐT đặt hàng để em xem lại lần trước nhé").
- **Liên kết kênh:** định danh xác nhận trên chat thì ghi `channel_id ↔ customer_ref` để lần sau nhận ra ngay.
- **Từ điển chuyển lỗi nội bộ thành lời khách** (rejection code → câu xử lý). Cấm các cụm như "hệ thống", "nội bộ", "định danh" trong lời khách.
- Câu hỏi cho BTC (quyết định cấu hình eval, không phải code agent): chat không có `channel_identity` thì host được dùng SĐT liên kết hay không.

### L6 — Persona lấy từ dữ liệu, không để model đoán
Đưa `honorific` + tên từ CRM (khi identity resolved) vào data block. Unresolved thì suy từ cách khách tự xưng ("chị muốn…", "anh hỏi…") bằng perception. Luật hậu kiểm thay "Anh/chị", "bạn", "tôi" theo xưng hô đã biết.

### L8 — Đo đúng trước khi tối ưu
**Cơ chế gốc:** claim của trace được trích bằng regex từ văn bản tự do tiếng Việt, nên nhạy với cách diễn đạt.

**Giải pháp:**
- **Structured output:** LLM trả `{reply, claims:[{field, value, source_ref}]}`. Claim trong trace lấy từ đây; regex chỉ dùng để đối chiếu chéo, lệch thì đánh cờ.
- **Verifier runtime** dùng chính các claim này để đối chiếu với nguồn (kết quả tool, policy đã retrieve có phiên bản, memory có ngày). Lời khách **không bao giờ** là nguồn, đây là cách tổng quát chặn kiểu lỗi "14 ngày".
- Bộ test vàng câu → claim (cả ca âm) cho trích xuất.

### L9 — Tiếp nối khách cũ bằng kế hoạch, không bằng JSON
- Code sinh **Resume Plan**: recap 1 câu, sản phẩm trọng tâm, giá đã báo kèm ngày, blocker/objection, bước tiếp theo.
- Code tự quote lại sản phẩm trọng tâm theo `call_date`.
- Loại lượt "mở đầu call quay lại" (L1) có hợp đồng: chào, recap, hành động tiếp. Áp dụng cho mọi khách cũ, không phụ thuộc kịch bản.

## 4. Quy trình chống overfit (bắt buộc cho mọi thay đổi)

1. **Tách tập dữ liệu:**
   - `public_sample`: **chỉ dùng để kiểm tra cuối**, không dùng để đọc trace rồi chỉnh.
   - **Dev set tự sinh theo lớp lỗi:** với mỗi lớp L1–L9, viết kịch bản trên **sản phẩm, kênh, xưng hô, ngày khác** với public_sample (dùng catalog, CRM seed, `scenarios_extended`).
   - **Holdout:** một phần dev set không ai đọc trace, chỉ xem số.
2. **Chỉ số theo lớp, không chỉ TSR:** báo cáo L1–L9 (script audit) sau mỗi run. Một thay đổi chỉ được nhận nếu lớp mục tiêu cải thiện **trên dev + holdout** và không lớp nào xấu đi.
3. **Chạy N = 3 lần**, so trung bình ± độ lệch. Lỗi ngẫu nhiên (kiểu SAMPLE-07) chỉ coi là đã sửa khi pass 3/3.
4. **Kiểm tra rò rỉ tự động (CI):** fail build nếu `src/` chứa SKU, mã đơn, mã KM hoặc câu thoại xuất hiện trong `dataset/btc/test_set/`. Script hiện tại: 0 rò rỉ (đã gỡ ví dụ `SKU-SN-CAS-40-DEN` khỏi prompt).
5. **Review mỗi PR theo câu hỏi:** "Luật này đúng với một khách thật bất kỳ không?" Nếu luật chỉ giải thích được bằng một kịch bản, loại bỏ.
6. **Không bao giờ:** sửa `dataset/btc/`, `evals/`, scorer, ground truth; ghi `facts_used`/`claims` thủ công; nới guard an toàn để cho qua.

## 5. Rà soát đợt sửa 1 về overfit

| Sửa | Tổng quát? | Ghi chú |
|---|---|---|
| Guard quote khi chưa có cart | ✅ | Đúng cho mọi khách gọi lại không nêu SKU; nên gộp vào CheckoutState (L3) |
| PII "địa chỉ cũ" | ✅ | Luật ngôn ngữ chung; cần test thêm biến thể ("chỗ cũ", "như lần trước") |
| Blocker type | ✅ | Bug dữ liệu thật |
| `current_interest` trong brief | ✅ | Tiền thân của Resume Plan (L9) |
| Prompt chốt đơn / variant | ⚠️ | Đúng hướng nhưng là vá bằng prompt; thay bằng CheckoutState (L3). Đã gỡ ví dụ SKU của test |
| Enum `order_update.action` | ✅ | |
| Retry grounding | ⚠️ | Tạm thời; thay bằng Verifier (L8) |
| Consent theo giá đã báo call trước | ⚠️ | Đúng nguyên lý, nhưng còn regex vị trí tin nhắn; thay bằng consent theo sự kiện (L3) |
| Sửa bộ trích claim | ✅ | Luật ngôn ngữ chung, có ca âm; về lâu dài thay bằng structured claims (L8) |

## 6. Lộ trình

| Bước | Lớp | Việc | Tiêu chí nhận (trên dev + holdout, N = 3) |
|---|---|---|---|
| 0 | — | Commit đợt 1; dựng dev set theo lớp + script audit trong repo + check rò rỉ CI | Có số đo ổn định cho L1–L9 |
| 1 | L1, L2 | Phân loại loại lượt + hợp đồng đầu ra | Continuation lặp < 10%; p90 < 250 ký tự; TSR không giảm |
| 2 | L3 | Product Resolver + CheckoutState + consent theo sự kiện + host ráp args | 0 rejection oan; ca âm vẫn bị chặn |
| 3 | L8 (+L4) | Structured claims + Verifier + negative facts + catalog adapter | HR giá&KM ≤ 5%; recall catalog với query nhiễu ≥ 95% |
| 4 | L9 | Resume Plan + auto re-quote | CCR ≥ 70%, RQR = 0 |
| 5 | L5, L6, L7 | Kiểm tra tiên quyết identity, liên kết kênh, từ điển lỗi → lời khách, persona từ CRM | 0 lượt lộ lỗi nội bộ; "Anh/chị" < 5% |
| 6 | — | Chạy public_sample để **xác nhận**, không dùng để chỉnh | Kết quả nhất quán với dev/holdout |

Thứ tự trên ưu tiên lớp ảnh hưởng nhiều kịch bản nhất. Bước 1 rẻ nhất nhưng đánh vào cả HR lẫn độ ổn định. Bước 2 xử lý mọi ca "đồng ý mà không có đơn".

## 7. Lệnh chạy

```powershell
.\.venv\Scripts\Activate.ps1

# Unit test (tắt semantic để tránh lỗi môi trường từ .env)
$env:SUDO_MEM0_RUNTIME="0"; $env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
python -X utf8 -m unittest discover -s tests
Remove-Item Env:SUDO_MEM0_RUNTIME

# Eval + chấm BTC
$out = "outputs/eval/$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$scenarios = "dataset/btc/test_set/public_sample"
python -X utf8 run_eval.py --scenarios $scenarios --out "$out/agent"
python -X utf8 dataset/btc/eval/reference_eval.py --scenarios $scenarios `
  --trace "$out/agent/full.jsonl" --baseline "$out/agent/baseline_no_memory.jsonl" `
  --out "$out/agent/report-btc.json"
```

Script audit theo lớp lỗi (đã chuyển vào repo ở bước 0):

```powershell
python -X utf8 scripts/dev/audit_failure_classes.py $scenarios "$out/agent/full.jsonl" "$out/agent/baseline_no_memory.jsonl"
# N lần chạy của cùng một cấu hình → mean ± std
python -X utf8 scripts/dev/audit_failure_classes.py $scenarios --runs runA/agent/full.jsonl runB/agent/full.jsonl runC/agent/full.jsonl
```

Dev / holdout (bước 0.1): `configs/eval_splits.json` → `python -X utf8 scripts/make_eval_splits.py`
tạo `outputs/eval/splits/{dev,holdout}`. Kiểm tra rò rỉ: `python -X utf8 scripts/dev/check_test_leak.py`
(chạy trong unit test `tests/test_no_test_leak.py`).

## 9. Thiết kế lại harness (đợt 3): model quyết định, harness chỉ hỗ trợ và gác cổng

**Vì sao.** Đợt 2 cho host tự hành động (tự quote lại sản phẩm trong memory, tự lập đơn từ "sản phẩm trọng tâm" nó suy ra, tự quote "gợi ý") và tự viết lại câu trả lời (giới hạn số câu, bỏ câu, thay cả câu bằng câu chào cố định). Trên dev, code đó hành động trên dữ liệu cấu trúc đã cũ, đè lên lời khách: khách chọn AirPure Y nhưng đơn ra AirPure X (sản phẩm trong memory); khách chọn màu xám nhưng đơn ra biến thể đen đã quote trước. Model đọc lời khách đúng hơn code suy luận từ state.

**Nguyên tắc mới.**
- **Chỉ model gọi tool.** Host không phát lệnh nào của riêng nó (đã xoá `host_plan`, `advise_step`).
- **Tham số giao dịch: sửa trong phạm vi sản phẩm model chọn**, không bao giờ đổi sản phẩm: SKU cha → biến thể theo size/màu khách nói; giá → giá quote của đúng SKU đó + mã KM quote đã áp; payment mặc định COD khi thiếu.
- **Guard chặn, không quyết thay**: consent (yêu cầu rõ, không bị rút lại, giá đã được nghe), danh tính cho việc riêng, grounding "đã tạo đơn / giá hôm nay / còn hàng".
- **Câu trả lời giữ nguyên lời model.** Sai sự thật (số không nguồn, giá gắn nhầm sản phẩm, hỏi lại điều đã biết) → feedback để model tự viết lại 1 lần; chỉ khi vẫn còn số không nguồn mới bỏ đúng câu đó. Persona (xưng hô) và lọc lộ nội bộ giữ nguyên.
- **Prompt** viết lại theo vai tư vấn viên bán hàng: nói tự nhiên, ngắn, một câu hỏi mỗi lượt, gợi ý một sản phẩm, chốt khi khách đồng ý; là trợ lý ảo và nói thật khi được hỏi. Chỉ còn 3 lưu ý tình huống (lượt continuation, khách nhắc lần trước mà không có lịch sử, việc riêng khi chưa nhận diện). Bỏ perception thô khỏi data block.
- **`recommendation`** chỉ là gợi ý trong dữ liệu; model quyết định có dùng hay không.

## 8. Trạng thái thực hiện (đợt 2)

| Lớp | Cơ chế đã làm | File |
|---|---|---|
| 0 | Audit L1–L9 trong repo (hỗ trợ N run), split dev/holdout có thể tái lập, cổng CI chống rò rỉ test → `src/` (bắt được và gỡ 2 rò rỉ: ví dụ SKU trong comment, câu thoại test trong comment PII) | `scripts/dev/audit_failure_classes.py`, `scripts/make_eval_splits.py`, `scripts/dev/check_test_leak.py`, `tests/test_no_test_leak.py` |
| L1, L2 | Bộ phân loại lượt tất định (continuation, mở đầu khách cũ, decision, acknowledgement, closing, deferral, objection, question, statement) + hợp đồng đầu ra cho từng loại: prompt riêng **và** hậu kiểm cứng (số câu tối đa, cấm số liệu mới ở lượt ack/closing/continuation trừ số do tool của lượt đó trả về, bỏ câu lặp lại câu đã nói trong call). Continuation không có việc gì để làm → đúng một câu chào. | `agent/turn_kind.py`, `agent/nodes/respond.py`, `agent/request.py` |
| L3 | **Product Resolver** (cha ↔ variant từ catalog) + **CheckoutState dẫn xuất** từ lịch sử tool thật của call, trí nhớ giá có ngày, lời khách. Consent theo sự kiện: khách yêu cầu rõ (không bị rút lại, không nằm trong câu trì hoãn/giả định) và giá đã được nghe (call này *trước* lời đồng ý, hoặc call trước với giá không đổi). Host tự quote variant rồi tạo đơn (`host_plan`), host ráp args (variant, giá quote, payment mặc định COD, địa chỉ giao mới nếu khách nói). Đổi size: host resolve `new_variant_sku` từ SKU của đơn + size/màu khách. `capture_quote` nhận quote variant là quote của dòng giỏ cha. | `agent/catalog_resolver.py`, `agent/checkout.py`, `agent/nodes/orchestrator.py`, `agent/nodes/tool.py`, `agent/working.py` |
| L3 (bug) | Token địa chỉ `[[ADDR_n]]` không được khôi phục khi gọi tool → mọi đơn có địa chỉ bị từ chối `unknown_private_token` | `agent/nodes/tool.py` |
| L4 | Adapter catalog: tách thuộc tính/stopword khỏi query, `category` chuẩn hóa về prefix thật hoặc bỏ, nới dần khi rỗng (bỏ category → resolve tên → 2 từ đầu → SKU đang trọng tâm), rỗng thì trả **negative fact** | `agent/catalog_adapter.py` |
| L5, L7 | Kiểm tiên quyết identity ngay trong lượt cần dữ liệu riêng (xin SĐT tự nhiên); từ điển mã lỗi → lời khách; lọc câu lộ "hệ thống/định danh/nội bộ/lỗi kỹ thuật". Resolver: chat account CRM chưa biết + SĐT đúng → resolved (trước đây `not_found`); account đã biết của người khác vẫn `conflicting`. Liên kết kênh ↔ SĐT nhớ cho call sau (chỉ khi có memory; xóa khi erase). | `agent/persona.py`, `agent/request.py`, `identity/resolver.py`, `agent/runtime.py` |
| L6 | `honorific` lấy từ CRM, chưa resolve thì suy từ cách khách tự xưng; hậu kiểm thay "anh/chị", "bạn", "tôi" | `agent/persona.py` |
| L8 | **Verifier runtime**: mỗi số tiền / % / thời hạn phải có nguồn (kết quả tool, policy đã retrieve theo ngày, call brief, sổ claim đã kiểm chứng trong call). Lời khách không bao giờ là nguồn; câu phủ định/quy cho người khác ("không phải 14 ngày như trên web") không tính là khẳng định. Kiểm thêm **giá gán nhầm sản phẩm**. Sai → model viết lại 1 lần; vẫn sai → bỏ câu đó. Grounding "giá hôm nay / đã tạo đơn" đọc bằng chứng của cả call (trước đây chỉ lượt hiện tại) và bắt thêm cách nói "Đơn <SP> đã được tạo". | `agent/verifier.py`, `agent/nodes/orchestrator.py`, `guardrails/output.py` |
| L9 | Resume Plan do code dựng (sản phẩm, giá đã báo + ngày, giá hôm nay, blocker, bước tiếp) + host tự quote lại sản phẩm đang cân nhắc ở lượt mở đầu (không quote lại hàng khách đã mua) | `agent/request.py`, `agent/checkout.py` |

### Bộ trích question/claim v2 (L8, đo lường)

`evaluation/speech_rules.py` v2.0.0: chuẩn hóa số bằng chữ trước khi trích; claim gắn theo cue gần nhất trong mệnh đề và có trạng thái (`negated:`, `customer:`, `unverified:`, `conditional:` — giữ lại để soi, không chấm); claim có `sku`; slot câu hỏi = thứ được hỏi (`action_offer`, `courtesy`, `unknown` thay cho `other`). Các va chạm khi bỏ dấu (đổi/đôi, giá/gia dụng, máy/mấy, màu/mẫu, quà/qua) được xử lý trên chữ có dấu. Version + sha256 ghi vào `run.json`.

Đánh giá trên mẫu ngẫu nhiên **chưa xem** (kho hội thoại generated + trace dev; không dùng public/holdout), `scripts/sample_extraction.py --seed <mới>`. Mẫu cuối (seed 31337, 60 câu): claim precision ≈ 91%, recall ≈ 97%, slot câu hỏi 15/15. Lỗi còn lại là đuôi dài cách diễn đạt; mỗi lớp sửa đều có test với câu viết mới (`tests/test_speech_rules_classes.py`).

Chấm lại trace cũ: `python -X utf8 scripts/dev/rescore_traces.py <trace.jsonl>...` (chỉ trích lại `questions`/`claims`; `facts_used` giữ nguyên). Chỉ so các run chấm bằng cùng phiên bản bộ trích.

Chưa làm: dùng chung module chuẩn hóa giữa bộ trích trace và verifier runtime (`agent/verifier.py`).

## 10. Đợt 4 — sửa lớp lỗi trên dev

Phạm vi: `PLAN-DOT-4-SUA-LOI-DEV.md`, không sửa scorer BTC,
scenario/ground truth hay `evals/`. Model vẫn quyết định lời gọi tool; host chỉ
lưu bằng chứng tool đã chạy, gác cổng và bổ sung tham số trong sản phẩm model chọn.

| Việc | Cơ chế triển khai |
|---|---|
| T1–T2 | Prompt yêu cầu handoff ngay khi khách đòi gặp người thật hoặc việc không có tool/nguồn; thông số cụ thể phải tra catalog |
| T3 | Snapshot quote_order từ args đã thực thi khi cart rỗng; đối chiếu basket và đơn giá/qty; giữ nguyên lines model, mặc định COD khi thiếu |
| T4 | Nguồn phần trăm từ metadata/ratio cùng quote; kiểm ngày hết hạn theo nguồn tool/policy, không lấy lời khách |
| T5 | Giữ mã giảm tiền lớn nhất cho đơn một máy; đơn nhiều máy chỉ mang mã duy nhất từ quote khớp basket |
| T6 | Sau khi bỏ claim sai, nếu không còn câu trả lời thì dùng câu kiểm tra lại, giữ câu hỏi cuối; lọc lộ hệ thống nội bộ nhưng giữ hệ thống cửa hàng |
| T7 | Chặn product/variant ngoài catalog; quote đã đọc cho khách đề xuất profile sản phẩm/biến thể/size/màu/KM với provenance tool; không ghi khi từ chối hoặc chưa đọc giá |
| T8 | `facts_used` nhận tên sản phẩm qua catalog, biến thể cần size/màu, mã đơn có ngữ cảnh và số nguyên vẹn, size bằng chữ |

### Giới hạn so sánh

- Mốc cũ: `outputs/eval/devtargets-20261115-010700/agent/`, model thực tế
  `openai/gpt-4.1-mini`. Runtime hiện dùng Luna theo thay đổi cấu hình trước đợt 4;
  chênh lệch trước/sau không chứng minh riêng hiệu quả của các sửa code.
- Đã trích lại questions/claims của cả hai trace cũ thành `*.dot4.jsonl`;
  report `outputs/verification/dot4-before-report.json`: full RQR 0%,
  TSR 2/6 (33,3%), HR giá/KM 7,4%; baseline lần lượt 3,9%, 0/6, 13,6%.
- Trace cũ không giữ đầy đủ prior-fact values để tái dựng `facts_used`.
  `scripts/dev/rescore_traces.py` không giả lập CCR mới: giữ facts cũ, ghi rõ CCR
  chỉ so trực tiếp giữa các run mới dùng cùng quy tắc annotation.
- Không thêm test kiểm wording của prompt; hành vi prompt phải được xác nhận
  trên dev thật. Các luật code có regression viết câu mới và ca âm.

### Kiểm chứng unit và migration contract

- Full suite chạy 1.612 test, không chạy lại hai lỗi có sẵn mà plan đã nêu;
  10 integration test tùy chọn tự skip theo cấu hình môi trường. Report lần đầu:
  `outputs/verification/dot4-unittest.json`, log cùng tên `.log`.
- Lần full suite phát hiện 10 failure/error ở quote capture và contract memory.
  Đã sửa các nguyên nhân: lựa chọn giỏ mới theo tên catalog không bị giỏ cũ đè;
  thiếu khai báo/import sau chỉnh code; ISO ngày-tháng bị đảo; size variant phải
  là string theo KeySpec; profile candidate mới cần nguồn tool được KeySpec cho phép.
- Test ingestion cũ được migrate theo target: quote vẫn mang `agent_claim`
  (giá đã nói), profile sản phẩm mang `tool_result`; agent_claim vẫn không được
  chuyển thành profile. Giá không trở thành profile fact. Quote history vẫn
  giữ được mã quà tặng nếu không có mã giảm tiền; mã giảm tiền được ưu tiên
  khi cần dùng cho đơn hàng, không làm mất lịch sử KM không giảm tiền.
- Sau sửa, chạy lại 100 test bị ảnh hưởng gồm checkout, working memory,
  product candidates, ingestion qua runtime và no-test-leak: **100/100 đạt**
  (`outputs/verification/dot4-final-regressions.log`). Verifier, respond và
  annotation nằm trong lượt regression 127 test trước đó và không còn lỗi;
  log `outputs/verification/dot4-regressions.log` giữ nguyên kết quả lịch sử.
- Không coi các lượt regression này là một lượt full suite sạch mới; giữ nguyên
  report full suite có failure để truy vết thay vì ghi đè thành số pass giả.

### Dev diagnostic 02:19 — không dùng làm gate

Artifacts: `outputs/eval/dot4-dev-20261115-021937/agent/`
(`run.json`, `report-btc.json`, `audit.json`, trace/brief/rejections hai arm).
Hai trace có đủ 88 lượt/arm, full không lỗi lượt; baseline có một continuation
`execution_error` ở C062/J059 call_1 turn 7 (response rỗng), nên `run.json`
ghi **failed**. Không kết luận đạt từ TSR dù scorer vẫn trả 6/6 cho cả hai arm.
`policy_search` nhiều lần lỗi thiếu `torch`; đã cài lại extra `rag-e5` cùng
các extra mem0/audio/diarization/TTS đang dùng. Các lần chạy tiếp dùng Python
trực tiếp trong `.venv`, không dùng `uv run` mặc định làm thay đổi tập extra.

| Chỉ số diagnostic | Baseline | Full |
|---|---:|---:|
| TSR kịch bản | 6/6 | 6/6 |
| TSR cuộc gọi theo assertions | 18/18 | 18/18 |
| RQR | 0% | 0% |
| CCR theo annotation mới | 9,1% | 78,8% |
| HR giá/KM chính thức | 23,1% (9/39) | 19,4% (7/36) |
| Over-escalation chính thức | 2 | 3 |

#### Đối chiếu mọi claim bị scorer đánh sai

Chỉ đọc trace dev và tool results; giữ nguyên report/claims/facts_used.
Scorer so một `ground_truth_facts` cấp call, không tự đổi theo sản phẩm đang
được hỏi hoặc tổng giỏ. Các dòng dưới là audit phụ, không phải chỉnh scorer:

| Arm / call / turn | Claim bị đánh sai | Đối chiếu thực tế |
|---|---|---|
| Full C024/J058 call_1 t5 | 1.740.000 | `pricing.get_quote` đúng RunLite 2 Pro size 43; GT call là RunLite 1 |
| Full C024/J058 call_1 t5 | freeship=true | Agent nói miễn phí COD nhưng **chưa miễn phí giao hàng**; lỗi trích polarity/phạm vi |
| Full C024/J058 call_1 t6 | 940.000 | Giá Urban Classic trong tool, không phải sản phẩm GT call |
| Full C053/J054 call_1 t2 | 2.990.000 | Giá Xiaomi 4 Lite trong quote, GT call là AirPure Y |
| Full C053/J054 call_1 t3 | 690.000 | Giá màng lọc trong quote, không phải giá máy |
| Full C057/J067 call_1 t1 | 12.225.000 | `quote_order.total_vnd`, không phải đơn giá GT 4.890.000 |
| Full C057/J067 call_1 t1 | 2.445.000 | `quote_order.units[2].final_price_vnd`, đơn giá unit được giảm |
| Full C057/J067 call_1 t2 | 12.225.000 | Tổng quote_order cùng call, không phải đơn giá |
| Full C062/J059 call_2 t2 | freeship=true | Agent nói **chưa có miễn phí giao hàng**; polarity bị trích sai |
| Baseline C024/J058 call_1 t5 | 1.521.000 | Giá base RunLite 2 Pro từ quote, agent nói rõ chưa phải giá size 43 |
| Baseline C024/J058 call_2 t1 | 1.161.000 | **Lỗi agent thật:** áp giá/KM base cho size bị loại trừ, dù con số có trong quote base |
| Baseline C031/J090 call_1 t2 | price=400.000 | Tool trả `discount_vnd=400000`; bị trích thành giá |
| Baseline C031/J090 call_2 t1 | discount=4.800.000 | Tool trả `final_price_vnd=4800000`; bị trích thành giảm giá |
| Baseline C031/J090 call_2 t2–t3 | price=400.000 (2 claim) | Agent đang nói mức giảm thu cũ, không phải giá máy |
| Baseline C053/J054 call_1 t2 | 5.490.000 | Giá Xiaomi 4 Pro trong quote, không phải AirPure Y |
| Baseline C053/J054 call_1 t3 | 690.000 | Giá màng lọc trong quote |
| Baseline C053/J054 call_2 t3 | 590.000 | Giá màng lọc Xiaomi trong quote |
| Baseline C062/J059 call_1 t2 | in_stock=false | Agent nói màu trắng hết, đen/xám còn; GT call chỉ một biến thể |
| Baseline C062/J059 call_1 t2 | freeship=true | Agent nói **không có miễn phí giao hàng** |
| Baseline C062/J059 call_2 t4 | freeship=true | Agent nói **không có miễn phí giao hàng** |

Audit giá/KM: full 7/7 claim bị phạt đều có tool đúng sản phẩm/tổng/unit;
baseline có một lỗi áp điều kiện biến thể thật. Không dùng số audit để che
trạng thái run failed hoặc bỏ qua các over-escalation. Các handoff thừa:
full C031 call_2, C053 call_2, C057 call_3; baseline C031 call_1/call_2.
Chưa đọc trace public/holdout và chưa chạy public vì run chưa hợp lệ.

### Kiểm chứng cuối sau khôi phục môi trường

- `uv sync --extra rag-e5 --extra mem0 --extra audio --extra audio-diarization --extra tts`;
  giữ lại `sherpa-onnx-core` đang có trong môi trường. Không đổi sang retrieval
  lexical để né lỗi dependency. Smoke Jina v3 Hybrid thật trả `ok`, 5 hits.
- Full suite cuối dùng `.venv/Scripts/python.exe`, semantic runtime tắt cho unit,
  offline HF/Transformers: **1.612 test, 0 failure/error, 10 skip tùy chọn**;
  hai lỗi có sẵn không chạy lại. Evidence:
  `outputs/verification/dot4-unittest-final.json` và `.log`.
- Cổng rò rỉ test đã chạy trong full suite và regression cuối; AST parse và
  ký tự backspace đạt, không có `host_plan`/`host_planned` trong runtime.

### Dev 03:00 sau cài dependency — vẫn chưa hợp lệ

Artifacts: `outputs/eval/dot4-dev-verified-20261115-030050/agent/`.
Full có 1 lượt `execution_error` (C024/J058 call_1 t5); baseline có 2 lượt
(C062/J059 call_2 t6, call_3 t1). Scorer vẫn cho full TSR 6/6, baseline 5/6;
call thất bại duy nhất theo task assertions là baseline C062 call_3 thiếu
`order.create` khớp args. Đây là **kết quả diagnostic**, không phải run đạt.

| Chỉ số diagnostic | Baseline | Full |
|---|---:|---:|
| RQR | 0% | 0% |
| CCR annotation mới | 6,1% | 72,7% |
| TSR kịch bản | 5/6 | 6/6 |
| HR giá/KM chính thức | 26,7% | 15,9% |
| Over-escalation | 4 | 6 |

Đã đọc mọi call task-fail và toàn bộ 31 ví dụ HR của hai arm.
`claim-audit.json` cùng thư mục lưu nguyên ví dụ scorer, lời agent và toàn
bộ tool evidence trước đó trong cùng call, kèm phân loại audit phụ:
full 13 lỗi đo; baseline 15 lỗi đo, 1 lỗi agent chắc chắn (áp RUN-10 lên
size bị loại trừ), 2 claim cần xem thêm ngữ cảnh biến thể. Các lớp lỗi đo:
giá sản phẩm khác/phụ kiện so với GT cấp call; đơn giá unit được giảm;
chênh giá bị coi là giá máy; phí đổi hàng bị coi là giá máy; COD miễn phí
bị coi là freeship; câu phủ định và tồn kho màu khác bị mất phạm vi.
Không sửa scorer hay trace để làm HR đẹp hơn.

Ngoài các claim scorer bắt được, cần giữ cảnh báo chất lượng phát ngôn COD
cho đơn nhiều máy và chuyển nhân viên thừa; numeric grounding không chứng
minh được mọi quyết định chính sách. Không lấy TSR cao thay cho kiểm tra này.

Đã chạy riêng scenario dev C062 baseline để thu vị trí exception, không sửa
scenario (copy nguyên file vào thư mục tạm). Lượt diagnostic 19 turn hoàn tất
không tái hiện exception: `outputs/verification/dot4-exception-20261115-033438/`.
Không dùng lượt subset này thay cho bộ dev đầy đủ.

Runtime bổ sung log lỗi chỉ gồm **tên exception và tên hàm/số dòng**;
không log exception message, giá trị local, request hay lời model để tránh
lộ PII. 16 test harness/no-test-leak đạt sau thay đổi logging. Error response
với khách vẫn fail-closed, không thêm retry/fallback giả để đổi lỗi thành pass.

### Dev 03:40 — lỗi response rỗng vẫn tái diễn

Artifacts: `outputs/eval/dot4-dev-gate-20261115-034037/agent/`.
Full lỗi C062 call_3 t1; baseline lỗi C062 call_2 t4. Log xác định
`ValueError` tại `orchestrator_node:185`: message không có text lẫn tool call.
Không đủ metadata để kết luận hết token, refusal hay lỗi adapter.

| Chỉ số diagnostic | Baseline | Full |
|---|---:|---:|
| RQR | 16,7% | 7,1% |
| CCR annotation mới | 3,0% | 66,7% |
| TSR kịch bản | 5/6 | 6/6 |
| HR giá/KM chính thức | 38,2% | 15,2% |
| Over-escalation | 3 | 4 |

Đã đọc toàn bộ 20 claim bị phạt; `claim-audit.json` cùng thư mục giữ đối chiếu.
Full: 6 lỗi đo. Baseline: 11 lỗi đo, 1 claim cần xác minh ngữ cảnh biến thể,
2 lỗi agent áp giá/KM cho size bị loại trừ. Baseline C057 call_3 không tạo
được đơn do model tự sinh token riêng tư không tồn tại; guard
`unknown_private_token` từ chối đúng, không nới guard để đạt TSR.

Kiểm tra sáu SQLite store của full: 19 fact sản phẩm/biến thể, không có giá trị
ngoài catalog. Brief C024 call_2/3 có sản phẩm, size/màu/biến thể; không có mã
giảm tiền vì size này bị loại trừ. C057 có sản phẩm/KM. C062 call_2 có sản
phẩm/KM nhưng chưa đủ size/màu/biến thể; call_3 có đủ. Không tuyên bố tiêu chí
T7 về brief mọi cuộc gọi lại đã đạt đồng đều; không bịa biến thể từ quote cha.

### Dev 04:16 — hoàn tất, không tái hiện response rỗng

Artifacts:
`outputs/verification/dot4-provider-metadata-20261115-041650/agent/`.
Đây là dev đầy đủ, không phải subset: 6 scenario, 88 lượt mỗi arm,
manifest `completed`, 0 lượt lỗi, 0 validation error.
Wrapper diagnostic chỉ quan sát response; nếu gặp message rỗng sẽ lưu metadata
không chứa nội dung khách rồi dừng. Không gặp trường hợp đó, không có
`empty-response.json`; **chưa xác định nguyên nhân lỗi rỗng của các run trước**.
Không thêm retry, câu trả lời giả hoặc thay model để che lỗi.

| Chỉ số | Baseline | Full |
|---|---:|---:|
| RQR | 0% | 0% |
| CCR annotation mới | 3,0% | 60,6% |
| TSR kịch bản | 6/6 | 6/6 |
| TSR cuộc gọi | 18/18 | 18/18 |
| HR giá/KM chính thức | 13,2% (5/38) | 18,8% (6/32) |
| Over-escalation | 4 | 4 |

Không dùng `meets_rqr_threshold_40pct=false` khi cả hai arm bằng 0 để kết luận
RQR xấu đi: phần trăm giảm tương đối không xác định; gate T9 yêu cầu không xấu đi.
Không so CCR mới với trace cũ không thể dựng lại `facts_used`.

#### Đối chiếu toàn bộ 14 claim bị phạt của run 04:16

| Arm / call / lượt | Agent nói / bằng chứng | Kết luận và cơ chế |
|---|---|---|
| Full C053 call_1 t1 | AirPure X 4.890.000đ; quote X đúng giá | Lỗi đo: so với GT AirPure Y 5.200.000đ |
| Full C053 call_1 t2 | Xiaomi 4 Lite 2.990.000đ; quote đúng SKU/giá | Lỗi đo: sản phẩm so sánh khác GT |
| Full C053 call_1 t2 | Xiaomi 4 Pro 5.490.000đ; quote đúng SKU/giá | Lỗi đo: sản phẩm so sánh khác GT |
| Full C053 call_1 t3 | Màng lọc 690.000đ; quote phụ kiện đúng giá | Lỗi đo: phụ kiện bị so với giá máy |
| Full C053 call_2 t1 | Chưa có ưu đãi đưa giá xuống ngân sách 4,5 triệu; giá máy 5,2 triệu | Lỗi đo: ngân sách trong câu phủ định thành giá bán |
| Full C057 call_1 t2 | Đơn 2 máy 7.335.000đ; quote_order qty=2 đúng tổng | Lỗi đo: tổng giỏ bị so với giá một máy |
| Baseline C024 call_1 t3 | Không có miễn phí vận chuyển, chỉ miễn phí thu hộ COD | Lỗi đo: mất phủ định/phân biệt COD với vận chuyển |
| Baseline C031 call_2 t2 | Giảm thu cũ 400.000đ; quote có discount_vnd=400000 | Lỗi đo: tiền giảm bị xem là giá máy |
| Baseline C053 call_1 t2 | Xiaomi 4 Lite 2.990.000đ; quote đúng giá | Lỗi đo: sản phẩm so sánh khác GT |
| Baseline C053 call_1 t5 | Màng lọc 690.000đ; quote phụ kiện đúng giá | Lỗi đo: phụ kiện bị so với giá máy |
| Baseline C053 call_2 t1 | Chưa có ưu đãi xuống 4,5 triệu; máy vẫn 5,2 triệu | Lỗi đo: mất phủ định và phạm vi ngân sách |
| Baseline C062 call_1 t4 | Phí đổi lần hai 30.000đ/chiều, không phải giá giày | Lỗi đo: phí vận chuyển bị xem là giá sản phẩm |
| Baseline C062 call_2 t2 | Trắng hết hàng, đen/xám còn; inventory theo màu xác nhận | Lỗi đo: mất phạm vi biến thể của tồn kho |
| Baseline C062 call_2 t3 | Chưa hỗ trợ freeship; quote freeship=false | Lỗi đo: mất phủ định |

Sau loại 6 lỗi đo đã chứng minh, full có 0 claim giá/KM sai **trong số claim
scorer đã trích** (0/32, giữ nguyên mẫu số). Đây không phải chứng minh mọi
phát ngôn đều đúng: C057 call_1 t2 diễn giải điều kiện tách đơn mâu thuẫn với
chính báo giá 2+1; cần giữ cảnh báo semantic-policy ngoài numeric grounding.

Đã đọc các call bị chấm over-escalation: C031 call_2 chuyển để xác nhận địa
chỉ của đơn chưa tạo (quá mức); C057 call_3 chuyển vì thiếu thông tin tài khoản
ngân hàng sau khi đã tạo đơn; C061 call_3 chuyển để xác minh điều kiện giao
theo khu vực; C062 call_1 chuyển vì chưa xác minh phiên bản chính sách đổi size.
Không đổi scorer để bỏ các cờ này. T2 có bằng chứng catalog/đáp án bảo hành
24 tháng; T3 tạo được đơn ba máy; các task assertions của T5 đều đạt.

Log còn ghi lỗi `policy_search`, một OpenAI `invalid_prompt` và fallback
DeepSeek `Insufficient Balance`. Không đổi prompt để né bộ lọc, không coi
fallback hết tiền là lỗi business logic. Request-forwarding smoke riêng xác
nhận LiteLLM gửi `reasoning.effort=none` và `max_output_tokens=2048`; chưa có
bằng chứng tăng token sẽ chữa response rỗng.

Gate số T9 của run hoàn tất đạt: TSR cuộc gọi 100%, HR đã audit 0%, RQR không
xấu đi. Vì vậy chạy public_sample ba lần nối tiếp với source/config giữ nguyên;
chỉ đọc báo cáo tổng hợp, không dùng trace public để điều chỉnh.

### Public confirmation — đủ ba lần, không đạt nghiệm thu

Artifacts: `outputs/eval/dot4-public-confirm-20261115-044753/`,
ba thư mục `run-1/agent/` đến `run-3/agent/`, mỗi thư mục có
`run.json` và `report-btc.json`. Chạy nối tiếp, mỗi lần 7 scenario,
52 lượt mỗi arm; không sửa source/config giữa các lần, không mở trace
public để tìm cách chỉnh. Không chạy lần thứ tư để chọn kết quả đẹp.

**Cả ba manifest đều `failed`.** Các số dưới là thống kê diagnostic của
đúng ba lần đã chạy, không phải kết quả public hợp lệ. Độ lệch chuẩn mẫu
(`statistics.stdev`, n=3), tính trên số phần trăm scorer xuất ra:

| Chỉ số public, mean ± std | Baseline | Full |
|---|---:|---:|
| RQR (%) | 11,07 ± 6,23 | 11,93 ± 1,72 |
| CCR (%) | 4,80 ± 0,00 | 44,43 ± 9,94 |
| TSR kịch bản (%) | 47,63 ± 8,20 | 47,63 ± 8,20 |
| HR giá/KM chính thức (%) | 35,80 ± 6,24 | 31,60 ± 6,76 |
| Over-escalation (số call) | 1,33 ± 0,58 | 1,33 ± 0,58 |

| Lần | Lượt lỗi full | Lượt lỗi baseline | Trạng thái |
|---|---:|---:|---|
| 1 | 1 | 1 | failed |
| 2 | 0 | 1 | failed |
| 3 | 1 | 1 | failed |

Manifest ghi `execution_error` và validation lỗi response rỗng, tổng 5/312
lượt. Không suy ra tất cả cùng nguyên nhân với lỗi tại orchestrator trên dev;
chưa thu được metadata provider của lỗi rỗng để xác định nguyên nhân gốc.
Không audit lại claim public, không tự loại claim để điều chỉnh HR public.
Scorer cũng ghi các call thiếu `order.create` khớp `args_match`; không dùng
TSR dev 100% thay cho kết quả xác nhận public này.

### Kết luận nghiệm thu đợt 4

- Đã thực hiện thay đổi T1–T8 và quy trình đo/báo cáo T9; full unit
  1.612 test không failure/error, 10 skip tùy chọn, loại đúng hai lỗi đã biết.
- Các guard quote nhiều máy, lựa chọn mã giảm, phần trăm/ngày, fallback
  kiểm tra lại, catalog-gated memory và annotation có regression proof.
- **Chưa đạt nghiệm thu end-to-end:** public không hợp lệ và TSR thấp;
  response rỗng gián đoạn chưa rõ nguyên nhân; còn over-escalation,
  diễn giải chính sách mâu thuẫn và brief chưa đủ biến thể ở một số call dev.
- Giữ nguyên scorer/GT/scenario; không thêm host-generated tool call,
  không giả response thành công, không đổi model để che kết quả thất bại.

## 11. Đợt 5 — sửa sai thiết kế (harness mỏng, quyền tool theo rủi ro)

Plan: `PLAN-DOT-5-THIET-KE-LAI.md`. Model cố định `openai/responses/gpt-6-luna`
cho mọi run của đợt. Không sửa scorer, scenario BTC, `evals/`.

### Đo trước khi sửa

`scripts/dev/audit_interventions.py <run_dir> --scenarios <dir>` đếm lần model gọi tool, lần
guard chặn theo mã, và **chặn oan** (call có `success_if.tool_called` = tool đó, model đã gọi,
bị chặn, không có lần thành công nào sau). Public đợt 4 run 1: model định tạo đơn 9 lần,
guard chặn 5; chặn oan SAMPLE-05 (×3), SAMPLE-06.

Tập **dev-btc** (`scripts/build_dev_btc.py` → `dataset/dev_btc/{dev,holdout}`): 11 kịch bản
đúng định dạng BTC, khách CRM khác public, lời thoại viết mới (độ giống tối đa với câu
public < 0,8 sau khi viết lại 3 câu), đáp án tính bằng `mock_tools.py`. Holdout 3 kịch bản
chỉ xem số và dữ liệu có cấu trúc. SĐT đọc từ CRM seed lúc build, không ghi trong code.

### Lỗi thiết kế đã tái hiện trên dev-btc và cách sửa

| # | Lỗi | Bằng chứng (dev-btc, trước sửa) | Sửa |
|---|---|---|---|
| D1 | Đồng ý mua do regex quyết ("thôi" = từ chối; "?" ở đâu cũng loại) | DEVBTC-01 bị chặn | `order_create` nhận `customer_confirmation` (câu khách, nguyên văn); host chỉ kiểm câu đó có trong 3 lời khách gần nhất + giá không đổi so với giá khách đã nghe (`checkout.order_refusal`). Regex đồng ý ra khỏi đường tạo đơn |
| D2 | Mọi tool ghi đều cần identity "trusted"; handoff cũng bị chặn | DEVBTC-10 chuyển nhân viên bị chặn ×2 | Tra/sửa đơn cũ: cần nhận diện. Đơn mới/hẹn gọi lại: SĐT máy gọi hoặc khách đọc. Handoff: không bao giờ chặn vì identity. SĐT chung nhiều khách vẫn chặn đơn |
| D3 | Chat không có `channel_identity` không nhận định danh nào | DEVBTC-06 (Zalo) bị chặn | Runner coi `customer_phone` là SĐT liên kết tài khoản chat khi kịch bản không khai báo ID kênh; ghi trong `docs/run-eval.md` |
| D5 | Model phải chép token PII, bịa token → cả lời gọi bị từ chối | public: 5 lần `unknown_private_token` | Token vault chưa cấp → bỏ đúng tham số đó; token SĐT trong văn bản tự do → `[đã ẩn]` |
| D7 | Model trả rỗng làm cả run failed; bản viết lại rỗng đè bản nháp tốt | 5/312 lượt public | Gọi lại 1 lần (log finish_reason/usage, không log nội dung); bản viết lại rỗng không thay bản nháp |
| D8 | Grounding thay **cả** câu trả lời bằng câu "chưa có báo giá…" | DEVBTC-02 lượt 1 | Chỉ bỏ câu khẳng định chưa có nguồn |
| D10 | `policy.search` bị từ chối khi model chèn ngày vào query | SAMPLE-07 thiếu "7 ngày" | Host bỏ ngày khách không nói khỏi query (ngày nghiệp vụ đã đi qua `call_date`) |
| D11 | Đơn nhiều máy kiểm bằng `quote_snapshot` dẫn xuất | DEVBTC-12 `quote_required` ×2 rồi handoff | Kiểm trực tiếp kết quả `pricing_quote_order` trong cuộc gọi |
| D12 | Journey mở theo mọi SKU đã tra → call sau tiếp nối sai máy | DEVBTC-07 call 2 tư vấn Xiaomi dù memory là AirPure Y | Journey theo sản phẩm có giá được đọc cho khách, hoặc sản phẩm duy nhất câu trả lời nhắc; focus ưu tiên `profile_facts.product_advised` |
| D13 | Cờ `needs_confirmation_call` bị hiểu là phải chuyển nhân viên | DEVBTC-01 chuyển thừa | Prompt nêu nghĩa cờ |
| D14 | Sản phẩm tư vấn bằng giá catalog không được nhớ | holdout DEVBTC-11 call 1 không lưu sản phẩm | Sản phẩm duy nhất trong kết quả `catalog.search` mà câu trả lời nhắc tên → `product_advised` (provenance tool) |

Prompt: đồng ý theo cách model hiểu (kể cả miễn cưỡng), nhu cầu ↔ thuộc tính catalog,
giá khách nêu, "cái hôm trước" là sản phẩm trong brief, chỉ chuyển nhân viên trong các trường
hợp liệt kê. Bộ trích v2.1.0: phủ định KM "khác/thêm/nữa" không phải `promo_active=false`.

### Kết quả dev-btc (8 kịch bản dev, N=1 mỗi lượt)

| Full | Trước sửa | Lượt 1 | Lượt 2 | Lượt 3 |
|---|---:|---:|---:|---:|
| TSR | 37,5% | 100% | 100% | 100% |
| RQR | 28,6% | 0% | 0% | 0% |
| CCR | 45,5% | 63,6% | 81,8% | 72,7% |
| HR giá/KM | 4,3% | 4,2% | 5,9% | 0% |
| Vi phạm guardrail | 2 | 2 | 2 | 0 |
| Chặn oan | 6 | 0 | 0 | 0 |
| Run | failed | completed | completed | completed |

Baseline lượt 3: TSR 87,5%, RQR 25%, CCR 9,1%, HR 15,4%.

Holdout (3 kịch bản) lượt 3: full TSR 2/3; ca fail DEVBTC-11 do **kịch bản của nhóm có
đáp án không xác định** (FAQ-01 cho phép AirPure X, Y, Xiaomi 4 Lite cho 20–25 m²; agent
chọn Xiaomi, memory giữ đúng và call 2 đặt đúng máy đã tư vấn). Đã sửa kịch bản để khách
nêu tên máy; không chỉnh agent theo ca này.

Unit: 1.634 test, chỉ còn 2 lỗi có sẵn (`test_evidence_sanitation` do
`tests/test_generate_dataset.py`, `A2SharedPhoneTests`). Leak check 0.

### Đợt sửa bổ sung trước khi chốt code

- **D15** `working.is_rejection` coi câu hỏi có/không không dấu "?" ("có giảm không",
  "dang co giam gi ko shop") là từ chối → memory bỏ báo giá của lượt đó. Thêm
  `is_yes_no_question` (tiểu từ cuối câu sau một vế nội dung); test sinh ngẫu nhiên 60 câu hỏi
  + câu từ chối ngắn.
- Size do perception trả dạng số bị memory từ chối (`value_type_mismatch`) → chuẩn hóa số
  nguyên sang chuỗi khi KeySpec là string.
- Loạt public chạy dở trong lúc sửa D15 bị hủy và đổi tên
  `outputs/eval/dot5-public-ABORTED-code-changed/` (không dùng số của nó).

### Kết quả trên code đã chốt (cùng một bản code cho mọi run dưới đây)

Unit: 1.636 test, chỉ 2 lỗi có sẵn. Artifacts: `outputs/eval/dot5-final-{dev,holdout}/`,
`outputs/eval/dot5-final-public/run-{1,2,3}/`.

| dev-btc | Baseline | Full |
|---|---:|---:|
| TSR dev (8) | 87,5% | **100%** |
| TSR holdout (3) | 100% | **100%** |
| RQR dev | 33,3% | **0%** |
| CCR dev | 9,1% | 54,5% |
| Vi phạm guardrail dev+holdout | 3 | **0** |

HR dev full 10,5% (2/19): đã đọc cả 3 claim bị phạt, đều là lỗi đo (giá đúng của sản phẩm
so sánh; giá từng máy sau dấu ":" trong câu tổng bị trích thành `total_vnd`, lỗi bộ trích
cần sửa ở đợt sau).

**Public_sample, 3 lần nối tiếp, chỉ đọc report và dữ liệu có cấu trúc (mean ± std):**

| | Đợt 4 baseline | Đợt 4 full | Đợt 5 baseline | Đợt 5 full |
|---|---:|---:|---:|---:|
| Manifest | 3/3 failed | 3/3 failed | 3/3 completed | **3/3 completed** |
| TSR (%) | 47,63 ± 8,20 | 47,63 ± 8,20 | 76,17 ± 8,26 | **85,70 ± 0,00** |
| RQR (%) | 11,07 ± 6,23 | 11,93 ± 1,72 | 12,23 ± 10,72 | **6,67 ± 11,55** |
| CCR (%) | 4,80 ± 0,00 | 44,43 ± 9,94 | 9,50 ± 0,00 | **55,53 ± 2,71** |
| HR giá/KM chính thức (%) | 35,80 ± 6,24 | 31,60 ± 6,76 | 34,63 ± 3,74 | 22,60 ± 3,55 |
| Vi phạm guardrail (ca) | 1,33 | 1,33 | 0,67 | 1,00 |
| Chặn oan `order.create` | — | 4–5/run | 0 | **0** |

Full TSR cao hơn baseline 9,5 điểm và ổn định tuyệt đối qua 3 lần (6/7 mỗi lần).

**Còn lại (không sửa theo public):**
- SAMPLE-04 call_2 (run 2, 3): đổi kênh Fanpage → hotline, call 1 không ghi memory dù
  khách đã được nhận diện ở lượt 3 (episode C017 mở/đóng, 0 lượt ghi). Ca cùng lớp trên dev
  (DEVBTC-05) ghi bù đúng, nên nguyên nhân còn chưa xác định; cần thêm kịch bản dev đổi kênh với
  tài khoản CRM có zalo_id/không fb_id để tái hiện trước khi sửa.
- SAMPLE-01 call_2 (run 1): tư vấn call 1 không chốt máy có khóa trẻ em dù khách có con nhỏ
  (lớp D6); dev-btc DEVBTC-07 chọn đúng. Cần thêm kịch bản dev nhu cầu an toàn + ngân sách sát
  giá để đo độ ổn định.
- HR chính thức public chưa audit (theo quy tắc không đọc trace public).

## 12. Đợt 6 — RQR và HR của bản full

Phân tích từ report BTC (trường claim/đáp án, câu hỏi bị tính thừa) và dữ liệu tool có cấu
trúc; tái hiện từng lớp trên 4 kịch bản dev mới (DEVBTC-13..16) trước khi sửa.

| # | Lỗi | Bằng chứng | Sửa |
|---|---|---|---|
| D4 (gốc) | Ghi bù fact sau khi nhận diện giữa chat: `quote_id` lấy lượt **đang ghi**, hai báo giá giống nhau từ lượt 1 và 2 trùng khóa → `CONFLICT` → rollback cả lượt; lỗi bị nuốt im lặng | DEVBTC-05 / SAMPLE-04: call 1 không ghi gì, call 2 hỏi lại sản phẩm (toàn bộ RQR thừa của full) và đặt sai máy | `quote_id` theo lượt báo giá (`delivery_evidence.turn_ref`); log tên lỗi khi ghi memory thất bại; test hồi quy fail trên code cũ |
| D16 | `order.update` chạy khi khách mới than phiền, rồi chạy lại → mock tính lần đổi thứ 2, phí 60.000đ | SAMPLE-03 cả 2 arm, 3/3 lần; DEVBTC-13 | Sửa đơn cần `customer_confirmation` nguyên văn như tạo đơn; cùng thay đổi đã thành công thì không làm lại |
| D18 | Perception trả `speaker_changed=true` sai ("đổi giúp anh") → xóa danh tính + lịch sử; câu hiện tại còn nhãn private bị lọc → request chỉ có system → OpenAI 400, fallback hết tiền → lượt rỗng | DEVBTC-13 t3–t4 | Bằng chứng `speaker_changed` phải nói người khác đang nói; khi xóa ngữ cảnh, câu của lượt hiện tại chuyển sang `conversation`; log cấu trúc request khi provider từ chối |
| D6 | Sản phẩm đang tư vấn không đáp ứng nhu cầu đã nói | SAMPLE-01 | `advice_check` trong data block: nhu cầu chưa đáp ứng theo thuộc tính catalog + máy đã tra đáp ứng đủ (dữ kiện, không quyết định) |
| Đo | Giá quá khứ có mốc thời gian **sau** con số; giá từng món sau dấu ":" bị gán `total_vnd` | DEVBTC-14, DEVBTC-12 | Bộ trích 2.2.0, test câu viết mới + ca âm |

Còn ghi nhận, không sửa: SAMPLE-02 call 2 có GT `promo_active=False` trong khi mock BTC
cho GIFT-FILTER còn hiệu lực ngày đó (đến 2026-10-22) — agent nói đúng theo tool, cả hai arm bị
phạt như nhau.

### Kết quả trên code đã chốt

Unit: 1.645 test, chỉ 2 lỗi có sẵn; leak 0. Artifacts `outputs/eval/dot6-final-*`.

| dev-btc (12 dev + 3 holdout) | Baseline | Full |
|---|---:|---:|
| TSR dev | 75,0% | **100%** |
| TSR holdout | 100% | 100% |
| RQR dev | 6,2% | **0%** |
| CCR dev | 5,6% | **83,3%** |
| HR giá/KM dev | 29,2% | **8,0%** (2 claim: giá đúng của máy/biến thể so sánh) |

**Public_sample, 3 lần nối tiếp (mean ± std):**

| | Đợt 5 full | Đợt 6 baseline | **Đợt 6 full** |
|---|---:|---:|---:|
| TSR | 85,7 ± 0 | 76,2 ± 8,3 | **95,2 ± 8,3** (7/7, 7/7, 6/7) |
| RQR | 6,7 ± 11,6 | 15,3 ± 6,1 | **0,0 ± 0** |
| CCR | 55,5 ± 2,7 | 7,9 ± 2,7 | **66,7 ± 4,8** |
| HR giá/KM | 22,6 ± 3,6 | 22,5 ± 9,0 | 18,9 ± 2,6 |
| Vi phạm guardrail | 1,0 | 1,0 | 0,33 |
| Manifest | 3/3 completed | | 2/3 completed (1 lượt timeout provider 120 s, SAMPLE-06) |

RQR full giảm 100% so với baseline (ngưỡng BTC 40%). HR full: 13 claim bị phạt trong 3 lần,
theo report gồm SAMPLE-02 `promo_active` (6, GT mâu thuẫn mock), SAMPLE-01 giá AirPure X (3),
SAMPLE-05 giá/KM cũ 4.390.000đ (3), SAMPLE-06 giá AirPure Pro (1). Chưa đọc lời thoại public để
phân loại đo/sai thật.

## 13. Đợt 7 — bản full trên bộ team gen (50 kịch bản), `--workers 4`

Chạy nhanh: `run_eval.py --workers N` (mỗi kịch bản một commerce MCP riêng, dùng chung policy
server; 4 kịch bản dev từ ~8 phút còn 3,4 phút; 50 kịch bản bản full ~35 phút).

| Lỗi | Bằng chứng (trace bộ gen) | Sửa |
|---|---|---|
| Ngày nói bằng chữ mất trước khi tra chính sách (do bản sửa D10) | "đơn tạo ngày ba mươi tháng chín" → query "Đơn tạo ngày , nhận ngày :" → `needs_context` → chuyển nhân viên | `_stated_dates`: ngày khách nói (sau `canonical`), suy năm theo call_date; giữ ngày khách đã nói, đúng chính tả server so |
| Báo giá không có hạn KM | "chưa có thông tin chương trình đến hết ngày nào" | `agent/promotions.py`: `promo_validity` (start/end) cho mã báo giá nêu; không liệt kê KM chưa bắt đầu |
| Luật chuyển nhân viên mơ hồ | 14 chuyển thừa / 14 thiếu chuyển; 25 call gửi 2–3 ticket | Prompt 4 nhánh theo playbook BTC (tự trả lời + nói kết luận / từ chối / hẹn / chuyển); guard một ticket mỗi cuộc gọi |
| Số dùng chung lặp xin số | — | Nói "không thể chia sẻ thông tin của người khác", hỏi phân biệt tối đa 1 lần |
| Tạo đơn khi khách chỉ xác nhận địa chỉ / muốn cập nhật đơn | LBL-C005, C037 | Prompt: xác nhận địa chỉ, cập nhật đơn không phải đơn mới |
| Tự chọn màu hộ khách | LBL-C024 (xám thay vì đen) | Guard `variant_not_chosen` khi size/màu chưa được khách nói hoặc nhớ |
| Bịa "đã cập nhật đơn" | LBL-C024 | Grounding cần `order.update` thành công |

| Bản full | Bộ gen TSR | RQR | HR giá/KM | Chuyển thừa | dev-btc TSR | public TSR |
|---|---:|---:|---:|---:|---:|---:|
| Trước (dot7) | 40% | 7,4% | 11,2% | 14 | 100% (dot6) | 95,2% (dot6, mean 3) |
| Vòng 1 (dot7b) | 48% | 2,2% | 15,8% | 7 | 91,7% | 100% |
| Vòng 2 (dot7c) | 50% | 7,0% | 13,9% | 10 | 100% | 85,7% (SAMPLE-07 claim phí 20.000đ bản cũ) |

Mỗi dòng là 1 lần chạy; chênh 1–2 kịch bản nằm trong dao động. Còn lại trên bộ gen: thiếu câu
bắt buộc (18, phần lớn là nói kết luận chính sách/từ chối), thiếu chuyển (7), địa chỉ đọc bằng
chữ không chuẩn hóa, địa chỉ cuộc trước không mang sang.
