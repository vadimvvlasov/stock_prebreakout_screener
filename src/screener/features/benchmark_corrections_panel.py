"""Benchmark corrections for one ticker on a decision date, read from a panel.

Steps (#159, ADR-012, ADR-003):

1. Resolve ``spy``, ``sector`` and ``industry`` ETFs as of the decision date
   through the injected resolver.
2. Decision week ``t`` = last panel week with ``week_end <= decision_date``
   (``panel_weeks.weeks_until``). Only weeks ``0..t`` are used; a week still
   in progress on the decision date is never used. Incomplete ticker-weeks
   become ``NaN`` in close, high and low. Nothing is filled or skipped.
3. Stock weekly closes; per available benchmark its weekly closes and its
   swing points, detected on that ETF's own single-row high/low cut (so the
   points are ticker 0, as ``benchmark_corrections`` requires).
4. Call ``benchmark_corrections`` (#41) unchanged with ``threshold``,
   ``ratio`` and ``lookback_weeks`` passed through.

A resolved ETF that is not in the panel is passed as unavailable with reason
``not_in_panel``. No completed week on the decision date gives
``corrections is None``. Caller errors raise ``ValueError``: stock ticker not
in the panel, panel mode other than ``split_adjusted``.

``PanelCorrectionsSource`` is the ``CorrectionsSource`` of ``score_panel``
(#168): it caches results per ``(ticker, decision_date)`` and benchmark swing
points per ``(etf, decision_date)``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

import numpy as np

from screener.calendars.protocol import IsoWeek
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode
from screener.features.benchmark_corrections import (
    DEFAULT_LOOKBACK_WEEKS,
    DEFAULT_RATIO,
    DEFAULT_THRESHOLD,
    CorrectionsResult,
    FloatArray,
    benchmark_corrections,
)
from screener.features.benchmark_resolver import ReasonSource, ResolvedBenchmark
from screener.features.panel_weeks import weeks_until
from screener.features.relative_strength_line_panel import (
    NOT_IN_PANEL,
    BenchmarkResolving,
)
from screener.features.swing_points import SwingPoints, detect_swing_points

REQUIRED_MODE = AdjustmentMode.SPLIT_ADJUSTED

SwingDetector = Callable[[FloatArray, FloatArray], SwingPoints]
# (etf ticker, number of weeks 0..t) -> swing points of that ETF on the cut.
EtfSwings = Callable[[str, int], SwingPoints]


@dataclass(frozen=True)
class PanelCorrectionsResult:
    """Corrections result plus which ETF was used per benchmark, or why none was.

    ``benchmarks[name].etf_ticker`` is the resolved ETF (kept also when it is
    ``not_in_panel``). ``decision_week`` and ``corrections`` are ``None`` when
    no panel week has ended on the decision date.
    """

    ticker: str
    decision_date: dt.date
    decision_week: IsoWeek | None
    benchmarks: Mapping[str, ResolvedBenchmark]
    corrections: CorrectionsResult | None


def _check_panel(weekly: WeeklyPanel, ticker: str) -> None:
    if weekly.mode != REQUIRED_MODE:
        raise ValueError(
            f"weekly panel mode must be {REQUIRED_MODE.value}, got {weekly.mode}"
        )
    if ticker not in weekly.tickers:
        raise ValueError(f"stock ticker {ticker!r} not in the weekly panel")


def _row_cut(weekly: WeeklyPanel, values: np.ndarray, row: int, n: int) -> FloatArray:
    """First ``n`` weeks of one ticker's field; incomplete weeks become ``NaN``."""
    field = np.asarray(values[row, :n], dtype=np.float64)
    complete = np.asarray(weekly.complete[row, :n], dtype=bool)
    return np.where(complete, field, np.nan)


def etf_swings(
    weekly: WeeklyPanel,
    etf: str,
    n: int,
    detector: SwingDetector = detect_swing_points,
) -> SwingPoints:
    """Swing points of ``etf`` on weeks ``0..n-1`` as a single-row (ticker 0) cut."""
    row = weekly.tickers.index(etf)
    high = _row_cut(weekly, weekly.high, row, n)[np.newaxis, :]
    low = _row_cut(weekly, weekly.low, row, n)[np.newaxis, :]
    return detector(high, low)


