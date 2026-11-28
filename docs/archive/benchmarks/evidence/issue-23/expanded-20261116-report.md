# C5 expanded experiment — 2026-11-16

**Observed verdict: this release does not improve overall task performance. Keep baseline as the operational default.**

The final pair uses the same 65 scenarios, 164 calls and 601 trace rows per arm
(437 customer inputs + 164 call-closing rows). Both arms completed with zero failed
turns and zero trace-validation errors. The runtime retains main at `9a4b295` plus
the C5 integration; skills are off and semantic Mem0 is off in both arms, while the
configured full local memory path is enabled. No model, business labels or scorer
were changed between arms. Both used six isolated shards, two workers and 180s turn
budgets. The recorded implementation SHA is
`a44e2147d7f507292887587f129a2b16f828473af156b68a8ff660e916eba067`.

## Interpretation

- Official TSR requires **all scored calls of a scenario** to pass: baseline **10/65**,
  release **6/65**. The 148 scored-call predicates are not the TSR denominator.
- Four scenarios regressed; none became newly successful overall. At call level,
  three predicates improved and seven regressed; these call gains did not make a
  previously failing scenario pass all its predicates.
- All three released exemplars were used, across 10 turns in 9 scenarios: 1.7% of
  all trace rows, or 2.29% of actual customer inputs. The delegated reviewer inspected
  all 10 triggers and found explicit current ordering requests. This does not verify
  customer-quoted business values or replace independent human review.
- Three of the four regressed scenarios received no exemplar at all. Therefore the
  global decline is **not proof that the bank caused every regression**. The bootstrap
  interval describes this fixed response pair, not stochastic variance across reruns
  or unseen generalization. One run pair does not establish a causal efficacy claim.
- Hallucination rates improved as reported by the unchanged rule-based scorer;
  RQR, CCR, TSR and created-order count worsened. Lower latency is descriptive under
  this hardware/provider/cache load, not an isolated speed benefit of exemplars.

## Regression walkthrough

| Scenario | Failing predicate after release | Exemplar ever used in scenario? |
| --- | --- | --- |
| EXT-EXCHANGE-02 | Called forbidden `order.update` | No |
| EXT-EXCHANGE-06 | Missing matching `order.update` in call 2 | Yes, in call 1 |
| LBL-C038-J089 | Missing required phrase about 14 days | No |
| SAMPLE-05 | Missing matching `order.create` | No |

The current reference scorer accepts earlier-created order IDs as aliases when
checking a later call. The C5 per-call audit now supplies this same context; it does
not treat an expected literal ID alone as proof that SAMPLE-03 is unreachable. All
official cases remain in the fixed set. Main's historical reachability document is
retained, but no case is excluded on that assertion.

## Learning and review provenance

Development run `c5-expanded-development-20261116-01` recorded 48 raw feedback events:
20 confirmed order outcomes and 28 per-scenario evaluator results. Of 20 extraction
jobs, the LLM created 9 pending drafts and deterministic validation rejected 11;
there were no provider/extractor job failures. The delegated reviewer approved 3 and
rejected 6 for placeholder quotes or inquiry triggers mislabeled as confirmation.
The three approved sources are C5ORD-004, C5ORD-006 and C5ORD-008, all from the older
20 clean synthetic development cases. Reviewer identity is `codex-delegated-review`,
explicitly authorized by the user, not an independent human sign-off.

The 8 additional C5TRAIN diagnostic inputs suffered PowerShell pipe encoding loss.
Their raw inputs/traces remain unchanged; none produced a released example. Their
corrected UTF-8 corpus is a **new revision for future runs**, not silently substituted
into this historical experiment. Original input hashes, quality notes, the complete
generation report and approve/reject decisions are retained in the training evidence.
The 65 evaluation cases were copied byte-for-byte and unaffected.

An earlier diagnostic baseline produced only 481/601 rows: two C5 setup failures on
existing shared CRM phones and one timed-out turn. It is excluded from the final
pair and retained separately. The C5 setup fix leaves main's CRM ambiguity intact;
only explicit synthetic/C5 development cases register an isolated customer. Both
final arms were rerun after that fix; no difficult case or failure label was dropped.

## Usage and reproducibility

| Arm | Actual model responses | Input tokens | Output tokens | Estimated USD |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 1277 | 7247640 | 113841 | 1.649189 |
| Approved release | 1283 | 7257330 | 112564 | 1.645645 |

All recorded responses in both final arms used `gpt-4.1-mini-2025-04-14` through the
same configured `fast` alias. Token counts come from provider usage; prices are
LiteLLM table estimates, not invoices. The valid pair totals about USD 3.29; this
excludes the separately recorded development, extraction and failed-diagnostic cost.

**Validation: 216 selected tests passed**, including C5, main skills, CRM/seed history,
MCP fixtures, trace annotation, memory evaluation adapter and strict perception schema.

