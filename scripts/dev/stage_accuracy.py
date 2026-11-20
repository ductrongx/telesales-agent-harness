"""How often the computed stage matches a hand-labelled one.

Run an evaluation with the stage on and the capture trace set, then compare:

    SUDO_STAGE=shadow SUDO_CAPTURE_TRACE=runs/stage/capture.jsonl \\
        uv run python run_eval.py --scenarios <dir> --config full --out runs/stage/full.jsonl
    uv run python scripts/dev/stage_accuracy.py --trace runs/stage/capture.jsonl

Labels are in ``docs/evidence/stage-labels.json``, a list of
``{"scenario": ..., "call": ..., "turn": ..., "stage": "S3"}`` written by a person who read
the turn: a label made by the code under test would measure nothing. The stage compared is the
one after the turn's pre-loop step (``phase == "pre"``), which is the one the prompt carried.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
THRESHOLD = 0.9


def load_labels(path: Path) -> list[dict]:
    labels = json.loads(Path(path).read_text(encoding="utf-8"))
    for item in labels:
        missing = {"scenario", "call", "turn", "stage"} - set(item)
        if missing:
            raise ValueError(f"label {item!r} is missing {sorted(missing)}")
    return labels


def load_stages(trace: Path) -> dict[tuple, str]:
    """``(scenario, call, turn) -> stage`` after the pre-loop step, from the capture trace."""
    stages: dict[tuple, str] = {}
    for line in Path(trace).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("stage") != "stage" or row.get("phase") != "pre":
            continue
        # The evaluation names a turn "<call>-t<index>"; the scenario is in the trace context.
        call, _, turn = str(row.get("turn_id") or "").rpartition("-t")
        if call and turn.isdigit():
            stages[(row.get("scenario_id"), call, int(turn))] = row.get("after")
    return stages


def score(labels: list[dict], stages: dict[tuple, str]) -> dict:
    hits, missing, confusion = 0, 0, Counter()
    by_label: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for item in labels:
        got = stages.get((item["scenario"], item["call"], int(item["turn"])))
        by_label[item["stage"]][1] += 1
        if got is None:
            missing += 1
            continue
        if got == item["stage"]:
            hits += 1
            by_label[item["stage"]][0] += 1
        else:
            confusion[(item["stage"], got)] += 1
    total = len(labels)
    return {"labelled": total, "matched": hits, "no_trace_row": missing,
            "accuracy": round(hits / total, 3) if total else None,
            "by_label": {k: {"hit": v[0], "of": v[1]} for k, v in sorted(by_label.items())},
            "confusions": [{"label": a, "computed": b, "count": n}
                           for (a, b), n in confusion.most_common()]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--labels", type=Path, default=ROOT / "docs" / "evidence" / "stage-labels.json")
    parser.add_argument("--trace", type=Path, required=True, help="the capture trace of the run")
    args = parser.parse_args()
    result = score(load_labels(args.labels), load_stages(args.trace))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    accuracy = result["accuracy"]
    if accuracy is not None and accuracy < THRESHOLD:
        print(f"\naccuracy {accuracy:.0%} is below {THRESHOLD:.0%}: fix the rules before "
              "turning the stage on", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
