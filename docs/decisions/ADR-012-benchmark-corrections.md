# ADR-012: Benchmark corrections start at a 7.5% close drop and end at the first confirmed swing low

## Context

The spec (section 11, open question 11) requires that during a benchmark
correction the stock fell at most 0.8 times as much as the benchmark. The
function (`src/screener/features/benchmark_corrections.py`, task #41) must give
one deterministic answer for: where a correction starts and ends, several
corrections in one window, overlap, and a swing low that is only confirmed two
weeks after the actual low. Weekly data and the swing points of ADR-005's
detector (`swing_points.py`) are the inputs.

## Decision

- Drawdown: `dd = 1 - Close[trough_week] / Close[peak_week]`. Weekly closes,
  split-adjusted, the same two weeks for the stock and the benchmark. The peak
  price is `Close[peak_week]`, not `High[peak_week]`, although swing points
  are found on Highs. Peak week = week of the reference swing high
  (`extreme_idx`). Trough week = week of the swing low (`extreme_idx`, the
  actual low week, not the confirmation week).
- Start: using only swing highs with `confirm_idx <= w`, the reference high at
  week `w` is the latest of them with `extreme_idx` after the previous trough
  week. The correction starts at the first week `w` with
  `1 - Close[w] / Close[peak_week] >= 0.075` (exactly 7.5% counts). The
  threshold 0.075 and the ratio 0.8 are parameters. Comparisons carry a
  tolerance of 1e-9 so that exact boundaries are not lost to float rounding.
- End: the first swing low with `extreme_idx >= start_week` that is confirmed
  (`confirm_idx <= t`). Without one the correction is `ongoing`: reported,
  never tested, never passes or fails. No provisional low is used.
  (Change from the grooming proposal `extreme_idx > peak_week`: with it a
  small early dip before the 7.5% drop would end the correction at a drawdown
  below the threshold.)
- Multiple corrections: each is detected and tested separately, in order.
- Overlap: impossible by construction. A new correction needs a reference
  high with `extreme_idx` after the previous trough week. A higher swing high
  inside an open correction does not reset it.
- Late confirmation: a swing low confirmed two weeks after its extreme is
  attributed to its extreme week but used only from its confirm week. A
  correction is not ended before that week, so the result for `t` is
  identical when later weeks are appended.
- Window: a correction is tested only if its trough is confirmed within the
  last `lookback_weeks` (default 52): `t - lookback_weeks < trough + 2 <= t`.
  Ongoing corrections are always reported.
- Pass: a correction passes when `stock_dd <= 0.8 * benchmark_dd` (exactly
  0.8 passes; a stock that gained has negative `stock_dd` and passes). A
  benchmark passes when it passes every tested correction. Overall `passed`
  needs every mandatory benchmark available and valid, and every benchmark
  with a tested correction to pass.
- No tested correction (none, or only ongoing): benchmark status
  `not_testable`, no penalty. Overall `passed` is not False and `testable` is
  False. This is distinct from a failure.
- Missing mandatory benchmark (SPY, sector ETF): `unavailable`, `passed`
  False. Missing optional industry ETF: skipped, no failure (as ADR-007).
- NaN, infinite or non-positive close at a peak or trough week (stock or
  benchmark) gives status `invalid` and `passed` False. A reference high whose
  benchmark close is invalid starts a correction at once, so corrupt data is
  reported and not silently skipped. Nothing is filled or interpolated.
- Series not 1-D or of unequal length, or swing points of another length,
  raise `ValueError`.

## Alternatives

- Peak by `High`: mixes intraday and close drawdowns; stock and benchmark
  would not be comparable to the closes used elsewhere. Rejected.
- Provisional low for an open correction: look-ahead risk and unstable
  results. Rejected.
- Highest swing high as reference instead of the latest: can anchor to a peak
  from a prior, already finished correction. Rejected.
- Merging overlapping corrections into one: hides a second drop; rejected.
- Testing only the deepest correction: a stock failing a shallower one would
  pass; rejected (every-correction rule, sensitivity in #160).

## Consequences

- Results are explainable per correction: peak week, trough week, both
  drawdowns, pass flag.
- A correction with no confirmed low for a long time stays `ongoing` and
  gives no signal until the low is confirmed.
- Close at the trough week may be above the 7.5% line even though the low
  was lower; such a correction is still tested with its actual drawdown.
- Threshold, lookback and the every-correction rule are tunable (#160).

## Status

`accepted`
