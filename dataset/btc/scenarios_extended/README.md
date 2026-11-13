# Extended scenarios — synthetic stress tests, not BTC benchmark data

These scenarios are **not part of the official BTC test set** and their results must never
be merged into, averaged with, or reported alongside the seven public samples. They exist
to exercise behaviour the public samples do not contain.

Run them separately:

```powershell
python run_eval.py --scenarios dataset/btc/scenarios_extended --out runs/s4-extended --run-id s4-extended
```

## Why they exist

The public sample has no scenario in which a customer changes a value they previously
stated. That was checked rather than assumed: across all seven, no `facts_established`
key takes two different values between calls, and no customer turn carries a change-of-mind
phrase. So `0 supersede` in an A/B over those seven is the correct result, not a defect —
and it also means the supersede path has no benchmark evidence at all.

`EXT-SUPERSEDE-01` supplies that evidence. One verified customer, one product, three calls,
two changes of mind:

| Call | Customer says | Expected |
|---|---|---|
| 1 | wants black | `set`, revision 1 |
| 2 | changes to white | `supersede`, revision 2 |
| 3 | changes to blue, then asks what was agreed | `supersede`, revision 3; the answer names blue |

Three calls, not four: `trace_log.schema.json` enumerates `call_1`..`call_3`, and the
canonical schema is not ours to widen. The second change of mind and the recall question
share call 3, which makes the test stricter rather than weaker -- the agent must use a
value it was told moments earlier in the same call, not only one carried across a
boundary.

What the run must show: three revisions in `profile_fact` with exactly one active, two
`supersede` entries in `memory_writes`, one row in `mem0_sync_ref` at `source_version` 3,
and no mention of black or white in the fourth call's brief.

## Conventions

Scenario ids are prefixed `EXT-` so they cannot be mistaken for a BTC sample in a trace,
a report or a filename. Phone numbers are in the same synthetic range the public samples
use and belong to no one.
