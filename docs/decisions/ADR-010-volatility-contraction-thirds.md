# ADR-010: ATR contraction compares the mean weekly ATR% of the first and last thirds

## Context

Spec section 10.1 asks whether volatility contracts inside the base: the
average weekly ATR% of the first third against the last third, with a decline
of at least 20% as the signal. Open question Q10: how the thirds are bounded
and how ATR% is averaged. The function
(`src/screener/features/volatility_contraction.py`, task #38) must give the
same result for the same input. The feature is a score input, never a filter.

## Decision

- For a base of `L` weekly rows ending at the decision week, `n = L // 3`.
  The first third is the first `n` rows, the last third is the last `n` rows
  (the decision week is the last row of the last third). The `L mod 3` rows
  left over (0, 1 or 2) go to the middle and are not used. Thirds never
  overlap and have equal length.
- The average is the arithmetic mean of weekly ATR% (Wilder ATR(14) / Close,
  from `src/screener/features/atr.py`) over the rows of each third. No
  weighting, no median.
- `ratio = last_mean / first_mean` and
  `contracted = ratio <= CONTRACTION_RATIO_LIMIT` with
  `CONTRACTION_RATIO_LIMIT = 0.80`, a named constant. Inclusive, no epsilon: a
  decline of exactly 20% counts.
- `L` is passed in by the caller (selection is #42, freezing is #43). ATR% is
  computed by the caller on weekly bars with enough history before the base.
  The function does not compute ATR and does not resample.
- `L` must be 13..52 and not larger than the supplied series, otherwise the
  result is `invalid`. NaN, infinite or negative ATR% in the first or last
  third, or `first_mean <= 0`, also gives `invalid`: `contracted` False, ratio
  None. Rows in the middle or before the base are ignored. Nothing is filled.
- The ratio is kept for scoring (#44). The result has no `passed` field.

## Alternatives

- Median of each third: hides a single volatile week that the spec wants to
  see in the average.
- Thirds that absorb the remainder rows: unequal lengths make the two means
  not comparable.
- Linear regression slope of ATR%: not what the spec describes, and a
  monotonic decline is explicitly not required.
- Epsilon on the limit: hides ties; rejected as in ADR-007 to ADR-009.

## Consequences

- Up to two middle rows never influence the result; the same holds for any
  middle values.
- Unknown data never counts as contraction.
- The 20% threshold is one constant; checking it on real data is #149.

## Status

`accepted`
