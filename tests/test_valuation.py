from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from decimal import Decimal, ROUND_DOWN, localcontext

import pytest
from hypothesis import given, settings, strategies as st

from src.batch import BatchPricer, BatchRangeError
from src.elasticity import demand_elasticity
from src.models import DayCount, InputError, Observation, calculation
from src.pricing import price, price_and_risk
from src.schedule import prepare
from src.yield_solver import YieldSolveError, solve_yield
from tests.test_schedules import bond_terms, d

D = Decimal


def close(actual, expected, tolerance=D("1e-30")):
    with localcontext(prec=70):
        assert abs(actual - expected) <= tolerance * max(D(1), abs(expected))


def test_par_and_clean_dirty_identity():
    bond = bond_terms()
    settled = prepare(bond, bond.issue_date)
    prices, risk = price_and_risk(settled, D("0.08"))
    close(prices.dirty_price, D(1000), D("1e-45"))
    assert prices.clean_price == prices.dirty_price
    assert risk.modified_duration_years < risk.macaulay_duration_years
    later = prepare(bond, d("2024-04-30"))
    prices = price(later, D("0.08"))
    with calculation():
        assert prices.dirty_price == prices.clean_price + prices.accrued_interest
        assert prices.accrued_interest == 20


def test_zero_coupon_closed_form_and_negative_yield():
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0")
    prepared = prepare(bond, bond.issue_date)
    prices, risk = price_and_risk(prepared, D("-0.04"))
    with localcontext(prec=70):
        expected_price = D(1000) / D("0.98") ** 4
        close(prices.dirty_price, expected_price)
        close(risk.macaulay_duration_years, D(2))
        close(risk.modified_duration_years, D(2) / D("0.98"))
        close(risk.convexity, D(20) / (D(4) * D("0.98") ** 2))
    close(solve_yield(prepared, prices.dirty_price).annual_yield, D("-0.04"))


def test_positive_yield_slope_dv01_and_convexity_by_finite_difference():
    bond = bond_terms(day_count="ACT/ACT ISDA")
    prepared = prepare(bond, d("2024-03-10"))
    annual, shift = D("0.071"), D("1e-9")
    prices, risk = price_and_risk(prepared, annual)
    low = price(prepared, annual - shift).dirty_price
    high = price(prepared, annual + shift).dirty_price
    with localcontext(prec=70):
        close(risk.price_sensitivity_to_yield, (high - low) / (2 * shift), D("5e-17"))
        close(risk.convexity, (high + low - 2 * prices.dirty_price)
              / (prices.dirty_price * shift**2), D("5e-17"))
        close(risk.dv01, -(high - low) / (2 * shift) * D("0.0001"), D("5e-17"))
        assert risk.dv01 > 0 and risk.convexity > 0 and risk.price_sensitivity_to_yield < 0


def test_one_day_future_redemption_can_have_zero_30_360_time():
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0", maturity_date="2025-03-31")
    prepared = prepare(bond, d("2025-03-30"))
    prices, risk = price_and_risk(prepared, D("0.1"))
    assert prepared.periods == (D(0),)
    assert prices.dirty_price == 1000
    assert risk.dv01 == risk.convexity == risk.macaulay_duration_years == 0
    with pytest.raises(YieldSolveError, match="indeterminate"):
        solve_yield(prepared, D(1000))


def test_undiscounted_coupon_floor_with_future_redemption():
    bond = bond_terms(maturity_date="2025-07-31")
    prepared = prepare(bond, d("2025-01-30"))
    assert prepared.periods == (D(0), D(1))
    assert prepared.amounts == (D(40), D(1040))
    for dirty in (D(35), D(40)):
        with pytest.raises(YieldSolveError, match="cash-flow floor"):
            solve_yield(prepared, dirty)
    solved = solve_yield(prepared, D(90))
    close(solved.annual_yield, D("39.6"))
    close(price(prepared, solved.annual_yield).dirty_price, D(90))


def test_solver_rejects_nonpositive_quotes_and_reports_exhaustion():
    bond = bond_terms()
    prepared = prepare(bond, bond.issue_date)
    with pytest.raises(InputError, match="positive"):
        solve_yield(prepared, D(0))
    with pytest.raises(YieldSolveError, match="failed to converge"):
        solve_yield(prepared, D(421), max_iterations=1)


def test_solver_uses_bisection_when_newton_leaves_the_bracket():
    bond = bond_terms(issue_date="2000-01-31", maturity_date="2026-01-31",
                      bond_type="amortizing", amortization=[
                          {"date": "2000-07-31", "principal": "900"}],
                      coupon_rate="0.12")
    prepared = prepare(bond, bond.issue_date)
    dirty = price(prepared, D("-0.23")).dirty_price
    solved = solve_yield(prepared, dirty)
    close(solved.annual_yield, D("-0.23"))
    assert solved.bisection_steps > 0


@pytest.mark.parametrize("yield_value", ["-2", "-2.0001", "NaN", "Infinity"])
def test_invalid_decimal_and_batch_yields(yield_value):
    bond = bond_terms()
    prepared = prepare(bond, bond.issue_date)
    with pytest.raises(InputError, match="yield"):
        price(prepared, D(yield_value))
    with pytest.raises(InputError, match="yield"):
        BatchPricer.pack([prepared]).price([D(yield_value)])