def _corrections_from_panel(
    weekly: WeeklyPanel,
    ticker: str,
    decision_date: dt.date,
    resolver: BenchmarkResolving,
    swings_of: EtfSwings,
    threshold: float,
    ratio: float,
    lookback_weeks: int,
) -> PanelCorrectionsResult:
    _check_panel(weekly, ticker)
    resolution = resolver.resolve(ticker, decision_date)
    n = weeks_until(weekly, decision_date)

    benchmarks: dict[str, ResolvedBenchmark] = {}
    usable: dict[str, str] = {}  # benchmark name -> ETF ticker in the panel
    for name, resolved in resolution.benchmarks.items():
        etf = resolved.etf_ticker
        if etf is not None and etf not in weekly.tickers:
            resolved = replace(
                resolved, reason=NOT_IN_PANEL, reason_source=ReasonSource.PANEL
            )
        benchmarks[name] = resolved
        if resolved.available and etf is not None:
            usable[name] = etf

    if n == 0:
        return PanelCorrectionsResult(ticker, decision_date, None, benchmarks, None)

    closes: dict[str, FloatArray | None] = {}
    swings: dict[str, SwingPoints | None] = {}
    for name, etf in usable.items():
        closes[name] = _row_cut(weekly, weekly.close, weekly.tickers.index(etf), n)
        swings[name] = swings_of(etf, n)

    stock = _row_cut(weekly, weekly.close, weekly.tickers.index(ticker), n)
    corrections = benchmark_corrections(
        stock,
        closes,
        swings,
        t=n - 1,
        threshold=threshold,
        ratio=ratio,
        lookback_weeks=lookback_weeks,
    )
    return PanelCorrectionsResult(
        ticker, decision_date, weekly.weeks[n - 1], benchmarks, corrections
    )


def benchmark_corrections_from_panel(
    weekly: WeeklyPanel,
    ticker: str,
    decision_date: dt.date,
    resolver: BenchmarkResolving,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    ratio: float = DEFAULT_RATIO,
    lookback_weeks: int = DEFAULT_LOOKBACK_WEEKS,
) -> PanelCorrectionsResult:
    """Stock drawdown vs SPY, sector and industry ETF corrections on a date."""
    return _corrections_from_panel(
        weekly,
        ticker,
        decision_date,
        resolver,
        lambda etf, n: etf_swings(weekly, etf, n),
        threshold,
        ratio,
        lookback_weeks,
    )


class PanelCorrectionsSource:
    """``CorrectionsSource`` (#168) backed by ``benchmark_corrections_from_panel``.

    Results are cached per ``(ticker, decision_date)`` and benchmark swing
    points per ``(etf, decision_date)``, so the scorer can call ``get`` once
    per window without recomputation.
    """

    def __init__(
        self,
        weekly: WeeklyPanel,
        resolver: BenchmarkResolving,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        ratio: float = DEFAULT_RATIO,
        lookback_weeks: int = DEFAULT_LOOKBACK_WEEKS,
        swing_detector: SwingDetector = detect_swing_points,
    ) -> None:
        self._weekly = weekly
        self._resolver = resolver
        self._threshold = threshold
        self._ratio = ratio
        self._lookback_weeks = lookback_weeks
        self._detector = swing_detector
        self._results: dict[tuple[str, dt.date], PanelCorrectionsResult] = {}
        self._swings: dict[tuple[str, dt.date], SwingPoints] = {}

    def result(self, ticker: str, decision_date: dt.date) -> PanelCorrectionsResult:
        """Full result with the resolved benchmarks; cached."""
        key = (ticker, decision_date)
        if key not in self._results:
            self._results[key] = _corrections_from_panel(
                self._weekly,
                ticker,
                decision_date,
                self._resolver,
                lambda etf, n: self._etf_swings(etf, n, decision_date),
                self._threshold,
                self._ratio,
                self._lookback_weeks,
            )
        return self._results[key]

    def get(self, ticker: str, decision_date: dt.date) -> CorrectionsResult | None:
        return self.result(ticker, decision_date).corrections

    def _etf_swings(self, etf: str, n: int, decision_date: dt.date) -> SwingPoints:
        key = (etf, decision_date)
        if key not in self._swings:
            self._swings[key] = etf_swings(self._weekly, etf, n, self._detector)
        return self._swings[key]
