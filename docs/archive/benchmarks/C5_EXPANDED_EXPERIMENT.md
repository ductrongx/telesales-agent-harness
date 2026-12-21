# Running a larger C5 comparison

The expanded harness copies all official public samples, all generated public cases
and all main extended fixtures into a byte-frozen snapshot. In the 2026-11-16
checkout this is 65 scenarios, 164 calls and 601 trace rows (437 customer inputs plus
164 call-closing rows) per arm. The unchanged reference scorer has 148 scored-call
predicates, and reports TSR over 65 scenarios: all scored calls within a scenario
must pass for that scenario to pass. Results for the three source cohorts are reported separately.

The orchestrator, working memory, skills, commerce and guards from main are used.
Synthetic customer registration is restricted to explicit `synthetic_customer` test
metadata or the local C5 development namespace. Other scenarios retain main's CRM
setup, including ambiguous shared phones. No scenario, label or scorer is rewritten.

## Prepare development evidence

Use a fresh improvement DB. The included 28 synthetic development scenes were
authored separately from the evaluation dialogues. The older public-derived pilot
is deliberately excluded. Commands below require a configured provider and balance.

```powershell
$py = ".\.venv\Scripts\python.exe"
$db = "data/c5_expanded_new.sqlite3"
$dev = "dataset/generated/dev_scenarios/c5_expanded_20261116/scenarios"
$devRun = "c5-dev-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$out = "runs/c5/$devRun"

& $py -X utf8 scripts/improvement/run_c5_eval.py --scenarios $dev --release baseline --run-id $devRun --out $out --db $db --turn-timeout 180
if ($LASTEXITCODE -ne 0) { throw "Development run failed: $out/run.json" }
& $py -X utf8 evals/reference_eval.py --scenarios $dev --trace "$out/full.jsonl" --out "$out/report.json"
if ($LASTEXITCODE -ne 0) { throw "Development evaluation failed" }
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db feedback ingest --trace "$out/full.jsonl" --scenarios $dev --eval-report "$out/report.json" --run-id $devRun
if ($LASTEXITCODE -ne 0) { throw "Feedback ingest failed" }
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal generate --trace "$out/full.jsonl" --scenarios $dev --run-id $devRun --model fast --max-retries 2
if ($LASTEXITCODE -ne 0) { throw "Inspect provider/extraction failures before continuing" }
& $py -X utf8 -m ecommerce_callcenter_agent.improvement.cli --db $db proposal list
```

Inspect actual IDs with `proposal show`, approve or reject with reasons, then create
the named release from the approved IDs. Do not approve a confirmation exemplar whose
customer trigger is only an inquiry or prospective decision. Placeholder quotes and
unverified commitments should be rejected. If review is delegated to automation,
record that explicitly; do not label it independent human review.

## Freeze and run both arms

Use a unique experiment root and an existing approved release version. Both rounds
must use the same checkout, environment, model configuration, shard count, worker
count and turn budget. Keep memory and skill runtime settings identical.

```powershell
$experiment = "runs/c5/c5-paired-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$release = "c5-your-reviewed-release"

& $py -X utf8 scripts/improvement/c5_expanded_experiment.py --root $experiment --prepare --shards 6
if ($LASTEXITCODE -ne 0) { throw "Suite preparation failed" }
& $py -X utf8 scripts/improvement/c5_expanded_experiment.py --root $experiment --name round0 --release baseline --db $db --workers 2 --turn-timeout 180
if ($LASTEXITCODE -ne 0) { throw "Baseline incomplete; retain and inspect artifacts" }
& $py -X utf8 scripts/improvement/c5_expanded_experiment.py --root $experiment --name round1 --release $release --db $db --workers 2 --turn-timeout 180
if ($LASTEXITCODE -ne 0) { throw "Release round incomplete; retain and inspect artifacts" }
& $py -X utf8 scripts/improvement/summarize_c5_experiment.py --root $experiment
if ($LASTEXITCODE -ne 0) { throw "Comparison integrity checks failed" }
Get-Content "$experiment/REPORT.md"
```

Each shard starts its own MCP processes and fresh scenario memory. Within a scenario,
calls retain the normal memory path. The coordinator runs shards with bounded
parallelism, validates full coverage and aligned sidecars, then recomputes the
reference report over all cases. Failed shards are retained and cannot silently
become a completed measurement. A source hash catches code changes between arms.

## Read the output

- `suite.json`: original source paths, scenario hashes, allocation and counts.
- `round0/` and `round1/`: original shard logs/traces, aggregate trace/report,
  implementation/config hashes, runtime flags, actual models and usage estimates.
- `comparison.json`: fixed-condition checks, metrics, case improvements/regressions
  and rule-based exemplar-intent compatibility.
- `summary.json` and `REPORT.md`: cohort results, orders, guard refusals, actual
  exemplar coverage, costs and paired scenario-cluster bootstrap TSR intervals.

Interpret the interval as uncertainty across the observed scenarios, conditional on
one stochastic run pair. It does not cover repeat-run model variability or establish
unseen generalization. Some cases were previously inspected; reachability concerns
and measurement artifacts do not remove cases from the denominator. Per-call audits
pass earlier created order IDs to `check_call`, exactly as the reference TSR function
does; an expected literal order ID alone is not proof of unreachability. Report regressions and failed
attempts alongside improvements. Raw traces, databases and provider logs stay local.
