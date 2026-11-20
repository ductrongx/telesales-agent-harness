"""Compare rules-only perception with the model's, entity name by entity name.

For each customer sentence in a test set it runs the pipeline twice -- once with the model
(``mode="llm"``) and once with the rules alone (``mode="rules"``) -- and counts, per entity
name, how many entities each found and how many the rules also found. The number that
matters is ``rules_recall_vs_llm``: of what the model read, how much did the rules read too.

    uv run python scripts/dev/compare_perceive_modes.py --limit 20
    uv run python scripts/dev/compare_perceive_modes.py --out runs/perceive-compare/report.json

Calls the model (``--model``), so it needs the same configuration as an evaluation run.
Nothing here writes new rules: a low recall is a finding for review, not something to patch.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

#: Entities the agent's own code reads during the turn. Below the threshold they are the
#: ones that decide whether a turn can start from the rules alone.
LOAD_BEARING = ("phone_ref", "sku", "size", "color", "qty", "budget_vnd", "room_area_m2", "payment")
THRESHOLD = 0.9
EXAMPLES_PER_KEY = 5


def load_turns(directory: Path, limit: int | None = None) -> list[dict]:
    """Every customer sentence of every call, with the date of its call."""
    turns: list[dict] = []
    for path in sorted(Path(directory).glob("*.json")):
        scenario = json.loads(path.read_text(encoding="utf-8"))
        current: date | None = None
        for call_id, call in scenario["calls"].items():
            if call.get("call_date"):
                current = date.fromisoformat(call["call_date"])
            elif current is not None:
                current = current + timedelta(days=int(call.get("days_later") or 0))
            if current is None:
                continue
            for index, text in enumerate(call.get("customer_turns") or [], start=1):
                turns.append({"scenario": scenario["scenario_id"], "call": call_id,
                              "turn": index, "text": text, "channel": call.get("channel"),
                              "call_date": current.isoformat()})
                if limit is not None and len(turns) >= limit:
                    return turns
    return turns


def _keys(perception) -> set[tuple[str, object]]:
    return {(e.name, e.value) for e in perception.entities}


async def compare(turns: list[dict], client, model: str) -> dict:
    """Per-name counts and the sentences the rules missed. ``client`` is the model client."""
    from ecommerce_callcenter_agent.guardrails.input import mask_input
    from ecommerce_callcenter_agent.guardrails.pii import PIIVault
    from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive

    counts: dict[str, dict] = defaultdict(lambda: {"llm_count": 0, "rules_count": 0, "both": 0})
    missed: dict[str, list[str]] = defaultdict(list)
    for item in turns:
        spoken = item["channel"] == "hotline"
        kind = "audio" if spoken else "chat"
        results = {}
        for mode in ("llm", "rules"):
            vault = PIIVault()          # a fresh vault per run, so tokens never leak across
            text = mask_input(vault, item["text"], spoken=spoken)
            prepared = await prepare_and_perceive(
                text, f"{item['call']}-t{item['turn']}", item["call_date"], source=kind,
                recent_context=[], client=client, model=model, vault=vault, mode=mode)
            results[mode] = prepared.perception
        llm_keys, rule_keys = _keys(results["llm"]), _keys(results["rules"])
        for name, value in llm_keys:
            counts[name]["llm_count"] += 1
            if (name, value) in rule_keys:
                counts[name]["both"] += 1
            elif len(missed[name]) < EXAMPLES_PER_KEY:
                missed[name].append(item["text"])
        for name, _ in rule_keys:
            counts[name]["rules_count"] += 1
    report = {}
    for name, row in sorted(counts.items()):
        recall = round(row["both"] / row["llm_count"], 3) if row["llm_count"] else None
        report[name] = {**row, "rules_recall_vs_llm": recall,
                        "load_bearing": name in LOAD_BEARING,
                        "below_threshold": bool(name in LOAD_BEARING and recall is not None
                                                and recall < THRESHOLD),
                        "missed_examples": missed.get(name, [])}
    return {"turns": len(turns), "threshold": THRESHOLD, "by_entity": report}


def render(report: dict) -> str:
    lines = [f"{'entity':16}{'llm':>6}{'rules':>7}{'both':>6}{'recall':>8}  note",
             "-" * 52]
    for name, row in report["by_entity"].items():
        recall = "" if row["rules_recall_vs_llm"] is None else f"{row['rules_recall_vs_llm']:.2f}"
        note = "LOW (load-bearing)" if row["below_threshold"] else ""
        lines.append(f"{name:16}{row['llm_count']:>6}{row['rules_count']:>7}{row['both']:>6}"
                     f"{recall:>8}  {note}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenarios", type=Path,
                        default=ROOT / "dataset" / "generated" / "test_set" / "public")
    parser.add_argument("--limit", type=int, default=None, help="only the first N sentences")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "perceive-compare" / "report.json")
    args = parser.parse_args()

    from dotenv import load_dotenv

    from ecommerce_callcenter_agent.llm.client import LLMClient

    load_dotenv(ROOT / ".env")
    turns = load_turns(args.scenarios, args.limit)
    report = asyncio.run(compare(turns, LLMClient(), args.model))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(render(report))
    print(f"\n{report['turns']} sentences -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
