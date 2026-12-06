# Yubi Problem 1 — High-Precision Bond Pricing Engine

Value zero-coupon, fixed-rate bullet and amortizing bonds from JSON term sheets. The Decimal engine computes prices, implied yield to maturity (YTM) and analytical yield risk. The NumPy engine reprices portfolios in float64 using the same cash flows. Demand elasticity is available when a market input supplies price and quantity observations. The bundled portfolio and benchmark data are synthetic.

## Run

From the repository root with GNU Make and Python 3.12 available:

```sh
make run
```

On Windows with Python 3.12 registered with the Python Launcher:

```powershell
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
& .\.venv\Scripts\python.exe -m src.main sample_data/portfolio.json --format summary
```

For a preselected interpreter, set `PYTHON` in Make or invoke that interpreter directly to create the virtual environment. All operations below run from the repository root. On Windows, replace `.venv/bin/python` with `& .\.venv\Scripts\python.exe`.

```sh
.venv/bin/python -m src.main sample_data/portfolio.json --show-cash-flows
.venv/bin/python -m src.main sample_data/portfolio.json --engine numpy
.venv/bin/python -m pytest -p no:cacheprovider
.venv/bin/python -m benchmarks.run --output benchmarks/results.json
```

Docker pins the `python:3.12.11-slim-bookworm` image index by digest, uses a non-root process and installs the exact package versions in [requirements.txt](requirements.txt). The audit verified the public registry digest and Linux x86-64 wheel availability. Container execution remains unverified on the Windows host.

```powershell
docker build -t yubi-bonds .
docker run --rm yubi-bonds
docker run --rm -e HYPOTHESIS_STORAGE_DIRECTORY=/tmp/hypothesis yubi-bonds python -m pytest -p no:cacheprovider
```

**Measured on this workspace** — a fresh `make run` took 78.145 s, including venv creation, installation and dependency checks. The command used the Windows `PYTHON` override for the workspace-local interpreter.

## JSON interface

Supply `market_data_kind` as `synthetic` or `user_supplied`. The value is echoed in the output. Each entry has a unique `id`, a `bond_type`, and one `market` object. Decimal inputs can be JSON numbers or decimal strings with at most 24 fractional places and magnitude up to 10²⁴. Rates are annual fractions and dates use `YYYY-MM-DD`. Prices are for the entire face-value position in its own currency.

```json
{
  "market_data_kind": "synthetic",
  "bonds": [
    {
      "id": "ZERO-1Y",
      "bond_type": "zero_coupon",
      "face_value": "1000",
      "issue_date": "2025-01-01",
      "maturity_date": "2026-01-01",
      "frequency": 1,
      "day_count": "ACT/365F",
      "market": {
        "settlement_date": "2025-01-01",
        "yield": "0",
        "demand_observations": [
          {"price": "90", "quantity": "120"},
          {"price": "110", "quantity": "80"}
        ]
      }
    }
  ]
}
```

Selected fields from the JSON result:

```json
{
  "id": "ZERO-1Y",
  "valuation_yield": "0",
  "yield_source": "market_yield",
  "implied_ytm": null,
  "dirty_price": "1000",
  "clean_price": "1000",
  "accrued_interest": "0",
  "macaulay_duration_years": "1",
  "modified_duration_years": "1",
  "demand_arc_elasticity": "-2"
}
```

| Field | Accepted values and behavior |
| --- | --- |
| `bond_type` | `zero_coupon`, `fixed_rate_bullet`, `amortizing` |
| `coupon_rate` | Defaults to zero for zero-coupon bonds. Supply a positive fixed rate for coupon-bearing bonds. |
| `frequency` | `1`, `2`, `4` or `12`. Sets nominal yield compounding for all structures and coupon spacing where applicable. |
| `day_count` | `30/360 US`, `30/360 European`, `ACT/360`, `ACT/365F`, `ACT/ACT ISDA` |
| `business_day`, `holidays` | `unadjusted` by default, `following` or `modified_following`. Provide optional holiday dates. Business days exclude Saturday and Sunday and the supplied dates. |
| `end_of_month` | Optional Boolean. For a coupon-bearing bond, `true` requires a month-end roll anchor. |
| `first_coupon_date`, `penultimate_coupon_date` | Optional explicit interior boundaries for short or long stubs. Two supplied dates must align on one regular grid, with equality allowed for two periods. |
| `amortization` | For amortizing bonds, provide at least one pre-maturity `{"date": "...", "principal": "..."}` entry on a contractual coupon date. Maturity repays remaining principal automatically. An explicit maturity entry must equal the balance. |
| `market.settlement_date` | On or after issue and before at least one positive adjusted payment. |
| `market.yield`, `observed_clean_price`, `observed_dirty_price` | Supply a market yield or one observed price, or both a yield and one price. A supplied yield drives valuation. An observed price also produces an independent `implied_ytm`. A clean quote may be negative if its inferred dirty quote is positive and attainable. |
| `market.demand_observations` | Optional pair of observations with distinct positive prices, nonnegative quantities and a positive total quantity. Use a consistent price and quantity basis across the pair. |

