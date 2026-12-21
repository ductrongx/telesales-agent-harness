"""Opt-in real-provider smoke test on an existing development feedback run.

Writes proposals only to a temporary SQLite database and prints no source transcript.
Never point this at a frozen evaluation set.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from ecommerce_callcenter_agent.improvement.candidates import generate_proposals
from ecommerce_callcenter_agent.improvement.extraction import LLMExemplarExtractor
from ecommerce_callcenter_agent.improvement.models import FeedbackEvent
from ecommerce_callcenter_agent.improvement.store import ImprovementStore
from ecommerce_callcenter_agent.llm.client import LLMClient


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="C5 DB containing ingested development feedback")
    parser.add_argument("--trace", required=True)
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--model", default="fast")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    load_dotenv(root / ".env", override=False)

    with ImprovementStore(args.db) as source:
        events = source.feedback(run_id=args.run_id)
    if not events:
        raise SystemExit("No ingested feedback exists for that run id")

    # In-memory storage guarantees this smoke never creates or modifies a persistent DB.
    with ImprovementStore(":memory:") as scratch:
        for event in events:
            scratch.ingest_feedback(FeedbackEvent.model_validate(event))
        extractor = LLMExemplarExtractor(LLMClient(), model_alias=args.model)
        report = generate_proposals(scratch, args.trace, args.scenarios,
                                    run_id=args.run_id, extractor=extractor)
        report["count"] = len(report["created"])
        if not report["usage"]["calls"]:
            report["smoke_status"] = "no_eligible_call_extracted"
        elif report["created"]:
            report["smoke_status"] = "passed"
            report["example"] = scratch.proposal(report["created"][0])["draft"]
        else:
            report["smoke_status"] = "extraction_rejected_or_failed"
        # Keep the console output portable to Windows code pages such as cp1252.
        print(json.dumps(report, ensure_ascii=True, indent=2))
        return 0 if report["smoke_status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
