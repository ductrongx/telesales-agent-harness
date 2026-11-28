# C.5 Cơ chế cải tiến theo thời gian: M1 và M2

Tiêu chí 5 (13%): thu feedback thật, cải tiến không fine-tune model, người phụ trách kiểm soát, đo chênh lệch giữa hai vòng trên cùng tập test đóng băng. M1 xong trên dữ liệu giả lập (Knowledge Gap Loop); **vòng 0 / vòng 1 chính thức chạy trên `private_v2`** (quyết định 2026-11-24, không sinh `report_v1`; [cách chạy](../../eval/how-to-run.md)).

Tài liệu liên quan: báo cáo chạy sạch từ đầu [2026-11-17](../../eval/reports/2026-11-17/c5-m1-eval-2026-11-17.md) (trước đó [2026-11-16](../../eval/reports/2026-11-16/c5-m1-eval-2026-11-16.md)); [nghiệp vụ raise và phân loại](c5-nghiep-vu-raise-va-phan-loai.md); [luồng hoạt động và feedback 3 tầng](c5-luong-hoat-dong-va-feedback.md) ([PDF](c5-luong-hoat-dong-va-feedback.pdf)).

## Cơ chế chọn và nguyên tắc

- **Knowledge Gap Loop (chọn cho M1):** khách hỏi câu agent chưa trả lời đáng tin cậy → ghi candidate gắn cuộc gọi → người phụ trách kiểm nguyên nhân, nguồn, PII → chỉ khi thật sự thiếu kiến thức và có nguồn chuẩn được phép mới publish vào `knowledge/approved/` → cập nhật chỉ mục RAG → thêm regression test → đo `Round 0` → `Round 1` trên cùng tập cố định.
- **Exemplar Bank (lựa chọn khác của BTC, chưa làm):** lưu cuộc gọi mẫu tốt để đưa vào prompt; rủi ro là chốt đơn thành công không tự chứng minh tư vấn đúng chính sách.
- **An toàn bắt buộc:** chỉ vận hành với dữ liệu giả lập đã opt-in (`--c5-synthetic` / `--synthetic-authorized`); không bịa giá, KM, thông số, ngày về hàng hay lời khuyên y tế; không chỉnh prompt hay code theo nhãn tập đóng băng; không coi candidate hay outcome chốt đơn là bằng chứng đúng chính sách.

## Luồng

```mermaid
flowchart LR
    subgraph Runtime["1. Runtime"]
        CALL["CallAgent / run_eval.py"] -->|"PB-05, fallback, handoff"| SIG["Tín hiệu uncertainty / handoff"]
        CALL -->|"cuối cuộc"| CONS["memory__consolidate / independent fallback"]
    end
    subgraph PG["2. PostgreSQL schema c5"]
        CALL_TBL[("c5_calls, c5_revisions, c5_retired_ids")]
        CAND_TBL[("c5_candidates, c5_occurrences")]
        GAP_TBL[("gaps, c5_answer_observations")]
        CALL_TBL --> CAND_TBL
    end
    SIG -->|"C5Pipeline.finish()"| CALL_TBL
    CONS --> CALL_TBL
    subgraph Human["3. Người phụ trách"]
        INSPECT["improve candidates / coverage"] --> DECIDE{"knowledge_gap review (6 nhóm)"}
    end
    CAND_TBL --> INSPECT
    DECIDE --> GAP_TBL
    subgraph Actions["4. Hành động"]
        PUB["knowledge_gap publish → knowledge/approved/ID.md + knowledge_regression/ID.json"]
        QDRANT[("Qdrant RAG")]
        REGR["knowledge_gap check + answer_regression"]
        FIX["retrieval / tool: sửa truy hồi hoặc tool"]
        SAFE["handoff / unclear: giữ từ chối an toàn"]
        PUB -->|"ingest + indexer"| QDRANT --> REGR
    end
    DECIDE -->|"knowledge_gap + nguồn chuẩn"| PUB
    DECIDE -->|"retrieval / tool"| FIX
    DECIDE -->|"handoff / unclear"| SAFE
    subgraph Eval["5. Round 0 vs Round 1"]
        TRACE["run_eval --c5-feedback-out"] --> RUN_FB["feedback.runner"]
        REFEVAL["BTC reference_eval.py"] --> RUN_FB --> CMP["feedback.compare (fail-closed)"]
    end
    QDRANT -.->|"cải tiến giữa hai vòng"| TRACE
```

