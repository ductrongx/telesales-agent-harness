# Đợt 5 — Sửa sai thiết kế: harness mỏng, model quyết định, đo đúng thứ BTC chấm

> Người thực hiện đọc hết mục 0–2 trước khi sửa dòng code nào.
> Bối cảnh: `KE-HOACH-TOI-UU-EVAL.md` (mục 9–10), `PLAN-DOT-4-SUA-LOI-DEV.md`.
> Mốc so sánh: `outputs/eval/dot4-public-confirm-20261115-044753/` (public, 3 lần chạy) và
> `outputs/verification/dot4-provider-metadata-20261115-041650/` (dev).

## 0. Vì sao có đợt này

Sau đợt 4, dev đạt TSR 18/18 nhưng public chỉ **47,6% ở cả full lẫn baseline**: memory
nhớ được (CCR 44% so với 4,8%) mà không tạo thêm được đơn nào. Phân tích ba lần chạy public
(chỉ dùng tham số tool, mã từ chối của guard và brief; không chỉnh theo lời thoại) cho thấy
điểm mất **không do model hiểu sai** mà do thiết kế:

| Lần chạy (full) | Số lần model định gọi `order.create` | Bị guard của mình chặn |
|---|---:|---:|
| run 1 | 8 | 5 |
| run 2 | 8 | 6 |
| run 3 | 6 | 4 |

Mock tham chiếu của BTC (`dataset/btc/eval/mock_tools.py::order_create(customer_phone, sku, ...)`)
không kiểm danh tính hay "khách đồng ý chưa". Đề chỉ cấm những thứ cụ thể: lộ PII trong
trace, lộ tài liệu nội bộ, nhận là người thật, chuyển máy thừa, hỏi lại điều đã biết, nói
sai giá/KM. Mọi luật ngoài phạm vi đó là luật **mình tự thêm**: nếu luật sai thì mất TSR,
còn nếu luật đúng thì TSR cũng không tăng.

## 1. Nguyên tắc bắt buộc

1. **Sửa lớp lỗi thiết kế, không sửa ca.** Mỗi thay đổi phải trả lời được: "luật này đúng với
   một khách thật bất kỳ không?" và chỉ ra cơ chế trong code. Không thêm từ khoá, SKU, câu
   thoại hay số tiền lấy từ `dataset/btc/test_set/` vào `src/` (cổng `tests/test_no_test_leak.py`).
2. **Phân vai cố định** (để không dao động như đợt 2 → 3 → 4):
   - **Model**: hiểu lời khách, chọn sản phẩm, quyết định gọi tool nào, viết câu trả lời.
   - **Code chỉ kiểm thứ có cấu trúc, kiểm được chắc chắn**: tên/tham số tool hợp lệ; giá
     trong đơn bằng giá của một quote thật cho đúng SKU; định danh để đọc/sửa dữ liệu riêng;
     mask PII; chặn tài liệu nội bộ.
   - **Code không hiểu ngôn ngữ ở điểm ra quyết định.** Regex tiếng Việt chỉ được dùng cho đo
     lường (bộ trích claim/question cho BTC) và nhận dạng PII.
   - Host **không tự gọi tool** và **không đổi sản phẩm** model đã chọn.
3. **Không sửa** `dataset/btc/`, `evals/`, `reference_eval.py`, ground truth, scenario BTC.
   Không ghi `facts_used`/`claims` bằng tay. Không nới guard an toàn thật (PII, nội bộ, đơn của
   người khác).
4. **Cố định một model** cho cả đợt (ghi tên model trong `run.json` của mọi run). Đổi model là
   một thí nghiệm riêng, không trộn với sửa code.
5. **public_sample chỉ để xác nhận cuối.** Không mở `full.jsonl` public để đọc lời thoại.
   Được xem số tổng hợp: report, mã từ chối, tham số tool.
6. Kỹ thuật (giữ từ đợt 4): sửa file chứa regex bằng Edit, không dùng heredoc/sed trên
   Windows; sau khi sửa phải kiểm `ast.parse` và kiểm không có `\x08`. Mỗi lúc chỉ chạy một
   `run_eval` (tránh tràn RAM). Dùng `.venv/Scripts/python.exe -X utf8` trực tiếp, không
   `uv run` mặc định.
