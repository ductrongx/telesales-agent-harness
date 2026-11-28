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
    ingest.add_argument("--c5-synthetic", action="store_true",
                        help="explicit opt-in for synthetic development feedback")
    listing = feedback.add_parser("list"); listing.add_argument("--run-id")

    proposal = commands.add_parser("proposal").add_subparsers(dest="action", required=True)
    generate = proposal.add_parser("generate")
    generate.add_argument("--trace", required=True)
    generate.add_argument("--scenarios", required=True)
    generate.add_argument("--run-id")
    generate.add_argument("--c5-synthetic", action="store_true",
                          help="explicit opt-in for synthetic development proposals")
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

    skill = commands.add_parser("skill").add_subparsers(dest="action", required=True)
    skill_list = skill.add_parser("list")
    skill_list.add_argument("--status", choices=["candidate", "approved", "rejected"])
    skill_show = skill.add_parser("show"); skill_show.add_argument("skill_id")
    skill_promote = skill.add_parser("promote"); skill_promote.add_argument("lesson_id")
    for decision, status_name in (("approve", "approved"), ("reject", "rejected")):
        srev = skill.add_parser(decision); srev.add_argument("skill_id")
        srev.add_argument("--note", required=True)
        srev.add_argument("--reviewer", default=getpass.getuser(),
                          help=f"mark skill candidate as {status_name}")

    release = commands.add_parser("release").add_subparsers(dest="action", required=True)
    create = release.add_parser("create"); create.add_argument("version")
    create.add_argument("--approved-proposals", nargs="*", default=[])
    create.add_argument("--approved-skills", nargs="*", default=[])
    create.add_argument("--approved-by", default=getpass.getuser())
    activate = release.add_parser("activate"); activate.add_argument("version")
    activate.add_argument("--reason", required=True); activate.add_argument("--actor", default=getpass.getuser())
    rollback = release.add_parser("rollback"); rollback.add_argument("--to", required=True)
    rollback.add_argument("--reason", required=True); rollback.add_argument("--actor", default=getpass.getuser())
    release.add_parser("status")

    qa = commands.add_parser("qa").add_subparsers(dest="action", required=True)
    qa_list = qa.add_parser("list")
    qa_list.add_argument("--status", choices=["open", "triaged", "in_progress", "resolved", "dismissed", "rolled_back"])
    qa_list.add_argument("--subsystem", choices=["guardrail", "tool", "prompt", "retrieval", "runtime", "memory"])
    qa_list.add_argument("--exposure", choices=["guard_blocked", "customer_visible"])
    qa_show = qa.add_parser("show"); qa_show.add_argument("ticket_id")
    qa_ingest = qa.add_parser("ingest-findings")
    qa_ingest.add_argument("--findings", required=True)
    qa_ingest.add_argument("--scenarios", required=True)
    qa_ingest.add_argument("--manifest")
    qa_ingest.add_argument("--only-verified", action="store_true")
    qa_ingest.add_argument("--c5-synthetic", action="store_true",
                           help="explicit opt-in for synthetic QA findings")
    qa_review = qa.add_parser("review"); qa_review.add_argument("ticket_id")
    qa_review.add_argument("--status", required=True, choices=["triaged", "in_progress", "dismissed"])
    qa_review.add_argument("--note", required=True)
    qa_review.add_argument("--reviewer", default=getpass.getuser())
    qa_review.add_argument("--subsystem", choices=["guardrail", "tool", "prompt", "retrieval", "runtime", "memory"])
    qa_resolve = qa.add_parser("resolve"); qa_resolve.add_argument("ticket_id")
    qa_resolve.add_argument("--note", required=True)
    qa_resolve.add_argument("--resolved-by", default=getpass.getuser())
    qa_resolve.add_argument("--regression-case", help="JSON string or path to regression case JSON file")
    qa_resolve.add_argument("--regression-verified", action="store_true")
    qa_resolve.add_argument("--fix-ref")
    qa_rollback = qa.add_parser("rollback"); qa_rollback.add_argument("ticket_id")
    qa_rollback.add_argument("--reason", required=True)
    qa_rollback.add_argument("--actor", default=getpass.getuser())

    purge = commands.add_parser("purge", help="preview (default) or apply retention / QT-06 erasure purge")
    purge.add_argument("--conversation-id")
    purge.add_argument("--run-id")
    purge.add_argument("--scenario-id")
    purge.add_argument("--older-than-days", type=int)
    purge.add_argument("--tombstone", action="store_true",
                       help="QT-06 erasure: write opaque SHA-256 tombstones blocking re-ingestion")
    purge.add_argument("--actor", default=getpass.getuser())
    purge.add_argument("--reason", default="governance_purge")
    purge.add_argument("--artifacts-dir", action="append", default=[], dest="artifacts_dirs",
                       help="explicit scratch artifact directory to preview/clean (repeatable)")
    purge.add_argument("--apply", action="store_true",
                       help="apply purge mutations (default is preview-only dry_run=true)")
    purge.add_argument("--json", action="store_true", help="emit JSON output")
    return parser


