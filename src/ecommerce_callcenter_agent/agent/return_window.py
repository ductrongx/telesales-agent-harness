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


# -- what the reply may say about it ----------------------------------------------------

#: A sentence saying the exchange or return can still be made: "vẫn còn trong thời gian đổi",
#: "vẫn đổi được", "còn hạn đổi trả", "đủ điều kiện đổi".
_SAYS_WITHIN = re.compile(
    r"(?:vẫn|còn)\s+(?:còn\s+)?(?:nằm\s+)?(?:trong\s+)?(?:thời\s+gian|thời\s+hạn|hạn)\s+(?:được\s+)?(?:đổi|trả|hoàn)"
    r"|vẫn\s+(?:có\s+thể\s+|được\s+|kịp\s+)?(?:đổi|trả|hoàn)(?:\s+trả)?\s+(?:được|bình thường|size|sang|hàng|sản phẩm)"
    r"|còn\s+hạn\s+(?:đổi|trả)|(?<!không )(?<!chưa )đủ\s+điều\s+kiện\s+(?:đổi|trả|hoàn)", re.I)
#: A sentence saying it can no longer be made.
_SAYS_PAST = re.compile(
    r"quá\s+(?:thời\s+)?hạn|hết\s+(?:thời\s+)?hạn|quá\s+(?:\d+|bảy|mười bốn)\s+ngày"
    r"|(?:không|chưa)\s+(?:đủ\s+điều\s+kiện|thể|được)\s+(?:để\s+)?(?:đổi|trả|hoàn)", re.I)
#: The agent carrying out, or offering to carry out, the exchange itself.
_DOES_EXCHANGE = re.compile(
    r"(?:tiến hành|thực hiện|xử lý|làm|lên|tạo)\s+(?:việc\s+|yêu cầu\s+|đơn\s+|thủ tục\s+)?(?:đổi|trả|hoàn)"
    r"|em\s+(?:sẽ\s+)?(?:đổi|hoàn)\s+[^.?!]{0,30}\bcho\s+(?:anh|chị|em|mình|cô|chú|bác)", re.I)
#: A defect is its own rule, not the ordinary window.
_DEFECT = re.compile(r"\b(?:lỗi|hỏng|hư|bảo hành)\b", re.I)


def _statement(window: dict) -> str:
    received = date.fromisoformat(window["received_on"]).strftime("%d/%m/%Y")
    days = window["days_since_received"]
    # The window's length is said only when the policy version is known; with the created date
    # unknown the answer is the same under both versions, but neither length is "the" one.
    limit = f" {window['window_days']} ngày" if window.get("policy_version") else ""
    if window["within_window"]:
        return (f"Dạ hàng nhận ngày {received}, đến hôm nay là {days} ngày, vẫn trong hạn đổi trả"
                f"{limit} theo chính sách ạ.")
    return (f"Dạ hàng nhận ngày {received}, đến hôm nay là {days} ngày, đã quá hạn đổi trả{limit} "
            f"theo chính sách nên em chưa thể đổi được ạ.")


def bind_return_window(text: str, state: dict) -> tuple[str, int]:
    """Hold what the reply says about the exchange window to the window the host computed.

    The host counts the days and picks the policy version (``return_window``); a sentence that
    says the opposite is replaced by the computed statement, and outside the window the agent
    does not offer to carry the exchange out. Returns the text and how many sentences changed.
    """
    from ecommerce_callcenter_agent.agent.turn_kind import sentences

    if not text or not (_SAYS_WITHIN.search(text) or _SAYS_PAST.search(text)
                        or _DOES_EXCHANGE.search(text)):
        return text, 0
    window = return_window(state)
    if not window or window.get("within_window") is None or "window_days" not in window:
        return text, 0
    within = window["within_window"]
    agrees = _SAYS_WITHIN if within else _SAYS_PAST
    parts = sentences(text)
    # The reply already says it right: what is left is only to drop what contradicts it.
    stated = any(agrees.search(part) and not _DEFECT.search(part) for part in parts)
    out, changed = [], 0
    for sentence in parts:
        if _DEFECT.search(sentence):
            out.append(sentence)
            continue
        contradicts = bool(_SAYS_PAST.search(sentence)) if within else bool(_SAYS_WITHIN.search(sentence))
        offers = not within and bool(_DOES_EXCHANGE.search(sentence))
        if contradicts or offers:
            changed += 1
            if not stated:
                out.append(_statement(window))
                stated = True
            continue
        out.append(sentence)
    return (" ".join(out), changed) if changed else (text, 0)
