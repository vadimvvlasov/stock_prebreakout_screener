# ADR-029: Feature group ablation

## Context

Task #61 shows how much each of the six score groups (ADR-015) matters by
re-running the backtest with one group removed. The backtest trades every
confirmed signal; the score never gates a trade (ADR-013, ADR-019). A group can
therefore change the results only by changing which base window is chosen
(resistance, stop, signals). The score-rank question is #237, mandatory-filter
ablation is #238.

## Decision

- **Unit.** One of the six groups of `screener.features.score.GROUPS`. No
  per-feature ablation.
- **Ablated run.** The group's weight is set to 0; the other five keep their
  baseline values. No renormalization: the other groups keep their points, so
  the total falls by the removed group's points.
- **Both readers get the same weights.** Window selection (the `weights` of
  `ScoredWeekSource` / `PanelWindowScorer`) and the reported score (`weights`
  of `run_backtest` / `candidate_states_from_panel`) receive one mapping.
  Otherwise the score column would describe a window other than the chosen one.
- **Baseline.** One run with the baseline weights (default `DEFAULT_WEIGHTS`).
  It is bit-identical to a normal `run_backtest` with default weights and
  `compute_backtest_metrics` on its table.
- **Resilience.** A resilience group that is not testable is dropped and its
  weight redistributed (ADR-015). With resilience ablated its weight is 0, so
  redistribution multiplies the other weights by `sum / sum = 1`: it changes
  nothing. For a stock whose resilience is not testable, baseline and ablated
  weights differ only by one common factor (100/95 with default weights), so
  window selection is the same and the delta of that stock is 0 by
  construction; only the reported score scales.
- **Reused features.** The `ScoreInputs` of a ticker, decision date and window
  do not depend on weights. They are computed once for the whole ablation (a
  shared cache), as are the daily outperformance and corrections lookups;
  every run only re-scores.
- **Metrics and deltas.** Signals, executed (closed) trades, `target_rate`
  (share reaching +2R), `stop_rate`, `time_exit_rate`, net R mean and median,
  max drawdown in R (ADR-024). Delta = ablated minus baseline; a null metric or
  null baseline gives a null delta, never 0 or NaN. A group with identical
  trades shows delta 0 and a group with zero closed trades is still a row.
- **Invalid input** raises `ValueError` naming the cause: unknown or duplicate
  group, baseline weights missing a group or with an extra key, a negative,
  non-finite or non-numeric weight, all weights zero (also after ablating).
- **Output.** `feature_ablation.json` (sorted keys, no NaN) with snapshot id,
  parameter set id, ablated groups, baseline weights, PIT labels, the note
  below and the rows. The same inputs give the same bytes.
- **Note carried by the table.** The score only ranks and selects the window,
  it does not gate trades, so a zero delta does not mean the group is useless.
- **OOS.** Given a `WalkForwardSplit`, data is read once through an
  `OosHoldoutGuard` (ADR-027) over the in-sample range (first train start to
  last validation end); `final_evaluation=True` is never passed.

## Alternatives

- Renormalize the remaining weights to 100: changes the other groups' relative
  contribution to the point total and mixes two effects.
- Ablate in the reported score only: the chosen window would not change, so
  every delta would be 0.
- Recompute features per run: seven times the cost with identical results.

## Consequences

Zero delta is common and ambiguous; read it with #237. `run_backtest` got an
optional `weights` argument (default unchanged).

## Status

`accepted`
