# ADR-031: Result breakdown by year, month, regime and ticker

## Context

Task #63 splits a backtest result (`trades.parquet`) by period, market regime
and ticker so a researcher can see where the result comes from. It only
describes; it does not choose parameters. Metrics are ADR-024, the OOS rule is
ADR-027. No open strategy question is touched: these are report conventions.
Running it on a real snapshot and the CLI are #242; other regime definitions
are #243.

## Decision

- **Population.** Only `closed` rows (ADR-024) enter any statistic. `open`,
  `unresolved`, `not_entered` and `pending` rows appear only as counts in the
  "not in breakdown" line of the report header.
- **Metrics.** Every bucket calls `compute_backtest_metrics` on its closed
  rows. A row shows closed trades, target rate (share reaching +2R), stop rate,
  time-exit rate, mean and median net R and max drawdown in R (ADR-024 rule,
  computed per bucket). MFE/MAE columns appear only when the table has
  `mfe_r` and `mae_r` (#210).
- **Period buckets.** Year and month use the trade's `exit_date`, the moment
  the R is realized and the ordering key of the ADR-024 equity curve. A trade
  entered in December and exited in January counts in January and in that year.
  Every year and month from the first to the last exit date is a row; one with
  no closed trade has count 0 and null metrics, shown as `n/a`.
- **Regime.** Decided at the trade's `signal_date` from SPY data up to and
  including that date. The average is the simple mean of the last
  `SMA_SESSIONS = 200` SPY rows ending on that date. Close above the average is
  `above_200d`; close equal to or below it is `below_200d`. Fewer than 200 rows
  of history, a missing close on the date or a gap inside the window gives
  `unknown`, its own row, never merged into the other two (no gap filling).
  The average is trailing, so later SPY bars cannot change a regime. The three
  regime rows are always shown, with count 0 and `n/a` when empty.
- **Insufficient sample.** A bucket with fewer closed trades than
  `MIN_CLOSED_TRADES = 20` (a named constant, overridable by argument) is
  marked `insufficient`, never dropped; its numbers are still shown. The
  threshold only flags readability, it is not a pass/fail rule.
- **Concentration.** Whole run only, no per-period concentration. Top 1 and top
  5 shares are exactly the ADR-024 values (base = sum of positive per-ticker
  totals; null when none is positive), plus the top 10 tickers by net R with
  their share of that base (null when the base is not positive). Fewer than ten
  tickers lists all of them; ties are ordered by ticker name.
- **Report.** Markdown header: snapshot id, parameter set id, rule version
  (all caller-supplied, non-empty), trade date span (first to last exit date of
  closed trades), PIT label names, closed count, the not-in-breakdown counts.
  The PIT labels line is repeated directly above each table so a copied table
  keeps it. Any label set other than `PIT_COMPLETE` adds one fixed warning
  sentence that the numbers are not point-in-time clean. The report states the
  splits are descriptive and were not used to choose parameters. Fixed number
  formatting (rates one decimal in percent, R three decimals), `n/a` for null.
- **Determinism.** Same inputs give byte-identical Markdown and JSON (sorted
  keys, indent 2, no NaN, fixed row order, no clock).
- **Empty input.** An empty table or one without closed rows gives the header,
  the counts and "No closed trades." instead of tables. A closed row with a
  null `net_r`, `exit_date`, `entry_date` or `outcome` raises
  `MetricsInputError`, as does a missing required column (named in the message).
- **OOS.** SPY closes come from an injected reader. Given a `WalkForwardSplit`
  the read goes through `OosHoldoutGuard` over the in-sample range;
  `final_evaluation` is never passed. A table with a `signal_date` or
  `exit_date` inside the OOS range raises `OosHoldoutViolation` (via the guard,
  so the attempt is audited) before any SPY read or report. Without a split the
  reader gets the range from 400 calendar days before the first signal date to
  the last signal date; history before the in-sample start is then not
  available and early signals are `unknown`.

## Alternatives

- Bucket by `entry_date`: puts R in the period before it was realized and
  breaks agreement with the equity curve.
- Regime at exit date: uses information after the decision (look-ahead).
- Fill gaps in SPY or treat a short history as below: hides missing data.
- Per-period concentration: too few trades per bucket; not requested.

## Consequences

Small buckets stay visible and are flagged instead of hidden. Regime coverage
depends on SPY history before the first in-sample signal. Real regime
definitions and calibration are #243.

## Status

`accepted`
