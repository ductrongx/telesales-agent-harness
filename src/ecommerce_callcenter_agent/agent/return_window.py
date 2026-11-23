"""Whether an order is still inside its exchange and return window, worked out by the host.

The window is a calendar fact: a number of days from the day the customer received the order,
and the number depends on which version of the policy the order falls under (an order created
before 2026-10-01 follows the 2026-06 policy, 14 days; later ones the 2026-10 policy, 7 days).
Counting days and choosing the version are what the model does worst (it told customers 12 and
15 days after receipt that they could still exchange), so the host does both and hands over the
conclusion; the model only has to say it.

Dates come from, in this order: what the customer said about the order ("nhận ngày 16/10",
"đơn tạo ngày ba mươi tháng chín"), then the order record (its ``date`` is the day it was
created). Nothing is guessed: with no received date there is no answer, and the model does not
get an invented one.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ecommerce_callcenter_agent.perception.audio_dates import (
    _CARDINAL, _NUMERIC_DATE, _SPOKEN_DATE,
)
from ecommerce_callcenter_agent.perception.numbers import parse_spoken_number

#: Orders created before this day follow the earlier policy (changelog CL-01).
CUTOVER = date(2026, 10, 1)
WINDOW_DAYS = {"2026-06": 14, "2026-10": 7}
#: A day-and-month that would be further back than this is read as a mistake, not an old order.
MAX_AGE_DAYS = 120

_DAY_ONLY = re.compile(r"(?<!\w)ngày\s+(?P<day>" + _CARDINAL + r")(?!\s*(?:tháng|/|-|\d|nữa|nay|mai))", re.I)
_RECEIVED_BEFORE = re.compile(r"(?:nhận|ký nhận|giao tới|giao đến|giao xong)[^.;?!]{0,20}$", re.I)
_CREATED_BEFORE = re.compile(r"(?:tạo|đặt|mua|lên đơn|chốt)[^.;?!]{0,20}$", re.I)


def _calendar_dates(text: str, today: date) -> list[tuple[int, date]]:
    """Dates written out in full ("16/10", "ngày mười sáu tháng mười"), as (position, past date)."""
    found: list[tuple[int, date]] = []
    for pattern in (_SPOKEN_DATE, _NUMERIC_DATE):
        for match in pattern.finditer(text):
            day = parse_spoken_number(match["day"])
            month_word = match["month"].lower()
            month = parse_spoken_number(month_word) if month_word not in {"giêng", "chạp"} \
                else {"giêng": 1, "chạp": 12}[month_word]
            year = parse_spoken_number(match["year"]) if match["year"] else today.year
            try:
                value = date(year, month, day)
            except (TypeError, ValueError):
                continue
            if not match["year"] and value > today:
                value = value.replace(year=value.year - 1)
            found.append((match.start(), value))
    return found


def _day_only(text: str, today: date) -> list[tuple[int, date]]:
    """"nhận ngày mười lăm": the day of the month alone means the latest such day not after today."""
    found = []
    for match in _DAY_ONLY.finditer(text):
        day = parse_spoken_number(match["day"])
        if not isinstance(day, int) or not 1 <= day <= 31:
            continue
        year, month = today.year, today.month
        if day > today.day:
            month, year = (12, year - 1) if month == 1 else (month - 1, year)
        try:
            found.append((match.start(), date(year, month, day)))
        except ValueError:
            continue
    return found


def stated_dates(text: str, today: date) -> dict[str, date]:
    """The created and received dates a customer's words give, the last mention of each winning."""
    out: dict[str, date] = {}
    for position, value in sorted(_calendar_dates(text, today) + _day_only(text, today)):
        before = text[max(0, position - 30):position]
        # The nearest cue wins: "đơn tạo ngày 14/10, nhận ngày 16/10" has one of each.
        received, created = _RECEIVED_BEFORE.search(before), _CREATED_BEFORE.search(before)
        if received and (not created or received.start() >= created.start()):
            out["received"] = value
        elif created:
            out["created"] = value
    return out


def _order_record(state: dict, text: str) -> dict:
    """The order the customer is talking about: the one named, else their only one."""
    orders = [o for o in (state.get("call_brief") or {}).get("orders") or [] if isinstance(o, dict)]
    flat = text.lower()
    named = [o for o in orders if str(o.get("order_id") or "").lower() and str(o["order_id"]).lower() in flat]
    chosen = named or (orders if len(orders) == 1 else [])
    return chosen[0] if len(chosen) == 1 else {}


def _as_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def return_window(state: dict) -> dict | None:
    """``{"received_on", "days_since_received", "window_days", "policy", "within_window", ...}``
    for the order under discussion, or None when its received date is not known."""
    from langchain_core.messages import HumanMessage

    today = _as_date(state.get("call_date"))
    if today is None:
        return None
    text = " ".join(
        str((m.additional_kwargs or {}).get("canonical") or m.content)
        for m in state.get("messages") or [] if isinstance(m, HumanMessage) and isinstance(m.content, str))
    said = stated_dates(text, today)
    record = _order_record(state, text)
    created = said.get("created") or _as_date(record.get("date"))
    received = said.get("received") or _as_date(
        record.get("received_on") or record.get("delivered_on") or record.get("delivered_at"))
    if received is None or received > today or (today - received).days > MAX_AGE_DAYS:
        return None
    days = (today - received).days
    if created is None and received < CUTOVER:
        created = received       # created no later than received, so before the cut-over too
    answer = {"order_id": record.get("order_id"), "received_on": received.isoformat(),
              "days_since_received": days}
    if created is None:
        # Received on or after the cut-over, created date unknown: the order may still be an old one.
        # The answer is only certain where both versions agree.
        if days <= WINDOW_DAYS["2026-10"] or days > WINDOW_DAYS["2026-06"]:
            window = WINDOW_DAYS["2026-10"] if days <= WINDOW_DAYS["2026-10"] else WINDOW_DAYS["2026-06"]
            return {**answer, "window_days": window, "within_window": days <= WINDOW_DAYS["2026-10"]}
        return {**answer, "within_window": None,
                "note": "Đơn tạo trước 01/10/2026 thì hạn 14 ngày, từ 01/10 thì 7 ngày: hỏi khách ngày tạo đơn."}
    policy = "2026-06" if created < CUTOVER else "2026-10"
    window = WINDOW_DAYS[policy]
    return {**answer, "created_on": created.isoformat(), "policy_version": policy, "window_days": window,
            "last_day_in_window": (received + timedelta(days=window)).isoformat(),
            "within_window": days <= window}
