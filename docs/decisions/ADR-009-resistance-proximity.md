# ADR-009: Distance to resistance is a fraction of the level with a 5% inclusive limit

## Context

Spec section 9 asks for the distance from the last completed daily close to
the resistance level as a bonus signal, with a threshold of 5-10%. Open
question Q8: the exact formula and the threshold. The function
(`src/screener/features/price_position.py`, task #37) must give the same
result for the same input. The mandatory test of the same task is
`position >= 0.75` and is not affected by this decision.

## Decision

- `distance = (resistance - daily_close) / resistance`, a fraction
  (0.05 = 5%). The denominator is the resistance level, not the close. It is
  computed in this form, which is exact at round values.
- `near_resistance = distance <= PROXIMITY_LIMIT` with
  `PROXIMITY_LIMIT = 0.05`, a named constant. Inclusive, no epsilon: close 95
  under resistance 100 gives 0.05 and is near, close 94.99 is not.
- A close above the level gives a negative distance (not clipped),
  `near_resistance` True and `above_resistance` True. A close equal to the
  level gives distance 0.0, near True, `above_resistance` False.
- `resistance` None (no resistance from #32), NaN, infinite or non-positive
  gives `distance` None, `near_resistance` False, `above_resistance` False. The
  same holds for an invalid close. Nothing is filled.
- Distance and its flag are a bonus. They are never part of `passed`.
- `resistance` and `daily_close` are passed in by the caller. Freezing the
  level and the window boundaries is #43.

## Alternatives

- 10% limit: the upper end of the spec range, accepts candidates that are
  still far from the level. Choosing between 5% and 10% on real data is #147.
- Distance relative to the close (`(resistance - close) / close`): gives
  slightly larger numbers and is not bounded by 1 on the downside; the level
  is the fixed reference of the rule, so it is the denominator.
- Clipping a close above the level to 0: loses the fact of a breakout above
  the level, which scoring (#44) and #43 need.
- Epsilon on the limit: hides ties; rejected as in ADR-007 and ADR-008.

## Consequences

- A close above resistance counts as near, with `above_resistance` set so the
  caller can treat it separately.
- Missing resistance never blocks a candidate, it only loses the bonus.
- The limit is one constant, so #147 can change it without touching the
  position test.

## Status

`accepted`
