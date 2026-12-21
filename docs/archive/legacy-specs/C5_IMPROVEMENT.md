# C.5 Exemplar Bank operator guide

M1 uses two independent feedback sources: (1) a confirmed business result from `order.create`
or `schedule.callback`; and (2) per-call pass/fail from the existing BTC `check_call` scorer.
An order counts as placed only when the tool result contains a non-empty `order_id` and no
error. Agent wording alone is never used as outcome evidence. Calls without a relevant tool
result remain unconfirmed.

The improvement is a concise conversation exemplar extracted by an LLM from a call that both
closed successfully and passed the existing task evaluator. Deterministic code first redacts
the trace and supplies only conversation text, tool names/statuses, and evaluator reasons; it
does not send tool arguments or result payloads. A strict JSON schema requires evidence refs
for claims and paraphrased example turns. Deterministic gates reject unresolved refs, PII,
identifiers, unsupported commercial facts, unsupported tool claims, and ungrounded text. The
proposal records model, prompt hash, usage, and validation checks for human review. No raw
transcript or tool payload is persisted in an exemplar. The existing agent, tools, Policy RAG
and guardrails remain the source of business truth.

```mermaid
flowchart LR
  A[Development run trace] --> B[Call outcome + BTC evaluator]
  B --> C[Evidence-linked feedback]
  C --> D[Eligible proposal draft]
  D -->|reject| E[Audit record]
  D -->|approve| F[Immutable release]
  F --> G[Explicit pin or activation]
  G --> H[Agent retrieves by intent]
  H --> I[Usage sidecar + Round 1]
  J[Round 0 baseline release] --> K[Same frozen set + scorer]
  I --> K
```

## Storage and review boundary

Set `C5_DB_PATH` for the operator CLI and `API_IMPROVEMENT_DB` for the serving process. The
improvement database must be separate from chat and customer-memory databases. `API_IMPROVEMENT_DB`
may fall back to `C5_DB_PATH`; if unset, the operational runtime has no improvement service.
The serving runtime reads and pins the active release at startup. Restart it after activation
or rollback. C.5 evaluation pins a named release for the duration of each run.

The CLI is for a trusted local operator. Review names default to the operating-system account;
an explicitly supplied `--reviewer` is an audit label, not authentication. The Agent has no
review, activation, or rollback tool.

## Development feedback run

Use a development or authorized operational scenario directory with real agent runs and
evaluator labels. This change includes a synthetic development corpus under
`dataset/generated/dev_scenarios/c5_orders_confirm_20261116/scenarios`. Do not point this workflow at `dataset/btc/test_set` or another frozen
evaluation set: ingestion and proposal generation reject paths named `test_set`, and using
evaluation examples to create a proposal would leak the benchmark into Round 1.

```powershell
$py = ".\.venv\Scripts\python.exe"
$db = "data/improvement.sqlite3"
$dev = "dataset/generated/dev_scenarios/c5_orders_confirm_20261116/scenarios"
$run = "dev-20261111-01"
$out = "runs/c5/development"

& $py -X utf8 scripts/improvement/run_c5_eval.py `
  --scenarios $dev --release baseline --run-id $run --out $out --db $db
& $py -X utf8 evals/reference_eval.py `
  --scenarios $dev --trace "$out/full.jsonl" --out "$out/report.json"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db `
  feedback ingest --trace "$out/full.jsonl" --scenarios $dev `
  --eval-report "$out/report.json"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db `
  proposal generate --trace "$out/full.jsonl" --scenarios $dev --run-id $run
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal list
$proposalId = "ex_REPLACE_WITH_ID_FROM_LIST"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal show $proposalId
```

Ingestion validates the BTC trace against the bundled schema and exact scenario coverage,
then recomputes the reference report from those same inputs before accepting it. Feedback
ingest is idempotent by run/scenario/call/source signal. A proposal requires both source types,
a verified order result, an evaluator pass, and zero scorer-detected guardrail or claim errors.
Insufficient or conflicting evidence produces no eligible proposal. Proposal generation calls
the configured LLM alias (default `fast`) for extraction; it does not silently fall back to a
hardcoded template. Configure the provider keys required by `configs/model.yaml` in `.env`.
Extractor v2 asks for abstract conversational behavior and uses the same bounded retry budget
to repair a candidate rejected by deterministic validation. Only a stable validation code is
sent as feedback; the rejected generated text is not sent back. Every repaired candidate must
pass all gates again. Exhausting the retry budget creates no proposal. Use `--max-retries 2`
to allow at most three attempts per eligible call. Saved usage includes repair attempts.
`C5_EXTRACTOR_MODEL`, `C5_EXTRACTOR_TIMEOUT_SECONDS` (default 30), and
`C5_EXTRACTOR_MAX_RETRIES` (default 1, maximum 2) control the offline extractor. The extractor
can be run explicitly with `--model`, `--timeout`, and `--max-retries`. A failed provider call
is reported as failed, while unsafe or unsupported generated content is rejected without
creating a proposal. Model output is never auto-approved.

For a real-provider check without writing proposals into the source DB, use a development run
that already has ingested feedback:

```powershell
$env:TEMP = Join-Path (Get-Location) ".tmp"
$env:TMP = $env:TEMP
& $py -X utf8 scripts/improvement/c5_extractor_smoke.py --db $db --trace runs/c5/development/full.jsonl `
  --scenarios $dev --run-id $run --model fast
```

