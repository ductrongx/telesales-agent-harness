# Bàn giao — Long-term Memory (Profile + Episodic), phạm vi M1

> Owner: Lan (@nttuyetlan) · Branch `feat/memory-core` · **Chưa push, chưa merge**
> Đối chiếu tại HEAD `54e4380` + vòng nghiệm thu
> Phụ: [DESIGN_MEMORY.md](DESIGN_MEMORY.md) · [DESIGN_MEMORY_SCHEMA.md](DESIGN_MEMORY_SCHEMA.md) · [DESIGN_MEMORY_STORE.md](DESIGN_MEMORY_STORE.md) · [EVAL_FINDINGS.md](EVAL_FINDINGS.md)

---

## 1. Ba trạng thái, và dự án đang ở đâu

Phân biệt này quan trọng vì ba thứ dưới đây dễ bị gộp thành một câu "xong rồi":

| Trạng thái | Nghĩa | Hiện tại |
|---|---|---|
| **Implementation complete** | Code đã viết và nối vào agent | ✅ 9/10 PR. Thiếu PR-07 (MCP adapter) |
| **Integration verified** | Có bằng chứng agent thật nhớ đúng khách, xuyên phiên, xuyên restart | ✅ `tests/memory/e2e/test_acceptance.py` + `scripts/demo_memory.py` |
| **Benchmark measured** | Có số RQR/CCR/HR/latency trên bộ BTC với model thật | ❌ **chưa** — xem §5 |
| **Production-ready** | Đủ bằng chứng về bảo mật, hiệu năng, vận hành | ❌ **chưa** — xem §6 |

**Không dùng con số test PASS thay cho kết quả benchmark.** 604 test pass nói rằng code làm đúng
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
| **PR-07** | — | **MCP memory adapter — hoãn, xem §4** |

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

## 4. PR-07 bị hoãn — và điều này cần phê duyệt

**Hiện trạng:** `src/ecommerce_callcenter_agent/mcp_servers/memory_server.py` **tồn tại và rỗng
0 dòng**. `configs/mcp.json` chỉ khai một server (`commerce`). Nên **kiến trúc hai MCP server
trong tài liệu chưa được triển khai.**

**Lý do hoãn:** memory đang chạy **in-process**. Theo [DESIGN_MEMORY §7](DESIGN_MEMORY.md),
L3 (admission) cần `SessionTrust` — vault và identity đã resolve — thứ **chỉ tồn tại trong
tiến trình harness** và không đi qua ranh giới MCP. Đẩy L3 sang server thì server buộc phải
**tin `customer_ref` do caller gửi**, đúng giả định mà thiết kế này tồn tại để tránh. Thêm một
ranh giới tin cậy cho một caller **chưa tồn tại** là thêm bề mặt tấn công không đổi lấy gì.

**Nhưng:** đây là quyết định hoãn **theo nhu cầu sản phẩm**, không phải lời khẳng định rằng
tiêu chí "hai MCP server" đã đạt. **Nếu team/mentor coi đó là tiêu chí nghiệm thu bắt buộc thì
việc hoãn cần được duyệt tường minh**, và PR-07 nên làm trước khi merge.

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

## 7. Bước tiếp theo đề xuất

1. **Ông duyệt việc hoãn PR-07** (hoặc yêu cầu làm trước merge) — §4.
2. **Chạy `run_eval.py` khi có credential**, báo cáo CCR/TSR/latency/failure cases thật — §5.
3. **Chuyển [EVAL_FINDINGS.md](EVAL_FINDINGS.md) cho BTC** — EF-01 cần họ trả lời.
4. Review nội bộ branch `feat/memory-core`, rồi push/merge theo quy trình team.

Chưa push gì. Toàn bộ 10 commit đang nằm local trên `feat/memory-core`.
