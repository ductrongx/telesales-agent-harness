# RAG generalization and benchmark-overfitting audit

## Executive finding

R9's BTC gains do not transfer evenly to independent policy questions. The largest transfer failure is answerability: on BTC, the full R9 gate raises unanswerable abstention from 75% to 100%; on development, it does not improve abstention over the original baseline (30% vs. 30%), raises false-abstention from 4.5% to 9.1%, and lowers extractive source coverage. R9 audit query expansions raise BTC restricted Recall@5 from 20% to 100%, but provide no retrieval gain over metadata-only on development (both 100%). This is strong evidence that the expansion list was fitted to BTC failures.

I removed the query expansions from the default audit path and made the brittle answerability gate opt-in (`answerability_gate=False` by default). The selected configuration is metadata-only. This reduces BTC restricted Recall@5 back to 20%, so B7 is not resolved by the selected generalization-oriented configuration. No broad replacement evidence-sufficiency rule was justified by development results; B8 remains unresolved. The former R9 behavior remains reproducible as an ablation, not as the selected default.

## Dataset and blinding

`outputs/rag/generalization/build_dataset.py` authored questions from policy content and titles only. No question-generation model was used, so no RAG implementation, R9 rules, benchmark failures or BTC labels were supplied to a generation model. The original BTC evaluator and ground truth were not modified.

The set has 100 items: 20 single-hop, 15 multi-hop, 10 version-conflict, 10 numeric, 20 restricted and 25 unanswerable. The 40-question development split contains 8/6/4/4/8/10 by those types; held-out has 12/9/6/6/12/15. It includes supported and unsupported attributes, paraphrase families held together across the split, unseen entities (for example Bosch CleanAir Z9), ambiguous missing-entity requests, hard negatives and explicit policy limitations. The deterministic split has zero family overlap. Source IDs and supported expected-answer text were checked against a fresh ingestion; restricted labels were checked against source classification; unanswerable items were reviewed against the complete policy index. The frozen held-out question hash is recorded in `split_manifest.json` and `selected_config.json`.

## Ablation protocol

All runs use Jina v3 Hybrid, `call_date=2026-10-15`, top-k 5, CPU and the unchanged `evals/reference_eval.py::rag_eval`. Each ablation runs on all 60 BTC questions and the 40-question development set. A configuration was selected using only development restricted Recall@5, then lower false-abstain and higher Recall@5. `metadata_only` was selected and frozen before the held-out run. The held-out set was run once with that frozen configuration.

| Configuration | BTC R@5 | BTC restricted R@5 | BTC unanswerable abstain | Dev R@5 | Dev restricted R@5 | Dev unanswerable abstain | Dev false-abstain | Dev extractive source coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original baseline | 93.2% | 20.0% | 75.0% | 91.4% | 87.5% | 30.0% | 4.5% | 81.8% |
| Restricted metadata only | 93.2% | 20.0% | 75.0% | 94.3% | 100.0% | 30.0% | 4.5% | 77.3% |
| Metadata + audit expansion | 100.0% | 100.0% | 75.0% | 94.3% | 100.0% | 30.0% | 4.5% | 77.3% |
| Metadata + sufficiency gate | 93.2% | 20.0% | 100.0% | 94.3% | 100.0% | 30.0% | 9.1% | 72.7% |
| Full R9 | 100.0% | 100.0% | 100.0% | 94.3% | 100.0% | 30.0% | 9.1% | 72.7% |

BTC multi-hop full Recall@3 is 50.0% for baseline/metadata-only and 58.3% with the R9 expansion; development multi-hop full Recall@5 is 100% for every variant. The expansion therefore improves the specific BTC ranking target without improving development retrieval. The gate's BTC abstention gains also fail to transfer: all variants abstain on only 30% of development unanswerables, while the gate adds false abstentions.

