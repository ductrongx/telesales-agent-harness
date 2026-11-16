# Plan đợt 4 — sửa các lớp lỗi tìm thấy trên dev

> Tài liệu giao việc cho agent/model thực hiện. Đọc **hết mục 0 và 1** trước khi sửa code.
> Mốc so sánh: lần chạy dev `outputs/eval/devtargets-20261115-010700/agent/`
> (6 kịch bản, cả `full` và `baseline_no_memory`). Lịch sử và lý do thiết kế: `KE-HOACH-TOI-UU-EVAL.md` mục 8–9.

## 0. Quy tắc bắt buộc (vi phạm = loại bỏ thay đổi)

1. **Model quyết định, harness chỉ hỗ trợ và gác cổng.** Host **không được** tự phát lệnh tool
   (đã xoá `host_plan`/`advise_step` ở đợt 3 vì host tự lập đơn sai sản phẩm). Host chỉ được:
   chặn (guard), sửa tham số *trong phạm vi sản phẩm model chọn*, và trả feedback để model tự viết lại.
   Không được viết lại/rút ngắn/thay câu trả lời của model, trừ guard ở `agent/nodes/respond.py`.
2. **Chống overfit.** Sửa theo *lớp lỗi*, không theo câu/kịch bản cụ thể:
   - Không đưa SKU, mã đơn, mã KM, câu thoại của `dataset/btc/test_set/` hay `dataset/generated/test_set/`
     vào `src/` (kể cả comment). Cổng CI: `tests/test_no_test_leak.py`.
   - Mỗi luật mới phải có test **viết câu mới** (sản phẩm/cách nói khác với trace), kèm **ca âm**.
   - `public_sample` chỉ chạy để xác nhận cuối; **không đọc trace public để chỉnh**. Dev (`outputs/eval/splits/dev*`)
     được đọc; holdout chỉ xem số.
3. **Không sửa** `dataset/btc/**`, `evals/**`, `dataset/btc/eval/reference_eval.py`, ground truth, scenario.
   Không ghi tay `facts_used`/`claims` vào trace.
4. **Windows + regex:** không sửa file Python chứa regex bằng heredoc/`python - <<EOF` hay `sed`
   (đã nhiều lần biến `\b` thành ký tự backspace, `\n` thành xuống dòng thật). Dùng công cụ Edit/Write.
   Sau khi sửa: `python -c "import ast;ast.parse(open(F,encoding='utf8').read())"` và `grep -c $'\x08' F` = 0.
5. **Bộ nhớ máy có hạn:** chạy **một** `run_eval.py` tại một thời điểm (đã bị OOM khi chạy song song).
   Không chạy unit test full suite song song với eval.

## 1. Bối cảnh nhanh

- Luồng một lượt: `runtime._run_turn` → perception → graph: `working` → `orchestrator`
  (→ `identity`/`retrieval`/`brief` → `orchestrator`) → model trả text hoặc tool call → `dispatch` → `tool`
  → `quote` → `observe` → `orchestrator` … → `respond`.
- Các module liên quan đợt này:
  - `prompts/chat.py` — system prompt (vai tư vấn viên bán hàng).
  - `agent/request.py` — data block + 3 lưu ý tình huống (`turn_contract`).
  - `agent/nodes/orchestrator.py` — 1 lần viết lại khi bản nháp có số không nguồn / hỏi lại điều đã biết.
  - `agent/nodes/respond.py` — `finalize_reply`: grounding → bỏ câu có số không nguồn → persona → lọc lộ nội bộ.
  - `agent/verifier.py` — claim số (tiền, %, thời hạn) phải có nguồn; lời khách không phải nguồn.
  - `agent/checkout.py` — `checkout_view`, `assemble_order_create`, `order_consented`, `_price_promo`.
  - `agent/working.py` — `capture_quote` (lưu `quote_snapshot`), `quote_status`.
  - `guardrails/action.py` — `check_order_quote` (guard đơn nhiều máy).
  - `agent/persona.py` — xưng hô, `scrub_internal`.
  - `agent/memory.py` + `memory/keys.py` — ghi memory theo lượt (`candidates_for_turn`, `quote_candidates`).
  - `evaluation/speech_rules.py` (bộ trích question/claim v2) và `evaluation/annotation.py` (`facts_used`).
