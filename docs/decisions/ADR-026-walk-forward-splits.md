# ADR-026: Walk-forward split rule

## Context

Q20 asks for the walk-forward procedure used when optimizing weights (task #58,
splitter part only; metrics stay with #55 / ADR-024). The splitter must be
deterministic, take explicit dates, and never let a fold touch the final
out-of-sample (OOS) range.

## Decision

- Ranges are `DateRange(start, end)` with both endpoints inclusive. A range
  with `start > end` is invalid; a one-day range has `start == end`.
- All sizes (`train_days`, `validation_days`, `step_days`, `gap_days`) are in
  calendar days, not trading days. The splitter takes plain dates and does not
  read the trading calendar.
- A gap (purge/embargo) of `gap_days >= 0` is supported and must be passed
  explicitly. Train ends `gap_days` calendar days before validation starts:
  `validation_start = train_end + gap_days + 1`. With `gap_days = 0` the ranges
  are adjacent.
- Fold `i` (0-based): `train_end_i = start + train_days - 1 + i * step_days`.
  Expanding mode: `train_start = start`. Rolling mode: `train_start =
  train_end_i - train_days + 1`. Validation is
  `[train_end_i + gap_days + 1, + validation_days - 1]`.
- `step_days >= validation_days`, so validation ranges never overlap and are in
  time order.
- The OOS range is `[oos_start, end]`. The last validation end must be strictly
  before `oos_start` (adjacent is allowed).
- Configuration is explicit: `start, end, oos_start, fold_count, step_days,
  train_days, validation_days, gap_days, mode`. No defaults. `fold_count >= 1`.
- Any invalid, overlapping or non-fitting configuration raises `ValueError`
  naming the offending ranges. Folds are never truncated or dropped.
- Output is a frozen dataclass with a tuple of folds and the OOS range.

## Alternatives

- Trading-day units: rejected, would need the calendar (out of scope) and
  make the splitter non-pure.
- Half-open ranges: rejected, project date ranges elsewhere are inclusive.
- Optional gap defaulting to 0: rejected, hides a strategy choice.

## Consequences

Pure and trivially testable. Calendar-day windows may contain a varying number
of trading days. Choosing actual dates and weights stays with #60.

## Status

`accepted`