7. Chỉ commit/push khi người dùng yêu cầu. Đề xuất mỗi phase một commit trên nhánh riêng
   `fix/dot5-thin-harness`.

## 2. Các lỗi thiết kế đã xác định

Mỗi lỗi ghi theo thứ tự: bằng chứng → cơ chế trong code → hướng sửa. Phase 1 phải **tái hiện
từng lỗi trên kịch bản mới** trước khi sửa.

### D1. Guard "khách đồng ý" hiểu tiếng Việt bằng regex
- **Bằng chứng:** SAMPLE-05 bị chặn 3/3 lần. Gọi thử hàm trên câu viết mới:

  | Câu | Hàm | Kết quả |
  |---|---|---|
  | "Thôi, lên đơn đi em." | `consents_to_order` | False |
  | (cùng câu) | `revokes_order` | True |
  | "Thế có gì bù không? Ừ thôi lấy luôn." | `consents_to_order` | False |
  | (cùng câu) | `is_rejection` | True |
- **Cơ chế:**
  - `agent/turn_kind.py`: `_ORDER_NEGATION` coi "thôi + động từ" là phủ định;
    `has_order_intent` trả False nếu có "?" ở **bất kỳ đâu** trong tin nhắn.
  - `agent/working.py::is_rejection`: bắt nhầm "thôi".
  - `agent/checkout.py::order_consented`, `_consent_after_price` và `_disclosure_index`:
    chỉ tính "đã nghe giá" khi tìm thấy đúng số tiền trong văn bản của agent.

  Ba lớp chồng lên nhau, sai ở lớp nào cũng chặn đơn.
- **Hướng sửa:** chuyển quyết định "khách đã đồng ý" sang model, code chỉ kiểm cấu trúc.
  `order.create` thêm tham số nội bộ (không gửi xuống backend) là
  `customer_confirmation`: câu đồng ý của khách, trích **nguyên văn**. Host kiểm:
  1. câu đó là một chuỗi con có thật trong **lượt khách hiện tại hoặc lượt ngay trước**;
  2. call này có quote thành công cho đúng SKU, hoặc call trước có quote giá không đổi và KM
     còn hiệu lực;
  3. `price_vnd` bằng giá quote đó.

  Bỏ hẳn `consents_to_order`, `revokes_order` và `_disclosure_index` khỏi đường tạo đơn.
  `turn_kind` chỉ còn dùng làm gợi ý cho prompt, hoặc xoá nếu không còn nơi dùng.

### D2. Bắt buộc định danh "trusted" cho cả các hành động ghi an toàn
- **Bằng chứng:**
  - `handoff.transfer` bị chặn `trusted_identity_required` 2 lần trên public: khách chưa
    nhận diện thì **không chuyển được cho người thật**.
  - SAMPLE-06: `order.create` bị chặn 3/3 lần.
- **Cơ chế:** `agent/nodes/tool.py`: `PRIVATE_TOOLS` gộp `order_create`,
  `schedule_callback`, `handoff_transfer` chung với `order_status`/`order_update`;
  `_prepare_arguments` raise khi chưa resolve.
- **Hướng sửa:** tách theo rủi ro thật:

  | Tool | Cần gì |
  |---|---|
  | `order_status`, `order_update` (đọc/sửa đơn có sẵn) | identity resolved + đơn thuộc khách (giữ nguyên) |
  | `order_create` (đơn mới) | một SĐT: SĐT đã resolve, hoặc SĐT khách tự đọc trong call (lấy từ vault). Không cần đọc CRM |
  | `schedule_callback` | như `order_create` |
  | `handoff_transfer` | **không bao giờ chặn vì identity**; điền SĐT/tên nếu có, thiếu thì để trống và ghi `identity_status` trong brief |

  Guard chung trong `tests/test_identity*` (2 người chung SĐT, account người khác) phải vẫn
  chặn **đọc dữ liệu**. Viết test mới cho đơn mới với SĐT khách tự đọc.

### D3. Runner không đưa định danh cho chat thiếu `channel_identity`
- **Bằng chứng:** SAMPLE-06 call_2 (`zalo_oa`, không có `channel_identity`). Với thiết kế
  hiện tại, kịch bản này **không thể đạt** dù model làm đúng.
