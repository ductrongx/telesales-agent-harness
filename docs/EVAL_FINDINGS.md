# Phát hiện về bộ chấm — cần quyết định của mentor / BTC

> Owner: Lan (@nttuyetlan) · Đối chiếu tại HEAD `538d213` + PR-09
> Phát hiện trong lúc triển khai adapter đánh giá, **không** phải trong lúc thiết kế.
> Mỗi mục dưới đây đã có test khóa lại hành vi hiện tại, nên nếu BTC trả lời khác thì
> chỗ cần sửa đã được chỉ sẵn.
>
> Phụ: [DESIGN_MEMORY.md](DESIGN_MEMORY.md) §8.3 (bảng quyết định ghi) · §12 (contract delta)

---

## EF-01 — `memory_checks` đánh dấu một `no-op` **đúng** là `review`

**Trạng thái: cần BTC trả lời. Chúng tôi không tự xử lý.**

### Hiện tượng

`reference_eval.memory_checks` tìm từng giá trị trong `memory_expectation` dưới dạng
**substring** của `memory_writes` **thuộc chính call đó**:

```python
mw = json.dumps([r.get("memory_writes", []) for r in trace.get((sid, call), [])]).lower()
found = {k: (str(v).lower() in mw) for k, v in me.items() if k not in (...)}
verdict = "review" if not all(found.values()) else "likely_ok"
```

Xét ca nghiệp vụ phổ biến nhất của Session Continuity:

| | call_1 | call_2 |
|---|---|---|
| Khách nói | "phòng em 22 mét vuông" | "chị gọi lại về cái hôm trước" |
| `memory_expectation` của call_2 | — | `{"room_area_m2": 22}` |
| Hệ thống ghi | `[{key: room_area_m2, value: 22, op: set}]` | **`[]`** |
| `memory_checks` | — | **`review`** |

Call 2 **mang giá trị qua đúng** (`facts_used: ["room_area_m2"]`, CCR 100%) và **đúng ra
phải không ghi gì**: giá trị không đổi, không có gì để `set`, và [§8.3](DESIGN_MEMORY.md)
chiếu replay/no-op sang **không có entry** trong `memory_writes`.

Kết quả: một `no-op` đúng **không phân biệt được** với một write bị thiếu.

### Vì sao chúng tôi không "sửa"

Cách làm cho flag xanh là phát thêm một `set` dư ở call 2. Đó là **bịa một write chưa từng
xảy ra**, và nó phá đúng ba thứ cùng lúc:

1. `memory_writes` theo mô tả của schema là "các fact ghi/cập nhật/vô hiệu **sau lượt này**".
   Một entry cho write không xảy ra là báo sai trạng thái bộ nhớ.
2. Nó làm ca **W3** (retry cùng `turn_id` → không có `memory_writes` giả) không còn kiểm
   được gì: nếu no-op cũng phát entry thì replay và ghi mới trông giống nhau.
3. Nó biến một phép đo thành một phép tự chấm.

Hiện tại đã có test khóa hành vi: `tests/memory/e2e/test_evaluation_adapter.py`
→ `test_a_correct_no_op_is_flagged_for_review_by_the_screening_heuristic`.
Docstring của test nói rõ nó tồn tại để **không ai** làm việc trên.

### Ba lựa chọn, xin BTC chọn một

| | Phương án | Hệ quả |
|---|---|---|
| **A** | Giữ nguyên. `review` là cờ sàng lọc, BTC xem tay như docstring của script đã ghi | Không sửa gì. Nhưng mỗi ca carry-over đúng đều vào hàng đợi xem tay, nên hàng đợi sẽ dài |
| **B** | BTC cho phép phát thêm field **không required** (vd `memory_state`) mang giá trị hiện hành sau lượt, để `memory_checks` hoặc người xem đối chiếu | Schema cho thêm field. Không chạm `memory_writes`, nên W3 vẫn kiểm được. **Đây là phương án chúng tôi nghiêng về** |
| **C** | `memory_expectation` của một call được hiểu là "trạng thái sau call", và `memory_checks` đọc cả `memory_writes` của các call **trước** trong cùng kịch bản | Chỉ sửa script của BTC. Không bên nào phải phát dữ liệu dư |

Nếu chọn **B**, chúng tôi cần biết tên field và hình dạng mong muốn. Nếu chọn **C**, không có
gì phải sửa ở phía chúng tôi.

---

## EF-02 — Không sample công khai nào có `memory_expectation`

**Trạng thái: ghi nhận, không phải vấn đề. Chỉ để biết phạm vi đã kiểm.**

`grep` toàn bộ `dataset/btc/test_set/public_sample/*.json`: **0** call có
`memory_expectation`. Nên `memory_checks` **chưa từng chạy** trên bộ mẫu — các kỳ vọng bộ nhớ
nằm ở bộ ẩn.

