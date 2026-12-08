"""Mandatory checks per weekly-panel ticker and daily session (#181, ADR-018).

``mandatory.py`` (#45) leaves "which window, live or frozen boundaries" to
the caller. This module is that caller for the panels (ADR-014, ADR-018):

* Boundary week ``bw[i, d]``: the weekly snapshot whose window ticker ``i``
  uses on day ``d``. Not frozen on ``d``: ``live.snapshot_week_idx[d]``
  (#166, the last week with ``week_end < d``). Frozen on ``d``: the week
  carried into the freeze day, ``live.snapshot_week_idx[freeze_day_idx[i]]``;
  later snapshots do not change it. ``UNAVAILABLE`` when there is no week.
* Window-dependent inputs (base windows, best window, prior impulse, weekly
  ATR, resistance, rising lows, RS line) come from the injected
  ``WindowChecksSource`` for decision date ``week_end[bw]``.
* Everything else is as of day ``d``: daily close and volume rows ``0..d``
  (check 1); ``price_position`` (#37) of the day's close in the day's
  ``frozen`` lowest low / highest high, with the day's ``frozen`` resistance
  (check 6); outperformance (#141, check 7) and corrections (#159, check 9)
  from the injected sources called with ``daily.dates[d]``.
* ``bw == UNAVAILABLE``: no window exists, so the window-dependent fields are
  ``None`` and the daily sources are not called either (checks 7 and 9
  ``unknown``); the day cannot pass anyway (check 3 ``unknown``).

``evaluate_mandatory_checks`` (#45) is called unchanged on every ticker-day.

``ScoredWeekSource`` is the default source: it runs
``score_candidates_from_panel`` (#168) once per decision date and serves both
the weekly snapshot (#166) and the window checks from that one result, so the
two always describe the same window.

Rows follow ``weekly.tickers``, columns follow ``daily.dates``. Caller errors
raise ``ValueError``: the ``check_panels`` cases, boundaries built for other
tickers or dates, and window checks whose length is not the number of
weekly tickers. No file, network or clock is read; inputs are not mutated.
"""

from __future__ import annotations

import datetime as dt
import functools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import pandas as pd

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.features.base_freeze_panel import (
    PanelFrozenBase,
    WeeklySnapshot,
    check_boundaries,
    snapshot_from_scores,
)
from screener.features.base_windows import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_WEEKS,
    DEFAULT_MIN_WEEKS,
    UNAVAILABLE,
    BaseWindows,
    BoolArray,
    FloatArray,
    IntArray,
)
from screener.features.best_window import BestWindow
from screener.features.panel_checks import check_panels
from screener.features.panel_days import daily_field
from screener.features.panel_weeks import weekly_field
from screener.features.price_position import price_position
from screener.features.prior_impulse import PriorImpulse, detect_prior_impulse
from screener.features.relative_strength_line import RsLineResult
from screener.features.relative_strength_line_panel import BenchmarkResolving
from screener.features.resistance import Resistance
from screener.features.rising_lows import RisingLows
from screener.features.score import DEFAULT_SCORERS, DEFAULT_WEIGHTS, GroupScorer
from screener.features.score_panel import (
    CorrectionsSource,
    DecisionWeekFeatures,
    InputsCache,
    NoCorrections,
    NoOutperformance,
    OutperformanceSource,
    PanelScores,
    decision_week_features,
    score_candidates_from_panel,
)
from screener.filters.mandatory import (
    MandatoryChecksResult,
    MandatoryInputs,
    evaluate_mandatory_checks,
)

ObjectArray = np.ndarray

# --- window checks --------------------------------------------------------------


@dataclass(frozen=True)
class WindowChecks:
    """Window-dependent part of ``MandatoryInputs`` for one ticker and week.

    Array results are one-row (``mandatory.py`` reads row 0). Every field may
    be ``None``.
    """

    base_windows: BaseWindows | None = None
    best_window: BestWindow | None = None
    prior_impulse: PriorImpulse | None = None
    weekly_atr: float | None = None
    resistance: Resistance | None = None
    rising_lows: RisingLows | None = None
    rs_line: RsLineResult | None = None


class WindowChecksSource(Protocol):
    def window_checks(self, decision_date: dt.date) -> tuple[WindowChecks, ...]: ...


def _row_windows(windows: BaseWindows, row: int) -> BaseWindows:
    keep = slice(row, row + 1)
    return BaseWindows(
        lengths=windows.lengths.copy(),
        start_idx=windows.start_idx[keep].copy(),
        highest_high=windows.highest_high[keep].copy(),
        lowest_low=windows.lowest_low[keep].copy(),
        depth=windows.depth[keep].copy(),
        valid=windows.valid[keep].copy(),
        eligible=windows.eligible[keep].copy(),
    )


