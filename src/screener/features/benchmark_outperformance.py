"""Stock return versus benchmark returns over 6 and 12 months (daily closes).

Definitions (spec: the stock must beat every available benchmark on both
horizons):

- Horizons are fixed in trading sessions: 6 months = 126 sessions, 12 months
  = 252 sessions (21 sessions per month). Sessions, not calendar dates, so the
  result does not depend on holidays or the decision weekday.
- ``ret[N] = close[t] / close[t-N] - 1`` where ``t`` is the decision session,
  the last element of the arrays (last completed daily close). Stock and
  benchmark closes use the same adjustment mode: split-adjusted, no dividends;
  ``Adj Close`` is never used.
- ``margin[N] = stock_ret[N] - benchmark_ret[N]``.
- A horizon passes only if every available benchmark has ``margin > 0``
  (strictly; a margin of exactly 0 fails). ``passed`` needs both horizons.

Benchmark status:

- ``ok``: usable.
- ``unavailable``: not supplied (``None`` or absent). A mandatory benchmark
  (SPY, sector ETF) that is unavailable makes ``passed`` False; an optional one
  (industry ETF) is left out of the pass test and does not fail the stock.
- ``invalid``: supplied but unusable (fewer than ``max(horizons) + 1``
  sessions, or NaN, infinite or non-positive close at ``t`` or ``t-N``).
  ``passed`` is False. Nothing is filled or interpolated.

A stock that is unusable in the same sense gives ``passed`` False and no
returns or margins (``None``). Unknown never passes.

All series must be 1-D, aligned on the same session calendar and of equal
length; otherwise ``ValueError``. Only ``close[t-N]`` and ``close[t]`` are
read, so appending later sessions and moving ``t`` gives the result for that
new ``t`` with no look-ahead.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
Status = Literal["ok", "unavailable", "invalid"]

HORIZON_6M = 126
HORIZON_12M = 252
DEFAULT_HORIZONS = (HORIZON_6M, HORIZON_12M)
DEFAULT_MANDATORY = ("spy", "sector")
DEFAULT_OPTIONAL = ("industry",)


@dataclass(frozen=True)
class BenchmarkComparison:
    """Comparison against one benchmark; dicts are keyed by horizon sessions."""

    name: str
    status: Status
    mandatory: bool
    returns: Mapping[int, float | None]
    margins: Mapping[int, float | None]
    passed_by_horizon: Mapping[int, bool]


@dataclass(frozen=True)
class OutperformanceResult:
    """Outcome of the benchmark outperformance check."""

    horizons: tuple[int, ...]
    stock_valid: bool
    stock_returns: Mapping[int, float | None]
    benchmarks: Mapping[str, BenchmarkComparison]
    passed_by_horizon: Mapping[int, bool]
    passed: bool


def _prepare(name: str, closes: object) -> FloatArray:
    arr = np.asarray(closes, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got {arr.ndim}-D")
    return arr


def _returns(closes: FloatArray, horizons: tuple[int, ...]) -> dict[int, float] | None:
    """Return per horizon, or None if any horizon is unusable."""
    if closes.size < max(horizons) + 1:
        return None
    last = closes[-1]
    out: dict[int, float] = {}
    for n in horizons:
        first = closes[-1 - n]
        if not (np.isfinite(first) and np.isfinite(last) and first > 0 and last > 0):
            return None
        out[n] = float(last / first - 1.0)
    return out


def _none_map(horizons: tuple[int, ...]) -> dict[int, None]:
    return {n: None for n in horizons}


def _compare(
    name: str,
    closes: FloatArray | None,
    mandatory: bool,
    stock_ret: dict[int, float] | None,
    horizons: tuple[int, ...],
) -> BenchmarkComparison:
    fail = {n: False for n in horizons}
    if closes is None:
        return BenchmarkComparison(
            name,
            "unavailable",
            mandatory,
            _none_map(horizons),
            _none_map(horizons),
            fail,
        )
    bench_ret = _returns(closes, horizons)
    if bench_ret is None:
        return BenchmarkComparison(
            name, "invalid", mandatory, _none_map(horizons), _none_map(horizons), fail
        )
    if stock_ret is None:
        return BenchmarkComparison(
            name, "ok", mandatory, dict(bench_ret), _none_map(horizons), fail
        )
    margins = {n: stock_ret[n] - bench_ret[n] for n in horizons}
    passed = {n: margins[n] > 0 for n in horizons}
    return BenchmarkComparison(name, "ok", mandatory, dict(bench_ret), margins, passed)


def benchmark_outperformance(
    stock_close: FloatArray,
    benchmark_closes: Mapping[str, FloatArray | None],
    *,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
    mandatory: tuple[str, ...] = DEFAULT_MANDATORY,
    optional: tuple[str, ...] = DEFAULT_OPTIONAL,
) -> OutperformanceResult:
    """Compare the stock's ``horizons``-session returns with each benchmark.

    ``benchmark_closes`` maps a benchmark name to its closes, or ``None`` when
    it is not available. Names missing from the mapping are unavailable;
    names not in ``mandatory`` or ``optional`` are ignored.
    """
    if not horizons or any(n < 1 for n in horizons):
        raise ValueError(f"horizons must be positive session counts, got {horizons}")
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

    stock_ret = _returns(stock, horizons)
    comparisons = {
        name: _compare(name, arr, name in mandatory, stock_ret, horizons)
        for name, arr in arrays.items()
    }
    # Unavailable fails only if mandatory; invalid fails always.
    usable = all(
        c.status == "ok" or (c.status == "unavailable" and not c.mandatory)
        for c in comparisons.values()
    )
    passed_by_horizon = {
        n: stock_ret is not None
        and usable
        and all(
            c.passed_by_horizon[n] for c in comparisons.values() if c.status == "ok"
        )
        for n in horizons
    }
    return OutperformanceResult(
        horizons=horizons,
        stock_valid=stock_ret is not None,
        stock_returns=dict(stock_ret) if stock_ret is not None else _none_map(horizons),
        benchmarks=comparisons,
        passed_by_horizon=passed_by_horizon,
        passed=all(passed_by_horizon.values()),
    )