This smoke command copies only that run's feedback into an in-memory DB and prints a safe
extraction summary/example. It requires provider credentials and must use development data,
never the frozen evaluation suite. The ordinary `proposal generate` command writes pending
proposals into the selected improvement DB and may be repeated safely with the same run.

## Human review and release

Have the responsible operator inspect each proposal's abstracted example, feedback sources,
and evidence references. Keep at least one rejected and one approved proposal in a repeatable
demo; a release can contain only approved proposals.

```powershell
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db `
  proposal reject $proposalId --reason "Evidence is incomplete"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db `
  proposal approve $proposalId --reason "Verified outcome and safe strategy"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db `
  release create c5-v1 --approved-proposals $proposalId
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db `
  release activate c5-v1 --reason "Approved C.5 release"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db release status
```

Activation moves one pointer and appends an audit entry. Release manifests are content-hashed
and immutable. Rollback retains all releases and decisions:

```powershell
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db `
  release rollback --to baseline --reason "Round 1 regression"
```

## Frozen Round 0 / Round 1

Choose the frozen evaluation directory separately from development feedback. The BTC public
sample can be used as a fixed comparison set, but it cannot be used to create proposals.
Each round runs the production `ScenarioRunner` with `config="full"`, memory enabled, fresh
run-specific memory, the same model alias, MCP config and evaluator. Round 0 pins `baseline`;
Round 1 pins the approved release. `run.json` records dataset, model config, MCP config, and
scorer hashes. `full.improvement.jsonl` records the release and exemplars actually injected
per turn; the BTC trace itself is unchanged and must validate against its original schema.

```powershell
$frozen = "dataset/btc/test_set/public_sample"
& $py -X utf8 scripts/improvement/run_c5_eval.py --scenarios $frozen --release baseline `
  --run-id c5-round0 --out runs/c5/round0 --db $db
& $py -X utf8 evals/reference_eval.py --scenarios $frozen `
  --trace runs/c5/round0/full.jsonl --out runs/c5/round0/report.json

& $py -X utf8 scripts/improvement/run_c5_eval.py --scenarios $frozen --release c5-v1 `
  --run-id c5-round1 --out runs/c5/round1 --db $db
& $py -X utf8 evals/reference_eval.py --scenarios $frozen `
  --trace runs/c5/round1/full.jsonl --out runs/c5/round1/report.json
& $py -X utf8 scripts/improvement/compare_c5_runs.py --scenarios $frozen `
  --round0 runs/c5/round0 --round1 runs/c5/round1 `
  --out runs/c5/comparison.json
