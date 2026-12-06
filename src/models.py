"""Immutable term-sheet, market and prepared cash-flow data."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, DivisionByZero, InvalidOperation, Overflow
from decimal import ROUND_HALF_EVEN, localcontext
from enum import StrEnum

PRECISION = 50
ZERO = Decimal(0)
ONE = Decimal(1)
_REFERENCE_CONTEXT = Context(
    prec=PRECISION, rounding=ROUND_HALF_EVEN, Emin=-999999, Emax=999999,
    capitals=1, clamp=0, flags=[], traps=[InvalidOperation, DivisionByZero, Overflow],
)


def calculation() -> AbstractContextManager[Context]:
    """Isolate precision, rounding, traps and flags from the caller."""
    return localcontext(_REFERENCE_CONTEXT)


class InputError(ValueError):
    """A term sheet, market input or valuation date is invalid."""


class BondType(StrEnum):
    ZERO = "zero_coupon"
    BULLET = "fixed_rate_bullet"
    AMORTIZING = "amortizing"


class DayCount(StrEnum):
    US_30_360 = "30/360 US"
    EU_30_360 = "30/360 European"
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT = "ACT/ACT ISDA"


class BusinessDay(StrEnum):
    UNADJUSTED = "unadjusted"
    FOLLOWING = "following"
    MODIFIED_FOLLOWING = "modified_following"


@dataclass(frozen=True, slots=True)
class Bond:
    id: str
    bond_type: BondType
    face_value: Decimal
    issue_date: date
    maturity_date: date
    coupon_rate: Decimal
    frequency: int
    day_count: DayCount
    business_day: BusinessDay
    holidays: frozenset[date]
    end_of_month: bool
    first_coupon_date: date | None
    penultimate_coupon_date: date | None
    amortization: tuple[tuple[date, Decimal], ...]


@dataclass(frozen=True, slots=True)
class Observation:
    price: Decimal
    quantity: Decimal


@dataclass(frozen=True, slots=True)
class Market:
    settlement_date: date
    annual_yield: Decimal | None
    observed_clean_price: Decimal | None
    observed_dirty_price: Decimal | None
    demand_observations: tuple[Observation, ...]


@dataclass(frozen=True, slots=True)
class Portfolio:
    market_data_kind: str
    requests: tuple[tuple[Bond, Market], ...]


@dataclass(frozen=True, slots=True)
class CashFlow:
    accrual_start: date
    accrual_end: date
    payment_date: date
    opening_principal: Decimal
    accrual_factor: Decimal
    coupon: Decimal
    principal: Decimal


@dataclass(frozen=True, slots=True)
class PreparedBond:
    bond_id: str
    settlement_date: date
    frequency: int
    accrued_interest: Decimal
    cash_flows: tuple[CashFlow, ...]
    amounts: tuple[Decimal, ...]
    periods: tuple[Decimal, ...]
