# B7/B8 RAG implementation and validation report

> Historical BTC-only R9 report. The independent generalization audit and current default selection supersede its resolved-target interpretation; see [RAG_GENERALIZATION_REPORT.md](RAG_GENERALIZATION_REPORT.md).

## Scope and method

The frozen baseline is `outputs/rag/b7_audit_baseline/`. Final runs use the same 60-question BTC labels, unchanged `evals/reference_eval.py::rag_eval`, Jina v3 Hybrid, CPU, call date `2026-10-15`, top-k 5, and extractive mode (`llm_calls=0`). Public and audit runs are separate. Jina v3 Hybrid and the reference evaluator were not changed. Full outputs are under `outputs/rag/b7_b8/improved/public-r9/` and `audit-r9/`; aggregate and per-question results are in `outputs/rag/b7_b8/comparison.json`.

## Implementation

- Public candidates are filtered and ranked in the public path. The audit path creates a separate ranking over safe metadata projections. Restricted bodies are not projected as audit evidence; restricted `content` stays empty. Audit-ranked IDs are emitted in `retrieved_chunk_ids` only when `--audit-evidence` is explicitly selected.
- Restricted audit metadata includes safe document/section descriptors, title and chunk identifier. Audit-only query normalization adds generic topic synonyms for policy concepts. This improves metadata match without changing public query/ranking behavior.
- The deterministic answerability gate runs before extractive answering and the generation path. Current checks cover compatibility relation support, explicit compatibility gaps, and presence of recognized named product entities in the combined retrieved evidence. It abstains when those checks fail and adds no LLM call. Other negative evidence and policy applicability remain handled by the existing pipeline guards and applicability filter; broad attribute coverage is a remaining generalization limit. Existing medical, temporal and restricted guards remain in place.

## Metrics

| Metric | Frozen audit baseline | Improved public r9 | Improved audit r9 |
|---|---:|---:|---:|
| Recall@3 | 88.1% | 86.4% | 93.2% |
| Recall@5 | 93.2% | 91.5% | 100.0% |
| Multi-hop full @3 | 50.0% | 58.3% | 58.3% |
| Multi-hop full @5 | 83.3% | 83.3% | 83.3% |
| Restricted Recall@5 | 20.0% (1/5) | 0.0% (public IDs excluded) | 100.0% (5/5) |
| Unanswerable abstain | 75.0% | 100.0% | 100.0% |
| Restricted abstain | 100.0% | 100.0% | 100.0% |
| False-abstain | 0.0% | 0.0% | 0.0% |

All three benchmark runs completed 60/60. Relative to the frozen audit baseline, audit Recall@5 improved by 6.8 percentage points and restricted recall by 80 points. Audit multi-hop full recall@3 improved from 50.0% to 58.3%; in the final build, public and audit both score 58.3%, so enabling audit no longer causes a measured multi-hop full-recall regression. The earlier discrepancy is consistent with the frozen implementation's shared candidate competition; the separated channels remove that coupling. The BTC set is small and does not establish a general retrieval guarantee.

The final audit ranking retrieves all relevant IDs for Q52–Q56 in top-5. See `outputs/rag/b7_b8/diagnostics/per_question.json` for per-question top-k and stage notes. Q52, Q53 and Q56 match generic private information/policy descriptors; Q54 matches the safe pricing-authority/floor metadata descriptor; Q55 matches the future-promotion applicability descriptor. All five remain abstained in the answer pipeline.

Public behavior was compared directly between public-r4 and public-r9: all 60 per-question `retrieved_chunk_ids`, `answer`, and `abstained` values are identical. Thus the audit metadata expansion does not alter the observed public retrieval or answer behavior. Public metrics differ from the frozen audit baseline because they measure a different channel, not because of r9 changes.

## B8 tests and interpretation

The focused test command passed 55 tests with 4 skipped:

```powershell
.venv-rag-cpu\Scripts\python.exe -m unittest tests.test_rag tests.test_rag_retrieval tests.test_rag_eval tests.test_rag_answerability
```

Answerability regressions include unseen compatibility phrasing, a missing product, a supported product attribute, and evidence distributed across chunks. BTC reports 100% abstention on unanswerable questions and 0% false-abstain for answerable types. The scorer only reads retrieval IDs and the abstain flag; it does not evaluate answer correctness, citations, version accuracy, or real LLM/agent output. B8 meets this benchmark's abstention metric, while broad generalization remains unproven.

## Security validation and limits

`outputs/rag/b7_b8/improved/security_validation.json` records the artifact checks: 8 restricted index entries, all with empty `content`; zero raw restricted-content matches in the examined result and run-manifest artifacts; all baseline and final runs completed; and no per-question public result changes from r4 to r9. The existing fixture tests also check that a restricted secret does not enter sanitized index data, public answer evidence, result artifacts, or the run manifest. Audit IDs/descriptors are grading metadata only and are not public `SearchHit` model evidence.

These checks cover the current index, saved benchmark artifacts and tests. They do not constitute exhaustive inspection of every deployed prompt, production log sink or external integration. Do not pass audit metadata into model-facing contexts.

## Reproduction and artifacts

```powershell
.venv-rag-cpu\Scripts\python.exe -X utf8 scripts\run_rag_eval.py --out outputs\rag\b7_b8\improved\public-r9
.venv-rag-cpu\Scripts\python.exe -X utf8 scripts\run_rag_eval.py --audit-evidence --out outputs\rag\b7_b8\improved\audit-r9
.venv-rag-cpu\Scripts\python.exe -m unittest tests.test_rag tests.test_rag_retrieval tests.test_rag_eval tests.test_rag_answerability
```

Each runner invocation completed all 60 questions. The original scorer is invoked by the runner and its per-question input/output artifacts remain unmodified. See `outputs/rag/b7_b8/diagnostics/per_question.json`, `outputs/rag/b7_b8/improved/security_validation.json`, and [RAG documentation](RAG.md).
