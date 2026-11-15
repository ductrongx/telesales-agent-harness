"""Draw a random sample of scenarios into one directory, for a quick and unbiased check.

Why: iterating on the same scenarios whose traces were read invites fitting to them. A
fresh random sample (new seed) is a cheap way to see whether a change holds elsewhere.
The seed and the chosen ids are written next to the files, so a sample can be re-run
exactly or compared with another one.

Usage:
  python -X utf8 scripts/sample_scenarios.py --from dataset/generated/test_set/public \
      dataset/generated/test_set/private --n 15 --seed 4242 --out outputs/samples/s4242
  # prints the directory to pass to run_eval.py --scenarios and reference_eval.py --scenarios
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="sources", nargs="+", required=True,
                        help="one or more scenario directories")
    parser.add_argument("--n", type=int, required=True, help="number of scenarios to draw")
    parser.add_argument("--seed", type=int, default=None,
                        help="random seed (default: from the clock, printed)")
    parser.add_argument("--exclude", nargs="*", default=[],
                        help="scenario ids to leave out (e.g. ones whose traces were read)")
    parser.add_argument("--out", default=None, help="output directory")
    args = parser.parse_args()

    seed = args.seed if args.seed is not None else int(time.time()) % 1_000_000
    pool = {}
    for source in args.sources:
        for path in sorted(Path(source).glob("*.json")):
            if path.name.startswith("_"):
                continue
            scenario_id = json.loads(path.read_text(encoding="utf-8")).get("scenario_id")
            if scenario_id and scenario_id not in args.exclude:
                pool[scenario_id] = path
    if args.n > len(pool):
        raise SystemExit(f"asked for {args.n} scenarios, only {len(pool)} available")
    chosen = sorted(random.Random(seed).sample(sorted(pool), args.n))
    out = Path(args.out or f"outputs/samples/seed-{seed}")
    if out.exists() and any(out.glob("*.json")):
        raise SystemExit(f"{out} already holds scenarios; choose another --out")
    out.mkdir(parents=True, exist_ok=True)
    for scenario_id in chosen:
        shutil.copy(pool[scenario_id], out / pool[scenario_id].name)
    (out / "_sample.json").write_text(json.dumps({
        "seed": seed, "n": args.n, "sources": args.sources, "excluded": args.exclude,
        "scenarios": chosen}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