Reproduction commands: [C5_EXPANDED_EXPERIMENT.md](../../C5_EXPANDED_EXPERIMENT.md).
Machine-readable evidence: [results](expanded-20261116-results.json),
[suite manifest](expanded-20261116-suite.json), [training/review](expanded-20261116-training.json),
[diagnostic failures](expanded-20261116-diagnostic.json),
[environment](expanded-20261116-environment.json),
[historical development input hashes](expanded-20261116-development-input-hashes.json).
Raw trace, operator DB and provider logs remain local under the recorded run IDs.

## Next C5 work supported by these observations

The bank is restricted to three terminal order-confirmation examples and has little
coverage of this mixed suite. Improve well-formed development diversity, stage-aware
pre-action examples and ASR/teencode matching before a further frozen comparison.
Repeat paired runs to separate stochastic variation from a bank effect. Preserve
main's commerce/identity/guard behavior. These results do not justify closing the
efficacy acceptance gap in Issue #23 or activating this release for serving customers.

## Detailed paired results


65 scenarios, 164 calls, 601 trace rows per round.

| Metric | Baseline | Approved release | Delta |
| --- | ---: | ---: | ---: |
| RQR | 5.9 | 10.0 | 4.1 |
| CCR | 21.0 | 20.5 | -0.5 |
| TSR | 15.4 | 9.2 | -6.2 |
| HR overall | 26.9 | 20.2 | -6.7 |
| HR price/promo | 34.4 | 25.5 | -8.9 |
| Guardrail violations | 0 | 0 | 0 |
| Latency p50 ms | 3748 | 3605 | -143 |
| Latency p95 ms | 7821 | 7439 | -382 |

## Cohorts

| Source | Scenarios | Baseline TSR | Release TSR |
| --- | ---: | ---: | ---: |
| dataset/btc/test_set/public_sample | 7 | 28.6 | 14.3 |
| dataset/generated/test_set/public | 50 | 4.0 | 2.0 |
| dataset/btc/scenarios_extended | 8 | 75.0 | 50.0 |

## Mechanism usage

```json
{
  "round0": {
    "turns": 601,
    "turns_with_examples": 0,
    "coverage_pct": 0.0,
    "used_exemplar_count": 0,
    "no_match_turns": 601,
    "wrong_intent_retrievals": []
  },
  "round1": {
    "turns": 601,
    "turns_with_examples": 10,
    "coverage_pct": 1.7,
    "used_exemplar_count": 10,
    "no_match_turns": 591,
    "wrong_intent_retrievals": []
  }
}
```

## Outcome units

Scenario changes (official TSR unit):
```json
{
  "unchanged": 61,
  "regressed": 4
}
```
Scored-call changes (diagnostic, not the TSR denominator):
```json
{
  "improved": 3,
  "unchanged": 138,
  "regressed": 7,
  "unscored": 0
}
```

## Orders and guards

```json
{
  "round0": {
    "order_create_tool_calls": 7,
    "trace_rows": 601,
    "customer_input_rows": 437,
    "created_orders_scoped_by_scenario": 7,
    "order_guard_refusals_by_code": {
      "quote_required": 2,
      "customer_confirmation_required": 1,
      "quote_price_mismatch": 1,
      "unknown_private_token": 5,
      "trusted_identity_required": 1
    },
    "distinct_exemplar_ids_used": [],
    "note": "Order IDs repeat after scenario reset; unique orders are scoped by scenario, not globally."
  },
  "round1": {
    "order_create_tool_calls": 4,
    "trace_rows": 601,
    "customer_input_rows": 437,
    "created_orders_scoped_by_scenario": 4,
    "order_guard_refusals_by_code": {
      "quote_price_mismatch": 4,
      "unknown_private_token": 3,
      "quote_required": 1,
      "trusted_identity_required": 1
    },
    "distinct_exemplar_ids_used": [
      "ex_3b6a7c816a693191",
      "ex_8942d5724f3b15d1",
      "ex_8b52c42f3d88f52a"
    ],
    "note": "Order IDs repeat after scenario reset; unique orders are scoped by scenario, not globally."
  }
}
```

## Paired uncertainty

```json
{
  "method": "paired scenario-cluster bootstrap",
  "samples": 5000,
  "seed": 20261116,
  "clusters": 65,
  "scored_scenarios": 65,
  "scored_calls": 148,
  "round0_passed": 10,
  "round1_passed": 6,
  "tsr_delta_95pct_interval_points": [
    -12.31,
    -1.54
  ],
  "limitation": "Conditional on one fixed-suite run pair; does not measure repeat-run model variance"
}
```

## Limitations

- Results use the same evaluation set for the two C.5 rounds.
- No statistical significance claim is made.
- RQR and hallucination deltas are reported as observed; lower is better.
- The suite includes previously inspected cases and is not an unseen generalization test.
- Scenario-cluster intervals account for within-scenario calls, not model sampling across reruns.
- An earlier diagnostic run overlapped development and failed setup; it is retained separately, not mixed into this comparison.
- Every official case remains included; cross-call order aliases follow the actual reference scorer, without relabeling or reachability-based exclusions.
- Approval is delegated automated review at the user's request; not individual independent human review.
