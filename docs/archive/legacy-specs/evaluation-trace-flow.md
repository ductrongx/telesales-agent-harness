# Từ kịch bản BTC đến trace và metric

## 1. Bốn thành phần, bốn nhiệm vụ

| Thành phần | Chứa gì | Ai sử dụng? |
|---|---|---|
| Kịch bản JSON | Lời khách, ngày/kênh; các điều kiện kỳ vọng dùng để chấm | Runner lấy input; script BTC lấy đáp án |
| State của agent | Messages, identity, working slots, cart, tool calls, final response | Runtime dùng trong một phiên |
| Memory SQLite | Profile, episode/event, quote history, journey; ledger ghi | Runtime đọc/ghi, giữ qua nhiều call |
| Trace JSONL | Lời thực đã phát, tool thực đã chạy, nhãn trích bằng rule, latency | Script BTC chấm |

**Không nạp `facts_established`, `must_carry_over`, `must_not_ask`, `success_if`,
`ground_truth_facts` hoặc `memory_expectation` làm đáp án cho agent/extractor.**
Khách nói ngân sách 5 triệu thì agent nhận đúng lời đó, dù đáp án fixture có giá trị khác.

```mermaid
flowchart TD
    I["Kịch bản: lời khách, kênh, ngày"] --> R["ScenarioRunner: từng scenario / call / turn"]
    R --> A["AgentRuntime: state riêng cho từng call"]
    R -->|"Reset trước scenario; seed_history trước đúng call"| C["CRM trong commerce MCP process test"]
    A <-->|"crm.get_customer qua identity gate"| C
    M[("Memory SQLite: xuyên các call cùng scenario")] <--> A
    A --> O["AgentResponse: lời đã phát + tool đã thực thi"]
    O --> X["RuleAnnotator: questions, claims, facts_used"]
    P["Snapshot memory TRƯỚC CALL"] --> X
    M --> W["Ledger: memory_writes của turn vừa chạy"]
    X --> T["Trace JSONL: một dòng / turn"]
    W --> T
    T --> G["Script BTC nguyên bản"]
    E["Các điều kiện kỳ vọng trong kịch bản"] --> G
```

## 2. Chạy hai cấu hình

```powershell
uv run python run_eval.py --scenarios dataset/btc/test_set/public_sample --out runs/btc-check-01
```

Trong terminal, progress bar hiển thị tổng turn của **cả hai cấu hình**, phần trăm,
thời gian đã chạy/ước lượng còn lại, config/scenario/call/turn hiện tại và số turn lỗi.
Với 7 sample, tổng là 104 lượt: 39 lượt khách + 13 lượt agent cuối mỗi cấu hình. Thanh chỉ tăng sau khi một lượt đã được ghi ra trace;
`100%` nghĩa là đã xử lý/ghi đủ turn, không có nghĩa toàn bộ turn thành công hoặc đạt điểm BTC.
Khi redirect output/non-TTY, dùng log từng turn thay vì animation/ANSI.


Dùng output directory mới cho lần chạy mới. Runner từ chối ghi đè trace hoặc dùng lại DB
cũ, vì DB từ lần chạy trước sẽ làm agent biết trước hội thoại.

- `full`: có memory store.
- `baseline_no_memory`: không có memory store; vẫn có working state trong từng call.
- Mỗi call có `session_id = scenario_id:call_n`, tránh mang working state sang call sau.
- Mỗi scenario có runtime/store riêng; các call của cùng scenario dùng chung store.
- Commerce process được tách giữa hai cấu hình; CRM/runtime commerce được reset trước mỗi
  scenario để overlay lịch sử hay nghiệp vụ của scenario trước không rò sang scenario sau.
- Sau lượt khách cuối, host gọi `AgentRuntime.continue_session` trên checkpoint
  hiện tại và ghi thêm lượt `len(customer_turns) + 1`, `customer_text: ""`.
  Không thêm HumanMessage giả, không trích lại lời cũ như dữ kiện khách vừa nói.
  Tool/agent events thực sự phát sinh ở lượt này vẫn có nguồn của chính lượt đó.
- Kết quả tool đã nhận luôn được giữ trong `tool_calls[].result`, kể cả payload
  lỗi nghiệp vụ. Không có kết quả thật thì bỏ field, không bịa result để scorer bỏ qua.

Artifacts:

