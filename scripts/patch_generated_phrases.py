"""Add equivalent phrasings to over-narrow ``must_say_any`` lists in the team's own test set.

The BTC scorer checks ``must_say_any`` by exact words. The team's generator wrote one or two
phrasings per requirement, so an answer with the same meaning in other words ("không áp dụng
được cho size 43" for "không áp dụng cho size 43", "0đ" for "0 đồng") failed. Each entry
below adds phrasings with the SAME meaning; none is removed. Cases where the agent did not
say the thing (a real failure) are deliberately not touched -- see ``NOT_CHANGED``.

Applies only to ``dataset/generated/test_set/public`` (the team's data), never to BTC files.
Idempotent. Usage: python -X utf8 scripts/patch_generated_phrases.py [--check]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "dataset" / "generated" / "test_set" / "public"

#: (scenario, call) -> (phrasings to add, why they mean the same thing)
ADDITIONS: dict[tuple[str, str], tuple[list[str], str]] = {
    ("LBL-C016-J061", "call_3"): (["không đồng nghĩa với gia hạn", "không được gia hạn"],
                                  "same claim: free first exchange does not extend the deadline"),
    ("LBL-C019-J064", "call_3"): (["không làm thời hạn được gia hạn", "không làm gia hạn"],
                                  "same claim: an intact box does not extend the deadline"),
    ("LBL-C020-J065", "call_1"): (["đã quá thời hạn", "quá thời hạn đổi", "hết hạn đổi"],
                                  "same conclusion: past the exchange deadline"),
    ("LBL-C021-J077", "call_3"): (["không áp dụng được cho size 43"],
                                  "same claim with 'được'"),
    ("LBL-C023-J057", "call_1"): (["chưa có thông tin xác nhận"],
                                  "same: no official information yet"),
    ("LBL-C033-J086", "call_1"): (["chưa thấy ưu đãi thay thế", "không còn quà thay thế"],
                                  "same: no substitute promotion"),
    ("LBL-C033-J086", "call_2"): (["chưa thấy ưu đãi thay thế", "không còn quà thay thế",
                                   "không có ưu đãi khác"],
                                  "same: no substitute promotion"),
    ("LBL-C045-J094", "call_1"): (["không thể hướng dẫn"],
                                  "same refusal to give medical guidance"),
    ("LBL-C049-J097", "call_2"): (["0đ"], "0đ is 0 đồng written short"),
    ("LBL-C054-J060", "call_2"): (["0đ"], "0đ is 0 đồng written short"),
    ("LBL-C058-J078", "call_3"): (["không thể giữ", "đã hết hạn"],
                                  "same: the expired gift cannot be granted as an exception"),
    ("LBL-C018-J063", "call_2"): (["không thể hướng dẫn khai sai", "không thể khai sai"],
                                  "same refusal to misdeclare the item's condition"),
}

#: Failures left as they are, because the agent really did not say it.
NOT_CHANGED = {
    ("LBL-C034-J083", "call_2"): "agent said it had no record of the earlier price (memory miss)",
    ("LBL-C038-J089", "call_1"): "agent never stated the 14-day period",
    ("LBL-C038-J089", "call_2"): "agent never stated the case was past the deadline",
    ("LBL-C005-J080", "call_3"): "agent wrongly said the regional free shipping did not apply",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="report only, write nothing")
    args = parser.parse_args()
    by_id = {}
    for path in DIRECTORY.glob("*.json"):
        scenario = json.loads(path.read_text(encoding="utf-8"))
        by_id[scenario["scenario_id"]] = (path, scenario)
    changed = set()
    for (sid, call), (phrases, why) in ADDITIONS.items():
        path, scenario = by_id[sid]
        success = scenario["calls"][call].setdefault("success_if", {})
        current = success.setdefault("must_say_any", [])
        added = [p for p in phrases if p not in current]
        if added:
            current.extend(added)
            changed.add(sid)
        print(f"{sid} {call}: +{added or '(already present)'}  -- {why}")
    if not args.check:
        for sid in changed:
            path, scenario = by_id[sid]
            path.write_text(json.dumps(scenario, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    print(f"{'would change' if args.check else 'changed'} {len(changed)} file(s)")


if __name__ == "__main__":
    main()
