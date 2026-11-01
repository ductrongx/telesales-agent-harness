"""The business clock, kept injectable so time is an input rather than an ambient fact.

Two clocks exist and must not be confused. ``call_date`` is the business day the conversation
belongs to, supplied by the host from the request; every validity question is asked against
it. Wall-clock time answers only "when did this row get written", for audit.

Keeping them apart is what makes a TTL answer reproducible: replaying a 2026-10-15 scenario
must decide that an eight-month-old address is stale whatever today's date happens to be. A
``datetime.now()`` buried in a policy function would quietly make the same scenario answer
differently next month, and the failure would look like a flaky test rather than a bug.
"""
from __future__ import annotations


from datetime import date, datetime, timedelta, timezone

#: The BTC dataset's conventional "today". Scenarios without an explicit date start here.
REFERENCE_DATE = date(2026, 10, 15)

#: Business timezone for the project, per ``architecture.md`` §2.4.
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
        """Expiry is inclusive of the boundary day: a fact valid *until* D is stale on D.

        The alternative reading would keep a fact alive for one extra day, and §6.2's groups
        are stated in whole months, so the off-by-one would show up as an address being reused
        on exactly the day it should have been re-confirmed.
        """
        return valid_until is not None and valid_until <= self._call_date


class FixedClock(BusinessClock):
    """A clock whose audit timestamp is also fixed, for reproducible tests.

    Tests that assert on ``recorded_at`` need it stable; tests that assert on validity only
    need ``call_date``, and should use :class:`BusinessClock`.
    """

    def __init__(self, call_date: date, now: datetime | None = None) -> None:
        super().__init__(call_date)
        self._now = now or datetime(
            call_date.year, call_date.month, call_date.day, 9, 0, tzinfo=BUSINESS_TZ)

    def recorded_at(self) -> datetime:
        return self._now
