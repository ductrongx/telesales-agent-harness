# LLM-as-a-Judge ngữ nghĩa cho Simulator trace → C.5 Self-learning

Tài liệu kế hoạch của đợt thực thi T01–T14. Kết quả thực tế nằm ở `FINAL_REPORT.md`,
trạng thái máy đọc được ở `TASK_STATE.json`, trace append-only ở
`runs/llm-judge-development/execution_trace.jsonl`.

## 1. Kết quả audit T01 (đọc source thật, không giả định)

| Thành phần | Nơi thật sự nằm | Kết luận cho đợt này |
|---|---|---|
| Simulator | `run_simulator.py`, `simulator/{runner,speaker,rules,personas,state,report}.py` | `SimulationRunner` là `ScenarioRunner` thay đúng một method (cách sinh lượt khách). Không xây simulator mới. |
| Trace simulator xuất ra | `<out>/seed_<n>/<config>.jsonl` (+ `.annotations.jsonl`, `.brief.jsonl`), `<out>/simulator_log.jsonl`, `<out>/simulator_debug.jsonl`, `<out>/simulator_report.json`, `<out>/scenarios/` | Trace chính **đúng schema BTC** (`TraceRow.to_json`), nên judge đọc được cả run của simulator và run của evaluation runner. |
| Schema trace | `evaluation/trace.py::TraceRow` | run_id, config, scenario_id, call, turn, customer_text, agent_text, questions, facts_used, claims, tool_calls, memory_writes, latency. |
| Judge đã có (BTC M2) | `evaluation/judge.py`, `judge_context.py`, `judge_alignment.py`, `scripts/run_judge.py`, `docs/LLM_JUDGE_DESIGN.md` | **Workstream khác, PASS/FAIL theo rubric BTC J01–J12.** Không sửa. Judge mới chỉ *tái sử dụng* `judge_context` (CallUnit loader, PII redaction, fence, hashing). |
| C.5 Self-learning | `improvement/{feedback,gaps,lessons,store,quality_gate,models}.py` | Điểm vào ingestion đã có: `feedback.record_operator_signal(store, payload)` → `record_operator_feedback` → `gap_from_feedback`/`lesson_from_feedback` → `upsert_gap`/`upsert_lesson`, idempotent theo `dedupe_key`. Judge publish qua đúng hàm này. |
| Hợp đồng feedback | `improvement/models.py::OperatorFeedback` | source_type ∈ staff/customer/system; kind ∈ answer_rating/knowledge_gap/wrong_answer/repeat_question/handoff_reason. `source_type="system"` là chỗ của judge. |
| LLM client | `llm/client.py::LLMClient.completion` (alias trong `configs/model.yaml`: fast, summary, …) | Judge dùng alias `summary` qua router sẵn có, không thêm provider. |
| UI Bài học & Cải tiến | `api/improvement.py` (+ `fontend/assets/app.js`) | Feedback/gap/lesson của judge hiện ngay trên trang đang có vì cùng một store. Không thêm dashboard. |
| BTC Evaluator | `evals/reference_eval.py`, `dataset/btc/eval/` | Không đọc để chấm, không sửa, không import. |

### Khác biệt so với kế hoạch gốc (và lý do)

1. **Thư mục `evaluation/judge/`** → `evaluation/semantic_judge/`. Đã tồn tại module
   `evaluation/judge.py`; một package cùng tên bên cạnh nó sẽ xung đột import và trộn lẫn
   hai workstream khác nhau (PASS/FAIL của BTC vs thang 0–4 ngữ nghĩa).
2. **`tests/evaluation/judge/`** → `tests/test_semantic_judge*.py`, theo đúng quy ước phẳng
   của repo (`tests/test_*.py`).
3. **`configs/judge.yaml`** → `configs/judge_semantic.yaml`, để không ai lẫn với rubric BTC.
4. **`improvement/judge_feedback.py`** giữ đúng tên như kế hoạch.
5. Trace của simulator **chưa tồn tại trên đĩa** (`find runs -name simulator_report.json`
   không ra gì). Judge vì thế được thiết kế đọc cả hai dạng run-dir (simulator nhiều seed,
   và run của evaluation runner) và được kiểm thử trên trace thật đang có trong `runs/`.

## 2. Kiến trúc

```
runs/<id>/[seed_n/]<variant>.jsonl (+ annotations, brief)   ← đã có
          simulator_log.jsonl / simulator_debug.jsonl       ← đã có (nếu là run simulator)
                    │
          trace_adapter  →  JourneyUnit (scenario × variant × seed, các call theo thứ tự)
                    │
          rubric (J01–J10, 0–4)  +  evidence (packet + chỉ mục ref)
                    │
          evaluator  → LLMClient (alias summary) → JSON có schema → validate
                    │
          evidence validation  (ref không tồn tại ⇒ loại finding)
                    │
          attribution  (14 nhãn; rule override cho simulator/dataset defect)
                    │
          report  → runs/<id>/semantic_judge/{findings.jsonl,summary.json,report.md}
                    │
          improvement/judge_feedback  → record_operator_signal (C.5 đã có)
                    │
          Knowledge Gap Loop / Skill Improvement Loop / Diagnostics → proposal → human review
```

## 3. Nguyên tắc cứng

- Judge chạy offline trên trace đã xuất; không chạy lại simulator để chấm.
- 0 LLM call thêm vào agent runtime.
- PII được mask bằng `judge_context.redact_for_judge` trước khi rời máy.
- Transcript/tool output là dữ liệu không tin cậy, đặt trong fence, có chỉ thị chống injection.
- Finding có ref không tồn tại trong chỉ mục bằng chứng thì bị loại, không hạ cấp.
- Lỗi simulator/dataset không bao giờ đi vào Knowledge hoặc Skill loop.
- Không tự duyệt, không tự áp dụng proposal.
