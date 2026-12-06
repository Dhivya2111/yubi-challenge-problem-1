"""Valuation checks with independently specified cash flows and prices."""

from datetime import date
from decimal import Decimal, localcontext

import pytest

from src.batch import BatchPricer
from src.day_count import year_fraction
from src.elasticity import demand_elasticity
from src.models import DayCount, Observation
from src.pricing import price, price_and_risk
from src.schedule import cash_flow_schedule, prepare
from src.yield_solver import solve_yield
from tests.test_schedules import bond_terms

D = Decimal


@pytest.mark.parametrize(("convention", "start", "end", "expected"), [
    (DayCount.US_30_360, "2024-02-28", "2024-03-31", (33, 360)),
    (DayCount.US_30_360, "2024-02-29", "2024-03-31", (30, 360)),
    (DayCount.US_30_360, "2023-02-28", "2024-02-29", (360, 360)),
    (DayCount.EU_30_360, "2023-02-28", "2024-02-29", (361, 360)),
    (DayCount.EU_30_360, "2024-01-31", "2024-02-29", (29, 360)),
    (DayCount.ACT_360, "1900-02-28", "1900-03-01", (1, 360)),
    (DayCount.ACT_365F, "2000-02-28", "2000-03-01", (2, 365)),
    (DayCount.ACT_ACT, "1900-02-28", "1900-03-01", (1, 365)),
    (DayCount.ACT_ACT, "2000-02-28", "2000-03-01", (2, 366)),
])
def test_calendar_edges_against_explicit_rational_fractions(convention, start, end, expected):
    with localcontext(prec=85):
        fraction = D(expected[0]) / expected[1]
        start, end = date.fromisoformat(start), date.fromisoformat(end)
        assert abs(year_fraction(start, end, convention) - fraction) < D("1e-48")
        assert abs(year_fraction(end, start, convention) + fraction) < D("1e-48")


def test_act_act_isda_across_century_boundary():
    with localcontext(prec=85):
        # 1999 has one included day, 2000 has all 366, and 2001 has two.
        expected = D(3) / 365 + 1
        assert abs(year_fraction(date(1999, 12, 31), date(2001, 1, 3),
                                 DayCount.ACT_ACT) - expected) < D("1e-48")


def test_amortizing_stubs_delayed_entitlement_and_prices_against_independent_oracle():
    bond = bond_terms(
        bond_type="amortizing", issue_date="2023-12-20", maturity_date="2024-10-15",
        first_coupon_date="2024-02-29", penultimate_coupon_date="2024-08-31",
        end_of_month=True, day_count="ACT/360", business_day="following",
        holidays=["2024-09-02"], coupon_rate="0.072",
        amortization=[{"date": "2024-02-29", "principal": "250"},
                      {"date": "2024-08-31", "principal": "250"}],
    )
    flows = cash_flow_schedule(bond)
    # Contractual lengths are 71, 184 and 45 days. Daily coupons are 0.20, 0.15 and 0.10.
    assert [flow.opening_principal for flow in flows] == [1000, 750, 500]
    assert [flow.principal for flow in flows] == [250, 250, 500]
    assert [flow.payment_date for flow in flows] == [
        date(2024, 2, 29), date(2024, 9, 3), date(2024, 10, 15),
    ]
    at_reset = prepare(bond, date(2024, 8, 31))
    pending = prepare(bond, date(2024, 9, 1))
    paid = prepare(bond, date(2024, 9, 3))
    with localcontext(prec=85):
        assert all(abs(flow.coupon - expected) < D("1e-45") for flow, expected in zip(
            flows, (D("14.2"), D("27.6"), D("4.5")), strict=True
        ))
        assert at_reset.accrued_interest == 0
        assert abs(pending.accrued_interest - D("0.10")) < D("1e-48")
        assert abs(paid.accrued_interest - D("0.30")) < D("1e-48")
        assert [flow.payment_date for flow in paid.cash_flows] == [date(2024, 10, 15)]
        annual_yield = D("0.04")
        n2, n3 = D(2) / 180, D(44) / 180

        def oracle(annual):
            base = 1 + annual / 2
            return D("277.6") * base ** -n2 + D("504.5") * base ** -n3

        dirty = oracle(annual_yield)
        prices, risk = price_and_risk(pending, annual_yield)
        assert abs(prices.dirty_price - dirty) < D("1e-45")
        assert abs(prices.clean_price - (dirty - D("0.10"))) < D("1e-45")
        batch = BatchPricer.pack([pending]).price([annual_yield])
        assert abs(D(float(batch.dirty_price[0])) - dirty) < D("1e-12")
        assert abs(D(float(batch.clean_price[0])) - (dirty - D("0.10"))) < D("1e-12")
        assert abs(solve_yield(pending, dirty).annual_yield - annual_yield) < D("1e-30")
        mac = (n2 * D("277.6") / D("1.02") ** n2
               + n3 * D("504.5") / D("1.02") ** n3) / (2 * dirty)
        h = D("1e-12")
        low, high = oracle(annual_yield - h), oracle(annual_yield + h)
        slope = (high - low) / (2 * h)
        assert abs(risk.macaulay_duration_years - mac) < D("1e-48")
        assert abs(risk.price_sensitivity_to_yield - slope) < D("1e-20")
        assert abs(risk.modified_duration_years + slope / dirty) < D("1e-23")
        assert abs(risk.dv01 + slope / 10000) < D("1e-24")
        assert abs(risk.convexity - (low + high - 2 * dirty) / (h * h * dirty)) < D("1e-23")


