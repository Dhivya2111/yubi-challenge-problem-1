"""Invert dirty prices with safeguarded Newton steps in log-base coordinates."""

from dataclasses import dataclass
from decimal import Decimal

from .models import InputError, ONE, PreparedBond, ZERO, calculation
from .pricing import _discount_base, _discounted

PRICE_TOLERANCE = Decimal("1e-34")
RETURN_TOLERANCE = Decimal("1e-24")
BRACKET_PADDING = Decimal("1e-45")


class YieldSolveError(ValueError):
    """The target has no unique finite yield or the solver could not return it."""


@dataclass(frozen=True, slots=True)
class YieldResult:
    annual_yield: Decimal
    iterations: int
    bisection_steps: int
    absolute_dirty_residual: Decimal


def _value_and_slope(amounts: tuple[Decimal, ...], periods: tuple[Decimal, ...],
                     log_base: Decimal) -> tuple[Decimal, Decimal]:
    value = slope_magnitude = ZERO
    for period, pv in zip(periods, _discounted(amounts, periods, log_base)):
        value += pv
        slope_magnitude += period * pv
    return value, -slope_magnitude


def solve_yield(prepared: PreparedBond, dirty_price: Decimal, *,
                max_iterations: int = 192) -> YieldResult:
    if not isinstance(dirty_price, Decimal) or not dirty_price.is_finite() or dirty_price <= ZERO:
        raise InputError("target dirty price must be a finite positive Decimal")
    if type(max_iterations) is not int or max_iterations < 1:
        raise InputError("max_iterations must be a positive integer")

    with calculation():
        floor = sum((amount for amount, period in zip(prepared.amounts, prepared.periods)
                     if period == ZERO), ZERO)
        discounted_flows = [(amount, period) for amount, period in
                            zip(prepared.amounts, prepared.periods) if period > ZERO]
        if not discounted_flows:
            raise YieldSolveError("all future flows have zero discount time, so YTM is indeterminate")
        target = dirty_price - floor
        if target <= ZERO:
            raise YieldSolveError("target dirty price must exceed the undiscounted cash-flow floor")

        amounts, periods = zip(*discounted_flows)
        total = sum(amounts, ZERO)
        log_target = target.ln()

        # At the lower endpoint at least one discounted flow reaches the target.
        # At the upper endpoint every discounted flow is at most target / count.
        log_count = Decimal(len(amounts)).ln()
        log_ratios = [(amount.ln() - log_target) for amount in amounts]
        lower = max(ratio / period for ratio, period in zip(log_ratios, periods))
        upper = max((ratio + log_count) / period for ratio, period in zip(log_ratios, periods))
        lower -= max(ONE, abs(lower)) * BRACKET_PADDING
        upper += max(ONE, abs(upper)) * BRACKET_PADDING

        mean_period = sum((amount * period for amount, period in zip(amounts, periods)), ZERO) / total
        current = (total.ln() - log_target) / mean_period
        if not lower < current < upper:
            current = (lower + upper) / 2

        bisections = 0
        for iteration in range(1, max_iterations + 1):
            value, slope = _value_and_slope(amounts, periods, current)
            residual = value - target
            if abs(residual) <= target * PRICE_TOLERANCE:
                annual_yield = Decimal(prepared.frequency).fma(current.exp(), -prepared.frequency)
                if annual_yield <= -prepared.frequency:
                    raise YieldSolveError("implied yield is too close to the compounding boundary")
                returned_base = _discount_base(annual_yield, prepared.frequency)
                repriced = sum(_discounted(amounts, periods, returned_base.ln()), ZERO)
                error = abs(repriced - target)
                if error > target * RETURN_TOLERANCE:
                    raise YieldSolveError("returned yield cannot reprice the quote within Decimal precision")
                dirty_residual = abs((repriced + floor) - dirty_price)
                return YieldResult(annual_yield, iteration, bisections, dirty_residual)

            if residual > ZERO:
                lower = current
            else:
                upper = current
            candidate = current - residual / slope if slope else current
            if not lower < candidate < upper:
                candidate = (lower + upper) / 2
                bisections += 1
            if candidate == current:
                break
            current = candidate
    raise YieldSolveError(f"YTM failed to converge within {max_iterations} iterations")
