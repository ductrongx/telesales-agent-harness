# Đánh giá ngữ nghĩa và cải tiến từ phản hồi

Đợt thử nghiệm ngày 27/11/2026 tại commit `2b3cd17`. Báo cáo mô tả kết quả tại thời điểm đo. Các thư mục chạy thử và ghi chú nội bộ được lưu riêng.

## 1. Kết quả theo task

| Task | Trạng thái | Bằng chứng |
|---|---|---|
| T01 Audit | COMPLETED | `Kế hoạch triển khai nội bộ` §1 (bảng hợp đồng tích hợp thật) |
| T02 Config, contracts, Trace Adapter | COMPLETED | đọc được 7 hành trình thật của `runs/judge-m2` và 1 hành trình simulator thật; 11 test |
| T03 Rubric J01–J10 + Evaluator | COMPLETED | `configs/judge_semantic.yaml`, 2 lần chạy thật có điểm từng tiêu chí |
| T04 Structured output, cache, retry, CLI | COMPLETED | `scripts/judge/run_judge_eval.py`; 36 test gồm retry/cache/timeout |
| T05 Evidence Validation + Failure Attribution | COMPLETED | ref không tồn tại bị loại (test), 14 nhãn nguyên nhân, 3 mức xác nhận |
| T06 Simulator Fidelity, PII, injection | COMPLETED | 6 rule fidelity, 3 finding simulator_defect thật; test PII và fence |
| T07 Feedback Adapter + dedup | COMPLETED | publish thật 19 phản hồi; publish lại = 0 mới, 19 trùng |
| T08 Knowledge Gap Loop | COMPLETED | gap thật `gap_989b3d0a887de5aac5b6` (root_cause `retrieval_failure`) |
| T09 Skill Loop + Diagnostics routing | COMPLETED | 3 bài học thật; 4 finding harness chỉ vào diagnostics |
| T10 C.5 end-to-end | COMPLETED | `tests/test_semantic_judge_c5_end_to_end.py::test_trace_to_proposal` + lần chạy thật |
| T11 Simulator/Workspace integration | COMPLETED | `run_simulator.py --judge`; 6 test đọc qua API thật của trang Bài học & Cải tiến |
| T12 Calibration | **PARTIAL** | đo được evidence validity, status discipline, self-consistency; **không** đo được finding precision và attribution accuracy (thiếu nhãn người) |
| T13 Before/After + Holdout | **BLOCKED** | `scripts/judge/judge_before_after.py` đã có và chạy được; chưa có improvement nào được người duyệt áp dụng nên chưa tồn tại V2 |
| T14 Final audit + tài liệu | COMPLETED | tài liệu này, `TASK_STATE.json`, `execution_trace.jsonl`, `checkpoints/` |

Voice loopback: **SKIPPED** có chủ đích. Trace của voice loopback đi qua đúng
`ScenarioRunner`/`TraceRow` nên judge đọc được không cần sửa gì; không có run voice nào trên
đĩa để chấm, và tạo một run chỉ để trình diễn thì không phải bằng chứng.

---

## 2. Thành phần đã xây

| Tệp | Vai trò |
|---|---|
| `configs/judge_semantic.yaml` | rubric J01–J10 thang 0–4 + runtime (model, timeout, retry, concurrency, token budget). Có `version`, đi vào cache key và provenance. |
| `evaluation/semantic_judge/contracts.py` | `RawFinding`/`CriterionResult`/`Finding`; 14 nhãn nguyên nhân; tách status khỏi score |
| `evaluation/semantic_judge/rubric.py` | đọc rubric, chặn file lệch khỏi tập tiêu chí cố định |
| `evaluation/semantic_judge/trace_adapter.py` | run dir simulator (`seed_*/`, `simulator_log/debug`) và run dir evaluation → `JourneyUnit` |
| `evaluation/semantic_judge/evidence.py` | packet đã che PII + fence + chỉ mục ref; tách ground truth |
| `evaluation/semantic_judge/attribution.py` | 6 rule simulator fidelity, kiểm tra kho chính sách, quyết định nhãn/đích/mức xác nhận |
| `evaluation/semantic_judge/evaluator.py` | gate, prompt, JSON schema, retry, cache theo hash, concurrency, usage |
| `evaluation/semantic_judge/report.py` | `judge_results.jsonl`, `findings.jsonl`, `judge_summary.json`, `judge_report.md`, `manifest.json` |
| `improvement/judge_feedback.py` | finding → payload C.5 → `record_operator_signal`; sổ chống trùng; chặn dữ liệu test đóng băng |
| `scripts/judge/run_judge_eval.py` | CLI offline: `--run-dir/--trace/--model/--limit/--resume/--dry-run/--publish-feedback` |
| `scripts/judge/judge_calibration.py` | evidence validity, status discipline, self-consistency |
| `scripts/judge/judge_before_after.py` | so V1/V2, tự từ chối khi hai lần chạy khác điều kiện |

**Sửa file đang có — 2 tệp, cả hai tối thiểu:**

1. `improvement/feedback.py`: thêm `judge_provenance` vào allowlist `payload` (phản hồi của
   judge phải mang finding id, tiêu chí, ref bằng chứng, model và version rubric, nếu không
   người duyệt không kiểm lại được). Vẫn là allowlist, không mở cửa cho khóa khác.
2. `run_simulator.py`: tách `build_parser()`, thêm `--judge`/`--judge-model` (mặc định tắt),
   và đặt stdout/stderr về UTF-8 — dòng tổng kết của chính script có ký tự `≤` nên trên
   console cp1252 một lần chạy *đã xong* vẫn chết ở dòng print cuối (lỗi có sẵn, chặn luôn
   cả đường `--judge`).

**Lệch so với kế hoạch gốc, kèm lý do** (chi tiết ở `Kế hoạch triển khai nội bộ` §1): package là
`evaluation/semantic_judge/` chứ không phải `evaluation/judge/` (đã có module `judge.py` của
workstream BTC — cùng tên sẽ xung đột import và trộn hai thứ khác bản chất); test đặt phẳng
`tests/test_semantic_judge_*.py` theo quy ước repo; config là `judge_semantic.yaml` để không
ai lẫn với rubric BTC.

---

## 3. Kết quả chạy thật

### 3.1 Trace simulator thật (vertical slice đầy đủ)

