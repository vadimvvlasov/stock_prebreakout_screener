# ADR-024: Drawdown, exposure and concentration are defined in R and in sessions

## Context

Task #55 turns `trades.parquet` into metrics. The table has per-share values
and R, but no capital, no position size and no portfolio rule, so a currency
equity curve does not exist. The metrics must be fixed rules, not choices made
in code. Only `closed` rows are simulated trades (ADR-021, ADR-023).

## Decision

Population: rates and R/P&L statistics use `simulation_status == closed` rows
only. `open`, `unresolved`, `not_entered` and `pending` rows appear in counts
and coverage only. A closed row with a null `net_r`, `exit_date`, `entry_date`
or `outcome` is an error.

Holding days: the number of trading-calendar sessions after `entry_date` up to
and including `exit_date` (entry and exit on one session give 0).

Equity curve: cumulative `net_r` of closed trades ordered by `exit_date`, then
`ticker`, then `signal_date`. Every trade has weight 1R and trades may overlap;
no sizing or portfolio limit is assumed.

`max_drawdown_r`: the largest fall from a running peak to a later value, in R,
never negative. The starting equity 0 counts as the first peak, so a series of
losses from the start is a drawdown.

`exposure`: among trading sessions from the first `entry_date` to the last
`exit_date` (both included), the share with at least one open trade. A trade is
open from its entry session through its exit session, both included.

Profit concentration: net R is summed per ticker. The base is the sum of the
positive per-ticker totals. `top1_share` and `top5_share` are the sum of the
1 and 5 largest per-ticker totals divided by that base. With no positive
ticker total both are null.

MFE/MAE: mean and median of `mfe_r`/`mae_r` when the columns exist (#210);
otherwise null with a note.

Coverage: tickers with a signal, tickers with a closed trade, and tickers with
signals but no closed trade, with counts of the reason (`entry_status` other
than `entered`, `pending`, or `open`/`unresolved`) per row. A caller-supplied
list of universe-excluded tickers with reasons is passed through unchanged.

Empty results are `null` (never NaN or 0) so the result serializes to JSON.

## Alternatives

- Drawdown on a currency equity curve: needs sizing, not planned.
- Exposure as the sum of open trades per session (average concurrency): not
  bounded by 1 and harder to read; "share of sessions in market" was chosen.
- Starting the peak at the first trade result: hides an initial losing run.

## Consequences

Metrics are comparable across runs and need no capital input. R-based drawdown
is an upper-level sketch of risk, not a portfolio drawdown.

## Status

accepted
