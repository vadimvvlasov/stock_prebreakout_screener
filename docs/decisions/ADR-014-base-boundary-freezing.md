# ADR-014: Boundaries freeze at the first daily close above resistance

## Context

Spec section 18, question 6 (Q6): at what moment are the resistance and the
base window fixed, so that a daily move above the level does not
retroactively change the boundaries or a candidate's history? The function
(`src/screener/features/base_freeze.py`, task #43) takes daily live
boundaries and a daily close. Building the live arrays from weekly snapshots
is #166.

## Decision

- Freeze moment, one rule: the first daily close strictly above the live
  resistance level (`close > resistance`). A close equal to the level does not
  freeze, in line with spec section 13 "closed above".
- What is frozen: the values live on the freeze day, which come from the last
  completed weekly decision before it: resistance level, highest high, lowest
  low and window length in weeks. The breakout day's own close never changes
  them.
- A frozen candidate stays frozen for the rest of the input, even if later
  closes fall back below the level. Releasing a freeze or re-basing after a
  failed breakout or expiry is not decided here (#165).
- Unknown input never freezes: a NaN, infinite or missing close, or a NaN,
  infinite or unavailable live resistance (`duration_weeks == -1`).
- The freeze day itself already reports the frozen values and `frozen == True`.
  Before it the output equals the live input.
- The candidate state (pre_breakout, breakout_watch, confirmed_breakout) is
  #46. This rule does not apply the 0.5 ATR or the volume confirmation (#47).

## Alternatives

- Freeze at the weekly confirmation of spec section 14: a breakout that is
  not yet confirmed (or fails confirmation) would still let boundaries move
  during the days in between, which is the retroactive change Q6 asks to
  prevent.
- Freeze when price comes within the proximity threshold of #37: the price
  can approach and retreat many times, so this would freeze early and often,
  and it ties boundaries to a tuned parameter.
- Recompute every day: the level and window shift with the breakout itself
  (a new high becomes part of the base), so history and signals change after
  the fact.

## Consequences

The rule is simple, deterministic and look-ahead free: the result for day t
uses only days up to t. A fake breakout freezes the candidate until #165
defines a release. Daily live arrays must come from completed weeks only
(#166).

## Status

accepted
