from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dataset/generation"))
from load_ground_truth import ExportFailed, export


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Export hotline ASR ground truth from raw conversations.")
    parser.add_argument("--dataset", type=Path, required=True, help="Dataset root containing conversation/conversations.jsonl")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--dialogue-id", action="append", default=[])
    parser.add_argument("--max-dialogues", type=int, help="Select the first N hotline calls before resume/retry; requires at least N calls")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--products", type=Path, default=None)
    parser.add_argument("--retry-failed", action="store_true", help="Regenerate only calls with a failed latest ASR review")
    parser.add_argument("--min-score", type=int, default=4, choices=range(1, 6))
    parser.add_argument("--tag", default="", help="Label appended ground-truth reviews")
    args = parser.parse_args(argv)
    if args.retry_failed and args.overwrite:
        parser.error("--retry-failed cannot be combined with --overwrite")
    if args.max_dialogues is not None and args.max_dialogues < 1:
        parser.error("--max-dialogues must be positive")
    return args


def main(argv=None):
    args = parse_args(argv)
    kwargs = {"dataset": args.dataset, "output_dir": args.output_dir,
              "dialogue_ids": args.dialogue_id, "dry_run": args.dry_run,
              "overwrite": args.overwrite, "retry_failed": args.retry_failed,
              "min_score": args.min_score, "tag": args.tag,
              "max_dialogues": args.max_dialogues}
    if args.products is not None:
        kwargs["products"] = args.products
    try:
        export(**kwargs)
    except ExportFailed as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
