"""Live base boundaries per daily session from weekly snapshots (#166, ADR-014).

Three separate units:

1. ``WeeklySnapshotSource`` (injected): ``snapshot(decision_date)`` returns
   resistance, highest high, lowest low and window length per weekly ticker.
   The default ``ScoredSnapshotSource`` reads the chosen window (#163,
   ADR-013) and its ``inputs.resistance.level`` (#32, ADR-005) from
   ``score_candidates_from_panel`` (#168) unchanged. Nothing is recomputed.
2. ``live_boundaries_from_panel``: day ``d`` carries the snapshot of week
   ``w*`` = the last weekly-panel week with ``week_end < d`` (strictly). The
   snapshot of week ``w`` is taken with ``decision_date = week_end[w]``, so it
   sees weeks ``0..w`` only. The last session of a week therefore still
   carries the previous week, days on or before the first ``week_end`` carry
   nothing (``UNAVAILABLE`` / ``NaN``) and days of the unfinished current week
   carry the last completed week. An unavailable snapshot is not replaced by
   an earlier one; nothing is filled.
3. ``frozen_boundaries_from_panel``: daily ``close`` (rows picked by ticker)
   and the live arrays go to ``freeze_base_boundaries`` (#43) unchanged.

The carry-forward depends only on the protocol, not on the scoring modules.
Rows follow ``weekly.tickers``, columns follow ``daily.dates``. Caller errors
raise ``ValueError``: the panel checks of ``check_panels``, a ``week_end``
that is not a daily date, daily dates after the last ``week_end`` spanning
more than one ISO week (a completed week missing from the weekly panel;
not checked without tickers, as ``resample_weekly`` then emits no weeks) and
a snapshot whose arrays are not shaped ``(tickers,)``. Inputs are not mutated.
"""

from __future__ import annotations

import bisect
import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.features.base_freeze import FrozenBase, freeze_base_boundaries
from screener.features.base_windows import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_WEEKS,
    DEFAULT_MIN_WEEKS,
    UNAVAILABLE,
    FloatArray,
    IntArray,
)
from screener.features.panel_checks import check_panels
from screener.features.panel_days import daily_field
from screener.features.relative_strength_line_panel import BenchmarkResolving
from screener.features.score import DEFAULT_SCORERS, DEFAULT_WEIGHTS, GroupScorer
from screener.features.score_panel import (
    CorrectionsSource,
    OutperformanceSource,
    PanelScores,
    TickerScore,
    score_candidates_from_panel,
)

# --- 1. weekly snapshot ---------------------------------------------------------


@dataclass(frozen=True)
class WeeklySnapshot:
    """Live boundaries of one week; arrays shaped ``(tickers,)``.

    Floats are ``NaN`` when unknown, ``duration_weeks`` is ``UNAVAILABLE``.
    """

    resistance: FloatArray
    highest_high: FloatArray
    lowest_low: FloatArray
    duration_weeks: IntArray


class WeeklySnapshotSource(Protocol):
    def snapshot(self, decision_date: dt.date) -> WeeklySnapshot: ...


def _snapshot_values(score: TickerScore) -> tuple[float, float, float, int]:
    if score.window is None:
        return np.nan, np.nan, np.nan, UNAVAILABLE
    level = score.inputs.resistance.level if score.inputs is not None else None
    return (
        np.nan if level is None else float(level),
        score.window.highest_high,
        score.window.lowest_low,
        score.window.duration_weeks,
    )


def snapshot_from_scores(scores: PanelScores) -> WeeklySnapshot:
    """Chosen window and its resistance per ticker of ``score_candidates_from_panel``."""
    values = [_snapshot_values(score) for score in scores.tickers]
    return WeeklySnapshot(
        resistance=np.array([v[0] for v in values], dtype=np.float64),
        highest_high=np.array([v[1] for v in values], dtype=np.float64),
        lowest_low=np.array([v[2] for v in values], dtype=np.float64),
        duration_weeks=np.array([v[3] for v in values], dtype=np.int64),
    )


class ScoredSnapshotSource:
    """Snapshot = chosen window and its resistance from ``score_candidates_from_panel``."""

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
    ) -> None:
        self._weekly = weekly
        self._daily = daily
        self._resolver = resolver
        self._outperformance = outperformance
        self._corrections = corrections
        self._weights = weights
        self._scorers = scorers
        self._min_weeks = min_weeks
        self._max_weeks = max_weeks
        self._max_depth = max_depth

    def snapshot(self, decision_date: dt.date) -> WeeklySnapshot:
        scores = score_candidates_from_panel(
            self._weekly,
            self._daily,
            decision_date,
            self._resolver,
            outperformance=self._outperformance,
            corrections=self._corrections,
            weights=self._weights,
            scorers=self._scorers,
            min_weeks=self._min_weeks,
            max_weeks=self._max_weeks,
            max_depth=self._max_depth,
        )
        return snapshot_from_scores(scores)


# --- 2. carry-forward to days ---------------------------------------------------


