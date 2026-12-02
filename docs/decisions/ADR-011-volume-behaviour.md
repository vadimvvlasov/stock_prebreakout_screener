# ADR-011: Volume behaviour uses close-to-close weeks, a 3x median cap and a mean baseline

## Context

Spec section 10.2 asks for the volume on up weeks versus down weeks and the
volume trend during pullbacks, both relative to the stock's own average weekly
volume. Open question Q9: how up and down moves are defined, how pullback
volume is measured, and how gaps and isolated abnormal volumes are treated.
The function (`src/screener/features/volume_behaviour.py`, task #39) must give
the same result for the same input. Both features are score inputs, never a
filter.

## Decision

- Weekly bars, `L` weeks in the base, the last row is the decision week.
  A base needs `L + 1` closes (one before the base) and `L` volumes.
- Up and down week: week `i` is up if `close[i] > close[i-1]`, down if
  `close[i] < close[i-1]`. Equal closes make a flat week: neither up nor down.
- Gaps get no separate treatment. A gap is part of the close-to-close move, so
  a gap-up week that closes higher is an up week and a week that opens far
  above the prior close but closes below it is a down week. The close is what
  the market accepted; a separate gap rule would add a second definition of
  direction for the same week.
- Outliers: each weekly volume in the base is capped at
  `OUTLIER_CAP = 3.0` times the median weekly volume of the base. Capped, not
  dropped, so the week still counts. A volume exactly at the cap is unchanged.
- Baseline ("own average"): mean of the capped volumes over the `L` base
  weeks. Relative volume of a week = capped volume / baseline.
- Feature 1: `up_rel` = mean relative volume of up weeks, `down_rel` = mean
  relative volume of down weeks, `up_down_ratio = up_rel / down_rel`,
  `up_dominant = up_down_ratio > 1` (strict; exactly 1.0 is False).
- Feature 2: a pullback is a maximal run of at least `MIN_PULLBACK_WEEKS = 2`
  consecutive down weeks. A flat or up week ends a run. Volume declines in a
  run if the least-squares slope of relative volume against week index inside
  the run is negative (zero is not declining). Output: `pullback_count`,
  `declining_count`, `declining_share = declining_count / pullback_count`,
  `mean_pullback_rel` (mean relative volume over all pullback weeks).
- Combined flag: `both_confirmed = up_dominant and declining_share >=
  DECLINING_SHARE_MIN` with `DECLINING_SHARE_MIN = 0.5`, inclusive (spec 10.2
  item 3). The points are #44.
- `L` is passed by the caller (selection #42, freezing #43). The function does
  not resample and does not read bars outside the supplied arrays; only the
  last `L + 1` closes and last `L` volumes are used.
- `L` must be 13..52 and `L + 1` not larger than the arrays, otherwise status
  `invalid`. NaN, infinite or non-positive volume or close in a used row also
  gives `invalid`. No up weeks or no down weeks gives `insufficient`:
  `up_down_ratio` None, `up_dominant` False. No pullback run leaves the
  pullback fields None and `both_confirmed` False; status stays `ok`.
  Nothing is filled. The result has no `passed` field.

## Alternatives

- Open-to-close direction: ignores gaps, which are real moves.
- Dropping outlier weeks: shortens the base and hides the week; capping keeps
  the signal that the week was heavy.
- Baseline as median: makes the cap and the baseline the same statistic and
  overstates relative volume on skewed series.
- Pullback of one down week: too noisy, every dip would count.
- Epsilon on the ratio: hides ties; rejected as in ADR-007 to ADR-010.

## Consequences

- A single volume spike cannot dominate either feature.
- Unknown data never counts as confirmation.
- The ratio, share and constants are kept for scoring (#44). Checking the
  rules and constants on real data is #151.

## Status

`accepted`
