# ADR-005: Resistance cluster is a maximal 1-ATR span group with the most touches

## Context

Spec section 7.3 says swing highs belong to one resistance level when the
distance between them fits within 1 weekly ATR(14), and the level is the median
of the grouped highs. Open question Q1: how are overlapping clusters grouped,
and how is "at most 1 ATR" checked (pairwise, relative to the median, or
another way)? The function (`src/screener/features/resistance.py`, task #32)
must be deterministic and independent of input order.

## Decision

Input: confirmed weekly swing-high prices (caller selects them, no look-ahead
inside the function) and one weekly ATR(14) value `atr`.

- A group of highs is a valid cluster when **every pair** is within `atr`,
  that is `max - min <= atr` (pairwise check, inclusive). Two highs exactly
  1 ATR apart cluster; any distance above 1 ATR does not. In one dimension
  the pairwise check equals the span check.
- Candidate clusters are the **maximal** valid clusters: sort the prices, and
  for each lowest member take every following price while `price - lowest <= atr`.
  Clusters that are subsets of another candidate are dropped. Candidates may
  overlap (chain A-B-C with A-B and B-C within 1 ATR but A-C not gives
  {A,B} and {B,C}); a high is never chained transitively.
- The resistance is the candidate with the **most touches**. Ties: the
  candidate with the **higher median**, then the higher lowest member. All
  tie-breaks use prices only, so the result does not depend on input order.
- Level is the median of the chosen cluster (even count: mean of the two
  middle values). Touches is its size. `meets_minimum` is touches >= 2,
  `is_plus` is touches >= 3.
- No resistance (no level, 0 touches, flags false) when fewer than 2 highs are
  given or the best cluster has fewer than 2 touches.
- Invalid input (ATR NaN, infinite, <= 0 or missing; any price NaN, infinite
  or <= 0) gives the no-resistance result. Nothing is dropped or repaired.
- The grouping rule is a separate swappable component (`ClusterRule`); the
  level, touch and flag computation does not depend on which rule is used.

## Alternatives

- Relative to the median (each high within 1 ATR of the cluster median): the
  median shifts as members join, so the result depends on the order of
  assignment or needs iteration; rejected as not deterministic by construction.
- Transitive chaining (single linkage): A-B-C would merge although A and C are
  more than 1 ATR apart, which breaks the spec wording "distance between them".
- Partition into disjoint clusters (greedy from the lowest high): the result
  depends on where the scan starts and can split a stronger group.
- Tie-break by recency: needs indices or dates, which the function does not
  receive; price-only tie-breaks keep it order-independent.

## Consequences

- A high may count toward more than one candidate, but only one is reported.
- Higher median wins a tie, a deliberately conservative (higher) resistance.
- Highs between the two clusters of a chain are not lost: the winning cluster
  is complete within 1 ATR.
- The rule is O(n log n) and needs no iteration.

## Status

`accepted`
