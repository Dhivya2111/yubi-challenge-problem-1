"""Benchmark equivalent Decimal and NumPy full-position pricing workloads."""

import argparse
import json
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import numpy as np

from src.batch import BatchPricer, BatchPrices
from src.models import Bond, BondType, BusinessDay, DayCount, PreparedBond, calculation
from src.pricing import Prices, price
from src.schedule import prepare

D = Decimal
SCENARIO_COUNT = 997


def _workload(size: int) -> tuple[tuple[Bond, date, Decimal], ...]:
    """Cycle through heterogeneous synthetic bonds, yields and settlement dates."""
    bases = tuple(DayCount)
    kinds = (BondType.ZERO, BondType.BULLET, BondType.AMORTIZING)
    frequencies = (1, 2, 4, 12)
    inputs = []
    for index in range(size):
        scenario = index % SCENARIO_COUNT
        kind = kinds[scenario % len(kinds)]
        frequency = frequencies[scenario // 3 % len(frequencies)]
        basis = bases[scenario // 12 % len(bases)]
        term = 2 + scenario // 60 % 7
        issue = date(2024, 1, 31)
        maturity = date(issue.year + term, 1, 31)
        settlement = date(2024, 1 + scenario % 11, 15) if scenario % 11 else issue
        face = D(900 + 5 * (scenario % 113))
        coupon = D(0) if kind == BondType.ZERO else D(350 + scenario % 525) / 10000
        amortization = ()
        if kind == BondType.AMORTIZING:
            amortization = ((date(2025, 1, 31), face * D("0.25")),)
        bond = Bond(f"benchmark-{index}", kind, face, issue, maturity, coupon, frequency, basis,
                    BusinessDay.FOLLOWING if scenario % 2 else BusinessDay.UNADJUSTED,
                    frozenset(), kind != BondType.ZERO, None, None, amortization)
        annual_yield = D(-150 + 11 * (scenario % 161)) / 10000
        inputs.append((bond, settlement, annual_yield))
    return tuple(inputs)


NUMPY_END_TO_END = "numpy_end_to_end"
NUMPY_STAGES = ("schedule_preparation", "array_packing", "price_calculation")


def _timing_stats(samples: list[float], size: int) -> dict:
    median = statistics.median(samples)
    p99 = statistics.quantiles(samples, n=100, method="inclusive")[-1]
    return {"p50_ms": median, "p99_ms": p99, "bonds_per_second_at_p50": size * 1000 / median,
            "samples_ms": samples}


def _time(phases: dict[str, Callable[[], object]], size: int,
          warmups: int, repeats: int) -> tuple[dict, dict]:
    names = tuple(phases)
    samples = {name: [] for name in names}
    stages = {stage: [] for stage in NUMPY_STAGES}
    for repeat in range(warmups + repeats):
        offset = repeat % len(names)
        for name in names[offset:] + names[:offset]:
            start = time.perf_counter_ns()
            result = phases[name]()
            elapsed_ms = (time.perf_counter_ns() - start) / 1e6
            if repeat >= warmups:
                samples[name].append(elapsed_ms)
                if name == NUMPY_END_TO_END:
                    _, stage_times = result
                    for stage, stage_ms in zip(NUMPY_STAGES, stage_times):
                        stages[stage].append(stage_ms)
            del result
    timing = {name: _timing_stats(values, size) for name, values in samples.items()}
    breakdown = {}
    for stage, values in stages.items():
        fractions = [part / total for part, total in zip(values, samples[NUMPY_END_TO_END])]
        breakdown[stage] = {**_timing_stats(values, size),
                            "median_fraction_of_total": statistics.median(fractions)}
    return timing, breakdown


def _parity(reference: tuple[Prices, ...], fast: BatchPrices) -> dict:
    metrics = {}
    with calculation():
        for field in ("dirty_price", "clean_price", "accrued_interest"):
            absolute = Decimal(0)
            relative = Decimal(0)
            relative_count = 0
            for exact, approx in zip(reference, getattr(fast, field), strict=True):
                amount = getattr(exact, field)
                deviation = abs(amount - Decimal.from_float(float(approx)))
                absolute = max(absolute, deviation)
                if abs(amount) >= D("0.01"):
                    relative = max(relative, deviation / abs(amount))
                    relative_count += 1
            metrics[field] = {"max_absolute_currency_units": float(absolute),
                              "max_relative": float(relative) if relative_count else None,
                              "relative_rows": relative_count}
    return metrics


def _measure(size: int, warmups: int, repeats: int) -> dict:
    inputs = _workload(size)
    annual_yields = tuple(annual_yield for _, _, annual_yield in inputs)

    def prepare_all():
        return tuple(prepare(bond, date_) for bond, date_, _ in inputs)

    prepared = prepare_all()
    packed = BatchPricer.pack(prepared)

    def decimal_kernel(bonds: tuple[PreparedBond, ...] = prepared):
        return tuple(price(bond, annual) for bond, annual in zip(bonds, annual_yields))

    def numpy_kernel():
        return packed.price(annual_yields)

    def decimal_end_to_end():
        return decimal_kernel(prepare_all())

    def numpy_end_to_end():
        start = time.perf_counter_ns()
        snapshot = prepare_all()
        scheduled = time.perf_counter_ns()
        portfolio = BatchPricer.pack(snapshot)
        packed_at = time.perf_counter_ns()
        prices = portfolio.price(annual_yields)
        priced_at = time.perf_counter_ns()
        stages_ms = ((scheduled - start) / 1e6, (packed_at - scheduled) / 1e6,
                     (priced_at - packed_at) / 1e6)
        return prices, stages_ms

    timing, breakdown = _time({
        "decimal_kernel": decimal_kernel,
        "numpy_kernel": numpy_kernel,
        "decimal_end_to_end": decimal_end_to_end,
        NUMPY_END_TO_END: numpy_end_to_end,
    }, size, warmups, repeats)
    speedup = {
        stage: timing[f"decimal_{stage}"]["p50_ms"] / timing[f"numpy_{stage}"]["p50_ms"]
        for stage in ("kernel", "end_to_end")
    }
    return {"bonds": size, "eligible_cash_flows": sum(len(bond.amounts) for bond in prepared),
            "timing": timing, "numpy_end_to_end_breakdown": breakdown,
            "numpy_p50_speedup": speedup,
            "parity": _parity(decimal_kernel(), numpy_kernel())}


def _cpu_name() -> str:
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    elif Path("/proc/cpuinfo").is_file():
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or platform.machine()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=(1_000, 10_000))
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=11)
    parser.add_argument("--output", type=Path, help="write JSON measurements to this path")
    args = parser.parse_args()
    if min(args.sizes) < 1 or args.warmups < 1 or args.repeats < 2:
        parser.error("use positive sizes, at least one warmup and at least two repeats")

    workloads = []
    measured_at = datetime.now().astimezone().isoformat(timespec="seconds")
    for size in args.sizes:
        print(f"Measuring {size:,} bonds", file=sys.stderr, flush=True)
        workloads.append(_measure(size, args.warmups, args.repeats))

    report = {
        "measured_at": measured_at,
        "environment": {"cpu": _cpu_name(), "logical_cpus": os.cpu_count(),
                        "os": platform.platform(), "python": platform.python_version(),
                        "numpy": np.__version__},
        "method": {"data": "deterministic synthetic mixed portfolio",
                   "scenario_cycle": SCENARIO_COUNT, "warmups_per_phase": args.warmups,
                   "timed_repeats_per_phase": args.repeats, "timer": "perf_counter_ns",
                   "phase_order": "interleaved with rotation on each repetition",
                   "stage_breakdown": "timestamps within the NumPy end-to-end call",
                   "p99": "inclusive linear percentile of sample batch latencies",
                   "kernel": "prepared full-position dirty, clean and accrued amounts",
                   "end_to_end": "schedule and settlement preparation through price return",
                   "excluded": "JSON I/O, YTM inversion and risk analytics",
                   "relative_error_min_abs_price": 0.01},
        "workloads": workloads,
    }
    output = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
        print(f"Saved {args.output}")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
