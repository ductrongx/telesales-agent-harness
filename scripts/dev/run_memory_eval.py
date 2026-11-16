"""Export BTC traces into a labeled directory via the root runner; grading is separate."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--out", default=str(ROOT / "runs"))
    parser.add_argument("--scenarios", default=str(ROOT / "dataset/btc/test_set/public_sample"))
    parser.add_argument("--model", default="fast")
    parser.add_argument("--turn-timeout", type=float, default=60.0)
    args = parser.parse_args(argv)
    spec = importlib.util.spec_from_file_location("btc_eval_cli", ROOT / "run_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main([
        "--scenarios", args.scenarios, "--out", str(Path(args.out) / args.label),
        "--run-id", args.label, "--model", args.model,
        "--turn-timeout", str(args.turn_timeout),
    ])


if __name__ == "__main__":
    raise SystemExit(main())
