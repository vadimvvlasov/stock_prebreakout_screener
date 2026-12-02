"""Resistance level from clustered weekly swing highs (spec section 7.3, ADR-005).

The function receives confirmed swing-high prices and one weekly ATR(14)
value. It reads no bars, so it cannot look ahead: the caller supplies only
swing highs known as of the decision week.

Grouping (``ClusterRule``) is separate from level, touch and flag computation
(``find_resistance``), so the rule can be swapped. The default rule is
``SpanClusterRule``: maximal groups whose highest and lowest price differ by
at most 1 ATR. The winner has the most touches; ties go to the higher median,
then the higher lowest member (prices only, so input order never matters).

Invalid input (non-finite or non-positive ATR or price) returns the
no-resistance result. Nothing is dropped, repaired or invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]

MIN_TOUCHES = 2
PLUS_TOUCHES = 3


class ClusterRule(Protocol):
    """Strategy returning candidate clusters as index arrays into ``prices``."""

    def candidates(self, prices: FloatArray, atr: float) -> list[IntArray]: ...


class SpanClusterRule:
    """Maximal groups with ``max - min <= atr`` (pairwise within 1 ATR)."""

    def candidates(self, prices: FloatArray, atr: float) -> list[IntArray]:
        order = np.argsort(prices, kind="stable")
        sorted_prices = prices[order]
        n = len(sorted_prices)
        result: list[IntArray] = []
        prev_end = -1
        for start in range(n):
            within = sorted_prices[start:] - sorted_prices[start] <= atr
            end = start + int(np.count_nonzero(within))
            # A window ending where the previous one ended is a subset of it.
            if end > prev_end:
                result.append(order[start:end])
                prev_end = end
        return result


@dataclass(frozen=True)
class Resistance:
    """Result: ``level`` is None when there is no resistance."""

    level: float | None
    touches: int
    indices: IntArray = field(default_factory=lambda: np.empty(0, dtype=np.int64))
    meets_minimum: bool = False
    is_plus: bool = False


NO_RESISTANCE = Resistance(level=None, touches=0)


def _is_valid(prices: FloatArray, atr: float | None) -> bool:
    if atr is None:
        return False
    try:
        atr = float(atr)
    except (TypeError, ValueError):
        return False
    if not np.isfinite(atr) or atr <= 0:
        return False
    return bool(np.all(np.isfinite(prices)) and np.all(prices > 0))


def _rank(prices: FloatArray, cluster: IntArray) -> tuple[int, float, float]:
    values = prices[cluster]
    return (len(cluster), float(np.median(values)), float(values.min()))


def find_resistance(
    swing_high_prices: FloatArray,
    atr: float | None,
    rule: ClusterRule | None = None,
) -> Resistance:
    """Cluster swing highs by ``rule`` and return the resistance (ADR-005).

    ``indices`` are positions in ``swing_high_prices``, in ascending price order.
    """
    prices = np.asarray(swing_high_prices, dtype=np.float64)
    if prices.ndim != 1:
        raise ValueError(f"swing_high_prices must be 1-D, got {prices.ndim}-D")
    if len(prices) < MIN_TOUCHES or not _is_valid(prices, atr):
        return NO_RESISTANCE
    rule = rule or SpanClusterRule()
    clusters = rule.candidates(prices, float(atr))  # type: ignore[arg-type]
    if not clusters:
        return NO_RESISTANCE
    best = max(clusters, key=lambda c: _rank(prices, c))
    touches = len(best)
    if touches < MIN_TOUCHES:
        return NO_RESISTANCE
    return Resistance(
        level=float(np.median(prices[best])),
        touches=touches,
        indices=best.astype(np.int64),
        meets_minimum=True,
        is_plus=touches >= PLUS_TOUCHES,
    )
