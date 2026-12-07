"""Score inputs per base window, read from the weekly and daily panels (#168).

Three separate units:

1. ``decision_week_features``: everything that does not depend on the window,
   computed once per decision date. Decision week ``t`` = last weekly-panel
   week with ``week_end <= decision_date`` (same rule as #144 and #163).
   Weekly fields are cut to weeks ``0..t`` and incomplete ticker-weeks become
   ``NaN`` (nothing is filled). On that cut: swing points (#29), weekly
   ATR(14) and ATR% (#28). Daily close = the daily-panel close on the last
   daily date ``<= decision_date``; a ``NaN`` close stays ``NaN`` (no fallback
   to an earlier day).
2. ``ScoreInputsBuilder``: one window -> ``ScoreInputs`` (#44, ADR-015) by
   calling the feature functions unchanged. Outperformance and corrections
   come from injected sources; the defaults return ``None``.
3. ``PanelWindowScorer``: the ``WindowScoring`` protocol of #163, window
   score = ``score_candidate(inputs).total``.

``score_candidates_from_panel`` runs ``select_best_window_from_panel`` with
that scorer and returns, per ticker, the chosen window with its inputs and
``ScoreResult``. Frozen base boundaries are out of scope (#166): the live
window as of the decision week is scored.

Caller errors raise ``ValueError``: a panel mode other than
``split_adjusted``, different ``snapshot_hash`` of the two panels, or a
weekly-panel ticker missing from the daily panel.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from screener.calendars.protocol import IsoWeek
from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode
from screener.features.atr import atr
from screener.features.base_windows import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_WEEKS,
    DEFAULT_MIN_WEEKS,
    UNAVAILABLE,
    BaseWindows,
    FloatArray,
)
from screener.features.benchmark_corrections import CorrectionsResult
from screener.features.benchmark_outperformance import OutperformanceResult
from screener.features.best_window_panel import (
    PanelBestWindow,
    ScoredWindowRef,
    select_best_window_from_panel,
)
from screener.features.price_position import price_position
from screener.features.pullback_depth import pullback_depth_contraction
from screener.features.relative_strength_line_panel import (
    BenchmarkResolving,
    relative_strength_line_from_panel,
)
from screener.features.resistance import find_resistance
from screener.features.rising_lows import check_rising_lows
from screener.features.score import (
    DEFAULT_SCORERS,
    DEFAULT_WEIGHTS,
    GroupScorer,
    ScoreInputs,
    ScoreResult,
    score_candidate,
)
from screener.features.swing_points import SwingPoints, detect_swing_points
from screener.features.swing_window import swings_in_window
from screener.features.volatility_contraction import volatility_contraction
from screener.features.volume_behaviour import volume_behaviour

REQUIRED_MODE = AdjustmentMode.SPLIT_ADJUSTED
ATR_PERIOD = 14


# --- injected sources -----------------------------------------------------------


class OutperformanceSource(Protocol):
    def get(
        self, ticker: str, decision_date: dt.date
    ) -> OutperformanceResult | None: ...


class CorrectionsSource(Protocol):
    def get(self, ticker: str, decision_date: dt.date) -> CorrectionsResult | None: ...


class NoOutperformance:
    """Default source: no outperformance input (scored as missing, ADR-015)."""

    def get(self, ticker: str, decision_date: dt.date) -> OutperformanceResult | None:
        return None


class NoCorrections:
    """Default source: no corrections input (resilience in ``no_input``)."""

    def get(self, ticker: str, decision_date: dt.date) -> CorrectionsResult | None:
        return None


# --- 1. per decision date -------------------------------------------------------


@dataclass(frozen=True)
class DecisionWeekFeatures:
    """Window-independent inputs for one decision date; rows = weekly tickers.

    ``n_weeks`` weeks ``0..t`` are used (0 before the first completed week).
    ``close``, ``volume`` and ``atr_pct`` are shaped ``(tickers, n_weeks)``;
    ``atr`` (at ``t``) and ``daily_close`` are shaped ``(tickers,)``.
    """

    decision_date: dt.date
    decision_week: IsoWeek | None
    n_weeks: int
    close: FloatArray
    volume: FloatArray
    atr: FloatArray
    atr_pct: FloatArray
    swings: SwingPoints
    daily_close: FloatArray

    @property
    def decision_idx(self) -> int:
        return self.n_weeks - 1


def _weeks_until(weekly: WeeklyPanel, decision_date: dt.date) -> int:
    return sum(1 for end in weekly.week_end if end <= decision_date)


def _cut(weekly: WeeklyPanel, values: np.ndarray, n: int) -> FloatArray:
    """First ``n`` weeks of a field; incomplete ticker-weeks become ``NaN``."""
    field = np.asarray(values[:, :n], dtype=np.float64)
    complete = np.asarray(weekly.complete[:, :n], dtype=bool)
    return np.where(complete, field, np.nan)


def _daily_close(
    weekly: WeeklyPanel, daily: Panel, decision_date: dt.date
) -> FloatArray:
    """Close on the last daily date ``<= decision_date``; ``NaN`` stays ``NaN``."""
    n_days = sum(1 for day in daily.dates if day <= decision_date)
    if n_days == 0:
        return np.full(len(weekly.tickers), np.nan)
    rows = [daily.tickers.index(t) for t in weekly.tickers]
    return np.asarray(daily.close[rows, n_days - 1], dtype=np.float64)


def decision_week_features(
    weekly: WeeklyPanel, daily: Panel, decision_date: dt.date
) -> DecisionWeekFeatures:
    """Swing points, weekly ATR and daily close as of ``decision_date``."""
    n = _weeks_until(weekly, decision_date)
    high = _cut(weekly, weekly.high, n)
    low = _cut(weekly, weekly.low, n)
    close = _cut(weekly, weekly.close, n)
    atr_values, atr_pct = atr(high, low, close, ATR_PERIOD)
    atr_at_t = atr_values[:, n - 1] if n else np.full(high.shape[0], np.nan)
    return DecisionWeekFeatures(
        decision_date=decision_date,
        decision_week=weekly.weeks[n - 1] if n else None,
        n_weeks=n,
        close=close,
        volume=_cut(weekly, weekly.volume, n),
        atr=np.asarray(atr_at_t, dtype=np.float64),
        atr_pct=atr_pct,
        swings=detect_swing_points(high, low),
        daily_close=_daily_close(weekly, daily, decision_date),
    )


# --- 2. per window --------------------------------------------------------------


def _optional(value: float) -> float | None:
    return value if math.isfinite(value) else None


class ScoreInputsBuilder:
    """Builds ``ScoreInputs`` for one ticker and window from the feature modules."""

    def __init__(
        self,
        weekly: WeeklyPanel,
        resolver: BenchmarkResolving,
        outperformance: OutperformanceSource,
        corrections: CorrectionsSource,
    ) -> None:
        self._weekly = weekly
        self._resolver = resolver
        self._outperformance = outperformance
        self._corrections = corrections

    def build(
        self,
        features: DecisionWeekFeatures,
        row: int,
        window: ScoredWindowRef,
    ) -> ScoreInputs:
        ticker = self._weekly.tickers[row]
        t = features.decision_idx
        length = window.duration_weeks
        weekly_atr = _optional(float(features.atr[row]))
        swings = swings_in_window(features.swings, row, window.start_idx, t)

        resistance = find_resistance(swings.high_prices, weekly_atr)
        return ScoreInputs(
            outperformance=self._outperformance.get(ticker, features.decision_date),
            rs_line=relative_strength_line_from_panel(
                self._weekly, ticker, features.decision_date, length, self._resolver
            ).rs_line,
            resistance=resistance,
            base_depth=window.depth,
            rising_lows=check_rising_lows(
                swings.low_prices, swings.low_idx, weekly_atr
            ),
            price_position=price_position(
                window.lowest_low,
                window.highest_high,
                float(features.daily_close[row]),
                resistance.level,
            ),
            volume=volume_behaviour(features.close[row], features.volume[row], length),
            volatility=volatility_contraction(features.atr_pct[row], length),
            pullback=pullback_depth_contraction(
                swings.high_prices, swings.high_idx, swings.low_prices, swings.low_idx
            ),
            corrections=self._corrections.get(ticker, features.decision_date),
        )


# --- 3. WindowScoring -----------------------------------------------------------


def _check_panels(weekly: WeeklyPanel, daily: Panel) -> None:
    for name, mode in (("weekly", weekly.mode), ("daily", daily.mode)):
        if mode != REQUIRED_MODE:
            raise ValueError(
                f"{name} panel mode must be {REQUIRED_MODE.value}, got {mode}"
            )
    if weekly.snapshot_hash != daily.snapshot_hash:
        raise ValueError(
            "weekly and daily panels come from different snapshots: "
            f"{weekly.snapshot_hash!r} != {daily.snapshot_hash!r}"
        )
    missing = [t for t in weekly.tickers if t not in daily.tickers]
    if missing:
        raise ValueError(
            f"weekly-panel tickers missing from the daily panel: {missing}"
        )


class PanelWindowScorer:
    """``WindowScoring`` (#163): window score = ``score_candidate(...).total``.

    Window-independent features are computed once per decision date and
    reused, so the result does not depend on the order windows are scored in.
    """

    def __init__(
        self,
        weekly: WeeklyPanel,
        daily: Panel,
        resolver: BenchmarkResolving,
        *,
        outperformance: OutperformanceSource | None = None,
        corrections: CorrectionsSource | None = None,
        weights: Mapping[str, float] = DEFAULT_WEIGHTS,
        scorers: Sequence[GroupScorer] = DEFAULT_SCORERS,
    ) -> None:
        _check_panels(weekly, daily)
        self._weekly = weekly
        self._daily = daily
        self._rows = {ticker: row for row, ticker in enumerate(weekly.tickers)}
        self._builder = ScoreInputsBuilder(
            weekly,
            resolver,
            outperformance or NoOutperformance(),
            corrections or NoCorrections(),
        )
        self._weights = weights
        self._scorers = scorers
        self._features: dict[dt.date, DecisionWeekFeatures] = {}

    def features(self, decision_date: dt.date) -> DecisionWeekFeatures:
        if decision_date not in self._features:
            self._features[decision_date] = decision_week_features(
                self._weekly, self._daily, decision_date
            )
        return self._features[decision_date]

    def inputs(
        self, ticker: str, decision_date: dt.date, window: ScoredWindowRef
    ) -> ScoreInputs:
        return self._builder.build(
            self.features(decision_date), self._rows[ticker], window
        )

    def score_inputs(self, inputs: ScoreInputs) -> ScoreResult:
        return score_candidate(inputs, self._weights, self._scorers)

    def result(
        self, ticker: str, decision_date: dt.date, window: ScoredWindowRef
    ) -> ScoreResult:
        return self.score_inputs(self.inputs(ticker, decision_date, window))

    def score(
        self, ticker: str, decision_date: dt.date, window: ScoredWindowRef
    ) -> float | None:
        return self.result(ticker, decision_date, window).total


# --- panel entry point ----------------------------------------------------------


@dataclass(frozen=True)
class TickerScore:
    """Chosen window of one ticker with its inputs and score, or all ``None``."""

    ticker: str
    window: ScoredWindowRef | None
    inputs: ScoreInputs | None
    result: ScoreResult | None


@dataclass(frozen=True)
class PanelScores:
    """Best-window selection plus one ``TickerScore`` per ticker, in panel order."""

    best: PanelBestWindow
    tickers: tuple[TickerScore, ...]


def _chosen_window(windows: BaseWindows, row: int, col: int) -> ScoredWindowRef:
    return ScoredWindowRef(
        duration_weeks=int(windows.lengths[col]),
        start_idx=int(windows.start_idx[row, col]),
        highest_high=float(windows.highest_high[row, col]),
        lowest_low=float(windows.lowest_low[row, col]),
        depth=float(windows.depth[row, col]),
    )


def _ticker_score(
    scorer: PanelWindowScorer, best: PanelBestWindow, row: int
) -> TickerScore:
    ticker = best.tickers[row]
    col = int(best.best.column_idx[row])
    if col == UNAVAILABLE:
        return TickerScore(ticker, None, None, None)
    window = _chosen_window(best.windows, row, col)
    inputs = scorer.inputs(ticker, best.decision_date, window)
    return TickerScore(ticker, window, inputs, scorer.score_inputs(inputs))


def score_candidates_from_panel(
    weekly: WeeklyPanel,
    daily: Panel,
    decision_date: dt.date,
    resolver: BenchmarkResolving,
    *,
    outperformance: OutperformanceSource | None = None,
    corrections: CorrectionsSource | None = None,
    weights: Mapping[str, float] = DEFAULT_WEIGHTS,
    scorers: Sequence[GroupScorer] = DEFAULT_SCORERS,
    min_weeks: int = DEFAULT_MIN_WEEKS,
    max_weeks: int = DEFAULT_MAX_WEEKS,
    max_depth: float = DEFAULT_MAX_DEPTH,
) -> PanelScores:
    """Score every eligible window, choose one per ticker, return its score."""
    scorer = PanelWindowScorer(
        weekly,
        daily,
        resolver,
        outperformance=outperformance,
        corrections=corrections,
        weights=weights,
        scorers=scorers,
    )
    best = select_best_window_from_panel(
        weekly,
        decision_date,
        scorer,
        min_weeks=min_weeks,
        max_weeks=max_weeks,
        max_depth=max_depth,
    )
    return PanelScores(
        best=best,
        tickers=tuple(
            _ticker_score(scorer, best, row) for row in range(len(best.tickers))
        ),
    )
