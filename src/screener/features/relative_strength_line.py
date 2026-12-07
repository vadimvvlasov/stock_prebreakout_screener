"""Relative strength (RS) line ``Stock / ETF`` on weekly closes (ADR-008).

For each benchmark (spec section 8.3):

- ``distance = 1 - ratio[t] / max(ratio over the last 52 weeks)``, a fraction.
  ``distance <= 0.10`` passes, ``distance <= 0.05`` sets ``bonus``. Both are
  inclusive, no epsilon.
- ``slope`` = OLS slope of ``log(ratio)`` on the week index over the last
  ``base_weeks`` weeks (log units per week). ``slope >= -tolerance`` passes.

Inputs are weekly closes (split-adjusted, no dividends, same mode for stock
and ETF), 1-D, on one shared weekly calendar and of equal length, otherwise
``ValueError``. The decision week is the last element. Only past values are
read, so appending later weeks gives the result for the new decision week.

Status: ``ok``; ``unavailable`` (not supplied; fails only if mandatory);
``invalid`` (too few weeks, ``base_weeks`` outside 13..52 or longer than the
series, or a NaN, infinite or non-positive close in the 52-week window). An
unusable stock gives ``passed`` False and ``None`` numbers: every supplied
benchmark is ``invalid``, a not-supplied one stays ``unavailable``, so no
benchmark is ``ok`` when ``stock_valid`` is False. Nothing is filled.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
Status = Literal["ok", "unavailable", "invalid"]

MAX_WINDOW_WEEKS = 52
MIN_BASE_WEEKS = 13
MAX_BASE_WEEKS = 52
DISTANCE_LIMIT = 0.10
BONUS_DISTANCE_LIMIT = 0.05
SLOPE_TOLERANCE = 0.0
DEFAULT_MANDATORY = ("spy", "sector")
DEFAULT_OPTIONAL = ("industry",)


@dataclass(frozen=True)
class RsLineComparison:
    """RS line check against one benchmark."""

    name: str
    status: Status
    mandatory: bool
    distance: float | None
    slope: float | None
    distance_ok: bool
    slope_ok: bool
    bonus: bool
    passed: bool


@dataclass(frozen=True)
class RsLineResult:
    """Outcome of the RS line check over all benchmarks."""

    stock_valid: bool
    benchmarks: Mapping[str, RsLineComparison]
    passed: bool


def _prepare(name: str, closes: object) -> FloatArray:
    arr = np.asarray(closes, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got {arr.ndim}-D")
    return arr


def _usable(closes: FloatArray, base_weeks: int) -> bool:
    """Enough weeks, and every close of the 52-week window finite and positive."""
    if base_weeks < MIN_BASE_WEEKS or base_weeks > MAX_BASE_WEEKS:
        return False
    if closes.size < MAX_WINDOW_WEEKS:
        return False
    window = closes[-MAX_WINDOW_WEEKS:]
    return bool(np.all(np.isfinite(window)) and np.all(window > 0))


def _distance(ratio: FloatArray) -> float:
    window = ratio[-MAX_WINDOW_WEEKS:]
    top = float(window.max())
    return (top - float(window[-1])) / top


def _slope(ratio: FloatArray, base_weeks: int) -> float:
    y = np.log(ratio[-base_weeks:])
    x = np.arange(base_weeks, dtype=np.float64)
    x_c = x - x.mean()
    return float(np.dot(x_c, y - y.mean()) / np.dot(x_c, x_c))


def _empty(name: str, status: Status, mandatory: bool) -> RsLineComparison:
    return RsLineComparison(
        name, status, mandatory, None, None, False, False, False, False
    )


def _compare(
    name: str,
    stock: FloatArray,
    etf: FloatArray | None,
    mandatory: bool,
    stock_ok: bool,
    base_weeks: int,
    tolerance: float,
) -> RsLineComparison:
    if etf is None:
        return _empty(name, "unavailable", mandatory)
    if not _usable(etf, base_weeks):
        return _empty(name, "invalid", mandatory)
    if not stock_ok:
        return _empty(name, "invalid", mandatory)
    ratio = stock / etf
    distance = _distance(ratio)
    slope = _slope(ratio, base_weeks)
    distance_ok = distance <= DISTANCE_LIMIT
    slope_ok = slope >= -tolerance
    return RsLineComparison(
        name,
        "ok",
        mandatory,
        distance,
        slope,
        distance_ok,
        slope_ok,
        distance <= BONUS_DISTANCE_LIMIT,
        distance_ok and slope_ok,
    )


def relative_strength_line(
    stock_close: FloatArray,
    benchmark_closes: Mapping[str, FloatArray | None],
    base_weeks: int,
    *,
    tolerance: float = SLOPE_TOLERANCE,
    mandatory: tuple[str, ...] = DEFAULT_MANDATORY,
    optional: tuple[str, ...] = DEFAULT_OPTIONAL,
) -> RsLineResult:
    """Distance from the 52-week RS maximum and RS slope over the base.

    ``benchmark_closes`` maps a benchmark name to its weekly closes, or
    ``None`` when not available. Names missing from the mapping are
    unavailable; names not in ``mandatory`` or ``optional`` are ignored.
    ``base_weeks`` is the base length in weekly rows ending at the decision
    week (chosen by the caller).
    """
    if not np.isfinite(tolerance) or tolerance < 0:
        raise ValueError(f"tolerance must be finite and >= 0, got {tolerance}")
    stock = _prepare("stock_close", stock_close)
    arrays: dict[str, FloatArray | None] = {}
    for name in (*mandatory, *optional):
        raw = benchmark_closes.get(name)
        if raw is None:
            arrays[name] = None
            continue
        arr = _prepare(name, raw)
        if arr.shape != stock.shape:
            raise ValueError(
                f"shape mismatch: stock_close {stock.shape}, {name} {arr.shape}"
            )
        arrays[name] = arr

    stock_ok = _usable(stock, base_weeks)
    comparisons = {
        name: _compare(
            name, stock, arr, name in mandatory, stock_ok, base_weeks, tolerance
        )
        for name, arr in arrays.items()
    }
    # Unavailable fails only if mandatory; invalid fails always.
    passed = stock_ok and all(
        (c.status == "ok" and c.passed)
        or (c.status == "unavailable" and not c.mandatory)
        for c in comparisons.values()
    )
    return RsLineResult(stock_valid=stock_ok, benchmarks=comparisons, passed=passed)