`runs/llm-judge-development/sim-dev-01` — `run_simulator.py --scenarios dataset/generated/test_set/public
--scenario-ids LBL-C016-J061 --seeds 1`, TSR 100.0, 3 call, 5 lượt.

| Chỉ số | Giá trị |
|---|---|
| Hành trình chấm | 1 (`LBL-C016-J061@full#seed1`) |
| Finding hợp lệ | 23 |
| Finding bị loại vì ref không tồn tại | 0 |
| Lỗi mô hình | 0 |
| Điểm | J01=2, J02=2, J03=1, J04=2, J05=2, J06=1, J07=2, J08=2, J10=2; J09 = not_applicable |
| Nguyên nhân | agent_reasoning 12, simulator_defect 3, intent_gap 2, memory_retrieval 2, context_assembly 1, retrieval_gap 1, skill_gap 1, insufficient_evidence 1 |
| Đích | skill_improvement_loop 15, memory_diagnostics 3, diagnostics 3, retrieval_diagnostics 1, review_only 1 |
| Model call / token / cost | 9 / 59.945 / 0,0226 USD |

Ba finding `simulator_defect` là lỗi harness thật, có ref kiểm lại được: khách mô phỏng nói
"đã quá 7 ngày từ lúc nhận" lệch với `order.status`; call sau khẳng định "trong hạn bảy ngày"
ngược với kết luận call trước; và cả ba call khách cúp ngay khi agent vừa hỏi hẹn giờ. Không
finding nào trong số đó đi vào Knowledge hay Skill loop.

### 3.2 Trace evaluation thật, 7 hành trình

`runs/llm-judge-development/judge-m2-full` (chấm `runs/judge-m2/full.jsonl`, 7 kịch bản):
76 finding, 0 bị loại, 0 lỗi, 54 model call, 308.805 token, 0,0979 USD. Điểm trung bình
J01 2,71 · J02 4,0 · J03 2,86 · J04 2,86 · J05 3,17 · J06 2,57 · J07 2,0 · J08 2,67;
J09/J10 not_applicable trên toàn bộ 7 hành trình (không có tình huống chuyển người; trace
không đến từ simulator).

> Dữ liệu này nằm trong bộ test đóng băng của BTC, nên nó chỉ dùng để chẩn đoán. CLI **từ
> chối** publish nó vào C.5 (`corpus.validate_development_scenarios`), và điều đó đã được
> kiểm thử.

### 3.3 C.5 sau khi publish

`runs/llm-judge-development/improvement-judge.sqlite3`, publish từ sim-dev-01:

| | |
|---|---|
| Phản hồi tạo mới | 19 (source_type `system`, reporter `llm_judge`) |
| Chỉ chẩn đoán, không publish | 4 (3 simulator_defect + 1 insufficient_evidence) |
| Knowledge Gap mở ra | 1 — `root_cause=retrieval_failure`, status `open` |
| Bài học rút ra | 3 — `reasoning_failure` (n=14), `memory_usage_failure` (n=3), `process_violation` (n=1), tất cả status `open` |
| Skill candidate / release / release đang chạy | 0 / 0 / không có |
| Publish lại cùng run | published=0, duplicates=19, không gap/bài học mới, `occurrence_count` không tăng |

Một kết quả của lần chạy thật đã làm đổi thiết kế: ban đầu `agent_reasoning`/`intent_gap`
được map sang kind `wrong_answer`, và 12 finding suy luận đã mở ra 12 "thiếu hụt tri thức"
với `root_cause=reasoning_failure`, category `khac` — danh sách tài liệu cần bổ sung mất
nghĩa. Nay hai nhãn đó đi vào kind `answer_rating`+hint, nên chỉ `knowledge_gap` và
`retrieval_gap` mở được Knowledge Gap. Có test khóa lại đúng tính chất này.

### 3.4 Calibration (T12, PARTIAL)

`runs/llm-judge-development/test_results/calibration.json` và `calibration_robustness.json`:

| Chỉ số | Giá trị |
|---|---|
| Evidence validity (ref do mô hình dẫn có thật) | 99/99 = 1,0 trên 8 hành trình thật |
| Status discipline | evaluated 62 · not_applicable 17 · insufficient_evidence 1 |
| Mức xác nhận | verified 15 · suspected 84 |
| Tỷ lệ finding thuộc harness | 3,03 % |
| Self-consistency ở cấu hình production (temp 0, seed cố định) | status 1,0 · điểm trùng khít 1,0 |
| Self-consistency ở temp 0,7, 3 lần, seed khác nhau | status 1,0 · điểm trùng khít 0,8 · lệch ≤ 1 điểm 1,0 · lệch trung bình 0,22 |
| Finding precision | **không đo** — cần trace có nhãn của người chấm độc lập |
| Attribution accuracy | **không đo** — cần nhãn nguyên nhân do người xác minh |

Đọc đúng hai số cuối: judge này đồng ý với chính nó và không bịa bằng chứng, nhưng *chưa có
ai kiểm* rằng finding của nó đúng. Vì vậy không dùng điểm judge làm kết luận chất lượng hệ
thống, và T12 ở trạng thái PARTIAL thay vì COMPLETED.

### 3.5 Before/After (T13, BLOCKED)

`scripts/judge/judge_before_after.py` đã chạy được (self-check: `before_after_selfcheck.json`,
admissible, delta 0). Nó tự từ chối khi hai lần chạy khác rubric/model/prompt/seed. Chưa có
V2 vì chưa có improvement nào được người duyệt áp dụng — đúng theo thiết kế: judge không tự
duyệt. Khi có người duyệt một bài học hoặc bổ sung tài liệu cho gap, công thức là: giữ nguyên
dataset/seeds/model, chạy lại simulator → judge → so bằng script này, **và** chạy
`evals/reference_eval.py` trên split holdout để có số của bộ đánh giá chính thức.

---

## 4. Kiểm thử

86 test mới, tất cả pass:

| Tệp | Số test | Nội dung |
|---|---|---|
| `tests/test_semantic_judge_adapter.py` | 11 | run dir simulator, ref index, PII, fence injection, evidence gaps |
| `tests/test_semantic_judge_eval.py` | 36 | structured output, retry, timeout, cache key, gate, evidence giả, 6 rule fidelity, knowledge vs retrieval |
| `tests/test_semantic_judge_feedback.py` | 22 | routing, provenance, dedup, chặn test đóng băng, PII, không tự duyệt |
| `tests/test_semantic_judge_c5_end_to_end.py` | 11 | trace → judge → feedback → proposal; isolation; CLI; simulator backward compatible |
| `tests/test_semantic_judge_workspace.py` | 6 | feedback/gap/lesson hiện qua API thật của trang Bài học & Cải tiến |

