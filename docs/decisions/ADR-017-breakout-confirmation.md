# ADR-017: Breakout confirmation uses same-week ATR, the frozen level and inclusive comparisons

## Context

Spec sections 13 and 14 define a confirmed breakout: a completed week closes
at least 0.5 Weekly ATR(14) above resistance, and its volume is at least
1.5 times the average weekly volume of the previous 10 weeks, without the
breakout week. The spec leaves open which week's ATR is used, which
resistance level, whether the comparisons are inclusive, how missing or
incomplete weeks in the 10-week average are treated and whether earlier
weeks affect later ones. Spec 15.2 says ATR and resistance are fixed "by
data available at the moment of the signal". The function is
`src/screener/features/breakout_confirmation.py` (task #47); building the
daily `weekly_confirmed` input of #46 from panels is #181. Spec section 18
has no question on this rule, so `open-questions.md` does not change.

## Decision

- Input arrays are shaped `(tickers, weeks)`, one column per completed
  calendar week of `WeeklyPanel`, oldest first.
- ATR: Weekly ATR from `screener.features.atr.atr` on the weekly bars, taken
  at the confirming week itself (`atr[:, w]`). It includes that week's true
  range, which is known at the weekly close, the signal time (spec 15.2). The
  period (14) is the caller's choice.
- Resistance: the frozen level of ADR-014, `FrozenBase.resistance` on the
  last session of week `w` (`week_end[w]`). The function only reads it.
- Price: `close >= resistance + 0.5 * atr`, inclusive ("at least").
- Volume: `volume[w] >= 1.5 * mean(volume[w-10 .. w-1])`, inclusive. Week
  `w` is never in its own average.
- The average needs all 10 prior weeks: each complete, with a finite volume
  `>= 0`. Otherwise it is NaN and the volume condition fails. No skipping,
  no shorter window, no filling. Fewer than 10 prior weeks gives NaN too.
- An average of 0, or a week `w` volume that is NaN, infinite, 0 or
  negative, fails the volume condition.
- An ATR or resistance that is NaN, infinite, 0 or negative makes
  `required_close` NaN and fails the price condition; so does a NaN or
  infinite close.
- `confirmed = price_ok & volume_ok & complete`. Only completed weeks
  confirm; an unfinished week has no column after `resample_weekly`.
- No memory: each week is evaluated on its own. A ticker may confirm in
  several weeks and a failed week does not block a later one. The first
  confirmation and the candidate gate are #46.
- The multiples (0.5, 1.5) and the lookback (10) are named defaults
  (`DEFAULT_BUFFER_ATR`, `DEFAULT_VOLUME_MULTIPLE`, `DEFAULT_LOOKBACK_WEEKS`)
  and can be overridden.

## Alternatives

- ATR of the previous week: avoids the breakout week's own wide range
  inflating the buffer, but the spec ties ATR to the data available at the
  signal, which includes the closed week. Rejected for a simpler, single
  "as of week w" rule.
- Live (not frozen) resistance: the breakout itself can move the level, which
  is the retroactive change ADR-014 prevents.
- Strict comparisons: the spec says "at least" / "not less than".
- Averaging over the available prior weeks when some are missing: a shorter
  or gappy baseline is unknown input dressed as known; rejected per the
  shared convention that unknown input never passes.
- Confirm only once per ticker here: duplicates #46, which already keeps the
  first confirmation.

## Consequences

The rule is deterministic and look-ahead free: the result for week `w` uses
only weeks `0..w`. A wide breakout week raises its own ATR and so its buffer,
which makes confirmation slightly harder on very large single-week moves.
Ten clean weeks of history are needed before any confirmation, and the first
14 weekly bars never confirm because Weekly ATR(14) is still NaN.

## Status

accepted
