"""Khi nào một cuộc gọi lại được phép diễn ra, và một giờ hẹn bị dời đi đâu.

Luật là của tổng đài, không của một lớp code nào: LN-01 (Thứ Hai–Thứ Bảy 08:00–21:00,
Chủ nhật 09:00–18:00) và LN-02 (ngày nghỉ nội bộ). Trước đây mỗi lớp giữ một bản sao —
lớp đọc câu khách, tool mock của BTC, và giao diện — nên ba nơi trả ba giờ khác nhau cho
cùng một câu. Bản này là nguồn duy nhất cho đường chạy thật; module tham chiếu của BTC
giữ nguyên hành vi riêng của nó vì đó là thước đo, không phải nghiệp vụ.

Giờ ở đây là giờ địa phương của tổng đài, dạng ``YYYY-MM-DDTHH:MM`` không hậu tố múi giờ:
cùng một quy ước với ``call_date`` mà host truyền vào và với cột ``callback_at`` trong
SQLite, nên không có chỗ nào phải quy đổi.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from ecommerce_callcenter_agent.memory.clock import BUSINESS_TZ

#: LN-01: khung giờ gọi theo ngày trong tuần, [giờ mở, giờ đóng).
WEEK_HOURS = (8, 21)
SUNDAY_HOURS = (9, 18)
SPECIAL_HOURS = {"2026-11-11": (7, 23)}
#: LN-02: ngày nghỉ nội bộ Q4/2026 — không gọi khách.
HOLIDAYS = frozenset({"2026-10-26", "2027-01-01"})
# LN-02 explicitly moves bookings from this closure to the named working day.
MANDATORY_CALLBACK_MOVES = {"2026-10-26": "2026-10-27"}
#: Số ngày tối đa được phép dời tới trước khi bỏ cuộc (một chuỗi nghỉ dài bất thường).
_MAX_SHIFT_DAYS = 14

OPEN_HOUR, CLOSE_HOUR = WEEK_HOURS


def window_for(day: date) -> tuple[int, int]:
    """Khung giờ gọi của một ngày cụ thể."""
    return SPECIAL_HOURS.get(day.isoformat(), SUNDAY_HOURS if day.weekday() == 6 else WEEK_HOURS)


def is_holiday(day: date) -> bool:
    return day.isoformat() in HOLIDAYS


def within_hours(moment: datetime) -> bool:
    """Thời điểm này có nằm trong giờ gọi hợp lệ hay không."""
    if is_holiday(moment.date()):
        return False
    open_hour, close_hour = window_for(moment.date())
    return open_hour <= moment.hour + moment.minute / 60 < close_hour


def parse(moment: str) -> datetime:
    """Đọc ``YYYY-MM-DDTHH:MM``; sai dạng thì ``ValueError``, không đoán."""
    parsed = datetime.fromisoformat(str(moment))
    if parsed.tzinfo is not None or stamp(parsed) != moment:
        raise ValueError("callback_at must be a local YYYY-MM-DDTHH:MM moment")
    return parsed


def stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="minutes")


def business_now() -> datetime:
    return datetime.now(BUSINESS_TZ).replace(tzinfo=None)


@dataclass(frozen=True)
class CallbackTime:
    callback_at: str
    reason_code: str | None = None
    reason: str | None = None


def check_callback_time(moment: str, *, now: datetime | None = None) -> CallbackTime:
    """Return the eligible moment and the reason a requested time must change."""
    original = parse(moment)
    if now is not None and original < now.replace(second=0, microsecond=0):
        at, _, _ = shift_into_hours(stamp(now))
        return CallbackTime(at, "callback_in_past", "giờ chị chọn đã qua")
    at, _, reasons = shift_into_hours(moment)
    if not reasons:
        return CallbackTime(at)
    day = original.date()
    code = ("callback_holiday" if is_holiday(day) else
            "callback_special_hours" if day.isoformat() in SPECIAL_HOURS else "callback_outside_hours")
    return CallbackTime(at, code, reasons[0])


def mandatory_callback_move(requested: str, decision: CallbackTime) -> bool:
    """Whether office policy already authorizes the proposed move at the same local time."""
    target = MANDATORY_CALLBACK_MOVES.get(requested[:10])
    return (target is not None and decision.reason_code == "callback_holiday"
            and decision.callback_at == target + requested[10:])


def shift_into_hours(moment: str) -> tuple[str, str | None, list[str]]:
    """``(giờ hẹn hợp lệ, giờ khách đã hẹn nếu bị dời, lý do dời)``.

    Ngày nghỉ chuyển sang ngày làm việc kế tiếp và giữ giờ khách chọn nếu khung giờ cho phép.
    Trước giờ mở thì lên giờ mở cùng ngày. Từ giờ đóng thì sang giờ mở ngày làm việc kế tiếp.
    """
    original = parse(moment)
    current, reasons = original, []
    next_opening = False
    for _ in range(_MAX_SHIFT_DAYS):
        if is_holiday(current.date()):
            reasons.append(f"ngày nghỉ {current.strftime('%d/%m/%Y')}")
            current += timedelta(days=1)
            continue
        open_hour, close_hour = window_for(current.date())
        clock = current.hour + current.minute / 60
        if next_opening or (is_holiday(original.date()) and not open_hour <= clock < close_hour):
            current = current.replace(hour=open_hour, minute=0)
            break
        why = f"ngoài giờ làm việc ({open_hour:02d}:00–{close_hour:02d}:00)"
        if current.date().isoformat() in SPECIAL_HOURS:
            why = f"ngoài giờ làm việc đặc biệt ({open_hour:02d}:00–{close_hour:02d}:00)"
        elif current.date().weekday() == 6:
            why = (f"Chủ nhật tổng đài mở cửa lúc {open_hour:02d}:00" if clock < open_hour
                   else f"Chủ nhật tổng đài đóng cửa lúc {close_hour:02d}:00")
        if clock < open_hour:
            reasons.append(why)
            current = current.replace(hour=open_hour, minute=0)
            break
        if clock >= close_hour:
            reasons.append(why)
            current += timedelta(days=1)
            next_opening = True
            continue
        break
    else:
        raise ValueError("no callable moment within two weeks of the requested time")
    moved_from = None if current == original else stamp(original)
    # Cùng một lý do có thể gặp hai lần (nghỉ rồi lại ngoài giờ); khách chỉ cần nghe một lần.
    return stamp(current), moved_from, list(dict.fromkeys(reasons))


def rules_summary() -> dict:
    """Luật như giao diện cần hiển thị, để không nơi nào phải chép lại con số."""
    return {
        "week": {"open": f"{WEEK_HOURS[0]:02d}:00", "close": f"{WEEK_HOURS[1]:02d}:00"},
        "sunday": {"open": f"{SUNDAY_HOURS[0]:02d}:00", "close": f"{SUNDAY_HOURS[1]:02d}:00"},
        "holidays": sorted(HOLIDAYS),
        "special_hours": [{"date": day, "open": f"{hours[0]:02d}:00", "close": f"{hours[1]:02d}:00"}
                          for day, hours in sorted(SPECIAL_HOURS.items())],
        "source": "LN-01, LN-02 · thong-bao-lich-nghi.md",
    }
