"""Decimal valuation and analytical yield risk for fixed cash flows."""

from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from .models import InputError, ONE, PreparedBond, ZERO, calculation

BASIS_POINT = Decimal("0.0001")
# exp(±2e6) stays within the normal range of the reference Decimal context.
_SAFE_DISCOUNT_EXPONENT = Decimal(2_000_000)


@dataclass(frozen=True, slots=True)
class Prices:
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal


@dataclass(frozen=True, slots=True)
class YieldRisk:
    macaulay_duration_years: Decimal
    modified_duration_years: Decimal
    convexity: Decimal
    price_sensitivity_to_yield: Decimal
    dv01: Decimal


def _discount_base(annual_yield: Decimal, frequency: int) -> Decimal:
    if not isinstance(annual_yield, Decimal) or not annual_yield.is_finite():
        raise InputError("annual yield must be a finite Decimal")
    if annual_yield <= -frequency:
        raise InputError(f"yield must be greater than {-frequency} for frequency {frequency}")
    # Add before dividing to preserve the distance from the negative-yield boundary.
    return (annual_yield + frequency) / frequency


def _discounted(amounts: tuple[Decimal, ...], periods: tuple[Decimal, ...],
                log_base: Decimal) -> Iterator[Decimal]:
    if not log_base:
        return iter(amounts)
    return (_present_value(amount, -period * log_base) for amount, period in zip(amounts, periods))


def _present_value(amount: Decimal, exponent: Decimal) -> Decimal:
    if exponent.copy_abs() > _SAFE_DISCOUNT_EXPONENT:
        return (amount.ln() + exponent).exp()
    return amount * exponent.exp()


def price(prepared: PreparedBond, annual_yield: Decimal) -> Prices:
    """Price one full position in face-value currency units."""
    with calculation():
        base = _discount_base(annual_yield, prepared.frequency)
        dirty = sum(_discounted(prepared.amounts, prepared.periods, base.ln()), ZERO)
        if not dirty:
            raise InputError("discounted price underflows the Decimal range")
        return Prices(dirty, dirty - prepared.accrued_interest, prepared.accrued_interest)


def price_and_risk(prepared: PreparedBond, annual_yield: Decimal) -> tuple[Prices, YieldRisk]:
    with calculation():
        frequency = Decimal(prepared.frequency)
        base = _discount_base(annual_yield, prepared.frequency)
        dirty = first = second = ZERO
        discounted = _discounted(prepared.amounts, prepared.periods, base.ln())
        for period, pv in zip(prepared.periods, discounted):
            weighted = period * pv
            dirty += pv
            first += weighted
            second += weighted * (period + ONE)
        if not dirty:
            raise InputError("discounted price underflows the Decimal range")
        slope = -first / (frequency * base)
        risk = YieldRisk(first / (frequency * dirty),
                         first / (frequency * base * dirty),
                         second / (dirty * (frequency * base) ** 2),
                         slope, -slope * BASIS_POINT)
        return Prices(dirty, dirty - prepared.accrued_interest, prepared.accrued_interest), risk
