"""Trusted local operator commands for the C.5 improvement lifecycle."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from ecommerce_callcenter_agent.improvement.candidates import generate_proposals
from ecommerce_callcenter_agent.improvement.extraction import LLMExemplarExtractor
from ecommerce_callcenter_agent.improvement.feedback import ingest_feedback
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from ecommerce_callcenter_agent.llm.client import LLMClient


def _print(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="isolated SQLite DB (default: C5_DB_PATH or data/improvement.sqlite3)")
    commands = parser.add_subparsers(dest="group", required=True)

    feedback = commands.add_parser("feedback").add_subparsers(dest="action", required=True)
    ingest = feedback.add_parser("ingest")
    ingest.add_argument("--trace", required=True)
    ingest.add_argument("--scenarios", required=True)
    ingest.add_argument("--eval-report", required=True)
    ingest.add_argument("--run-id")
    listing = feedback.add_parser("list"); listing.add_argument("--run-id")

    proposal = commands.add_parser("proposal").add_subparsers(dest="action", required=True)
    generate = proposal.add_parser("generate")
    generate.add_argument("--trace", required=True)
    generate.add_argument("--scenarios", required=True)
    generate.add_argument("--run-id")
    generate.add_argument("--model", default=os.environ.get("C5_EXTRACTOR_MODEL", "fast"),
                          help="configured LiteLLM alias (default: C5_EXTRACTOR_MODEL or fast)")
    generate.add_argument("--timeout", type=float,
                          default=float(os.environ.get("C5_EXTRACTOR_TIMEOUT_SECONDS", "30")))
    generate.add_argument("--max-retries", type=int,
                          default=int(os.environ.get("C5_EXTRACTOR_MAX_RETRIES", "1")))
    listing = proposal.add_parser("list")
    listing.add_argument("--status", choices=["pending", "approved", "rejected", "superseded"])
    archive = proposal.add_parser("archive-legacy", help="retire template proposals, retaining release history")
    archive.add_argument("--reason", required=True)
    archive.add_argument("--actor", default=getpass.getuser())
    show = proposal.add_parser("show"); show.add_argument("proposal_id")
    for decision in ("approve", "reject"):
        review = proposal.add_parser(decision); review.add_argument("proposal_id")
        review.add_argument("--reason", required=True)
        review.add_argument("--reviewer", default=getpass.getuser(),
                            help="operator audit label; local CLI access is the trust boundary")

    release = commands.add_parser("release").add_subparsers(dest="action", required=True)
    create = release.add_parser("create"); create.add_argument("version")
    create.add_argument("--approved-proposals", nargs="+", required=True)
    create.add_argument("--approved-by", default=getpass.getuser())
    activate = release.add_parser("activate"); activate.add_argument("version")
    activate.add_argument("--reason", required=True); activate.add_argument("--actor", default=getpass.getuser())
    rollback = release.add_parser("rollback"); rollback.add_argument("--to", required=True)
    rollback.add_argument("--reason", required=True); rollback.add_argument("--actor", default=getpass.getuser())
    release.add_parser("status")
    return parser


def main(argv=None) -> int:
    load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)
    args = build_parser().parse_args(argv)
    with ImprovementStore(args.db) as store:
        if args.group == "feedback" and args.action == "ingest":
            result = ingest_feedback(store, args.trace, args.scenarios, args.eval_report,
                                     run_id=args.run_id)
            _print(result)
        elif args.group == "feedback":
            _print(store.feedback(run_id=args.run_id))
        elif args.group == "proposal" and args.action == "generate":
            extractor = LLMExemplarExtractor(
                LLMClient(), model_alias=args.model,
                timeout_seconds=args.timeout, max_retries=args.max_retries)
            report = generate_proposals(store, args.trace, args.scenarios,
                                        run_id=args.run_id, extractor=extractor)
            report["count"] = len(report["created"])
            _print(report)
            if report["failed"]:
                return 2
        elif args.group == "proposal" and args.action == "list":
            _print(store.proposals(status=args.status))
        elif args.group == "proposal" and args.action == "archive-legacy":
            _print({"superseded": store.supersede_legacy(actor_id=args.actor, reason=args.reason),
                    "active_release": store.active_release_id()})
        elif args.group == "proposal" and args.action == "show":
            _print(store.proposal(args.proposal_id))
        elif args.group == "proposal" and args.action in {"approve", "reject"}:
            store.review(args.proposal_id, args.action, args.reviewer, args.reason)
            _print(store.proposal(args.proposal_id))
        elif args.group == "release" and args.action == "create":
            _print(store.create_release(args.version, args.approved_proposals, args.approved_by))
        elif args.group == "release" and args.action == "activate":
            store.activate(args.version, args.actor, args.reason)
            _print({"active_release": store.active_release_id()})
        elif args.group == "release" and args.action == "rollback":
            target = None if args.to == "baseline" else args.to
            store.activate(target, args.actor, args.reason)
            _print({"active_release": store.active_release_id()})
        elif args.group == "release":
            _print({"active_release": store.active_release_id(),
                    "activation_history": [dict(row) for row in store.db.execute(
                        "SELECT * FROM activation_log ORDER BY created_at")],
                    "releases": [dict(row) for row in store.db.execute(
                        "SELECT id,version,parent_release_id,manifest_hash,approved_by,created_at FROM releases ORDER BY created_at")]})
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, OSError) as error:
        print(f"C.5 operation failed: {error}", file=sys.stderr)
        raise SystemExit(2)

