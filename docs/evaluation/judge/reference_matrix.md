# C.5 — Ma trận đối chiếu triển khai với thiết kế ban đầu

Ma trận này lưu kết quả đối chiếu với bản thiết kế C.5 dùng trong đợt `R01`–`R10`. Xem [đặc tả C.5 hiện tại](../../specs/self-improvement.md) và [báo cáo ba vòng](../../EVALUATION_REPORT.md#72-đánh-giá-ba-vòng-trên-tập-đóng-băng-28112026).

Cập nhật trong **R01–R10 (2026-11-28)** dựa trên đối chiếu trực tiếp mã nguồn thật tại `src/ecommerce_callcenter_agent/improvement/{store,service,feedback,gaps,lessons,candidates,quality_gate,judge_feedback,runtime_signals,knowledge_publish,qa_tickets,governance}.py`, `src/ecommerce_callcenter_agent/api/improvement.py`, `run_simulator.py`, `scripts/{c5_runtime_feedback,c5_knowledge_loop,improvement_purge,run_judge_eval,dev_workspace}.py`.

Quy ước phân loại trong cột **Existing implementation**:
- **EXISTING** — Đã triển khai đầy đủ, có kiểm thử và hoạt động đúng thiết kế trên kho SQLite cục bộ.
- **PARTIAL** — Đã có một phần cơ chế (schema, hàm lẻ, hoặc bản nháp trước khi hết quota), nhưng thiếu mắt xích tích hợp hoặc chờ nhãn/duyệt của người phụ trách.
- **MISSING** — Chưa tồn tại trong `ImprovementStore` / CLI / API cục bộ.
- **NOT_REQUIRED** — Cơ chế đặc thù hạ tầng PostgreSQL/Qdrant của bản tham chiếu, không cần cho kiến trúc SQLite + local RAG hiện tại.

---

## 1. Ma trận đối chiếu chi tiết (8 cột chuẩn)

### 1.1 Runtime Feedback Collection & Coverage

| Feature | Existing implementation | Reference mechanism | Gap | Expected benefit | Integration point | Implementation cost | Priority |
|---|---|---|---|---|---|---|---|
| Call outcome (`order.create` / `schedule.callback`) | **EXISTING** — `improvement/feedback.py::ingest_feedback` trích `order_placed` và `callback_scheduled` (`confirmed` / `failed` / `unknown`) từ `tool_calls`, không lưu raw args hay PII | `c5_calls`, `c5_revisions`, `--c5-feedback-out` | None | Thu tín hiệu kết quả cuộc gọi xác thực mà không rò rỉ dữ liệu giao dịch | `improvement/feedback.py::ingest_feedback` | 0 | — |
| Auto-eval signal (`task_success`) | **EXISTING** — `improvement/feedback.py::ingest_feedback` gọi `evals.reference_eval.check_call(spec, rows)` và đối chiếu SHA-256 của `report.json` | `feedback.runner` + BTC `reference_eval.py` | None | Đảm bảo điểm tự động khớp 100% với bộ chấm chuẩn của BTC, chống lệch trace | `improvement/feedback.py::ingest_feedback` | 0 | — |
| Runtime signals (uncertainty / PB-05, unresolved question, fallback, handoff) | **EXISTING (R06)** — `improvement/runtime_signals.py` (`extract_signals_from_trace`, `collect_runtime_feedback`) + `scripts/improvement/c5_runtime_feedback.py` tự động trích xuất `pb05_deferral`, `unresolved_question`, `agent_fallback`, `handoff_out_of_scope`, `guard_rejection` từ trace/`*.annotations.jsonl`/`*.rejections.jsonl`/`simulator_log.jsonl` vào `ImprovementStore` (0 LLM call) | `C5Pipeline.finish()` thu tự động từ `consolidate` (`open_questions`, `uncertain_cases`), `independent` fallback, PB-05 và handoff ngoài tài liệu | None | Tự động bắt các ca agent lúng túng hoặc bỏ sót câu hỏi mà không phụ thuộc hoàn toàn vào bấm tay hay LLM Judge | `improvement/runtime_signals.py` + `scripts/improvement/c5_runtime_feedback.py` | 0 | — |
| Operator feedback (👍 / 👎 + ghi chú che PII) | **EXISTING** — `POST /improvement/feedback` (`api/improvement.py`) + `record_operator_signal` + `mask_for_improvement` (`[đã ẩn]` một chiều) | `POST /calls/{id}/turns/{turn}/feedback` (`public.ui_turn_feedback`) | None | Nhân viên vận hành gửi phản hồi trực tiếp trên UI, tự động gom vào gap/lesson | `api/improvement.py` + `improvement/feedback.py` | 0 | — |
| Deduplication & idempotency | **EXISTING** — `operator_dedupe_key(source_type, kind, conversation_id, turn_ref, body_digest)` và `_event_id` kết hợp `INSERT OR IGNORE`; gửi lặp không tăng `occurrence_count` | Khóa chống lặp trên `c5_calls` / `c5_occurrences` | None | Chạy lại hoặc publish lại feedback hoàn toàn idempotent (0 bản ghi trùng) | `improvement/feedback.py` + `improvement/store.py` | 0 | — |
| Judge-generated feedback (offline LLM-as-a-Judge) | **EXISTING** — `improvement/judge_feedback.py::publish_findings` đẩy finding hợp lệ kèm `judge_provenance` vào `record_operator_signal` hoàn toàn offline (0 LLM call trong runtime) | M2 offline evaluation ("không thêm LLM vào critical path") | None | Bổ sung nguồn tín hiệu có trích dẫn bằng chứng ở cấp lượt gọi mà không tăng độ trễ runtime | `improvement/judge_feedback.py` + `scripts/judge/run_judge_eval.py` | 0 | — |
| Event Recall & False Raise CLI | **EXISTING** (hoàn thành ở **R03**) — `scripts/judge/judge_coverage.py` + `tests/test_judge_coverage.py` (16/16 test OK): đối chiếu `trace_failures` hoặc `--labels`, ghép cặp theo `(scenario_id, seed, index)`, tách `harness_findings` khỏi `agent_findings` và trả `event_recall=None` khi 0 lỗi GT | `core/backoffice/improve/coverage.py` đo `event_recall` và `false_raise` trên tập `dev` | None | Định lượng trung thực tỷ lệ bắt trúng lỗi thật và tỷ lệ báo động giả của Judge bằng 0 LLM call | `scripts/judge/judge_coverage.py` + `tests/test_judge_coverage.py` | 0 | — |

### 1.2 Feedback Quality Gate

| Feature | Existing implementation | Reference mechanism | Gap | Expected benefit | Integration point | Implementation cost | Priority |
|---|---|---|---|---|---|---|---|
| Resolved-question filtering & false-raise gate | **EXISTING (R06)** — `improvement/runtime_signals.py` + `gaps.py::is_closing_cue` lọc xác định `answered_later_turn`, `closing_cue` / lượt trống, `policy_handoff` (y tế PB-06, khách xin gặp người PB-07, nội bộ/đối thủ), `simulator_defect`, `guard_blocked`, và gộp trùng tín hiệu trong cùng lượt (`tests/test_r06_runtime_feedback.py` 6/6 OK) | Knowledge Gap Loop siết luật raise: loại `answered_later_turn`, `closing_cue`, `agent_fallback`, `handoff` y tế/gặp người (chỉ giữ `ngoai_pham_vi_tai_lieu`) | None | Giảm false-raise vào hàng đợi duyệt của người phụ trách, giữ đúng định nghĩa "câu hỏi agent không trả lời được" | `improvement/runtime_signals.py` + `improvement/gaps.py` | 0 | — |
| Agent-vs-Simulator / Harness fault separation (J10) | **EXISTING** — `semantic_judge/attribution.py` (6 luật fidelity + `transfers_blame`) và `judge_feedback.py` định tuyến `simulator_defect`, `dataset_defect`, `insufficient_evidence` sang `diagnostics.jsonl` | Tách lỗi simulator (`terminal_continuation_mismatch`, `persona_inconsistent`) khỏi vòng học | None | Ngăn lỗi của bộ giả lập hoặc kịch bản làm bẩn kho tri thức và bài học của agent | `evaluation/semantic_judge/attribution.py` + `improvement/judge_feedback.py` | 0 | — |
| Guard-blocked vs customer-visible distinction | **EXISTING (R08)** — `improvement/qa_tickets.py::infer_exposure` + `qa_tickets.exposure` (`guard_blocked` vs `customer_visible`) phân tách bản nháp/công cụ bị guardrail chặn (`*.rejections.jsonl`, `reason_code`) khỏi lỗi khách đã nghe thấy | M2 QA tách rõ "khách đã nghe sai" khỏi "guard chặn kịp ở nháp" | None | Ưu tiên xử lý đúng lỗi lộ ra cho khách, không đánh đồng việc guardrail hoạt động đúng thành lỗi hội thoại | `improvement/qa_tickets.py` + `improvement/store.py` + `improvement/judge_feedback.py` | 0 | — |
| Evidence validation & prompt injection protection | **EXISTING** — `semantic_judge/evidence.py` loại bỏ finding có `evidence_refs` không tồn tại; `trace_adapter.py` và `candidates.py::_sanitize_text` làm sạch dữ liệu hội thoại/tool chống prompt injection | Kiểm chứng nguồn & che chắn dữ liệu không tin cậy trước khi đưa vào prompt | None | Chặn hallucinated citations từ Judge và ngăn hội thoại chứa chỉ dẫn độc hại thao túng bộ chấm/trích xuất | `evaluation/semantic_judge/evidence.py` + `improvement/candidates.py` | 0 | — |

### 1.3 Skill Improvement & Release Bridge

| Feature | Existing implementation | Reference mechanism | Gap | Expected benefit | Integration point | Implementation cost | Priority |
|---|---|---|---|---|---|---|---|
| Lesson aggregation & deterministic promotion gate | **EXISTING** — `improvement/lessons.py` gom `operator_feedback` theo `(kind, root_cause)` không dùng LLM; `promotion_review` kiểm 6 cổng cứng (`generalisable`, `has_applicability`, `no_personal_data`, `no_guardrail_change`, `no_name_conflict`, `root_cause_known`) tạo `skill_candidates` (`status='candidate'`) | M2 Reflection có kiểm duyệt trước khi áp dụng, cấm nới lỏng guardrail | None | Biến lỗi lặp lại thành quy trình ứng viên an toàn, có kiểm chứng nguồn và không tự duyệt | `improvement/lessons.py` + `scripts/judge/judge_skill_proposal.py` | 0 | — |
| Skill Candidate → Release → Activate → Runtime bridge | **EXISTING (R02)** — `ApprovedSkill` + `ReleaseManifest.skill_ids`/`skills`, bảng `release_skills` kèm trigger chống sửa/xóa trong `ImprovementStore`, `create_release(..., skill_ids=...)`, CLI `skill {list,show,promote,approve,reject}` + `release create --approved-skills` và API `/improvement/releases` (`tests/test_skill_release_bridge.py` 6/6, suite 70/70 OK) | Bản phát hành bất biến có phiên bản, kích hoạt tường minh và quay lui (`rollback`) về bản trước | None | Khép kín đường đi từ `skill_candidate` được người duyệt tới một bản release bất biến có thể chạy thử nghiệm V2 và rollback an toàn | `improvement/{models,store,cli}.py` + `api/improvement.py` | 0 | — |
| Skill candidate prompt injection at runtime | **EXISTING (R02)** — `lessons.retrieve_skills()` + `skill_prompt_block()` (`SKILL_TRUST_BOUNDARY`) và `ImprovementService.retrieve_for_turn()` kết hợp exemplar + kỹ năng đã phát hành (trả `(None, [])` ở `"baseline"`/rollback, 0 chỉnh sửa trong `agent/`) | Chèn hướng dẫn/exemplar đã duyệt vào prompt theo ngữ cảnh lượt gọi (không fine-tune model) | None | Cho phép agent thực sự áp dụng kỹ năng đã duyệt ở vòng V2 trong khi vẫn giữ nguyên kiến trúc runtime và cơ chế tắt/rollback tức thì | `improvement/lessons.py` + `improvement/service.py` | 0 | — |
| Simulator opt-in C.5 release wiring (`--improvement-db` / `--improvement-release`) | **EXISTING** (bổ sung cuối 2026-11-27) — `run_simulator.py` nối `ImprovementStore` + `ImprovementService` vào `RunConfig` khi truyền `--improvement-db` (mặc định tắt; báo lỗi fail-closed nếu store chưa có release active/pinned) | `run_eval --c5-feedback-out` / chạy Round 0 vs Round 1 trên cùng cấu hình | Cầu nối CLI + skill (**R02**) đã xong; chỉ còn chờ quyết định duyệt của người phụ trách (**R04**) để chạy V2 thực tế (**R05**) | Đảm bảo phép đo V1 (baseline) vs V2 (pinned release) hoàn toàn tách biệt, lặp lại được và không bao giờ âm thầm chạy nhầm baseline | `run_simulator.py` + `evaluation/runner.py` | 0 | — |

### 1.4 Knowledge Gap Loop

| Feature | Existing implementation | Reference mechanism | Gap | Expected benefit | Integration point | Implementation cost | Priority |
|---|---|---|---|---|---|---|---|
| Knowledge Gap grouping, review & source-backed resolution | **EXISTING** — `improvement/gaps.py` gom câu hỏi bằng `question_key` xác định; `ImprovementStore.resolve_gap` và `POST /improvement/gaps/{id}/resolve` bắt buộc `policy_source_refs` khi `status='resolved'` và tự mở lại nếu lỗi tái xuất hiện | `knowledge_gap.py review` (6 nhóm phân loại, bắt buộc nguồn chuẩn BTC) | Công cụ đã đủ; `gap_989b3d0a887de5aac5b6` đang chờ người phụ trách duyệt đóng theo đề xuất P01 (→ **R04**) | Ngăn đóng gap không căn cứ và ngăn tạo tài liệu trùng khi chính sách đã có sẵn (như DT-07) | `improvement/gaps.py` + `improvement/store.py` + `api/improvement.py` | 0 | — |
| Knowledge Gap approved publication & RAG indexing | **EXISTING (R07)** — `improvement/knowledge_publish.py` (`publish_knowledge`, `rollback_knowledge`, `list_published_knowledge`) xuất bản gap đã duyệt (`status='resolved'`, `resolved_by` & `policy_source_refs` hợp lệ, chặn PII thô & vault token) vào vùng cô lập ngoài `dataset/btc/` & `rag/` (`data/knowledge_approved/<gap_id>.md`, `history/`, `manifest.json`, `data/knowledge_regression/<case_id>.json`) kèm versioning và rollback/unpublish | `knowledge_gap publish → knowledge/approved/ID.md + knowledge_regression/ID.json` + cập nhật chỉ mục RAG (không sửa file gốc BTC) | None | Cho phép bổ sung tri thức thiếu thật sự vào vòng truy hồi đã kiểm soát mà tuyệt đối không chạm vào bộ dữ liệu gốc của BTC | `improvement/knowledge_publish.py` + `scripts/improvement/c5_knowledge_loop.py` | 0 | — |
| Knowledge & answer regression runner | **EXISTING (R07)** — `run_retrieval_regression` (BM25 cục bộ trên chính sách gốc read-only + tài liệu approved đang active) và `run_answer_regression` (kiểm tra `answers_from_policy`, `policy_source_refs`, `no_fabricated_policy` trên trace) qua `scripts/improvement/c5_knowledge_loop.py` (`tests/test_r07_knowledge_regression.py` 5/5 OK, 0 LLM call) | `knowledge_gap check` + `answer_regression.py` | None | Tự động phát hiện nếu thay đổi tài liệu hoặc chỉ mục làm hỏng các câu hỏi từng được khắc phục | `improvement/knowledge_publish.py` + `scripts/improvement/c5_knowledge_loop.py` | 0 | — |

### 1.5 Technical QA Lifecycle

| Feature | Existing implementation | Reference mechanism | Gap | Expected benefit | Integration point | Implementation cost | Priority |
|---|---|---|---|---|---|---|---|
| Failure Attribution taxonomy (14 nguyên nhân) | **EXISTING** — `semantic_judge/contracts.py` & `attribution.py` phân loại 14 nguyên nhân (knowledge, retrieval, reasoning, memory, context, skill, guard, tool, runtime, simulator/dataset defect) | Phân tách nhóm lỗi `knowledge_gap`, `retrieval`, `tool`, `unclear`, `handoff`, `answered` | None | Định tuyến chính xác lỗi về đúng vòng xử lý (Knowledge Gap, Skill Reflection, hoặc Technical QA) | `evaluation/semantic_judge/attribution.py` + `improvement/judge_feedback.py` | 0 | — |
| Technical QA tickets (provenance, review, resolution, regression) | **EXISTING (R08)** — Bảng `qa_tickets` trong `ImprovementStore`, `improvement/qa_tickets.py`, định tuyến từ `judge_feedback.py` + CLI `qa-*` + API `/improvement/qa-tickets` (`include_in_schema=False`): lưu provenance, tách subsystem (`guardrail`/`tool`/`runtime`/`retrieval`/`memory`/`prompt`), exposure (`guard_blocked`/`customer_visible`), che PII một chiều, review, resolution (bắt buộc `regression_verified`) và rollback (`tests/test_r08_technical_qa.py` 7/7 OK) | `public.qa_tickets`, `/qa/*`, tab "Ticket Guard & Tool": lưu provenance, duyệt, sửa đúng tầng, kiểm chứng trước-sau và rollback không làm nhiễu `c5.gaps` | None | Quản lý trọn vòng đời lỗi công cụ/guardrail/runtime tách biệt hoàn toàn khỏi tri thức và kỹ năng hội thoại | `improvement/{models,store,qa_tickets,judge_feedback,cli}.py` + `api/improvement.py` | 0 | — |

### 1.6 Evaluation, Calibration & Verified V2

| Feature | Existing implementation | Reference mechanism | Gap | Expected benefit | Integration point | Implementation cost | Priority |
|---|---|---|---|---|---|---|---|
| Finding Precision & Attribution Accuracy (human calibration) | **PARTIAL** — Gói `runs/llm-judge-development/calibration/pack-01/` (24 mẫu finding làm mù, 18 mẫu điểm) và `scripts/judge/judge_label_pack.py` đã sẵn sàng (`score` trả `BLOCKED`/exit 5 khi trống), nhưng các tệp CSV nhãn hiện còn trống và P01/P02 chưa được người duyệt | Chấm kiểm định độc lập của người phụ trách / Cohen's κ trước khi kết luận độ chính xác | Thu nhận nhãn thật từ người chấm độc lập cho `pack-01` và quyết định duyệt thật cho P01/P02; tuyệt đối không dùng LLM giả lập nhãn người (→ **R04**, gỡ nghẽn T12/T15) | Có số đo thực nghiệm cho `finding_precision` và `attribution_accuracy`, đồng thời mở khóa hợp lệ cho vòng V2 | `scripts/judge/judge_label_pack.py` + `runs/llm-judge-development/calibration/pack-01/` | 0 code (quy trình người duyệt) | P0 (**R04**) |
| Target Failure Recurrence & Noise Floor Before/After | **EXISTING** — `scripts/judge/judge_target_failure.py` (0 LLM call, đo trực tiếp trên trace: baseline 4/4 hành trình, 8/8 câu kết luận thời hạn thiếu căn cứ) và `scripts/judge/judge_before_after.py --baseline-run` (đã đo dải nhiễu V1/V1b) | So sánh Round 0 → Round 1 trên cùng tập kịch bản và cấu hình cố định | Công cụ đã sẵn sàng; chờ release được người duyệt kích hoạt để đo V2 (→ **R05**) | Tách biệt cải tiến thật sự khỏi nhiễu ngẫu nhiên giữa các lần chạy của LLM | `scripts/judge/judge_target_failure.py` + `scripts/judge/judge_before_after.py` | 0 | — |
| Quality Gate (safety / business / cost) & Holdout V2 | **PARTIAL** — `improvement/quality_gate.py` đã kiểm tra nghiêm ngặt an toàn (0 tăng guardrail), nghiệp vụ (`TSR`, `HR`, `RQR`, `CCR`, `retrieval_quality`) và chi phí (+15%), nhưng chưa có kết quả chạy V2 + holdout thực tế | `feedback.compare` fail-closed + đo Round 0 → Round 1 trên tập test đóng băng | Sau khi có release được duyệt ở **R04** và cầu nối **R02**, chạy V2 cùng seed/model, chấm `reference_eval.py` trên holdout, kiểm cổng `quality_gate` và ghi nhận thí nghiệm (→ **R05**, gỡ nghẽn T13/T18) | Chứng minh định lượng cải tiến có tác dụng thật trên lỗi mục tiêu mà không gây hồi quy trên tập holdout độc lập | `run_simulator.py` + `evals/reference_eval.py` + `improvement/quality_gate.py` | Thấp | P0 (**R05**) |

### 1.7 Data Governance & Workspace Isolation

| Feature | Existing implementation | Reference mechanism | Gap | Expected benefit | Integration point | Implementation cost | Priority |
|---|---|---|---|---|---|---|---|
| Irreversible PII masking in `ImprovementStore` | **EXISTING** — `feedback.mask_for_improvement` dùng `PIIVault` thay thế một chiều bằng `[đã ẩn]` (kể cả tên khách do bên thứ ba nhắc); `candidates._sanitize_text` loại SĐT, email, địa chỉ, mã đơn, SKU trước khi gọi model | `mask_for_improvement`, 0 PII thô trong kho ứng viên và nhật ký `dev` | None | Đảm bảo kho cải tiến không lưu dữ liệu định danh cá nhân và không thể giải mã ngược | `improvement/feedback.py` + `improvement/candidates.py` | 0 | — |
| Isolated Dev Workspace (`scripts/dev/dev_workspace.py`) | **EXISTING** (bổ sung cuối 2026-11-27) — Khởi chạy FastAPI Workspace trỏ riêng vào `runs/llm-judge-development/improvement-judge.sqlite3` và thư mục `workspace/` qua biến môi trường tiến trình, không sửa `.env` và không chạm `data/improvement.sqlite3` | Cô lập môi trường `dev` khỏi kho dữ liệu dùng chung | None | Cho phép người duyệt xem/duyệt dữ liệu Judge trên giao diện thật mà không trả 503 hay làm bẩn store chung | `scripts/dev/dev_workspace.py` | 0 | — |
| Synthetic opt-in gate (`--c5-synthetic`) | **EXISTING (R09)** — `improvement/governance.py::check_synthetic_opt_in` kết hợp `--c5-synthetic` / `C5_SYNTHETIC_AUTHORIZED` (`true`/`1`/`yes`) và `corpus.validate_development_scenarios` (chặn `public_sample`), tích hợp vào `improvement/cli.py` (`feedback ingest`, `proposal generate`, `qa ingest-findings`) và `scripts/judge/run_judge_eval.py --publish-feedback` (`tests/test_r09_data_governance.py` 7/7 OK) | Cổng bắt buộc `--c5-synthetic` / `C5_SYNTHETIC_AUTHORIZED=true` trước khi ghi nhận dữ liệu học | None | Ngăn chặn vô tình thu thập dữ liệu chưa được cấp phép học vào kho C.5 | `improvement/governance.py` + `improvement/cli.py` + `scripts/judge/run_judge_eval.py` | 0 | — |
| Data erasure / purge CLI (QT-06 / retention) | **EXISTING (R09)** — `improvement/governance.py::purge_improvement_data`, bảng `erasure_tombstones` (lưu `target_hash` SHA-256 phân tách miền trong `store.py` chặn nạp lại dữ liệu đã xóa theo QT-06) và CLI `scripts/improvement/improvement_purge.py` / `improvement.cli purge` (mặc định preview `dry_run=true`, `--apply` xóa nguyên tử nhưng giữ nguyên `releases` bất biến) | `purge.py` (mặc định preview không xóa, chỉ thực thi khi có `--apply`, hỗ trợ tombstone `restricted` cho QT-06) | None | Đáp ứng quy tắc xóa dữ liệu QT-06 và quản trị vòng đời dữ liệu an toàn | `improvement/governance.py` + `improvement/store.py` + `scripts/improvement/improvement_purge.py` | 0 | — |
| PostgreSQL / Qdrant / multi-writer advisory locks | **NOT_REQUIRED** — Hệ thống cục bộ dùng SQLite đơn tệp (`busy_timeout=30000`) và chỉ mục RAG cục bộ có sẵn | Schema PostgreSQL `c5`, `pg_advisory_lock`, Qdrant `sparse_colbert` | Không áp dụng cho kiến trúc hiện tại | Giữ kiến trúc gọn nhẹ, chạy độc lập không cần dịch vụ DB ngoài và không phá vỡ hợp đồng hiện hữu | — | 0 | — |

---

## 2. Tóm tắt định lượng trạng thái đối chiếu

| Nhóm chức năng | EXISTING | PARTIAL | MISSING | NOT_REQUIRED | Tổng |
|---|---:|---:|---:|---:|---:|
| 1.1 Runtime Feedback & Coverage | 7 | 0 | 0 | 0 | 7 |
| 1.2 Feedback Quality Gate | 4 | 0 | 0 | 0 | 4 |
| 1.3 Skill Improvement & Release Bridge | 4 | 0 | 0 | 0 | 4 |
| 1.4 Knowledge Gap Loop | 3 | 0 | 0 | 0 | 3 |
| 1.5 Technical QA Lifecycle | 2 | 0 | 0 | 0 | 2 |
| 1.6 Evaluation, Calibration & Verified V2 | 1 | 2 | 0 | 0 | 3 |
| 1.7 Data Governance & Workspace Isolation | 4 | 0 | 0 | 1 | 5 |
| **Tổng cộng** | **25** | **2** | **0** | **1** | **28** |

---

## 3. Kiến trúc tích hợp tối thiểu (Minimal Architecture)

Nguyên tắc bất biến: **0 LLM call mới trong runtime**, **0 chỉnh sửa bộ chấm/dữ liệu gốc của BTC (`evals/`, `dataset/btc/`)**, **0 tự động duyệt/kích hoạt khi chưa có quyết định của người phụ trách**, và **mọi dữ liệu phát triển Judge cô lập ngoài `data/improvement.sqlite3`**.

```mermaid
flowchart LR
    subgraph OfflineEval["1. Offline Trace & Judge"]
        SIM["run_simulator.py / BTC Trace"] -->|"trace + tool_calls"| JDG["Semantic Judge (J01–J10) + Trace Collector (R06)"]
        SIM -->|"success_if + trace"| COV["judge_coverage.py (R03: Recall / False Raise)"]
    end

    subgraph Gate["2. Quality & Routing Gate"]
        JDG -->|"filter answered_later / closing_cue (R06)"| RT{"Attribution & Routing"}
        RT -->|"knowledge_gap / retrieval_gap"| KG["knowledge_gaps (SQLite)"]
        RT -->|"reasoning / memory / process"| LS["lessons -> promotion_review -> skill_candidates"]
        RT -->|"tool / guard / runtime"| QA["qa_tickets (R08) + diagnostics.jsonl"]
        RT -->|"simulator / dataset defect"| DIAG["diagnostics.jsonl only"]
    end

    subgraph Human["3. Human Control (R04)"]
        KG --> H1["Human Resolve + Approved Publish & Regression (R07)"]
        LS --> H2["Human Skill Review -> Release Bridge (R02)"]
        QA --> H3["Technical Review & Resolution (R08)"]
    end

    subgraph RuntimeV2["4. Pinned Release & Verified V2 (R05)"]
        H2 -->|"activate / pin release"| SVC["ImprovementService.retrieve_for_turn (Exemplars + Skills)"]
        SVC -.->|"--improvement-db / --improvement-release"| V2["V2 Simulator + Holdout + quality_gate.py"]
    end
```

---

## 4. Lộ trình công việc ưu tiên (R01–R10)

| Task | Hạng mục | Phụ thuộc | Trạng thái | Mục tiêu đóng khoảng trống (Gap) |
|---|---|---|---|---|
| **R01** | Recover Project State | — | **COMPLETED** | Đồng bộ các thay đổi cuối 2026-11-27 (`dev_workspace.py`, `run_simulator.py --improvement-db/--improvement-release`, 3 test cô lập), hiệu đính `reference_matrix.md` theo đúng mã nguồn thật, mở sổ theo dõi R01–R10. |
| **R02** | Skill Release Bridge | — | **COMPLETED** | Đã nối `skill_candidates` đã duyệt vào `ReleaseManifest`, `ImprovementStore.create_release()`, CLI/API và `ImprovementService.retrieve_for_turn()` (6/6 unit test mới, 70/70 suite OK, 0 sửa `agent/`). |
| **R03** | Judge Coverage Fix | — | **COMPLETED** | Đã sửa dứt điểm `scripts/judge/judge_coverage.py` và `tests/test_judge_coverage.py` (16/16 test OK): ground-truth dựa trên kiểm tra trace thật, không gộp trùng ID đa kịch bản, tương thích `findings.jsonl` thật và tách lỗi harness khỏi lỗi agent. |
| **R04** | Human Approval & Calibration | R02, R03 | **BLOCKED** | Đã kiểm chứng xác định (`calibration_human_labels.json`: exit 5 / `BLOCKED`, 24 mẫu chờ nhãn); P01 (`open`) & P02 (`candidate`) chờ quyết định duyệt thật của người phụ trách. |
| **R05** | V2 Verified Improvement | R02, R04 | **BLOCKED** | Cầu nối kỹ thuật R02 và nền đo V1 đã sẵn sàng; chờ người phụ trách duyệt `skill_3d45...` (R04) + cấp phép LLM chạy V2 simulator & holdout. |
| **R06** | Feedback Collection & Quality Gate | R02, R03 | **COMPLETED** | Đã bổ sung `runtime_signals.py`, `gaps.py::is_closing_cue` và `scripts/improvement/c5_runtime_feedback.py` thu tín hiệu runtime/trace kèm cổng lọc `answered_later_turn`, `closing_cue`, `policy_handoff`, `simulator_defect`, `guard_blocked` (`tests/test_r06_runtime_feedback.py` 6/6 OK). |
| **R07** | Knowledge Publish & Regression | R06 | **COMPLETED** | Đã triển khai `knowledge_publish.py` + `scripts/improvement/c5_knowledge_loop.py` xuất bản tài liệu tri thức đã duyệt ra vùng cô lập ngoài `dataset/btc/` & `rag/` kèm versioning/rollback và 2 runner hồi quy 0 LLM call (`tests/test_r07_knowledge_regression.py` 5/5 OK). |
| **R08** | Technical QA Lifecycle | R07 | **COMPLETED** | Đã bổ sung bảng `qa_tickets`, `qa_tickets.py`, định tuyến từ `judge_feedback.py` và CLI/API vòng đời QA kỹ thuật (provenance, `guard_blocked` vs `customer_visible`, review, resolution, rollback; `tests/test_r08_technical_qa.py` 7/7 OK). |
| **R09** | Data Governance | R08 | **COMPLETED** | Đã triển khai `governance.py` (`check_synthetic_opt_in`, `--c5-synthetic`, `purge_improvement_data`), bảng `erasure_tombstones` SHA-256 (QT-06) và `scripts/improvement/improvement_purge.py` (preview mặc định, `--apply` bảo toàn `releases`; `tests/test_r09_data_governance.py` 7/7 OK). |
| **R10** | Final Acceptance | R01–R09 | **COMPLETED** | Kiểm toán phạm vi & cô lập store sạch (0 sửa `evals/`/`dataset/btc/`/`agent/`/`rag/`/`data/improvement.sqlite3`), xác nhận **352/352** test pass (0 LLM call), hoàn tất đồng bộ `FINAL_REPORT.md` Phần III (`checkpoints/R10.json`). |
