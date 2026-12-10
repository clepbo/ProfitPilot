"""Reporting periods and comparisons (issue #43).

A period is a day, week, month, quarter, year, a custom range or all the
data. Each has a previous period of the same kind to compare with, but only
when the data reaches back far enough to cover it whole: comparing a full
month with a half-covered one would invent a drop.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from modules.processing import Period

KINDS = ("day", "week", "month", "quarter", "year", "custom", "all")
MAX_CUSTOM_DAYS = 3 * 366


class PeriodError(ValueError):
    """The requested period can't be used; the message is for the user."""


def _month_start(day: dt.date) -> dt.date:
    return day.replace(day=1)


def _add_months(day: dt.date, months: int) -> dt.date:
    index = day.year * 12 + day.month - 1 + months
    return dt.date(index // 12, index % 12 + 1, 1)


def _fmt(day: dt.date) -> str:
    return f"{day.day} {day:%b %Y}"


def span(kind: str, anchor: dt.date, week_start: int = 0) -> Period:
    """The period of `kind` that contains `anchor`."""
    if kind == "day":
        return Period(anchor, anchor, kind, _fmt(anchor))
    if kind == "week":
        start = anchor - dt.timedelta(days=(anchor.weekday() - week_start) % 7)
        return Period(start, start + dt.timedelta(days=6), kind, f"the week of {_fmt(start)}")
    if kind == "month":
        start = _month_start(anchor)
        end = _add_months(start, 1) - dt.timedelta(days=1)
        return Period(start, end, kind, f"{start:%B %Y}")
    if kind == "quarter":
        first = (anchor.month - 1) // 3 * 3 + 1
        start = dt.date(anchor.year, first, 1)
        end = _add_months(start, 3) - dt.timedelta(days=1)
        return Period(start, end, kind, f"Q{(first - 1) // 3 + 1} {anchor.year}")
    if kind == "year":
        return Period(
            dt.date(anchor.year, 1, 1), dt.date(anchor.year, 12, 31), kind, str(anchor.year)
        )
    raise PeriodError("Choose a day, week, month, quarter, year or your own dates.")


def previous_of(period: Period, week_start: int = 0) -> Period | None:
    if period.kind == "all":
        return None
    if period.kind == "custom":
        end = period.start - dt.timedelta(days=1)
        start = end - dt.timedelta(days=period.days - 1)
        return Period(start, end, "custom", f"{_fmt(start)} to {_fmt(end)}")
    return span(period.kind, period.start - dt.timedelta(days=1), week_start)


@dataclass(frozen=True)
class Resolved:
    period: Period
    previous: Period | None


def resolve(
    kind: str | None,
    *,
    anchor: dt.date | None = None,
    start: dt.date | None = None,
    end: dt.date | None = None,
    data_start: dt.date | None,
    data_end: dt.date | None,
    week_start: int = 0,
    compare: bool = True,
) -> Resolved:
    """The period asked for, and the one to compare it with when the data
    covers it. With nothing asked: the latest month that has data."""
    kind = kind or "month"
    if kind not in KINDS:
        raise PeriodError("Choose a day, week, month, quarter, year or your own dates.")
    if data_start is None or data_end is None:
        raise PeriodError("There's no dated data in this report yet.")
    if kind == "all":
        period = Period(data_start, data_end, "all", f"{_fmt(data_start)} to {_fmt(data_end)}")
    elif kind == "custom":
        if start is None or end is None:
            raise PeriodError("Choose a start and an end date.")
        if end < start:
            raise PeriodError("The end date is before the start date.")
        if (end - start).days + 1 > MAX_CUSTOM_DAYS:
            raise PeriodError("Choose a range of three years or less.")
        period = Period(start, end, "custom", f"{_fmt(start)} to {_fmt(end)}")
    else:
        period = span(kind, anchor or data_end, week_start)
    previous = previous_of(period, week_start) if compare else None
    if previous is not None and previous.start < data_start:
        previous = None
    return Resolved(period, previous)