def _row_best(best: BestWindow, row: int) -> BestWindow:
    keep = slice(row, row + 1)
    return BestWindow(
        duration_weeks=best.duration_weeks[keep].copy(),
        column_idx=best.column_idx[keep].copy(),
        score=best.score[keep].copy(),
        n_candidates=best.n_candidates[keep].copy(),
    )


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


class ScoredWeekSource:
    """Weekly snapshot and window checks from one ``score_candidates_from_panel``.

    Implements ``WeeklySnapshotSource`` (#166) and ``WindowChecksSource``.
    Scores and ``decision_week_features`` are cached per decision date.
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
        min_weeks: int = DEFAULT_MIN_WEEKS,
        max_weeks: int = DEFAULT_MAX_WEEKS,
        max_depth: float = DEFAULT_MAX_DEPTH,
        inputs_cache: InputsCache | None = None,
    ) -> None:
        self._weekly = weekly
        self._daily = daily
        self._score = functools.partial(
            score_candidates_from_panel,
            weekly,
            daily,
            resolver=resolver,
            outperformance=outperformance,
            corrections=corrections,
            weights=weights,
            scorers=scorers,
            min_weeks=min_weeks,
            max_weeks=max_weeks,
            max_depth=max_depth,
            inputs_cache=inputs_cache,
        )
        self._scores: dict[dt.date, PanelScores] = {}
        self._features: dict[dt.date, DecisionWeekFeatures] = {}

    def scores(self, decision_date: dt.date) -> PanelScores:
        if decision_date not in self._scores:
            self._scores[decision_date] = self._score(decision_date)
        return self._scores[decision_date]

    def _decision_features(self, decision_date: dt.date) -> DecisionWeekFeatures:
        if decision_date not in self._features:
            self._features[decision_date] = decision_week_features(
                self._weekly, self._daily, decision_date
            )
        return self._features[decision_date]

    def snapshot(self, decision_date: dt.date) -> WeeklySnapshot:
        return snapshot_from_scores(self.scores(decision_date))

    def window_checks(self, decision_date: dt.date) -> tuple[WindowChecks, ...]:
        scores = self.scores(decision_date)
        features = self._decision_features(decision_date)
        n = features.n_weeks
        bars = (
            weekly_field(self._weekly, self._weekly.high, n),
            weekly_field(self._weekly, self._weekly.low, n),
            weekly_field(self._weekly, self._weekly.close, n),
        )
        return tuple(
            _row_checks(scores, features, bars, row)
            for row in range(len(scores.tickers))
        )


def _prior_impulse(
    bars: tuple[FloatArray, FloatArray, FloatArray], row: int, base_start: int
) -> PriorImpulse:
    """``detect_prior_impulse`` on row ``row`` of the cut weekly bars."""
    high, low, close = (field[row : row + 1] for field in bars)
    return detect_prior_impulse(
        high, low, close, np.array([base_start], dtype=np.int64)
    )


def _row_checks(
    scores: PanelScores,
    features: DecisionWeekFeatures,
    bars: tuple[FloatArray, FloatArray, FloatArray],
    row: int,
) -> WindowChecks:
    base_windows = _row_windows(scores.best.windows, row)
    best_window = _row_best(scores.best.best, row)
    ticker = scores.tickers[row]
    if ticker.window is None or ticker.inputs is None:
        return WindowChecks(base_windows=base_windows, best_window=best_window)
    return WindowChecks(
        base_windows=base_windows,
        best_window=best_window,
        prior_impulse=_prior_impulse(bars, row, ticker.window.start_idx),
        weekly_atr=_finite(float(features.atr[row])),
        resistance=ticker.inputs.resistance,
        rising_lows=ticker.inputs.rising_lows,
        rs_line=ticker.inputs.rs_line,
    )


# --- boundary week --------------------------------------------------------------


def boundary_week_idx(boundaries: PanelFrozenBase) -> IntArray:
    """Per ticker and day: week whose window is used, ``UNAVAILABLE`` if none."""
    live = np.asarray(boundaries.live.snapshot_week_idx, dtype=np.int64)
    frozen = np.asarray(boundaries.frozen.frozen, dtype=bool)
    freeze_day = np.asarray(boundaries.frozen.freeze_day_idx, dtype=np.int64)
    n_tickers, n_days = frozen.shape
    if n_days == 0:
        return np.full((n_tickers, 0), UNAVAILABLE, dtype=np.int64)
    at_freeze = live[np.where(freeze_day == UNAVAILABLE, 0, freeze_day)]
    return np.where(frozen, at_freeze[:, None], live[None, :]).astype(np.int64)


# --- inputs per ticker-day ------------------------------------------------------


class MandatoryInputsBuilder:
    """``MandatoryInputs`` for one ticker-day of the panels (ADR-018).

    Window checks are fetched once per boundary week and cached.
    """

    def __init__(
        self,
        weekly: WeeklyPanel,
        daily: Panel,
        boundaries: PanelFrozenBase,
        source: WindowChecksSource,
        *,
        outperformance: OutperformanceSource | None = None,
        corrections: CorrectionsSource | None = None,
    ) -> None:
        check_panels(weekly, daily)
        check_boundaries(weekly, daily, boundaries)
        self._weekly = weekly
        self._daily = daily
        self._frozen = boundaries.frozen
        self._source = source
        self._outperformance = outperformance or NoOutperformance()
        self._corrections = corrections or NoCorrections()
        self._close = daily_field(daily, weekly.tickers, daily.close)
        self._volume = daily_field(daily, weekly.tickers, daily.volume)
        self.boundary_week_idx = boundary_week_idx(boundaries)
        self._checks: dict[int, tuple[WindowChecks, ...]] = {}

    def window_checks(self, week: int) -> tuple[WindowChecks, ...]:
        if week not in self._checks:
            checks = tuple(self._source.window_checks(self._weekly.week_end[week]))
            if len(checks) != len(self._weekly.tickers):
                raise ValueError(
                    f"window checks must have {len(self._weekly.tickers)} items "
                    f"(one per weekly ticker), got {len(checks)}"
                )
            self._checks[week] = checks
        return self._checks[week]

    def _daily_frames(self, row: int, day: int) -> tuple[pd.DataFrame, pd.DataFrame]:
        ticker = self._weekly.tickers[row]
        index = pd.Index(self._daily.dates[: day + 1])
        close = pd.DataFrame({ticker: self._close[row, : day + 1]}, index=index)
        volume = pd.DataFrame({ticker: self._volume[row, : day + 1]}, index=index)
        return close, volume

    def inputs(self, row: int, day: int) -> MandatoryInputs:
        daily_close, daily_volume = self._daily_frames(row, day)
        frozen = self._frozen
        position = price_position(
            float(frozen.lowest_low[row, day]),
            float(frozen.highest_high[row, day]),
            float(self._close[row, day]),
            _finite(float(frozen.resistance[row, day])),
        )
        week = int(self.boundary_week_idx[row, day])
        if week == UNAVAILABLE:
            return MandatoryInputs(
                daily_close=daily_close,
                daily_volume=daily_volume,
                price_position=position,
            )
        checks = self.window_checks(week)[row]
        ticker, on = self._weekly.tickers[row], self._daily.dates[day]
        return MandatoryInputs(
            daily_close=daily_close,
            daily_volume=daily_volume,
            base_windows=checks.base_windows,
            best_window=checks.best_window,
            prior_impulse=checks.prior_impulse,
            weekly_atr=checks.weekly_atr,
            resistance=checks.resistance,
            rising_lows=checks.rising_lows,
            price_position=position,
            outperformance=self._outperformance.get(ticker, on),
            rs_line=checks.rs_line,
            corrections=self._corrections.get(ticker, on),
        )


# --- panel entry point ----------------------------------------------------------


@dataclass(frozen=True)
class PanelMandatoryChecks:
    """Checks per ticker and day; arrays shaped ``(tickers, days)``.

    ``results`` holds one ``MandatoryChecksResult`` per ticker-day.
    """

    tickers: tuple[str, ...]
    dates: tuple[dt.date, ...]
    boundary_week_idx: IntArray
    results: ObjectArray
    passed: BoolArray


def mandatory_checks_from_panel(
    weekly: WeeklyPanel,
    daily: Panel,
    boundaries: PanelFrozenBase,
    source: WindowChecksSource,
    *,
    outperformance: OutperformanceSource | None = None,
    corrections: CorrectionsSource | None = None,
) -> PanelMandatoryChecks:
    """Run the nine mandatory checks on every ticker-day (ADR-018 inputs)."""
    builder = MandatoryInputsBuilder(
        weekly,
        daily,
        boundaries,
        source,
        outperformance=outperformance,
        corrections=corrections,
    )
    n_tickers, n_days = len(weekly.tickers), len(daily.dates)
    results = np.full((n_tickers, n_days), None, dtype=object)
    passed = np.zeros((n_tickers, n_days), dtype=bool)
    for row in range(n_tickers):
        for day in range(n_days):
            result: MandatoryChecksResult = evaluate_mandatory_checks(
                builder.inputs(row, day)
            )
            results[row, day] = result
            passed[row, day] = result.mandatory_passed
    return PanelMandatoryChecks(
        tickers=tuple(weekly.tickers),
        dates=tuple(daily.dates),
        boundary_week_idx=builder.boundary_week_idx,
        results=results,
        passed=passed,
    )
