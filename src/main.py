"""Command-line and application entry points for term-sheet valuation."""

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, DecimalException
from pathlib import Path

from .elasticity import demand_elasticity
from .models import InputError, Market, Portfolio, PreparedBond, calculation
from .pricing import price_and_risk
from .schedule import prepare
from .validation import load_portfolio
from .yield_solver import YieldResult, YieldSolveError, solve_yield


@dataclass(frozen=True, slots=True)
class _MarketView:
    valuation_yield: Decimal
    yield_source: str
    observed_dirty_price: Decimal | None
    observed_clean_price: Decimal | None
    implied: YieldResult | None
    elasticity: Decimal | None


def _interpret_market(prepared: PreparedBond, market: Market) -> _MarketView:
    clean, dirty = market.observed_clean_price, market.observed_dirty_price
    with calculation():
        if clean is not None:
            dirty = clean + prepared.accrued_interest
        elif dirty is not None:
            clean = dirty - prepared.accrued_interest

    implied = solve_yield(prepared, dirty) if dirty is not None else None
    elasticity = demand_elasticity(*market.demand_observations) if market.demand_observations else None
    if market.annual_yield is not None:
        annual_yield, source = market.annual_yield, "market_yield"
    elif implied is not None:
        annual_yield, source = implied.annual_yield, "observed_price"
    else:
        raise InputError("market needs a yield or an observed price")
    return _MarketView(annual_yield, source, dirty, clean, implied, elasticity)


def evaluate(portfolio: Portfolio, *, engine: str = "decimal",
             show_cash_flows: bool = False) -> dict:
    if engine not in ("decimal", "numpy"):
        raise InputError(f"unknown pricing engine {engine!r}")

    prepared_bonds = []
    market_views = []
    rows = []
    for bond, market in portfolio.requests:
        try:
            prepared = prepare(bond, market.settlement_date)
            view = _interpret_market(prepared, market)
            row = {
                "id": bond.id,
                "bond_type": bond.bond_type,
                "settlement_date": prepared.settlement_date.isoformat(),
                "compounds_per_year": bond.frequency,
                "valuation_yield": view.valuation_yield,
                "yield_source": view.yield_source,
                "observed_clean_price": view.observed_clean_price,
                "observed_dirty_price": view.observed_dirty_price,
                "implied_ytm": view.implied.annual_yield if view.implied else None,
                "yield_solver": asdict(view.implied) if view.implied else None,
                "demand_arc_elasticity": view.elasticity,
            }
            if engine == "decimal":
                prices, risk = price_and_risk(prepared, view.valuation_yield)
                row.update(asdict(prices))
                row.update(asdict(risk))
            if show_cash_flows:
                row["payable_cash_flows"] = [
                    {**asdict(flow), "discount_periods": period}
                    for flow, period in zip(prepared.cash_flows, prepared.periods)
                ]
        except (InputError, YieldSolveError) as exc:
            raise InputError(f"bond {bond.id!r}: {exc}") from exc
        except DecimalException as exc:
            raise InputError(f"bond {bond.id!r}: valuation exceeds the supported Decimal range") from exc
        rows.append(row)
        prepared_bonds.append(prepared)
        market_views.append(view)

    if engine == "numpy":
        from .batch import BatchPricer

        prices = BatchPricer.pack(prepared_bonds).price([view.valuation_yield for view in market_views])
        for row, dirty, clean, accrued in zip(rows, prices.dirty_price, prices.clean_price,
                                             prices.accrued_interest):
            row.update(dirty_price=float(dirty), clean_price=float(clean), accrued_interest=float(accrued))

    return {"market_data_kind": portfolio.market_data_kind, "engine": engine, "bonds": rows}


def _encode(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"cannot encode {type(value).__name__}")


def _display(value: Decimal | float, places: int) -> str:
    if abs(value) >= 1_000_000_000:
        return f"{value:.{places}e}"
    return f"{value:.{places}f}"


def _summary(report: dict) -> str:
    lines = [f"Bond valuation | {report['engine']} | {report['market_data_kind']} market inputs",
             f"{'Bond':<25} {'Clean':>14} {'Dirty':>14} {'Accrued':>12} {'Yield %':>12} {'DV01':>12}  {'Elasticity':>10}"]
    for row in report["bonds"]:
        dv01 = _display(row["dv01"], 6) if "dv01" in row else "-"
        elasticity = row["demand_arc_elasticity"]
        elasticity_text = _display(elasticity, 4) if elasticity is not None else "-"
        with calculation():
            percent_yield = row["valuation_yield"] * 100
        lines.append(
            f"{row['id']:<25} {_display(row['clean_price'], 6):>14}"
            f" {_display(row['dirty_price'], 6):>14} {_display(row['accrued_interest'], 6):>12}"
            f" {_display(percent_yield, 6):>12} {dv01:>12}  {elasticity_text:>10}"
        )
        if row["yield_source"] == "market_yield" and row["implied_ytm"] is not None:
            with calculation():
                implied_percent = row["implied_ytm"] * 100
            lines.append(f"  Observed-price YTM {_display(implied_percent, 6)}%")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Value fixed-cash-flow bonds from a JSON portfolio.")
    parser.add_argument("term_sheet", type=Path, help="JSON file containing term sheets and market inputs")
    parser.add_argument("--engine", choices=("decimal", "numpy"), default="decimal",
                        help="Decimal prices and risk or NumPy batch prices")
    parser.add_argument("--format", choices=("json", "summary"), default="json",
                        help="select machine-readable output or a rounded summary")
    parser.add_argument("--show-cash-flows", action="store_true", help="include eligible flows in JSON")
    args = parser.parse_args(argv)
    if args.show_cash_flows and args.format != "json":
        parser.error("--show-cash-flows requires --format json")

    try:
        report = evaluate(load_portfolio(args.term_sheet), engine=args.engine,
                          show_cash_flows=args.show_cash_flows)
        if args.format == "json":
            print(json.dumps(report, default=_encode, indent=2, allow_nan=False))
        else:
            print(_summary(report))
    except (OSError, UnicodeError, ValueError, DecimalException, RecursionError) as exc:
        print(f"valuation error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
