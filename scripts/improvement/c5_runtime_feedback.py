#!/usr/bin/env python
"""Collect and gate C.5 runtime feedback signals from traces without touching agent runtime.

Examples
--------
    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_runtime_feedback.py --run-dir runs/llm-judge-development/sim-dev-01 --dry-run

    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_runtime_feedback.py --trace runs/sim-01/seed_1/full.jsonl \\
        --scenarios runs/sim-01/scenarios --db runs/sim-01/improvement.sqlite3 --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--trace", type=Path, help="một file trace JSONL (vd: full.jsonl)")
    source.add_argument("--run-dir", type=Path, help="thư mục run chứa full.jsonl hoặc seed_*/full.jsonl")
    parser.add_argument("--scenarios", type=Path, help="thư mục kịch bản phát triển (không phải test_set BTC)")
    parser.add_argument("--db", type=Path, help="đường dẫn SQLite ImprovementStore (bắt buộc khi không --dry-run)")
    parser.add_argument("--variant", default="full", help="variant trace khi dùng --run-dir (mặc định: full)")
    parser.add_argument("--dry-run", action="store_true", help="chỉ trích xuất & lọc cổng chất lượng, không ghi DB")
    parser.add_argument("--json", action="store_true", help="xuất JSON đầy đủ")
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    args = build_parser().parse_args(argv)

    if not args.dry_run and args.db is None:
        print("Cần truyền --db <path> hoặc dùng --dry-run để tránh ghi nhầm kho mặc định.", file=sys.stderr)
        return 2

    from ecommerce_callcenter_agent.improvement.runtime_signals import collect_runtime_feedback
    from ecommerce_callcenter_agent.improvement.store import ImprovementStore

    store: ImprovementStore | None = None
    try:
        if not args.dry_run and args.db is not None:
            store = ImprovementStore(args.db)
            store.migrate()
        report = collect_runtime_feedback(
            store=store,
            trace_path=args.trace,
            run_dir=args.run_dir,
            scenarios_dir=args.scenarios,
            variant=args.variant,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, ValueError) as exc:
        if args.json:
            print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    finally:
        if store is not None:
            store.close()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Traces:               {', '.join(report['traces'])}")
        print(f"Scenarios:            {report['scenarios_dir'] or '(none)'}")
        print(f"Mode:                 {'dry-run' if report['dry_run'] else 'ingest'}")
        print(f"Total signals:        {report['total_signals']}")
        print(f"Actionable (visible): {report['actionable_signals']}")
        print(f"Ingested / Duplicate: {report['ingested']} / {report['duplicates']}")
        print(f"False raise blocked:  {report['false_raise_prevented']}")
        for reason, count in report["filtered_by_reason"].items():
            print(f"  - {reason}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