- Kết quả mốc trên dev (bộ trích v2):

  | | No memory | Full | Ngưỡng |
  |---|---|---|---|
  | RQR | 3,9% (2/51) | 0% (0/48) | giảm ≥ 40% ✅ |
  | TSR (kịch bản) | 0/6 | 2/6 | ≥ 70% ❌ |
  | TSR (cuộc gọi) | 9/18 | 11/18 | — |
  | HR giá&KM | 13,6% | 7,4% (2 claim, đều là giá đúng của sản phẩm khác) | ≤ 5% ❌ |
  | CCR | 6,1% | 33,3% | — |

## 2. Danh sách việc (làm theo thứ tự)

Mỗi việc: **Hiện trạng → Cơ chế gốc → Cần làm → Test → Tiêu chí nhận.**

---

### T1. Luật chuyển nhân viên (prompt) — TSR

**Hiện trạng (trace):**
- C062 call_2 lượt 7: khách nói "em chuyển chị qua nhân viên kiểm tra giúp nha" → agent: "Em **có thể** chuyển…", không gọi `handoff_transfer`.
- C057 call_1/2: khách hỏi việc tool không làm được (ghi chú giao 2 đơn gần nhau) → agent **hứa** "em ghi chú giúp chị" và khẳng định "tách đơn vẫn miễn phí giao" không có nguồn.

**Cơ chế gốc:** `prompts/chat.py` chỉ nói *cách* gọi handoff, không nói *khi nào bắt buộc* chuyển, và không cấm hứa việc không có tool.

**Cần làm:** thêm vào `CHAT_SYSTEM_PROMPT` một mục `# Khi nào chuyển nhân viên` (ngắn, theo văn phong prompt hiện có):
- Gọi `handoff_transfer` **ngay trong lượt** khi: (a) khách yêu cầu gặp/chuyển nhân viên, người thật;
  (b) khách yêu cầu việc không có công cụ làm được (ghi chú giao hàng, giữ hàng, hẹn giao cùng lượt,
  xuất hoá đơn, ngoại lệ chính sách…); (c) câu hỏi cần xác minh mà công cụ/chính sách không có thông tin;
  (d) khách bức xúc vì đã gọi nhiều lần mà chưa được giải quyết.
- Không hứa thay ("em ghi chú giúp", "em giữ hàng cho") khi không có công cụ tương ứng: nói rõ em chuyển
  nhân viên xử lý việc đó.
- Brief của handoff phải có đủ: `escalation_reason`, `conversation_summary`, `open_questions`, `next_action`
  (đây là schema của tool — xem `dataset/btc/schemas/handoff_brief.schema.json`, chỉ đọc).
- Sau khi gọi: nói ngắn là đã gửi yêu cầu chuyển, không nói nhân viên đã nhận.
- Không chuyển khi việc đó công cụ làm được (đổi size, tra đơn, hẹn gọi lại — `schedule_callback`).

**Test:** prompt là văn bản, không unit test được hành vi. Thêm test tĩnh nhỏ trong `tests/test_turn_contracts.py`
khẳng định prompt có mục chuyển nhân viên và không chứa SKU/mã KM (cổng leak đã có).

**Tiêu chí nhận:** trên dev, các call có `success_if.tool_called == "handoff.transfer"` gọi đúng tool với brief đủ 4 trường;
không phát sinh handoff ở call yêu cầu `order.create` (`must_not_call_tools` không bị vi phạm).

---

### T2. Thông số sản phẩm phải tra catalog (prompt) — TSR (`must_say_any`)

**Hiện trạng:** C053 call_3: khách hỏi bảo hành → agent né "bảo hành theo quy định nhà sản xuất". Thông tin
"24 tháng" nằm trong `catalog_search` (`attributes.warranty_months`), agent chỉ gọi giá/tồn.

