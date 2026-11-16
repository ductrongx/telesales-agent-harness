"""Summarize the persisted raw conversations, independently of generation seed."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from conversation_store import read_conversations

SUMMARY_FILE = "dataset_summary.json"


def write_dataset_summary(output_dir: Path) -> dict[str, Any]:
    channels, speakers = Counter(), Counter()
    customer_sizes, journey_sizes = Counter(), Counter()
    scenarios = defaultdict(lambda: {"customers": set(), "journeys": Counter(), "sessions": 0})
    personas = defaultdict(lambda: {"customers": set(), "journeys": Counter(), "sessions": 0})
    customers = Counter()
    session_ids, journey_ids = set(), set()
    total_turns = 0
    for conversation in read_conversations(output_dir):
        cid = conversation.customer_id
        customers[cid] += len(conversation.sessions)
        own_journeys, own_channels = Counter(), Counter()
        own_turns = 0
        for session in conversation.sessions:
            if session.session_id in session_ids:
                raise ValueError(f"Duplicate session ID: {session.session_id}")
            session_ids.add(session.session_id)
            journey_key = (cid, session.journey_id)
            journey_ids.add(journey_key)
            own_journeys[journey_key] += 1
            own_channels[session.channel] += 1
            own_turns += len(session.turns)
            speakers.update(turn.speaker for turn in session.turns)
            for group, key in ((scenarios, session.scenario_type), (personas, session.persona_id)):
                group[key]["customers"].add(cid)
                group[key]["journeys"][journey_key] += 1
                group[key]["sessions"] += 1
        channels.update(own_channels)
        journey_sizes.update(own_journeys.values())
        total_turns += own_turns
    customer_sizes.update(customers.values())

    def group_counts(groups):
        result = {}
        for key, values in sorted(groups.items()):
            sizes = Counter(values["journeys"].values())
            result[key] = {
                "customers": len(values["customers"]), "journeys": len(values["journeys"]),
                "sessions": values["sessions"], "single_session_journeys": sizes[1],
                "multi_session_journeys": sum(count for size, count in sizes.items() if size > 1),
                "sessions_per_journey": {str(size): count for size, count in sorted(sizes.items())},
            }
        return result

    summary = {
        "total_customers": len(customers), "total_journeys": len(journey_ids),
        "total_sessions": len(session_ids), "total_turns": total_turns,
        "single_session_journeys": journey_sizes[1],
        "multi_session_journeys": sum(count for size, count in journey_sizes.items() if size > 1),
        "by_channel": dict(sorted(channels.items())),
        "by_scenario_type": group_counts(scenarios), "by_persona": group_counts(personas),
        "sessions_per_customer": {str(size): count for size, count in sorted(customer_sizes.items())},
        "sessions_per_journey": {str(size): count for size, count in sorted(journey_sizes.items())},
        "turns_per_speaker": dict(sorted(speakers.items())),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / SUMMARY_FILE
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path,
                        default=Path(__file__).resolve().parents[1] / "generated")
    args = parser.parse_args()
    summary = write_dataset_summary(args.output_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
