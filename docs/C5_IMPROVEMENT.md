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
$py = ".\.venv-rag-cpu\Scripts\python.exe"
$db = "data/improvement.sqlite3"
$dev = "dataset/generated/dev_scenarios/c5_orders_confirm_20261116/scenarios"
$run = "dev-20261111-01"
$out = "runs/c5/development"

& $py -X utf8 scripts/run_c5_eval.py `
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
& $py -X utf8 scripts/c5_extractor_smoke.py --db $db --trace runs/c5/development/full.jsonl `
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
& $py -X utf8 scripts/run_c5_eval.py --scenarios $frozen --release baseline `
  --run-id c5-round0 --out runs/c5/round0 --db $db
& $py -X utf8 evals/reference_eval.py --scenarios $frozen `
  --trace runs/c5/round0/full.jsonl --out runs/c5/round0/report.json

& $py -X utf8 scripts/run_c5_eval.py --scenarios $frozen --release c5-v1 `
  --run-id c5-round1 --out runs/c5/round1 --db $db
& $py -X utf8 evals/reference_eval.py --scenarios $frozen `
  --trace runs/c5/round1/full.jsonl --out runs/c5/round1/report.json
& $py -X utf8 scripts/compare_c5_runs.py --scenarios $frozen `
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
$py = ".\.venv-rag-cpu\Scripts\python.exe"
$db = "data/c5_orders_20261116.sqlite3"
& $py -m ecommerce_callcenter_agent.improvement.cli --db $db proposal show ex_47721577d09690ca
```
