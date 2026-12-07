"""Candidate score per weekly-panel ticker and daily session (#188, ADR-019).

The rule mirrors the mandatory inputs of ADR-018, so the score and the
checks of a ticker-day read the same window:

* Boundary week ``bw[i, d]`` = ``boundary_week_idx(boundaries)[i, d]``
  (#181, reused): live week before the freeze day, the week carried into the
  freeze day from then on (ADR-014), ``UNAVAILABLE`` when there is no week.
* ``bw == UNAVAILABLE``, or a week whose ``TickerScore`` has no window or no
  inputs: no score (``window``, ``inputs``, ``results`` ``None``, ``total``
  ``NaN``) and the daily sources are not called.
* Otherwise the window-dependent ``ScoreInputs`` fields (``rs_line``,
  ``resistance``, ``base_depth``, ``rising_lows``, ``volume``,
  ``volatility``, ``pullback``) are the objects of week ``bw``'s
  ``scores(week_end[bw])``, unchanged. The day-dependent fields are replaced:
  ``price_position`` (#37) of the day's close in the day's ``frozen`` lowest
  low / highest high with the day's ``frozen`` resistance (the call check 6
  makes), and ``outperformance`` / ``corrections`` from the injected sources
  for ``daily.dates[d]`` (as checks 7 and 9).
* Score = ``score_candidate`` (#44, ADR-015), unchanged.

A frozen candidate is re-scored every day on its frozen window; the window
is never re-chosen or re-measured. ``source.scores`` is called at most once
per distinct boundary week.

Rows follow ``weekly.tickers``, columns follow ``daily.dates``. Caller errors
raise ``ValueError``: the ``check_panels`` cases, boundaries built for other
tickers or dates (``check_boundaries``), and a ``PanelScores`` whose tickers
differ from ``weekly.tickers``. No file, network or clock is read; inputs
are not mutated.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.features.base_freeze_panel import PanelFrozenBase, check_boundaries
from screener.features.base_windows import (
    UNAVAILABLE,
    BoolArray,
    FloatArray,
    IntArray,
)
from screener.features.best_window_panel import ScoredWindowRef
from screener.features.panel_checks import check_panels
from screener.features.panel_days import daily_field
from screener.features.price_position import PricePositionResult, price_position
from screener.features.score import (
    DEFAULT_SCORERS,
    DEFAULT_WEIGHTS,
    GroupScorer,
    ScoreInputs,
    score_candidate,
)
from screener.features.score_panel import (
    CorrectionsSource,
    NoCorrections,
    NoOutperformance,
    OutperformanceSource,
    PanelScores,
    TickerScore,
)
from screener.filters.mandatory_panel import boundary_week_idx

ObjectArray = np.ndarray


class WeeklyScoresSource(Protocol):
    """Scores of one weekly decision date (``ScoredWeekSource`` satisfies it)."""

    def scores(self, decision_date: dt.date) -> PanelScores: ...


def _level(value: float) -> float | None:
    return value if math.isfinite(value) else None


class CandidateScoreInputsBuilder:
    """Window and ``ScoreInputs`` for one ticker-day of the panels (ADR-019).

    Weekly scores are fetched once per boundary week and cached.
    """

    def __init__(
        self,
        weekly: WeeklyPanel,
        daily: Panel,
        boundaries: PanelFrozenBase,
        source: WeeklyScoresSource,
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
        self.boundary_week_idx = boundary_week_idx(boundaries)
        self._scores: dict[int, tuple[TickerScore, ...]] = {}

    def week_scores(self, week: int) -> tuple[TickerScore, ...]:
        if week not in self._scores:
            scores = self._source.scores(self._weekly.week_end[week])
            got = tuple(score.ticker for score in scores.tickers)
            if got != tuple(self._weekly.tickers):
                raise ValueError(
                    f"scores tickers {got} != weekly tickers "
                    f"{tuple(self._weekly.tickers)}"
                )
            self._scores[week] = tuple(scores.tickers)
        return self._scores[week]

    def price_position(self, row: int, day: int) -> PricePositionResult:
        """Day's close in the day's frozen range and level (as check 6)."""
        frozen = self._frozen
        return price_position(
            float(frozen.lowest_low[row, day]),
            float(frozen.highest_high[row, day]),
            float(self._close[row, day]),
            _level(float(frozen.resistance[row, day])),
        )

    def inputs(
        self, row: int, day: int
    ) -> tuple[ScoredWindowRef | None, ScoreInputs | None]:
        week = int(self.boundary_week_idx[row, day])
        if week == UNAVAILABLE:
            return None, None
        weekly_score = self.week_scores(week)[row]
        if weekly_score.window is None or weekly_score.inputs is None:
            return None, None
        ticker, on = self._weekly.tickers[row], self._daily.dates[day]
        inputs = dataclasses.replace(
            weekly_score.inputs,
            price_position=self.price_position(row, day),
            outperformance=self._outperformance.get(ticker, on),
            corrections=self._corrections.get(ticker, on),
        )
        return weekly_score.window, inputs


@dataclass(frozen=True)
class PanelCandidateScores:
    """Score per ticker and day; arrays shaped ``(tickers, days)``.

    ``window``, ``inputs`` and ``results`` hold ``ScoredWindowRef``,
    ``ScoreInputs`` and ``ScoreResult`` objects or ``None``; ``total`` is
    ``NaN`` without a score. ``frozen``, ``resistance``, ``highest_high``,
    ``lowest_low`` and ``duration_weeks`` are ``boundaries.frozen``'s.
    """

    tickers: tuple[str, ...]
    dates: tuple[dt.date, ...]
    boundary_week_idx: IntArray
    frozen: BoolArray
    window: ObjectArray
    inputs: ObjectArray
    results: ObjectArray
    total: FloatArray
    resistance: FloatArray
    highest_high: FloatArray
    lowest_low: FloatArray
    duration_weeks: IntArray


def candidate_scores_from_panel(
    weekly: WeeklyPanel,
    daily: Panel,
    boundaries: PanelFrozenBase,
    source: WeeklyScoresSource,
    *,
    outperformance: OutperformanceSource | None = None,
    corrections: CorrectionsSource | None = None,
    weights: Mapping[str, float] = DEFAULT_WEIGHTS,
    scorers: Sequence[GroupScorer] = DEFAULT_SCORERS,
) -> PanelCandidateScores:
    """Score every ticker-day on its boundary week's window (ADR-019)."""
    builder = CandidateScoreInputsBuilder(
        weekly,
        daily,
        boundaries,
        source,
        outperformance=outperformance,
        corrections=corrections,
    )
    n_tickers, n_days = len(weekly.tickers), len(daily.dates)
    window = np.full((n_tickers, n_days), None, dtype=object)
    inputs = np.full((n_tickers, n_days), None, dtype=object)
    results = np.full((n_tickers, n_days), None, dtype=object)
    total = np.full((n_tickers, n_days), np.nan)
    for row in range(n_tickers):
        for day in range(n_days):
            ref, day_inputs = builder.inputs(row, day)
            if ref is None or day_inputs is None:
                continue
            result = score_candidate(day_inputs, weights, scorers)
            window[row, day] = ref
            inputs[row, day] = day_inputs
            results[row, day] = result
            total[row, day] = result.total
    frozen = boundaries.frozen
    return PanelCandidateScores(
        tickers=tuple(weekly.tickers),
        dates=tuple(daily.dates),
        boundary_week_idx=builder.boundary_week_idx,
        frozen=np.asarray(frozen.frozen, dtype=bool).copy(),
        window=window,
        inputs=inputs,
        results=results,
        total=total,
        resistance=np.asarray(frozen.resistance, dtype=np.float64).copy(),
        highest_high=np.asarray(frozen.highest_high, dtype=np.float64).copy(),
        lowest_low=np.asarray(frozen.lowest_low, dtype=np.float64).copy(),
        duration_weeks=np.asarray(frozen.duration_weeks, dtype=np.int64).copy(),
    )
