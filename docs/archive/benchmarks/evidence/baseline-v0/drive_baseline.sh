#!/usr/bin/env bash
# Sequential baseline-v0 driver (not committed). Each step logs to its own file and never aborts the chain.
cd "$(dirname "$0")/.."
B=runs/baseline-v0
BTC=dataset/btc/test_set/public_sample
PRIV=dataset/generated/test_set/private
step() { echo "[$(date +%H:%M:%S)] $*" >> $B/driver.log; }
mkdir -p $B/btc/run1 $B/btc/run2 $B/btc/run3 $B/private $B/timing $B/timeout8

for n in 1 2 3; do
  step "btc run$n full"
  uv run python run_eval.py --scenarios $BTC --config full --out $B/btc/run$n/full.jsonl > $B/btc/run$n/full.log 2>&1
  step "btc run$n baseline"
  SUDO_MEM0_RUNTIME=0 uv run python run_eval.py --scenarios $BTC --config baseline_no_memory --out $B/btc/run$n/baseline.jsonl > $B/btc/run$n/baseline.log 2>&1
done
step "private full"
uv run python run_eval.py --scenarios $PRIV --config full --out $B/private/full.jsonl --workers 4 > $B/private/full.log 2>&1
step "private baseline"
SUDO_MEM0_RUNTIME=0 uv run python run_eval.py --scenarios $PRIV --config baseline_no_memory --out $B/private/baseline.jsonl --workers 4 > $B/private/baseline.log 2>&1
step "timing breakdown"
uv run python scripts/eval/latency_breakdown.py --log $B/timing/timing.jsonl -- --scenarios $BTC --configs full --workers 1 --out $B/timing/run > $B/timing/breakdown.log 2>&1
step "timeout8"
uv run python run_eval.py --scenarios $BTC --config full --turn-timeout 8 --out $B/timeout8/full.jsonl > $B/timeout8/full.log 2>&1
step "DONE"
