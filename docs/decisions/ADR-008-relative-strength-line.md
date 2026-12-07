# ADR-008: Relative strength line uses weekly closes, a 52-week maximum and a log-per-week slope

## Context

Spec section 8.3 requires, for each benchmark (SPY, sector ETF, industry ETF
if present), the relative strength (RS) line `Stock / ETF` to be within 10% of
its 52-week maximum (within 5% is a bonus) and the regression slope of
`log(Stock / ETF)` over the base to be non-negative. Open questions Q3 (scale
and tolerance of "non-negative") and Q4 (how the distance to the maximum is
measured). The function (`src/screener/features/relative_strength_line.py`,
task #36) must give the same result for the same input.

## Decision

- Values are weekly closes of both stock and ETF (split-adjusted, no
  dividends, same mode for both, as in ADR-007). Extremes (highs and lows) are
  not used. Resampling daily bars to weekly is #144.
- The 52-week window is the last 52 weekly values including the decision week.
  `ratio[w] = stock_close[w] / etf_close[w]`.
- Distance: `distance = 1 - ratio[t] / max(ratio over window)`, a fraction
  (0.10 = 10%). It is computed as `(max - ratio[t]) / max`, which is the same
  number but exact at round values. `distance <= 0.10` passes, exactly 0.10
  passes, no epsilon. `distance <= 0.05` sets `bonus`, exactly 0.05 sets it.
- Slope: OLS slope of `log(ratio)` on the week index `0..n-1` over the base
  window, in log units per week. `slope >= -tolerance` passes. The tolerance is
  the named constant `SLOPE_TOLERANCE = 0.0`, a parameter. A short dip inside
  the base is allowed when the overall slope is not negative.
- The base window is passed in by the caller as a number of weekly rows
  (`base_weeks`, 13 to 52) ending at the decision week. Choosing the base is
  #42, freezing its boundaries is #43.
- `passed` per benchmark needs both `distance_ok` and `slope_ok`. Overall
  `passed` needs every available benchmark to pass. SPY and sector ETF are
  mandatory: not supplied means `unavailable` and `passed` False. The industry
  ETF is optional: not supplied means `unavailable`, left out of the pass test.
- Fewer than 52 weekly values, `base_weeks` outside 13..52 or larger than the
  series, or a NaN, infinite, zero or negative close (stock or ETF) at any week
  of the 52-week window gives status `invalid` and `passed` False. A bad value
  older than both windows is ignored. An invalid stock gives `passed` False and
  `None` numbers for every benchmark; every supplied benchmark gets status
  `invalid`, a not-supplied one stays `unavailable` (the status says whether
  the ETF was supplied), so no benchmark is `ok` while the stock is invalid.
  Nothing is filled or interpolated.
- Inputs are 1-D arrays on one shared weekly calendar, of equal length;
  otherwise `ValueError`. The function does not realign dates.
- Distance and slope are returned for scoring (#44).

## Alternatives

- Daily values: noisier and the base is defined on weekly bars; weekly is
  consistent with the rest of the base features. Comparison on real data is #145.
- Extremes (weekly high of stock over low of ETF): mixes different days, not a
  real ratio. Closes of both are a ratio that existed.
- Slope normalized by the mean or in percent per year: harder to read and the
  zero threshold does not depend on the scale anyway.
- Positive tolerance: loosens a spec rule without evidence; kept as a tunable
  for #145 and #60.
- Epsilon on the thresholds: hides ties; rejected as in ADR-007.

## Consequences

- Stocks with fewer than 52 weekly values (recent IPOs) never pass.
- Result keeps distance and slope per benchmark so a fail is explainable.
- Slope tolerance 0 means any negative slope fails, even a tiny one.
- Pure function, one ticker per call (1-D only).

## Status

`accepted`
