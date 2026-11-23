"""Export public call dates and reproducible ASR ID splits without editing labels."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(ground_truth: dict, conversations: Path, paired: dict, seed: int) -> tuple[dict, dict]:
    ids = [row["id"] for row in ground_truth["dialogues"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate ground-truth ID")
    dates = {}
    with conversations.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            customer = json.loads(line)
            for session in customer.get("sessions", []):
                identity = session.get("session_id")
                if identity in dates:
                    raise ValueError(f"Duplicate session {identity}")
                dates[identity] = session.get("call_date")
    missing = set(ids) - set(dates)
    if missing:
        raise ValueError(f"Call date absent for {sorted(missing)[:5]}")
    selected_dates = {identity: dates[identity] for identity in ids}
    from datetime import date
    if any(date.fromisoformat(value).isoformat() != value for value in selected_dates.values()):
        raise ValueError("Invalid call date")
    legacy_ids = paired["ids"]
    if len(legacy_ids) != len(set(legacy_ids)) or not set(legacy_ids) <= set(ids):
        raise ValueError("Paired benchmark contains unknown or duplicate IDs")
    remaining = sorted(set(ids) - set(legacy_ids))
    random.Random(seed).shuffle(remaining)
    # The historical pair30 is development material because its transcripts and
    # scores have already been inspected. New partitions are frozen for future use.
    partitions = {"dev": sorted(set(legacy_ids) | set(remaining[:20])),
                  "validation": sorted(remaining[20:45]),
                  "holdout": sorted(remaining[45:])}
    public = ground_truth.get("btc_public_ids", [])
    split = {"schema_version": 1, "seed": seed,
             "policy": "Historical paired 30 reserved in dev; shuffle remaining IDs once, 20 dev / 25 validation / 25 holdout. No transcript or entity labels used for partitioning.",
             "caveat": "Earlier local benchmarks may have used some non-paired IDs; these partitions are frozen for future runs but are not certified untouched historical holdout.",
             "historical_paired_30": legacy_ids, "generated": partitions,
             "btc_public": public}
    return selected_dates, split


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--conversations", type=Path, required=True)
    parser.add_argument("--paired-manifest", type=Path, required=True)
    parser.add_argument("--btc-public-ground-truth", type=Path, required=True)
    parser.add_argument("--call-dates-out", type=Path, required=True)
    parser.add_argument("--splits-out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261123)
    args = parser.parse_args()
    gt = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    public = json.loads(args.btc_public_ground_truth.read_text(encoding="utf-8"))
    gt["btc_public_ids"] = [row["id"] for row in public["dialogues"]]
    dates, splits = build(gt, args.conversations,
                          json.loads(args.paired_manifest.read_text(encoding="utf-8")), args.seed)
    splits["source_sha256"] = {"ground_truth": digest(args.ground_truth),
                                "conversations": digest(args.conversations),
                                "paired_manifest": digest(args.paired_manifest),
                                "btc_public_ground_truth": digest(args.btc_public_ground_truth)}
    for path, value in ((args.call_dates_out, dates), (args.splits_out, splits)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