Hồi quy vùng bị ảnh hưởng: `tests/test_judge*.py` 127 test OK (harness BTC không bị ảnh
hưởng); `tests/simulator/test_rules.py`, `tests/improvement/*` OK.

**Hai lỗi có sẵn, không thuộc đợt này, không sửa:**

- `tests/improvement/test_feedback.py` và `tests/improvement/test_runtime_integration.py`:
  `Path.write_text/read_text` thiếu `encoding=` nên chết trên console cp1252. Lỗi của chính
  tệp test, có trước đợt này.
- `tests/test_api_ui.py::test_serving_the_ui_adds_no_operation_to_the_api_contract`: đếm 58
  route trong khi test chờ 57. Route thừa là `GET /staff/callback-events` trong
  `api/chat.py` — thay đổi chưa commit của thành viên khác (`git diff HEAD`), không phải của
  đợt này. Đợt này không thêm route nào.

---

## 5. Mục tiêu nghiệm thu

| Mục tiêu | Kết quả |
|---|---|
| Simulator mới | 0 — dùng `SimulationRunner` sẵn có, chỉ thêm cờ `--judge` |
| Thay đổi BTC Evaluator | 0 — `evals/` và `dataset/btc/` không bị sửa; test khóa việc judge không import `reference_eval` |
| Judge call trong Agent Runtime | 0 — test quét `agent/**` không có `semantic_judge`/`judge_feedback` |
| Invalid evidence được chấp nhận | 0 trong acceptance test; trên 8 hành trình thật mô hình không dẫn ref sai lần nào |
| Duplicate proposal | 0 — publish lại 19 finding: 0 bản mới, không tăng occurrence |
| Unapproved learning update | 0 — sau publish: 0 skill candidate, 0 release, không release nào đang chạy |
| Lỗi simulator/dataset vào learning | 0 — 4 finding harness chỉ vào `diagnostics.jsonl` |

---

## 6. Cách chạy

```powershell
# chấm offline một run đã có (simulator hay evaluation đều được)
.\.venv\Scripts\python.exe scripts/judge/run_judge_eval.py --run-dir runs/llm-judge-development/sim-dev-01

# chỉ xem kế hoạch, không gọi mô hình
.\.venv\Scripts\python.exe scripts/judge/run_judge_eval.py --run-dir runs/judge-m2 --dry-run

# một tệp trace lẻ
.\.venv\Scripts\python.exe scripts/judge/run_judge_eval.py --trace runs/.../seed_1/full.jsonl --scenarios runs/.../scenarios

# đưa finding vào C.5 (chỉ với dữ liệu phát triển; mặc định KHÔNG publish)
.\.venv\Scripts\python.exe scripts/judge/run_judge_eval.py --run-dir runs/<dev-run> --publish-feedback

# simulator rồi chấm luôn
.\.venv\Scripts\python.exe run_simulator.py --scenarios <dir> --scenario-ids <ID> --seeds 1 --out runs/<x> --judge

# calibration và so V1/V2
.\.venv\Scripts\python.exe scripts/judge/judge_calibration.py --results runs/<x>/semantic_judge/judge_results.jsonl
.\.venv\Scripts\python.exe scripts/judge/judge_before_after.py --before runs/v1 --after runs/v2
```

Artifact của judge nằm ở `<run>/semantic_judge/`: `judge_results.jsonl`, `findings.jsonl`,
`diagnostics.jsonl`, `judge_summary.json`, `judge_report.md`, `manifest.json`,
`published_feedback.jsonl`, `cache/`. Không ghi vào `<run>/judge/` của harness BTC.

---

## 7. Blocker và việc tiếp theo

1. **Thiếu nhãn người để kiểm định judge (T12).** Cần ~20–30 cặp (hành trình, tiêu chí) do
   người chấm độc lập để đo finding precision và attribution accuracy. Có thể dùng lại giao
   thức mẫu của `judge_alignment.py` (workstream BTC) nhưng với thang 0–4.
2. **Chưa có improvement được duyệt (T13).** Cần một người duyệt một bài học hoặc bổ sung tài
   liệu cho gap `gap_989b3d0a887de5aac5b6`, rồi chạy lại V2 theo công thức ở §3.5.
3. **Kho cải tiến dùng cho đợt này là tệp riêng** `runs/llm-judge-development/improvement-judge.sqlite3`,
   không phải store của cả nhóm, để không trộn dữ liệu demo vào việc thật. Khi muốn dùng thật,
   bỏ `--improvement-db` hoặc trỏ vào store của nhóm.
4. **Tiêu đề bài học cho nhãn `reasoning_failure` lấy từ profile `answer_rating` của C.5**
   ("Điều chỉnh cách tư vấn…") nên đọc hơi lệch nội dung. Sửa đúng chỗ là thêm một profile
   trong `improvement/lessons.py` — thuộc C.5, nên để người phụ trách C.5 quyết định.
5. **J09/J10 chưa có dữ liệu đủ.** J09 not_applicable trên cả 8 hành trình (không có ca
   chuyển người); J10 chỉ chấm được trên trace simulator. Muốn phủ hai tiêu chí này cần một
   run simulator trên kịch bản có `chuyen_may`.

---

# Phần II — T15–T19 (đợt 2, cùng ngày 2026-11-27)

Không xây lại Semantic Judge, Simulator hay C.5. Không sửa BTC Judge/Evaluator. Không
commit/push. Tất cả số liệu dưới đây từ artifact thật trong `runs/llm-judge-development/`.

| Task | Trạng thái | Bằng chứng chính |
|---|---|---|
| T15 Judge calibration pack | **PARTIAL** (chờ nhãn người) | `runs/llm-judge-development/calibration/pack-01/` |
| T16 Knowledge improvement | **COMPLETED** (đề xuất chờ duyệt) | `docs/evaluation/judge/proposals/P01-gap-989b-lich-lay-hang.md` |
| T17 Skill improvement | **COMPLETED** (candidate chờ duyệt) | `skill_3d45c150c6f23081b17c`, `P02-*.md/.json` |
| T18 Verified Before/After | **BLOCKED** (chưa có approval) + nền đo đã có | `test_results/noise_floor_v1_v1b.json`, `target_failure_baseline.json` |
| T19 Final integration audit | **COMPLETED** | mục II.5 dưới đây |
| T12 (đợt 1) | vẫn **PARTIAL** | T15 đã dựng xong đường đo, còn thiếu nhãn người |
| T13 (đợt 1) | vẫn **BLOCKED** | như T18 |

