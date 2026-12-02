# ADR-007: Benchmark outperformance uses 126 and 252 sessions and a strict greater-than rule

## Context

The spec requires the stock to beat every available benchmark (SPY, sector ETF,
optional industry ETF) over 6 and 12 months. The function
(`src/screener/features/benchmark_outperformance.py`, task #35) must give the
same result for the same input, so "month", the return formula, the tie rule
and the handling of missing benchmarks must be fixed.

## Decision

- Horizons are counted in trading sessions: 6 months = 126, 12 months = 252
  (21 sessions per month). Both are parameters with these defaults.
- `ret[N] = close[t] / close[t-N] - 1`, `t` = last completed daily close.
  Stock and benchmarks use the same adjustment mode: split-adjusted, no
  dividends, `Adj Close` never used (total return is issue #142).
- `margin[N] = stock_ret[N] - benchmark_ret[N]`. A horizon passes when every
  available benchmark has `margin > 0`, strictly; a margin of exactly 0 fails.
  `passed` needs both horizons.
- SPY and sector ETF are mandatory: not supplied means status `unavailable`
  and `passed` False. The industry ETF is optional: not supplied means
  `unavailable`, left out of the pass test, no failure.
- A supplied benchmark with fewer than 253 sessions, or NaN, infinite or
  non-positive close at `t` or `t-N`, has status `invalid` and `passed` is
  False. An unusable stock gives `passed` False and `None` returns and margins.
  Nothing is filled or interpolated.
- All series are 1-D on the same session calendar and of equal length;
  otherwise `ValueError`.

## Alternatives

- Calendar months (dates): depend on holidays and weekday, need a calendar
  lookup; sessions are exact and testable.
- `>=` instead of `>`: a tie is not outperformance; rejected.
- Treat a missing mandatory benchmark as pass: unknown must never pass.
- Skip an invalid benchmark like an unavailable one: would let corrupt data
  loosen the filter; rejected.
- Adjusted close with dividends: out of scope, issue #142.

## Consequences

- Short-history stocks (under 253 sessions, for example recent IPOs) never
  pass this filter.
- Result keeps per-benchmark status, returns and margins so a fail is
  explainable and margins can feed scoring (#44).
- The 21 sessions per month is an approximation (a year has 252 sessions by
  convention); it is a tunable parameter for #60.

## Status

`accepted`
