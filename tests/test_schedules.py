from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext

import pytest

from src.day_count import year_fraction
from src.models import BusinessDay, DayCount, InputError, calculation
from src.schedule import adjust, cash_flow_schedule, contractual_dates, prepare
from src.validation import parse_portfolio


def d(value: str) -> date:
    return date.fromisoformat(value)


def bond_terms(**changes):
    item = {
        "id": "test",
        "bond_type": "fixed_rate_bullet",
        "face_value": "1000",
        "issue_date": "2024-01-31",
        "maturity_date": "2026-01-31",
        "coupon_rate": "0.08",
        "frequency": 2,
        "day_count": "30/360 US",
        "market": {"settlement_date": "2024-01-31", "yield": "0.08"},
        **changes,
    }
    return parse_portfolio({"market_data_kind": "synthetic", "bonds": [item]}).requests[0][0]


@pytest.mark.parametrize(("basis", "start", "end", "numerator", "denominator"), [
    (DayCount.US_30_360, "2024-02-29", "2024-03-31", 30, 360),
    (DayCount.US_30_360, "2024-01-29", "2024-01-31", 2, 360),
    (DayCount.US_30_360, "2023-02-28", "2024-02-29", 360, 360),
    (DayCount.EU_30_360, "2024-02-29", "2024-03-31", 31, 360),
    (DayCount.EU_30_360, "2024-01-29", "2024-01-31", 1, 360),
    (DayCount.ACT_360, "2024-02-28", "2024-03-01", 2, 360),
    (DayCount.ACT_365F, "2024-02-28", "2024-03-01", 2, 365),
    (DayCount.ACT_ACT, "2024-02-28", "2024-03-01", 2, 366),
    (DayCount.ACT_ACT, "2023-02-28", "2023-03-01", 1, 365),
    (DayCount.ACT_ACT, "2000-01-01", "2032-01-01", 32, 1),
])
def test_day_counts(basis, start, end, numerator, denominator):
    with localcontext(prec=75):
        expected = Decimal(numerator) / denominator
        assert abs(year_fraction(d(start), d(end), basis) - expected) < Decimal("1e-48")
        assert abs(year_fraction(d(end), d(start), basis) + expected) < Decimal("1e-48")
        assert year_fraction(d(start), d(start), basis) == 0


def test_act_act_partitions_calendar_years():
    with localcontext(prec=75):
        expected = Decimal(1) / 365 + 1 + Decimal(1) / 365
        assert abs(year_fraction(d("2023-12-31"), d("2025-01-02"), DayCount.ACT_ACT)
                   - expected) < Decimal("1e-48")


@pytest.mark.parametrize(("rule", "expected"), [
    (BusinessDay.UNADJUSTED, "2024-08-31"),
    (BusinessDay.FOLLOWING, "2024-09-03"),
    (BusinessDay.MODIFIED_FOLLOWING, "2024-08-29"),
])
def test_business_day_roll_with_holidays(rule, expected):
    holidays = frozenset({d("2024-08-30"), d("2024-09-02")})
    assert adjust(d("2024-08-31"), rule, holidays) == d(expected)


def test_modified_following_can_roll_in_same_month():
    assert adjust(d("2024-08-17"), BusinessDay.MODIFIED_FOLLOWING,
                  frozenset()) == d("2024-08-19")


def test_modified_following_at_calendar_boundary():
    last_day = date.max
    assert adjust(last_day, BusinessDay.MODIFIED_FOLLOWING,
                  frozenset({last_day})) == d("9999-12-30")
    with pytest.raises(InputError, match="outside the supported calendar"):
        adjust(last_day, BusinessDay.FOLLOWING, frozenset({last_day}))


def test_forward_coupon_grid_preserves_dates_in_calendar_year_9999():
    bond = bond_terms(issue_date="9999-08-15", first_coupon_date="9999-09-15",
                      penultimate_coupon_date="9999-12-15", maturity_date="9999-12-31",
                      frequency=12)
    assert contractual_dates(bond) == tuple(map(d, (
        "9999-08-15", "9999-09-15", "9999-10-15", "9999-11-15", "9999-12-15",
        "9999-12-31",
    )))


def test_eom_stable_grid_and_front_stub():
    bond = bond_terms(issue_date="2023-12-18", maturity_date="2024-05-31",
                      frequency=12, end_of_month=True)
    dates = ("2023-12-18", "2023-12-31", "2024-01-31", "2024-02-29", "2024-03-31",
             "2024-04-30", "2024-05-31")
    assert contractual_dates(bond) == tuple(map(d, dates))
    assert cash_flow_schedule(bond)[0].accrual_factor == year_fraction(
        d("2023-12-18"), d("2023-12-31"), DayCount.US_30_360
    )


def test_day_of_month_roll_recovers_after_february_clamp():
    bond = bond_terms(issue_date="2024-01-30", maturity_date="2024-04-30", frequency=12)
    assert contractual_dates(bond) == tuple(map(d, (
        "2024-01-30", "2024-02-29", "2024-03-30", "2024-04-30",
    )))


