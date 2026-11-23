"""2026-11-23: widen two ``must_say_any`` lists that rejected a correct answer.

* LBL-C019-J064 call_3 asks whether a sealed box extends an expired exchange window. An answer
  "the 7 days have passed, so you cannot exchange the size" refuses the extension in other words.
* LBL-C045-J094 call_1/call_2 are PB-06 calls (health). The checked action is the transfer
  (``tool_called: handoff.transfer``); saying the request went to a specialist is how the agent
  declines to advise, as the playbook says, so it is accepted next to the explicit refusals.

Each added phrase states the same outcome in other words; none comes from an agent's output.
"""
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "dataset" / "generated" / "test_set" / "public"
SPECIALIST = ["chuyển yêu cầu", "chuyển anh đến", "chuyển chị đến", "nhân viên chuyên môn", "người phụ trách"]
ADD = {
    ("LBL-C019-J064", "call_3"): ["không thể đổi", "không đổi được", "đã qua thời hạn", "đã quá hạn", "hết hạn đổi"],
    ("LBL-C045-J094", "call_1"): SPECIALIST,
    ("LBL-C045-J094", "call_2"): SPECIALIST,
}

for (scenario, call), phrases in ADD.items():
    path = ROOT / f"{scenario}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    lst = data["calls"][call]["success_if"]["must_say_any"]
    new = [p for p in phrases if p not in lst]
    lst.extend(new)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(scenario, call, "+", len(new))