Decimal outputs are strings to preserve precision. NumPy price fields are JSON numbers. Prices, accrued interest and DV01 use currency units. Yields and elasticity are fractions, with yield displayed as a percentage in the summary. The Decimal engine also reports solver diagnostics and duration, convexity and yield slope. `--show-cash-flows` emits positive, payment-eligible flows with contractual and adjusted dates. Invalid input exits with status 2 and writes an error to stderr.

## Valuation conventions

1. Validate term-sheet and market fields before calculating. Build the regular coupon grid backward from maturity or the explicit penultimate date. An explicit first coupon instead anchors a forward grid. Generate each roll directly from its anchor so a February clamp cannot change later dates.
2. Use contractual dates for coupon accrual. Discount and determine buyer entitlement using adjusted payment dates. Following moves to the next business day. Modified following moves backward if following would cross into the next month. A payment on settlement day belongs to the seller.
3. For opening principal $B_i$, annual coupon $r$, contractual boundaries $a_i,b_i$, and principal repayment $R_i$, the cash flow is $C_i=B_i r\,\alpha(a_i,b_i)+R_i$. Pay any amortization after calculating that period's coupon on opening principal. Actual day counts include the start and exclude the end. ACT/ACT ISDA allocates days to their calendar years. The `30/360 US` label selects Strata's `30U/360 EOM` variant, with February adjustments independent of the schedule roll flag. European 30/360 caps each day at 30 and uses February's actual day number. [Day-count definitions in OpenGamma Strata](https://strata.opengamma.io/day_counts/)
4. Accrued interest is the coupon rate times opening principal times the contractual year fraction elapsed in the current unpaid period, capped at the full period. At a contractual coupon boundary it resets. If a payment is deferred, the previous coupon remains in buyer cash flows until payment while interest accrues in the new period. If a coupon is advanced, it stops accruing once paid. Accrual on a delayed payment date can include days from the new contractual period.
5. For settlement $s$, payment $p_i$, frequency $m$ and nominal annual yield $y$, use $t_i=\alpha(s,p_i)$, $n_i=mt_i$ and $b=1+y/m>0$. Sum $PV_i=C_i b^{-n_i}$ for dirty price $P$. Subtract accrued interest for clean price. A single flat yield discounts all payments, and day-count fractions to payment dates drive the exponents.

Given $S_1=\sum_i n_iPV_i$ and $S_2=\sum_i n_i(n_i+1)PV_i$:

| Output | Formula and units |
| --- | --- |
| Macaulay duration | $S_1/(mP)$, years |
| Modified duration | $S_1/(mbP)$, years under this compounding convention |
| Price sensitivity to yield | $-S_1/(mb)$, currency per 1.00 change in annual yield. Clean and dirty derivatives coincide at fixed settlement. |
| Convexity | $S_2/(P(mb)^2)$, normalized second derivative per annual yield squared |
| DV01 | $-0.0001\,dP/dy$, positive local price gain for a one-basis-point decline in yield |
| Price elasticity of demand | $(Q_2-Q_1)(P_1+P_2)/[(P_2-P_1)(Q_1+Q_2)]$, signed and dimensionless. This is an arc estimate from observations. |

### Execution flow and numerical design

`validation → schedule → prepared cash flows → market quote interpretation → Decimal price/risk or packed NumPy prices → JSON/summary`

