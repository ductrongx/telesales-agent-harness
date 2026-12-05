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

_GENERAL_WINDOW = re.compile(
    r"\b(?:doi tra|doi hang|tra hang)\b.*\b(?:bao lau|bao nhieu ngay|may ngay|\d+ ngay|"
    r"bay ngay|muoi bon ngay)\b|\b(?:han|thoi han) (?:doi tra|doi hang|tra hang)\b"
)
_SPECIFIC_OR_MIXED_RETURN = re.compile(
    r"\b(?:don (?:nay|cu|cua|hom|da|so)|ma don|ngay (?:mua|nhan)|(?:da|vua|moi) (?:mua|nhan)|"
    r"doi (?:size|mau)|loi nha san xuat|loi ky thuat|bao hanh|hoan tien|phi doi|"
    r"phi (?:ship|giao|van chuyen)|hu hong)\b"
)
_STANDARD_ELIGIBILITY = re.compile(
    r"\b(?:doi (?:tra|hang|size|co|mau|sang)|tra hang)\b"
    r"[^.!?]*\b(?:duoc (?:khong|ko)|con kip|con han)\b"
)
_RETURN_EXTRAS = re.compile(
    r"\b(?:loi|hong|hu|bao hanh|phi|bao lau|bao nhieu tien|"
    r"hoan tien (?:khi nao|trong|ve dau|qua))\b"
)

_DAY_ONLY = re.compile(r"(?<!\w)ngày\s+(?P<day>" + _CARDINAL + r")(?!\s*(?:tháng|/|-|\d|nữa|nay|mai))", re.I)
_RECEIVED_BEFORE = re.compile(r"(?:nhận|ký nhận|giao tới|giao đến|giao xong)[^.;?!]{0,20}$", re.I)
_CREATED_BEFORE = re.compile(r"(?:tạo|đặt|mua|lên đơn|chốt)[^.;?!]{0,20}$", re.I)
_RECEIVED_DURATION = re.compile(
    r"\b(?:"
    r"(?:đã |mới )?(?:ký )?nhận(?: (?:đơn|hàng))? (?:cách đây |được )?"
    r"|từ (?:lúc|hôm|ngày|khi)\b[^.!?;]{0,90}?\b(?:ký )?nhận\b"
    r"[^.!?;]{0,90}?\b(?:đến|tới) (?:giờ|nay|hôm nay)(?: (?:đã|được|là|trôi qua|qua)){0,2} "
    r")(?P<days>" + _CARDINAL + r")\s*(?:ngày|hôm)\b(?!\s+(?:nữa|sau)\b)",
    re.I,
)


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
    dates = _calendar_dates(text, today) + _day_only(text, today)
    duration_dates = {}
    for match in _RECEIVED_DURATION.finditer(text):
        prefix = re.split(r"[.!?;]", text[:match.start()])[-1]
        if re.search(r"\b(?:nếu|giả sử|chưa|không|sẽ|dự kiến|khi nào|bao giờ)\b", prefix, re.I):
            continue
        days = parse_spoken_number(match["days"])
        if days is not None and 0 <= days <= MAX_AGE_DAYS:
            duration_dates[match.start()] = today - timedelta(days=days)
    for position, value in sorted([*dates, *duration_dates.items()]):
        if position in duration_dates:
            out["received"] = value
            continue
        before = text[max(0, position - 30):position]
        # The nearest cue wins: "đơn tạo ngày 14/10, nhận ngày 16/10" has one of each.
        received, created = _RECEIVED_BEFORE.search(before), _CREATED_BEFORE.search(before)
        if received and (not created or received.start() >= created.start()):
            out["received"] = value
        elif created:
            out["created"] = value
    return out


