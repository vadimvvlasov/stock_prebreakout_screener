# ADR-019: Candidate score uses the boundary week's window and the day's data

## Context

ADR-014 freezes the base boundaries at the first daily close above
resistance, and ADR-018 fixes which window the mandatory checks of a
ticker-day read. No record says which score a ticker gets on a day.
`score_candidates_from_panel` (#168) scores the live best window for one
decision date and is the weekly snapshot source of #166, so it must stay
live: making it depend on the freeze would make the snapshot depend on the
freeze it feeds. The candidate output needs a score on every daily session
that describes the same window as the checks. Spec section 18 has no
question on this (Q6 and Q12 are decided in ADR-014 and ADR-015), so
`open-questions.md` does not change. Task #188.

## Decision

The rule mirrors ADR-018, so the score and the checks of a ticker-day always
read the same window:

- Boundary week `bw[i, d]` = `boundary_week_idx(boundaries)[i, d]`
  (ADR-018, reused): not frozen on `d` the week carried into `d`, frozen on
  `d` the week carried into the freeze day, `UNAVAILABLE` when there is none.
- `bw == UNAVAILABLE`: no score (`ScoreInputs` and `ScoreResult` `None`,
  total `NaN`).
- Otherwise start from `scores(week_end[bw]).tickers[i]` of the weekly
  scores source (the same one-scoring-run-per-week source as the snapshot
  and the window checks). If its `window` or `inputs` is `None`: no score.
- Window-dependent inputs are taken unchanged from that week's
  `ScoreInputs`: `rs_line`, `resistance`, `base_depth`, `rising_lows`,
  `volume`, `volatility`, `pullback`.
- Day-dependent inputs are replaced:
  - `price_position` = `price_position(frozen.lowest_low[i, d],
    frozen.highest_high[i, d], close[i, d], frozen.resistance[i, d])`, the
    same call check 6 makes;
  - `outperformance` and `corrections` from the injected sources for
    `daily.dates[d]`, the same sources and dates as checks 7 and 9.
  On days without a score the sources are not called.
- Score = `score_candidate(inputs, weights, scorers)` (#44, ADR-015),
  unchanged.

A frozen candidate is therefore re-scored every day on its frozen window
with that day's price and benchmark data. Its window structure is never
re-chosen or re-measured.

## Alternatives

- Keep the weekly snapshot's score unchanged on every day: the score would
  be stale by up to a week and its price position would differ from the one
  check 6 reads on the same day.
- Re-score the frozen window on the bars after the freeze: the breakout bars
  would enter the base structure (swings, resistance, depth), which ADR-014
  forbids.
- Score the live window every day: after a breakout the window and score
  would move with each new weekly snapshot, the retroactive change ADR-014
  prevents.

## Consequences

The score and the checks of a ticker-day describe the same window and the
same day's price, so a candidate's score reacts to its daily close while
its base stays fixed after the breakout. Window-dependent parts of the
score are at most one week old, as are the checks of ADR-018. A frozen base
keeps its score structure until the release rule of #165 exists. Scoring
every ticker-day is slow on large panels; correctness comes first.

## Status

accepted
