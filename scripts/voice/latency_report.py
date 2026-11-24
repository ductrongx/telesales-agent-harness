"""TTFA report of a loopback run.

Usage: python scripts/voice/latency_report.py runs/voice/public [--skip 3]
Reads <dir>/turns.jsonl (voice/loopback.py), writes <dir>/report.md and <dir>/report.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ecommerce_callcenter_agent.voice.report import build, load_rows, markdown  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory")
    parser.add_argument("--skip", type=int, default=3, help="warm-up turns left out of every call")
    args = parser.parse_args()
    report = build(load_rows(args.directory), skip=args.skip)
    out = Path(args.directory)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    text = markdown(report)
    (out / "report.md").write_text(text, encoding="utf-8")
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