def main(argv=None) -> int:
    load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)
    args = build_parser().parse_args(argv)
    with ImprovementStore(args.db) as store:
        if args.group == "feedback" and args.action == "ingest":
            from ecommerce_callcenter_agent.improvement.governance import (
                check_synthetic_opt_in,
                synthetic_opt_in_required,
            )

            require_opt_in = synthetic_opt_in_required()
            if args.c5_synthetic or require_opt_in:
                check_synthetic_opt_in(
                    synthetic_authorized=args.c5_synthetic,
                    scenarios_dir=args.scenarios,
                )
            result = ingest_feedback(
                store, args.trace, args.scenarios, args.eval_report,
                run_id=args.run_id,
                synthetic_authorized=args.c5_synthetic,
                require_opt_in=require_opt_in,
            )
            _print(result)
        elif args.group == "feedback":
            _print(store.feedback(run_id=args.run_id))
        elif args.group == "proposal" and args.action == "generate":
            from ecommerce_callcenter_agent.improvement.governance import (
                check_synthetic_opt_in,
                synthetic_opt_in_required,
            )

            require_opt_in = synthetic_opt_in_required()
            if args.c5_synthetic or require_opt_in:
                check_synthetic_opt_in(
                    synthetic_authorized=args.c5_synthetic,
                    scenarios_dir=args.scenarios,
                )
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
        elif args.group == "skill" and args.action == "list":
            _print(store.skill_candidates(status=args.status))
        elif args.group == "skill" and args.action == "show":
            _print(store.skill_candidate(args.skill_id))
        elif args.group == "skill" and args.action == "promote":
            from ecommerce_callcenter_agent.improvement.lessons import (
                promotion_review, skill_candidate_from_lesson,
            )
            from ecommerce_callcenter_agent.skills.registry import ALLOWED

            lesson = store.lesson(args.lesson_id)
            taken = set(ALLOWED) | {
                row["name"] for row in store.skill_candidates() if row["lesson_id"] != lesson["id"]
            }
            review = promotion_review(lesson, existing_skill_names=taken)
            if not review["passed"]:
                raise ValueError("Lesson failed promotion gates: " + ", ".join(review["failed"]))
            _print(store.create_skill_candidate(skill_candidate_from_lesson(lesson, review)))
        elif args.group == "skill" and args.action in {"approve", "reject"}:
            decision = "approved" if args.action == "approve" else "rejected"
            _print(store.review_skill_candidate(
                args.skill_id, decision=decision, reviewer_id=args.reviewer, note=args.note))
        elif args.group == "release" and args.action == "create":
            _print(store.create_release(
                args.version, args.approved_proposals, args.approved_by,
                skill_ids=args.approved_skills))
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
                    "releases": store.releases(limit=100)})
        elif args.group == "qa" and args.action == "list":
            _print(store.qa_tickets(
                status=args.status, subsystem=args.subsystem, exposure=args.exposure))
        elif args.group == "qa" and args.action == "show":
            _print(store.qa_ticket(args.ticket_id))
        elif args.group == "qa" and args.action == "ingest-findings":
            from ecommerce_callcenter_agent.improvement.governance import (
                check_synthetic_opt_in,
                synthetic_opt_in_required,
            )
            from ecommerce_callcenter_agent.improvement.qa_tickets import (
                ingest_technical_findings, load_findings_file,
            )

            require_opt_in = synthetic_opt_in_required()
            if args.c5_synthetic or require_opt_in:
                check_synthetic_opt_in(
                    synthetic_authorized=args.c5_synthetic,
                    scenarios_dir=args.scenarios,
                )
            manifest = (
                json.loads(Path(args.manifest).read_text(encoding="utf-8"))
                if args.manifest else None
            )
            findings = load_findings_file(args.findings)
            report = ingest_technical_findings(
                store, findings, run_manifest=manifest,
                scenarios_dir=args.scenarios,
                allow_unverified=not args.only_verified,
                synthetic_authorized=args.c5_synthetic,
                require_opt_in=require_opt_in,
            )
            _print(report)
            if report["blocked"]:
                return 2
        elif args.group == "qa" and args.action == "review":
            from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement

            _print(store.review_qa_ticket(
                args.ticket_id,
                status=args.status,
                reviewer_id=args.reviewer,
                note=mask_for_improvement(args.note) or args.note,
                subsystem=args.subsystem,
            ))
        elif args.group == "qa" and args.action == "resolve":
            from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement

            reg_case = None
            if args.regression_case:
                candidate_path = Path(args.regression_case)
                raw = (
                    candidate_path.read_text(encoding="utf-8")
                    if candidate_path.is_file() else args.regression_case
                )
                reg_case = json.loads(raw)
            _print(store.resolve_qa_ticket(
                args.ticket_id,
                resolved_by=args.resolved_by,
                resolution_note=mask_for_improvement(args.note) or args.note,
                regression_case=reg_case,
                regression_verified=bool(args.regression_verified),
                fix_commit_or_ref=args.fix_ref,
            ))
        elif args.group == "qa" and args.action == "rollback":
            from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement

            _print(store.rollback_qa_ticket(
                args.ticket_id,
                actor_id=args.actor,
                reason=mask_for_improvement(args.reason) or args.reason,
            ))
        elif args.group == "purge":
            from ecommerce_callcenter_agent.improvement.governance import purge_improvement_data

            _print(purge_improvement_data(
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
            ))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, OSError) as error:
        print(f"C.5 operation failed: {error}", file=sys.stderr)
        raise SystemExit(2)

