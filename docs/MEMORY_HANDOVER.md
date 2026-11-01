# Bàn giao — Long-term Memory (Profile + Episodic), phạm vi M1

> Owner: Lan (@nttuyetlan) · Branch `feat/memory-core` · **Chưa push, chưa merge**
> Đối chiếu tại HEAD `54e4380` + vòng nghiệm thu
> Phụ: [DESIGN_MEMORY.md](DESIGN_MEMORY.md) · [DESIGN_MEMORY_SCHEMA.md](DESIGN_MEMORY_SCHEMA.md) · [DESIGN_MEMORY_STORE.md](DESIGN_MEMORY_STORE.md) · [EVAL_FINDINGS.md](EVAL_FINDINGS.md)

---

## 1. Ba trạng thái, và dự án đang ở đâu

Phân biệt này quan trọng vì ba thứ dưới đây dễ bị gộp thành một câu "xong rồi":

| Trạng thái | Nghĩa | Hiện tại |
|---|---|---|
| **Implementation complete** | Code đã viết và nối vào agent | ✅ **10/10 PR** |
| **Integration verified** | Có bằng chứng agent thật nhớ đúng khách, xuyên phiên, xuyên restart | ✅ `tests/memory/e2e/test_acceptance.py` + `scripts/demo_memory.py` |
| **Benchmark measured** | Có số RQR/CCR/HR/latency trên bộ BTC với model thật | ❌ **chưa** — xem §5 |
| **Production-ready** | Đủ bằng chứng về bảo mật, hiệu năng, vận hành | ❌ **chưa** — xem §6 |

**Không dùng con số test PASS thay cho kết quả benchmark.** 640 test pass nói rằng code làm đúng
điều nó được viết để làm; nó không nói agent ghi điểm bao nhiêu trên bộ đề.

---

## 2. Đã triển khai gì

| PR | Commit | Nội dung |
|---|---|---|
| PR-01 | `3cef52b` | Domain models, KeyRegistry, storage contract |
| PR-02 | `8d3ddb0` | SQLite persistence, migration runner, crash/durability |
| PR-03 | `779dc56` | Profile reconciliation (L4) |
| PR-04 | `e8bf6af` | Episode, event log, Journey + `orphan_episode` |
| PR-05 | `f3d7783` | Write engine L1–L5 (admission là trust boundary) |
| PR-06 | `eecdb53` | Recall engine + chiếu sang trace/brief BTC |
| PR-08 | `8a90da2` | Nối vào `AgentRuntime` |
| PR-10 | `538d213` | Evaluation adapter + `run_eval.py` |
| PR-09 | `54e4380` | Xoá hoàn chỉnh, Protocol conformance, freshness audit |
| PR-07 | `_pending_` | MCP memory adapter — 8 tool trusted-only, xem §4 |

### Những bất biến được giữ bằng cấu trúc, không bằng quy ước

| | Cách giữ |
|---|---|
| Một hàng active cho mỗi `(customer, key)` | Partial UNIQUE index trong SQLite — vi phạm là lỗi DB |
| Model không thể khai `customer_ref` | `MemoryCandidate` **không có field đó**; L3 điền từ identity đã resolve |
| Model không thể tự cấp `confirmed` | `proposed_confirmation` chỉ nhận `inferred\|stated`; nâng cấp cần `confirmed_slots` của host |
| Nhóm 7 (CCCD, STK, y tế…) không lưu được | **Không có entry nào trong registry** để lưu nó — không phải denylist |
| Token mask không vào DB | Bị từ chối đệ quy ở L3, ngang với identifier thô |
| Promotion `stated→confirmed` không bị ăn mất | Khoá so sánh là cặp `(value, confirmation)`; `write_key` gồm confirmation |
| Freshness lặp lại được khi phát lại kịch bản | Quyết **lúc đọc** so với `call_date`, không ghi sẵn vào hàng |

---

## 3. Bằng chứng nghiệm thu

Chạy lại:

```bash
python -m unittest tests.memory.e2e.test_acceptance   # 10 test
python scripts/demo_memory.py                          # in ra hội thoại 2 cuộc
```

