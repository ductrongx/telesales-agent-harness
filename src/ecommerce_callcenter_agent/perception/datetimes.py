"""The one moment a customer names for a callback, read by structure, never guessed.

A callback time is a date plus a clock time. Both are structure: "mai", "thứ Bảy",
"20/10", "10h", "3 giờ chiều" are formats, and the calendar is arithmetic. The model was
left to do that arithmetic and got it wrong ("10h mai" booked for today, a weekday a week
off), so the host reads it here and either has exactly one moment, or knows it does not.

The result is one of:

* ``Slot(at)`` -- one date and one clock time, inside callback hours;
* ``Ambiguous(candidates)`` -- the words admit more than one moment (an hour said without
  morning/evening that fits both, two different days, a weekday that is also today);
* ``None`` -- no complete moment (a time without a day such as "9h", "chiều mai", "để sau").

Hours without a period use the 24-hour clock. The patterns are the ones the hotline transcript
normaliser uses (``perception.audio_dates``), so a spoken and a typed time read alike.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from ecommerce_callcenter_agent.callback_rules import parse, within_hours
from ecommerce_callcenter_agent.perception.audio_dates import (
    _CLOCK, _NUMERIC_DATE, _SPOKEN_DATE,
)
from ecommerce_callcenter_agent.perception.numbers import parse_spoken_number

_WEEKDAYS = {"hai": 0, "ba": 1, "tư": 2, "tu": 2, "năm": 3, "nam": 3, "sáu": 4, "sau": 4,
             "bảy": 5, "bay": 5, "2": 0, "3": 1, "4": 2, "5": 3, "6": 4, "7": 5}
_WEEKDAY = re.compile(
    r"(?<!\w)(?:thứ\s*(?P<name>hai|ba|tư|năm|sáu|bảy|[2-7])|(?P<sunday>chủ\s+nhật))"
    r"(?P<next>\s+tuần\s+(?:sau|tới))?(?!\w)", re.I)
_NEXT_WEEK_FIRST = re.compile(
    r"(?<!\w)tuần\s+(?:sau|tới)\s+(?:thứ\s*(?P<name>hai|ba|tư|năm|sáu|bảy|[2-7])|(?P<sunday>chủ\s+nhật))(?!\w)",
    re.I)
_RELATIVE_DAY = re.compile(
    r"(?<!\w)(?P<phrase>ngày\s+mai|ngày\s+kia|ngày\s+mốt|hôm\s+nay|(?:sáng|trưa|chiều|tối)\s+nay|mai)(?!\w)", re.I)
_COUNT = r"(?:\d{1,2}|một|hai|ba|bốn|năm|sáu|bảy|mười)"
#: A day counted from today: "sau hai ngày", "3 hôm nữa", "một tuần nữa". A range ("1-2 ngày
#: nữa") or a span ("trong 2 ngày") names no single day.
_DAYS_FROM_NOW = re.compile(
    r"(?<!\w)(?:(?P<after>sau)\s+(?P<n1>" + _COUNT + r")\s+(?P<u1>ngày|hôm|tuần)"
    r"|(?P<n2>" + _COUNT + r")\s+(?P<u2>ngày|hôm|tuần)\s+(?:nữa|tới))(?!\w)", re.I)
_SPAN_BEFORE = re.compile(r"(?:trong|mất|chờ|tới|đến|-|–)\s*$", re.I)
_PERIOD = re.compile(r"(?<!\w)(sáng|trưa|chiều|tối)(?!\w)", re.I)
_CALLBACK_CUE = re.compile(r"\b(?:gọi|hẹn|liên hệ|nhắn)\b", re.I)
_DEFERRAL_CLAUSE = re.compile(r"\b(?:hỏi|bàn|xem|cân nhắc|trao đổi|nói chuyện)\b", re.I)
_ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_HHMM = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
_COMPACT = re.compile(r"(?<!\w)(\d{1,2})\s*[hg]\s*(\d{2})(?!\w)", re.I)
#: "tầm 10h", "khoảng 3 giờ" are approximate moments, not durations: only these mark one.
_DURATION_BEFORE = re.compile(r"(?:trong|mất|chờ)\s*$", re.I)
_DURATION_AFTER = re.compile(r"\s*(?:nữa|tiếng|làm việc|đồng hồ)\b", re.I)
_NAME_BEFORE = re.compile(r"(?:chị|anh|cô|bà|ông|tên|bạn|em)\s*$", re.I)
#: The first end of a time window: "3 tới 5 giờ", "từ 2-4h".
_RANGE_BEFORE = re.compile(
    r"(?<!\w)(?P<start>\d{1,2}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)\s*(?:giờ|h)?\s*(?:tới|đến|-|–)\s*$",
    re.I,
)


@dataclass(frozen=True)
class Slot:
    at: str  # YYYY-MM-DDTHH:MM


@dataclass(frozen=True)
class Ambiguous:
    candidates: tuple[str, ...]
    reason: str


def _chat_forms(text: str) -> str:
    """Typed shorthands as words: "t7" -> "thứ 7", "cn" -> "chủ nhật", "10g" -> "10h"."""
    text = re.sub(r"(?<!\w)t\s*([2-7])(?!\w)", r"thứ \1", text, flags=re.I)
    text = re.sub(r"(?<!\w)cn(?!\w)", "chủ nhật", text, flags=re.I)
    # Fold period words only before a clock, where they are temporal. "toi" elsewhere can mean "tôi".
    periods = {"sang": "sáng", "chieu": "chiều", "toi": "tối", "trua": "trưa"}
    text = re.sub(r"\b(sang|chieu|toi|trua)\s+(?=(?:(?:nay|tam|khoang|luc)\s+){0,3}"
                  r"\d{1,2}\s*(?:h\b|h\d{2}\b|g\b|:|gio\b))",
                  lambda m: periods[m[1].lower()] + " ", text, flags=re.I)
    # ...and right after a clock when a day word, a closing particle or the end follows:
    # "9h toi mai" is 21:00 tomorrow, while "9h toi ban" keeps "tôi" as the pronoun.
    text = re.sub(r"(\d{1,2}\s*(?:h|g|gio|giờ)(?:\s*\d{2})?\s+)(sang|chieu|toi|trua)"
                  r"(?=\s*(?:$|[,.!?;]|(?:nay|mai|kia|mot|mốt|ngay|ngày|hom|hôm|thu|thứ|"
                  r"nhe|nhé|nha|nhá|a|ạ)(?!\w)))",
                  lambda m: m[1] + periods[m[2].lower()], text, flags=re.I)
    text = re.sub(r"(\d{1,2})\s+gio\b", r"\1 giờ", text, flags=re.I)
    return re.sub(r"(?<!\w)(\d{1,2})\s*g(?!\w)", r"\1h", text, flags=re.I)


def _weekday_of(name: str | None, sunday: str | None) -> int:
    return 6 if sunday else _WEEKDAYS[name.lower()]


def _is_deferral_today(text: str, start: int, phrase: str) -> bool:
    """'tối nay' inside 'hỏi người nhà tối nay' is when the customer talks to family, not a callback."""
    if not re.match(r"^(?:sáng|trưa|chiều|tối)\s+nay$", phrase, re.I):
        return False
    clause = re.split(r"[,.;!?]", text[:start])[-1]
    return bool(_DEFERRAL_CLAUSE.search(clause) and not _CALLBACK_CUE.search(clause))


def _dates(text: str, today: date) -> tuple[set[date], str | None]:
    """The days the text names and the reason they need clarification, if any."""
    found: set[date] = set()
    calendar_days: list[tuple[int, int, date]] = []
    ambiguous = None

    def calendar(match) -> None:
        nonlocal ambiguous
        if not match[0].lower().startswith("ngày") and not match["year"] and re.match(
                r"\s*(?:ngày|tuần|tháng|năm|giờ|phút)\b", match.string[match.end():], re.I):
            return  # "1-2 ngày" is a duration, not February 1
        day = parse_spoken_number(match["day"])
        month_word = match["month"].lower()
        month = {"giêng": 1, "chạp": 12}.get(month_word) or parse_spoken_number(month_word)
        year = parse_spoken_number(match["year"]) if match["year"] else today.year
        try:
            value = date(year, month, day)
            if not match["year"] and value < today:
                value = value.replace(year=today.year + 1)
        except (TypeError, ValueError):
            ambiguous = "invalid_date"
            return
        found.add(value)
        calendar_days.append((match.start(), match.end(), value))

    for pattern in (_SPOKEN_DATE, _NUMERIC_DATE):
        for match in pattern.finditer(text):
            calendar(match)
    for match in _ISO_DATE.finditer(text):
        try:
            value = date(int(match[1]), int(match[2]), int(match[3]))
            found.add(value)
            calendar_days.append((match.start(), match.end(), value))
        except ValueError:
            ambiguous = "invalid_date"
    for match in _RELATIVE_DAY.finditer(text):
        phrase = match["phrase"].lower()
        if phrase == "mai" and _NAME_BEFORE.search(text[:match.start()]):
            continue  # "chị Mai" is a name
        if _is_deferral_today(text, match.start(), phrase):
            continue
        days = 0 if "nay" in phrase else 2 if ("kia" in phrase or "mốt" in phrase) else 1
        found.add(today + timedelta(days=days))
    for match in _DAYS_FROM_NOW.finditer(text):
        if not match["after"] and _SPAN_BEFORE.search(text[:match.start()]):
            ambiguous = ambiguous or "more_than_one_moment"
            continue
        count = parse_spoken_number(match["n1"] or match["n2"])
        if not count:
            continue
        unit = (match["u1"] or match["u2"]).lower()
        found.add(today + timedelta(days=count * (7 if unit == "tuần" else 1)))
    for match in _NEXT_WEEK_FIRST.finditer(text):
        weekday = _weekday_of(match["name"], match["sunday"])
        found.add(today + timedelta(days=7 - today.weekday() + weekday))
    for match in _WEEKDAY.finditer(text):
        weekday = _weekday_of(match["name"], match["sunday"])
        paired = next((day for start, end, day in calendar_days
                       if (match.end() <= start and not text[match.end():start].strip(" ,"))
                       or (end <= match.start() and not text[end:match.start()].strip(" ,"))), None)
        if paired is not None and not match["next"]:
            if paired.weekday() != weekday:
                ambiguous = ambiguous or "weekday_date_mismatch"
            continue
        preceded = text[max(0, match.start() - 12):match.start()].lower()
        if match["next"] or re.search(r"tuần\s+(?:sau|tới)\s*$", preceded):
            found.add(today + timedelta(days=7 - today.weekday() + weekday))
            continue
        ahead = (weekday - today.weekday()) % 7
        if ahead == 0:
            ambiguous = ambiguous or "more_than_one_moment"  # today, or the same day next week
            found.add(today)
            found.add(today + timedelta(days=7))
        else:
            found.add(today + timedelta(days=ahead))
    return found, ambiguous


def _resolve_hour(hour: int, period: str) -> tuple[int, ...]:
    """The 24-hour readings of ``hour`` given a period word (or none)."""
    if period in {"chiều", "tối"}:
        return (hour + 12,) if hour < 12 else (hour,)
    if period == "sáng":
        return (hour,) if hour < 12 else ()
    if period == "trưa":
        return (hour,) if hour in (11, 12) else (hour + 12,) if hour in (1, 2) else ()
    return (hour,)


def _times(text: str) -> tuple[set[tuple[int, int]] | None, tuple[tuple[int, int], tuple[int, int]] | None]:
    """The clock times the text names (24 h), plus an optional unambiguous ``(start, end)`` window."""
    # Ignore period words inside deferral-only phrases ("hỏi người nhà tối nay") or
    # clockless non-callback sentences when another sentence names a clock time.
    parts = [p.strip() for p in re.split(r"[.!?;]+", text) if p.strip()]
    has_clock = any(_CLOCK.search(p) or _COMPACT.search(p) or _HHMM.search(p) for p in parts)
    period_source = (
        " ".join(p for p in parts if _CLOCK.search(p) or _COMPACT.search(p)
                 or _HHMM.search(p) or _CALLBACK_CUE.search(p))
        if len(parts) > 1 and has_clock else text
    )
    periods = []
    for m in _PERIOD.finditer(period_source):
        after_p = period_source[m.end():m.end() + 8]
        if re.match(r"\s+nay\b", after_p, re.I) and _is_deferral_today(period_source, m.start(), m[0] + " nay"):
            continue
        periods.append(m[1].lower())
    sole_period = periods[0] if len(set(periods)) == 1 else ""
    found: set[tuple[int, int]] = set()
    windows: list[tuple[tuple[int, int], tuple[int, int]]] = []
    unplaced = False
    spans = []
    for match in _CLOCK.finditer(text):
        before = re.split(r"[.!?;]", text[:match.start()])[-1][-30:]
        after = text[match.end():match.end() + 20]
        if not match["period"] and (_DURATION_BEFORE.search(before) or _DURATION_AFTER.match(after)):
            continue  # "chờ 2 tiếng", "3 giờ nữa"
        range_match = _RANGE_BEFORE.search(before)
        if range_match:
            # "3 tới 5 giờ", "9-11h sáng": extract both bounds of the available time window.
            unplaced = True
            start_h = parse_spoken_number(range_match.group("start"))
            end_h = parse_spoken_number(match["hour"])
            end_m = 30 if re.match(r"\s*rưỡi", after, re.I) else (
                parse_spoken_number(match["minute"]) if match["minute"] else 0)
            period = (match["period"] or "").lower() or sole_period
            if (start_h is not None and end_h is not None and end_m is not None
                    and 0 <= start_h <= 23 and 0 <= end_h <= 23 and 0 <= end_m <= 59):
                spans.append((match.start(), match.end()))
                end_opts = _resolve_hour(end_h, period)
                start_opts = _resolve_hour(start_h, period)
                valid_pairs = [
                    ((sh, 0), (eh, end_m))
                    for sh in start_opts for eh in end_opts
                    if (sh, 0) < (eh, end_m) and (eh - sh) <= 6
                ]
                if len(valid_pairs) == 1:
                    windows.append(valid_pairs[0])
                    found.update(valid_pairs[0])
            continue
        hour = parse_spoken_number(match["hour"])
        minute = 30 if re.match(r"\s*rưỡi", after, re.I) else (
            parse_spoken_number(match["minute"]) if match["minute"] else 0)
        if hour is None or minute is None or not 0 <= hour <= 23 or not 0 <= minute <= 59:
            found.add((-1, -1))
            continue
        spans.append((match.start(), match.end()))
        period = (match["period"] or "").lower() or sole_period
        readings = _resolve_hour(hour, period)
        if len(readings) != 1:
            unplaced = True
        for reading in readings:
            found.add((reading, minute))
    for pattern in (_COMPACT, _HHMM):
        for match in pattern.finditer(text):
            if any(start <= match.start() < end for start, end in spans):
                continue
            hour, minute = int(match[1]), int(match[2])
            if not 0 <= hour <= 23:
                continue
            period = sole_period
            # HH:MM is an explicit 24-hour clock; "08:00" is not "20:00".
            readings = (hour,) if pattern is _HHMM and not period else _resolve_hour(hour, period)
            if len(readings) != 1:
                unplaced = True
            for reading in readings:
                found.add((reading, minute))
    window = windows[0] if len(windows) == 1 and found == set(windows[0]) else None
    return (found if not unplaced else found | {(-1, -1)}), window


def callback_slot(text: str, call_date: str) -> Slot | Ambiguous | None:
    """The single callback moment ``text`` names, if it names exactly one."""
    if not text or not call_date:
        return None
    today = date.fromisoformat(call_date)
    words = _chat_forms(text)
    parts = [p.strip() for p in re.split(r"[.!?;]+", words) if p.strip()]
    callback_parts = [p for p in parts if _CLOCK.search(p) or _COMPACT.search(p)
                      or _HHMM.search(p) or _CALLBACK_CUE.search(p)]
    day_source = " ".join(callback_parts) if len(parts) > 1 and callback_parts else words
    days, day_ambiguous = _dates(day_source, today)
    if not days and not day_ambiguous and day_source != words:
        days, day_ambiguous = _dates(words, today)
    if day_ambiguous in ("invalid_date", "weekday_date_mismatch") or day_ambiguous and not days:
        return Ambiguous((), day_ambiguous)
    times, window = _times(words)
    if times is None or not times:
        return None
    if not days:
        # A clock time with no day ("9h", "7 giờ tối em gọi lại") is not a moment yet: the
        # callback workflow keeps the time (callback_clock_hint) and asks for the day.
        # "tối nay"/"hôm nay" name today and are days, so they never reach this branch.
        return None
    if window is not None and not day_ambiguous and len(days) == 1:
        day = next(iter(days))
        (sh, sm), (eh, em) = window
        return Ambiguous(
            (f"{day.isoformat()}T{sh:02d}:{sm:02d}", f"{day.isoformat()}T{eh:02d}:{em:02d}"),
            "time_window",
        )
    unplaced = (-1, -1) in times
    clocks = sorted(t for t in times if t != (-1, -1))
    candidates = tuple(f"{day.isoformat()}T{hour:02d}:{minute:02d}"
                       for day in sorted(days) for hour, minute in clocks)
    if not candidates:
        return Ambiguous((), "invalid_or_ambiguous_time")
    if day_ambiguous or unplaced or len(days) > 1 or len(clocks) > 1:
        return Ambiguous(candidates, "more_than_one_moment")
    if not within_hours(parse(candidates[0])):
        return Ambiguous(candidates, "outside_callback_hours")
    return Slot(candidates[0])


def names_a_moment(text: str) -> bool:
    """Does the text name a day or a time of day ("chiều mai", "sau hai ngày", "lúc 3 giờ")?"""
    words = _chat_forms(text or "")
    days, day_ambiguous = _dates(words, date(2026, 1, 1))
    times, _ = _times(words)
    return bool(days or day_ambiguous or times or _PERIOD.search(words))


def callback_date_hint(text: str, call_date: str) -> str | None:
    """The single day stated independently of a clock time."""
    days, ambiguous = _dates(_chat_forms(text), date.fromisoformat(call_date))
    return next(iter(days)).isoformat() if len(days) == 1 and not ambiguous else None


def callback_window_hint(text: str) -> tuple[str, str] | None:
    """Both ends of a time window stated without a day ("3 tới 5 giờ chiều"), as HH:MM."""
    _, window = _times(_chat_forms(text or ""))
    if window is None:
        return None
    (sh, sm), (eh, em) = window
    return f"{sh:02d}:{sm:02d}", f"{eh:02d}:{em:02d}"


def callback_clock_hint(text: str) -> str | None:
    """The single clock time stated independently of a date."""
    times, _ = _times(_chat_forms(text))
    if not times or len(times) != 1:
        return None
    hour, minute = next(iter(times))
    return f"{hour:02d}:{minute:02d}" if hour >= 0 else None
