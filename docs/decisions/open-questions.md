# Open questions register

This file tracks the open technical questions from section 18 of the
[spec](../stock_prebreakout_screener_spec.md#18-нерешённые-технические-вопросы-перед-реализацией).
The question numbers match the numbering in that section. The register shows
which questions are still open, which feature or task each one blocks, and
where the decision is recorded.

Rule from `docs/tasks.md`: open strategy questions are not guessed. A task that
touches a question writes an ADR in `docs/decisions/` and updates this register.

Status values:

- `open`: no decision has been made.
- `decided`: a decision has been made. The row must link to an ADR in
  `docs/decisions/` that follows [template.md](template.md).

The task that writes the ADR sets the row to `decided` and fills the
`decision record` column with the link (`ADR-NNN-<slug>.md`). While a question is
open, the column holds `-`.

| id | question | blocks | status | decision record |
|---|---|---|---|---|
| Q1 | How are overlapping swing-high clusters grouped, and how is the "at most 1 ATR" condition checked (pairwise, relative to the median, or another way)? | Resistance clustering (#32) | decided | [ADR-005](ADR-005-resistance-clustering.md) |
| Q2 | How is the allowed deviation of swing lows normalized by ATR when computing the share of rising lows and the regression slope? | Rising swing lows check (#34) | decided | [ADR-006](ADR-006-rising-swing-lows-atr-tolerance.md) |
| Q3 | What scale or normalization and what numeric tolerance define a "non-negative" slope of the regression of `log(Stock / ETF)`? | Relative strength line features (#36) | decided | [ADR-008](ADR-008-relative-strength-line.md) |
| Q4 | How is the distance to the 52-week maximum of relative strength measured (daily or weekly values, closes or extremes)? | Relative strength line features (#36) | decided | [ADR-008](ADR-008-relative-strength-line.md) |
| Q5 | What formula compares the 13-52 week windows, how are equal scores resolved, and how is excessive preference for one window length prevented? | Best-window selection (#42) | decided | [ADR-013](ADR-013-best-window-selection.md) |
| Q6 | At what moment are the resistance and the base window fixed, so that a daily move above the level does not retroactively change the boundaries or a candidate's history? | Base boundary freezing (#43) | decided | [ADR-014](ADR-014-base-boundary-freezing.md) |
| Q7 | How is a single 13-26 week segment chosen as the prior impulse, and how are its swing highs and lows evaluated, when several segments qualify? | Prior impulse detector (#31) | decided | [ADR-004](ADR-004-prior-impulse-window-selection.md) |
| Q8 | What is the exact formula for the distance to resistance, and what threshold applies, for the proximity-to-resistance signal? | Price position and resistance proximity (#37) | decided | [ADR-009](ADR-009-resistance-proximity.md) |
| Q9 | How are up and down moves defined mathematically, how is volume on pullbacks measured, and how are gaps and isolated abnormal volumes treated? | Volume behaviour features (#39) | decided | [ADR-011](ADR-011-volume-behaviour.md) |
| Q10 | How are the boundaries of the first and last thirds defined, and how is ATR% averaged, for the ATR contraction? | Volatility contraction feature (#38) | decided | [ADR-010](ADR-010-volatility-contraction-thirds.md) |
| Q11 | How are multiple corrections, overlapping corrections, and swing lows confirmed only two weeks after the actual low handled? | Benchmark correction detection and resilience (#41) | decided | [ADR-012](ADR-012-benchmark-corrections.md) |
| Q12 | What are the point formulas within each of the six scoring groups, and what normalization applies when one of the benchmarks is missing? | Score formulas and weight redistribution (#44) | decided | [ADR-015](ADR-015-score-formulas.md) |
| Q13 | What happens when the next open is at or below the stop, or a gap makes the risk excessive? How are slippage and commissions defined? | Trade entry, stop and target (#48); time exit, dividends and costs (#50) | decided | [ADR-020](ADR-020-trade-entry.md), [ADR-022](ADR-022-time-exit-dividends-costs.md) |
| Q14 | What is the order priority and the exact execution simulation when a gap passes through the stop or the target (the actual open is used conceptually)? | Daily trade walk-forward simulator (#49) | decided | [ADR-021](ADR-021-trade-simulation-gaps.md) |
| Q15 | What is the exact exit price for a time exit, and how are dividends accounted for over the 12-week horizon? | Time exit, dividends and costs (#50) | decided | [ADR-022](ADR-022-time-exit-dividends-costs.md) |
| Q16 | What are the exact rules for splits, mergers, cash payments, delistings and missing quotes? | Corporate action handling in simulation (#51) | decided | [ADR-023](ADR-023-corporate-actions-simulation.md) |
| Q17 | Which provider supplies historical point-in-time data for OHLCV, delistings, GICS, ETFs and corporate actions? | Data provider feasibility spike (#7) | open | - |
| Q18 | Should the GICS-ETF mapping table be historically fixed for each date, or updated according to a predefined reference version? | Classification and GICS-ETF mapping schema (#27) | decided | [ADR-003](ADR-003-gics-etf-mapping.md) |
| Q19 | What are the rules for ADRs, dual-class shares, preferred shares, SPACs, warrants and other borderline instruments within the NYSE / NASDAQ single-stock universe? | Universe eligibility policy (#12) | decided | [ADR-002](ADR-002-universe-eligibility.md) |
| Q20 | Which backtest metrics, minimum sample size, in-sample / out-of-sample split and walk-forward procedure apply when optimizing weights? | Backtest metrics (#55); walk-forward splitter (#58); OOS holdout guard (#59); Optuna study scaffolding (#60) | decided (splitter and OOS holdout guard parts; metrics part stays with #55 / ADR-024) | [ADR-026](ADR-026-walk-forward-splits.md), [ADR-027](ADR-027-oos-holdout-guard.md) |
