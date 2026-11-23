"""How the structural callback reader fares against the callback labels, with no model calls.

For every call in the given scenario sets:

* labelled with a ``schedule.callback`` and a ``callback_at``: does a customer turn yield
  that exact moment (match), a different one (WRONG: the host would book it), only
  ambiguous readings (the model asks), or nothing;
* not labelled with a callback: how many customer turns still yield a moment (the host would
  book it if the classifier also read an agreement) -- the false-positive exposure.

A measurement, not a tuning loop: rules are not to be edited to make a listed case pass.

    uv run python -X utf8 scripts/eval/callback_slots.py dataset/generated/test_set/public \
        dataset/generated/test_set/private_v2 dataset/btc/test_set/public_sample
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, Slot, callback_slot


def _turns(call: dict) -> list[str]:
    return list(call.get("customer_turns_asr") or call.get("customer_turns") or [])


def main(paths: list[str]) -> None:
    for root in paths:
        stats = collections.Counter()
        wrong, missed = [], []
        for path in sorted(Path(root).glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            for name, call in (data.get("calls") or {}).items():
                call_date = call.get("call_date")
                if not call_date:
                    continue
                success = call.get("success_if") or {}
                label = (success.get("args_match") or {}).get("callback_at") \
                    if success.get("tool_called") == "schedule.callback" else None
                readings = [(text, callback_slot(text, call_date)) for text in _turns(call)]
                slots = [(text, r.at) for text, r in readings if isinstance(r, Slot)]
                if label:
                    stats["labelled"] += 1
                    label = label[:16]
                    if any(at == label for _, at in slots):
                        stats["match"] += 1
                    elif slots:
                        stats["WRONG"] += 1
                        wrong.append((path.stem, name, label, slots))
                    elif any(isinstance(r, Ambiguous) for _, r in readings):
                        stats["ambiguous"] += 1
                    else:
                        stats["none"] += 1
                        missed.append((path.stem, name, label, _turns(call)[-2:]))
                else:
                    stats["unlabelled_calls"] += 1
                    stats["unlabelled_turns_with_moment"] += bool(slots)
        print(f"== {root}: {dict(stats)}")
        for item in wrong:
            print("  WRONG", item)
        for item in missed[:8]:
            print("  none ", item)


if __name__ == "__main__":
    main(sys.argv[1:])