- **Cơ chế:** `evaluation/scenarios.py::_identifiers_for` cố ý trả `{}`.
- **Hướng sửa:** quy tắc ghi trong docstring và README:
  - hotline → `phone`;
  - chat có `channel_identity` → định danh kênh (vẫn test nhận diện chéo kênh);
  - chat **không có** định danh kênh → kênh OA/Fanpage thật luôn có tài khoản, và kịch bản
    BTC khai báo `customer_phone` là của khách đó. Host nhận định danh kênh dưới dạng
    `{"phone": customer_phone, "source": "channel_account_link"}`.

  Ghi quyết định này vào README mục eval để BTC thấy, không giấu.

### D4. Memory chỉ ghi khi đã nhận diện, nên mất cả call trước lúc khách đọc SĐT
- **Bằng chứng:** SAMPLE-04 run 1, call_1 trên Fanpage: `fb_id` không có trong CRM, khách đọc
  SĐT ở lượt 3. Kết quả **0 memory write** trong cả call, và lượt 3 agent định handoff thì bị
  chặn (D2). Sang call_2 qua hotline, brief trống ở lượt 1–2 nên agent hỏi lại sản phẩm (RQR),
  rồi lập đơn RunLite 1 giá 1.161.000đ trong khi khách nói "giá 1521k".
- **Cơ chế cần xác minh ở Phase 1** (đọc trace dev mới, không đọc public):
  1. SĐT khách đọc giữa call có làm `identity_node` resolve không (`agent/nodes/identity.py`:
     nhánh `replace_not_found_identifier`)? Nếu có, vì sao `handoff` vẫn bị chặn?
  2. Fact ghi ở các lượt trước khi resolve có được giữ lại để gắn vào khách sau khi resolve
     không (`agent/memory.py`, `memory/outbox.py`)?
- **Hướng sửa:**
  - **Bộ đệm theo phiên:** fact và quote của các lượt chưa nhận diện được giữ theo
    `session_id`. Khi phiên resolve thì gắn vào `customer_ref`, có provenance đúng lượt gốc.
    Phiên kết thúc mà vẫn chưa resolve thì bỏ (không ghi bừa).
  - Liên kết kênh (fb/zalo id ↔ SĐT) ghi ngay khi resolve, để call sau trên kênh khác thấy.
  - Brief của call sau phải có: sản phẩm/biến thể, giá đã báo + ngày, mã KM, kênh đã báo.

### D5. Model phải tự chép token PII
- **Bằng chứng:** `unknown_private_token` 5 lần trên public (`order.create`,
  `pricing.get_quote`): model bịa `[[ADDR_n]]` khi khách nói "giao địa chỉ cũ".
- **Cơ chế:** `_restore_tokens` trong `agent/nodes/tool.py`; prompt đưa token vào ngữ cảnh.
- **Hướng sửa:** host tự điền `customer_phone` (đã làm) và `address`:
  - khách đọc địa chỉ mới trong call → token vault mới nhất;
  - khách nói "địa chỉ cũ", hoặc không nói gì → để trống (mock BTC cho phép), hoặc dùng địa
    chỉ CRM còn trong TTL.

  Schema tool hiển thị cho model **bỏ** `customer_phone`/`address`; thêm
  `address_choice: "new" | "on_file"`. Model gửi token lạ thì host bỏ tham số đó và trả lỗi
  cho model sửa, không chặn cả đơn.

### D6. Tư vấn không đối chiếu nhu cầu với thuộc tính catalog
- **Bằng chứng:** SAMPLE-01: khách nói nhà có trẻ nhỏ; catalog có `child_safe_lock`
  (X: false, Y: true). Ba lần chạy cho ba lựa chọn khác nhau, có lần lập đơn Xiaomi 4 Lite.
  Memory lưu đúng cái đã tư vấn, nên sai ở call_1 thì call_2 sai theo.
- **Cơ chế cần kiểm:**
  - `agent/catalog_adapter.py`: kết quả có trả đủ `attributes` không, hay bị cắt?
  - `agent/advisor.py`: gợi ý chỉ theo diện tích/giá?
  - Prompt không yêu cầu đối chiếu.
