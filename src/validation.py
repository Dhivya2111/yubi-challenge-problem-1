"""Parse JSON without binary floats and validate the public term-sheet schema."""

import json
import re
from collections.abc import Set
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .models import Bond, BondType, BusinessDay, DayCount, InputError, Market, Observation
from .models import Portfolio, ZERO

DECIMAL_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
MAX_MAGNITUDE = Decimal("1e24")


def decimal_value(value, name: str) -> Decimal:
    if type(value) is str and DECIMAL_TEXT.fullmatch(value) is None:
        raise InputError(f"{name} must be a finite decimal")
    if type(value) not in (Decimal, int, str):
        raise InputError(f"{name} must be a decimal string or JSON number")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise InputError(f"{name} must be a finite decimal") from exc
    if not number.is_finite() or number.copy_abs() > MAX_MAGNITUDE:
        raise InputError(f"{name} must be finite with magnitude at most 1e24")
    if not number:
        return ZERO
    parts = number.as_tuple()
    if parts.exponent >= -24:
        return number
    extra_places = -24 - parts.exponent
    if extra_places >= len(parts.digits) or any(parts.digits[-extra_places:]):
        raise InputError(f"{name} must be a multiple of 1e-24")
    return Decimal((parts.sign, parts.digits[:-extra_places], -24))


def _positive(value, name: str) -> Decimal:
    number = decimal_value(value, name)
    if number <= ZERO:
        raise InputError(f"{name} must be positive")
    return number


def _date(value, name: str) -> date:
    if type(value) is not str or ISO_DATE.fullmatch(value) is None:
        raise InputError(f"{name} must be a date in YYYY-MM-DD format")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise InputError(f"{name} is not a valid calendar date") from exc


def _object(value: object, name: str, required: Set[str], optional: Set[str] = frozenset()) -> dict:
    if type(value) is not dict:
        raise InputError(f"{name} must be an object")
    missing = required - value.keys()
    if missing:
        raise InputError(f"{name} is missing {', '.join(sorted(missing))}")
    extra = value.keys() - required - optional
    if extra:
        raise InputError(f"{name} has unknown fields: {', '.join(sorted(extra))}")
    return value


def _array(value, name: str) -> list:
    if type(value) is not list:
        raise InputError(f"{name} must be an array")
    return value


def _enum(enum_type, value, name: str):
    try:
        return enum_type(value)
    except ValueError as exc:
        choices = ", ".join(item.value for item in enum_type)
        raise InputError(f"{name} must be one of: {choices}") from exc


def _market(raw, frequency: int) -> Market:
    data = _object(raw, "market", {"settlement_date"},
                   {"yield", "observed_clean_price", "observed_dirty_price", "demand_observations"})
    settlement = _date(data["settlement_date"], "settlement_date")
    annual_yield = decimal_value(data["yield"], "yield") if "yield" in data else None
    if annual_yield is not None and annual_yield <= -frequency:
        raise InputError(f"yield must be greater than {-frequency} for frequency {frequency}")
    clean = (decimal_value(data["observed_clean_price"], "observed_clean_price")
             if "observed_clean_price" in data else None)
    dirty = (_positive(data["observed_dirty_price"], "observed_dirty_price")
             if "observed_dirty_price" in data else None)
    if clean is not None and dirty is not None:
        raise InputError("provide only one of observed_clean_price and observed_dirty_price")
    if annual_yield is None and clean is None and dirty is None:
        raise InputError("market needs a yield or an observed price")

    observations = []
    if "demand_observations" in data:
        rows = _array(data["demand_observations"], "demand_observations")
        if len(rows) != 2:
            raise InputError("demand_observations must have exactly two price-quantity observations")
        for row in rows:
            item = _object(row, "demand observation", {"price", "quantity"})
            quantity = decimal_value(item["quantity"], "demand quantity")
            if quantity < ZERO:
                raise InputError("demand quantity must be non-negative")
            observations.append(Observation(_positive(item["price"], "demand price"), quantity))
    return Market(settlement, annual_yield, clean, dirty, tuple(observations))


