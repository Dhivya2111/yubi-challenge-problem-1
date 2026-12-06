"""Price elasticity from supplied demand observations."""

from decimal import Decimal

from .models import InputError, Observation, ZERO, calculation


def demand_elasticity(first: Observation, second: Observation) -> Decimal:
    """Return signed midpoint arc elasticity, independent of observation order."""
    with calculation():
        if first.price <= ZERO or second.price <= ZERO:
            raise InputError("demand prices must be positive")
        if first.quantity < ZERO or second.quantity < ZERO:
            raise InputError("demand quantities must be non-negative")
        price_delta = second.price - first.price
        quantity_sum = first.quantity + second.quantity
        if not price_delta:
            raise InputError("demand observation prices must differ")
        if not quantity_sum:
            raise InputError("at least one demand quantity must be positive")
        return ((second.quantity - first.quantity) * (first.price + second.price)
                / (quantity_sum * price_delta))