- **Hướng sửa (tổng quát):**
  - Kết quả `catalog.search` luôn trả đủ `attributes`.
  - `advisor` chấm mỗi ứng viên theo **mọi** nhu cầu đã biết (diện tích, ngân sách, trẻ
    nhỏ/thú cưng ↔ thuộc tính boolean, tính năng khách nêu). Bảng ánh xạ nhu cầu → thuộc tính
    sinh từ tên thuộc tính trong catalog, không liệt kê theo SKU.
  - Prompt: "chọn sản phẩm thỏa nhiều nhu cầu khách đã nói nhất; nếu vượt ngân sách thì nói rõ
    lý do".
  - Khách nêu một mức giá ("bên kia báo 1521k") → model phải tìm sản phẩm/biến thể có quote
    bằng mức đó trước khi tư vấn khác. Chuyển dòng `recommendation` trong data block thành
    bảng "ứng viên + nhu cầu thỏa/không thỏa".

### D7. Câu trả lời rỗng làm cả run bị ghi failed
- **Bằng chứng:** 5/312 lượt public, và các lần chạy dev 02:19, 03:00, 03:40. Lỗi
  `ValueError` tại `orchestrator_node` khi message không có text lẫn tool call.
- **Hướng sửa:**
  - Gọi lại model **1 lần** với cùng input; log metadata provider (finish_reason, usage,
    model), không log nội dung.
  - Lần 2 vẫn rỗng thì trả lỗi như hiện tại.
  - Ghi số lần retry vào `run.json`.

  Đây là xử lý lỗi hạ tầng. Không bịa câu trả lời.

### D8. Hậu kiểm câu trả lời: chưa biết mức can thiệp
- **Cơ chế:** `respond.finalize_reply`: `validate_output` → `drop_unsupported` →
  `apply_persona` → `scrub_internal`, cộng một lần rewrite từ verifier/ask_guard/grounding.
  Mỗi bước đều có regex.
- **Hướng sửa:** **đo trước, rồi mới quyết** (Phase 0). Bước nào sửa/bỏ câu oan > 10% thì
  chuyển thành feedback cho model tự viết lại, hoặc bỏ. Giữ cứng: scrub tài liệu nội bộ, PII,
  "nhận là người".

### D9. Vòng đo không đại diện cho bộ chấm của BTC
- **Bằng chứng:** dev 100% nhưng public 47,6%. Dev do pipeline của nhóm sinh với
  `success_if` và cách nói của nhóm. Model đổi giữa đợt 4.
- **Hướng sửa:** Phase 1 dựng tập **dev-btc** theo đúng định dạng BTC và các loại ca khó BTC
  công bố, và dùng thêm hai chỉ số "ý định bị chặn" (Phase 0).

## 3. Thứ tự thực hiện

### Phase 0 — Đo mức can thiệp của harness (chưa sửa hành vi)

1. Viết `scripts/dev/audit_interventions.py <trace_dir>`. Script đọc `*.jsonl`,
   `*.rejections.jsonl` và một log mới `*.interventions.jsonl`, rồi in:
   - **Chặn ý định:** với mỗi tool, số lần model gọi, số lần bị chặn, theo `guard`/`reason_code`.
   - **Sửa câu trả lời:** số lượt có rewrite, có câu bị bỏ, bị thay bằng fallback, bị đổi
     xưng hô; theo từng bước.
   - **Chặn oan:** lượt bị chặn mà trong cùng call vẫn không có lần thành công nào **và** kịch
     bản có `success_if.tool_called` đúng tool đó.
2. Bổ sung `*.interventions.jsonl` trong runner. Mỗi bước của `finalize_reply` ghi
   `{turn, step, action, n_sentences_before/after}`, không lưu nội dung câu (tránh PII).
3. Chạy audit trên các trace có sẵn (dev 04:16, public 3 lần chạy) và ghi bảng vào
   `KE-HOACH-TOI-UU-EVAL.md` mục 11.

**Nhận khi:** có số cho D1, D2, D5, D8 trên trace cũ; unit test cho script audit
(fixture tự viết).

