"""Benchmark outperformance for one ticker on a decision date, read from a panel.

Steps (#141, ADR-007, ADR-003):

1. Resolve ``spy``, ``sector`` and ``industry`` ETFs as of the decision date
   through the injected resolver.
2. Decision day ``d`` = last daily-panel date ``<= decision_date``
   (``panel_days.days_until``; a weekend or holiday uses the previous
   session). Only days ``0..d`` are passed on. Nothing is filled; ``NaN``
   stays ``NaN``. The daily panel is used, not the ``WeeklyPanel``, because
   ADR-007 counts the horizons in trading sessions.
3. Call ``benchmark_outperformance`` (#35) unchanged with ``horizons`` passed
   through. Too short history, leading ``NaN`` (a young ETF) or a ``NaN``
   close at ``t`` or ``t-N`` become ``invalid`` there; there is no fallback
   to another benchmark.

A resolved ETF that is not in the panel is passed as unavailable with reason
``not_in_panel``. A decision date before the first panel date gives
``outperformance is None``. Caller errors raise ``ValueError``: stock ticker
not in the panel, panel mode other than ``split_adjusted``.

``PanelOutperformanceSource`` is the ``OutperformanceSource`` of
``score_panel`` (#168): it caches results per ``(ticker, decision_date)``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, replace

import numpy as np

from screener.data.panel_loader import Panel
from screener.domain.enums import AdjustmentMode
from screener.features.benchmark_outperformance import (
    DEFAULT_HORIZONS,
    FloatArray,
    OutperformanceResult,
    benchmark_outperformance,
)
from screener.features.benchmark_resolver import ReasonSource, ResolvedBenchmark
from screener.features.panel_days import days_until
from screener.features.relative_strength_line_panel import (
    NOT_IN_PANEL,
    BenchmarkResolving,
)

REQUIRED_MODE = AdjustmentMode.SPLIT_ADJUSTED


@dataclass(frozen=True)
class PanelOutperformanceResult:
    """Outperformance result plus which ETF was used per benchmark, or why none was.

    ``benchmarks[name].etf_ticker`` is the resolved ETF (kept also when it is
    ``not_in_panel``). ``decision_day`` and ``outperformance`` are ``None``
    when the decision date is before the first panel date.
    """

    ticker: str
    decision_date: dt.date
    decision_day: dt.date | None
    benchmarks: Mapping[str, ResolvedBenchmark]
    outperformance: OutperformanceResult | None


def _check_panel(daily: Panel, ticker: str) -> None:
    if daily.mode != REQUIRED_MODE:
        raise ValueError(
            f"daily panel mode must be {REQUIRED_MODE.value}, got {daily.mode}"
        )
    if ticker not in daily.tickers:
        raise ValueError(f"stock ticker {ticker!r} not in the daily panel")


def _closes(daily: Panel, ticker: str, n: int) -> FloatArray:
    """First ``n`` daily closes of one ticker; ``NaN`` stays ``NaN``."""
    return np.asarray(daily.close[daily.tickers.index(ticker), :n], dtype=np.float64)


def _in_panel(daily: Panel, resolved: ResolvedBenchmark) -> ResolvedBenchmark:
    """Mark a resolved ETF that the panel does not hold as ``not_in_panel``."""
    etf = resolved.etf_ticker
    if etf is not None and etf not in daily.tickers:
        return replace(resolved, reason=NOT_IN_PANEL, reason_source=ReasonSource.PANEL)
    return resolved


def benchmark_outperformance_from_panel(
    daily: Panel,
    ticker: str,
    decision_date: dt.date,
    resolver: BenchmarkResolving,
    *,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
) -> PanelOutperformanceResult:
    """Stock returns vs SPY, sector and industry ETF returns on a date."""
    _check_panel(daily, ticker)
    resolution = resolver.resolve(ticker, decision_date)
    benchmarks = {
        name: _in_panel(daily, resolved)
        for name, resolved in resolution.benchmarks.items()
    }
    n = days_until(daily, decision_date)
    if n == 0:
        return PanelOutperformanceResult(ticker, decision_date, None, benchmarks, None)

    closes: dict[str, FloatArray | None] = {
        name: (
            _closes(daily, resolved.etf_ticker, n)
            if resolved.available and resolved.etf_ticker is not None
            else None
        )
        for name, resolved in benchmarks.items()
    }
    outperformance = benchmark_outperformance(
        _closes(daily, ticker, n), closes, horizons=horizons
    )
    return PanelOutperformanceResult(
        ticker, decision_date, daily.dates[n - 1], benchmarks, outperformance
    )


class PanelOutperformanceSource:
    """``OutperformanceSource`` (#168) backed by the panel wrapper.

    Results are cached per ``(ticker, decision_date)``, so the scorer can call
    ``get`` once per window without resolving or recomputing again.
    """

    def __init__(
        self,
        daily: Panel,
        resolver: BenchmarkResolving,
        *,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
    ) -> None:
        self._daily = daily
        self._resolver = resolver
        self._horizons = horizons
        self._results: dict[tuple[str, dt.date], PanelOutperformanceResult] = {}

    def result(self, ticker: str, decision_date: dt.date) -> PanelOutperformanceResult:
        """Full result with the resolved benchmarks; cached."""
        key = (ticker, decision_date)
        if key not in self._results:
            self._results[key] = benchmark_outperformance_from_panel(
                self._daily,
                ticker,
                decision_date,
                self._resolver,
                horizons=self._horizons,
            )
        return self._results[key]

    def get(self, ticker: str, decision_date: dt.date) -> OutperformanceResult | None:
        return self.result(ticker, decision_date).outperformance