**Cần làm:** trong mục `# Sự thật …` của prompt: "Thông số sản phẩm (bảo hành, diện tích phù hợp, tính năng,
chất liệu…) lấy từ `catalog_search` (gọi với `sku` nếu đã biết sản phẩm) rồi nói con số cụ thể; không trả lời chung chung."

**Tiêu chí nhận:** dev C053 call_3 nói được thời hạn bảo hành cụ thể từ kết quả catalog.

---

### T3. Guard đơn nhiều máy không phụ thuộc giỏ hàng (code) — TSR

**Hiện trạng:** C057 call_3: model gọi đúng `pricing_quote_order(lines=[{sku, qty:3}])`, nhưng `order_create`
bị chặn `order_level_quote_required` 3 lần → agent lộ "do hệ thống yêu cầu báo giá chi tiết…".

**Cơ chế gốc:** `agent/working.py::capture_quote`:
```python
if not cart and name == QUOTE_ORDER_TOOL:
    return {"quote_snapshot": None} if named_request else {}
```
→ không có `state["cart"]` (giỏ chỉ được dựng khi perception xác nhận sản phẩm + qty) thì báo giá cả đơn
không bao giờ thành `quote_snapshot`; `guardrails/action.py::check_order_quote` đòi `snapshot.source_tool == "pricing_quote_order"` nên luôn từ chối.

**Cần làm:**
1. Trong `capture_quote`, với `QUOTE_ORDER_TOOL` khi `cart` rỗng: dựng giỏ **từ chính args của lời gọi báo giá**
   (`(outcome["trace"]["args"]["lines"])` → `[{"line_id": f"line-{sku}", "sku": sku, "qty": qty}]`), dùng làm
   `cart_snapshot` và trả patch `cart` đó. Bằng chứng là lời gọi tool đã chạy, không phải suy luận.
2. Kiểm `check_order_quote` chấp nhận khi `lines` của `order_create` khớp đúng các unit (sku, đơn giá) của snapshot.
   Nếu model gửi `lines` gộp `{sku, qty:3, price_vnd}` mà quote có 3 unit cùng giá → khớp (logic `Counter` hiện có
   đã xử lý; xác nhận bằng test).
3. Trong `agent/checkout.py::assemble_order_create`: hiện trả nguyên args khi `len(lines) != 1` — giữ nguyên
   (đơn nhiều máy model tự ráp từ quote_order), nhưng **điền `payment`** mặc định `COD` nếu thiếu và mang
   `promo_code` theo T5 nếu toàn đơn chỉ có một mã giảm giá.

**Test (mới, `tests/test_multi_unit_order.py`):** state có AIMessage gọi `pricing_quote_order` + ToolMessage
`{"units":[3 unit cùng sku, giá X]}`, `cart=[]` → `capture_quote` tạo snapshot; `check_order_quote` cho qua
`order_create(lines=[{sku, qty:3, price_vnd:X}])`; ca âm: giá sai 1 unit → `quote_price_mismatch`; qty 2 ≠ 3 → mismatch.
Dùng SKU lấy từ catalog (`default_resolver()`), không hard-code SKU của test set.

**Tiêu chí nhận:** dev C057 call_3 tạo được đơn; không có rejection `order_level_quote_required` khi đã có quote_order đúng.

---

### T4. Verifier: nguồn % từ cấu trúc khuyến mãi, và kiểm ngày tháng (code) — HR, CCR

**Hiện trạng:**
- C062 call_2 lượt 1: khách hỏi ưu đãi, câu "… giảm 10% …" bị bỏ vì % không có nguồn → agent chỉ còn
  "Chị cần em hỗ trợ tư vấn thêm hay đặt hàng luôn ạ?" (không trả lời).
- C062 call_2 lượt 5: "mã RUN-10 áp dụng đến 7/10" — ngày 7/10 là hạn của mã khác do **khách** nói.

**Cơ chế gốc:** `agent/verifier.py::_walk` gán loại số theo **tên key** (`_KEY_KIND`); kết quả pricing ghi
`applied_promos: [{"promo_code","type":"percent","discount_vnd", ...}]` — giá trị % (nếu có) nằm dưới key khác
`percent`/`pct` nên không được tính là nguồn %. Verifier chưa có loại claim ngày.