def test_batch_preserves_order_and_near_boundary_yield(monkeypatch):
    monkeypatch.setattr("src.batch.MAX_WORK_CELLS", 8)
    bond = bond_terms()
    bullet = prepare(bond, bond.issue_date)
    zero = prepare(replace(bond, bond_type="zero_coupon", coupon_rate=D(0),
                           maturity_date=d("2024-02-29"), day_count=DayCount.ACT_365F),
                   bond.issue_date)
    inputs = [bullet, zero, bullet, zero, bullet]
    yields = [D("0.043"), D("-1.999999999999999999999999"), D("-0.03"), D(0), D("0.2")]
    packed = BatchPricer.pack(inputs)
    actual = packed.price(yields)
    assert packed.price(yields).dirty_price.tolist() == actual.dirty_price.tolist()
    for index, (prepared, annual) in enumerate(zip(inputs, yields)):
        expected = price(prepared, annual)
        close(D(float(actual.dirty_price[index])), expected.dirty_price, D("2e-14"))
        close(D(float(actual.clean_price[index])), expected.clean_price, D("2e-14"))
    with pytest.raises(InputError, match="one annual yield"):
        packed.price([D(0)])


def test_batch_reports_float64_range_and_handles_empty_portfolio():
    bond = bond_terms(issue_date="1900-01-31", maturity_date="2099-01-31",
                      bond_type="zero_coupon", coupon_rate="0")
    prepared = prepare(bond, bond.issue_date)
    annual = D("-1.999999999999999999999999")
    assert price(prepared, annual).dirty_price.is_finite()
    with pytest.raises(BatchRangeError, match="test.*float64"):
        BatchPricer.pack([prepared]).price([annual])
    assert BatchPricer.pack([]).price([]).dirty_price.size == 0


def test_prepared_inputs_are_reusable_concurrently_without_context_leaks():
    bond = bond_terms()
    prepared = prepare(bond, bond.issue_date)
    packed = BatchPricer.pack([prepared])
    annual = D("0.032")
    expected = price(prepared, annual)
    expected_np = packed.price([annual]).dirty_price[0]

    def value_at_low_precision():
        with localcontext(prec=6, rounding=ROUND_DOWN) as context:
            value = price(prepared, annual)
            as_float = packed.price([annual]).dirty_price[0]
            assert context.prec == 6 and context.rounding == ROUND_DOWN
            return value, as_float

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: value_at_low_precision(), range(16))) == [
            (expected, expected_np)
        ] * 16


def test_demand_elasticity_is_signed_and_symmetric():
    a, b = Observation(D(90), D(120)), Observation(D(110), D(80))
    assert demand_elasticity(a, b) == demand_elasticity(b, a) == -2
    assert demand_elasticity(a, Observation(D(110), a.quantity)) == 0
    assert demand_elasticity(a, Observation(D(110), D(0))) == -10
    assert demand_elasticity(b, Observation(D(120), D(100))) > 0


@pytest.mark.parametrize(("observations", "message"), [
    ([(90, 120), (90, 90)], "prices must differ"),
    ([(100, 0), (110, 0)], "quantity must be positive"),
    ([(0, 120), (110, 80)], "prices must be positive"),
    ([(90, -1), (110, 80)], "non-negative"),
])
def test_invalid_demand_curves(observations, message):
    with pytest.raises(InputError, match=message):
        demand_elasticity(*(Observation(D(p), D(q)) for p, q in observations))


@settings(max_examples=60, deadline=None, database=None, derandomize=True)
@given(frequency=st.sampled_from((1, 2, 4, 12)), basis=st.sampled_from(tuple(DayCount)),
       coupon_bps=st.integers(1, 2500), yield_bps=st.integers(-9500, 30000),
       month=st.integers(2, 12), face=st.integers(1, 10**7))
def test_round_trip_monotonicity_and_batch_parity(frequency, basis, coupon_bps, yield_bps, month, face):
    bond = bond_terms(frequency=frequency, day_count=basis.value, face_value=face,
                      coupon_rate=str(D(coupon_bps) / 10000))
    prepared = prepare(bond, date(2024, month, 15))
    annual = D(yield_bps) / 10000
    prices, risk = price_and_risk(prepared, annual)
    assert price(prepared, annual + D("0.0001")).dirty_price < prices.dirty_price
    assert risk.convexity > 0 and risk.macaulay_duration_years > 0
    close(solve_yield(prepared, prices.dirty_price).annual_yield, annual)
    batch = BatchPricer.pack([prepared]).price([annual])
    with calculation():
        assert abs(D(float(batch.dirty_price[0])) / prices.dirty_price - 1) <= D("2e-14")
        assert abs(D(float(batch.clean_price[0])) - prices.clean_price) <= (
            D("2e-14") * max(prices.dirty_price, prices.accrued_interest)
        )


def test_quote_with_yield_beyond_decimal_boundary_resolution():
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0", maturity_date="2024-02-01",
                      frequency=1, day_count="ACT/360")
    prepared = prepare(bond, bond.issue_date)
    with pytest.raises(YieldSolveError, match="too close to the compounding boundary"):
        solve_yield(prepared, D(2000))