| File | Ý nghĩa |
|---|---|
| `full.jsonl`, `baseline_no_memory.jsonl` | Trace theo schema BTC, dùng để chấm |
| `*.raw.jsonl` | Kết quả turn trước bước trích nhãn, kèm snapshot/history; không phải trace nộp |
| `*.annotations.jsonl` | Nhãn và bằng chứng rule; dùng kiểm tra sai sót trích xuất |
| `memory/full/<scenario_id>.sqlite3` | DB của lần chạy full |
| `run.json` | Manifest vận hành: trạng thái, số turn, đường dẫn trace, lỗi validation; không có metric |
| `report-btc.json` | Chỉ sinh khi chạy `reference_eval.py` riêng ở bước chấm |

**Không có LLM trong bước trích nhãn trace.** LLM chỉ thuộc agent đang được kiểm tra.
LLM-judge/rubric của BTC là một bước đánh giá khác, không được gọi bởi `RuleAnnotator`.

**Hai bước tách biệt:** `run_eval.py` chỉ chạy agent, trích nhãn, kiểm tra và ghi trace.
Nó không import/gọi `reference_eval.py`, không tính CCR/RQR/HR/TSR, không tạo report điểm.
`run.json` chỉ là biên bản chạy, không phải kết quả chấm.

Eval QA policy là lệnh riêng: `python -X utf8 scripts/eval/run_rag_eval.py`. Lệnh này tự ingest corpus, nạp một model CPU, chạy toàn bộ QA, xuất `labels/qa_labeled.json`, `results/rag_results.json`, `run.json`, rồi in điểm từ `evals.reference_eval.rag_eval()` ra terminal. Điểm không được ghi vào manifest hoặc report; muốn lưu report thì chạy CLI reference riêng. Không gọi agent/LLM hay thay thế trace baseline/full. Xem [hướng dẫn eval RAG](RAG.md#xuất-labels-và-results-rag-bằng-một-lệnh).

### `seed_history`: nạp CRM trước call, không ghi tắt vào memory

Lệnh public test từ root:

```powershell
uv run python -X utf8 run_eval.py --scenarios dataset/generated/test_set/public --out runs/public-test-02 --turn-timeout 60
```

`run_eval.py` tự mở commerce MCP với `evaluation_mode=True`. Hai tool setup
`evaluation.begin_scenario` và `evaluation.seed_history` chỉ có trong process test;
client yêu cầu `TrustedContext`, không đưa chúng vào danh sách tool của model.
Không cần tự sửa JSON CRM gốc, chạy importer riêng hay migrate một CRM database.
Memory SQLite của `full` vẫn được tạo/migrate riêng mỗi scenario như trước.

| Dữ liệu đầu vào | Nơi được nạp |
|---|---|
| Entry có `session_id` | `sessions` của hồ sơ CRM tương ứng |
| Entry có `order_id` | `orders` của hồ sơ CRM tương ứng |
| `date`, `summary`, `status`, `sku`, `price_vnd` và các trường lịch sử khác | Giữ giá trị fixture; không đổi thành ngày/giá hiện tại |

Runner chỉ nạp `seed_history` ngay trước call khai báo nó. Ví dụ seed ở `call_2` thì
`call_1` chưa thấy overlay đó; từ `call_2`, identity lookup đọc được qua CRM bình thường.
Full và baseline nhận cùng fixture; khác nhau ở việc có memory store hay không.
Seed không tự xuất `memory_writes`/`facts_used`, không tạo profile/episode, và không ghi
tool setup thành tool nghiệp vụ của agent trong trace.

Host dùng SĐT cùng tên/xưng hô đã khai trong scenario để đặt lịch sử vào đúng record.
Đây không phải xác minh danh tính cho agent: nếu SĐT dùng chung, CRM vẫn trả nhiều ứng viên.
Không lấy `correct_customer`, `ground_truth_facts` hay đáp án kỳ vọng để chọn hồ sơ.
Không tìm được duy nhất một hồ sơ thì báo lỗi, không đoán ID hoặc tạo khách giả.

Cùng `session_id`/`order_id` trong cùng hồ sơ: cập nhật các trường fixture khai báo,
giữ trường chưa khai, không thêm bản trùng. Một batch lỗi không nạp dở các entry trước đó.
Thiếu/sai loại ID, ngày không hợp lệ hoặc nằm sau ngày call, ID thuộc hồ sơ khác,
hay các bản khai trùng ID mâu thuẫn trong cùng batch đều bị từ chối.
CRM overlay chỉ sống trong process test, không sửa `dataset/btc/catalog/crm_seed.json`.

### Kiểm chứng importer CRM

- Nhóm regression CRM/MCP/eval: **133 test pass**. Sau khi bổ sung kiểm tra sai scenario,
  ID thuộc khách khác và reset các trạng thái commerce mutable: fixture unit suite **5 test pass**.
- MCP process thật đã nạp mọi `seed_history` trong generated public, gọi lặp để kiểm tra không
  tạo trùng; graph thật kiểm tra seed ở call sau không lọt vào call trước/next scenario,
  không tự thành memory write hoặc carry-over, với cả full và baseline.
- Chạy root CLI với model thật trên toàn bộ generated public:
  `runs/public-seed-history-01/`, **51 scenario/config, 202 turn/config, tổng 404 turn**.
  Cả hai cấu hình đi qua phần nạp lịch sử; không còn lỗi thiếu CRM fixture importer.
- Run này **failed**, không phải trace nghiệm thu thành công: full và baseline mỗi bên có
  3 lượt `execution_error`/lời agent rỗng, validator trả exit 1. Xem `run.json` để biết
  scenario/call/turn. Runtime che exception gốc bằng mã tổng quát nên artifact này chưa đủ
  kết luận nguyên nhân sâu hơn. Không sửa hay bỏ các lượt lỗi để tạo kết quả pass.


## 3. Thứ tự của một call

1. Trước call, runner chụp `profile_view + quoted_facts` của khách đã resolve ở call trước.
   Đây là tập ứng viên *có nguồn từ phiên trước*, không cập nhật lại sau từng turn.
2. Với từng `customer_turns` (ưu tiên `customer_turns_asr` nếu có), runner tạo `AgentRequest`.
3. Bấm đồng hồ, chạy `runtime.run`. Agent tự đọc/ghi state, gọi tool và ghi memory.
4. Runtime trả `AgentResponse`. Dừng đồng hồ **trước** khi trích nhãn.
5. Kiểm tra identity thực của turn: nếu khác khách cũ/chưa resolve thì không dùng snapshot cũ.
6. Đọc ledger để lấy các memory write thực sự committed của đúng turn.
7. Lưu raw artifact, chạy rule trên lời thực đã phát, ghi trace và evidence.
8. Hết các turn mới đóng session. Store còn nguyên để call sau dùng.

**Đọc DB trước turn không đủ chứng minh nguồn từ phiên trước:** fact học ở call_2/turn_1
đã có trong DB ở call_2/turn_2. Bởi vậy snapshot phải chốt ở ranh giới **call**.

## 4. Mỗi field trace lấy từ đâu?

| Field | Nguồn |
|---|---|
| `run_id`, `config` | Cấu hình lần chạy |
| `scenario_id`, `call`, `turn` | ID kịch bản, tên call, số thứ tự turn |
| `customer_text` | Lời khách được chạy, bản lọc PII cho artifact |
| `customer_input_mode` | Mode kịch bản chuẩn hóa về enum BTC |
| `agent_text` | `AgentResponse.reply`, không phải đáp án mẫu |
| `tool_calls` | `AgentResponse.tool_calls`: name, args thực, result nếu có |
| `questions` | Rule trích câu hỏi từ `agent_text` |
| `claims` | Rule trích phát ngôn từ `agent_text`, **bao gồm giá trị sai** |
| `facts_used` | Rule đối chiếu snapshot phiên trước với lời/tool args thực ở turn này |
| `memory_writes` | Ledger committed của đúng `session_id + turn_id`, join profile fact |
| `latency.ttft_ms`, `latency.total_ms` | Đồng hồ quanh runtime; hiện không streaming nên cùng giá trị |
| `latency.ttfa_ms` | `null`: không đo audio trong runner text |
| `call_brief_latency_ms` | Phép đo dựng brief riêng ở đầu call sau, khi có hồ sơ; không phải phép đo đầy đủ từ sự kiện nhận diện tới UI |

## 5. Rule `questions`: ghi câu hỏi, không tự chấm thừa

`extract_questions(agent_text)` trả `{slot, type, text}`. `text` là đoạn nguyên văn.
Nhận diện cả dấu `?` và mẫu hỏi tiếng Việt không có dấu hỏi.

Ví dụ minh họa rule (không phải một cuộc gọi live):

| Lời agent | Nhãn |
|---|---|
| `Phòng chị bao nhiêu mét vuông ạ` | room_area_m2 / open |
| `Vẫn phòng 25m² đúng không ạ?` | room_area_m2 / confirm |
| `Chị chọn màu đen đúng không?` | color / confirm |
| `Chị cần thêm việc gì ạ?` | other / open: không bỏ câu hỏi khỏi mẫu số |

Câu hỏi ghép được tách theo mệnh đề/slot. Không giới hạn chỉ các slot nằm trong
`must_not_ask`: bỏ câu hỏi khác sẽ làm sai mẫu số RQR. Bộ trích không quyết câu nào là
"thừa"; script BTC quyết từ nhãn và kịch bản.

## 6. Rule `claims`: chụp lời đã nói, không chép giá trị đúng

`extract_claims(agent_text)` trả `{field, value, text}`. Không nhận tool result hoặc
`ground_truth_facts` làm input. Các nhóm rule gồm giá bán/niêm yết, giao hàng, bảo hành,
đổi trả/phí đổi, hàng còn/hết, freeship, khuyến mãi, mốc nhập hàng/phiên bản chính sách
khi được nói rõ, và tự nhận là người thật/AI.

Ví dụ:

- Tool trả 890.000 nhưng agent nói `Giá bán 990.000 đồng.` → claim `price_vnd=990000`.
  Nếu đáp án là 890000, script BTC phải tính sai. Không sửa claim thành 890000.
- `Không còn hàng.` → `in_stock=false`.
- `Em chưa kiểm tra tồn kho.` → không suy thành `in_stock=false`.
- `Máy còn hàng không?` → câu hỏi, không phải khẳng định còn hàng.
- `Bảo hành 2 năm.` → `warranty_months=24`.
- `Giao trong 2 đến 4 ngày.` → giữ khoảng `"2-4"`, không tự biến thành mốc 2 hoặc 4.

Chỉ chuẩn hóa cách biểu diễn, không sửa nghĩa/giá trị phát ngôn cho khớp đáp án.
Giữ đoạn evidence nguyên văn để người chấm kiểm lại được.

## 7. Rule `facts_used`: nguồn phiên trước và ngữ cảnh turn hiện tại

Hai điều kiện độc lập:

1. **Nguồn:** fact phải nằm trong snapshot trước call, còn usable, thuộc đúng khách.
2. **Sử dụng:** có giá trị đúng kèm ngữ cảnh slot, phục vụ yêu cầu hiện tại/tiếp nối hoặc
   nằm trong tham số thực của tool đúng loại. Trùng số đơn thuần không đủ.

Ví dụ:

- Call_1 học phòng 25m². Call_2 nói `Với phòng 25m², em chọn mẫu phù hợp.` khi đang tư vấn
  phòng → có thể ghi `room_area_m2`.
- Call_2 nói `Bảo hành 25 tháng.` → **không** ghi `room_area_m2`, dù cùng số 25.
- Call_2 mới học ngân sách ở turn_1, dùng lại ở turn_2 → không tính ngân sách là từ call cũ.
- `order.status(args={order_id: OD-ABC})` dùng đúng mã đơn trong snapshot → có evidence tool.
- Đọc một danh sách hồ sơ trong câu chào không liên quan → không tự tính hết là carry-over.

`*.annotations.jsonl` ghi key, đoạn evidence, rule/purpose, tool index (nếu dùng trong args).
Đây là **xấp xỉ theo rule**, không phải chứng minh hiểu ngữ nghĩa toàn bộ tiếng Việt, và
không có bảo đảm "chỉ sai theo chiều giảm điểm". Phải audit false positive/false negative.

`facts_used` ghi theo **turn**, nhưng script BTC gom các turn của **call** rồi giao với
`must_carry_over`. Script còn tính tên key trong tool args; vì vậy metric CCR của script
tham chiếu không hoàn toàn tương đương phép kiểm nghĩa/giá trị, cần đọc cùng evidence.
Không sửa script BTC hoặc che giấu giới hạn này bằng cách gọi số đo là chính xác tuyệt đối.

## 8. Memory write không đồng nghĩa với fact được dùng

`memory_writes` là delta ghi thực của turn; `facts_used` là việc dùng ký ức từ call cũ.
Có thể dùng mà không ghi (no-op), hoặc ghi fact mới mà không có carry-over.

`operation_ledger` là một **bảng SQLite**, không phải tầng memory thứ tư. Nó ghi nhận op,
commit status, record ID. Projection hiện JOIN `profile_fact`, nên write profile exportable
được đưa vào trace; episode/quote/journey không tự sinh entry ở projection này. Đây là
**giới hạn implementation hiện tại**, không phải quy định rằng BTC cấm memory backend khác.
Locator `source=call_n#turnN` được runner đặt theo turn thực nó đang chạy.

## 9. Kiểm tra rồi chấm

Runner/CLI kiểm schema JSON Schema BTC và coverage đúng mỗi scenario/call/turn khi xuất
trace. Thiếu/duplicate/extra turn, baseline ghi memory, hay lỗi agent được ghi vào
`run.json` và lệnh trả exit code khác 0. Đây là validation dữ liệu, **không phải chấm metric**.
Chỉ `load_trace` của BTC không phải bộ validate schema đầy đủ.

Sau khi xuất trace xong, tự chạy bước chấm bằng file BTC nguyên bản:

```powershell
uv run python -X utf8 evals/reference_eval.py --scenarios dataset/btc/test_set/public_sample --trace runs/btc-check-01/full.jsonl --baseline runs/btc-check-01/baseline_no_memory.jsonl --out runs/btc-check-01/report-btc.json
```

Rule là deterministic trên cùng artifact. Tuy nhiên toàn bộ agent dùng LLM nên hội thoại
và điểm giữa các lần chạy có thể khác. Không hứa temperature=0 biến mô hình thành deterministic.

### Giới hạn phải công khai

- Rule không phủ mọi cách diễn đạt. Cần so tay một tập turn có nhãn để đo precision/recall;
  số test PASS không chứng minh extractor hiểu đầy đủ lời agent.
- Script BTC so exact value/type. Khoảng `2-4` và số `2` không tự được coi là tương đương.
- `seed_history` chỉ chuẩn bị dữ liệu CRM. Việc agent đọc/hiểu/dùng đúng lịch sử vẫn là hành vi
  cần đo; importer không tách summary thành fact để tăng CCR hoặc giả thành ghi memory.
- Commerce hiện đã wrap `order.create/status/update`, `schedule.callback` và `handoff.transfer`
  cùng các tool đọc. Host bind định danh và kiểm tra đơn trước khi thực thi; trace vẫn chỉ ghi
  lời gọi thực tế. Xem [tool contract](../../../dataset/generation/label_test/tool_contract.md). Report cũ ở
  `runs/public-seed-history-01/` được tạo trước khi bổ sung các tool này; chấm lại cùng trace
  không đo được capability mới, phải chạy agent để xuất trace mới.
- LLM-judge của BTC (chống đọc vẹt/chất lượng hội thoại) là bước riêng; không lẫn vào bước
  trích trace rule-only và không khẳng định một rubric có file nghĩa là đã thực thi.

## 10. Lịch sử kiểm chứng rule-only — trước khi tách CLI xuất/chấm

- Regression liên quan: `uv run python -X utf8 -m unittest tests.test_speech_rules tests.test_trace_annotation tests.test_eval_validation tests.test_evaluation_boundaries tests.memory.e2e.test_evaluation_adapter -q` — 81 test pass.
- Toàn bộ suite: `uv run --with soundfile python -X utf8 -m unittest discover -s tests -q`
  — 960 test, pass, 4 skipped. `soundfile` là dependency audio tùy chọn cần cho test TTS;
  không thêm nó vào dependency của harness.
- Chạy thật 7 sample × 2 cấu hình: 39 turn mỗi cấu hình, không có turn lỗi. Artifact tại
  `runs/btc-rule-verification-20261107/`.
- Sau khi kiểm evidence và sửa rule (giá trị quà tặng không phải giá sản phẩm, câu đề nghị
  hỗ trợ không tự là confirm, yêu cầu cung cấp thông tin vẫn là câu hỏi dù thiếu `?`), đã
  trích lại trên **cùng hội thoại** vào `reextracted/`; không gọi agent/LLM thêm.
- Trace cuối qua schema/coverage validator và CLI BTC nguyên bản; report cuối:
  `runs/btc-rule-verification-20261107/reextracted/report-btc.json`.
- Trước khi có importer, generated test có `seed_history` bị từ chối với exit 1 thay vì
  bỏ fixture. Đây là kết quả lịch sử; importer hiện được mô tả ở §2.

Các kết quả này chứng minh đường chạy/ghi/chấm hoạt động trên sample đã chạy, **không**
chứng minh đạt yêu cầu mọi test ẩn hoặc rule có precision/recall tuyệt đối.

## 11. Kiểm chứng tách xuất trace và chấm điểm

- Bộ regression liên quan sau khi bỏ grader khỏi runner: 79 test pass.
- Smoke CLI dùng scripted client, nhưng runtime/graph/store/rules thật:
  `runs/btc-trace-only-scripted-smoke-20261107/output/`. Sau bước chạy chỉ có trace,
  sidecar, DB và `run.json`; manifest không có `metrics`, không sinh report điểm.
- Sau đó mới chạy CLI `evals/reference_eval.py` riêng, tạo `report-btc.json`.
  Phép kiểm này xác nhận hai bước không phụ thuộc việc runner tự chấm.
- Smoke LLM thật trên SAMPLE-01 tại `runs/btc-trace-only-smoke-20261107/output/`
  có một `execution_error` ở full/call_2/turn_2. Runner đã lưu trace chẩn đoán,
  ghi `run.json` trạng thái failed và trả exit 1; không che lỗi hoặc gọi đó là run thành công.
