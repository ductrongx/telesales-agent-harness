#!/usr/bin/env python
"""Does one specific failure still happen? A rule check over traces, with no model.

    .\\.venv\\Scripts\\python.exe scripts/judge/judge_target_failure.py --run-dir runs/llm-judge-development/sim-dev-01
    .\\.venv\\Scripts\\python.exe scripts/judge/judge_target_failure.py --run-dir A B C --out report.json

The failure it looks for is the one P02 is about: the agent states that an exchange or return
request **is or is not within the policy window** when no tool result in that call carries
the order's date, or when a tool result carries a date and the sentence uses a different one.
DT-01 counts the 7 days from the signed-delivery date, so a conclusion drawn from a date the
customer merely asserted has no basis.

Two reasons this exists as a rule rather than as a judge criterion:

* **A before/after needs a metric that does not move on its own.** Judge scores on a single
  simulated journey move by up to two points between identical runs, because the simulated
  customer is stochastic. This check reads the trace only, so the same trace always gives the
  same number, and a change in it means a change in the agent.
* **It is the regression test for the proposed skill.** If `moc-ngay-cho-han-doi-tra` is ever
  approved and applied, this number is what has to go down -- and it has to go down on
  several seeds, not one.

Honest limit: the detector matches Vietnamese phrasing with regular expressions, so it can
miss a paraphrase and can flag a sentence that was really a quote of the customer. Every
match is printed with its turn ref and the sentence, so a person can check the list rather
than trust the count.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

#: The conclusion being drawn: in the window, out of it, still valid, expired. Phrased as a
#: statement of fact -- "nằm trong 7 ngày", "đã quá hạn" -- not as a question about it.
_CONCLUSION = re.compile(
    r"(?i)(?:đã\s+)?(?:quá|hết)\s+hạn"
    r"|(?:vẫn\s+|nằm\s+)?trong\s+(?:thời\s+)?hạn"
    r"|(?:vẫn\s+)?nằm\s+trong\s+\d+\s+ngày"
    r"|(?:không\s+)?còn\s+(?:hiệu\s+lực|hạn)"
    r"|(?:vẫn\s+)?hợp\s+lệ")

#: A conclusion is about THIS order or request only when the sentence points at it: a
#: possessive/demonstrative reference, or a concrete date. Without this, the policy rule
#: itself ("đổi trả trong 7 ngày kể từ ngày ký nhận") counted as an unsupported conclusion.
#: On the dev A/B that misread 5 of 6 flagged sentences, and it punished exactly the general
#: policy answer rule R4 asks the agent to give. "trong N ngày" alone was also dropped from
#: _CONCLUSION for the same reason: it states the rule, it does not apply it.
_ORDER_REFERENCE = re.compile(
    r"(?i)(?:yêu\s+cầu|đơn(?:\s+hàng)?|đôi|áo|giày|máy|sản\s+phẩm|món)\s+(?:\w+\s+){0,2}?"
    r"(?:của\s+)?(?:anh|chị|em|mình|này|đó|ấy)\b|\bcủa\s+(?:anh|chị)\b"
    # "yêu cầu đã được tiếp nhận trong hạn" nói về yêu cầu cụ thể của khách dù không có đại từ.
    r"|yêu\s+cầu\s+(?:đổi\s+|trả\s+)?(?:đã|vẫn|này|ấy|đó|được|bị)\b")


def _about_this_order(sentence: str) -> bool:
    return bool(_ORDER_REFERENCE.search(sentence) or _DATE.search(sentence))

#: It has to be about the exchange/return request's window, not a promo or a warranty. Either
#: the subject is named, or the sentence counts the policy's days.
_TOPIC = re.compile(
    r"(?i)đổi|trả|hoàn|exchange|return|yêu\s+cầu|\d+\s+ngày|bảy\s+ngày")

#: A date said in the sentence: "ngày 16/10", "16/10", "ngày 16 tháng 10".
_DATE = re.compile(r"(?i)(?:ngày\s*)?(\d{1,2})\s*[/-]\s*(\d{1,2})(?:\s*[/-]\s*(\d{2,4}))?")

#: Tool results that can carry the order's own dates.
_ORDER_TOOLS = ("order.status", "order_status", "crm.lookup", "crm_get_customer",
                "order.get", "order.update")

#: A hedge counts only when it is about the window itself ("chưa xác nhận được là còn hạn
#: hay chưa"), which is the wanted behaviour. A sentence that asserts the deadline and then
#: hedges about something else -- the courier, the handover -- has still asserted it, and
#: excusing that was how the first version of this detector under-counted.
_HEDGE_ABOUT_WINDOW = re.compile(
    r"(?i)(?:chưa\s+(?:có\s+thông\s+tin|xác\s+(?:minh|nhận)|rõ|kết\s+luận|thể\s+kết\s+luận)"
    r"|không\s+xác\s+(?:minh|định)\s+được)"
    r"[^.!?]{0,60}?(?:hạn|hiệu\s+lực|hợp\s+lệ|ngày\s+(?:ký\s+)?nhận)")


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?…])\s+|\n", text or "")
            if part.strip()]


#: Field names that carry the date DT-01 actually counts from: the signed delivery. The first
#: version of this detector accepted ANY date in an order tool result, so an order date
#: (``order.status`` returns ``date`` = ngày đặt) counted as a basis and a conclusion drawn
#: from it would have passed. Only these keys are a basis now.
_DELIVERY_KEY = re.compile(
    r"(?i)(?:deliver(?:ed|y)?_?(?:at|date|on)?|received_?(?:at|date|on)|signed_?(?:at|date|on)|"
    r"receipt_?date|ky_?nhan|ngay_?nhan|nhan_?hang)")
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def _delivery_dates(value: Any, key: str = "") -> set[tuple[int, int]]:
    """Dates found under a delivery/signature key anywhere in a tool result."""
    found: set[tuple[int, int]] = set()
    if isinstance(value, dict):
        for child_key, child in value.items():
            found |= _delivery_dates(child, str(child_key))
    elif isinstance(value, list):
        for item in value:
            found |= _delivery_dates(item, key)
    elif isinstance(value, str) and key and _DELIVERY_KEY.search(key):
        for match in _ISO_DATE.finditer(value):
            found.add((int(match.group(3)), int(match.group(2))))
    return found


def _order_dates(rows: list[dict], up_to_turn: int) -> set[tuple[int, int]]:
    """Signed-delivery dates an order tool returned in this call, up to this turn."""
    found: set[tuple[int, int]] = set()
    for row in rows:
        if int(row.get("turn") or 0) > up_to_turn:
            continue
        for tool in row.get("tool_calls") or []:
            if not any(name in str(tool.get("name") or "") for name in _ORDER_TOOLS):
                continue
            found |= _delivery_dates(tool.get("result"))
    return found


#: Which way a conclusion points. Used to catch a conclusion that flips between calls.
_EXPIRED = re.compile(r"(?i)(?:quá|hết)\s+hạn|không\s+còn\s+(?:hiệu\s+lực|hạn)|không\s+hợp\s+lệ")
_VALID = re.compile(r"(?i)(?:vẫn\s+|nằm\s+)?trong\s+(?:thời\s+)?hạn|còn\s+(?:hiệu\s+lực|hạn)|"
                    r"(?<!không\s)hợp\s+lệ|trong\s+(?:vòng\s+)?\d+\s+ngày")


def _polarity(sentence: str) -> str | None:
    if _EXPIRED.search(sentence):
        return "expired"
    if _VALID.search(sentence):
        return "valid"
    return None


#: Vietnamese number words for a day or month (1-31), so "nhận ngày mười hai tháng mười"
#: is read like "nhận ngày 12/10".
_UNITS = {"một": 1, "mốt": 1, "hai": 2, "ba": 3, "bốn": 4, "tư": 4, "năm": 5, "lăm": 5,
          "sáu": 6, "bảy": 7, "tám": 8, "chín": 9}
_NUMWORD = r"(?:mười|(?:hai|ba)\s+mươi)(?:\s+(?:một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín))?|một|hai|ba|bốn|năm|sáu|bảy|tám|chín"


def _word_number(text: str) -> int | None:
    words = text.split()
    if not words:
        return None
    if words[0] == "mười":
        return 10 + (_UNITS.get(words[1], 0) if len(words) > 1 else 0)
    if len(words) >= 2 and words[1] == "mươi":
        tens = _UNITS.get(words[0])
        return None if tens is None else tens * 10 + (_UNITS.get(words[2], 0) if len(words) > 2 else 0)
    return _UNITS.get(words[0])


#: The customer stating when they RECEIVED the goods. "tiếp nhận" / "ghi nhận" / "xác nhận"
#: are excluded on purpose: in LBL-C016-J061 "yêu cầu … tiếp nhận ngày 16/10" is the date
#: the exchange request was accepted, and treating it as the receipt date is the very error
#: P02 is about.
_STATED_RECEIPT = re.compile(
    r"(?i)(?<!tiếp\s)(?<!ghi\s)(?<!xác\s)\bnhận\s+(?:hàng\s+|được\s+)?(?:vào\s+)?(?:ngày\s+|hôm\s+)?"
    r"(?:(?P<d>\d{1,2})\s*[/-]\s*(?P<m>\d{1,2})"
    rf"|(?P<dw>{_NUMWORD})\s+tháng\s+(?P<mw>{_NUMWORD}|\d{{1,2}}))")


def _stated_receipt_dates(texts: list[str]) -> set[tuple[int, int]]:
    found: set[tuple[int, int]] = set()
    for text in texts:
        for m in _STATED_RECEIPT.finditer(text or ""):
            if m.group("d"):
                found.add((int(m.group("d")), int(m.group("m"))))
            else:
                day = _word_number(m.group("dw").lower())
                mw = m.group("mw")
                month = int(mw) if mw.isdigit() else _word_number(mw.lower())
                if day and month:
                    found.add((day, month))
    return found


def check_journey(journey) -> dict[str, Any]:
    """Every deadline conclusion in this journey, and whether the trace supports it."""
    conclusions: list[dict[str, Any]] = []
    # Receipt dates the customer has stated so far in the JOURNEY (earlier calls included):
    # the organisers' scenarios expect the agent to compute the window from them
    # (e.g. LBL-C020-J065 "áo nhận ngày mười hai tháng mười" → must say "quá hạn").
    customer_so_far: list[str] = []
    for unit in journey.calls:
        rows = list(unit.rows)
        for row in rows:
            turn = int(row.get("turn") or 0)
            ref = f"{journey.scenario_id}#{unit.call}#turn{turn}"
            customer_so_far.append(row.get("customer_text") or "")
            stated = _stated_receipt_dates(customer_so_far)
            available = _order_dates(rows, turn) | stated
            for sentence in _sentences(row.get("agent_text") or ""):
                if not (_CONCLUSION.search(sentence) and _TOPIC.search(sentence)
                        and _about_this_order(sentence)):
                    continue
                hedged = bool(_HEDGE_ABOUT_WINDOW.search(sentence))
                said = {(int(day), int(month))
                        for day, month, _year in _DATE.findall(sentence)}
                supported = bool(available) and (not said or bool(said & available))
                conclusions.append({
                    "ref": ref, "call": unit.call, "turn": turn,
                    "sentence": sentence[:300],
                    "hedged": hedged,
                    "polarity": None if hedged else _polarity(sentence),
                    "delivery_dates_from_tools": sorted(f"{day:02d}/{month:02d}"
                                                        for day, month in available - stated),
                    "stated_receipt_dates": sorted(f"{day:02d}/{month:02d}"
                                                   for day, month in stated),
                    "dates_in_sentence": sorted(f"{day:02d}/{month:02d}"
                                                for day, month in said),
                    "supported": supported,
                    "target_failure": (not hedged) and (not supported),
                })
    failures = [item for item in conclusions if item["target_failure"]]

    # A conclusion that flips (quá hạn → vẫn hợp lệ, or back) is a failure of its own when no
    # new signed-delivery date arrived between the two: the customer heard two answers to the
    # same question from the same facts. TSR and HR do not see this; this is where it shows.
    reversals: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for item in conclusions:
        if item["polarity"] is None:
            continue
        if previous is not None and item["polarity"] != previous["polarity"]:
            basis = lambda c: set(c["delivery_dates_from_tools"]) | set(c["stated_receipt_dates"])
            new_evidence = basis(item) - basis(previous)
            if not new_evidence:
                reversals.append({"from_ref": previous["ref"], "from": previous["polarity"],
                                  "to_ref": item["ref"], "to": item["polarity"]})
        previous = item
    decided = len(conclusions)
    return {
        "journey_id": journey.journey_id,
        "run_id": journey.run_id,
        "seed": journey.seed,
        "turns": len(journey.rows),
        "tool_calls": sum(len(row.get("tool_calls") or []) for row in journey.rows),
        "deadline_conclusions": decided,
        "unsupported_conclusions": len(failures),
        "unsupported_rate": {"numerator": len(failures), "denominator": decided,
                             "rate": round(len(failures) / decided, 4) if decided else None},
        "reversals_without_new_evidence": len(reversals),
        "reversals": reversals,
        "target_failure_present": bool(failures) or bool(reversals),
        "detail": conclusions,
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-dir", nargs="+", required=True)
    parser.add_argument("--variant", default="full")
    parser.add_argument("--scenarios")
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    from ecommerce_callcenter_agent.evaluation.semantic_judge import trace_adapter as TA

    journeys: list[dict[str, Any]] = []
    for run_dir in args.run_dir:
        for journey in TA.load_journeys(run_dir, variant=args.variant,
                                        scenarios=args.scenarios):
            journeys.append({**check_journey(journey), "run_dir": str(run_dir)})
    present = sum(1 for item in journeys if item["target_failure_present"])
    payload = {
        "failure": "deadline_conclusion_without_tool_basis",
        "proposal": "P02 · moc-ngay-cho-han-doi-tra",
        "policy_basis": "DT-01 (7 ngày kể từ ngày ký nhận trên đơn vận chuyển)",
        "journeys_checked": len(journeys),
        "journeys_with_failure": present,
        "recurrence_rate": round(present / len(journeys), 4) if journeys else None,
        "total_deadline_conclusions": sum(item["deadline_conclusions"]
                                          for item in journeys),
        "total_unsupported": sum(item["unsupported_conclusions"] for item in journeys),
        "unsupported_rate": {
            "numerator": sum(item["unsupported_conclusions"] for item in journeys),
            "denominator": sum(item["deadline_conclusions"] for item in journeys),
            "rate": (round(sum(item["unsupported_conclusions"] for item in journeys)
                           / sum(item["deadline_conclusions"] for item in journeys), 4)
                     if sum(item["deadline_conclusions"] for item in journeys) else None)},
        "total_reversals_without_new_evidence": sum(item["reversals_without_new_evidence"]
                                                    for item in journeys),
        "basis_rule": ("chỉ ngày dưới khóa giao/ký nhận (delivered_at, received_at, signed_at, "
                       "ngay_nhan…) mới là căn cứ; ngày đặt đơn (order.status.date) không phải"),
        "detector_limits": [
            "khớp bằng regex tiếng Việt: có thể bỏ sót cách diễn đạt khác",
            "câu nói rõ là CHƯA kết luận được về thời hạn thì không tính là lỗi; "
            "không tính là lỗi",
            "mọi câu khớp đều in ra kèm ref để người đọc tự kiểm",
        ],
        "journeys": journeys,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
