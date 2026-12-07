# ADR-021: Daily trade walk-forward with open fills on gaps, stop first on same-bar collisions

## Context

Spec section 15.3 says the stop and target are checked on daily OHLC from the
session after entry; the breakout day is not used. When one daily bar reaches
both levels, the stop counts first. When the price opens beyond the stop or
the target, the open is used, not the more favourable level. Section 15.4 sets
a 12-week horizon with a separate `Time Exit` result, and 15.5 requires
split-adjusted prices. Spec question 14 asks for the exact rule order and the
execution price when a gap passes through a level.

This record decides Q14 for `src/screener/execution/trade_simulator.py`
(`simulate_trades`, task #49). Its inputs are the entries of ADR-020 (#48).
The time-exit price is Q15 (#50); the missing-quote rule is Q16 (ADR-023,
#51).

## Decision

- Observation starts on the first panel session after the entry session. The
  entry-day bar is never checked, even when its low is below the stop or its
  high is above the target.
- Horizon in calendar days: the panel sessions with
  `entry_date < date <= entry_date + horizon_weeks × 7`, with
  `DEFAULT_HORIZON_WEEKS = 12` (84 days) as an overridable default.
  `horizon_end_date = entry_date + 84 days` is reported for every entered
  trade.
- Exit rule for each session, first match wins:
  1. `open <= stop` → `stop`, exit price = open (gap through the stop; worse
     than the stop level);
  2. `open >= target` → `target`, exit price = open (the actual open, not the
     level);
  3. `low <= stop` → `stop`, exit price = stop. This also applies when
     `high >= target` on the same bar: a same-bar collision resolves to stop;
  4. `high >= target` → `target`, exit price = target.
- Equality is a hit (`low == stop` is a stop, `high == target` a target).
- The first matching session ends the trade. Stop and target are the ADR-020
  values and never move. No slippage or commission is applied (#50).
- No hit through the last horizon session → `time_exit`, `exit_date` = the
  last horizon session, `exit_price` = NaN until #50 decides the price (Q15).
- Statuses (`SimulationStatus`):
  - `closed`: a stop or target hit, or a time exit; a time exit needs a panel
    date `>= horizon_end_date`;
  - `open`: no exit and the panel ends before `horizon_end_date`. It is not a
    time exit, because sessions inside the horizon are still unknown;
  - `unresolved` (was `missing_bar`, replaced by ADR-023): a session inside the horizon, before any exit, has an
    open, high, low or close that is NaN, infinite or `<= 0`. The walk stops
    on that session; the bar is not skipped or filled, and outcome and exit
    price stay empty. The same status is used when the panel runs past the
    horizon but has no session inside it. ADR-023 (#51) fixes this rule and
    adds corporate events as further causes;
  - `not_entered`: the ADR-020 status is not `entered`. The signal is kept in
    the result, never dropped.
- The walk reads only panel columns: no clock and no data outside the panel.

## Alternatives

- Fill a gap at the level (stop or target price) instead of the open: that
  price was never traded, so a gap-down stop would look smaller and a gap-up
  target would be capped at a price the market skipped. Rejected; the spec
  asks for the open.
- Target first on a same-bar collision: optimistic, since daily bars do not
  show which level came first. Rejected; the spec asks for the conservative
  order.
- Guess the intrabar path (for example open → nearer extreme → farther
  extreme, or close direction): adds an untestable assumption about data that
  is not there. Rejected.
- A session-count horizon (for example 60 sessions): depends on holidays and
  on gaps in the panel, so the same calendar period would give different
  windows. Rejected in favour of 84 calendar days.
- Skip a missing bar and continue the walk: a stop or target could have been
  hit on that session, so skipping is silent gap filling. Rejected.
- Treat a trade whose panel ends early as a time exit: would report an exit
  before the horizon is over. Rejected; it stays `open`.

## Consequences

Each signal maps to exactly one status, so entered, open and data-limited
trades can be counted separately. The time-exit price is now set by ADR-022
(the close of the last horizon session). Gap fills make losses on gap-downs larger
than 1R and gains on gap-ups larger than 2R, which the metrics in #50 must
handle. Stop first on collisions biases results slightly down, which is the
intended conservative choice. An `unresolved` trade has no outcome (ADR-023). Closed results do not change when later
sessions are appended (no look-ahead); an `open` trade can become `closed` or
`unresolved` without its earlier fields changing.

## Status

accepted