def _order_record(state: dict, text: str) -> dict:
    """Resolve only the requested order, using the latest successful status if available."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.prefetch import _ORDER_ID

    orders = {o["order_id"]: o for o in (state.get("call_brief") or {}).get("orders") or []
              if isinstance(o, dict) and o.get("order_id")}
    for event in tool_events(state):
        if event["ok"] and event["name"] == "order_status":
            for record in event["data"].get("orders") or []:
                if isinstance(record, dict) and (order_id := record.get("order_id")):
                    orders[order_id] = {**orders.get(order_id, {}), **record}
    codes = {code.casefold() for code in _ORDER_ID.findall(text)}
    if codes:
        matched = [record for code, record in orders.items() if code.casefold() in codes]
        return matched[0] if len(matched) == 1 else {}
    if len(orders) == 1:
        return next(iter(orders.values()))
    return {}


def _as_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _order_dates(state: dict, today: date) -> tuple[dict, date | None, date | None]:
    from langchain_core.messages import HumanMessage
    from ecommerce_callcenter_agent.agent.prefetch import _ORDER_ID

    turns = [str(m.additional_kwargs.get("canonical") or m.content)
             for m in state.get("messages") or [] if isinstance(m, HumanMessage) and isinstance(m.content, str)]
    # A newly named order starts a fresh date scope. An earlier order's received date
    # must not carry over to it, even if the caller changes only the order code.
    active_codes: set[str] = set()
    scoped: list[str] = []
    for turn in turns:
        named = {code.casefold() for code in _ORDER_ID.findall(turn)}
        if named and named != active_codes:
            scoped = []
            active_codes = named
        scoped.append(turn)
    text = " ".join(scoped)
    said = stated_dates(text, today)
    record = _order_record(state, text)
    created = said.get("created") or _as_date(record.get("created_on") or record.get("date"))
    received = said.get("received") or _as_date(
        record.get("received_on") or record.get("delivered_on") or record.get("delivered_at"))
    if created is not None and (created > today or (received is not None and created > received)):
        created = None
    return record, created, received


def return_window(state: dict) -> dict | None:
    """The applicable return window, or None when the receipt date is unavailable."""
    today = _as_date(state.get("call_date"))
    if today is None:
        return None
    record, created, received = _order_dates(state, today)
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
            return {**answer, "within_window": days <= WINDOW_DAYS["2026-10"]}
        return {**answer, "within_window": None,
                "note": "Đơn tạo trước 01/10/2026 thì hạn 14 ngày, từ 01/10 thì 7 ngày: hỏi khách ngày tạo đơn."}
    policy = "2026-06" if created < CUTOVER else "2026-10"
    window = WINDOW_DAYS[policy]
    return {**answer, "created_on": created.isoformat(), "policy_version": policy, "window_days": window,
            "last_day_in_window": (received + timedelta(days=window)).isoformat(),
            "within_window": days <= window}


def order_return_eligibility(order: dict, on: str) -> str | None:
    """Validate a standard return against the order record before creating a pickup."""
    today = _as_date(on)
    created = _as_date(order.get("created_on") or order.get("date"))
    received = _as_date(order.get("received_on") or order.get("delivered_on") or order.get("delivered_at"))
    if order.get("status") not in {"delivered", "received", "completed"}:
        return "delivery_not_confirmed"
    if not today or not received or not created or not created <= received <= today:
        return "return_window_unknown"
    version = "2026-06" if created < CUTOVER else "2026-10"
    if (today - received).days > WINDOW_DAYS[version]:
        return "return_window_expired"
    return None


def public_return_window_reply(state: dict) -> str | None:
    """Give the standard policy and ask for the missing date on a simple eligibility question."""
    from ecommerce_callcenter_agent.agent.prefetch import _ORDER_ID
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message
    from ecommerce_callcenter_agent.agent.working import normalise
    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    text = current_customer_message(state)
    flat = normalise(text)
    reading = reading_for_turn(state) or {}
    if reading.get("asks", 0) < YES or reading.get("acts_now", 0) >= YES or text.count("?") > 1:
        return None
    today = _as_date(state.get("call_date"))
    if today is None:
        return None
    if _STANDARD_ELIGIBILITY.search(flat) and not _RETURN_EXTRAS.search(flat):
        window = return_window(state)
        if window is None:
            days = WINDOW_DAYS["2026-06" if today < CUTOVER else "2026-10"]
            return (f"Dạ theo chính sách hiện hành, hạn đổi trả thông thường là {days} ngày tính từ lúc nhận hàng. "
                    "Mình nhận hàng ngày nào để em kiểm tra trường hợp của mình ạ?")
        if window["within_window"] is None:
            return ("Dạ, hạn đổi trả thông thường là 7 ngày với đơn tạo từ 01/10/2026, "
                    "còn đơn tạo trước mốc đó áp dụng 14 ngày, đều tính từ ngày nhận. "
                    "Mình cho em xin mã đơn hoặc ngày tạo đơn để kiểm tra đúng chính sách ạ?")
        if window["within_window"] is False:
            return _statement(window)
    if _ORDER_ID.search(text) or _SPECIFIC_OR_MIXED_RETURN.search(flat) or not _GENERAL_WINDOW.search(flat):
        return None
    if today < CUTOVER:
        return f"Dạ, thời hạn đổi trả thông thường là {WINDOW_DAYS['2026-06']} ngày kể từ ngày nhận hàng ạ."
    effective = CUTOVER.strftime("%d/%m/%Y")
    return (f"Dạ, chính sách từ {effective} quy định thời hạn đổi trả thông thường là "
            f"{WINDOW_DAYS['2026-10']} ngày kể từ ngày nhận hàng. Với đơn cũ, em có thể kiểm tra "
            "theo ngày tạo đơn ạ.")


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
_VERSION_ASSERTION = re.compile(
    r"\b(?:đơn (?:này |của [^.!?,]{0,36}?)?(?:đã |được )?(?:tạo|đặt) (?:vào |ngày |trước |sau |từ )"
    r"|(?:đơn|trường hợp) [^.!?,]{0,48}?áp dụng (?:theo )?chính sách (?:cũ|mới)"
    r"|áp dụng (?:theo )?chính sách cũ)\b", re.I)
_CONDITIONAL_POLICY = re.compile(r"\b(?:nếu|trường hợp|tùy)\b", re.I)
_EXACT_WINDOW = re.compile(r"(?:hạn đổi trả|đổi trả trong|thời hạn đổi)\s+(\d+)\s*ngày", re.I)
_APPLIED_VERSION = re.compile(r"áp dụng (?:theo )?chính sách (cũ|mới)\b", re.I)
_RETURN_TOPIC = re.compile(r"\b(?:đổi|trả hàng|chính sách cũ|chính sách mới)\b", re.I)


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
    from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message, sentences

    if not text or not any(pattern.search(text) for pattern in (
            _SAYS_WITHIN, _SAYS_PAST, _DOES_EXCHANGE, _VERSION_ASSERTION, _EXACT_WINDOW)):
        return text, 0
    window = return_window(state)
    within = (window or {}).get("within_window")
    version = (window or {}).get("policy_version")
    if not version and _VERSION_ASSERTION.search(text) and (today := _as_date(state.get("call_date"))):
        _, created, _ = _order_dates(state, today)
        if created is not None:
            version = "2026-06" if created < CUTOVER else "2026-10"
    limit = WINDOW_DAYS.get(version)
    return_topic = _RETURN_TOPIC.search(text) or _RETURN_TOPIC.search(current_customer_message(state))
    agrees = _SAYS_WITHIN if within else _SAYS_PAST
    parts = sentences(text)
    # The reply already says it right: what is left is only to drop what contradicts it.
    stated = any(agrees.search(part) and not _DEFECT.search(part) for part in parts)
    out, changed = [], 0
    uncertainty_said = False
    for sentence in parts:
        assertion = _VERSION_ASSERTION.search(sentence)
        if assertion and return_topic and not version \
                and not _CONDITIONAL_POLICY.search(sentence) and "?" not in sentence:
            if not uncertainty_said:
                out.append("Dạ, em cần kiểm tra ngày tạo đơn để xác định thời hạn đổi trả áp dụng ạ.")
                uncertainty_said = True
            changed += 1
            continue
        if (limit is not None and (applied := _APPLIED_VERSION.search(sentence))
                and (applied[1].lower() == "cũ") != (version == "2026-06")
                and not _CONDITIONAL_POLICY.search(sentence) and "?" not in sentence):
            out.append(f"Dạ, theo ngày tạo đơn, thời hạn đổi trả áp dụng là {limit} ngày kể từ khi nhận hàng ạ.")
            changed += 1
            continue
        if _DEFECT.search(sentence):
            out.append(sentence)
            continue
        if limit is not None and (match := _EXACT_WINDOW.search(sentence)) and int(match[1]) != limit \
                and not _CONDITIONAL_POLICY.search(sentence):
            sentence = sentence[:match.start(1)] + str(limit) + sentence[match.end(1):]
            changed += 1
        if within is None:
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
