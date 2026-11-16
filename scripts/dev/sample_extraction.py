"""Print the question/claim extraction of a random sample of agent utterances, for review.

    python -X utf8 scripts/dev/sample_extraction.py --seed 7 --n 40 [--trace path.jsonl ...]

Utterances come from the generated conversation corpus (written by another generator,
so its wording was never tuned against these rules) and from any traces given. Draw a
*new* seed to evaluate a change: a sample already read while writing rules is not a test
of them. Public-sample and holdout traces must not be passed here.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.evaluation.speech_rules import (  # noqa: E402
    extract_claims, extract_questions,
)

CORPUS = ROOT / "dataset" / "generated" / "conversation" / "conversations.jsonl"


def utterances(traces: list[str]) -> list[tuple[str, str]]:
    out = []
    for line in CORPUS.open(encoding="utf8"):
        row = json.loads(line)
        for session in row["sessions"]:
            for turn in session["turns"]:
                if turn["speaker"] == "A" and turn["text"].strip():
                    out.append((f"gen:{session['session_id']}#{turn['idx']}", turn["text"]))
    for path in traces:
        for line in open(path, encoding="utf8"):
            row = json.loads(line)
            if (row.get("agent_text") or "").strip():
                out.append((f"trace:{row['scenario_id']}/{row['call']}#{row['turn']}",
                            row["agent_text"]))
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--n", type=int, default=40)
    parser.add_argument("--trace", action="append", default=[])
    parser.add_argument("--json", help="write the sample with its extraction as JSONL")
    args = parser.parse_args(argv)
    pool = utterances(args.trace)
    sample = random.Random(args.seed).sample(pool, min(args.n, len(pool)))
    rows = []
    for ref, text in sample:
        questions = extract_questions(text)
        claims = extract_claims(text)
        rows.append({"ref": ref, "text": text, "questions": questions, "claims": claims})
        print(f"\n### {ref}\n{text}")
        for q in questions:
            print(f"  Q {q['type']:7s} {q['slot']:18s} | {q['text'][:90]}")
        for c in claims:
            extra = {k: v for k, v in c.items() if k not in {"field", "value", "text"}}
            print(f"  C {c['field']:24s} = {c['value']!r:14} {extra or ''} | {c.get('text', '')[:70]}")
    if args.json:
        Path(args.json).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
                                   encoding="utf8")
    print(f"\n{len(sample)} of {len(pool)} utterances (seed {args.seed})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
