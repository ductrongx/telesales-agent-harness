"""Copy N scenarios drawn at random (seeded) from a scenario folder, to run a cheap partial benchmark.

    uv run python -X utf8 scripts/eval/sample_set.py dataset/generated/test_set/public 15 runs/p1/sample15/scenarios --seed 7
"""
import argparse
import random
import shutil
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
parser.add_argument("count", type=int)
parser.add_argument("dest", type=Path)
parser.add_argument("--seed", type=int, default=0)
parser.add_argument("--exclude", type=Path, action="append", default=[],
                    help="a folder of scenarios already used: none of its files is drawn again")
args = parser.parse_args()
used = {p.name for folder in args.exclude for p in folder.glob("*.json")}
files = [p for p in sorted(args.source.glob("*.json")) if p.name not in used]
chosen = sorted(random.Random(args.seed).sample(files, min(args.count, len(files))))
args.dest.mkdir(parents=True, exist_ok=True)
for old in args.dest.glob("*.json"):
    old.unlink()
for path in chosen:
    shutil.copy(path, args.dest / path.name)
print(f"{len(chosen)} scenarios -> {args.dest}: " + ", ".join(p.stem for p in chosen))