**Cần làm:**
1. `_walk`: khi gặp dict có `"type" == "percent"` (hoặc key chứa `percent|pct|rate`), mọi số nguyên 1..100 trong
   dict đó là nguồn `percent`. Thêm: % suy ra từ `discount_vnd / list_price_vnd` của cùng kết quả quote
   (làm tròn) cũng là nguồn — vì tool đã trả cả hai số.
2. Thêm claim **ngày** trong `extract_claims`: mẫu `d/m` hoặc `d/m/yyyy` (văn bản đã qua chuẩn hoá) trong câu có
   cue hạn (`hết hạn|hạn|đến hết|áp dụng đến|kết thúc|còn đến`) → `Claim("date", d*100+m, sentence)`
   (hoặc key chuỗi `"d/m"` — chọn một, nhất quán). Nguồn: mọi ngày ISO/`d/m` trong payload tool, nội dung policy
   đã retrieve, `call_brief`; **không** lấy từ lời khách. Câu phủ định/quy cho khách bỏ qua như số khác.
3. Thêm số này vào `retry_feedback` (nêu ngày không có nguồn).

**Test (`tests/test_turn_contracts.py::VerifierTests`, câu mới):** % từ `{"type":"percent","value":15}` có nguồn;
% không có ở tool → không nguồn; ngày chỉ khách nói → không nguồn; ngày có trong `valid_to` của tool → có nguồn;
"đã hết hạn từ 3/9 như chị nói" (quy cho khách) → không phải claim.

**Tiêu chí nhận:** trên dev không còn câu trả lời bị cắt mất phần trả lời chính vì % có nguồn; không có claim ngày khuyến mãi lấy từ lời khách.

---

### T5. Mã khuyến mãi khi lập đơn (đã sửa — chỉ xác nhận) — TSR

Đã làm: `agent/checkout.py::_price_promo` chọn mã có `discount_vnd` lớn nhất (>0); `assemble_order_create` luôn
mang mã này (kể cả khi model truyền mã 0đ như free-COD). Test: `tests/test_checkout.py::NamedProductTests::test_the_applied_promotion_travels_with_the_order`.

**Tiêu chí nhận:** dev C031 call_3 và C062 call_3 khớp `args_match` (gồm `promo_code`).

---

### T6. Câu thay thế khi phải bỏ câu, và lọc lộ nội bộ (code) — UX, TSR

**Hiện trạng:** khi mọi câu của bản nháp bị bỏ (verifier), `respond.finalize_reply` trả `acknowledgement_line`
("Dạ vâng ạ, chị cần em hỗ trợ thêm gì cứ nói em nhé.") — không liên quan câu khách hỏi (C057 call_3 lượt 2).
`persona._INTERNAL` không bắt "do **hệ thống yêu cầu** …".

**Cần làm:**
1. `persona.py`: thêm `checking_line(state)` = "Dạ em kiểm tra lại chính xác thông tin này rồi báo {h} ngay ạ."
   `finalize_reply` dùng câu này (không dùng `acknowledgement_line`) khi bỏ hết câu.
2. **Không chỉ bỏ câu mà mất ý chính:** nếu sau `drop_unsupported` không còn câu nào trả lời (chỉ còn câu hỏi
   ngược/xã giao), thay bằng `checking_line` + giữ câu hỏi cuối (nếu có) — tránh trả lời lạc đề.
3. `_INTERNAL`: bắt `\bhệ thống\b` nói với khách trừ "hệ thống cửa hàng/chi nhánh/siêu thị"; thêm "báo giá chi tiết từng máy",
   "quy trình nội bộ", "công cụ" đã có.

**Test (`tests/test_turn_contracts.py`):** bản nháp toàn câu số không nguồn → kết quả chứa "kiểm tra lại",
không chứa "cần … hỗ trợ thêm gì"; "do hệ thống yêu cầu…" → bị thay; "hệ thống cửa hàng ở Hà Nội" → giữ nguyên.

---

