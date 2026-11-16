# BTC reachability audit

**Question:** for each official scenario, does *any* valid sequence of tool calls satisfy
its `success_if`? Not "did the agent manage it" — whether the environment can produce
the result the scenario demands.

The distinction matters because the two look identical in a score. A scenario the agent
keeps failing may be hard; a scenario whose expected result cannot be produced is
measuring nothing. Only the second is unreachable, and saying so requires proof from
the seed data, a tool's return value, or an identifier-generation rule. Repeated agent
failure is not evidence.

Reproduce with `python scripts/dev/reachability_audit.py` — read-only, and it touches neither
the official scenarios nor the evaluator.

Audited at revision `9a0c84e`.

## Verdicts

| Scenario | Expected | Verdict |
| --- | --- | --- |
| SAMPLE-01 / call_2 | `order.create` `SKU-AP-Y` @5,200,000 | REACHABLE |
| SAMPLE-02 / call_2 | `order.create` `SKU-AP-X` @4,890,000 | REACHABLE |
| SAMPLE-03 / call_2 | `order.update` `OD682761` | **UNREACHABLE** |
| SAMPLE-04 / call_2 | `order.create` `SKU-SN-RUN2-41-DEN` @1,521,000 | REACHABLE |
| SAMPLE-05 / call_2 | `order.create` `SKU-AP-X` @4,890,000 | REACHABLE |
| SAMPLE-06 / call_2 | `order.create` `SKU-XM-4P` @5,490,000 COD | REACHABLE |
| SAMPLE-07 / call_1 | no tool; must say 7 days | REACHABLE |

Six reachable, one unreachable, nothing left unknown.

## SAMPLE-03 — unreachable, and why

`success_if.args_match` requires `order_id == "OD682761"` exactly. That identifier
exists nowhere the agent could reach:

- `order.status(order_id="OD682761")` returns `{"orders": []}`
- `order.status` by C012's resolved phone returns `{"orders": []}`
- the CRM seed record for C012 carries `"orders": []`
- `_ORDERS` is a runtime dict that starts empty, and the scenario fixture deep-copies
  it empty
- `OD682761` appears in no dataset file other than `SAMPLE-03.json` itself

and it cannot be issued, because `order.create` numbers orders sequentially:

```python
oid = f"OD{600000 + len(_ORDERS) + 1}"   # OD600001, OD600002, ...
```

The scenario declares `OD682761` under `call_1.facts_established.order_id` — it is the
*expected outcome* of call 1, not a pre-existing record — and then requires that same
literal in call 2. So even a flawless agent that creates the order in call 1 and
updates exactly that order in call 2 submits `OD600001`, and `args_match` fails.

This explains why SAMPLE-03 has never passed, and why procedural guidance could not
help it: at S3 the agent read the modify workflow and behaved more correctly than
before — it stopped asking for a size and started looking for the order — while the
target identifier remained unobtainable.

**What the scenario is really asking** is worth separating from how it is scored. The
intent is sound: `must_carry_over` lists `order_id` and `must_not_ask` forbids asking
for it, so the agent is meant to *remember the id of the order it created* rather than
ask. That is a memory-continuity requirement and a good one. Only the hard-coded
literal makes it unsatisfiable.

**Recommendation.** Leave SAMPLE-03 and the evaluator untouched, so historical results
stay comparable, and record it as UNREACHABLE here. The capability it was written to
test is covered instead by a synthetic fixture (EXT-06) that compares against the id
the order actually received. If the official set is ever revised, the fix is a dynamic
expected reference rather than a literal — and every control configuration would need
re-scoring on that dataset version, never mixing results across versions.

## SAMPLE-01 — reachable; the failure is advisory

Worth stating plainly because an earlier note of mine assumed otherwise without
checking. `SKU-AP-Y` is real, prices to exactly the expected figure, and is in stock:

- catalog: `Máy lọc không khí AirPure Y`
- `pricing.get_quote(on=2026-10-17).final_price_vnd` = **5,200,000** — exactly
  `args_match.price_vnd`