Code ở `core/backoffice/improve/`: `store.py` + `pipeline.py` (vòng đời cuộc gọi `pending → processing → completed / failed / insufficient_data / restricted`, advisory lock `c5-writer:<schema>`, resume theo revision, dùng lại `consolidate` hợp lệ, tombstone `restricted` khi QT-06); `__main__.py` + `coverage.py` (xem calls / candidates, đo `event_recall` và `false_raise`); `knowledge_gap.py` (`review`, `publish`, `check`); `answer_regression.py` (chạy `CallAgent` thật + `sparse_colbert`); `feedback/` (`collect.py`, `runner.py`, `compare.py`: nhận handoff HMAC từ `run_eval --c5-feedback-out`, tách HR mọi claim và HR giá / KM BTC, từ chối so sánh khi có kịch bản `QT-06`); `migrate_sqlite.py` và `purge.py` (preview mặc định, chỉ xóa khi `--apply`).

## Phân loại candidate

Không coi mọi candidate hoặc câu `question_open` là thiếu kiến thức:

| Phân loại | Khi nào | Không tạo / publish gap khi | Người phụ trách làm gì |
|---|---|---|---|
| `knowledge_gap` | Thiếu thông số hay chính sách thật và có nguồn BTC hoặc tài liệu được phép bổ sung (J009 c2, J015 c2) | Phải suy thông số model này sang model khác, hoặc không có nguồn (J009 c1, J027) | Xác minh nguồn, kiểm PII → `review` → `publish` → re-index → `check` + `answer_regression` |
| `retrieval` | Tài liệu đã có nhưng Qdrant không kéo ra hoặc agent bỏ sót (`SP-FAN-01`, `SP-AIR-01`) | Tạo doc trùng trong `knowledge/approved/` | Kiểm trace truy hồi, chunking, query |
| `tool` | Tool lỗi / timeout, model truyền sai SKU / args (`Senko-TS16`, `joie-pact`), guard fallback chưa tổng hợp được giỏ hàng | Đoán giá hay tồn kho thay tool | Sửa tool wrapper, gợi ý hoặc prompt gọi tool |
| `unclear` | Thiếu ngữ cảnh khách, hỏi giá đối thủ (PB-04), chênh KM cũ, nội dung chủ đích từ chối (formaldehyde ở `FAQ-03`) | Tạo chính sách mới cho dữ kiện bên ngoài | Nhắc hỏi lại, giữ từ chối an toàn |
| `handoff` | Y tế, dị ứng, an toàn sức khỏe, dược sĩ (PB-06; J004, J010, J022, J042), hoặc xin thông tin nội bộ (`NOI-BO`) | Để LLM sinh lời khuyên y tế hoặc lộ giá nhập | Kiểm handoff brief, chuyển người thật đúng chuyên môn |
| `answered` / bỏ qua | Agent hẹn kiểm tra nhưng đã tra đúng và trả lời đủ trước cuối cuộc, hoặc khách chỉ do dự | Đánh dấu câu đã giải quyết là unresolved | Lưu outcome / feedback theo luồng C.4 |

## Checklist M1

**A. Hạ tầng, thu feedback, dữ liệu**
- [x] Danh tính cuộc gọi / lượt (`run_id`, `execution_id`, `config`, `scenario`, `call`, `session`), lifecycle, khóa chống lặp
- [x] **3/4 nguồn feedback M1 của BTC:** call outcome / signals (`--c5-feedback-out`), báo cáo evaluator tự động (`feedback.runner`, giữ riêng HR giá & KM và HR mọi claim), nút 👍 / 👎 + ghi chú che PII trên Web UI (`POST /calls/{id}/turns/{turn}/feedback`, `public.ui_turn_feedback`)
- [x] Bàn giao trước teardown schema tạm C.4, timeout / skip (`independent` fallback), tombstone `restricted` khi xóa QT-06 (CLI lẫn Web UI)
- [x] PII trên tập giả lập: 0 PII thô trong 49 candidates và log `dev`
- [ ] **Quản trị production:** RBAC / role DB hẹp, retention / backup, phê duyệt dữ liệu khách thật (hiện giữ opt-in `C5_SYNTHETIC_AUTHORIZED=true`; duyệt / publish cần `supervisor` khi `AUTH_REQUIRED=true`)