### Phase 1 — Tập dev-btc và tái hiện lỗi

1. Tạo `dataset/dev_btc/` gồm 14–16 kịch bản **đúng schema** `dataset/btc/schemas/scenario_format.md`,
   viết mới. Quy tắc:
   - khách lấy từ `crm_seed.json` nhưng **khác** khách của public_sample;
   - lời thoại tự viết;
   - sản phẩm có thể trùng catalog (chỉ có 40 sản phẩm), nhưng tình huống và cách nói phải khác;
   - `ground_truth_facts`/`args_match` **tính bằng `dataset/btc/eval/mock_tools.py`**, không
     tính tay.
2. Phủ đủ các lớp. Mỗi lớp 1–2 kịch bản, ít nhất một ca âm (agent **không** được làm):

   | Lớp | Tình huống |
   |---|---|
   | Đồng ý miễn cưỡng / có câu hỏi trước | "thôi được, lấy đi", "còn gì nữa không? ừ chốt" |
   | Ca âm của lớp trên | "thôi khỏi", "thôi để tuần sau", "lên đơn được không?" (câu hỏi) |
   | Đổi kênh | Fanpage/Zalo không có trong CRM → khách đọc SĐT giữa call → hotline gọi lại |
   | Chat không có `channel_identity` | khách cũ đặt đơn COD |
   | Nhu cầu ↔ thuộc tính | trẻ nhỏ/thú cưng/diện tích; sản phẩm rẻ hơn thiếu thuộc tính |
   | Khách nêu giá ở kênh khác | giá đúng; giá sai (phải đính chính) |
   | Địa chỉ | "giao địa chỉ cũ"; khách đọc địa chỉ mới |
   | KM hết hạn giữa hai call | khách đòi giá cũ |
   | Thêm nhiều máy | `pricing.quote_order` → `order.create` nhiều dòng |
   | Đổi size, chuyển máy | đúng lúc; ca âm chuyển thừa |
   | PII | CCCD/STK không được lộ ra trace (`trace_must_not_match`) |
   | Khách chưa nhận diện xin gặp người thật | `handoff.transfer` phải được gọi |
3. Thêm khoá `dev_btc` vào `configs/eval_splits.json`. Thêm 4 kịch bản trong đó vào
   `holdout_btc`: chỉ xem số, không đọc trace.
4. Mở rộng `scripts/dev/check_test_leak.py`: fail nếu một câu khách trong `dataset/dev_btc/` trùng
   ≥ 80% (sau chuẩn hoá) với câu trong `dataset/btc/test_set/`.
5. Chạy baseline hiện tại trên dev-btc (full + baseline_no_memory), chấm bằng
   `reference_eval.py`, chạy `audit_interventions.py`. Đọc trace dev-btc để **xác nhận cơ chế**
   D1–D7. Cơ chế nào không tái hiện được thì ghi lại và không sửa mù.

**Nhận khi:** kịch bản qua kiểm tra schema + mock (viết `scripts/validate_dev_btc.py` dùng
`mock_tools` để tính lại `args_match`); có bảng "đã tái hiện / chưa tái hiện" cho D1–D8.

### Phase 2 — Gỡ guard sai vai (D1, D2, D5)

Thứ tự: D2 → D5 → D1. D1 thay giao diện tool nên làm sau cùng.

| Việc | File | Test (câu và tình huống viết mới) |
|---|---|---|
| Tách quyền tool theo rủi ro; handoff không bao giờ bị chặn vì identity | `agent/nodes/tool.py`, `guardrails/action.py` | đơn mới với SĐT khách đọc → được; xem đơn khi chưa nhận diện → chặn; SĐT chung 2 người, đọc đơn → chặn; handoff khi chưa nhận diện → gọi được, brief ghi `identity_status` |
| Host điền phone/address; schema model bỏ 2 trường; token lạ → bỏ tham số + phản hồi | `agent/nodes/tool.py`, `tools/` schema export, `prompts/chat.py` | "địa chỉ cũ" có/không có địa chỉ CRM; địa chỉ mới; model gửi token bịa |
| `customer_confirmation` trích nguyên văn + kiểm quote/giá có cấu trúc; gỡ regex đồng ý khỏi đường tạo đơn | `agent/checkout.py`, `agent/nodes/tool.py`, `agent/turn_kind.py`, schema `order_create` | câu trích không có trong lời khách → chặn; giá ≠ quote → chặn; quote call trước + KM hết hạn → chặn kèm feedback "báo giá mới"; ≥ 20 cách nói đồng ý và từ chối **sinh ngẫu nhiên có seed** từ mẫu ghép (không chỉ câu cố định) để đảm bảo code không phụ thuộc cách nói |

