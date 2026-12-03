"""Stock drawdown versus benchmark drawdown during benchmark corrections.

Rules are fixed in ADR-012. Summary:

- ``dd = 1 - close[trough_week] / close[peak_week]`` on weekly closes, the same
  two weeks for stock and benchmark.
- A correction starts at the first week ``w`` where the close is at least
  ``threshold`` (7.5%) below the close of the latest swing high known at ``w``
  (``confirm_idx <= w``) that lies after the previous trough.
- It ends at the first confirmed swing low at or after the start week. With no
  confirmed low it is ``ongoing``: reported, never tested.
- The stock passes a correction when ``stock_dd <= ratio * benchmark_dd``
  (ratio 0.8). A benchmark passes when every tested correction in the window
  passes. No tested correction means ``not_testable``: no penalty.

Only swing points with ``confirm_idx <= t`` and closes up to ``t`` are used, so
appending later weeks never changes the result for ``t``. Benchmark swing
points must be single-ticker (ticker 0). Nothing is filled or interpolated.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from screener.features.swing_points import KIND_HIGH, KIND_LOW, WIDTH, SwingPoints

FloatArray = NDArray[np.float64]
BenchmarkStatus = Literal["tested", "not_testable", "unavailable", "invalid"]
CorrectionStatus = Literal["tested", "ongoing", "invalid"]

DEFAULT_THRESHOLD = 0.075
DEFAULT_RATIO = 0.8
DEFAULT_LOOKBACK_WEEKS = 52
DEFAULT_MANDATORY = ("spy", "sector")
DEFAULT_OPTIONAL = ("industry",)
# Absorbs float rounding at exact boundaries (7.5% start, 0.8 ratio).
TOLERANCE = 1e-9


@dataclass(frozen=True)
class Correction:
    """A detected correction. ``trough_week`` is None while ongoing."""

    peak_week: int
    start_week: int
    trough_week: int | None


@dataclass(frozen=True)
class CorrectionResult:
    """One correction with its drawdowns; drawdowns are None if unusable."""

    peak_week: int
    trough_week: int | None
    status: CorrectionStatus
    benchmark_drawdown: float | None
    stock_drawdown: float | None
    passed: bool


@dataclass(frozen=True)
class BenchmarkCorrectionResult:
    name: str
    status: BenchmarkStatus
    mandatory: bool
    corrections: tuple[CorrectionResult, ...]
    passed: bool


@dataclass(frozen=True)
class CorrectionsResult:
    benchmarks: Mapping[str, BenchmarkCorrectionResult]
    testable: bool
    passed: bool


def _valid(x: float) -> bool:
    return bool(np.isfinite(x) and x > 0)


def _prepare(name: str, closes: object) -> FloatArray:
    arr = np.asarray(closes, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got {arr.ndim}-D")
    return arr


def detect_corrections(
    close: FloatArray,
    swings: SwingPoints,
    t: int,
    threshold: float = DEFAULT_THRESHOLD,
) -> tuple[Correction, ...]:
    """Detect corrections in ``close[: t + 1]`` using swings known at ``t``."""
    known = swings.known_as_of(t)
    is_high = known.kind == KIND_HIGH
    high_extreme = known.extreme_idx[is_high]
    high_confirm = known.confirm_idx[is_high]
    low_extreme = known.extreme_idx[known.kind == KIND_LOW]

    found: list[Correction] = []
    prev_trough = -1
    w = 0
    while w <= t:
        eligible = high_extreme[(high_extreme > prev_trough) & (high_confirm <= w)]
        if eligible.size == 0:
            w += 1
            continue
        peak = int(eligible.max())
        peak_close = close[peak]
        # An invalid peak close starts a correction at once so it is reported
        # as invalid instead of being skipped silently.
        started = not _valid(peak_close) or (
            bool(np.isfinite(close[w]))
            and 1.0 - close[w] / peak_close >= threshold - TOLERANCE
        )
        if not started:
            w += 1
            continue
        lows = low_extreme[low_extreme >= w]
        if lows.size == 0:
            found.append(Correction(peak, w, None))
            break
        trough = int(lows.min())
        found.append(Correction(peak, w, trough))
        prev_trough = trough
        w = trough + 1
    return tuple(found)


def _drawdown(close: FloatArray, peak: int, trough: int) -> float | None:
    if not (_valid(close[peak]) and _valid(close[trough])):
        return None
    return float(1.0 - close[trough] / close[peak])


def _evaluate_correction(
    c: Correction, stock: FloatArray, bench: FloatArray, ratio: float
) -> CorrectionResult:
    if c.trough_week is None:
        # Peak validity is not needed for an ongoing correction's report.
        return CorrectionResult(c.peak_week, None, "ongoing", None, None, False)
    bench_dd = _drawdown(bench, c.peak_week, c.trough_week)
    stock_dd = _drawdown(stock, c.peak_week, c.trough_week)
    if bench_dd is None or stock_dd is None:
        return CorrectionResult(
            c.peak_week, c.trough_week, "invalid", bench_dd, stock_dd, False
        )
    passed = stock_dd <= ratio * bench_dd + TOLERANCE
    return CorrectionResult(
        c.peak_week, c.trough_week, "tested", bench_dd, stock_dd, passed
    )


def _in_window(c: Correction, t: int, lookback_weeks: int) -> bool:
    if c.trough_week is None:
        return True
    return t - lookback_weeks < c.trough_week + WIDTH <= t


def _evaluate_benchmark(
    name: str,
    mandatory: bool,
    bench: FloatArray | None,
    swings: SwingPoints | None,
    stock: FloatArray,
    t: int,
    threshold: float,
    ratio: float,
    lookback_weeks: int,
) -> BenchmarkCorrectionResult:
    if bench is None or swings is None:
        return BenchmarkCorrectionResult(name, "unavailable", mandatory, (), False)
    detected = detect_corrections(bench, swings, t, threshold)
    results = tuple(
        _evaluate_correction(c, stock, bench, ratio)
        for c in detected
        if _in_window(c, t, lookback_weeks)
    )
    if any(r.status == "invalid" for r in results):
        return BenchmarkCorrectionResult(name, "invalid", mandatory, results, False)
    tested = [r for r in results if r.status == "tested"]
    if not tested:
        return BenchmarkCorrectionResult(name, "not_testable", mandatory, results, True)
    return BenchmarkCorrectionResult(
        name, "tested", mandatory, results, all(r.passed for r in tested)
    )


def benchmark_corrections(
    stock_close: FloatArray,
    benchmark_closes: Mapping[str, FloatArray | None],
    benchmark_swings: Mapping[str, SwingPoints | None],
    *,
    t: int | None = None,
    threshold: float = DEFAULT_THRESHOLD,
    ratio: float = DEFAULT_RATIO,
    lookback_weeks: int = DEFAULT_LOOKBACK_WEEKS,
    mandatory: tuple[str, ...] = DEFAULT_MANDATORY,
    optional: tuple[str, ...] = DEFAULT_OPTIONAL,
) -> CorrectionsResult:
    """Test the stock's drawdown in every benchmark correction up to week ``t``.

    Arrays are weekly closes of equal length; ``t`` defaults to the last week.
    A benchmark missing from either mapping, or mapped to ``None``, is
    ``unavailable``. Names not in ``mandatory`` or ``optional`` are ignored.
    """
    if threshold <= 0 or ratio < 0 or lookback_weeks < 1:
        raise ValueError("threshold > 0, ratio >= 0 and lookback_weeks >= 1 required")
    stock = _prepare("stock_close", stock_close)
    n = stock.size
    decision = n - 1 if t is None else t
    if not 0 <= decision < n:
        raise ValueError(f"t must be in [0, {n - 1}], got {t}")

    results: dict[str, BenchmarkCorrectionResult] = {}
    for name in (*mandatory, *optional):
        raw = benchmark_closes.get(name)
        swings = benchmark_swings.get(name)
        bench: FloatArray | None = None
        if raw is not None and swings is not None:
            bench = _prepare(name, raw)
            if bench.shape != stock.shape:
                raise ValueError(
                    f"shape mismatch: stock_close {stock.shape}, {name} {bench.shape}"
                )
            if swings.n_weeks != n:
                raise ValueError(
                    f"{name} swings cover {swings.n_weeks} weeks, closes {n}"
                )
            if np.any(swings.ticker != 0):
                raise ValueError(f"{name} swings must be single-ticker (ticker 0)")
        results[name] = _evaluate_benchmark(
            name,
            name in mandatory,
            bench,
            swings,
            stock,
            decision,
            threshold,
            ratio,
            lookback_weeks,
        )

    usable = all(
        r.status in ("tested", "not_testable")
        or (r.status == "unavailable" and not r.mandatory)
        for r in results.values()
    )
    passed = usable and all(r.passed for r in results.values() if r.status == "tested")
    testable = any(r.status == "tested" for r in results.values())
    return CorrectionsResult(benchmarks=results, testable=testable, passed=passed)
