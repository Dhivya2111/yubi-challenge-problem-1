"""Generate contractual periods, payable cash flows and settlement inputs."""

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from .day_count import _year_fraction, is_month_end
from .models import Bond, BondType, BusinessDay, CashFlow, InputError, PreparedBond, ZERO, calculation

DAY = timedelta(days=1)


def adjust(day: date, rule: BusinessDay, holidays: frozenset[date]) -> date:
    if rule == BusinessDay.UNADJUSTED:
        return day

    def walk(start: date, step: timedelta) -> date:
        while start.weekday() >= 5 or start in holidays:
            try:
                start += step
            except OverflowError as exc:
                raise InputError("payment adjustment is outside the supported calendar") from exc
        return start

    if rule == BusinessDay.MODIFIED_FOLLOWING:
        following = day
        while following.weekday() >= 5 or following in holidays:
            if is_month_end(following):
                return walk(day, -DAY)
            following += DAY
        return following
    return walk(day, DAY)


def _roll(anchor: date, months: int, end_of_month: bool) -> date:
    # The year index is zero-based. Calendar year 9999 has index 9998.
    year, month_index = divmod((anchor.year - 1) * 12 + anchor.month - 1 + months, 12)
    if year < 0:
        return date.min
    if year >= 9999:
        return date.max
    year, month = year + 1, month_index + 1
    last = monthrange(year, month)[1]
    return date(year, month, last if end_of_month else min(last, anchor.day))


def contractual_dates(bond: Bond) -> tuple[date, ...]:
    start, maturity = bond.issue_date, bond.maturity_date
    first, penultimate = bond.first_coupon_date, bond.penultimate_coupon_date
    if bond.bond_type == BondType.ZERO:
        return (start, maturity)
    step = 12 // bond.frequency
    anchor = first or penultimate or maturity
    if bond.end_of_month and not is_month_end(anchor):
        raise InputError("end_of_month requires a month-end schedule anchor")

    if first is not None:
        limit = penultimate or maturity
        dates = [start, first]
        index = 1
        while dates[-1] < limit:
            rolled = _roll(first, index * step, bond.end_of_month)
            if rolled >= limit:
                if penultimate is not None and rolled != limit:
                    raise InputError("first and penultimate coupon dates must share a regular grid")
                break
            dates.append(rolled)
            index += 1
        if penultimate is not None and dates[-1] != penultimate:
            dates.append(penultimate)
        dates.append(maturity)
        return tuple(dates)

    dates = [anchor]
    index = 1
    while (rolled := _roll(anchor, -index * step, bond.end_of_month)) > start:
        dates.append(rolled)
        index += 1
    dates.append(start)
    dates.reverse()
    if penultimate is not None:
        dates.append(maturity)
    return tuple(dates)


def cash_flow_schedule(bond: Bond) -> tuple[CashFlow, ...]:
    with calculation():
        return _cash_flow_schedule(bond)


def _cash_flow_schedule(bond: Bond) -> tuple[CashFlow, ...]:
    boundaries = contractual_dates(bond)
    repayments = dict(bond.amortization)
    if repayments.keys() - set(boundaries[1:]):
        raise InputError("amortization dates must match contractual coupon dates")

    outstanding = bond.face_value
    flows = []
    for start, end in zip(boundaries, boundaries[1:]):
        principal = repayments.get(end, outstanding if end == bond.maturity_date else ZERO)
        if end == bond.maturity_date and principal != outstanding:
            raise InputError("maturity principal must equal the outstanding balance")
        if end != bond.maturity_date and principal >= outstanding:
            raise InputError("principal repayments must leave a positive balance until maturity")

        factor = _year_fraction(start, end, bond.day_count)
        coupon = outstanding * bond.coupon_rate * factor
        payment_date = adjust(end, bond.business_day, bond.holidays)
        if payment_date < start:
            raise InputError(f"adjusted payment {payment_date} precedes accrual start {start}")
        flows.append(CashFlow(start, end, payment_date, outstanding, factor, coupon, principal))
        outstanding -= principal
    return tuple(flows)


def prepare(bond: Bond, settlement: date) -> PreparedBond:
    """Freeze future entitlement and accrued interest for repeated valuations."""
    if settlement < bond.issue_date:
        raise InputError("settlement_date must be on or after issue_date")
    with calculation():
        accrued = ZERO
        cash_flows = []
        amounts = []
        periods = []
        for flow in _cash_flow_schedule(bond):
            if flow.payment_date <= settlement:
                continue
            if flow.accrual_start <= settlement < flow.accrual_end:
                elapsed = _year_fraction(flow.accrual_start, settlement, bond.day_count)
                accrued = flow.opening_principal * bond.coupon_rate * min(
                    elapsed, flow.accrual_factor
                )
            amount = flow.coupon + flow.principal
            if amount > ZERO:
                cash_flows.append(flow)
                amounts.append(amount)
                periods.append(_year_fraction(settlement, flow.payment_date, bond.day_count)
                               * bond.frequency)

        if not amounts:
            raise InputError("no positive cash flows payable after settlement_date")
        return PreparedBond(bond.id, settlement, bond.frequency, accrued, tuple(cash_flows),
                            tuple(amounts), tuple(periods))
