# Expanded C5 experiment protocol — 2026-11-16

Recorded while the first baseline/development runs were still in progress, before
the complete comparison was available. This is an engineering experiment, not a
registered clinical/statistical trial.

- Runtime base: `main` at `9a4b295`, integrated on `feat/c5`; existing main skills,
  memory, commerce and guards are retained. The comparison records source/config hashes.
- Fixed evaluation union: all 7 official public samples, all 50 generated public
  scenarios and all 8 main extended fixtures. No case is dropped for reachability,
  difficulty, or outcome. Counts: 65 scenarios, 164 calls, 601 trace rows per round;
  148 calls have a `success_if` predicate under the unchanged reference scorer.
- Suite SHA256: `c3dcd2c201347dd4d69cab4b77e63331321d57fc04d4b44564d85f2506dc669d`.
- Development source: 28 synthetic scenarios in
  `dataset/generated/dev_scenarios/c5_expanded_20261116`. The older pilot derived
  from generated public conversations is excluded to avoid cohort leakage.
- Primary outcome: reference TSR with its 65-scenario denominator: all scored calls
  within each scenario must pass (148 call predicates total). Also report
  RQR, CCR, overall/price-promo hallucination, guardrail violations, latency, failures,
  actual exemplar coverage/intent compatibility, model usage/tokens/cost, and cohort
  breakdowns. Do not treat more samples as proof of improvement.
- Round 0 pins baseline. Round 1 uses a new release built from this development run.
  Six balanced shards use two workers per final round; every shard has its own MCP
  processes and fresh scenario memory. No cross-arm memory or commerce reuse.
- The earlier diagnostic used three workers and overlapped development; it failed
  fixture setup and one turn timed out. Its artifacts are retained under run `01`.
  Run `02` repeats both arms after the C5 fixture fix, with two workers (limited RAM)
  and a matched 180-second turn budget; neither arm overlaps development. These
  changes were chosen after infrastructure failure, before a valid complete pair.
- Generation uses both verified order outcomes and recomputed reference feedback;
  the configured LLM drafts evidence-grounded proposals with bounded retries.
- The user explicitly delegated proposal review to the agent. Record the reviewer
  as delegated automated review, not an independent human. Inspect actual content,
  feedback and source turns; reject unsupported claims and incompatible trigger
  intents. Any reviewer revision must be a new proposal with an explicit rationale,
  retaining the original proposal and its decision.
- Keep all failed/rejected drafts and incomplete runs. Do not rerun to select the best
  score or change labels/scorer. A runtime source change between arms invalidates the
  comparison until both arms are rerun with the same source snapshot.
- Use paired scenario-cluster bootstrap intervals for TSR deltas (5,000 samples,
  fixed seed 20261116), retaining calls within each scenario together. These intervals
  do not account for stochastic variability across multiple model reruns.
- Public/official cases have previously been inspected during debugging. Results are
  same-suite evidence and cannot establish unseen generalization. ASR is unchanged;
  no new WER/CER claim is made.
- Raw traces, operator databases, credentials and detailed provider logs stay local.
  Publish aggregate evidence, hashes, reproduction commands, regressions and limits.
