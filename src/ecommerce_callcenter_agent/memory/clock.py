"""The business clock, kept injectable so time is an input rather than an ambient fact."""
from __future__ import annotations


from datetime import date, datetime, timedelta, timezone

REFERENCE_DATE = date(2026, 10, 15)
BUSINESS_TZ = timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh")


class BusinessClock:
    """Answers questions about the business day of the turn being processed."""

    def __init__(self, call_date: date) -> None:
        if not isinstance(call_date, date) or isinstance(call_date, datetime):
            raise TypeError("call_date is a calendar date, not a timestamp")
        self._call_date = call_date

    @classmethod
    def from_iso(cls, call_date: str) -> BusinessClock:
        parsed = date.fromisoformat(call_date)
        if parsed.isoformat() != call_date:
            raise ValueError(f"expected YYYY-MM-DD, got {call_date!r}")
        return cls(parsed)

    @property
    def call_date(self) -> date:
        return self._call_date

    def recorded_at(self) -> datetime:
        """Audit timestamp. Never compared against ``valid_until``."""
        return datetime.now(tz=BUSINESS_TZ)

    def plus_days(self, days: int) -> date:
        return self._call_date + timedelta(days=days)

    def days_since(self, moment: date) -> int:
        return (self._call_date - moment).days

    def is_expired(self, valid_until: date | None) -> bool:
        """Expiry is inclusive of the boundary day: a fact valid *until* D is stale on D."""
        return valid_until is not None and valid_until <= self._call_date


class FixedClock(BusinessClock):
    """A clock whose audit timestamp is also fixed, for reproducible tests."""

    def __init__(self, call_date: date, now: datetime | None = None) -> None:
        super().__init__(call_date)
        self._now = now or datetime(
            call_date.year, call_date.month, call_date.day, 9, 0, tzinfo=BUSINESS_TZ)

    def recorded_at(self) -> datetime:
        return self._now
