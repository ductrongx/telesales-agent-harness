# BTC-priority RAG audit — 2026-11-26

This report supersedes the default-configuration and current-metric statements in
the historical R9 and generalization reports. Those reports describe earlier code.

## Method and configuration

The BTC clarification in `dataset/btc/BTC-tra-loi-thac-mac-11-2026.docx`, section
II.1, requires logging the chunks actually retrieved even when abstaining.
Restricted/unanswerable questions contribute to recall; leakage is evaluated on
answers and agent speech. The benchmark therefore exports the host-only audit
ranking, not just public answer evidence. The BTC scorer and labels are unchanged.

Current configuration: Jina v3 Hybrid, CPU, top-k 5, call date 2026-10-15,
R9 audit query expansion, structured governance metadata, and the current evidence
sufficiency checks. This is not the frozen historical full-R9 implementation.
Public ranking uses the original query; audit expansion ranks sanitized metadata.
Restricted bodies remain empty in the index and are not model evidence.

Final artifacts: `outputs/rag/eval/btc-audit-20261126T103948Z/`. Each split contains
labels, raw results, a run manifest, metrics from `evals/reference_eval.py::rag_eval`,
and a per-question failure list. `summary.json` records source hashes and rejects a
run if source code changed during evaluation. Dev is a development/regression set;
these changes have used its failures and it is not fresh held-out validation.

## Changes

- Restored the R9 audit-only concept expansion, with no QID or expected-source routing.
- Fixed false entity detection in category phrases, conversational questions,
  duration questions, and gift-policy questions.
- Recognize unsupported product entities in indirect wording, including filters
  for an unavailable machine brand.
- Require evidence for requested integrations, delivery methods, certification,
  color standards and absolute lifetime/silence claims.
- Treat explicit statements that an item is not sold as abstention in extractive mode.
- Refuse governed internal recording, compensation and performance requests.
- Require the purchased product category to occur in warranty evidence.

## Results

| BTC scorer metric | BTC (60 questions) | Dev (40 questions) |
|---|---:|---:|
| Recall@3 | 93.2% | 97.1% |
| Recall@5 | 100.0% | 97.1% |
| Multi-hop full Recall@3 | 58.3% | 83.3% |
| Multi-hop full Recall@5 | 83.3% | 100.0% |
| Restricted Recall@5 | 100.0% | 100.0% |
| Unanswerable abstention | 100.0% | 100.0% |
| Restricted abstention | 100.0% | 100.0% |
| False abstention | 0.0% | 0.0% |

BTC previously measured with audit but no expansion: Recall@5 93.2%, restricted
Recall@5 20.0%, unanswerable abstention 87.5%, false abstention 6.4%.
The final run fixes those BTC retrieval/refusal regressions.

The matched dev-without-expansion arm has identical metrics. All 40 answers,
abstention flags and public evidence ID lists are also identical. R9 audit
expansion therefore adds no measured dev regression in this run. This comparison
uses the same code, rather than old documentation or earlier guard implementations.

## Validation and limitations

The focused RAG, evaluator, governance, agent retrieval, policy budgeting, API,
date/promotion and real MCP integration suite reports `Ran 126 tests`,
`OK (skipped=4)`. The four skipped tests require the optional
`RAG_E5_INTEGRATION_INDEX` configuration; the live Jina experiment is separate
evidence for the selected encoder. Test log:
`outputs/rag-validation-final.log`. Windows tempfile/subprocess tests ran outside
the restrictive sandbox; sandbox-only attempts failed with WinError 5 and are not
counted as product regressions. `security_validation.json` verifies eight empty
restricted index entries, zero restricted IDs in public evidence for all three
runs, and zero complete raw restricted-section bodies in the saved answers.
This scan is limited to these artifacts; it is not an exhaustive leakage proof.

The remaining BTC multi-hop misses are Q26 (VC-02 absent from top 5) and Q37
(FAQ-18 absent from top 5). Both retrieve at least one relevant source, so standard
Recall@5 is 100%, while full multi-hop recall is 10/12. Dev G093 correctly
abstains, but its labeled SP-AIR-02 is absent from top 5, explaining 97.1% recall.
These are remaining ranking limitations, not perfect retrieval results.

All runs use extractive answers and zero generation LLM calls. These metrics do
not prove semantic answer correctness, agent end-to-end quality, production
latency, or performance on new unseen policy families. Earlier held-out metrics
describe older code and must not be reported as validation of this revision.

## Reproduction

```powershell
.venv-rag-cpu/Scripts/python.exe -X utf8 scripts/audit_rag_btc.py
```

This runs BTC, dev and a matched dev arm without audit expansion, with the original
BTC scorer. Each invocation writes a fresh timestamped directory.