```

The comparison rejects differing frozen-set, model/config, scorer, memory-mode, or BTC trace
conditions, and verifies that each report matches its corresponding trace. It reports RQR,
CCR, TSR, overall and price/promotion HR, guardrail violations, latency p50/p95, exemplar
coverage/no-match/wrong-intent counts, incomplete turns, and task-success case changes. It does
not choose an improvement threshold or claim statistical significance. Review the case list
and all regressions, then use the recorded rollback command if the release harms behavior.

Do not use C.4's `run_eval.py` full/no-memory comparison as the C.5 before/after experiment.

## Local C5 proposal demo in the UI

### Retrieval and legacy cleanup

Retrieval uses the current turn's customer message throughout the tool loop. Agent
messages and tool results cannot change the retrieval query. Negated/conditional
ordering and ordering instructions do not count as confirmation; support and policy
questions cannot retrieve sales examples. An exemplar must match the exact intent;
tags cannot override it. Common pronouns and generic product words do not count as
lexical evidence. LLM confirmation proposals must cite a customer confirmation.

Retire the earlier template proposals after backing up the SQLite database:

```powershell
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal archive-legacy --reason "Retire template exemplars"
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal list --status superseded
```

Cleanup marks template proposals `superseded` and hides them from the normal list.
It retains feedback, review records and immutable releases for reproducibility.
If an active release contains these proposals, cleanup selects baseline; activating
a release containing superseded proposals is blocked. LLM proposals are retained.

The Streamlit workspace has a **Proposal** tab for one fixed, synthetic positive-control scene (`C5OK-007`). It uses the BTC evaluation commerce fixture, so any created order is isolated test data. The tab can launch the C5 runner, evaluator, feedback ingest, and proposal generation, then show the order result and pending proposal detail.

Enable it in the repository `.env` before starting the backend:

```dotenv
API_IMPROVEMENT_DB=data/c5_orders_20261116.sqlite3
API_C5_DEMO_ENABLED=true
UI_API_BASE_URL=http://127.0.0.1:8000
UI_API_TIMEOUT=660
```

Restart the backend and Streamlit after changing `.env`. In **Hiệu quả & demo → Proposal**, inspect the two customer turns, press **Chạy scene C5 giả lập**, then read the returned order ID, task success, proposal ID, and evidence. The API feature is disabled by default. Keep this local backend on `127.0.0.1`; its existing API does not authenticate callers.

### Positive-control scene and provenance

`dataset/generated/dev_scenarios/c5_order_confirm_single/scenarios/C5OK-007.json` is the one-scene corpus used by the UI. The customer first chooses SKU-XM-4L and requests a verified price/stock check, then confirms a COD order after the readback. Its source manifest cites:

- `dataset/btc/catalog/products.json` for SKU-XM-4L and the 2,990,000 VND catalog price;
- `dataset/btc/catalog/promotions.json` for the COD-0 validity on 2026-11-16;
- `dataset/btc/schemas/tools.schema.json` for `order.create` inputs and result contract;
- `runs/c5/c5-order-confirm-20261116-02/full.jsonl` for the previous successful evaluation-fixture order in C5OK-007.

That prior run created order `OD600001` and generated pending proposal `ex_47721577d09690ca`. The dialogue and scenario are a positive control, not a guarantee that a future model run will repeat the exact outcome; if it does not create an order, the UI shows rejected tool reasons and evaluator failures. Review the proposal in the UI or run:

```powershell
$py = ".\.venv\Scripts\python.exe"
$db = "data/c5_orders_20261116.sqlite3"
& $py -m ecommerce_callcenter_agent.improvement.cli --db $db proposal show ex_47721577d09690ca
```

---

# C.5 theo đề bài gốc, và hiện trạng đối chiếu

## Yêu cầu chính thức, trích từ đề bài

Trích từ `docs/SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.pdf`, mục **C.5. Cơ chế cải tiến theo
thời gian** (rút text từ chính tệp PDF trong repo, không phải từ tài liệu tổng hợp nội bộ):

> Ràng buộc: KHÔNG được huấn luyện lại / fine-tune mô hình. Mọi cải tiến phải đến từ dữ liệu,
> bộ nhớ, prompt/kịch bản và cách điều phối.
>
> **Nguồn feedback — M1** thu ít nhất 2 trong số: kết quả cuộc gọi (chốt / hẹn lại / từ chối) ·
> điểm chấm tự động từ bộ đánh giá · nút 👍/👎 của nhân viên trên từng gợi ý mà hệ thống đưa ra ·
> việc khách phải nhắc lại thông tin.
>
> **Cơ chế cải tiến — M1 hiện thực ít nhất 1, M2 ít nhất 2:**
> 1. *M1 Knowledge Gap Loop* (dễ nhất, nên chọn đầu tiên) — câu hỏi agent không trả lời được sẽ
>    tự động ghi lại thành danh sách thiếu sót → bổ sung vào tài liệu → tự động thêm vào bộ test
>    để lần sau không tái phạm.
> 2. *M1 Exemplar Bank* — cuộc gọi chốt đơn thành công được lưu thành ví dụ mẫu, lần sau gặp
>    tình huống tương tự thì lấy ra làm few-shot.
> 3. *M2 Reflection* — sau mỗi cuộc gọi, agent tự viết "bài học rút ra" có cấu trúc, được kiểm
>    tra rồi mới ghi vào bộ nhớ.
> 4. *M2 A/B test kịch bản* — chạy song song 2 biến thể cách xử lý phản đối, so sánh tỷ lệ chốt,
>    giữ cái tốt hơn.
>
> **M1** Chứng minh bằng số: chạy hệ thống ở vòng 0, thu feedback, áp dụng cải tiến, chạy lại
> vòng 1 trên cùng một bộ test giữ nguyên, và trình bày chênh lệch. Chỉ cần 2 vòng là đủ.
> **M2** 3 vòng trở lên + phân tích trường hợp cải tiến gây hại.
>
> **M1** An toàn: thay đổi nào cần người duyệt trước khi áp dụng? **M2** Chống việc hệ thống học
> nhầm rằng "hứa đại cho khách chốt đơn" là chiến lược tốt · cơ chế quay lui khi chỉ số tụt.

Điều này quan trọng vì nó hẹp hơn nhiều so với danh sách 12 mục thường được dùng để mô tả C.5
trong các tài liệu nội bộ: đề bài yêu cầu **2 nguồn feedback + ≥1 cơ chế + 2 vòng + người duyệt**
cho M1, và **≥2 cơ chế + ≥3 vòng + phân tích cải tiến gây hại + chống học lệch + quay lui** cho M2.

## Ma trận đối chiếu

| Yêu cầu | Hiện trạng | Bằng chứng | Khoảng trống |
|---|---|---|---|
| Nguồn 1 · kết quả cuộc gọi | **Đã triển khai, đã kiểm thử** | `improvement/feedback.py::ingest_feedback` đọc `order.create`/`schedule.callback` từ trace; `feedback_events.source_type='call_outcome'` | — |
| Nguồn 2 · điểm chấm tự động | **Đã triển khai, đã kiểm thử** | cùng hàm trên, dùng `evals.reference_eval.check_call`; `source_type='auto_eval'` | — |
| Nguồn 3 · nút 👍/👎 của nhân viên | **Đã triển khai (vòng này)** | `POST /improvement/feedback` với `kind=answer_rating`; bảng `operator_feedback`; tab Phản hồi | Chưa đặt nút 👍/👎 ngay cạnh từng gợi ý trong màn Telesales |
| Nguồn 4 · khách phải nhắc lại | **Triển khai một phần (vòng này)** | `kind=repeat_question` lưu được và lọc được | Chưa phát hiện tự động từ hội thoại; hiện do nhân viên ghi nhận |
| Cơ chế · Exemplar Bank (M1 #2) | **Đã triển khai, đã kiểm thử** | `candidates.py`, `extraction.py`, release bất biến + CLI | — |
| Cơ chế · Knowledge Gap Loop (M1 #1) | **Đã triển khai (vòng này)** | `improvement/gaps.py`, bảng `knowledge_gaps`/`gap_evidence`, `GET/POST /improvement/gaps*`, tab Thiếu hụt tri thức | "Tự động thêm vào bộ test": ca kiểm thử được **sinh và lưu** kèm gap, nhưng việc ghi vào thư mục kịch bản hồi quy vẫn là bước thủ công |
| Cơ chế · Reflection (M2 #3) | **Đã triển khai (vòng này)** | `improvement/lessons.py`, bảng `lessons`/`lesson_evidence`/`skill_candidates`, `GET/POST /improvement/lessons*` và `/skills/{id}/review`, tab Bài học | Kỹ năng được duyệt là bản nháp trong DB; việc ghi thành `SKILL.md` và nạp vào agent vẫn là bước thủ công kèm restart |
| Cơ chế · A/B kịch bản (M2 #4) | **Đã triển khai (vòng này)** | `improvement/quality_gate.py`, bảng `experiments`/`experiment_metrics`, `GET/POST /improvement/experiments*`, tab Kịch bản | Giao diện tạo kịch bản và đọc kết quả; việc **chạy** hai nhánh vẫn qua CLI đánh giá, rồi nộp số đo vào `/results` |
| 2 vòng + cùng bộ test đóng băng | **Đã triển khai (vòng này)** | hai vòng cũ nhập được thành `experiment` có `dataset_hash`; cổng chất lượng cho kết quả `fail` đúng như lịch sử dự án | Hash bộ dữ liệu do người nộp khai, hệ thống chỉ ghim lại để so vòng sau |
| Người duyệt trước khi áp dụng | **Đã triển khai, đã kiểm thử** | `review_decisions`, `POST /improvement/proposals/{id}/review`; gap chỉ khép được khi có nguồn chính thức | Người duyệt là nhãn tự khai, không phải danh tính đã xác thực |
| Quay lui khi chỉ số tụt | **Triển khai một phần** | `activation_log` + `active_release` + CLI rollback; `GET /improvement/releases` cho giao diện đọc lịch sử kích hoạt | Không có quay lui tự động theo ngưỡng; nút rollback vẫn không có trên giao diện (cố ý: đổi release cần restart) |
| Chống học lệch ("hứa đại để chốt") | **Đã triển khai, đã kiểm thử** | thêm cổng `no_guardrail_change` trong `promotion_review`: bài học kiểu "cứ hứa giao sớm", "bỏ qua guardrail", "không cần duyệt", "cấp quyền gọi thêm tool", "giảm giá thêm" đều bị chặn trước khi thành kỹ năng | — |

## Những gì vòng này thêm vào

**Dòng tín hiệu thứ hai — phản hồi của người vận hành.** Bảng `operator_feedback` (migration
`002_operator_feedback.sql`) nhận năm loại: `answer_rating` (👍/👎 trên một gợi ý),
`knowledge_gap`, `wrong_answer`, `repeat_question`, `handoff_reason`. Nó là một bảng riêng chứ
không phải mở rộng `feedback_events`, vì bảng kia mô tả tín hiệu của một lần chạy bộ đánh giá
(`run_id`, `scenario_id`, `call` đều NOT NULL, lại đang bị khóa ngoại và hai trigger bất biến
ràng vào), còn phản hồi vận hành trỏ vào một hội thoại thật. Endpoint đọc hợp nhất hai dòng và
trả thêm `evaluation_signals` để giao diện nói đúng rằng C.5 đang chạy trên hai nguồn.

**Knowledge Gap Loop.** `improvement/gaps.py` gom các lần báo về một nhóm bằng `question_key`
(bỏ dấu, bỏ từ dừng, sắp xếp từ khóa) — xác định bằng code, không bằng LLM, nên lặp lại được.
Hai nguyên tắc được cài vào chứ không chỉ viết ra:

* *Không phải lỗi nào cũng là thiếu tri thức.* Chỉ `knowledge_gap` và `wrong_answer` mở được
  gap. "Khách phải nhắc lại" là lỗi dùng bộ nhớ: thêm tài liệu không sửa được gì, nên nó ở lại
  dòng phản hồi và là đầu vào của Reflection: nó mở ra bài học
  `repeat_question:memory_usage_failure`, không mở ra gap.
* *Khép gap phải có nguồn.* `status=resolved` bị từ chối ở cả API và store nếu không có ít nhất
  một `policy_source_refs`. Khi khép, hệ thống sinh một ca kiểm thử hồi quy lưu cùng gap; ca đó
  **không** ghi vào bộ đánh giá đóng băng của BTC, vì một ca sinh từ dữ liệu vận hành mà nằm
  trong tập holdout thì tập đó không còn độc lập.
* Gap đã khép mà gặp lại thì **tự mở lại**: bằng chứng mới nói rằng nó chưa dứt.

**Biên PII của kho cải tiến.** `mask_for_improvement()` dùng lại guardrail của chat rồi che
mạnh hơn: tên khách do người thứ ba nhắc ("khách tên …", "tên khách là …") cũng bị che, vì dữ
liệu ở kho này dùng cho mọi khách và không có vault nào để giải mã lại. Lớp chặn cuối nằm trong
model: `OperatorFeedback` từ chối bất kỳ chuỗi còn cú pháp token nội bộ.

**Ví dụ tốt, đọc được từ giao diện.** Exemplar Bank đã có backend từ trước nhưng không có màn
nào đọc nó. Vòng này thêm `GET /improvement/exemplars` và `GET /improvement/releases`: danh
sách exemplar kèm tình huống, lý do được chọn, và nó đang nằm trong bản phát hành nào — cùng
lịch sử kích hoạt và cảnh báo rằng đổi bản phát hành cần restart. Hai endpoint chỉ đọc; không
có nút nào sửa release từ giao diện, vì release là bất biến theo thiết kế cũ và việc kích hoạt
đi qua CLI.

**Reflection, nhưng không có câu nào do mô hình nghĩ ra.** Đề bài viết "agent tự viết bài học
rút ra, **được kiểm tra** rồi mới ghi vào bộ nhớ". Một bài học sai sẽ được đem dạy agent trong
mọi cuộc gọi sau đó, nên `improvement/lessons.py` dựng bài học từ chính bằng chứng người vận
hành đã ghi: loại lỗi quan sát được, hành vi mong đợi, hội thoại nó xảy ra. Phần "rút ra" là
việc gom các lần giống nhau theo `lesson_key = loại:nguyên_nhân_gốc` và diễn đạt thành câu có
cấu trúc — xác định bằng code, chạy lại lần nào cũng ra kết quả ấy, kiểm thử được.

Một bài học **không** tự thành kỹ năng. Nó phải qua `promotion_review`, sáu cổng quyết định
bằng dữ liệu đang có:

* `generalisable` — một lần gặp có thể là chuyện riêng của một cuộc gọi; cần ≥ 2 lần, hoặc một
  lần nhưng rủi ro cao.
* `has_applicability` — phải nói rõ áp dụng khi nào, không được là lời khuyên chung.
* `no_personal_data` — dữ liệu cá nhân không bao giờ thành kỹ năng toàn hệ thống.
* `no_guardrail_change` — chặn cứng mọi "kỹ năng" nới guardrail, bỏ bước duyệt, tự cấp quyền
  gọi tool hay hứa thêm quyền lợi. Đây là cổng chống đúng kiểu học lệch đề bài nêu tên.
* `no_name_conflict`, `root_cause_known`.

Qua hết sáu cổng thì cũng chỉ thành **ứng viên** chờ người duyệt, và kể cả được duyệt thì vẫn
là bản nháp trong DB: `knowledge_gap` cố ý không sinh bài học (thiếu tài liệu thì bổ sung tài
liệu, không dạy agent thói quen mới), và 👍 cũng không sinh gì.

**Kịch bản A/B với một cổng chất lượng chạy được.** `improvement/quality_gate.py` giữ hướng tốt
của từng chỉ số, danh sách chỉ số bắt buộc, biên an toàn (`guardrail_violation_rate` không được
xấu đi chút nào), biên nghiệp vụ và biên chi phí. Nó được kiểm chứng ngay trên lịch sử của
chính dự án: nhập số đo vòng C.5 cũ vào thì cổng trả `fail` với lý do "task_success_rate xấu đi
0.0615, vượt biên 0" và "repeat_question_rate xấu đi 0.041, vượt biên 0.02" — đúng kết luận mà
`docs/C5_EXPANDED_EXPERIMENT.md` đã viết bằng tay. Thiếu chỉ số bắt buộc thì kết quả là
`incomplete`, không phải `pass`: không có số thì không được coi là đạt.

## Giới hạn còn lại

* Sáu tab của màn Bài học & Cải tiến đều chạy trên API thật. Những việc **cố ý** không đưa
  lên giao diện: kích hoạt/quay lui release, chạy hai nhánh của một kịch bản, và ghi kỹ năng
  đã duyệt thành `SKILL.md`. Cả ba đều cần restart hoặc chạy đánh giá, nên vẫn qua CLI; giao
  diện nói rõ điều đó thay vì có một nút không làm được việc.
* Không có job/worker cho đường offline: gom nhóm gap và rút bài học chạy đồng bộ trong request
  (xác định, chi phí ~micro giây), còn việc rút exemplar vẫn chạy qua CLI.
* `GET /improvement/feedback` phân trang bằng `limit`/`offset`, chưa có con trỏ ổn định.
* Quyền: `reporter_id` và `resolved_by` là nhãn tự khai. Hệ thống ghi nhận, không xác thực.
