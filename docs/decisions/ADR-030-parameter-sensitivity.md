# ADR-030: One-parameter sensitivity

## Context

Task #62 shows how much the backtest metrics move when one parameter changes
and the others stay at their baseline. It only reports; it does not choose
values (calibration issues #198, #147, #160, #149) and does not run on the real
screener (#240). Metrics are ADR-024, the OOS rule is ADR-027.

## Decision

- **Unit.** One parameter of a baseline mapping `name -> number`; every other
  parameter keeps its baseline value in every run. No 2D grid.
- **Grid rules.** At least 3 values, strictly ascending (a repeated value is a
  duplicate, a smaller one is unsorted), only finite non-bool numbers, and the
  baseline value of the swept parameter must be in the grid so a baseline row
  exists. A violation raises `ValueError` naming the cause before any backtest.
  Also refused up front: unknown swept name, empty baseline set, non-finite or
  non-numeric baseline value, unknown stability metric, empty `snapshot_id` or
  `parameter_set_id`.
- **Metrics.** The `METRICS` of `feature_ablation` (signals, executed,
  reach_2r_share, stop_rate, time_exit_rate, net R mean and median, max
  drawdown in R) through `compute_backtest_metrics`; delta = value minus the
  baseline row; a null metric or null baseline gives a null delta, never 0 or
  NaN. A grid value with zero closed trades is still a row.
- **Neighbour definition.** For the chosen metric, `neighbour_change` of a grid
  point is the largest absolute difference between its metric and the metric of
  its adjacent grid points: one neighbour at the two ends, two inside. Only
  the order of the grid matters, not the spacing of the values. A null
  neighbour is skipped while the other is known; the change is null when the
  point itself is null or all its neighbours are null.
- **Summary numbers.** The metric at the baseline, `neighbour_change` at the
  baseline, the largest `neighbour_change` and the grid value where it occurs
  (the lowest value on a tie), the metric range (max minus min over non-null
  points), and the count of null points. With the metric null at every point
  all numbers are null except the null-point count, which equals the grid
  length. Every point also carries its `executed` count.
- **No stability threshold.** The output has no pass/fail and no verdict words.
  A cut-off such as "change below x is stable" would be a strategy choice with
  no basis yet (it depends on the metric scale and on the number of closed
  trades), and the spec leaves it open. The table carries a note that few
  closed trades make neighbour differences noise.
- **No feature cache.** The ablation (ADR-029) caches features because weights
  do not change them. A parameter such as a threshold changes the features
  themselves, so every grid value is a full backtest with nothing shared.
- **Failure aborts the run.** If the backtest raises for a grid value, the
  error names the parameter and the value and propagates; no table is written.
  A partial table would hide which points are missing and bias the neighbour
  changes.
- **OOS.** Given a `WalkForwardSplit`, data is read once through
  `OosHoldoutGuard` over the in-sample range and passed to every backtest call;
  `final_evaluation` is never passed. The range logic is shared with the
  ablation in `screener.execution.in_sample_data`.
- **Output.** `parameter_sensitivity.json` (sorted keys, no NaN, indent 2,
  trailing newline) with snapshot id, parameter set id, PIT labels, swept name,
  baseline set, grid, stability metric, rows, summary and note. The same inputs
  give the same bytes.

## Alternatives

- A stability threshold with a "stable" label: rejected, see above.
- Skip a failed grid point and continue: hides gaps in the table.
- Measure change relative to the baseline row only: misses a cliff next to the
  baseline that the baseline delta alone does not show; both are reported.

## Consequences

Reading the summary is left to the researcher, next to the executed counts. The
real parameter mapping and a frozen-snapshot run are #240.

## Status

`accepted`