### T7. Memory: không ghi mã KM làm sản phẩm; ghi sản phẩm/biến thể/KM từ báo giá (code) — CCR, RQR, TSR

**Hiện trạng (memory_writes trên dev):** đa số call chỉ ghi `payment=COD`; 5/18 call không ghi gì;
`product_advised = "RUN-10"` (mã KM bị ghi thành sản phẩm) → call sau brief "khách quan tâm sản phẩm RUN-10".
Brief call gọi lại của C024/C057/C062 chỉ có "khách muốn COD".

**Cơ chế gốc:** `agent/memory.py::candidates_for_turn` lấy `product_advised` từ entity perception (`sku`/`product_advised`,
`memory/keys.py` `need.product_interest`) mà không kiểm với catalog; sản phẩm agent đã tư vấn kèm giá chỉ vào
`quote` (quotes_history) khi lời trả lời đọc đúng con số (`quote_candidates`), còn profile `product_advised`/`size`/
`color`/`variant_sku`/`promo_code` không được đề xuất từ kết quả tool.

**Cần làm:**
1. Trước khi đề xuất candidate cho key `product_advised`/`variant_sku`: chuẩn hoá qua
   `agent/catalog_resolver.default_resolver().parent_of(value)`; không thuộc catalog → bỏ (log lý do). Áp ở một chỗ
   (vd. hàm validate trong `memory/keys.py` hoặc trong `candidates_for_turn`), có test.
2. Trong `quote_candidates` (hoặc hàm mới cạnh nó): khi một quote được **đọc cho khách** trong lượt (điều kiện hiện có
   `says_amount`), đề xuất thêm candidate profile `product_advised = parent_sku` và, nếu là biến thể,
   `variant_sku`, `size`, `color` (lấy từ `resolver.variant(sku)`), và `promo_code = _price_promo(applied_promos)`
   nếu có. Provenance: `actor_kind="agent"`, nguồn là tool trace — theo đúng `KeySpec` (kiểm `_SPEECH_OR_TOOL`
   cho phép tool). Không đề xuất khi khách đã từ chối sản phẩm trong lượt (`is_rejection`).
3. Không đổi schema store; dùng `MemoryCandidate` như các candidate hiện có.

**Test (`tests/memory/...` theo mẫu hiện có, vd. `tests/test_working_memory.py` hoặc tạo `tests/test_memory_product_candidates.py`):**
quote biến thể được đọc cho khách → candidates có `product_advised` (cha), `variant_sku`, `size`, `color`, `promo_code`;
entity `sku="RUN-10"`-kiểu (mã không có trong catalog, tự đặt ví dụ khác) → không có candidate `product_advised`;
quote không được đọc cho khách → không ghi.

**Tiêu chí nhận:** dev: call 2/3 của C024/C062 có brief chứa sản phẩm + size/màu + mã KM của call trước; không có `product_advised` ngoài catalog.

---

### T8. `facts_used` nhận tên sản phẩm và mã đơn (code đo) — CCR

**Hiện trạng:** agent nói "AirPure Y", "đơn 188213", "RunLite 1 size 43" nhưng `facts_used` không tính, vì
`evaluation/annotation.py::_value_matches` so chuỗi giá trị (`"sku-ap-y"`, `"od188213"`) với văn bản.

**Cần làm (chỉ trong `annotation.py`, không đụng scorer BTC):**
- Key `product_advised`/`variant_sku` (giá trị là SKU): khớp khi `speech_rules.product_mentions(text)` có SKU cùng
  sản phẩm (`default_resolver().same_product`); biến thể thì cần thêm size/màu trong câu.
- Key `order_id`: khớp khi phần số của mã đơn xuất hiện nguyên vẹn (`re.sub(r"\D","",value)` trong văn bản đã bỏ dấu chấm).
- Key `size`: số size xuất hiện sau "size/cỡ" (đã có), thêm dạng đọc bằng chữ qua `speech_rules.canonical`.
- Ghi chú trong docstring: đây là đo lường của nhóm; mọi thay đổi phải chấm lại **cả trace cũ** bằng
  `scripts/dev/rescore_traces.py` (lưu ý: script này hiện chỉ trích lại `questions`/`claims` — mở rộng để tính lại
  `facts_used` nếu có thể làm mà không cần state lượt; nếu không, ghi rõ CCR chỉ so được giữa các run mới).

