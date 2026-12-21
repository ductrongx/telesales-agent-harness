#!/usr/bin/env python
"""CLI for C.5 Approved Knowledge Publication, Rollback, and Regression Checks (0 LLM calls).

Examples
--------
    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_knowledge_loop.py publish gap_123 --db data/improvement.sqlite3 --content "..."
    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_knowledge_loop.py rollback gap_123 --reason "Outdated" --actor reviewer
    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_knowledge_loop.py list --json
    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_knowledge_loop.py check-retrieval --json
    .\\.venv\\Scripts\\python.exe scripts/improvement/c5_knowledge_loop.py check-answers --trace runs/dev/full.jsonl --json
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

from ecommerce_callcenter_agent.improvement.knowledge_publish import (  # noqa: E402
    DEFAULT_APPROVED_DIR,
    DEFAULT_BASE_POLICY_DIRS,
    DEFAULT_REGRESSION_DIR,
    list_published_knowledge,
    publish_knowledge,
    rollback_knowledge,
    run_answer_regression,
    run_retrieval_regression,
)
from ecommerce_callcenter_agent.improvement.store import ImprovementStore  # noqa: E402


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _common_options_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=argparse.SUPPRESS, help="SQLite ImprovementStore path")
    common.add_argument("--approved-dir", type=Path, default=argparse.SUPPRESS, help="Approved knowledge directory")
    common.add_argument("--regression-dir", type=Path, default=argparse.SUPPRESS, help="Knowledge regression directory")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Print full JSON output")
    return common


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--db", default=None, help="SQLite ImprovementStore path")
    parser.add_argument("--approved-dir", type=Path, default=DEFAULT_APPROVED_DIR, help="Approved knowledge directory")
    parser.add_argument("--regression-dir", type=Path, default=DEFAULT_REGRESSION_DIR, help="Knowledge regression directory")
    parser.add_argument("--json", action="store_true", help="Print full JSON output")

    common = _common_options_parser()
    sub = parser.add_subparsers(dest="command", required=True)

    pub = sub.add_parser("publish", parents=[common], help="Publish a resolved knowledge gap")
    pub.add_argument("gap_id")
    pub.add_argument("--content", help="Approved markdown content body")
    pub.add_argument("--content-file", type=Path, help="Read approved content body from file")
    pub.add_argument("--title", help="Optional document title")
    pub.add_argument("--actor", default=getpass.getuser(), help="Publisher actor label")

    rb = sub.add_parser("rollback", parents=[common], help="Restore a prior version or unpublish a gap doc")
    rb.add_argument("gap_id")
    rb.add_argument("--to-version", type=int, default=None, help="Restore specific version (omit to unpublish)")
    rb.add_argument("--reason", required=True, help="Rollback reason")
    rb.add_argument("--actor", default=getpass.getuser(), help="Rollback actor label")

    ls = sub.add_parser("list", parents=[common], help="List published/rolled-back knowledge entries")
    ls.add_argument("--status", choices=["published", "rolled_back", "all"], default="all")

    cr = sub.add_parser("check-retrieval", parents=[common], help="Run deterministic retrieval regression")
    cr.add_argument("--top-k", type=int, default=5)
    cr.add_argument("--base-policy-dir", action="append", type=Path, default=None,
                    help="Read-only base policy markdown directory (repeatable)")
    cr.add_argument("--no-base-policy", action="store_true", help="Score only active approved_dir docs")

    ca = sub.add_parser("check-answers", parents=[common], help="Run deterministic answer regression on trace")
    ca.add_argument("--trace", required=True, type=Path, help="Trace JSONL path")

    return parser


def _emit(payload: dict, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return
    for key, value in payload.items():
        if isinstance(value, (list, dict)):
            print(f"{key}: {json.dumps(value, ensure_ascii=False, default=str)}")
        else:
            print(f"{key}: {value}")


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    args = build_parser().parse_args(argv)
    try:
        if args.command == "publish":
            content = args.content
            if args.content_file is not None:
                content = Path(args.content_file).read_text(encoding="utf-8")
            with ImprovementStore(args.db) as store:
                result = publish_knowledge(
                    store,
                    args.gap_id,
                    content=content,
                    title=args.title,
                    approved_dir=args.approved_dir,
                    regression_dir=args.regression_dir,
                    actor_id=args.actor,
                )
            _emit(result, as_json=args.json)
            return 0

        if args.command == "rollback":
            result = rollback_knowledge(
                args.gap_id,
                approved_dir=args.approved_dir,
                regression_dir=args.regression_dir,
                to_version=args.to_version,
                actor_id=args.actor,
                reason=args.reason,
            )
            _emit(result, as_json=args.json)
            return 0

        if args.command == "list":
            result = list_published_knowledge(args.approved_dir, status=args.status)
            _emit(result, as_json=args.json)
            return 0

        if args.command == "check-retrieval":
            if args.no_base_policy:
                base_dirs = ()
            elif args.base_policy_dir is not None:
                base_dirs = tuple(args.base_policy_dir)
            else:
                base_dirs = DEFAULT_BASE_POLICY_DIRS
            result = run_retrieval_regression(
                args.regression_dir,
                approved_dir=args.approved_dir,
                base_policy_dirs=base_dirs,
                top_k=args.top_k,
            )
            _emit(result, as_json=args.json)
            return 0 if result["failed"] == 0 else 1

        if args.command == "check-answers":
            result = run_answer_regression(
                args.regression_dir,
                trace_path=args.trace,
            )
            _emit(result, as_json=args.json)
            return 0 if result["failed"] == 0 else 1
    except (ValueError, KeyError, OSError) as exc:
        if args.json:
            print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