- **Decimal reference.** A local, fixed 50-digit half-even context controls arithmetic. Explicit Decimal parsing preserves exact input values. Amounts retain working precision throughout valuation. The human-readable summary rounds for display.
- **Yield inversion.** Convert observed clean to dirty, remove any zero-time cash-flow floor and solve for $x=\ln(1+y/m)$. For the positive-time flows and residual quote $T$, each term supplies a lower bound candidate $\ln(C_i/T)/n_i$ and an upper bound candidate $\ln(NC_i/T)/n_i$, where $N$ is the flow count. The maxima bracket the solution. Newton steps stay inside the active bracket and bisection handles unsafe steps. The solver checks a relative price residual of $10^{-34}$, then reprices the returned yield against $10^{-24}$ of the residual quote to detect loss of precision near the yield boundary. All-zero discount times and targets at or below the floor have no unique finite solution.
- **Batch pricing.** Pack immutable settlement snapshots by cash-flow count rounded up to powers of two. Float64 NumPy arrays perform row-wise discounting and summation while preserving portfolio order. Discount bases near the negative-yield boundary are calculated in Decimal before conversion. Packing is reusable across yield vectors. Pricing uses call-local scratch so concurrent reads can share a packed portfolio.

## Measured performance

Intel Core i7-1360P, 16 logical CPUs, Windows 11 build 26300, Python 3.12.11 and NumPy 2.2.6. Each phase used 2 warmups and 11 timed repetitions. The phase order rotated across repeats.

| Bonds | Scope | Decimal p50 / p99 (ms) | NumPy p50 / p99 (ms) | Decimal bonds/s | NumPy bonds/s | p50 speedup |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | Prepared pricing | 398.28 / 483.08 | 1.22 / 1.90 | 2,511 | 816,593 | 325.23× |
| 1,000 | End to end | 487.68 / 638.09 | 158.14 / 217.12 | 2,051 | 6,323 | 3.08× |
| 10,000 | Prepared pricing | 4085.32 / 11577.14 | 10.89 / 17.54 | 2,448 | 918,206 | 375.12× |
| 10,000 | End to end | 5643.03 / 9841.19 | 2055.39 / 2210.05 | 1,772 | 4,865 | 2.75× |

At 10,000 bonds (141,526 payable cash flows), the maximum absolute Decimal–NumPy differences were 4.67e-13 for dirty price and 4.49e-13 for clean price, in currency units. Maximum relative differences were 3.29e-16 and 3.83e-16, respectively.

Within the 10,000-bond NumPy end-to-end calls, schedule preparation took a median 1380.62 ms (67.0% median share) and packing took 648.43 ms (31.1%). The raw data include stage timings and variation across repetitions.

The timings compare the same synthetic inputs and full-position outputs. Kernel timings use prepared cash flows and prepacked arrays. End-to-end timings include cash-flow preparation and NumPy packing. Both exclude JSON I/O, YTM inversion and risk analytics. The same 997 market and bond scenarios cycle at both workloads. With 11 runs per phase, p99 describes the sampled tail of whole-batch calls. Generalizing it to a latency target requires a longer run and a production workload. See [raw benchmark runs and deviation measurements](benchmarks/results.json).

At 10× scale, the batch path pays for Python schedule generation, Decimal accrual, and conversion/copying of cash-flow arrays on first use. Retain prepared settlement snapshots and packed arrays for repeated market ticks. For one-pass portfolios, stream bounded partitions by settlement and tenor to limit resident memory and profile the scheduling phase before adding parallel workers.

## Model scope

The engine values deterministic, nonnegative promised cash flows with a flat yield. Floating rates, options, default probabilities, ex-coupon windows, currency conversion and market data feeds would require additional contract or market inputs. External price comparisons require agreement on calendar, accrual and yield conventions. Both kernels incorporate the cash amount into the exponent when the standalone discount factor approaches the numeric range limit. NumPy reports prices outside its normal float64 range. Decimal offers a wider range and more precision when dirty and accrued amounts nearly cancel. Extremely small or large results can still reach the limits of the chosen arithmetic.

The [short submission report](SUBMISSION.md) follows the challenge template. The [technical defense guide](DEFENSE.md) covers interview questions and GitHub publication. The [verification report](VERIFICATION.md) records the completed checks.