The selected metadata-only held-out result is: Recall@5 89.3%; multi-hop full Recall@3 77.8% and @5 88.9%; restricted Recall@5 75.0%; unanswerable abstain 40.0%; restricted abstain 16.7%; false-abstain 12.1%; extractive source coverage 81.8%; latency p50/p95 270/311 ms. Failures are enumerated by question in `failure_analysis.json`. This result is not acceptable for a high-confidence refusal policy: most held-out restricted requests did not abstain.

Latency is measured per `PolicyPipeline.answer()` after passage preparation. The original shared-rank baseline has lower measured latency because it ranks one pool once; the separated public/audit channel ranks twice. p95 is variable on this CPU run and should be treated as a local comparison, not a service-level guarantee.

## Audit of R9 rules

- `_audit_query()` originally appended hand-selected synonym blocks for margin/import cost, supplier, floor price, discounts and a date-plus-promotion phrase. Each block corresponds closely to one of Q52–Q56. It doubled the raw query as well. It changed BTC restricted Recall@5 by +80 percentage points, while adding no restricted recall on the independent dev set. Those expansions have been removed from the default path; the old expansion is preserved only in the ablation harness for exact comparison.
- `evidence_sufficiency()` contains a fixed eight-name entity allowlist (`sharp`, `chicco`, `toyota`, `kangaroo`, `runlite`, `airpure`, `pigeon`, `spectra`) and a narrow compatibility vocabulary. That misses unseen entities and alternate relation wording; it does not verify general requested-attribute coverage. The gate is now opt-in and was not selected for default runtime because its development false-abstain and source-coverage regressions outweigh its lack of abstention gain there.
- The R9 audit candidate projection is metadata-only: safe document/section title and chunk ID, with restricted body text blank. Public ranking is computed separately. No R9 QID, expected-answer or relevant-chunk-ID routing was found.
- Existing pre-R9 code still has corpus-specific projection and answer rules: `_projection()` branches on IDs such as `NB-02` and `KM-06`, and the warranty answer path checks `CL-04`/`BH-02`. `refusal_reason()` uses broad lexical triggers such as discount/promotion terms plus a future date. These are existing reviewed corpus policy rules, not new R9 QID routing, but they need policy-level tests before generalizing the corpus.

## Evaluation interpretation

The unchanged reference evaluator reports retrieval and abstention only; it does not score expected-answer correctness or actual agent responses. `answer_evidence_coverage` in these artifacts is a transparent extractive proxy: every labeled source chunk's full text must occur in the returned extractive answer. It is not semantic answer correctness, version-choice accuracy, citation quality or LLM agent quality. No generation LLM was called. Restricted leakage checks scan all eight raw restricted source sections, the sanitized index and all 11 result files: restricted index bodies are empty, no restricted IDs appear in public result IDs, and no raw restricted body matched an answer. Audit results expose IDs only.

## Artifacts

- Dataset: `independent_all.json`, `development.json`, `heldout_frozen.json`, `source_validation.json`, `split_manifest.json`.
- Runs and raw outputs: `runs/<ablation>/<btc|development|heldout>/`.
- Metrics/comparison: `ablation_summary.json`, `metric_comparison.json`, `failure_analysis.json`.
- Config and security: `experiment_config.json`, `selected_config.json`, `security_validation.json`.
- Reproduction: run `build_dataset.py`, then `run_ablations.py` with `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` in the configured offline environment. The runner replays the pre-refactor R9 expansion and gate only in their named ablation variants.

## Remaining work

Do not mark B7/B8 resolved from these results. The independent set has 22 unanswerable families and 10 restricted families, so this is a stronger check than the BTC set but still not a broad product-policy sample. B7 needs a metadata representation/classifier that generalizes to unseen sensitive topics without restoring BTC-specific expansions. B8 needs an evidence checker that covers arbitrary entities, requested attributes, relations, negative evidence and applicability while reducing false abstentions. Add a larger independent set with more policy families and separately evaluate real generated agent answers before enabling a replacement gate by default.
