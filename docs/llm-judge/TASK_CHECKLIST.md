# Task checklist

Cập nhật 2026-11-28T05:23:55Z · HEAD `2b3cd17` · bằng chứng chi tiết ở `FINAL_REPORT.md` và `reference_matrix.md`.

## Đợt 1 & Đợt 2 (T01–T19 — bảo toàn nguyên trạng)

| Task | Việc | Depends | Trạng thái | Bằng chứng chính |
|---|---|---|---|---|
| T01 | Audit repository, Simulator, Trace, C.5 và LLM Client | — | **COMPLETED** | `docs/llm-judge/IMPLEMENTATION_PLAN.md#1` |
| T02 | Judge configuration, contracts và Trace Adapter | T01 | **COMPLETED** | `tests/test_semantic_judge_adapter.py (11 test)` |
| T03 | Rubric J01–J10 và Judge Evaluator | T02 | **COMPLETED** | `configs/judge_semantic.yaml` |
| T04 | Structured output, cache, retry và CLI | T03 | **COMPLETED** | `scripts/run_judge_eval.py` |
| T05 | Evidence Validation và Failure Attribution | T03 | **COMPLETED** | `tests/test_semantic_judge_eval.py::EvidenceValidationTests` |
| T06 | Simulator Fidelity, PII và injection protection | T05 | **COMPLETED** | `tests/test_semantic_judge_eval.py::FidelityTests` |
| T07 | Judge Feedback Adapter và deduplication | T05 | **COMPLETED** | `src/ecommerce_callcenter_agent/improvement/judge_feedback.py` |
| T08 | Knowledge Gap Loop integration | T07 | **COMPLETED** | `gap_989b3d0a887de5aac5b6 trong runs/llm-judge-development/improvement-judge.sqlite3` |
| T09 | Skill Improvement Loop và Diagnostics routing | T07 | **COMPLETED** | `3 lesson thật (reasoning_failure n=14, memory_usage_failure n=3, process_violation n=1)` |
| T10 | C.5 end-to-end integration test | T08, T09 | **COMPLETED** | `tests/test_semantic_judge_c5_end_to_end.py::VerticalSliceTests::test_trace_to_proposal` |
| T11 | Optional Simulator, Voice và Workspace integration | T10 | **COMPLETED** | `run_simulator.py --judge` |
| T12 | Judge calibration | T10 | **PARTIAL** | `runs/llm-judge-development/test_results/calibration.json` |
| T13 | Before/After và Holdout Regression | T12 | **BLOCKED** | `scripts/judge_before_after.py` |
| T14 | Final audit, benchmark và documentation | T11, T12 | **COMPLETED** | `docs/llm-judge/FINAL_REPORT.md` |
| T15 | Judge calibration pack (nhãn người chấm độc lập) | T12 | **PARTIAL** | `runs/llm-judge-development/calibration/pack-01/ (24 mẫu bị làm mù, 18 mẫu điểm)` |
| T16 | Knowledge improvement cho gap_989b3d0a887de5aac5b6 | T08 | **COMPLETED** | `docs/llm-judge/proposals/P01-gap-989b-lich-lay-hang.md` |
| T17 | Skill improvement từ 3 lesson | T09 | **COMPLETED** | `skill_3d45c150c6f23081b17c (status=candidate, 0 release, không release nào đang chạy)` |
| T18 | Verified Before/After + Holdout | T17 | **BLOCKED** | `runs/llm-judge-development/test_results/noise_floor_v1_v1b.json` |
| T19 | Final integration audit | T15, T16, T17, T18 | **COMPLETED** | `docs/llm-judge/FINAL_REPORT.md mục II.5-II.8` |

## Thay đổi cuối 2026-11-27 được đồng bộ lại (ghi nhận tại R01)

- **Workspace cô lập (`scripts/dev_workspace.py`)** — mở FastAPI Workspace trỏ tới `runs/llm-judge-development/improvement-judge.sqlite3` và `runs/llm-judge-development/workspace/{chat.sqlite3,memory}` qua biến môi trường tiến trình, không sửa `.env` và không đụng `data/improvement.sqlite3`.
- **Simulator nối C.5 (`run_simulator.py`)** — thêm cờ `--improvement-db` và `--improvement-release` truyền `ImprovementService` vào `RunConfig` (mặc định tắt; fail-closed nếu store chưa có release active/pinned).
- **Kiểm thử cô lập (`tests/test_semantic_judge_c5_end_to_end.py`)** — thêm 3 test cô lập cho `--improvement-db`/`--improvement-release` và chặn chạy nhầm baseline khi chưa active release (nâng tệp lên 14 test, tổng bộ `test_semantic_judge_*` lên 132 test pass).
- **Bản nháp trước khi hết quota** — `scripts/judge_coverage.py` + `tests/test_judge_coverage.py` (còn 2 test lỗi và coi mọi `success_if` là lỗi; số liệu nháp bị huỷ bỏ, chuyển sang sửa ở **R03**) và `docs/llm-judge/reference_matrix.md` (đã đối chiếu lại mã nguồn thật ở **R01**).