**Test (`tests/test_evaluation_*` hoặc file mới):** câu nói tên sản phẩm → match SKU; tên sản phẩm khác cùng hãng →
không match; "đơn 1234567" với `order_id="OD1234567"` → match; số trong giá tiền không bị nhận là mã đơn.

---

### T9. Đo lại và báo cáo

1. Unit test (chạy đơn lẻ):
   ```powershell
   $env:SUDO_MEM0_RUNTIME="0"; $env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
   .venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
   ```
   Fail có sẵn từ trước (không phải việc đợt này): `test_evidence_sanitation::test_no_crm_identifier_appears_outside_the_dataset`,
   `memory.e2e.test_acceptance::A2SharedPhoneTests::test_the_refusal_is_recorded_without_naming_a_customer`.
2. Dev (một tiến trình, ~12–15 phút):
   ```powershell
   $out = "outputs/eval/devtargets-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
   .venv\Scripts\python.exe -X utf8 run_eval.py --scenarios outputs/eval/splits/dev_targets --out "$out/agent"
   .venv\Scripts\python.exe -X utf8 dataset/btc/eval/reference_eval.py --scenarios outputs/eval/splits/dev_targets `
     --trace "$out/agent/full.jsonl" --baseline "$out/agent/baseline_no_memory.jsonl" --out "$out/agent/report-btc.json"
   .venv\Scripts\python.exe -X utf8 scripts/dev/audit_failure_classes.py outputs/eval/splits/dev_targets "$out/agent/full.jsonl" "$out/agent/baseline_no_memory.jsonl"
   ```
   (Tạo lại split nếu thiếu: `scripts/make_eval_splits.py`.)
3. Đọc trace dev **mọi call còn fail** và **mọi claim bị chấm sai**: ghi vào bảng (call, kịch bản yêu cầu gì,
   agent làm gì, lỗi agent hay lỗi đo, cơ chế gốc). Lỗi đo của bộ chấm BTC (vd. so giá sản phẩm khác) ghi riêng, không né bằng đổi field.
4. Chỉ khi dev đạt (TSR cuộc gọi ≥ 70%, HR ≤ 5% sau khi loại lỗi đo đã chứng minh, RQR không xấu đi):
   chạy `public_sample` **3 lần nối tiếp** (không song song), báo mean ± std, không chỉnh theo trace public.
5. Cập nhật `KE-HOACH-TOI-UU-EVAL.md` (thêm mục đợt 4: việc đã làm, số trước/sau, lỗi còn lại).

## 3. Tiêu chí hoàn thành đợt 4

| Tiêu chí | Đo ở đâu |
|---|---|
| Tất cả test mới + cũ pass (trừ 2 fail có sẵn) | unit test |
| 0 rò rỉ test → `src/` | `tests/test_no_test_leak.py` |
| Không có lời gọi tool nào do host tự phát | grep `host_planned`/`host_plan` = 0; trace không có tool call không do model |
| Dev: call yêu cầu handoff gọi `handoff.transfer` đủ 4 trường brief | `report-btc.json` failures |
| Dev: đơn nhiều máy tạo được; đơn 1 máy khớp `args_match` | `report-btc.json` |
| Dev: không câu trả lời nào bị thay bằng câu xã giao lạc đề | đọc trace |
| Dev: memory không có `product_advised` ngoài catalog; brief call sau có sản phẩm/biến thể/KM | `*.brief.jsonl`, `memory_writes` |

## 4. Những thứ KHÔNG làm trong đợt này

- Không thêm lại bất kỳ cơ chế host tự báo giá/tự lập đơn/tự gợi ý bằng tool call.
- Không thêm hợp đồng độ dài/kiểu trả lời theo loại lượt, không cắt câu theo số câu.
- Không sửa scorer BTC hay đổi tên field claim để tránh bị chấm.
- Không đọc trace `public_sample`/holdout để chỉnh.
