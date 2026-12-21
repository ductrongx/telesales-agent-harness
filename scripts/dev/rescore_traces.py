"""Re-extract ``questions`` and ``claims`` of existing traces with the current extractor.

    python -X utf8 scripts/dev/rescore_traces.py <trace.jsonl> [<trace.jsonl> ...] --suffix .v2

Writes ``<name><suffix>.jsonl`` beside each input; the original trace is never modified.
Only the two extractor-owned fields change, recomputed from the row's own ``agent_text``;
every other field -- tool calls, facts, latency -- is copied as recorded. Trace rows do not
preserve the prior-fact values needed to reconstruct ``facts_used``, so CCR involving
``facts_used`` is comparable only across new runs annotated with the same rules.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.evaluation.speech_rules import (  # noqa: E402
    bind_trace_claims, extract_claims, extract_questions, extractor_fingerprint,
)


def rescore(path: Path, suffix: str) -> Path:
    target = path.with_name(path.stem + suffix + path.suffix)
    rows = []
    for line in path.read_text(encoding="utf8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        text = row.get("agent_text") or ""
        row["questions"] = extract_questions(text)
        row["claims"] = extract_claims(text)
        rows.append(row)
    rows = [json.dumps(row, ensure_ascii=False) for row in bind_trace_claims(rows)]
    target.write_text("\n".join(rows) + "\n", encoding="utf8")
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("traces", nargs="+")
    parser.add_argument("--suffix", default=".v2")
    args = parser.parse_args(argv)
    fingerprint = extractor_fingerprint()
    for trace in args.traces:
        target = rescore(Path(trace), args.suffix)
        print(f"{trace} -> {target}")
    print(f"extractor {fingerprint['version']} sha256={fingerprint['sha256'][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
