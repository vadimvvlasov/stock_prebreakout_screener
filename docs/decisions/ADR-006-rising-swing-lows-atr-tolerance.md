# ADR-006: Rising lows use a 0.25 ATR tolerance, neutral tolerated changes and an ATR-unit slope

## Context

Spec section 7.4 requires rising weekly swing lows in a base: at least 3 lows,
at least 60% positive consecutive changes and a positive regression slope.
Equal or slightly lower lows are allowed, and "permitted deviations are
normalized by ATR". Open question Q2: how is the allowed deviation normalized
by ATR when computing the share of rising lows and the regression slope? The
function (`src/screener/features/rising_lows.py`, task #34) must give the same
result for the same input.

## Decision

Input: confirmed swing-low prices and their week indices (chronological,
strictly increasing; the caller selects them, no look-ahead inside the
function) and one weekly ATR(14) value `atr`.

Change classification (a): for each consecutive pair, `d = low[i+1] - low[i]`
and `tol = 0.25 * atr` (`TOLERANCE_ATR = 0.25`, a tunable constant, inclusive).

- `d > 0`: **positive**.
- `-tol <= d <= 0`: **tolerated** (equal or slightly lower; a drop of exactly
  0.25 ATR is still tolerated).
- `d < -tol`: **negative** (a drop larger than the tolerance).

Share (b): `n_changes = n_lows - 1`, `positive_share = n_positive / n_changes`.
A tolerated change is **neutral**: it stays in the denominator and does not
count as positive. So a tolerated change never helps the 60% share; the share
rule is the same as for a negative change, and equal lows give share 0. The
tolerated and negative changes are counted separately (`n_tolerated`,
`n_negative`) so the report shows which kind of weakness there was. A drop
larger than the tolerance is negative and has no further special effect: it
hurts the share and the slope only. `share_ok` is `positive_share >= 0.60`
with no epsilon (3 of 5 passes).

Slope (c): ordinary least squares of `price / atr` on the week index of each
low (x = actual week index, so gaps between lows weigh as they should).
`slope_atr` is the fitted slope in ATR per week; `slope` is the same slope in
price units per week (`slope_atr * atr`). `slope_ok` is `slope_atr > 0`,
strictly, with no ATR-based threshold. Equal prices give exactly 0.0, not a
rounding residue.

Conditions: `enough_lows` is `n_lows >= 3`; `passed` is
`enough_lows and share_ok and slope_ok`.

Edge cases:

- Fewer than 3 lows: `enough_lows` false, `passed` false, `positive_share`,
  `slope` and `slope_atr` are `None` (not invented), counts are 0.
- Invalid input (ATR missing, NaN, infinite or <= 0; any price NaN, infinite or
  <= 0; week indices not strictly increasing) never passes: every flag false,
  numbers `None`. Nothing is dropped, repaired or filled, and ATR is never
  estimated from the lows. Prices and indices of different length, or not
  1-D, raise `ValueError`.

The tolerance rule is a separate swappable component (`ChangeRule`); share
and slope computation does not depend on which rule is used.

## Alternatives

- Tolerated change counts as positive: equal lows would give a 100% share,
  against the "equal or slightly lower" wording that asks to allow them, not
  to reward them; rejected.
- Tolerated change excluded from the denominator: three lows with one
  tolerated change would reach share 1.0 from a single change; rejected.
- Regression on raw prices with a threshold in price units: not comparable
  across stocks; ATR units are.
- Slope threshold above zero (for example > 0.05 ATR per week): the spec says
  positive; a threshold would be a guess, tuning belongs to #60.
- Ordinal x instead of week index: ignores gaps between lows.

## Consequences

- The tolerance only changes the reporting split between tolerated and
  negative; the pass decision uses share and slope. The tolerance value is a
  tuning parameter for #60 and can be swapped through `ChangeRule`.
- A steep rise with one deep drop can still pass if the share and slope hold.
- 3 lows pass only if both changes are positive (share 0, 0.5 or 1.0).

## Status

`accepted`
