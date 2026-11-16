"""Materialise the dev and holdout scenario directories from ``configs/eval_splits.json``.

    python -X utf8 scripts/dev/make_eval_splits.py [--out outputs/eval/splits]

Writes ``<out>/dev`` and ``<out>/holdout``, each a directory ``run_eval.py --scenarios``
accepts. The files are copies, so the source dataset is never modified.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=str(ROOT / "configs" / "eval_splits.json"))
    parser.add_argument("--out", default=str(ROOT / "outputs" / "eval" / "splits"))
    args = parser.parse_args(argv)
    config = json.loads(Path(args.config).read_text(encoding="utf8"))
    source = ROOT / config["source"]
    for split in [s for s in ("dev", "holdout", "dev_targets") if s in config]:
        target = Path(args.out) / split
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        for name in config[split]:
            shutil.copy2(source / f"{name}.json", target / f"{Path(name).name}.json")
        print(f"{split}: {len(config[split])} scenarios -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
