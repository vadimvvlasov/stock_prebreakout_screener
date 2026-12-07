"""Best base window per ticker on a decision date, read from a ``WeeklyPanel``.

Steps:

1. Decision week = last panel week whose ``week_end <= decision date``, the
   same rule as ``relative_strength_line_from_panel`` (#144). Only weeks up to
   and including it are used, so appending later weeks never changes the
   result (no look-ahead). A week still in progress on the decision date is
   never used.
2. Cut ``high`` and ``low`` out of the panel (incomplete ticker-weeks become
   ``NaN``; nothing is filled) and call ``enumerate_base_windows`` (#33)
   unchanged.
3. Ask the injected ``WindowScoring`` for a score per eligible window only.
   Ineligible and invalid windows, and ``None``, NaN or infinite scores, stay
   ``NaN``.
4. Choose with ``select_best_window`` (#42, ADR-013) unchanged.

The score formula is not defined here (#44, #168). A panel whose mode is not
``split_adjusted`` raises ``ValueError``. Exceptions from the scorer propagate.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from screener.calendars.protocol import IsoWeek
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode
from screener.features.base_windows import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_WEEKS,
    DEFAULT_MIN_WEEKS,
    BaseWindows,
    FloatArray,
    enumerate_base_windows,
)
from screener.features.best_window import BestWindow, select_best_window

REQUIRED_MODE = AdjustmentMode.SPLIT_ADJUSTED


@dataclass(frozen=True)
class ScoredWindowRef:
    """One window of one ticker, as enumerated by ``BaseWindows``."""

    duration_weeks: int
    start_idx: int
    highest_high: float
    lowest_low: float
    depth: float


class WindowScoring(Protocol):
    def score(
        self, ticker: str, decision_date: dt.date, window: ScoredWindowRef
    ) -> float | None: ...


@dataclass(frozen=True)
class MappingWindowScores:
    """``WindowScoring`` over precomputed ``{(ticker, duration_weeks): score}``.

    A missing key returns ``None``.
    """

    scores: Mapping[tuple[str, int], float]

    def score(
        self, ticker: str, decision_date: dt.date, window: ScoredWindowRef
    ) -> float | None:
        return self.scores.get((ticker, window.duration_weeks))


@dataclass(frozen=True)
class PanelBestWindow:
    """Windows, scores and chosen window per ticker; rows follow ``tickers``.

    ``scores`` is shaped ``(tickers, n_lengths)`` with columns in
    ``windows.lengths`` order; ``NaN`` where no finite score was given.
    """

    tickers: tuple[str, ...]
    decision_date: dt.date
    decision_week: IsoWeek | None
    windows: BaseWindows
    scores: FloatArray
    best: BestWindow


def _check_panel(weekly: WeeklyPanel) -> None:
    if weekly.mode != REQUIRED_MODE:
        raise ValueError(
            f"weekly panel mode must be {REQUIRED_MODE.value}, got {weekly.mode}"
        )


def _weeks_until(weekly: WeeklyPanel, decision_date: dt.date) -> int:
    """Number of leading panel weeks with ``week_end <= decision_date``."""
    return sum(1 for end in weekly.week_end if end <= decision_date)


def _field(weekly: WeeklyPanel, values: np.ndarray, n: int) -> FloatArray:
    """First ``n`` weeks of a field; incomplete ticker-weeks become ``NaN``."""
    field = np.asarray(values[:, :n], dtype=np.float64)
    complete = np.asarray(weekly.complete[:, :n], dtype=bool)
    return np.where(complete, field, np.nan)


def _window_ref(windows: BaseWindows, row: int, col: int) -> ScoredWindowRef:
    return ScoredWindowRef(
        duration_weeks=int(windows.lengths[col]),
        start_idx=int(windows.start_idx[row, col]),
        highest_high=float(windows.highest_high[row, col]),
        lowest_low=float(windows.lowest_low[row, col]),
        depth=float(windows.depth[row, col]),
    )


def _as_score(value: float | None) -> float:
    if value is None:
        return math.nan
    value = float(value)
    return value if math.isfinite(value) else math.nan


def _score_windows(
    tickers: tuple[str, ...],
    decision_date: dt.date,
    windows: BaseWindows,
    scorer: WindowScoring,
) -> FloatArray:
    scores = np.full(windows.eligible.shape, np.nan)
    for row, col in zip(*np.nonzero(windows.eligible), strict=True):
        ref = _window_ref(windows, int(row), int(col))
        scores[row, col] = _as_score(scorer.score(tickers[row], decision_date, ref))
    return scores


def select_best_window_from_panel(
    weekly: WeeklyPanel,
    decision_date: dt.date,
    scorer: WindowScoring,
    *,
    min_weeks: int = DEFAULT_MIN_WEEKS,
    max_weeks: int = DEFAULT_MAX_WEEKS,
    max_depth: float = DEFAULT_MAX_DEPTH,
) -> PanelBestWindow:
    """Best base window per panel ticker as of ``decision_date``."""
    _check_panel(weekly)
    n = _weeks_until(weekly, decision_date)
    decision_week = weekly.weeks[n - 1] if n else None

    windows = enumerate_base_windows(
        _field(weekly, weekly.high, n),
        _field(weekly, weekly.low, n),
        min_weeks=min_weeks,
        max_weeks=max_weeks,
        max_depth=max_depth,
    )
    tickers = tuple(weekly.tickers)
    scores = _score_windows(tickers, decision_date, windows, scorer)
    return PanelBestWindow(
        tickers=tickers,
        decision_date=decision_date,
        decision_week=decision_week,
        windows=windows,
        scores=scores,
        best=select_best_window(windows, scores),
    )
