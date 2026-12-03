# ADR-015: Score formulas and weight redistribution

## Context

Spec section 18, question 12 (Q12): what are the point formulas inside each of
the six scoring groups, and what normalization applies when a benchmark is
missing? The scorer (`src/screener/features/score.py`, task #44) takes already
computed feature results and reads no bars. Wiring it to the panel is #168,
calibrating weights and curves on backtest results is #169. The numbers below
are a fixed deterministic starting point, not tuned values.

## Decision

Each group yields a fraction `f` in `[0, 1]` of its maximum. Group points are
`f * effective_weight`, clipped to `[0, effective_weight]`. Total is the sum of
group points (0..100). Weights live in one constant, `DEFAULT_WEIGHTS`, and are
injected into the combiner. `ramp(x; zero, full)` is linear from 0 at `zero`
to 1 at `full`, clipped to `[0, 1]`, and 0 when `x` is None, NaN or infinite.

Groups, weights and formulas (percentages are the share of the group):

1. Relative strength, 30. Inputs: `OutperformanceResult` (spec 8.2) and
   `RsLineResult` (spec 8.3).
   - `out_b = mean over the two horizons of ramp(margin; 0, 0.10)` per
     benchmark. A margin of 0 or less gives 0 (spec: strictly outperform).
   - `rs_b = 0.4 * distance_ok + 0.4 * slope_ok + 0.2 * bonus` per benchmark
     (bonus = within 5% of the 52-week RS maximum).
   - `f = 0.5 * mean_b(out_b) + 0.5 * mean_b(rs_b)`.
   - Averaging set: SPY and sector always (missing or not `ok` counts 0,
     unknown is never good). The industry ETF joins only when it is supplied
     (status not `unavailable`); a supplied but `invalid` industry counts 0.
     An absent industry ETF is therefore neutral: perfect SPY and sector reach
     30, and the result flags `industry_absent`.
   - No input: neither result exists with a valid stock.
2. Base structure and quality, 25. Inputs: base depth of the chosen window
   (`BaseWindows.depth`), `RisingLows`, `Resistance`.
   - depth 28% (7 pts): `ramp(depth; 0.25, 0.10)`.
   - rising lows 32% (8 pts): `5/8 * positive_share + 3/8 * slope_ok`, 0 when
     there are too few lows.
   - resistance 40% (10 pts): 0 without a level, 0.6 with 2 touches, 1.0 with
     3 or more touches.
   - No input: no depth, no valid lows and no resistance level.
3. Price position and resistance proximity, 15. Input: `PricePositionResult`.
   - `f = 2/3 * ramp(position; 0.5, 1.0) + 1/3 * near_resistance` (10 and 5
     pts). Not `ok` gives 0 and no input.
4. Volume behaviour, 15. Input: `VolumeBehaviourResult` (ADR-011).
   - `f = 0.4 * ramp(up_down_ratio; 1.0, 1.5) + 1/3 * declining_share +
     4/15 * ramp(mean_pullback_rel; 1.0, 0.8)` (6, 5 and 4 pts). A missing
     share or pullback volume (no pullbacks) contributes 0. Status other than
     `ok` gives 0 and no input.
5. Volatility and pullback contraction, 10. Inputs:
   `VolatilityContractionResult` (ADR-010), `PullbackDepth`.
   - `f = 0.6 * ramp(ratio; 1.0, 0.6) + 0.4 * decreasing_share` (6 and 4 pts).
     Each part is 0 when its status is not `ok`. No input when neither is `ok`.
6. Resilience in market corrections, 5. Input: `CorrectionsResult` (ADR-012).
   - Per tested benchmark: share of its tested corrections that passed. `f` is
     the mean over benchmarks with status `tested`; an `invalid` benchmark
     counts 0; `not_testable` and `unavailable` ones are skipped.

Missing input and redistribution:

- Missing, NaN or invalid input (None, `insufficient`, `invalid`) gives the
  group 0 points, keeps its weight, and lists it in `no_input`. Nothing is
  filled and the scorer never raises on missing input.
- Only a resilience group with `CorrectionsResult.testable == False` is
  dropped: its weight is spread over the other five in proportion to their
  weights, i.e. each is multiplied by `100 / 95`: 31.58, 26.32, 15.79, 15.79,
  10.53 (sum 100). It is listed in `redistributed`, carries no penalty, and
  perfect inputs still give 100.
- Resilience tested and failed is not redistributed: it scores low inside its 5
  points. Resilience input missing altogether (None) is "no input", not "not
  testable", and keeps its weight.
- No other group is ever redistributed.

## Alternatives

- Redistribute every group with missing input: a stock with unknown volume
  data would score as well as one with good data, which counts unknown as good.
- Score the industry ETF as a fixed third of the group and give 0 when absent:
  punishes stocks whose industry has no ETF mapping.
- Hard thresholds only (pass or fail points): equal scores for very different
  margins, which contradicts spec 8.2 (larger margin raises the rating).
- Tuned curves now: needs backtest results, deferred to #169.

## Consequences

Scores are explainable by hand and reproducible. Curve endpoints and sub-shares
are untuned guesses and will change in #169, which should only need new
constants or a different `GroupScorer`. A group formula can be replaced without
touching the combiner. Mandatory pass/fail filters (#45) are separate and not
applied here.

## Status

accepted