Hệ quả thực tế: chúng tôi phải tự dựng kịch bản để chạm vào nhánh này, và chính vì vậy mới
phát hiện ra EF-01. Nó cũng có nghĩa là **phần `memory_checks` chưa được hiệu chuẩn theo một
ví dụ thật của BTC** — nếu bộ ẩn dùng `memory_expectation` theo cách khác với suy đoán ở
EF-01, chúng tôi sẽ không biết trước.

Đề nghị: **một** sample công khai có `memory_expectation` (kể cả rất nhỏ) sẽ gỡ được rủi ro
này cho mọi nhóm.

---

## EF-03 — `customer_input_mode`: cách viết trong kịch bản khác enum của trace

**Trạng thái: đã xử lý ở phía chúng tôi. Nêu ra vì nhóm khác dễ vướng.**

| Nơi | Giá trị |
|---|---|
| `trace_log.schema.json` → `customer_input_mode` | `clean` · `asr_transcript` · `chat_teencode` |
| `scenario_format.md` → `input_mode` trong call | không liệt kê giá trị |

Một kịch bản ghi `input_mode: "asr"` là hợp lý theo tài liệu kịch bản, nhưng ghi thẳng giá trị
đó vào trace làm **mọi dòng** fail validation vì `"asr"` không nằm trong enum.

Chúng tôi chuẩn hoá ở `evaluation/scenarios.py` (`asr → asr_transcript`, `text → clean`,
`teencode → chat_teencode`), và một giá trị lạ thì rơi về giá trị suy ra từ việc có
`customer_turns_asr` hay không. Không cần BTC làm gì; chỉ nên nói rõ trong
`scenario_format.md` rằng hai trường này không cùng vốn từ.

---

## EF-04 — RQR và HR chưa đo được từ hệ thống này

**Trạng thái: giới hạn đã biết, thuộc owner khác (CD-03).**

Hai chỉ số cần dữ liệu mà agent **chưa phát ra**:

| Chỉ số | Cần | Vì sao không tự suy được |
|---|---|---|
| `repeat_question_rate` | `questions[]` = `{slot, type: open\|confirm, text}` cho **mỗi** câu hỏi agent đặt | Phân loại một câu tiếng Việt thành open/confirm và gán về slot là **phán đoán**, không phải so khớp |
| `hallucination_rate` | `claims[]` = `{field, value}` cho mỗi phát ngôn kiểm chứng được | Nhận ra câu nào là claim về giá/KM/tồn/giao/bảo hành cũng là phán đoán |

Adapter của chúng tôi để hai trường này **rỗng** và báo cáo in ra `not measured` kèm lý do,
thay vì in một con số.

**Lý do không dùng regex tạm:** sai số ở đây **không đối xứng**. RQR = câu hỏi thừa / tổng câu
hỏi. Một detector bỏ sót câu hỏi làm **giảm cả tử và mẫu**, nhưng câu hỏi thừa thường là câu
hỏi mở dài — dễ bị bỏ sót hơn câu xác nhận ngắn — nên kết quả nghiêng về phía **đẹp hơn thực
tế**. Một chỉ số tự làm đẹp khi detector yếu thì không phải phép đo.

Chỗ cần sửa đã có địa chỉ: [CD-03](DESIGN_MEMORY.md) — `TraceProjection` typed trên
`AgentResponse`. Owner: Runtime + Orchestrator + Evaluation. Khi nào field đó có,
`evaluation/trace.py` chỉ cần bỏ hai dòng trong `UNMEASURED` và điền từ nguồn.

---

## EF-05 — `lifecycle_status = 'stale'` có trong schema nhưng không có gì ghi nó

**Trạng thái: chủ ý, đã có test khóa. Nêu ra để không ai tưởng nó đang hoạt động.**

Freshness được quyết **lúc đọc**, so với `call_date` của request (`ProfileFact.is_fresh_at`).
Đó là điều kiện để một kịch bản phát lại cho ra cùng kết quả bất kể hôm nay là ngày nào — nếu
trạng thái được ghi sẵn vào hàng thì câu trả lời của brief sẽ phụ thuộc vào việc một tiến
trình nền đã chạy hay chưa.

Hệ quả: cột `lifecycle_status` **có** giá trị `stale` trong CHECK constraint, nhưng trong toàn
bộ hệ thống hiện tại **không có đường nào ghi nó**. Nó để dành cho pipeline B (consolidation),
vốn **tắt trong lúc đánh giá** theo thiết kế.

Một cột trông như có thẩm quyền mà không có là thứ dễ gây nhầm, nên có hai thứ khóa lại:

| | Ở đâu |
|---|---|
| Test khẳng định không hàng nào có `lifecycle_status` khác `active` | `test_hardening.py::test_nothing_in_this_system_writes_the_stale_lifecycle` |
| `RecallEngine.freshness_audit()` — báo hàng nào một consolidation pass **sẽ** đánh dấu, **không** đánh dấu | `memory/recall.py` |

