# Independent technical audit

Verified on Windows 11 with an Intel Core i7-1360P, 16 logical CPUs, CPython 3.12.11 and NumPy 2.2.6. The sample and benchmark portfolios are synthetic.

## Findings and corrections

| Finding | Evidence and resolution |
| --- | --- |
| Decimal overflowed before forming a representable present value. | A zero coupon spanning 41,667 months at a monthly base of $10^{-24}$ had an exact price of $10^{999984}$. The prior engine raised Decimal overflow on the unscaled discount factor. At the other end of the range, a 45,457-month case has an exactly representable subnormal price of $10^{-1000030}$. The extreme Decimal path now exponentiates the sum of log cash amount and log discount. |
| NumPy rejected valid prices after discount-factor overflow or underflow. | Two independently computed zero-coupon prices, $10^{288}$ and $10^{-306}$, produced range errors. The vectorized kernel now combines log cash amount and log discount for extreme cells. It retains the direct multiply path for ordinary discounts. |
| Benchmark parity could silently omit rows. | A length mismatch would previously truncate the comparison. Strict iteration now requires the compared arrays and Decimal output to have equal lengths. |
| The base-image tag could resolve to a different image over time. | The Dockerfile now pins the official multi-platform index by SHA-256. The registry payload matched the declared digest, and the pinned requirements resolved to Linux x86-64 wheels for CPython 3.12. [Docker Official Image](https://hub.docker.com/layers/library/python/3.12.11-slim-bookworm/images/sha256-f748a70497298fe1765ca0aca324adffeff0f649e255a369b9e8763077577472?tab=layers) |
| External ChatGPT review flagged possible premature clamping in year 9999. | The roll calculation uses a zero-based year index. Index 9998 maps to year 9999, while index 9999 maps to year 10000. Direct probes and the new forward-grid regression verified dates through December 9999. The source now explains the indexing. |

## Financial checks

| Area | Independent check |
| --- | --- |
| Five day counts | ACT/360 and ACT/365F use actual days and fixed denominators. ACT/ACT ISDA divides each year's included days by that year's length. Calendar fixtures cover 1900, 2000 and an interval spanning both year boundaries of 2000. The US implementation selects the 30U/360 EOM variant. The European convention caps days at 30 while retaining February's actual day number. Checks include leap-day and non-leap February endpoints, reversed intervals and zero discount time across the 30th and 31st. |
| Schedule, coupon and accrual | The contractual coupon is opening principal × annual coupon rate × contractual year fraction. The fixture specifies 71-, 184- and 45-day periods, principal of 1,000 amortizing by 250, 250 and 500, and coupons of 14.20, 27.60 and 4.50. Its August 31 installment moves to September 3. Settlement before that payment retains the installment and accrues on the new contractual balance. Settlement on the payment date excludes it. Existing checks cover early modified-following payments, month-end roll recovery, invalid stub grids and principal conservation. |
| Price and YTM | For annual yield $y$, frequency $m$, and discount exponent $n_i=m\,\alpha(s,p_i)$, multiply each cash flow by $(1+y/m)^{-n_i}$. Clean price subtracts contractual accrual. An 85-digit, hand-specified cash-flow price checks both kernels and YTM independently of their shared preparation. Other oracles cover a 1,440-coupon negative-yield geometric series, a one-day quote implying a yield of order $10^{17520}$, and 120 closed-form combinations of frequency, tenor and discount base. Any future cash flow with zero discount time contributes to the price floor. A unique inverse requires a price above that floor and at least one positive discount time. |
| Yield risk | Writing $V_i$ for each present value and $b=1+y/m$, differentiation gives $P'=-\sum n_i V_i/(mb)$ and $P''=\sum n_i(n_i+1)V_i/(mb)^2$. Macaulay is the present-value-weighted mean payment time, modified duration is $-P'/P$, convexity is $P''/P$, and local DV01 is $-10^{-4}P'$. Central differences of the independent price validate slope, modified duration, convexity and DV01. |
| Demand elasticity | Independently computed percentage changes use midpoint quantity and midpoint price. Their signed ratio is unchanged when the observations are swapped. Yield derivatives use promised cash flows and the yield, while demand elasticity uses observed price and quantity. |

Definitions cross-checked against [Strata day counts](https://strata.opengamma.io/day_counts/), [fixed-income valuation and duration](https://www.actuarialarchive.com/securitiesValuation/bonds.html) and [OpenStax midpoint elasticity](https://openstax.org/books/principles-economics-3e/pages/5-1-price-elasticity-of-demand-and-price-elasticity-of-supply).

## Official PDF review

| PDF section | Audit outcome |
| --- | --- |
| Page 1 selection philosophy, Problem 1 and bonus track | The engine addresses market inputs, terms, day-count fractions, cash-flow schedules and demand elasticity. The other problem tracks and trading bonus are outside Problem 1. The defense guide explains algorithm choices and limitations. |
| Pages 1–2 submission protocol and freeze | The official route is the campus coordinator, with candidate name and roll, problem identifier, reviewer-accessible repository URL and a frozen commit SHA. The PDF lists Sunday 5:00 PM IST. This candidate's submission deadline is 2:00 PM IST. The SHA is verified after publication and provided separately to the coordinator. |
| Page 2 repository architecture | README, SUBMISSION, Dockerfile, modular `src/` and automated `tests/` are present. |
| Page 2 technical mandates | The clean sample build and run used one Make invocation. Requirements have exact version pins and the base image has a verified digest. Unit, invariant and adversarial tests exercise generalized inputs, including a fixture unavailable to either engine as a source of expected prices. Container execution remains unverified. |
| Page 3 write-up | The required header and eight sections are present. The AI audit identifies the tools, a calendar overflow and the two-kernel discount defect, with diagnoses, corrections and regressions. [SUBMISSION.md](SUBMISSION.md) |
| Page 4 evaluation pillars | Correctness has independent mathematical oracles, engineering has a reproducible run path and tests, performance has raw measurements and stated scope, and the defense guide discusses assumptions and alternatives. |

## Verification results

| Check | Status | Evidence |
| --- | --- | --- |
| Automated suite | PASS | The final lightweight check ran 100 tests in 5.69 s, with 0 failures and 0 skips. |
| Fresh one-command workflow | PASS | GNU Make 4.4.1 ran the sample in 78.145 s, including venv creation, dependency installation and `pip check`. The command set `PYTHON` to the workspace-local Python 3.12.11 executable and used a fresh `VENV`. |
| Sample CLI | PASS | Both engines ran successfully on all four term sheets in the final check. |
| Benchmarks | PASS | 1,000 and 10,000 bonds with 11 timed repetitions. At 10,000 the p50 speedups were 375.12× prepared and 2.75× including preparation and packing. Maximum dirty-price deviation was 4.67e-13 currency units. |
| Submission word limit | PASS | 684 whitespace-delimited words and 687 lexical words before filling candidate details. An example filled header gave 687 and 693, respectively. The publication commands check the actual filled report before staging. |
| Publication hygiene | PASS | Git confirmed exclusions for 32 archive, environment, tool, cache, credential and local-artifact paths. All 28 intended release files passed the staged whitespace check in an isolated Git index. |
| Container runtime | UNVERIFIED | The Docker CLI was unavailable and WSL was unusable on the audit host. The registry digest and Linux x86-64 wheel availability checks succeeded. |
| Coordinator handoff | PENDING | The candidate information and repository URL are in SUBMISSION.md. The handoff supplies the verified frozen SHA after publication. |

The benchmark uses identical synthetic inputs and compares equivalent clean, dirty and accrued outputs. Prepared pricing excludes schedule and pack costs. Valuation end to end includes those costs for the appropriate engine and excludes JSON, YTM and risk. Timing phases rotate across repetitions to reduce drift. The two workloads cycle the same 997 scenarios. With 11 samples per phase, p99 describes the sampled tail, and the benchmark does not establish production latency. Kernel parity is a precision check. The independent tests separately verify the financial model. [Raw benchmark measurements](benchmarks/results.json)

## Remaining evaluator risks

- Prices depend on the selected day-count variant, settlement entitlement and coupon convention. A market that uses fixed regular coupon amounts, an ex-coupon window or a different quoted-yield method can give different results. The README makes the implemented conventions explicit.
- Extremely large implied yields or present values may exceed float64. Subtracting accrued interest from dirty price can lose significant digits when the clean price is much smaller than either input. Decimal extends the useful range, with finite precision at its own boundary.
- The synthetic benchmark samples portfolio valuation and repeated repricing. Its speedups depend on cash-flow mix, workload size and hardware. Calendar data and a production workload are needed for a deployment assessment.