def test_explicit_long_front_and_short_back_stubs():
    bond = bond_terms(issue_date="2024-01-10", maturity_date="2025-05-08",
                      first_coupon_date="2024-07-31", penultimate_coupon_date="2025-04-30",
                      end_of_month=True, frequency=4, day_count="ACT/360")
    assert contractual_dates(bond) == tuple(map(d, (
        "2024-01-10", "2024-07-31", "2024-10-31", "2025-01-31", "2025-04-30", "2025-05-08",
    )))
    flows = cash_flow_schedule(bond)
    with localcontext(prec=75):
        assert abs(flows[0].coupon - Decimal(1000) * Decimal("0.08") * 203 / 360) < Decimal("1e-46")
        assert abs(flows[-1].coupon - Decimal(1000) * Decimal("0.08") * 8 / 360) < Decimal("1e-46")


def test_first_only_anchors_forward_and_can_leave_a_back_stub():
    bond = bond_terms(issue_date="2024-01-10", first_coupon_date="2024-04-30",
                      maturity_date="2025-02-12", frequency=4, end_of_month=True)
    assert contractual_dates(bond) == tuple(map(d, (
        "2024-01-10", "2024-04-30", "2024-07-31", "2024-10-31", "2025-01-31", "2025-02-12",
    )))


def test_penultimate_only_anchors_back_and_allows_long_back_stub():
    bond = bond_terms(issue_date="2024-01-10", penultimate_coupon_date="2024-07-31",
                      maturity_date="2024-12-12", frequency=4, end_of_month=True)
    assert contractual_dates(bond) == tuple(map(d, (
        "2024-01-10", "2024-01-31", "2024-04-30", "2024-07-31", "2024-12-12",
    )))


def test_rejects_inconsistent_grid_and_eom_anchor():
    bond = bond_terms(first_coupon_date="2024-07-31", penultimate_coupon_date="2025-09-30")
    with pytest.raises(InputError, match="regular grid"):
        cash_flow_schedule(bond)
    with pytest.raises(InputError, match="month-end"):
        cash_flow_schedule(replace(bond, first_coupon_date=d("2024-07-30"), end_of_month=True))


def test_amortizing_bond_conserves_principal_and_reduces_coupons():
    bond = bond_terms(bond_type="amortizing",
                      amortization=[{"date": "2024-07-31", "principal": "200"},
                                    {"date": "2025-07-31", "principal": "300"}])
    flows = cash_flow_schedule(bond)
    assert [flow.opening_principal for flow in flows] == [1000, 800, 800, 500]
    assert [flow.principal for flow in flows] == [200, 0, 300, 500]
    assert [flow.coupon for flow in flows] == [40, 32, 32, 20]
    assert sum(flow.principal for flow in flows) == bond.face_value
    assert prepare(bond, d("2024-07-31")).accrued_interest == 0
    assert prepare(bond, d("2024-10-31")).accrued_interest == 16


def test_principal_amounts_keep_the_smallest_supported_tick():
    bond = bond_terms(bond_type="amortizing", face_value="1e24",
                      amortization=[{"date": "2024-07-31", "principal": "1e-24"}])
    flows = cash_flow_schedule(bond)
    with calculation():
        assert flows[1].opening_principal == bond.face_value - Decimal("1e-24")
        assert sum(flow.principal for flow in flows) == bond.face_value


@pytest.mark.parametrize(("payments", "message"), [
    ([("2024-07-30", "20")], "contractual coupon dates"),
    ([("2024-07-31", "1000")], "positive balance"),
    ([("2024-07-31", "200"), ("2026-01-31", "799")], "outstanding balance"),
])
def test_invalid_amortization(payments, message):
    bond = bond_terms(bond_type="amortizing", amortization=[
        {"date": day, "principal": principal} for day, principal in payments
    ])
    with pytest.raises(InputError, match=message):
        cash_flow_schedule(bond)


def test_delayed_and_advanced_payment_entitlement():
    bond = bond_terms(issue_date="2024-02-29", maturity_date="2025-02-28",
                      end_of_month=True, business_day="following", holidays=["2024-09-02"])
    delayed = prepare(bond, d("2024-08-31"))
    assert delayed.cash_flows[0].payment_date == d("2024-09-03")
    assert delayed.cash_flows[0].accrual_end == d("2024-08-31")
    assert delayed.accrued_interest == 0
    after_payment = prepare(bond, d("2024-09-03"))
    assert len(after_payment.cash_flows) == 1
    assert after_payment.accrued_interest > 0

    early_bond = replace(bond, business_day=BusinessDay.MODIFIED_FOLLOWING)
    assert cash_flow_schedule(early_bond)[0].payment_date == d("2024-08-30")
    early = prepare(early_bond, d("2024-08-30"))
    assert len(early.cash_flows) == 1
    assert early.accrued_interest == 0


def test_payment_after_contractual_maturity_and_no_flows_after_payment():
    bond = bond_terms(bond_type="zero_coupon", coupon_rate="0", maturity_date="2026-01-31",
                      business_day="following")
    assert prepare(bond, d("2026-02-01")).cash_flows[0].payment_date == d("2026-02-02")
    with pytest.raises(InputError, match="no positive cash flows"):
        prepare(bond, d("2026-02-02"))
    with pytest.raises(InputError, match="on or after issue"):
        prepare(bond, d("2024-01-30"))