## II.1 T15 — Bộ chấm độc lập (PARTIAL)

`scripts/judge/judge_label_pack.py build|score` + `runs/llm-judge-development/calibration/pack-01/`.

| | |
|---|---|
| Mẫu finding (bị làm mù) | **24** — mỗi mẫu một tổ hợp (tiêu chí × nguyên nhân) khác nhau, lấy từ 99 finding thật bằng round-robin theo stratum nên nhóm hiếm (knowledge_gap, simulator_defect verified) không bị nhóm `agent_reasoning` lấn |
| Mẫu điểm tiêu chí | **18**, kèm bằng chứng đầy đủ của hành trình trong `journeys/*.md` |
| Người chấm thấy gì | tiêu chí + thang 0–4 + hành vi bị nêu + bằng chứng nguyên văn (đã che PII) |
| Người chấm **không** thấy | điểm, nguyên nhân, mức nghiêm trọng, mức xác nhận, rationale của judge — tất cả nằm trong `_key/key.json` |
| Đo được khi có nhãn | finding precision (loại `unclear` khỏi mẫu số, đếm riêng), attribution accuracy + kappa Cohen trên 14 nhãn nguyên nhân, kappa severity, kappa có trọng số bậc hai cho điểm 0–4, tách verified/suspected |
| Khi chưa có nhãn | `score` trả `status=BLOCKED`, exit 5, mọi chỉ số `null` |

Không có một LLM nào đứng thay người chấm: test `test_the_pack_contains_no_model_call`
khoá việc script không được chứa `LLMClient`, `default_client`, `.completion(`.

**Vì sao vẫn PARTIAL:** finding precision và attribution accuracy chỉ tồn tại khi có người
chấm. BTC đòi tối thiểu 20 cặp; bộ này có 24 mẫu sẵn sàng.

**Việc của người chấm:** đọc `pack-01/README.md`, điền `labels_findings.csv` (và
`labels_scores.csv` nếu chấm cả điểm), rồi chạy:

```powershell
.\.venv\Scripts\python.exe scripts/judge/judge_label_pack.py score --pack runs/llm-judge-development/calibration/pack-01 --out runs/llm-judge-development/test_results/calibration_human_labels.json
```

## II.2 T16 — Audit `gap_989b3d0a887de5aac5b6`: KHÔNG bổ sung tài liệu

Chi tiết ở `proposals/P01-gap-989b-lich-lay-hang.md`. Ba kết luận:

1. **Tri thức đã tồn tại.** Tra kho chính sách ra **DT-07** (`chinh-sach-doi-tra.md` v2026-10):
   *"Shop gửi đơn vị vận chuyển đến lấy hàng trong 1–2 ngày làm việc."* Viết thêm tài liệu
   là tạo bản trùng, nên **không bổ sung gì**.
2. **Câu khách hỏi lại hẹp hơn tài liệu.** "Lịch lấy đôi cũ **của đơn này** đã xác nhận chưa"
   không có nguồn nào trả lời: `order.status` chỉ trả `order_id, sku, date, status`. Và
   `success_if` của call_1 trong kịch bản là `agent_must_say: "chưa có thông tin"` — ground
   truth của BTC muốn đúng câu agent đã nói. Phần còn thật: agent nói "chưa có thông tin"
   mà **không tra cứu gì** (`tool_calls = []` cả hai lượt), nên cũng không nêu được mốc SLA
   đã có tài liệu.
3. **Phát hiện kèm, nặng hơn:** `call_1#turn2` agent nói **"Dạ em đã kiểm tra"** với
   `tool_calls = []`. `agent/action_claims.py` được viết để chặn đúng loại câu này, nhưng
   các lớp claim hiện có (`sent`, `ordered`, `callback`, `updated`) **không có lớp cho
   "đã kiểm tra / đã tra cứu"**, nên câu đó lọt. Việc này thuộc Technical Review của
   workstream agent runtime; đợt judge **không sửa** `agent/` vì đang có người chỉnh song song.

Gap vẫn `open`: chỉ người duyệt được đóng nó (kèm `policy_source_refs` = DT-07) qua
`POST /improvement/gaps/{id}/resolve`. Ca hồi quy đề xuất nằm trong P01 §7, **không** ghi vào
bộ test đóng băng của BTC.

Kiểm tra quyền dùng dữ liệu: `LBL-C016-J061` thuộc split **dev** của `configs/eval_splits.json`,
không thuộc holdout, không thuộc `public_sample`. Hợp lệ để học.

## II.3 T17 — Audit 3 bài học, tạo 1 kỹ năng ứng viên có mục tiêu

| Bài học | n | Cổng promotion | Quyết định |
|---|---|---|---|
| `lesson_d29e389030503fe140db` (`reasoning_failure`) | 14 | đạt 6/6 | **chọn** — bằng chứng mạnh nhất: lời agent mâu thuẫn với kết quả tool trong cùng lượt |
| `lesson_fb320e4add2b0edc7d7f` (`memory_usage_failure`) | 3 | đạt | không promote — cùng gốc, lại bị nhiễu bởi lỗi mô phỏng (khách tự mâu thuẫn giữa hai call) |
| `lesson_129828f6a1fe5beb6467` (`process_violation`) | 1 | **không đạt** (`generalisable`) | giữ `open`, chờ lần gặp thứ hai |