def _request(raw) -> tuple[Bond, Market]:
    data = _object(raw, "bond", {"id", "bond_type", "face_value", "issue_date", "maturity_date",
                                  "frequency", "day_count", "market"},
                   {"coupon_rate", "business_day", "holidays", "end_of_month",
                    "first_coupon_date", "penultimate_coupon_date", "amortization"})
    bond_id = data["id"]
    if type(bond_id) is not str or not bond_id.strip():
        raise InputError("id must be a nonempty string")
    kind = _enum(BondType, data["bond_type"], "bond_type")
    face = _positive(data["face_value"], "face_value")
    issue = _date(data["issue_date"], "issue_date")
    maturity = _date(data["maturity_date"], "maturity_date")
    if maturity <= issue:
        raise InputError("maturity_date must be after issue_date")
    frequency = data["frequency"]
    if type(frequency) is not int or frequency not in (1, 2, 4, 12):
        raise InputError("frequency must be one of 1, 2, 4 or 12")
    coupon = decimal_value(data.get("coupon_rate", 0), "coupon_rate")
    if kind == BondType.ZERO and coupon != ZERO:
        raise InputError("zero_coupon requires coupon_rate of zero")
    if kind != BondType.ZERO and coupon <= ZERO:
        raise InputError("coupon_rate must be positive for coupon-bearing bonds")
    day_count = _enum(DayCount, data["day_count"], "day_count")
    business_day = _enum(BusinessDay, data.get("business_day", "unadjusted"), "business_day")
    holidays = frozenset(_date(item, "holiday") for item in _array(data.get("holidays", []), "holidays"))
    end_of_month = data.get("end_of_month", False)
    if type(end_of_month) is not bool:
        raise InputError("end_of_month must be true or false")

    first = _date(data["first_coupon_date"], "first_coupon_date") if "first_coupon_date" in data else None
    penultimate = (_date(data["penultimate_coupon_date"], "penultimate_coupon_date")
                   if "penultimate_coupon_date" in data else None)
    if kind == BondType.ZERO and (first is not None or penultimate is not None or end_of_month):
        raise InputError("zero_coupon has no coupon schedule or end_of_month roll")
    if any(not issue < day < maturity for day in (first, penultimate) if day is not None):
        raise InputError("explicit coupon dates must be strictly between issue and maturity")
    if first is not None and penultimate is not None and first > penultimate:
        raise InputError("first_coupon_date cannot be after penultimate_coupon_date")

    repayments = {}
    for row in _array(data.get("amortization", []), "amortization"):
        item = _object(row, "amortization item", {"date", "principal"})
        day = _date(item["date"], "amortization date")
        if day in repayments:
            raise InputError(f"duplicate amortization date {day}")
        repayments[day] = _positive(item["principal"], "amortization principal")
    if kind == BondType.AMORTIZING and not any(issue < day < maturity for day in repayments):
        raise InputError("amortizing bonds need a principal repayment before maturity")
    if kind != BondType.AMORTIZING and repayments:
        raise InputError("only amortizing bonds can carry an amortization schedule")

    bond = Bond(bond_id, kind, face, issue, maturity, coupon, frequency, day_count, business_day,
                holidays, end_of_month, first, penultimate, tuple(sorted(repayments.items())))
    return bond, _market(data["market"], frequency)


def parse_portfolio(raw) -> Portfolio:
    data = _object(raw, "portfolio", {"market_data_kind", "bonds"})
    kind = data["market_data_kind"]
    if kind not in ("synthetic", "user_supplied"):
        raise InputError("market_data_kind must be synthetic or user_supplied")
    requests = []
    seen = set()
    for index, item in enumerate(_array(data["bonds"], "bonds"), start=1):
        try:
            request = _request(item)
            bond_id = request[0].id
            if bond_id in seen:
                raise InputError(f"duplicate bond id {bond_id!r}")
            seen.add(bond_id)
            requests.append(request)
        except InputError as exc:
            raise InputError(f"bond {index}: {exc}") from exc
    if not requests:
        raise InputError("bonds must contain at least one term sheet")
    return Portfolio(kind, tuple(requests))


def _unique_object(pairs) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise InputError(f"{value} is not a valid JSON number")


def load_portfolio(path: Path) -> Portfolio:
    with path.open(encoding="utf-8-sig") as stream:
        return parse_portfolio(json.load(stream, parse_float=Decimal, parse_constant=_reject_constant,
                                         object_pairs_hook=_unique_object))
