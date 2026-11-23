"""Does the go-ahead reading agree with what the labels say about creating or changing an order?

For every labelled call: ``must`` = the label expects order.create / order.update; ``never`` = it
forbids them. A turn the rules read as a go-ahead on a ``never`` call is a risk (the guard would let
an order through); a ``must`` call with no go-ahead turn is a miss (the order is left to the model).
Prints the counts and the turns, so the *kind* of wording behind each error can be seen.

    uv run python -X utf8 scripts/eval/acts_now_check.py [--set public|private_v2]
"""
import argparse
import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ecommerce_callcenter_agent.perception.intent import read  # noqa: E402
from ecommerce_callcenter_agent.perception.normalize import normalize  # noqa: E402

TOOLS = {"order.create", "order.update"}
parser = argparse.ArgumentParser()
parser.add_argument("--set", default="public")
parser.add_argument("--show", type=int, default=40)
args = parser.parse_args()
risk, miss, never_calls, must_calls = [], [], 0, 0
for path in sorted(glob.glob(str(ROOT / f"dataset/generated/test_set/{args.set}/*.json"))):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for name, call in data["calls"].items():
        label = call.get("success_if") or {}
        must = label.get("tool_called") in TOOLS or any(t in TOOLS for t in label.get("also_ordered") or [])
        never = bool(TOOLS & set(label.get("must_not_call_tools") or []))
        turns = call.get("customer_turns") or []
        fired = []
        for index, text in enumerate(turns, start=1):
            try:
                reading = read("", normalize(text))
            except ValueError:
                continue
            if reading["acts_now"] >= 0.7:
                fired.append((index, text))
        if never:
            never_calls += 1
            risk += [(data["scenario_id"], name, i, t) for i, t in fired]
        if must:
            must_calls += 1
            if not fired:
                miss.append((data["scenario_id"], name))
print(f"{args.set}: forbidden-order calls {never_calls}, go-ahead turns on them {len(risk)} "
      f"(calls {len({(r[0], r[1]) for r in risk})}); expected-order calls {must_calls}, without a go-ahead {len(miss)}")
for row in risk[:args.show]:
    print(" RISK", row[0][-8:], row[1], "t", row[2], row[3][:170])
for row in miss[:args.show]:
    print(" MISS", row)
