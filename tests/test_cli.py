import json
from decimal import Decimal
from pathlib import Path

import pytest

from src.main import evaluate, main
from src.models import InputError
from src.validation import decimal_value, load_portfolio, parse_portfolio

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "portfolio.json"


def test_sample_decimal_and_batch_cli_reports(capsys):
    assert main([str(SAMPLE), "--show-cash-flows"]) == 0
    reference = json.loads(capsys.readouterr().out)
    assert reference["market_data_kind"] == "synthetic"
    assert reference["engine"] == "decimal"
    zero, bullet, amortizing, monthly = reference["bonds"]
    assert Decimal(zero["valuation_yield"]) < 0
    assert Decimal(zero["observed_dirty_price"]) == Decimal("1018.30")
    assert zero["yield_source"] == "observed_price"
    assert bullet["valuation_yield"] == "0.075"
    assert bullet["valuation_yield"] != bullet["implied_ytm"]
    assert Decimal(bullet["demand_arc_elasticity"]) < 0
    assert all(flow["payment_date"] > amortizing["settlement_date"]
               for flow in amortizing["payable_cash_flows"])
    assert Decimal(monthly["accrued_interest"]) > 0
    assert Decimal(monthly["clean_price"]) == pytest.approx(Decimal("502.14"), abs=Decimal("1e-29"))

    assert main([str(SAMPLE), "--engine", "numpy"]) == 0
    batch = json.loads(capsys.readouterr().out)
    assert batch["engine"] == "numpy"
    for expected, actual in zip(reference["bonds"], batch["bonds"]):
        assert expected["id"] == actual["id"]
        assert actual["dirty_price"] == pytest.approx(float(expected["dirty_price"]), rel=2e-14)
        assert actual["clean_price"] == pytest.approx(float(expected["clean_price"]), rel=2e-14)


def test_observed_clean_price_can_be_negative_when_dirty_is_positive():
    source = json.loads(SAMPLE.read_text(encoding="utf-8"))
    source["bonds"] = [source["bonds"][-1]]
    source["bonds"][0]["market"]["observed_clean_price"] = "-1"
    row = evaluate(parse_portfolio(source))["bonds"][0]
    assert row["observed_dirty_price"] > 0
    assert row["observed_clean_price"] == -1
    assert row["implied_ytm"] > 0


@pytest.mark.parametrize(("change", "message"), [
    ({"frequency": True}, "frequency"),
    ({"frequency": 3}, "frequency"),
    ({"end_of_month": "yes"}, "true or false"),
    ({"face_value": "0"}, "positive"),
    ({"face_value": True}, "JSON number"),
    ({"face_value": "1e100"}, "magnitude"),
    ({"day_count": "ACT/ACT"}, "day_count"),
    ({"issue_date": "20250229"}, "YYYY-MM-DD"),
    ({"issue_date": "2025-02-29"}, "valid calendar date"),
    ({"maturity_date": "2019-07-31"}, "after issue_date"),
    ({"metadata": {}}, "unknown fields"),
    ({"market": {"settlement_date": "2025-07-31"}}, "needs a yield or an observed price"),
    ({"market": {"settlement_date": "2025-07-31", "yield": "-2"}}, "greater than -2"),
    ({"market": {"settlement_date": "2025-07-31", "observed_clean_price": 10,
                 "observed_dirty_price": 12}}, "only one"),
    ({"market": {"settlement_date": "2025-07-31", "yield": 0,
                 "demand_observations": [{"price": 10, "quantity": 12}]}}, "exactly two"),
])
def test_invalid_term_sheets(change, message):
    source = json.loads(SAMPLE.read_text(encoding="utf-8"))
    source["bonds"][1].update(change)
    with pytest.raises(InputError, match=f"bond 2: .*{message}"):
        parse_portfolio(source)


def test_json_decimal_tokens_preserve_digits(tmp_path):
    path = tmp_path / "terms.json"
    sample = SAMPLE.read_text(encoding="utf-8")
    path.write_text(sample.replace('"0.075"', "0.075000000000000000000001"), encoding="utf-8")
    assert load_portfolio(path).requests[1][1].annual_yield == Decimal("0.075000000000000000000001")


@pytest.mark.parametrize(("source", "message"), [
    ('{"bonds": [], "bonds": []}', "duplicate JSON key"),
    ('{"value":NaN}', "valid JSON number"),
    ('{"value":Infinity}', "valid JSON number"),
    ('{"bonds":', "Expecting value"),
])
def test_cli_rejects_malformed_or_ambiguous_json(tmp_path, capsys, source, message):
    path = tmp_path / "bad.json"
    path.write_text(source, encoding="utf-8")
    assert main([str(path)]) == 2
    captured = capsys.readouterr()
    assert message in captured.err
    assert not captured.out


def test_duplicate_ids_rejected():
    source = json.loads(SAMPLE.read_text(encoding="utf-8"))
    source["bonds"].append(source["bonds"][0])
    with pytest.raises(InputError, match="duplicate bond id"):
        parse_portfolio(source)


@pytest.mark.parametrize("value", ["1_000", " 5", "NaN", "1e-25", "1.0000000000000000000000001"])
def test_invalid_decimal_text_or_scale(value):
    with pytest.raises(InputError, match="number"):
        decimal_value(value, "number")


def test_decimal_trailing_zeroes_do_not_count_toward_scale():
    assert decimal_value("0.01000000000000000000000000000", "number") == Decimal("0.01")


def test_summary_uses_bounded_scientific_notation_for_extreme_prices(tmp_path, capsys):
    source = json.loads(SAMPLE.read_text(encoding="utf-8"))
    zero = source["bonds"][0]
    zero["maturity_date"] = "2100-02-28"
    zero["market"] = {"settlement_date": "2026-02-27", "yield": "-0.999999999999999999999999"}
    source["bonds"] = [zero]
    path = tmp_path / "extreme.json"
    path.write_text(json.dumps(source), encoding="utf-8")
    assert main([str(path), "--format", "summary"]) == 0
    report = capsys.readouterr().out
    assert "SYN-ZERO-NEG" in report and "e+" in report
    assert len(report) < 500
