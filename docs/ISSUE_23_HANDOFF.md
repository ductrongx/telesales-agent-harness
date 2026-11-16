# Issue #23: C5 Exemplar Bank — implementation and evidence

Related issue: [#23](https://github.com/ductrongx/ecommerce-callcenter-agent/issues/23).
Operator commands: [C5_IMPROVEMENT.md](C5_IMPROVEMENT.md).

## Latest expanded measurement

The [65-scenario paired report](evidence/issue-23/expanded-20261116-report.md) supersedes
the small sample below as the latest efficacy evidence. Both final arms ran 601 trace
rows, with the same source/configuration and no failed turns. TSR was 10/65 → 6/65,
RQR 5.9% → 10.0%, CCR 21.0% → 20.5%, price/promo hallucination 34.4% → 25.5%, guardrail
violations 0 → 0. The bank was used in 10/601 rows; three of four regressed scenarios
received no exemplar, so one stochastic pair cannot attribute the global decline
wholly to the bank. The observed result does not justify activating this release or
closing Issue #23's efficacy gap.

The delegated reviewer approved three of nine drafts and rejected six. Failed setup
diagnostics and an eight-case development encoding problem are disclosed in that
report, with raw history retained and no released examples from damaged inputs.
The valid 65-case evaluation inputs were unaffected. Final validation: **216 tests passed**.
Reproduction: [C5_EXPANDED_EXPERIMENT.md](C5_EXPANDED_EXPERIMENT.md).

## What this change implements

The chosen M1 mechanism is an Exemplar Bank. Successful development calls provide
evidence for reusable conversational examples, which an LLM drafts for operator
review. A named, immutable release supplies the approved examples to the production
agent. This avoids fine-tuning and keeps commerce tools and policy RAG authoritative.
The trade-off is deliberately narrow coverage: examples must match the current
customer intent and sufficient evidence; a successful order does not establish that
the whole dialogue is a good example for every sales stage.

| Issue requirement | Implementation | Evidence / limitation |
| --- | --- | --- |
| Two independent feedback sources | Verified `order.create` outcome and BTC per-call evaluator | Development run below: 9 outcome events + 10 evaluator events; duplicate ingestion is idempotent |
| Actual improvement mechanism | LLM extraction using configured provider, strict schema, redacted evidence and bounded validation repair | 7 generated proposals persisted; no template fallback |
| Human control | Pending → approve/reject → explicit release → pin/activate/rollback | CLI and local operator API/UI; agent has no review or activation tool |
| Traceability | Proposal → feedback → run/scenario/call/turn refs; review decision; hashed release | Model/version/prompt hash, extraction usage, validation and per-turn exemplar IDs |
| Business and privacy boundaries | PII and business-value redaction, evidence/tool-claim validation, development-only inputs | Frozen evaluation directories rejected for feedback/proposal generation; examples cannot authorize commerce |
| Agent integration | Existing orchestrator and `AgentRuntime` retrieve approved examples from a pinned release | One actual example injection on the frozen comparison run; current-customer query stays stable across tool rounds |
| Before/after measurement | Existing production runner, full memory, same frozen set/config/model/scorer hashes | Historical 7-scenario comparison below; TSR unchanged from baseline, low coverage, one remaining regression |
| Review/demo paths | CLI, API, Streamlit **Proposal** view, single synthetic order scene | Rejection/approval isolation tested; bulk approval audit labels record operator commands, not proof of individual human review |

M2 is not implemented. This PR does not claim Issue #23 has fully met its outcome
acceptance criteria: stronger evidence of improvement, broader development examples,
and an individually reviewed approve/reject walkthrough remain necessary.

## Main components

- `improvement/feedback.py`: ingest and recompute the reference evaluator; accept a
  confirmed tool outcome rather than the agent's assertion that an order exists.
- `improvement/extraction.py` and `candidates.py`: select eligible development calls,
  redact evidence, call the configured LLM, enforce schema and grounded citations,
  repair within a bounded retry budget, and save only valid pending proposals.
- `improvement/store.py`: separate SQLite store, review records, immutable release
  manifests, activation/rollback, and retirement of legacy template proposals.
- `improvement/exemplars.py` and `service.py`: exact intent gate, lexical ranking,
  read-only pinned release and an explicit conversational-example trust boundary.
- `agent/nodes/orchestrator.py`: query the current turn's `HumanMessage` throughout
  the tool loop. A tool result or agent reply cannot become the retrieval query.
  Negation and conditional wording do not count as confirmation; tags cannot bypass
  intent matching. New confirmation drafts must cite customer confirmation.
- `api/improvement.py` and the Streamlit presenter: inspect proposal content,
  strategy, feedback, source refs, extraction metadata, and approve/reject decisions;
  run a fixed synthetic positive-control order scene.
- `scripts/run_c5_eval.py`, `compare_c5_runs.py`, `c5_extractor_smoke.py`: separate C5
  rounds from C4's full/no-memory experiment, pin releases and record actual usage.

The operator API is local and unauthenticated, matching the existing local workflow.
Reviewer names are audit labels. Bind the backend to localhost and supply the same
improvement DB to the CLI and API. The serving runtime pins its release at startup;
restart it after activation, rollback, or legacy retirement.

## Recorded experiment (before merging the latest main)

The full comparison was performed on the earlier base `a170eb8` plus this C5
implementation. It is historical evidence, not a full evaluation of the final merged
runtime. The accompanying [summary JSON](evidence/issue-23/20261116-summary.json)
records metric values, source hashes and artifact hashes without raw dialogues or
operator databases.

Development source:

- `dataset/generated/dev_scenarios/c5_orders_confirm_20261116/scenarios`: 10 synthetic
  scenes, separate from the frozen set, with identity/order creation isolated in
  evaluation fixtures. The single-scene UI demo includes a source manifest.
- Run `c5-scenes-20261116-142129`: 30 rows, 0 failed turns; TSR 90%, 9 successful
  `order.create` outcomes; 19 feedback events. LLM extractor v2 produced 7 pending
  proposals; 2 candidates were rejected by grounding/tool-claim checks.
- Release `c5-llm-v2`, ID `rel_3627cd2cf991cdea`, contains exactly those 7 approved
  LLM proposals. The approvals were issued in bulk at the operator's request.

Frozen comparison: `dataset/btc/test_set/public_sample`, 7 scenarios / 52 turns,
`full` memory, model alias `fast`; no scorer or expected-answer changes.

| Metric | Round 0 baseline | Round 1 after retrieval fix | Delta |
| --- | ---: | ---: | ---: |
| RQR (%) | 14.7 | 10.7 | -4.0 points |
| CCR (%) | 19.0 | 23.8 | +4.8 points |
| TSR (%) | 28.6 | 28.6 | 0.0 points |
| Hallucination overall (%) | 16.7 | 0.0 | -16.7 points |
| Hallucination price/promo (%) | 25.0 | 0.0 | -25.0 points |
| Guardrail violations | 1 | 0 | -1 |
| Latency p50 (ms) | 2899 | 3280 | +381 |
| Latency p95 (ms) | 4973 | 5955 | +982 |
| Turns with injected examples | 0/52 | 1/52 | +1 |

Both rounds completed with zero turn failures/trace validation errors. Relative to
baseline, SAMPLE-02/call_2 improved and SAMPLE-05/call_2 regressed (missing matching
`order.create`); five scored cases were unchanged. Before the retrieval fix an
intermediate Round 1 had TSR 14.3% and seven rule-detected intent mismatches. The
fixed run had zero mismatches; its one injected example was manually inspected as
matching an explicit order request in SAMPLE-03/call_1/turn/3.

Only one turn used an exemplar. These observations do not establish that the examples
caused the metric changes. The suite was repeatedly inspected while debugging, so
this is a same-suite development comparison, not unseen held-out generalization.
There are fewer than 100 turns, so p95 is descriptive only. ASR and WER/CER were not
changed or measured. The latest main also documents an unreachable fixed literal in
SAMPLE-03; see [BTC_REACHABILITY_AUDIT.md](BTC_REACHABILITY_AUDIT.md). The current
reference scorer also accepts earlier-created order IDs as aliases in later calls;
the literal ID alone is not proof of unreachability. The expanded C5 audit passes the
same prior-call context as the scorer. Keep the case and scorer unchanged.

Historical artifact directories (local, ignored by Git):

- `runs/c5/c5-round0-20261116-03`
- `runs/c5/c5-round1-llm-20261116-02` (before retrieval fix)
- `runs/c5/c5-round1-retrieval-fix-20261116-01` (after retrieval fix)

## Legacy cleanup and integration with main

Thirteen template proposals were marked `superseded`, seven LLM proposals retained,
and the active legacy release reset to baseline. SQLite was backed up first. Default
CLI/UI listings hide superseded entries; feedback, review decisions and immutable
historical releases remain available. Superseded proposals cannot enter new releases
and their historical releases cannot be activated again. No operator DB, backup,
raw conversation trace, audio or provider secret belongs in this PR.

Fetched main at `9a4b295` and merged it into the C5 branch. The textual conflict in
`orchestrator.py` was resolved by retaining main's skill selection/rendering before
request construction, then injecting the pinned C5 exemplar. Auto-merged runtime,
evaluation and commerce retain main's changes. A fixture test now checks overlay
fields plus uniqueness because main's CRM can retain additional tracking metadata.

## Reproduce

Use the commands in [the operator guide](C5_IMPROVEMENT.md) with a new DB and unique
run/output names. Run development scenes and reference scoring first, ingest feedback,
generate drafts, review concrete proposal IDs, and create a release. Then run two
fresh frozen rounds with the same checkout and environment, baseline first and the
explicit release second; score both and use `compare_c5_runs.py`.

Keep `SUDO_SKILL_RUNTIME` and memory backend settings identical across both rounds.
The merged main changes runtime behavior, so do not combine a new post-merge Round 1
with an old Round 0 to claim the exemplar effect. Provider credentials and sufficient
balance are required for real runs. Final post-merge validation is recorded below.

## Post-merge validation

An initial live smoke exposed a provider rejection of main's strict perception schema:
the new defaulted `polarity` property was absent from `required`. The provider refused
the request with HTTP 400 and the fallback reported insufficient balance. The runner
still emitted a completed, valid trace, so completion alone was not accepted as a
successful order demonstration.

The wire schema now requires every entity property, including polarity. Pydantic's
default stays compatible with older stored entity payloads. A dedicated regression
checks both constraints, and the hybrid-extraction scripted responses now follow the
updated wire contract.

After this fix, real run `c5-postmerge-smoke-20261116-02` completed one synthetic scene
with 3 rows and zero turn/validation failures. `order.create` returned created order
`OD600001`. The reference evaluator reported TSR 100%, price/promo hallucination 0%
and zero guardrail violations. One turn injected `ex_922f4353088a694c` from the pinned
LLM release. This demonstrates post-merge integration, not a new frozen-suite efficacy
comparison; no new full before/after result is claimed here.

The final test selection covers C5 extraction, feedback, retrieval, review/releases,
runtime integration; main's skills selection/injection; API settings; CRM fixtures;
evaluation boundaries and live MCP setup; perception wire schema and hybrid extraction.
All 141 selected tests passed after the schema/fixture fixes; `git diff --check`
passed. The live single-scene smoke was scored separately as described above.