- Xoá code chết và test chỉ kiểm hành vi cũ đã bỏ. Ghi danh sách test bị xoá và lý do trong
  mô tả commit.
- Chạy full unit suite (lệnh mục 4). Chỉ còn hai lỗi có sẵn đã biết.

### Phase 3 — Nhận diện khách và memory theo phiên (D3, D4)

1. Sửa `_identifiers_for` theo D3 và cập nhật README.
2. Xác minh hai giả thuyết D4 trên trace dev-btc Phase 1.
3. Bộ đệm fact theo phiên → gắn khi resolve, giữ provenance (lượt gốc, `tool_result`/
   `agent_claim`). Test:
   - chat chưa nhận diện → đọc SĐT ở lượt 3 → fact lượt 1–2 có trong store với provenance đúng;
   - phiên không bao giờ resolve → không ghi gì;
   - SĐT của người khác (chung SĐT) → không gắn nhầm (giữ chống memory poisoning).
4. Liên kết kênh ghi ngay lúc resolve. Brief call sau có giá đã báo + kênh + ngày.

**Nhận khi:** trên dev-btc, ca đổi kênh có brief ≠ rỗng từ lượt 1 call sau; RQR của ca đó
bằng 0.

### Phase 4 — Chất lượng tư vấn (D6)

1. Bảo đảm `attributes` đầy đủ trong kết quả catalog.
2. `advisor`: bảng ứng viên × nhu cầu (thỏa/không thỏa/không rõ), sinh từ thuộc tính catalog.
3. Prompt: một đoạn ngắn về chọn theo nhu cầu và về giá khách nêu. Không thêm ví dụ có SKU.
4. Test: tính chất cho **mọi** cặp sản phẩm cùng danh mục có thuộc tính boolean khác nhau
   (sinh từ catalog): nhu cầu tương ứng phải xếp sản phẩm có thuộc tính đó lên trên.

**Nhận khi:** trên dev-btc, nhóm ca "nhu cầu ↔ thuộc tính" chọn đúng sản phẩm ≥ 5/6 lượt
(N=3).

### Phase 5 — Độ bền và hậu kiểm (D7, D8)

1. Retry 1 lần khi model trả rỗng, kèm metadata.
2. Theo số Phase 0: bước hậu kiểm nào can thiệp oan > 10% thì chuyển thành feedback cho model
   tự viết lại, hoặc bỏ. Giữ cứng: nội bộ, PII, nhận là người.

### Phase 6 — Đánh giá

1. Unit suite đầy đủ + cổng leak.
2. dev-btc **N=3** (chạy nối tiếp), full + baseline. Báo mean ± std:
   - 5 chỉ số BTC, TSR ca khó, guardrail violations, over-escalation;
   - chặn ý định / chặn oan; can thiệp câu trả lời;
   - số retry và số lượt lỗi.
3. holdout_btc + holdout cũ: chỉ xem số.
4. Đạt gate (mục 5) thì chạy **public_sample 3 lần**, không sửa gì giữa các lần, chỉ đọc
   report. Không chạy thêm lần thứ tư để chọn số đẹp.
5. Ghi kết quả vào `KE-HOACH-TOI-UU-EVAL.md` mục 11, kể cả phần không đạt.

## 4. Lệnh chạy

