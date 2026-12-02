"""Position of the last daily close in the base range and distance to resistance (ADR-009).

Spec section 9:

- ``position = (daily_close - lowest_low) / (highest_high - lowest_low)``, a
  fraction, not rounded, not clipped. ``position >= 0.75`` passes, inclusive,
  no epsilon. A close above the high gives more than 1.0, below the low a
  negative value.
- ``distance = (resistance - daily_close) / resistance``, a fraction.
  ``distance <= 0.05`` sets ``near_resistance`` (inclusive, no epsilon). A close
  above the level gives a negative distance, ``near_resistance`` and
  ``above_resistance`` True. The distance is a bonus and never part of ``passed``.

``lowest_low`` and ``highest_high`` are the weekly extremes of the base window
and ``daily_close`` the last completed daily close, all supplied by the caller.

Status: ``ok``; ``invalid`` (``highest_high <= lowest_low``, or a NaN,
infinite or non-positive ``lowest_low``, ``highest_high`` or ``daily_close``):
``position`` None and ``passed`` False. A missing or unusable ``resistance``
gives ``distance`` None and ``near_resistance`` False, the position test is
unaffected. Pure function of its scalar inputs, nothing is filled.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

Status = Literal["ok", "invalid"]

POSITION_LIMIT = 0.75
PROXIMITY_LIMIT = 0.05


@dataclass(frozen=True)
class PricePositionResult:
    """Position test and resistance proximity for one candidate."""

    status: Status
    position: float | None
    passed: bool
    distance: float | None
    near_resistance: bool
    above_resistance: bool


@dataclass(frozen=True)
class PositionCheck:
    """Mandatory position test."""

    status: Status
    position: float | None
    passed: bool


@dataclass(frozen=True)
class ResistanceProximity:
    """Bonus distance to resistance."""

    distance: float | None
    near_resistance: bool
    above_resistance: bool


def _positive(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > 0


def check_position(
    lowest_low: float, highest_high: float, daily_close: float
) -> PositionCheck:
    """Position of the close inside the base range and the ``>= 0.75`` test."""
    if not (
        _positive(lowest_low) and _positive(highest_high) and _positive(daily_close)
    ):
        return PositionCheck("invalid", None, False)
    if highest_high <= lowest_low:
        return PositionCheck("invalid", None, False)
    position = (daily_close - lowest_low) / (highest_high - lowest_low)
    return PositionCheck("ok", position, position >= POSITION_LIMIT)


def resistance_proximity(
    resistance: float | None, daily_close: float
) -> ResistanceProximity:
    """Distance from the close to the resistance level (ADR-009)."""
    if not (_positive(resistance) and _positive(daily_close)):
        return ResistanceProximity(None, False, False)
    assert resistance is not None
    distance = (resistance - daily_close) / resistance
    return ResistanceProximity(
        distance, distance <= PROXIMITY_LIMIT, daily_close > resistance
    )


def price_position(
    lowest_low: float,
    highest_high: float,
    daily_close: float,
    resistance: float | None,
) -> PricePositionResult:
    """Compose the mandatory position test and the resistance proximity bonus."""
    check = check_position(lowest_low, highest_high, daily_close)
    prox = resistance_proximity(resistance, daily_close)
    return PricePositionResult(
        check.status,
        check.position,
        check.passed,
        prox.distance,
        prox.near_resistance,
        prox.above_resistance,
    )