**B. Knowledge Gap Loop**
- [x] Siết luật raise đúng định nghĩa BTC ("câu hỏi agent không trả lời được"): bỏ lượt `closing_cue` / trống / orphan, `agent_fallback` lỗi kỹ thuật, handoff y tế / gặp người (chỉ giữ `ngoai_pham_vi_tai_lieu`), câu đã trả lời ở lượt sau (`answered_later_turn`); gộp trùng cùng lượt về một candidate
- [x] Tự thu candidate từ `consolidate` (`open_questions` + `uncertain_cases`), fallback `independent`, handoff ngoài tài liệu, từ chối trả lời của agent; thêm đề xuất từ Trace và nút 👎 (`/c5/propose`); hàng đợi mặc định `scope=actionable`
- [x] `coverage` trên `dev` (72/72 calls): `event_recall` 22/23 = 95,65%, `false_raise` 1/50 = 2,0% (ủy quyền `Huy_AI_delegated`)
- [x] Phân loại tách bạch: `knowledge_gap` 2, `handoff` 5, `unclear` 7, `tool` 4
- [x] Publish 2 tài liệu BTC-grounded vào `knowledge/approved/` + 2 case ở `eval/testsets/knowledge_regression/` (không sửa file BTC gốc)
- [x] Re-index Qdrant (101 chunk), `knowledge_gap check` 2/2 PASS; publish nóng từ Web UI (`ingest_chunks` + `reindex_chunks` dùng lại BGE-M3 trên RAM, `kb.seed()`, `kb_chunk_meta`)
- [x] `answer_regression` qua `CallAgent` + `gpt-4.1-mini` + Qdrant thật: 2/2 truy hồi chunk `TEAMGAP-*` ở hạng 1, `review --verdict pass`
- [x] Web UI + Gateway (`/knowledge-gaps`): `gateway/c5_routes.py`, `ui_store.py`, `call_routes.py`; 4 KPI + 3 tab (Hàng đợi candidate kèm Sheet review / publish, Kiểm chứng hồi quy, Đánh giá theo vòng). Nhân sự phụ trách cần rà lại các ca đã duyệt dưới tên ủy quyền trước khi nộp / demo

**C. Đo định lượng (Round 0 → Round 1 trên `test_v1`)**
- [x] Khóa `eval/testsets/test_v1/` (30 kịch bản, 74 cuộc, 455 lượt), Round 0 (trước publish) → áp cải tiến RAG → Round 1 cùng cấu hình (`gpt-4.1-mini`, `sparse_colbert`, `--parallel 1`, `--c5-synthetic`)
- [x] Phân tích cải thiện lẫn hồi quy ([báo cáo](../../eval/reports/2026-11-16/c5-m1-eval-2026-11-16.md)): TSR 85,2%, TSR ca khó 75,0 → 91,7%, RQR 3,6 → 3,2%, CCR 76,0 → 73,6%, HR giá & KM 3,7 → 4,0%, HR mọi claim 4,8 → 7,7%, guardrail 0
- [ ] `feedback.compare` đủ 30/30 kịch bản: CLI **fail-closed đúng thiết kế** (`comparison_eligible = False`) vì `test_v1` có kịch bản xóa QT-06 (J049, J057, J058); chỉ dùng cho subset không có QT-06 hoặc đối chiếu với `reference_eval.py`

**D. M2**
- [x] Tách luồng ticket sự cố Guard / Jev / Tool / Prompt (`public.qa_tickets`, `/qa/*`, tab "Ticket Guard & Tool" trên `/knowledge-gaps`): thu tín hiệu kỹ thuật từ runtime UI và `dev`, tách "khách đã nghe sai" khỏi "guard chặn kịp ở nháp", cho duyệt / sửa đúng tầng / từ chối / kiểm chứng trước-sau và rollback mà không làm nhiễu `c5.gaps` của M1
- [ ] Ít nhất 3 vòng trên cùng golden set cố định, lưu version tài liệu / cấu hình và ngưỡng rollback khi tụt chỉ số
- [ ] Khắc phục ca tool / retrieval phát hiện từ `dev` (J012 c2 SKU lookup, J042 c2 `SP-AIR-01` ranking, HR mọi claim) và tối ưu latency trên GPU / production