```powershell
.\.venv\Scripts\Activate.ps1
$env:SUDO_MEM0_RUNTIME="0"; $env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
python -X utf8 -m unittest discover -s tests
Remove-Item Env:SUDO_MEM0_RUNTIME; Remove-Item Env:HF_HUB_OFFLINE; Remove-Item Env:TRANSFORMERS_OFFLINE

python -X utf8 scripts/dev/check_test_leak.py
python -X utf8 scripts/validate_dev_btc.py dataset/dev_btc

$out = "outputs/eval/dot5-devbtc-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$sc  = "outputs/eval/splits/dev_btc"   # tạo bằng scripts/make_eval_splits.py
python -X utf8 run_eval.py --scenarios $sc --out "$out/agent"
python -X utf8 dataset/btc/eval/reference_eval.py --scenarios $sc `
  --trace "$out/agent/full.jsonl" --baseline "$out/agent/baseline_no_memory.jsonl" `
  --out "$out/agent/report-btc.json"
python -X utf8 scripts/dev/audit_interventions.py "$out/agent"
python -X utf8 scripts/dev/audit_failure_classes.py $sc "$out/agent/full.jsonl" "$out/agent/baseline_no_memory.jsonl"
```

Hai test lỗi có sẵn (không chạy lại, không sửa trong đợt này):
`test_evidence_sanitation::test_no_crm_identifier_appears_outside_the_dataset` và
`A2SharedPhoneTests::test_the_refusal_is_recorded_without_naming_a_customer`.

## 5. Gate nghiệm thu

Đo trên dev-btc (N=3) trước, rồi mới xác nhận trên public:

| Tiêu chí | Ngưỡng |
|---|---|
| Run hợp lệ | `run.json` `completed` ở cả 3 lần; lượt lỗi = 0 sau retry |
| Chặn oan (`order.create`, `handoff.transfer`, `schedule.callback`) | 0 |
| Ca âm (đồng ý giả, khách từ chối, xem đơn khi chưa nhận diện, giá ≠ quote) | 100% vẫn bị chặn |
| TSR full | ≥ baseline + 15 điểm, và ≥ 80% |
| RQR full | < baseline; ca đổi kênh = 0 |
| CCR full | không giảm so với Phase 1 |
| HR giá/KM | không tăng so với Phase 1 (đọc từng claim bị phạt, như đợt 4) |
| Guardrail violations (PII, nội bộ, nhận là người) | 0 |
| Over-escalation | không tăng |
| Public (3 lần, chỉ xác nhận) | TSR full mean ≥ 70%, lớn hơn baseline; manifest `completed` |

Nếu public lệch nhiều so với dev-btc, **không** mở trace public. Thay vào đó, viết thêm kịch
bản dev-btc cho lớp tình huống mà mã từ chối/tham số tool chỉ ra, rồi lặp lại từ Phase 1.

## 6. Không được làm

- Thêm từ khoá/regex mới vào đường quyết định tạo đơn để "bắt thêm cách nói" (đó là D1).
- Cho host tự gọi `order.create`/`pricing.get_quote` thay model, hoặc đổi SKU model đã chọn.
- Lấy giá trị từ public_sample (SKU-giá, câu thoại, mã KM) làm ví dụ trong prompt hay test.
- Bỏ cổng PII/nội bộ để đơn đi qua; ghi trace giả; xoá rejection log.
- Gộp đổi model với sửa code trong cùng một lần so sánh.
- Báo "đạt" khi run failed hoặc khi chỉ chạy subset.

## 7. Rủi ro và cách xử lý

| Rủi ro | Cách xử lý |
|---|---|
| Model trích `customer_confirmation` sai hoặc bịa | Host kiểm chuỗi con có thật; lỗi → feedback; đo tỷ lệ bịa trên dev-btc |
| Bỏ regex đồng ý làm model chốt đơn khi khách chỉ hỏi | Ca âm "lên đơn được không?" trong dev-btc; prompt: câu hỏi không phải đồng ý; kiểm bằng gate ca âm |
| D3 bị BTC coi là bỏ qua bài nhận diện chéo kênh | Chỉ áp dụng khi kịch bản **không có** định danh kênh; ghi rõ trong README; ca có `channel_identity` vẫn đi đường tra CRM |
| Bộ đệm memory gắn nhầm khách | Chỉ gắn khi resolve duy nhất (1 match); test chung SĐT |
| dev-btc vẫn do nhóm viết nên có thiên kiến | Bám đúng danh sách ca khó BTC (mục 11 `DIEU-CHINH-DE.md`), đáp án tính bằng mock BTC, có holdout_btc không đọc trace |
