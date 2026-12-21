"""Read-only BTC scenario validation, independent of the source workbook."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dataset" / "generation"))
from load_test_set import DEFAULT_OUTPUT, SPLITS, _repo_path, validate_directory


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--split", choices=SPLITS, help="Default: inspect both public and private")
    args = parser.parse_args()
    try:
        counts, errors = validate_directory(_repo_path(args.input_dir), args.split)
    except (OSError, ValueError) as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        return 1
    for split, count in counts.items():
        suffix = " (empty; no scenarios checked)" if not count["scenarios"] else ""
        print(f"{split}: {count['scenarios']} scenarios / {count['calls']} calls{suffix}")
    if errors:
        print("Validation failed:\n" + "\n".join(errors), file=sys.stderr)
        return 1
    print("BTC scenario format valid. Catalog/pricing/order execution and coverage not checked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
