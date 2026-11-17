#!/usr/bin/env bash
# Run one evaluation, grade it and print the numbers a gate needs.
#   scripts/eval/gate_run.sh <private|public> <run-name> [workers]
# Switches (SUDO_REWRITE_POLICY, SUDO_PREFETCH, SUDO_EXTRACT_CONCURRENT) are read from the
# environment, so set them before the command. Keep workers at 2: four workers plus other
# work once ran the machine out of memory.
set -u
split="$1"; name="$2"; workers="${3:-2}"
out="runs/$split/$name"
export PYTHONIOENCODING=utf-8
uv run python run_eval.py --scenarios "dataset/generated/test_set/$split" --configs full \
    --workers "$workers" --out "$out" > "runs/$split/$name.log" 2>&1
echo "run exit=$? ($out)"
grep -h "warm-up" "runs/$split/$name.log"
if [ -f "$out/full.jsonl" ]; then
    uv run python evals/reference_eval.py --scenarios "dataset/generated/test_set/$split" \
        --trace "$out/full.jsonl" --out "$out/report.json" 2>&1 | grep -v -i "hardlink\|UV_LINK\|Installed"
    uv run python scripts/eval/trace_latency.py "$out/full.jsonl" 2>&1 | grep -v -i "hardlink\|UV_LINK\|Installed"
    [ -f "$out/full.turn_stats.jsonl" ] && uv run python scripts/eval/turn_stats_summary.py \
        "$out/full.turn_stats.jsonl" 2>&1 | grep -v -i "hardlink\|UV_LINK\|Installed"
fi