@dataclass(frozen=True)
class LiveBoundaries:
    """Live boundaries per day; arrays shaped ``(tickers, days)``.

    ``snapshot_week_idx`` is shaped ``(days,)``: index in ``weekly.weeks`` of
    the week carried into the day, ``UNAVAILABLE`` when there is none.
    """

    tickers: tuple[str, ...]
    dates: tuple[dt.date, ...]
    snapshot_week_idx: IntArray
    resistance: FloatArray
    highest_high: FloatArray
    lowest_low: FloatArray
    duration_weeks: IntArray


def _iso_week(day: dt.date) -> tuple[int, int]:
    iso = day.isocalendar()
    return iso.year, iso.week


def _check_weeks(weekly: WeeklyPanel, daily: Panel) -> None:
    dates = set(daily.dates)
    off = [end for end in weekly.week_end if end not in dates]
    if off:
        raise ValueError(f"weekly week_end not in the daily dates: {off}")
    if not weekly.tickers:
        return  # resample_weekly emits no weeks without tickers: nothing to carry
    last_end = weekly.week_end[-1] if weekly.week_end else None
    trailing = {
        _iso_week(day) for day in daily.dates if last_end is None or day > last_end
    }
    if len(trailing) > 1:
        raise ValueError(
            "daily dates after the last weekly week_end span more than one "
            f"ISO week {sorted(trailing)}: a completed week is missing from "
            "the weekly panel"
        )


def _snapshot_week_idx(weekly: WeeklyPanel, daily: Panel) -> IntArray:
    """Per day: index of the last week with ``week_end < day``, or ``UNAVAILABLE``."""
    ends = list(weekly.week_end)
    return np.array(
        [bisect.bisect_left(ends, day) - 1 for day in daily.dates], dtype=np.int64
    )


def _validated(snapshot: WeeklySnapshot, n_tickers: int) -> WeeklySnapshot:
    arrays = {
        "resistance": np.asarray(snapshot.resistance, dtype=np.float64),
        "highest_high": np.asarray(snapshot.highest_high, dtype=np.float64),
        "lowest_low": np.asarray(snapshot.lowest_low, dtype=np.float64),
        "duration_weeks": np.asarray(snapshot.duration_weeks, dtype=np.int64),
    }
    for name, arr in arrays.items():
        if arr.shape != (n_tickers,):
            raise ValueError(
                f"snapshot {name} must be shaped ({n_tickers},), got {arr.shape}"
            )
    return WeeklySnapshot(**arrays)


def live_boundaries_from_panel(
    weekly: WeeklyPanel, daily: Panel, source: WeeklySnapshotSource
) -> LiveBoundaries:
    """Carry each completed week's snapshot to the daily sessions after it."""
    check_panels(weekly, daily)
    _check_weeks(weekly, daily)
    n_tickers, n_days = len(weekly.tickers), len(daily.dates)
    week_idx = _snapshot_week_idx(weekly, daily)

    resistance = np.full((n_tickers, n_days), np.nan)
    highest_high = np.full((n_tickers, n_days), np.nan)
    lowest_low = np.full((n_tickers, n_days), np.nan)
    duration = np.full((n_tickers, n_days), UNAVAILABLE, dtype=np.int64)
    for w in sorted(set(week_idx.tolist()) - {UNAVAILABLE}):
        snap = _validated(source.snapshot(weekly.week_end[w]), n_tickers)
        days = week_idx == w
        resistance[:, days] = snap.resistance[:, None]
        highest_high[:, days] = snap.highest_high[:, None]
        lowest_low[:, days] = snap.lowest_low[:, None]
        duration[:, days] = snap.duration_weeks[:, None]

    return LiveBoundaries(
        tickers=weekly.tickers,
        dates=daily.dates,
        snapshot_week_idx=week_idx,
        resistance=resistance,
        highest_high=highest_high,
        lowest_low=lowest_low,
        duration_weeks=duration,
    )


# --- 3. freeze ------------------------------------------------------------------


@dataclass(frozen=True)
class PanelFrozenBase:
    """Live boundaries and the frozen result; rows ``tickers``, columns ``dates``."""

    tickers: tuple[str, ...]
    dates: tuple[dt.date, ...]
    live: LiveBoundaries
    frozen: FrozenBase


def check_boundaries(
    weekly: WeeklyPanel, daily: Panel, boundaries: PanelFrozenBase
) -> None:
    """Raise ``ValueError`` when ``boundaries`` were built for other panels."""
    if boundaries.tickers != tuple(weekly.tickers):
        raise ValueError(
            f"boundaries tickers {boundaries.tickers} != weekly tickers "
            f"{tuple(weekly.tickers)}"
        )
    if boundaries.dates != tuple(daily.dates):
        raise ValueError("boundaries dates differ from the daily panel dates")


def frozen_boundaries_from_panel(
    weekly: WeeklyPanel, daily: Panel, source: WeeklySnapshotSource
) -> PanelFrozenBase:
    """Live boundaries per day, frozen at the first close above resistance."""
    live = live_boundaries_from_panel(weekly, daily, source)
    frozen = freeze_base_boundaries(
        daily_field(daily, weekly.tickers, daily.close),
        live.resistance,
        live.highest_high,
        live.lowest_low,
        live.duration_weeks,
    )
    return PanelFrozenBase(
        tickers=live.tickers, dates=live.dates, live=live, frozen=frozen
    )