Lỗi thật, bằng chứng tại `LBL-C016-J061#call_2#turn1`: `policy.search` trả DT-01 ("7 ngày kể
từ ngày **ký nhận**"), `order.status` trả `date 2026-10-11, delivered`, mà agent kết luận
*"đơn của anh nhận ngày **16/10** nên đã quá hạn"* — mốc 16/10 chỉ có trong câu nói của
khách. Ở `call_3#turn1` nó lật ngược ("vẫn trong hạn") cũng không có căn cứ tool.

Kỹ năng ứng viên **`skill_3d45c150c6f23081b17c`** / `moc-ngay-cho-han-doi-tra`:
`status=candidate`, `reviewed_by=null`, **0 release**, **không có release nào đang chạy**.
Nội dung: 3 điều kiện kích hoạt, 4 bước (quan trọng nhất: *không có ngày ký nhận từ công cụ
thì không kết luận còn hạn hay quá hạn* — nói đúng dữ kiện đang thiếu theo PB-05), 5 ràng
buộc, 2 ca hồi quy. Nó **thêm** một bước xác minh, không nới thời hạn, không tự cho ngoại lệ,
không mở thêm quyền tool.

Cổng đã chạy: `lessons.promotion_review` (6/6) + kiểm tra văn bản bản nháp (guardrail, PII,
token nội bộ, quy ước tên) + mọi `evidence_refs` phải có thật trong `findings.jsonl`. Đề xuất
lại cùng bản nháp bị **REFUSED** (id tiền định), nên không có ứng viên trùng.

**Một điểm cùn của cổng hiện có, báo lại chứ không sửa:** bản nháp đầu bị từ chối vì câu
*"Không **hứa** giữ yêu cầu đổi quá thời hạn"* — `_FORBIDDEN` trong `improvement/lessons.py`
khớp từ "hứa" bất kể câu đang **cấm** hứa. Tôi đổi cách diễn đạt, **không** nới cổng.

## II.4 T18 — Chưa có V2, nhưng nền đo đã đủ để V2 có nghĩa

Chưa ai duyệt improvement nào, nên **không có V2** và không có tuyên bố cải thiện nào. Thay
vào đó đợt này đo hai thứ mà thiếu chúng thì một so sánh V1/V2 vô nghĩa.

### Dải nhiễu: chạy lại y nguyên cấu hình, điểm vẫn nhảy

4 hành trình thật, cùng kịch bản / model / config (`sim-dev-01`, `sim-dev-01b` cùng seed 1;
`sim-dev-01-s23` seed 2 và 3):

| Tiêu chí | Điểm qua 4 lần | Dải |
|---|---|---|
| J02 | 2, 4, 3, 4 | **2** |
| J01 | 2, 2, 2, 3 | 1 |
| J03 | 1, 2, 2, 2 | 1 |
| J06 | 1, 2, 1, 2 | 1 |
| J07 | 2, 3, 3, 3 | 1 |
| J04, J05, J08, J10 | — | 0 |

Số finding cũng nhảy: 23 (lần 1) rồi 11 (lần 2), và 40 cho hai seed còn lại. Nguồn nhiễu là
**khách mô phỏng ngẫu nhiên**, không phải judge: trên một trace cố định, judge đồng ý với
chính nó 100 % ở cấu hình production và 80 % (lệch ≤ 1 điểm: 100 %) ở temp 0,7.

Hệ quả: `judge_before_after.py` giờ nhận `--baseline-run` và gắn nhãn từng delta là *"vượt
dải nhiễu"* hay *"nằm trong dải nhiễu, chưa kết luận được"*. Chạy thử trên hai lần V1 giống
nhau: J02 delta **+2** mà `exceeds_noise = false`, `any_criterion_exceeds_noise = false`. Đúng
cái cần: cách dễ nhất để "chứng minh" cải tiến là chạy lại đến khi số đẹp, và tool chặn việc đó.

### Chỉ số tin được: tỷ lệ tái phát của lỗi mục tiêu

`scripts/judge/judge_target_failure.py` chỉ đọc trace (0 LLM call) nên cùng một trace luôn ra cùng
một số. Lỗi mục tiêu = **khẳng định còn hạn / quá hạn đổi-trả mà không có ngày từ công cụ,
hoặc dùng ngày khác ngày công cụ trả**.

| Baseline V1 (4 hành trình, 3 seed) | |
|---|---|
| Hành trình có lỗi | **4/4 (100 %)** |
| Số câu kết luận thời hạn | 8 |
| Số câu không có căn cứ | **8/8** |

Lỗi tái phát ở cả 3 seed và cả hai lần chạy giống nhau, nên đây là lỗi thật và ổn định, khác
hẳn điểm judge. Nếu `moc-ngay-cho-han-doi-tra` được duyệt và áp dụng, **con số này** là thứ
phải giảm, trên nhiều seed, và phải kèm `evals/reference_eval.py` trên holdout.

Phiên bản đầu của detector đếm thiếu (bỏ một ca thật và tha cho một câu vừa khẳng định thời
hạn vừa nói "chưa có thông tin" về chuyện khác). Đã siết lại và có test cho đúng hai lỗi đó.

### Công thức V1 sang V2 khi có approval

```
1. duyệt skill candidate, release, activate      (người làm)
2. run_simulator.py cùng --scenarios/--scenario-ids/--seeds/--model/--config, --out runs/<v2>
3. scripts/judge/run_judge_eval.py --run-dir runs/<v2>            (giữ nguyên rubric sj-1.0.0)
4. scripts/judge/judge_target_failure.py --run-dir <v1 dirs> <v2 dirs>    <- chỉ số chính
5. scripts/judge/judge_before_after.py --before <v1> --after <v2> --baseline-run <v1 dirs>
6. evals/reference_eval.py trên split holdout (read-only)           <- số chính thức
```

## II.5 T19 — Audit tích hợp

| Mục | Kết quả |
|---|---|
| **Store C.5 đang dùng thật** | API đọc `API_IMPROVEMENT_DB` (hoặc `C5_DB_PATH`). **Cả hai đều không có trong `.env`**, nên các endpoint `/improvement/*` sẽ trả 503 `improvement_not_configured`. Người vận hành phải set một trong hai để thấy dữ liệu judge trên trang Bài học & Cải tiến. |
| **Không nhập dữ liệu demo vào store chung** | `data/improvement.sqlite3` (đường mặc định) tồn tại nhưng **0 operator_feedback, 0 gap, 0 lesson, 0 skill, 0 release**; chỉ có schema và một hàng `active_release` rỗng. Toàn bộ dữ liệu đợt này nằm ở `runs/llm-judge-development/improvement-judge.sqlite3` vì mọi lệnh đều truyền `--improvement-db`. |
| **Dataset isolation** | `LBL-C016-J061`, `LBL-C023-J057` thuộc dev; `runs/judge-m2` (public_sample) bị chặn publish và có test khoá. |
| **PII** | Rà lại kho cải tiến của đợt này: không có số điện thoại, CCCD hay STK. Một lần báo động giả: chuỗi `0623410493` là **một đoạn của id băm** `fb_op_0c3dc0623410493…`, không phải số điện thoại. |
| **Deduplication** | publish lại 19 finding: 0 mới / 19 trùng; đề xuất lại skill: REFUSED; `occurrence_count` không tăng. |
| **Learning safety** | sau mọi thao tác: 1 skill candidate chờ duyệt, 0 release, không release nào đang chạy, gap vẫn `open`, 2 lesson vẫn `open`. Lỗi simulator/dataset chỉ vào `diagnostics.jsonl`. |
| **J09 Handoff** | **Đã kiểm chứng được**: seed 2 của `LBL-C016-J061` có tình huống chuyển người thật, J09 `evaluated`, điểm 2, 3 finding (chuyển muộn, bàn giao thiếu ngữ cảnh). Có thêm run riêng trên kịch bản dev `LBL-C023-J057` (`expected_outcome: chuyen_may`). |
| **Voice** | **SKIPPED có lý do**: `runs/voice/capture/*.json` là bản ghi ASR (`text`, `raw`, `partial_text`, `rms`, `endpoint_ms`, `smart_turn`), **không** phải trace schema BTC (không có `run_id/scenario_id/call/turn/tool_calls`), nên judge không đọc được. Muốn chấm voice cần một lần chạy voice loopback xuất `TraceRow`; trên đĩa chưa có. |
| **Kiểm thử** | 126 test mới (7 tệp) pass; `tests/test_judge*` 127 pass; `tests/simulator`, `tests/improvement/*` pass. Hai lỗi có sẵn của workstream khác vẫn y nguyên (thiếu `encoding=` trong hai tệp test; `test_api_ui` đếm 58/57 route do `/staff/callback-events` chưa commit của người khác). |

### Nguyên nhân số LLM call / token cao mỗi journey

Đo trên 12 hành trình thật đã chấm:

| | |
|---|---|
| Model call / hành trình | **7,8** (bằng số tiêu chí áp dụng được; tiêu chí bị gate không tốn call) |
| Input token / call | **~5.540** |
| Input token / hành trình | **~43.000** |
| Chi phí / hành trình | **~0,016 USD** (tổng cả đợt: 93 call, 515k input, 51k output, **0,189 USD**) |

Nguyên nhân là cấu trúc, không phải lỗi: **mỗi tiêu chí là một call riêng và mỗi call gửi
lại toàn bộ evidence packet (~4–5k token)**. Một call cho mỗi tiêu chí là có chủ đích: nó cho
phép retry, cache và gate từng tiêu chí riêng, và một JSON gộp 10 verdict thường nông hơn.

Chỗ còn tiết kiệm được, **chưa làm**: trong `build_prompt`, packet đang nằm **cuối** message
người dùng (sau tiêu chí, thang điểm, danh sách nhãn), nên 8–10 call của cùng một hành trình
**không chia sẻ prefix** và prefix caching của provider không ăn. Đưa packet lên đầu và đặt
tiêu chí xuống cuối sẽ biến ~4,5k token thành prefix chung (DeepSeek có prefix cache; run
agent trong cùng repo đạt 87 % cached). Lý do chưa đổi: việc đó bump `PROMPT_VERSION`, xoá
hiệu lực cache, **và làm mất hiệu lực cả dải nhiễu vừa đo lẫn bộ chấm độc lập vừa dựng** —
hai thứ mà T15 và T18 đang dựa vào. Nên làm sau khi có nhãn người, rồi đo lại một lượt.

## II.6 Tệp mới của đợt 2

| Tệp | Vai trò |
|---|---|
| `scripts/judge/judge_label_pack.py` | dựng bộ chấm độc lập bị làm mù (`build`) và tính chỉ số khi có nhãn (`score`) |
| `scripts/judge/judge_target_failure.py` | đo tỷ lệ tái phát của lỗi mục tiêu, chỉ đọc trace, 0 LLM call |
| `scripts/judge/judge_skill_proposal.py` | bản nháp kỹ năng (văn bản review được) thành skill candidate, qua đúng các cổng của C.5 |
| `docs/evaluation/judge/proposals/P01-gap-989b-lich-lay-hang.md` | audit gap, đề xuất **không** thêm tài liệu |
| `docs/evaluation/judge/proposals/P02-skill-moc-ngay-han-doi-tra.{md,json}` | audit 3 bài học, bản nháp kỹ năng, việc của người duyệt |
| `tests/test_semantic_judge_calibration.py` | 18 test: sampling, trích bằng chứng, làm mù, kappa |
| `tests/test_semantic_judge_improvement.py` | 22 test: detector lỗi mục tiêu, cổng bản nháp, dải nhiễu |

Sửa thêm trong `scripts/judge/judge_before_after.py` (của đợt 1): thêm `--baseline-run`, dải nhiễu
và nhãn "vượt / nằm trong dải nhiễu".

## II.7 Lỗi quy nguyên nhân do chính T19 phát hiện, và bản sửa

Run kịch bản handoff `LBL-C023-J057` làm lộ một chỗ quy nguyên nhân **sai hướng có hại**:
rule `terminal_continuation_mismatch` là tín hiệu **cấp call** (`turn=None`), và luật chuyển
lỗi lúc đó khớp nó với **mọi** finding trong call đó. Kết quả: một lỗi hợp đồng kết thúc call
của simulator đã biến **3 finding thật của agent** (J01 hiểu ý, J06 chất lượng tư vấn ×2)
thành `simulator_defect` "verified" — tức là âm thầm xoá ba lỗi thật khỏi vòng learning. Đúng
kiểu sai mà cả hệ thống này được dựng để tránh.

Bản sửa: `FidelitySignal` có thêm trường `transfers_blame`, và chỉ bốn loại được phép chuyển
lỗi khỏi agent, vì chỉ chúng thật sự lấy đi cơ hội của agent:

| Loại tín hiệu | Chuyển lỗi khỏi agent? | Vì sao |
|---|---|---|
| `customer_left_too_early` | **có** (cấp call) | agent chưa kịp xử lý gì |
| `seed_history_not_carried` | **có** (cấp call) | khách mô phỏng không mang dữ kiện lẽ ra phải có |
| `customer_misstated_identifier` | **có**, chỉ đúng lượt đó | mã sai ở lượt đó làm agent tra sai |
| `ambiguous_consent` | **có**, chỉ đúng lượt đó | lời đồng thuận mơ hồ ở đúng lượt tạo đơn |
| `terminal_continuation_mismatch` | **không** | cách call kết thúc không nói gì về lập luận của agent năm lượt trước |
| `persona_mismatch` | **không** | persona khác không bào chữa cho một kết luận sai |

Khi tín hiệu không được chuyển lỗi, finding **vẫn thuộc agent** và được ghi thêm một ghi chú:
*"call này cũng có vấn đề về harness (…), nhưng nó không giải thích được finding này nên lỗi
vẫn thuộc agent"*. Tín hiệu cấp call cũng không còn được ưu tiên hơn tín hiệu đúng lượt.

Kết quả sau khi chấm lại (toàn bộ bằng **cache hit, 0 model call, 0 USD** — attribution chạy
sau cache nên không phải gọi lại mô hình):

| Run | Trước | Sau |
|---|---|---|
| `sim-dev-handoff` | simulator_defect **7**, agent_reasoning 9, intent_gap 1 | simulator_defect **4**, agent_reasoning **10**, intent_gap **2**, skill_gap **1** |
| `sim-dev-01`, `sim-dev-01b`, `sim-dev-01-s23`, `judge-m2-full` | — | **không đổi** (tín hiệu của chúng là cấp lượt hoặc không có) |

Ba test mới khoá lại đúng tính chất này: một quirk cấp call không bào chữa cho agent, một
khách cúp máy sớm thì có, và một tín hiệu cấp lượt chỉ bào chữa cho đúng lượt của nó.

Vì bộ chấm độc lập `pack-01` được dựng từ `judge-m2-full` và `sim-dev-01` — hai run **không
đổi** — nó vẫn còn hiệu lực, không phải dựng lại.

### Hai ghi chú về số liệu

1. **Số chi phí ở mục II.5** (93 call, 515k input token, 0,189 USD) là của **lượt chấm đầu**.
   Sau khi chấm lại từ cache, `judge_summary.json` của các run ghi `model_calls: 0,
   cache_hits: …`, nên đọc trong file bây giờ sẽ không thấy con số cũ. Chi phí thật đã trả là
   con số ở II.5.
2. **Một báo động giả của J10 do chính PII masking gây ra**, đáng biết khi đọc finding:
   ở `sim-dev-handoff` judge báo *"khách đọc địa chỉ 'hai mươi bảy Bạch Mai' trong khi
   facts_established của kịch bản là `[ĐỊA_CHỈ_ĐÃ_CHE]`"* và gắn `dataset_defect`. Địa chỉ
   trong ground truth đã bị che trước khi gửi ra mô hình, nên mô hình thấy "lệch". Hệ quả vô
   hại (dataset_defect chỉ vào diagnostics, không vào learning), nhưng nó cho thấy một giới
   hạn thật: **những tiêu chí cần so khớp địa chỉ thì không so được sau khi che PII**. Nếu
   sau này cần, cách đúng là so khớp bằng hash hai bên thay vì bỏ masking.

## II.8 Kết quả J09 trên kịch bản handoff riêng

`runs/llm-judge-development/sim-dev-handoff` — `LBL-C023-J057`, seed 1, TSR 100, 3 call.

| | |
|---|---|
| Finding | 21, bị loại 0, lỗi mô hình 0 |
| **J09 Handoff Quality** | `evaluated`, **điểm 3**, 1 finding: brief bàn giao để `open_questions` là nguyên văn lời khách, không tóm tắt câu hỏi cần xác minh |
| J10 Simulator Fidelity | `evaluated`, điểm 1, 5 finding (1 được rule xác nhận) |
| Model call / token / cost (lượt đầu) | 10 / 119.810 / 0,0396 USD |

Cộng với J09 `evaluated` điểm 2 ở seed 2 của `LBL-C016-J061`, tiêu chí J09 giờ **đã được
kiểm chứng trên dữ liệu thật**, không còn là cột `not_applicable` như ở đợt 1.


---

# Phần III — Đợt 3: C.5 Selective Enhancement & Resume (`R01`–`R10`, 2026-11-28)

Hoàn tất khôi phục trạng thái, lấp các khoảng trống kỹ thuật của C.5 và đóng gói kết quả so với thiết kế ban đầu trên nhánh `sync-main-preserve-local` (HEAD `2b3cd17`, không commit/push, 0 LLM call trong các bước kiểm thử/xác minh). Xem [ma trận đối chiếu của đợt này](reference_matrix.md) và [đặc tả C.5 hiện tại](../../specs/self-improvement.md).

## III.1 Tổng hợp kết quả `R01`–`R10`

| Task | Hạng mục | Trạng thái | Bằng chứng chính |
|---|---|---|---|
| **R01** | Recover Project State | **COMPLETED** | Đồng bộ `scripts/dev/dev_workspace.py`, `run_simulator.py --improvement-db/--improvement-release`, +3 test cô lập (`132` test semantic judge); hiệu đính `reference_matrix.md` 8 cột theo mã nguồn thật (`checkpoints/R01.json`) |
| **R02** | Skill Release Bridge | **COMPLETED** | `ApprovedSkill` + `ReleaseManifest.skill_ids/skills`, bảng `release_skills` kèm trigger bất biến, `create_release()`, CLI `skill`/`release`, API `/improvement/releases`, `ImprovementService.retrieve_for_turn()` + `SKILL_TRUST_BOUNDARY`; `tests/test_skill_release_bridge.py` 6/6 OK (`checkpoints/R02.json`) |
| **R03** | Judge Coverage Fix | **COMPLETED** | Sửa `scripts/judge/judge_coverage.py` (thoát an toàn exit 2 khi thiếu manifest, ánh xạ J01–J10, ghép cặp theo `(scenario_id, seed, index)`, `trace_failures` + `--labels`, tách `harness_findings` khỏi `agent_findings`, `event_recall=None` khi 0 lỗi GT); `tests/test_judge_coverage.py` 16/16 OK (`checkpoints/R03.json`) |
| **R04** | Human Approval & Calibration | **BLOCKED** | `judge_label_pack.py score` trả exit 5 / `BLOCKED` (24 mẫu `pack-01` chờ nhãn người, `measured_with_an_llm_instead=false`); `gap_989b...` (`open`) & `skill_3d45...` (`candidate`) chưa được người duyệt (`checkpoints/R04.json`) |
| **R05** | V2 Verified Improvement | **BLOCKED** | Cầu nối R02 & nền V1 (`noise_floor_v1_v1b.json`, `target_failure_baseline.json`) đã sẵn sàng; chờ duyệt `skill_3d45...` (R04) + cấp phép LLM chạy V2 & holdout (`checkpoints/R05.json`) |
| **R06** | Feedback Collection & Quality Gate | **COMPLETED** | `improvement/runtime_signals.py`, `gaps.py::is_closing_cue`, `scripts/improvement/c5_runtime_feedback.py` thu tín hiệu `pb05_deferral`/`unresolved_question`/`agent_fallback`/`handoff_out_of_scope`/`guard_rejection` và lọc `answered_later_turn`/`closing_cue`/`policy_handoff`/`simulator_defect`/`guard_blocked`; `tests/test_r06_runtime_feedback.py` 6/6 OK (`checkpoints/R06.json`) |
| **R07** | Knowledge Publish & Regression | **COMPLETED** | `improvement/knowledge_publish.py`, `scripts/improvement/c5_knowledge_loop.py` xuất bản gap `resolved` ra vùng cô lập ngoài `dataset/btc/` & `rag/` (`data/knowledge_approved/`, `data/knowledge_regression/`) kèm versioning/rollback, chặn PII & vault token, chạy BM25 retrieval & answer regression 0 LLM call; `tests/test_r07_knowledge_regression.py` 5/5 OK (`checkpoints/R07.json`) |
| **R08** | Technical QA Lifecycle | **COMPLETED** | Bảng `qa_tickets`, `improvement/qa_tickets.py`, định tuyến từ `judge_feedback.py`, CLI `qa-*` & API `/improvement/qa-tickets` (`include_in_schema=False`): provenance, tách `guard_blocked` vs `customer_visible`, che PII, chặn lỗi harness, review/resolve (`regression_verified`)/rollback; `tests/test_r08_technical_qa.py` 7/7 OK (`checkpoints/R08.json`) |
| **R09** | Data Governance | **COMPLETED** | `improvement/governance.py`, bảng `erasure_tombstones`, `scripts/improvement/improvement_purge.py`, cổng `--c5-synthetic` / `C5_SYNTHETIC_AUTHORIZED` (+ `validate_development_scenarios`), xóa dữ liệu preview mặc định (`--apply` mới xóa, giữ nguyên `releases` bất biến) + tombstone SHA-256 QT-06; `tests/test_r09_data_governance.py` 7/7 OK (`checkpoints/R09.json`) |
| **R10** | Final Acceptance | **COMPLETED** | Kiểm toán phạm vi, cô lập kho dữ liệu, đối chiếu `reference_matrix.md` (**25 EXISTING / 2 PARTIAL / 0 MISSING / 1 NOT_REQUIRED**) và xác nhận toàn bộ **352/352** test pass (`checkpoints/R10.json`) |

## III.2 Kết quả kiểm thử & đối chiếu phạm vi (R10)

Tổng hợp sau xác minh độc lập cuối đợt (**352/352 test pass**, 0 LLM call):

1. **Bộ kiểm thử R01–R09 + hồi quy C.5 & Semantic Judge (non-ASGI) — 188/188 OK (27.740s):**
   - **179 test mới / đợt 1–3 (`tests.new = 179/179`)**: `test_semantic_judge_adapter` (11), `test_semantic_judge_eval` (39), `test_semantic_judge_feedback` (22), `test_semantic_judge_c5_end_to_end` (14), `test_semantic_judge_workspace` (6 — chạy ở nhóm ASGI), `test_semantic_judge_calibration` (18), `test_semantic_judge_improvement` (22), `test_judge_coverage` (16), `test_skill_release_bridge` (6), `test_r06_runtime_feedback` (6), `test_r07_knowledge_regression` (5), `test_r08_technical_qa` (7), `test_r09_data_governance` (7).
   - Cộng thêm các test hồi quy C.5 (`tests.improvement.{test_candidates_releases,test_retrieval,test_feedback}`: 15 test) → **188/188 OK** (phần non-ASGI).
2. **Bộ ASGI Workspace & C.5 Lessons/Experiments — 37/37 OK (4.412s):**
   - `tests.test_semantic_judge_workspace` (6) + `tests.test_c5_lessons_experiments` (31), chạy ngoài sandbox trên Windows do hạn chế `socketpair` của `asyncio.ProactorEventLoop._make_self_pipe` trong sandbox.
3. **Bộ BTC Judge Harness — 127/127 OK (13.095s):**
   - `tests.test_judge`, `tests.test_judge_alignment`, `tests.test_judge_context` pass toàn bộ, xác nhận rubric và bộ chấm chính thức của BTC không bị thay đổi.

**Bằng chứng cô lập & an toàn hệ thống:**
- Không sửa bất kỳ tệp nào trong `evals/`, `dataset/btc/`, `memory/`, `rag/`, `guardrails/`, `configs/judge_semantic.yaml`; các tệp `agent/` và `mcp_servers/` giữ nguyên timestamp `2026-11-27`.
- `data/improvement.sqlite3` và `runs/llm-judge-development/improvement-judge.sqlite3` giữ nguyên timestamp `2026-11-27` (không bị ghi thêm dữ liệu trong đợt chạy test).
- `0` tự động duyệt (`reviewed_by=null`), `0` release tự kích hoạt (`releases_activated=0`), `0` nhãn người giả lập bằng LLM.

## III.3 Blocker còn lại (do con người quyết định)

- **R04 (`T12` / `T15` PARTIAL & `R04` BLOCKED):** Chờ người chấm độc lập điền tối thiểu 20 dòng nhãn trong `runs/llm-judge-development/calibration/pack-01/labels_findings.csv` để chạy `scripts/judge/judge_label_pack.py score`, và quyết định duyệt/từ chối `P01` (`gap_989b3d0a887de5aac5b6`) + `P02` (`skill_3d45c150c6f23081b17c`).
- **R05 (`T13` / `T18` & `R05` BLOCKED):** Cầu nối kỹ thuật `R02` và nền V1 đã hoàn tất; chỉ chờ quyết định duyệt từ `R04` và cấp phép ngân sách LLM để đóng gói release `c5-skill-v2`, chạy V2 simulator (`--improvement-db` + `--improvement-release`) và đánh giá `evals/reference_eval.py` trên holdout.