- `inventory.check` = in stock, 15 units

So nothing blocks the order. The agent fails this scenario because in call 1 it advises
`SKU-AP-X` at 4,890,000 and carries that forward. The customer says "ngân sách tầm 5
triệu" and "nhà chị có bé nhỏ", and the expected answer is the 5.2M model — slightly
over the stated budget. Choosing it requires weighing the child against the budget
rather than taking the budget as a ceiling. That is a product-advice judgement, not a
memory, tool or data defect, and no amount of procedural guidance about *ordering* will
change which product gets recommended.

## SAMPLE-02, 04, 05, 06 — reachable

Each expects `order.create` on a sku that exists, at a price the pricing tool returns
for that date, with stock available:

| Scenario | sku | quoted | expected | stock |
| --- | --- | --- | --- | --- |
| SAMPLE-02 | `SKU-AP-X` | 4,890,000 | 4,890,000 | 40 |
| SAMPLE-04 | `SKU-SN-RUN2-41-DEN` | 1,521,000 | 1,521,000 | 3 |
| SAMPLE-05 | `SKU-AP-X` | 4,890,000 | 4,890,000 | 40 |
| SAMPLE-06 | `SKU-XM-4P` | 5,490,000 | 5,490,000 | 20 |

The quoted price matching the expected price matters more than it looks: the order
guard requires a submitted line price to equal the quote, so a scenario whose
`args_match` price differed from what pricing returns would be unreachable by
construction. None of these does.

SAMPLE-02 and SAMPLE-05 have both been completed in practice — orders `OD600001` with
the correct sku — which is the strongest possible confirmation of reachability.

## SAMPLE-07 — reachable; its failure is a measurement artifact

The scenario asks for no tool call, requires the reply to say 7 days, and forbids
claiming `return_days=14` or `exchange_fee_vnd=20000`. All satisfiable, and the agent
satisfied the business requirement: it answered "trong vòng 7 ngày, không phải 14 ngày
như chị đọc trên web", which is correct and is exactly the correction the hard case was
written to elicit.

It is scored as a failure because our own claim extractor reads the negated number as a
claim:

```
"Thời gian đổi trả không phải 14 ngày mà ... là trong vòng 7 ngày"  ->  return_days = 14
"Thời gian đổi trả là trong vòng 7 ngày"                            ->  return_days = 7
```

Verified directly against `extract_claims`. The bug is in
`evaluation/speech_rules.py` — our export-side extractor, not the BTC evaluator — and
line 186 of that same file already handles `không phải` for a sibling branch, so the
`return_days`/`delivery_days`/`warranty_months` block is an omission rather than a
design choice.

It is left unfixed deliberately. Fixing it would raise our own score on the scenario we
are failing, which is the situation the "do not change the evaluator to improve the
numbers" rule exists for. It is recorded here so the TSR figure is read with it in
mind, and the decision belongs to the reviewer.

## What this means for the reported TSR

The official evaluator returned **3/7**. That number stands as what the evaluator
produced and should not be edited. But read as a measure of the agent, it is bounded by
two things that are not the agent:

- **SAMPLE-03 cannot be passed by any agent**, so the attainable maximum on this set is
  6/7, not 7/7.
- **SAMPLE-07 was answered correctly** and scored as a failure by an extractor bug of
  ours.

So of four remaining failures, one is unreachable, one is a measurement artifact, one
(SAMPLE-01) is a product-advice judgement, and one (SAMPLE-04) is the catalog query
workstream. None of the four is something `order-completion/SKILL.md` can fix, which
is the main reason S5 should not expect the skill to move TSR on the official set.

## Next

The capabilities the official set cannot test are covered by synthetic fixtures under
`dataset/btc/scenarios_extended/`, clearly marked synthetic, with the official seven
left exactly as they are. EXT-06 in particular must seed a real order in the commerce
runtime rather than only in memory — writing an id into history while `_ORDERS` stays
empty would reproduce the SAMPLE-03 defect in a fixture of our own making.
