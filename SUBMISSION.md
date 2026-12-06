# High-Precision Bond Pricing Engine

Problem Number & Title: Problem 1 — High-Precision Bond Pricing Engine

Candidate Name: Dhivya Dharshini V C

Institution & Roll Identifier: Vellore Institute of Technology , Vellore | 23BCB0045

GitHub Repository Link: https://github.com/Dhivya2111/yubi-challenge-problem-1

Target Commit Hash: [TO BE VERIFIED]

## 1. Problem Definition

Value zero-coupon, fixed-rate bullet and amortizing bonds under explicit contract, calendar and settlement rules. Produce reproducible prices, implied yields and analytical risk from term sheets and market inputs. Estimate demand elasticity from price–quantity observations when supplied.

## 2. Solution Approach with Use Case

1. Supply a term sheet, settlement date and market yield or observed price.
2. Generate contractual accrual periods, adjust payment dates and determine future buyer cash flows. In the synthetic amortizing example, a March 31 settlement includes principal and coupon paid April 1 after a synthetic holiday.
3. Inspect Decimal prices and risk, or reuse prepared schedules for NumPy pricing of a portfolio across yield vectors. Decimal is the reference for quote inversion and sensitive numeric cases.

## 3. User Interface Design

`make run` installs pinned dependencies and values four synthetic term sheets. The CLI returns JSON by default and can show a compact summary or a cash-flow trace. Full-position monetary amounts use face-value currency units. JSON preserves Decimal values as strings and labels the source of each valuation yield.

## 4. System Architecture & Technical Approach

Validate → schedule → immutable settlement snapshot → price and risk. Contractual day-count fractions drive coupon accrual. Adjusted payment dates determine entitlement and discount times. The engine sums each payment discounted by the nominal yield compounded at the term-sheet frequency. The first two analytical price derivatives give duration, slope, convexity and DV01.

The Decimal context uses 50 digits. The YTM solver uses the log discount base and bounds its root with per-flow price inequalities. Newton iterates within the bracket and falls back to bisection. The batch engine buckets by cash-flow count and uses NumPy discounting and reductions. Midpoint demand elasticity uses two supplied price–quantity observations.

## 5. Invariants, Concurrency & Edge Conditions

Principal repayments conserve face value. Dirty equals clean plus accrued within the reference arithmetic. Accrual resets at contractual coupon boundaries and payment on settlement is excluded. Strictly positive-time cash flows make price decrease with yield. A zero-time future payment creates an undiscounted price floor. The suite covers par and zero-coupon examples, leap years, stubs, holiday rolls, negative yields, unattainable quotes and finite-difference risk. Prepared snapshots can be shared across concurrent calls. Discount scratch, outputs and Decimal contexts are per-call.

## 6. Empirical Benchmarks & Performance Metrics

Measured on Intel i7-1360P (16 logical CPUs), Windows 11 build 26300, Python 3.12.11 and NumPy 2.2.6. Matching portfolios cycle 997 synthetic scenarios with 2–8 year terms. Each phase used 2 warmups and 11 rotating repeats, excluding JSON, risk and YTM. NumPy prepared pricing was 325.23× faster at 1,000 bonds and 375.12× at 10,000. At 10,000 it measured 10.89 ms p50, 17.54 ms p99 and 918,206 bonds/s. Including schedule preparation and packing, the speedup was 2.75×. Maximum dirty-price deviation was 4.67e-13 currency units and 3.29e-16 relative.

## 7. Trade-Off Analysis & Scalability Limits

At 10,000 bonds, schedule preparation and packing used median shares of 67.0% and 31.1% of NumPy end-to-end latency. Reuse contractual schedules by term sheet and calendar version. Cache packed arrays by settlement snapshot for repeated yields. For unique portfolios, stream bounded tenor buckets and parallelize schedule preparation once profiling justifies process overhead. Float64 uses compact arrays for pricing. Decimal supports inversion and a wider numeric range.

## 8. AI Assistance Audit Log

ChatGPT supported planning and Codex (GPT-6) implemented and tested the engine. The plan conflated demand elasticity with yield sensitivity. The implementation calculates midpoint elasticity from separate observations.

Exact-power regressions exposed overflow or underflow of standalone discount factors despite representable prices. Both kernels now combine the log cash amount and discount exponent at the numeric boundary.

An external ChatGPT review reported 78 passing tests, a successful sample run and a 748-word write-up. It flagged a possible year-9999 roll defect. The internal year index is zero-based, so year 9999 is valid. A new regression verifies coupon dates through December 9999.