| ID | Bài | Chứng minh điều gì |
|---|---|---|
| **A1** | 5 test + demo | Fact học ở cuộc 1 được dùng ở cuộc 2, **qua một `AgentRuntime` khác**. Checkpointer là in-memory nên runtime thứ hai khởi động với state hội thoại **rỗng** — mọi thứ nó biết đến từ file SQLite. Có một test kiểm giá trị **thật sự vào prompt**, không chỉ "có sẵn" |
| **A2** | 4 test | Hai khách dùng chung một số điện thoại (`C034`/`C035` trong seed BTC thật, qua MCP server thật) → identity `ambiguous` → **0 hàng** ở `profile_fact`, `episode`, `evidence_ref`, `operation_ledger`; chỉ một hàng `admission_audit` **không nêu tên khách**; lịch sử của **cả hai** ứng viên không vào prompt |
| **A3** | 2 test | Baseline không đọc được lịch sử dù store đầy, và **không ghi gì về** — không có kênh phụ làm bẩn lần chạy sau |

Ba bài trên đã **mutation-check**: tắt đường đọc memory làm A1 fail 2 test; bỏ dọn vault làm xoá fail 2 test; bỏ xoá evidence làm fail 1 test.

### Số đo khác đã có

| | |
|---|---|
| Crash giữa transaction (process bị `kill`) | Không để lại ghi dở; `PRAGMA integrity_check = ok` |
| Ghi ở process A, đọc ở process B | Có test spawn subprocess thật |
| Hai writer tranh cùng một key | Đúng một thắng; bên thua nhận `conflict / revision_moved` |
| Reader không bị block sau writer đang mở | Lý do chọn WAL, có test |
| Xoá | `erasure_report()` trả về 0 trên **mọi** bảng; survive restart |

---

## 4. PR-07 — đã triển khai

**Hiện trạng:** `memory_server.py` phơi **8 tool qua stdio**, `configs/mcp.json` khai **hai
server** (`commerce`, `memory`). Kiến trúc hai MCP server trong tài liệu nay đã có thật.

| Tool | Tầng | Việc |
|---|---|---|
| `memory_read_profile` | C | Fact đã gắn nhãn `usable`/`stale`/`disputed` |
| `memory_read_brief` | C | Call brief đầy đủ |
| `memory_write_fact` | L4+L5 | Reconcile + ghi trong **một** transaction |
| `memory_open_episode` | L5 | Một phiên một episode |
| `memory_append_event` | L5 | Event + `seq`, dedup |
| `memory_close_episode` | L5 | `summary_state` theo `close_mode` |
| `memory_receipt` | — | Tra receipt khi client timeout |
| `memory_erase` | — | Xoá + báo cáo trước/sau |

### Cả 8 tool đều `visibility: "trusted"`

Đây là **toàn bộ** hàng rào, và nó là hàng rào cấu trúc chứ không phải kiểm tra thông minh:
mỗi tool nhận một `customer_ref` và tác động lên ký ức của **người đó**, nên một model gọi
được tool nào trong số này là đọc/ghi được ký ức người khác. Client từ chối tool `trusted` khi
không có `TrustedContext` do host cấp, và không tool nào xuất hiện trong tool list của model.

Test đầu tiên trong `test_memory_mcp_server.py` **đếm** — nó sẽ fail vào ngày ai đó thêm tool
thứ chín và quên. Đã mutation-check: để một tool thành `model_safe` làm fail 1 test; bỏ
admission guard ở biên server làm fail 4 test.

### L3 vẫn ở harness — và server **không** xác thực caller

`memory_write_fact` chạy **L4+L5**, không phải chỉ L5. Hai tầng đó không tách xa hơn được:
L4 phải đọc revision hiện tại và quyết định **nguyên tử cùng lúc** với ghi, nên một server chỉ
phơi L5 sẽ đẩy reconciliation sang một transaction khác với transaction nó phụ thuộc vào.

L3 (admission) **ở lại harness** vì nó cần `SessionTrust` — vault và identity đã resolve —
thứ chỉ tồn tại trong tiến trình harness. Hệ quả, ghi thẳng ra: **server tin `customer_ref`
nó được đưa** (CD-01B). Điều này được ghi trong docstring module, trong description của từng
tool, **và trong `notes` của `mcp.json`** — có test kiểm `notes` chứa đúng câu đó, vì người
deploy đọc config chứ không đọc docs.

Hai guard được **lặp lại** ở biên server có chủ ý: value bị kiểm lại tìm identifier thô và
token mask, key bị kiểm lại theo registry. Một caller tới đây **chưa chắc** đã qua L3 của
harness — đó chính là nghĩa của "không xác thực caller".