## Đợt 3 — Khôi phục & Hoàn thiện C.5 / Judge (R01–R10)

| Task | Việc | Depends | Trạng thái | Bằng chứng / Ghi chú chính |
|---|---|---|---|---|
| R01 | Recover Project State | — | **COMPLETED** | `docs/llm-judge/{TASK_STATE.json,TASK_CHECKLIST.md,reference_matrix.md}`, `runs/llm-judge-development/checkpoints/R01.json` |
| R02 | Skill Release Bridge | — | **COMPLETED** | `improvement/{models,store,lessons,service,cli}.py`, `api/improvement.py`, `tests/test_skill_release_bridge.py (6 test; 70/70 suite OK)`, `checkpoints/R02.json` |
| R03 | Judge Coverage Fix | — | **COMPLETED** | `scripts/judge_coverage.py`, `tests/test_judge_coverage.py (16 test)`, `runs/llm-judge-development/checkpoints/R03.json` |
| R04 | Human Approval & Calibration | R02, R03 | **BLOCKED** | `test_results/calibration_human_labels.json` (exit 5 / `BLOCKED`, 24 mẫu chờ nhãn người); `gap_989b...` (`open`) & `skill_3d45...` (`candidate`) chưa được người duyệt (`checkpoints/R04.json`) |
| R05 | V2 Verified Improvement | R02, R04 | **BLOCKED** | Cầu nối kỹ thuật R02 và nền V1 (`noise_floor_v1_v1b.json`, `target_failure_baseline.json`) đã sẵn sàng; chờ người phụ trách duyệt `skill_3d45...` ở R04 + cấp phép LLM chạy V2 & holdout (`checkpoints/R05.json`) |
| R06 | Feedback Collection & Quality Gate | R02, R03 | **COMPLETED** | `improvement/runtime_signals.py`, `gaps.py::is_closing_cue`, `scripts/c5_runtime_feedback.py`, `tests/test_r06_runtime_feedback.py (6/6; 55/55 suite OK)`, `checkpoints/R06.json` |
| R07 | Knowledge Publish & Regression | R06 | **COMPLETED** | `improvement/knowledge_publish.py`, `scripts/c5_knowledge_loop.py`, `tests/test_r07_knowledge_regression.py (5/5; 11/11 với R06 OK)`, `checkpoints/R07.json` |
| R08 | Technical QA Lifecycle | R07 | **COMPLETED** | `improvement/{models,store,qa_tickets,judge_feedback,cli}.py`, `api/improvement.py` (`/qa-tickets`), `tests/test_r08_technical_qa.py (7/7; 55/55 suite OK)`, `checkpoints/R08.json` |
| R09 | Data Governance | R08 | **COMPLETED** | `improvement/governance.py`, `store.py` (`erasure_tombstones`), `scripts/improvement_purge.py`, `--c5-synthetic`, `tests/test_r09_data_governance.py (7/7; 188/188 suite OK)`, `checkpoints/R09.json` |
| R10 | Final Acceptance | R01–R09 | **COMPLETED** | Kiểm toán phạm vi & cô lập store sạch; **352/352** test pass (188/188 + 37/37 + 127/127, 0 LLM call); đồng bộ `FINAL_REPORT.md` Phần III (`checkpoints/R10.json`) |

## Chưa hoàn thành, và vì sao

- **T12 / T15 PARTIAL & R04 BLOCKED** — đã chạy kiểm tra thực tế `judge_label_pack.py score` (`calibration_human_labels.json`: exit 5 / `BLOCKED`, 24 mẫu chờ nhãn, `measured_with_an_llm_instead=false`); `P01` (`gap_989b3d0a887de5aac5b6` `open`) và `P02` (`skill_3d45c150c6f23081b17c` `candidate`, `reviewed_by=null`) chưa được người phụ trách duyệt. Lệnh CLI thực thi ngay khi có nhãn/duyệt đã ghi tại `checkpoints/R04.json`.
- **T13 / T18 & R05 BLOCKED** — cầu nối kỹ thuật đã hoàn tất ở **R02** (`create_release --approved-skills` + `retrieve_for_turn` + `run_simulator.py --improvement-db`); hiện chỉ còn chờ người phụ trách duyệt `skill_3d45c150c6f23081b17c` (R04) và cấp phép gọi LLM để chạy V2 simulator + holdout (runbook đầy đủ tại `checkpoints/R05.json`).
- **Voice SKIPPED** — trên đĩa chỉ có bản ghi ASR, không phải trace schema BTC.