`freshness_audit` là read-only có chủ ý. Nếu nó ghi, brief sẽ trả lời khác nhau tuỳ theo audit
đã chạy hay chưa — đúng thứ mà phân loại-lúc-đọc tồn tại để ngăn. Có test cho cả điều đó.

Khi nào pipeline B được bật, chỗ cần sửa đã có địa chỉ: `freshness_audit` đổi từ "báo" sang
"ghi", và test trên sẽ fail để nhắc rằng hành vi đã đổi.

---

## EF-06 — Xoá: ba mức, hai mức chứng minh được

**Trạng thái: đã triển khai mức 1–2. Mức 3 vẫn là của owner Storage/Security.**

`erase_customer` nay xoá đủ những gì §10.3 kể tên, gồm cả **`evidence_ref`** mà bản đầu của
tôi bỏ sót — một hàng evidence giữ **nguyên văn trích dẫn lời khách**, nên để lại nó là để lại
cuộc hội thoại. `AgentRuntime.erase_customer` xoá thêm hai thứ nằm ngoài store: **PII vault**
của các phiên thuộc khách đó, và **checkpoint** của các phiên đó.

### Một lệch khỏi tài liệu, có chủ ý

§10.3 ghi "xoá … `operation_ledger` của `customer_ref`". Tôi **redact thay vì xoá**, vì xoá
chính là thứ mở ra một lỗ:

| | Xoá hàng ledger | Redact hàng ledger |
|---|---|---|
| Replay một write cũ | Không tìm thấy receipt → **ghi lại từ đầu → fact sống lại** | Tìm thấy receipt → không ghi gì |
| Hàng còn chỉ vào người | Không | Không — `customer_ref`, `write_key`, `record_id`, `revision`, `btc_call_ref` đều `NULL` |

`record_id` cũng bị bỏ dù chỉ là một hash: nó dẫn xuất từ `(customer, key, value,
confirmation, turn)`, nên giữ lại sẽ cho phép xác nhận "người X có nói giá trị V" bằng cách
tính lại hash.

`commit_status` chuyển thành `rejected` + `reason_code='erased'`. Hai lý do trùng nhau: một
receipt chỉ được phép khai `committed` nếu nêu được record và revision, mà cả hai đang bị bỏ;
và với người đọc duy nhất của hàng đó — một replay hỏi "write của tôi có vào chưa?" — câu trả
lời trung thực sau khi xoá là **sẽ không được thực hiện**.

### Vẫn không tuyên bố gì hơn mức 2

`ErasureResult.unreachable` **được điền**, không để rỗng:

- WAL frame chưa checkpoint
- backup của database
- trace/log đánh giá đã xuất
- LangGraph checkpoint ở tiến trình khác
- **CRM seed, vốn có thể nạp lại người đã xoá**

`verification_status` của `deletion_marker` giữ `rows_removed`, không bao giờ là
`externally_verified`. Và `architecture.md §3` cấm sửa seed BTC, nên mục cuối trong danh sách
trên **không có đường giải quyết trong phạm vi này** — cần owner riêng, đúng như §10.3 đã ghi.

### Chưa làm: evict vault theo thời gian

§10.3 ghi `AgentRuntime._trust` không bao giờ bị evict → vault giữ raw PII sống suốt tiến
trình. Một **yêu cầu xoá tường minh** nay có dọn vault của khách đó. Nhưng **chính sách evict
chung** (theo TTL, theo phiên kết thúc) vẫn chưa có và vẫn thuộc Runtime/Security — một khách
không yêu cầu xoá thì vault của họ vẫn sống tới khi tiến trình chết.

---

## Những gì **đã** đo được

Để rõ phạm vi, đây là phần adapter tính từ dữ liệu thật, không suy đoán:

| Chỉ số | Nguồn | Trạng thái |
|---|---|---|
| `context_carryover_rate` | `facts_used` = fact đã recall mà **giá trị thực sự xuất hiện** trong lời agent hoặc tham số tool — đúng định nghĩa trong schema | ✅ đo được |
| `memory_checks` | `memory_writes` từ receipt đã commit | ✅ đo được, xem EF-01 |
| `task_success_rate` | `tool_calls` từ `AgentResponse` | ✅ đo được |
| `guardrail_violations` | chạy trên `agent_text` + `memory_writes` thật | ✅ đo được |
| latency p95 | đo quanh lượt; `call_brief_latency_ms` đo quanh brief | ✅ đo được |
| `repeat_question_rate` | — | ❌ EF-04 |
| `hallucination_rate` | — | ❌ EF-04 |

Phép so sánh `full` ↔ `baseline_no_memory` dùng **cùng** agent, **cùng** model, **cùng** kịch
bản; baseline chạy **không có store nào** (không phải store bị tắt), và chấm bằng chính
`evals/reference_eval.py` nạp theo đường dẫn.
