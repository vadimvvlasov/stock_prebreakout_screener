# ADR-022: Time exit at the last horizon close, dividends as cash, adverse slippage and notional commission

## Context

Spec section 15.4 gives every trade a 12-week horizon with a separate
`Time Exit` result, and 15.5 requires split-adjusted prices with dividends
accounted for separately. Spec question 15 asks for the exact time-exit price
and how dividends are counted over the horizon. Question 13 also asks how
slippage and commissions are defined; its entry part (gap through the stop,
risk cap) is decided in ADR-020.

ADR-021 (#49) leaves the time-exit price empty and applies no costs. This
record decides Q15 and the cost part of Q13 for
`src/screener/execution/trade_simulator.py` (time-exit price) and the new
`execution_model.py`, `dividends.py` and `trade_result.py` (task #50). The
numeric defaults are initial values, not calibrated (#202).

## Decision

- **Time-exit price.** A trade with no stop or target hit through the last
  horizon session exits at the **close of that session**
  (`panel.close[row, exit_day_idx]`). The bar already passed the ADR-021
  validity check, so the close is finite and > 0. The outcome stays
  `time_exit` whatever the sign of the P&L; it is never relabelled as a win
  or a loss.
- **Dividends.** Prices are never dividend-adjusted: the panel, the stop, the
  target and the exit rule are unchanged. Dividends are cash per share added
  to the trade result. An event counts when
  `entry_date < ex_date <= exit_date`: an ex-date on the entry date is not
  counted (bought on the ex-date), an ex-date on the exit date is counted
  (held at the previous close) for every exit type. Counted events are summed.
  No reinvestment and no tax or withholding. Amounts must already be in the
  same split-adjustment basis as the `split_adjusted` panel (built in #201).
  An amount that is NaN, infinite or `<= 0`, or two events with one ex-date
  for one signal, is an error.
- **Slippage.** Adverse on every fill, with `s = slippage_bps / 10_000`:
  `entry_fill = entry × (1 + s)`, `exit_fill = exit_price × (1 − s)`. The same
  rate applies to open-gap fills, level fills and the time-exit close. Stop
  and target triggers still use raw OHLC and the ADR-020 levels; costs never
  move a level.
- **Commission.** A rate on fill notional per side, with
  `c = commission_bps / 10_000`: `commission = c × (entry_fill + exit_fill)`
  per share. No position size is needed.
- **Result per share, `closed` trades only:**
  `gross_pnl = exit_price − entry`,
  `net_pnl = exit_fill − entry_fill + dividends − commission`,
  `net_return = net_pnl / entry_fill`, `gross_r = gross_pnl / risk`,
  `net_r = net_pnl / risk`. `risk` is the ADR-020 R (`entry − stop`, before
  costs) and is never recomputed from fills. `not_entered`, `open` and
  `missing_bar` signals are kept with NaN values.
- **Defaults and versioning.** `ExecutionModel(version, slippage_bps,
  commission_bps)` is one frozen config object; the default is
  `exec-v1` with `slippage_bps = 10` and `commission_bps = 0`. Zero is allowed
  for both rates (no-cost research mode; #157 decides whether runs may use it).
  `exec-v1` names the time-exit and dividend rules of this record, which are
  not free parameters. Any change to a rule or a default is a new version. The
  result carries the version that produced it.

## Alternatives

- Time exit at the open of the next session after the horizon: that session
  is outside the 12-week window, and the trade would be exposed to a gap it
  should not see. Rejected.
- Dividend-adjusted prices: would shift the stop, the target and past bars by
  later dividends, mixing cash into prices and breaking the split-adjusted
  basis required by 15.5. Rejected.
- Dividends by pay date: the right to the dividend is fixed by the ex-date;
  the pay date can fall after the exit and would count dividends the holder
  never earned (or miss ones it did). Rejected.
- A per-share or per-trade dollar commission: needs a share count or a
  position size, which this per-share model does not have. Rejected.
- Cost-inclusive R (`entry_fill − stop`): makes the R unit depend on the
  cost model, so R values from different models would not be comparable and
  the ADR-020 risk cap would no longer match. Rejected; R stays pre-cost.
- Zero costs as the default: overstates every result. Rejected; zero is
  allowed only as an explicit override.

## Consequences

Every `closed` trade now has an exit price and a per-share result, so #55 can
compute metrics after costs. Slippage makes every closed trade worse by about
`s × (entry + exit)`, so a target hit reports slightly less than 2R net and a
stop slightly more than −1R. Dividends add to net P&L without touching the
walk-forward, so the trigger logic of ADR-021 is unchanged. Results depend on
the dividend events being in the panel's split basis; #201 builds and checks
them. The defaults are not calibrated (#202), and a cost change needs a new
version (#157 adds the registry).

## Status

accepted
