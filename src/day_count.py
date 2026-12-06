"""Year fractions on calendar dates, with no business-day adjustment."""

from calendar import isleap, monthrange
from datetime import date
from decimal import Decimal

from .models import DayCount, ZERO, calculation


def is_month_end(day: date) -> bool:
    return day.day == monthrange(day.year, day.month)[1]


def year_fraction(start: date, end: date, convention: DayCount) -> Decimal:
    """Use an inclusive start, exclusive end. Reverse dates change the sign."""
    with calculation():
        if end < start:
            return -_year_fraction(end, start, convention)
        return _year_fraction(start, end, convention)


def _year_fraction(start: date, end: date, convention: DayCount) -> Decimal:
    """Internal implementation for ordered dates in the engine context."""
    if start == end:
        return ZERO
    if convention == DayCount.ACT_360:
        return Decimal((end - start).days) / 360
    if convention == DayCount.ACT_365F:
        return Decimal((end - start).days) / 365
    if convention == DayCount.ACT_ACT:
        start_basis = 365 + isleap(start.year)
        end_basis = 365 + isleap(end.year)
        if start.year == end.year:
            return Decimal((end - start).days) / start_basis
        start_days = (date(start.year + 1, 1, 1) - start).days
        end_days = (end - date(end.year, 1, 1)).days
        return Decimal(end.year - start.year - 1) + (
            Decimal(start_days) / start_basis + Decimal(end_days) / end_basis
        )

    first, last = start.day, end.day
    if convention == DayCount.US_30_360:
        # US convention with the end-of-February adjustment enabled.
        feb_start = start.month == 2 and is_month_end(start)
        feb_end = end.month == 2 and is_month_end(end)
        if feb_start and feb_end:
            last = 30
        if feb_start or first == 31:
            first = 30
        if first == 30 and last == 31:
            last = 30
    elif convention == DayCount.EU_30_360:
        first, last = min(first, 30), min(last, 30)
    else:
        raise ValueError(f"unsupported day count {convention!r}")
    days = 360 * (end.year - start.year) + 30 * (end.month - start.month) + last - first
    return Decimal(days) / 360
