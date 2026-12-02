# ADR-004: Prior impulse window is the longest qualifying window

## Context

Spec section 6 asks for an upward impulse in the 13 to 26 completed weeks
before the base. Open question Q7: when several segments in that range
qualify, how is one chosen, and how are its swing highs and lows evaluated?
The detector (`src/screener/features/prior_impulse.py`, task #31) must return
one window per ticker and base start, deterministically, with no look-ahead.

## Decision

For base start week `b` the window ends at `e = b - 1`. Candidate windows have
length `L` from 13 to 26 and start `s = e - L + 1`. A window qualifies when
`s >= 0`, all High, Low and Close in `s..e` are finite and positive with
`High >= Low`, `trend_ok(close)[e]` is True, and the swing points known as of
`e` (`confirm_idx <= e`) with `extreme_idx >= s` include at least 2 swing
highs and at least 2 swing lows, each series strictly rising in time order.

Selection rule: among qualifying windows of the same ticker and base start,
choose the longest (largest `L`, which is the earliest start).

- Lengths are unique per base start, so no tie between windows remains.
- A tie on swing prices (equal consecutive swing highs or lows) means "not
  rising", never "rising".
- No minimum percentage gain is applied.

## Alternatives

- Shortest qualifying window: it always starts close to the base and can keep
  a good-looking recent stretch while ignoring a longer, equally valid trend;
  it makes the impulse length depend on the latest noise.
- Window with the most swing points: ties are common (counts are small
  integers), so it needs a second rule, and it favours long windows anyway.
- Best score (for example slope or gain): needs a formula, a weighting and a
  threshold that the spec does not give; hard to test and easy to overfit.
  Studying scored rules is follow-up #135.

## Consequences

The result is deterministic and simple to test and explain: the impulse is
the longest rising structure that ends right before the base. Long windows
can include an early weaker stretch as long as the swing structure stays
strictly rising. The 2-swing minimum is a v1 choice and, with alternative
selection rules, is revisited in #135.

## Status

accepted
