# ADR-018: Candidate state inputs come from the boundary week's window and the day's data

## Context

`assign_candidate_states` (#46) needs four `(tickers, days)` arrays:
`close`, `resistance`, `mandatory_passed` and `weekly_confirmed`. The
mandatory pipeline (`filters/mandatory.py`, #45) evaluates one ticker on one
decision date and leaves "which window, live or frozen boundaries" to the
caller. ADR-014 says a daily close above resistance does not move the window
or level used for that candidate. The weekly snapshots (#166) are computed at
weekly closes, while the states are needed for every session. Task #181
builds the four inputs from the panels; spec section 18 has no question on
this, so `open-questions.md` does not change.

## Decision

- Boundary week `bw[i, d]`, the weekly snapshot whose window ticker `i` uses
  on day `d`:
  - not frozen on `d`: `live.snapshot_week_idx[d]` (#166: the last week with
    `week_end < d`);
  - frozen on `d`: `live.snapshot_week_idx[freeze_day_idx[i]]`, the week
    whose values were frozen. Later snapshots do not change it;
  - `UNAVAILABLE` (-1) when there is no such week.
- Window-dependent mandatory inputs come from week `bw` (decision date
  `week_end[bw]`): base windows and best window (one row), prior impulse
  (`detect_prior_impulse` on the weekly bars cut to weeks `0..bw`, base start
  = the window start), weekly ATR (`decision_week_features(...).atr`),
  resistance, rising lows and RS line of the chosen window (#168). No chosen
  window: those fields are `None` and the checks report `unknown`/`failed`
  as #45 defines.
- Every other input is as of day `d`: daily close and volume rows `0..d`
  (check 1); `price_position` of the day's close in the day's frozen (or
  live) lowest low / highest high, with the day's level (check 6);
  outperformance (check 7) and corrections (check 9) for `daily.dates[d]`.
- `bw == UNAVAILABLE`: the window-dependent fields are `None` and the
  outperformance and corrections sources are not called (checks 7 and 9
  `unknown`). The day cannot pass anyway (check 3 is `unknown`), and a panel
  without completed weeks calls no source.
- `resistance[i, d]` = `frozen.resistance[i, d]` (#166), which equals the
  level of week `bw`.
- `weekly_confirmed`: `confirm_breakouts` (#47, ADR-017) on all completed
  panel weeks, with `resistance[:, w]` = `frozen.resistance` on the session
  `week_end[w]` and the weekly ATR(14) on the cut weekly bars. It is True on
  the session `week_end[w]` of a confirmed week, False on every other day.
  The unfinished current week has no column and never confirms.
- One scoring run per decision date feeds both the snapshot and the window
  checks (`ScoredWeekSource`), so they always describe the same window.

## Alternatives

- Live window every day: after a breakout the window and level would move
  with each new weekly snapshot, which is the retroactive change ADR-014
  prevents; a candidate could lose or gain checks only because its own
  breakout changed the base.
- All inputs from the weekly snapshot (checks as of `week_end[bw]`): the
  price, liquidity and position checks and the benchmark checks would be up
  to a week stale, and a day's state would not react to the day's close.
- Calling the outperformance and corrections sources on days without a
  boundary week too: costs source calls for days that cannot pass; the
  results would differ only in the reasons of checks 7 and 9.

## Consequences

States react to each day's close and daily data, while the base checks
stay tied to the window that was in place when the breakout started. After
a failed breakout the window checks stay frozen until the release rule of
#165 exists, so a frozen base can keep passing (or failing) its window
checks longer than a live one would. Every ticker-day runs the nine checks,
which is slow on large panels; correctness comes first here.

## Status

accepted
