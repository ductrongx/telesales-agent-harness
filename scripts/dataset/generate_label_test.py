"""Label referenced conversations as reviewed BTC public/private scenarios."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dataset/generation"))
from label_test.pipeline import run
from seed_data import INPUT_DIR


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", type=Path, action="append", required=True,
                        help="testset.json or private_test.json; repeat to process both")
    parser.add_argument("--output-dir", type=Path,
                        help="Output root, with public/private subdirectories (default: <manifest-dir>/test_set)")
    parser.add_argument("--split", choices=("public", "private"), help="Required only for a custom manifest basename")
    parser.add_argument("--input-dir", type=Path, default=INPUT_DIR, help="Oracle seed/policy directory")
    parser.add_argument("--scenario-id", action="append", default=[], help="Exact LBL-Cxxx-Jxxx ID; repeat to filter")
    parser.add_argument("--sample", type=int, help="Maximum scenarios to attempt per manifest")
    parser.add_argument("--min-score", type=int, default=4, choices=range(1, 6))
    parser.add_argument("--tag", default="")
    parser.add_argument("--retry-model", help="Label repair/retry model on the JUDGE endpoint (default: LABEL_RETRY_LLM_MODEL or gpt-6.1-sol for OpenAI)")
    parser.add_argument("--retry-reasoning-effort", choices=("low", "medium", "high", "xhigh"),
                        help="Reasoning for repairs and retry reviews (default: LABEL_RETRY_REASONING_EFFORT or high)")
    parser.add_argument("--max-repairs", type=int, default=2,
                        help="Additional field-repair rounds per scenario after its initial attempt (default: 2)")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--overwrite", action="store_true", help="Relabel selected scenarios, retaining old output if replacement fails")
    modes.add_argument("--retry-failed", action="store_true", help="Retry latest failed labels using previous candidate and review feedback")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.sample is not None and args.sample < 1:
        parser.error("--sample must be positive")
    if args.max_repairs < 0:
        parser.error("--max-repairs must be nonnegative")
    if len(args.references) > 1 and (args.split or args.scenario_id):
        parser.error("Use --split/--scenario-id with one manifest at a time")
    return args


def main(argv=None):
    args = parse_args(argv)
    failed = 0
    for references in args.references:
        try:
            failed |= run(references, output_dir=args.output_dir, split=args.split, input_dir=args.input_dir,
                          scenario_ids=args.scenario_id, sample=args.sample, min_score=args.min_score,
                          tag=args.tag, overwrite=args.overwrite, retry_failed=args.retry_failed, dry_run=args.dry_run,
                          retry_model=args.retry_model, retry_reasoning_effort=args.retry_reasoning_effort,
                          max_repairs=args.max_repairs)
        except (ValueError, OSError) as error:
            print(f"Label test failed: {error}", file=sys.stderr)
            failed = 1
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