### Một lỗi mà test bắt được, và nó sẽ vỡ ngay lời gọi đầu tiên

Ban đầu tôi viết 8 tool là hàm **sync**. FastMCP chạy tool sync trên **worker thread**, còn
connection `sqlite3` chỉ dùng được từ thread đã mở nó → mọi lời gọi fail với *"SQLite objects
created in a thread can only be used in that same thread"*. Không phải lỗi chỉ xảy ra trong
test: server sẽ vỡ ở lời gọi đầu tiên trong thực tế.

Sửa: cả 8 tool thành `async`, nên chúng chạy trên thread của event loop — chỗ connection được
mở. Đọc/ghi blocking nằm trên loop thread, và đó là **đánh đổi đúng** chứ không phải nhượng
bộ: các thao tác là SQLite local tính bằng milli-giây, và server này **là** writer duy nhất,
nên tuần tự hoá chúng đúng là điều storage engine yêu cầu.

### Harness **không** dùng server này

Agent giữ store **in-process**: nhanh hơn, và không phải tin `customer_ref` do caller gửi.
Server tồn tại cho caller **ngoài** tiến trình đó. Nên PR-07 **không** thay đổi đường chạy mà
vòng nghiệm thu ở §3 đã đo.

---

## 5. Chưa đo được: benchmark BTC với model thật

`run_eval.py` đã viết xong và chạy end-to-end được, nhưng **chưa có số trên bộ mẫu BTC với
model thật** vì cần credential. Lần chạy full suite gần nhất cho thấy LiteLLM trả
`provider rejected request`.

```bash
python run_eval.py --scenarios dataset/btc/test_set/public_sample --out runs
```

Khi có key, nó ghi `runs/full.jsonl`, `runs/baseline_no_memory.jsonl`, `runs/report.json`, và
chấm bằng chính `evals/reference_eval.py`.

### Hai chỉ số sẽ **vẫn** là `null`, và lý do

| Chỉ số | Cần gì | Vì sao không tự suy |
|---|---|---|
| `repeat_question_rate` | `questions[]` = `{slot, type: open\|confirm}` mỗi câu agent hỏi | Phân loại câu tiếng Việt là **phán đoán**. Và sai số **không đối xứng**: RQR = thừa/tổng, câu thừa thường là câu mở dài, dễ bị bỏ sót hơn → detector yếu cho ra điểm **đẹp hơn thực tế** |
| `hallucination_rate` | `claims[]` = `{field, value}` | Cùng lý do |

Chỗ cần sửa có địa chỉ: **CD-03** (`TraceProjection` typed trên `AgentResponse`),
owner Runtime + Orchestrator + Evaluation. Khi field đó có, `evaluation/trace.py` chỉ cần bỏ
hai dòng trong `UNMEASURED`.

### Số đã đo (model script, hệ thống thật)

Kịch bản hai cuộc, **cùng** agent, **cùng** model, baseline chạy **không có store nào**, chấm
bằng `reference_eval`:

| | CCR | `facts_used` cuộc 2 |
|---|---|---|
| `full` | **100%** (1/1) | `["room_area_m2"]` |
| `baseline_no_memory` | **0%** (0/1) | `[]` — và agent hỏi lại |

Model là script **có chủ ý**: model sampling làm phép so thành so hai cuộc hội thoại khác
nhau, trong khi câu hỏi là "fact ghi ở cuộc 1 có **sẵn** ở cuộc 2 không". Agent, graph, store,
projection và grader đều thật. **Đây không thay cho benchmark.**

---

## 6. Giới hạn còn lại — đọc trước khi tuyên bố production-ready

