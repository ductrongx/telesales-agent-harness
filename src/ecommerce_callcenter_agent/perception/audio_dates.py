"""Calendar and clock ITN; incomplete/invalid or duration-like spans remain literal."""
from datetime import date, timedelta
import re

from ecommerce_callcenter_agent.perception.numbers import parse_spoken_number

_WORD = r"(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|linh|lẻ)"
_CARDINAL = r"(?:[0-9]{1,4}|" + _WORD + r"(?:\s+" + _WORD + r")*)"
_YEAR_WORD = r"(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|nghìn|ngàn|linh|lẻ)"
_YEAR = r"(?:[0-9]{4}|" + _YEAR_WORD + r"(?:\s+" + _YEAR_WORD + r")*)"
_MONTH = r"(?:mười\s+hai|mười\s+một|giêng|chạp|một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín|mười|[0-9]{1,2})"
_SPOKEN_DATE = re.compile(
    r"(?<!\w)ngày\s+(?P<day>" + _CARDINAL + r")\s+tháng\s+(?P<month>" + _MONTH
    + r")(?:\s+năm\s+(?P<year>" + _YEAR + r"))?(?!\w)", re.I)
_NUMERIC_DATE = re.compile(
    r"(?<![\w/-])(?:ngày\s+)?(?P<day>[0-9]{1,2})[/-](?P<month>[0-9]{1,2})"
    r"(?:[/-](?P<year>[0-9]{4}))?(?![\w/-])", re.I)
_RELATIVE = re.compile(r"(?<!\w)(ngày\s+mai|ngày\s+kia|ngày\s+mốt|hôm\s+nay|mai)(?!\w)", re.I)
_RELATIVE_DAY = re.compile(r"(?<!\w)hôm\s+nay\s+(?:ngày\s+)?(?P<day>\d{1,2})(?!\w)", re.I)
_WEEKDAY = r"(?:thứ\s+(?:hai|ba|tư|năm|sáu|bảy|[2-7])|chủ\s+nhật)"
_NEXT_WEEK = re.compile(r"(?<!\w)(?:" + _WEEKDAY + r"\s+tuần\s+sau|tuần\s+sau\s+" + _WEEKDAY + r")(?!\w)", re.I)
_CLOCK = re.compile(
    r"(?<!\w)(?P<hour>" + _CARDINAL + r")\s*(?:giờ|h)(?!\w)"
    r"(?:\s*(?P<minute>" + _CARDINAL + r")(?:\s*phút)?)?"
    r"(?:\s*(?P<period>sáng|chiều|tối|trưa))?(?!\w)", re.I)
_COMPACT_CLOCK = re.compile(r"(?<!\w)([0-9]{1,2})h([0-9]{2})(?!\w)", re.I)


def normalize_audio_dates(text: str, call_date: str | None) -> str:
    business_date = date.fromisoformat(call_date) if call_date else None

    def calendar(match):
        if (not match[0].lower().startswith("ngày") and not match["year"]
                and re.match(r"\s*(?:ngày|tuần|tháng|năm|giờ|phút)\b",
                             match.string[match.end():], re.I)):
            # “1-2 ngày” is a duration range, not February 1.
            return match[0]
        day = parse_spoken_number(match['day'])
        month_word = match['month'].lower()
        month = {'giêng': 1, 'chạp': 12}.get(month_word)
        if month is None:
            month = parse_spoken_number(month_word)
        year = (parse_spoken_number(match['year']) if match['year']
                else business_date.year if business_date else None)
        if day is None or month is None or year is None:
            return match[0]
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return match[0]

    text = _SPOKEN_DATE.sub(calendar, text)
    text = _NUMERIC_DATE.sub(calendar, text)
    if business_date:
        def relative_day(match):
            # Consume the repeated day only when it agrees with dialogue metadata.
            # On disagreement preserve the speaker's exact words rather than forcing
            # the global/default call date into the transcript.
            return business_date.isoformat() if int(match["day"]) == business_date.day else match[0]

        text = _RELATIVE_DAY.sub(relative_day, text)

        def relative(match):
            phrase = match[0].lower()
            before = match.string[max(0, match.start() - 60):match.start()]
            after = match.string[match.end():match.end() + 30]
            if phrase == "hôm nay" and re.match(r"\s+(?:ngày\s+)?\d{1,2}(?!\w)", after, re.I):
                return match[0]
            if phrase == 'mai':
                # Mai is also a personal name. Bare forms require temporal/callback evidence.
                if re.search(r"(?:chị|anh|cô|bà|ông|tên|bạn)\s*$", before, re.I):
                    return match[0]
                if not (re.search(r"(?:gọi|hẹn|liên hệ|sáng|chiều|trưa|tối)[^.!?;]{0,35}$", before, re.I)
                        or re.match(r"\s+(?:(?:chị|anh|em|tôi)\s+)?(?:gọi|liên hệ)\b", after, re.I)):
                    return match[0]
            days = 0 if 'nay' in phrase else 2 if ('kia' in phrase or 'mốt' in phrase) else 1
            return (business_date + timedelta(days=days)).isoformat()

        text = _RELATIVE.sub(relative, text)

        def next_week(match):
            phrase = match[0].lower()
            if re.search(r"chủ\s+nhật", phrase):
                weekday = 6
            else:
                name = re.search(r"thứ\s+(hai|ba|tư|năm|sáu|bảy|[2-7])", phrase)[1]
                weekday = int(name) - 2 if name.isdigit() else {
                    'hai': 0, 'ba': 1, 'tư': 2, 'năm': 3, 'sáu': 4, 'bảy': 5}[name]
            return (business_date + timedelta(days=7 - business_date.weekday() + weekday)).isoformat()

        text = _NEXT_WEEK.sub(next_week, text)

    def clock(match):
        hour = parse_spoken_number(match['hour'])
        minute = parse_spoken_number(match['minute']) if match['minute'] else 0
        period = (match['period'] or '').lower()
        before = re.split(r"[.!?;]", match.string[:match.start()])[-1][-60:]
        after = match.string[match.end():match.end() + 20]
        if not period and (re.match(r"\s*(?:nữa|làm việc|đồng hồ)\b", after, re.I)
                           or re.search(r"(?:trong|mất|chờ|khoảng)\s*$", before, re.I)):
            return match[0]
        if hour is None or minute is None or not 0 <= hour <= 23 or not 0 <= minute <= 59:
            return match[0]
        if not period:
            periods = re.findall(r"(?<!\w)(sáng|chiều|tối|trưa)(?!\w)", before, re.I)
            period = periods[-1].lower() if periods else ""
        if (not period and 0 < hour <= 12) or (period == 'tối' and hour == 12):
            # Do not choose AM/PM, or silently roll a midnight appointment's date.
            return match[0]
        if period:
            if hour == 0 or (hour > 12 and period == 'sáng'):
                return match[0]
            if period in {'chiều', 'tối'} and hour < 12:
                hour += 12
            elif period == 'sáng' and hour == 12:
                hour = 0
        return f'{hour:02d}:{minute:02d}'

    text = _CLOCK.sub(clock, text)
    return _COMPACT_CLOCK.sub(
        lambda m: f'{int(m[1]):02d}:{int(m[2]):02d}'
        if (int(m[1]) == 0 or 13 <= int(m[1]) <= 23) and int(m[2]) <= 59 else m[0], text)