def test_demand_elasticity_from_independent_midpoint_percentages():
    with localcontext(prec=85):
        # Quantity falls by 30 out of an average of 105, price rises by 20 out of 50.
        expected = (D(-30) / 105) / (D(20) / 50)
        first, second = Observation(D(40), D(120)), Observation(D(60), D(90))
        assert abs(demand_elasticity(first, second) - expected) < D("1e-48")
        assert demand_elasticity(first, second) == demand_elasticity(second, first)


@pytest.mark.parametrize(("face", "maturity", "annual", "expected"), [
    ("1e-24", "0002-02-01", "-11.999999999999999999999988", "1e288"),
    ("1e24", "0002-04-01", "119999999999999999999988", "1e-306"),
])
def test_batch_representable_present_value_with_unrepresentable_discount_factor(
    face, maturity, annual, expected
):
    # The periodic bases are exactly 1e-24 and 1e22. The terms span 13 and 15 months.
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0", face_value=face,
                      issue_date="0001-01-01", maturity_date=maturity, frequency=12,
                      day_count="30/360 European")
    prepared = prepare(bond, bond.issue_date)
    with localcontext(prec=85):
        assert abs(price(prepared, D(annual)).dirty_price / D(expected) - 1) < D("1e-45")
        batch_price = BatchPricer.pack([prepared]).price([D(annual)]).dirty_price[0]
        assert abs(D(float(batch_price)) / D(expected) - 1) < D("2e-13")


def test_decimal_extreme_maturity_price_and_yield_against_exact_power_of_ten():
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0", face_value="1e-24",
                      issue_date="0001-01-01", maturity_date="3473-04-01", frequency=12,
                      day_count="30/360 European")
    prepared = prepare(bond, bond.issue_date)
    # 41,667 months and a 1e-24 compounding base give 1e-24 * 10**(24 * 41667).
    annual, quote = D("-11.999999999999999999999988"), D("1e999984")
    with localcontext(prec=85):
        assert abs(price(prepared, annual).dirty_price / quote - 1) < D("1e-41")
        assert solve_yield(prepared, quote).annual_yield == annual


def test_decimal_subnormal_price_survives_discount_factor_underflow():
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0", face_value="1e24",
                      issue_date="0001-01-01", maturity_date="3789-02-01", frequency=12,
                      day_count="30/360 European")
    prepared = prepare(bond, bond.issue_date)
    # 45,457 months at an exact base of 1e22 give 10**(24 - 22 * 45457).
    assert price(prepared, D("119999999999999999999988")).dirty_price == D("1e-1000030")


def test_long_negative_yield_coupon_bond_against_geometric_series():
    # On the 28th, February uses the same day number as every other month.
    bond = bond_terms(issue_date="1900-01-28", maturity_date="2020-01-28", frequency=12,
                      day_count="30/360 European", coupon_rate="0.06")
    prepared = prepare(bond, bond.issue_date)
    assert len(prepared.cash_flows) == 1440
    annual = D("-0.12")
    with localcontext(prec=85):
        terminal_discount = D("0.99") ** -1440
        expected = D(5) * (terminal_discount - 1) / D("0.01") + D(1000) * terminal_discount
        assert abs(price(prepared, annual).dirty_price / expected - 1) < D("1e-44")
        assert abs(solve_yield(prepared, expected).annual_yield - annual) < D("1e-30")
        batch = BatchPricer.pack([prepared]).price([annual])
        assert abs(D(float(batch.dirty_price[0])) / expected - 1) < D("1e-13")


def test_very_high_implied_yield_from_an_independent_one_day_quote():
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0", face_value="1e24",
                      issue_date="2024-01-31", maturity_date="2024-02-01", frequency=1,
                      day_count="ACT/365F")
    prepared = prepare(bond, bond.issue_date)
    # The ratio of face to price is 1e48 over a day, so 1 + y = (1e48)**365.
    implied = solve_yield(prepared, D("1e-24"))
    with localcontext(prec=85):
        assert abs(implied.annual_yield / D("1e17520") - 1) < D("1e-29")
        assert abs(price_and_risk(prepared, implied.annual_yield)[0].dirty_price
                   - D("1e-24")) < D("1e-53")


def test_zero_coupon_price_and_yield_across_a_closed_form_stress_grid():
    with localcontext(prec=85):
        for frequency in (1, 2, 4, 12):
            for months in (1, 12, 480, 1440, 24_000):
                years, remaining_months = divmod(months, 12)
                maturity = date(2000 + years, 1 + remaining_months, 1)
                bond = bond_terms(
                    bond_type="zero_coupon", coupon_rate="0", face_value="997.53",
                    issue_date="2000-01-01", maturity_date=maturity.isoformat(),
                    frequency=frequency, day_count="30/360 European",
                )
                prepared = prepare(bond, bond.issue_date)
                periods = D(months * frequency) / 12
                for base in map(D, ("1e-22", "0.01", "0.997", "1", "1.11", "1e10")):
                    annual = frequency * (base - 1)
                    quote = D("997.53") / base ** periods
                    case = (frequency, months, base)
                    assert abs(price(prepared, annual).dirty_price / quote - 1) < D("1e-41"), case
                    solved = solve_yield(prepared, quote)
                    assert abs(solved.annual_yield - annual) <= (
                        D("1e-29") * max(1, abs(annual))
                    ), case
