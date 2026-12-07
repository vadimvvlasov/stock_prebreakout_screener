"""RS line for one ticker on a decision date, read from a ``WeeklyPanel``.

Steps:

1. Resolve ``spy``, ``sector`` and ``industry`` ETFs as of the decision date
   through the injected resolver.
2. Decision week = last panel week whose ``week_end <= decision date``. Only
   weeks up to and including it are used, so a panel built with a later
   ``as_of`` gives the same result (no look-ahead). A week still in progress
   on the decision date is never used.
3. Cut the stock and ETF weekly closes out of the panel (incomplete
   ticker-weeks stay ``NaN``; nothing is filled or skipped) and call
   ``relative_strength_line`` (#36, ADR-008) unchanged.

A resolved ETF that is not in the panel is passed as unavailable with reason
``not_in_panel``. Caller errors raise ``ValueError``: stock ticker not in the
panel, panel mode other than ``split_adjusted`` (ADR-007, ADR-008).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Protocol

import numpy as np

from screener.calendars.protocol import IsoWeek
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode
from screener.features.benchmark_resolver import (
    BenchmarkResolution,
    ReasonSource,
    ResolvedBenchmark,
)
from screener.features.relative_strength_line import (
    SLOPE_TOLERANCE,
    FloatArray,
    RsLineResult,
    relative_strength_line,
)

NOT_IN_PANEL = "not_in_panel"
REQUIRED_MODE = AdjustmentMode.SPLIT_ADJUSTED


class BenchmarkResolving(Protocol):
    def resolve(self, ticker: str, on: dt.date) -> BenchmarkResolution: ...


@dataclass(frozen=True)
class PanelRsLineResult:
    """RS line result plus which ETF was used per benchmark, or why none was.

    ``benchmarks[name].etf_ticker`` is the resolved ETF (kept also when it is
    ``not_in_panel``); ``reason`` is set whenever the benchmark was not
    supplied to the RS line.
    """

    ticker: str
    decision_date: dt.date
    decision_week: IsoWeek | None
    benchmarks: Mapping[str, ResolvedBenchmark]
    rs_line: RsLineResult

    @property
    def passed(self) -> bool:
        return self.rs_line.passed


def _check_panel(weekly: WeeklyPanel, ticker: str) -> int:
    if weekly.mode != REQUIRED_MODE:
        raise ValueError(
            f"weekly panel mode must be {REQUIRED_MODE.value}, got {weekly.mode}"
        )
    if ticker not in weekly.tickers:
        raise ValueError(f"stock ticker {ticker!r} not in the weekly panel")
    return weekly.tickers.index(ticker)


def _weeks_until(weekly: WeeklyPanel, decision_date: dt.date) -> int:
    """Number of leading panel weeks with ``week_end <= decision_date``."""
    return sum(1 for end in weekly.week_end if end <= decision_date)


def _closes(weekly: WeeklyPanel, row: int, n: int) -> FloatArray:
    close = np.asarray(weekly.close[row, :n], dtype=np.float64)
    complete = np.asarray(weekly.complete[row, :n], dtype=bool)
    return np.where(complete, close, np.nan)


def relative_strength_line_from_panel(
    weekly: WeeklyPanel,
    ticker: str,
    decision_date: dt.date,
    base_weeks: int,
    resolver: BenchmarkResolving,
    *,
    tolerance: float = SLOPE_TOLERANCE,
) -> PanelRsLineResult:
    """RS line of ``ticker`` against SPY, sector and industry ETF on a date."""
    row = _check_panel(weekly, ticker)
    resolution = resolver.resolve(ticker, decision_date)
    n = _weeks_until(weekly, decision_date)
    decision_week = weekly.weeks[n - 1] if n else None

    benchmarks: dict[str, ResolvedBenchmark] = {}
    closes: dict[str, FloatArray | None] = {}
    for name, resolved in resolution.benchmarks.items():
        etf = resolved.etf_ticker
        if etf is not None and etf not in weekly.tickers:
            resolved = replace(
                resolved, reason=NOT_IN_PANEL, reason_source=ReasonSource.PANEL
            )
        benchmarks[name] = resolved
        closes[name] = (
            _closes(weekly, weekly.tickers.index(etf), n)
            if resolved.available and etf is not None
            else None
        )

    rs_line = relative_strength_line(
        _closes(weekly, row, n), closes, base_weeks, tolerance=tolerance
    )
    return PanelRsLineResult(ticker, decision_date, decision_week, benchmarks, rs_line)