| ID | Giới hạn | Owner |
|---|---|---|
| **CD-01B** | Authorization một lớp ở harness. `mcp-memory` sẽ **không** tự xác thực caller ở M1. Threat model: [DESIGN_MEMORY §7.1](DESIGN_MEMORY.md) | Architecture + Security |
| **P0** | Lịch sử ứng viên ambiguous vào prompt qua `identity.py` (denylist, không allowlist). Memory **không** vá được — dữ liệu đã vào orchestrator thì lọc ở read path là quá muộn | Identity/Security |
| **Vault eviction** | `AgentRuntime._trust` không evict theo thời gian. Yêu cầu xoá tường minh **có** dọn vault của khách đó; khách không yêu cầu thì vault sống tới khi tiến trình chết | Runtime/Security |
| **Xoá mức 3** | Không chứng minh được xoá vật lý ở: WAL chưa checkpoint, backup, trace đã xuất, checkpoint tiến trình khác, **và CRM seed có thể nạp lại người đã xoá** (`architecture.md §3` cấm sửa seed) | Storage/Security |
| **`stale` lifecycle** | Có trong schema, **không có gì ghi nó**. Chủ ý: freshness quyết lúc đọc. `freshness_audit()` báo mà không ghi. Pipeline B tắt trong lúc đánh giá | Memory (sau M1) |
| **`PROMOTE` mang hai nghĩa** | `dispute()` dùng `WriteOp.PROMOTE` vì op đó nghĩa "cùng value, khác confirmation, không thay thế gì". Tên chỉ mô tả chiều phổ biến. Đổi tên chạm bộ op đã chốt + phần chiếu BTC | cần duyệt |
| **Không có sweeper đóng phiên** | Hotline đóng khi rớt máy, chat sau 30 phút im — không tín hiệu nào tới API request/response. Host gọi `close_session` tường minh | Runtime |
| **`memory_checks` flag no-op đúng** | [EF-01](EVAL_FINDINGS.md) — cần BTC chọn một trong ba phương án |

---

## 6b. Hai test không ổn định — một đã sửa, một thuộc owner khác

Nêu riêng, vì một con số "N tests OK" không chứng minh được suite **xanh ổn định**, và trong
session này tôi đã báo con số đó nhiều lần trước khi biết điều dưới đây.

### Đã sửa: `test_sqlite_crash` dọn thư mục tạm

Các test crash **chủ ý `kill`** một process đang giữ file database. Windows nhả handle một
lúc sau khi process chết, nên `TemporaryDirectory.cleanup` thua một cuộc đua mà nó không có lý
do gì để thắng — mọi assertion đã chạy xong trước đó.

Lỗi này có từ PR-02 và **chỉ lộ ra ở lần chạy full suite thứ chín** trong session. Tám lần
trước chỉ là thắng cuộc đua. Đã sửa bằng `ignore_cleanup_errors=True`, **giới hạn trong
class đó**, kèm ghi chú vì sao: connection của chính ta vẫn được đóng tường minh, thứ còn sót
là handle của một process ta đã bắn. Sau khi sửa: 5/5 lần chạy OK.

### Chưa sửa: `test_cli.test_customer_identifiers_resolve_through_crm_and_stay_with_their_session`

| | |
|---|---|
| Biểu hiện | `AssertionError: 'unresolved' != 'resolved'` |
| Tần suất | 2 lần trong ~10 lần chạy full suite; **6/6 OK khi chạy riêng** |
| Đã loại trừ | **Không** phải do thêm server `memory` vào `mcp.json`: `ServerConfig.load` chọn đúng một server theo tên và bỏ qua phần còn lại |
| Phạm vi | `tests/test_cli.py` + `agent/cli.py` + identity — **không** thuộc memory |

**Giả thuyết — chưa tái hiện được nên chưa phải kết luận:** test chạy MCP subprocess thật với
`turn_timeout=30`. Dưới tải full suite, một lượt vượt ngân sách → `_run_turn` vào nhánh except
→ state được phục hồi với identity ban đầu, tức `unresolved`. Nếu đúng vậy thì đây là một
assertion phụ thuộc thời gian trong test, không phải lỗi logic identity.

Cách kiểm nếu ai muốn xác nhận: cho `turn_timeout` nhỏ lại rồi chạy riêng test đó, xem có ra
đúng `unresolved` không; hoặc in `response.status` của từng lượt trong test.

Tôi **không tự sửa** vì nó nằm trong module của người khác và cách sửa (nới timeout, hay
assert thêm `status == "completed"` trước) là quyết định của owner đó, không phải của tôi.

---

## 7. Bước tiếp theo đề xuất

1. ~~Duyệt việc hoãn PR-07~~ — đã triển khai, xem §4.
2. **Chạy `run_eval.py` khi có credential**, báo cáo CCR/TSR/latency/failure cases thật — §5.
3. **Chuyển [EVAL_FINDINGS.md](EVAL_FINDINGS.md) cho BTC** — EF-01 cần họ trả lời.
4. Review nội bộ branch `feat/memory-core`, rồi push/merge theo quy trình team.

Chưa push gì. Toàn bộ 10 commit đang nằm local trên `feat/memory-core`.
