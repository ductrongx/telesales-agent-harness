#!/usr/bin/env python
"""Preview-by-default retention purge & QT-06 tombstone erasure CLI for C.5.

Examples
--------
    .\\.venv\\Scripts\\python.exe scripts/improvement/improvement_purge.py --db data/improvement.sqlite3 --run-id sim-01 --json
    .\\.venv\\Scripts\\python.exe scripts/improvement/improvement_purge.py --db data/improvement.sqlite3 --conversation-id conv-01 --tombstone --reason "QT-06 erasure" --apply --json
"""
from __future__ import annotations

import argparse
import getpass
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
    parser.add_argument("--db", help="isolated SQLite DB (default: C5_DB_PATH or data/improvement.sqlite3)")
    parser.add_argument("--conversation-id", help="match records tied to this conversation_id")
    parser.add_argument("--run-id", help="match records tied to this run_id")
    parser.add_argument("--scenario-id", help="match records tied to this scenario_id")
    parser.add_argument("--older-than-days", type=int, help="match records older than N days")
    parser.add_argument("--tombstone", action="store_true",
                        help="QT-06 erasure: write opaque SHA-256 tombstones blocking re-ingestion")
    parser.add_argument("--actor", default=getpass.getuser(), help="operator audit label")
    parser.add_argument("--reason", default="governance_purge", help="audit reason for purge/tombstone")
    parser.add_argument("--artifacts-dir", action="append", default=[], dest="artifacts_dirs",
                        help="explicit scratch artifact directory to preview/clean (repeatable)")
    parser.add_argument("--apply", action="store_true",
                        help="mutate SQLite & artifacts (default is preview-only dry_run=true)")
    parser.add_argument("--json", action="store_true", help="emit JSON output")
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    args = build_parser().parse_args(argv)

    from ecommerce_callcenter_agent.improvement.governance import purge_improvement_data
    from ecommerce_callcenter_agent.improvement.store import ImprovementStore

    try:
        with ImprovementStore(args.db) as store:
            report = purge_improvement_data(
                store,
                conversation_id=args.conversation_id,
                run_id=args.run_id,
                scenario_id=args.scenario_id,
                older_than_days=args.older_than_days,
                tombstone=bool(args.tombstone),
                actor_id=args.actor,
                reason=args.reason,
                apply=bool(args.apply),
                artifacts_dirs=args.artifacts_dirs or None,
            )
    except (ValueError, KeyError, OSError) as exc:
        if args.json:
            print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"Purge failed: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        counts = report["counts"]
        mode = "PREVIEW (dry_run=true)" if report["dry_run"] else "APPLIED (dry_run=false)"
        print(f"Mode:                 {mode}")
        print(f"QT-06 tombstone:      {report['tombstone']} (hashes={counts['tombstones']})")
        print(f"feedback_events:      {counts['feedback_events']}")
        print(f"operator_feedback:    {counts['operator_feedback']}")
        print(f"qa_tickets:           {counts['qa_tickets']}")
        print(f"proposals_deleted:    {counts['proposals_deleted']} "
              f"(approved_preserved={counts['proposals_preserved_approved']})")
        print(f"gap_evidence:         {counts['gap_evidence']} "
              f"(gaps_deleted={counts['knowledge_gaps_deleted']}, updated={counts['knowledge_gaps_updated']})")
        print(f"lesson_evidence:      {counts['lesson_evidence']} "
              f"(lessons_deleted={counts['lessons_deleted']}, updated={counts['lessons_updated']})")
        print(f"skills_deleted:       {counts['skill_candidates_deleted']} "
              f"(approved_preserved={counts['skill_candidates_preserved_approved']})")
        print(f"artifact_files:       {counts['artifact_files']} (entries={counts['artifact_entries']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
