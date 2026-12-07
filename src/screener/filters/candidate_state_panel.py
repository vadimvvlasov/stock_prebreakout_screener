"""Candidate state per weekly-panel ticker and daily session (#181, ADR-018).

Calls, in order and unchanged:

1. ``frozen_boundaries_from_panel`` (#166): live and frozen boundaries per day.
2. ``mandatory_checks_from_panel`` (#181): ``mandatory_passed`` per day, with
   the window of the boundary week and the daily inputs as of the day.
3. ``breakout_confirmation_from_panel`` (#181, #47): ``weekly_confirmed`` on
   the last session of each confirming completed week.
4. ``assign_candidate_states`` (#46) on the daily ``close``, the frozen
   resistance, ``mandatory.passed`` and ``confirmation.daily_confirmed``.
5. ``candidate_scores_from_panel`` (#188, ADR-019): the score per day on the
   same boundary week's window, with the same boundaries and sources.

This module only arranges their outputs; no rule is recomputed. Rows follow
``weekly.tickers``, columns follow ``daily.dates``. The caller builds
``weekly`` with ``resample_weekly(daily, calendar, as_of=<last daily date>)``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.features.base_freeze_panel import (
    PanelFrozenBase,
    WeeklySnapshotSource,
    frozen_boundaries_from_panel,
)
from screener.features.base_windows import FloatArray
from screener.features.breakout_confirmation import (
    DEFAULT_BUFFER_ATR,
    DEFAULT_LOOKBACK_WEEKS,
    DEFAULT_VOLUME_MULTIPLE,
)
from screener.features.breakout_confirmation_panel import (
    PanelBreakoutConfirmation,
    breakout_confirmation_from_panel,
)
from screener.features.panel_days import daily_field
from screener.features.score import DEFAULT_SCORERS, DEFAULT_WEIGHTS, GroupScorer
from screener.features.score_panel import CorrectionsSource, OutperformanceSource
from screener.filters.candidate_score_panel import (
    PanelCandidateScores,
    WeeklyScoresSource,
    candidate_scores_from_panel,
)
from screener.filters.candidate_state import CandidateStates, assign_candidate_states
from screener.filters.mandatory_panel import (
    PanelMandatoryChecks,
    WindowChecksSource,
    mandatory_checks_from_panel,
)


class WeeklyCandidateSource(
    WeeklySnapshotSource, WindowChecksSource, WeeklyScoresSource, Protocol
):
    """Snapshot, window checks and scores of one window (``ScoredWeekSource``)."""


@dataclass(frozen=True)
class PanelCandidateStates:
    """Inputs, states and scores; ``close``, ``states.state`` ``(tickers, days)``."""

    tickers: tuple[str, ...]
    dates: tuple[dt.date, ...]
    close: FloatArray
    boundaries: PanelFrozenBase
    mandatory: PanelMandatoryChecks
    confirmation: PanelBreakoutConfirmation
    states: CandidateStates
    scores: PanelCandidateScores


def candidate_states_from_panel(
    weekly: WeeklyPanel,
    daily: Panel,
    source: WeeklyCandidateSource,
    *,
    outperformance: OutperformanceSource | None = None,
    corrections: CorrectionsSource | None = None,
    buffer_atr: float = DEFAULT_BUFFER_ATR,
    volume_multiple: float = DEFAULT_VOLUME_MULTIPLE,
    lookback_weeks: int = DEFAULT_LOOKBACK_WEEKS,
    weights: Mapping[str, float] = DEFAULT_WEIGHTS,
    scorers: Sequence[GroupScorer] = DEFAULT_SCORERS,
) -> PanelCandidateStates:
    """Spec section 13 state and score of every weekly ticker on every session."""
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    mandatory = mandatory_checks_from_panel(
        weekly,
        daily,
        boundaries,
        source,
        outperformance=outperformance,
        corrections=corrections,
    )
    confirmation = breakout_confirmation_from_panel(
        weekly,
        daily,
        boundaries,
        buffer_atr=buffer_atr,
        volume_multiple=volume_multiple,
        lookback_weeks=lookback_weeks,
    )
    close = daily_field(daily, weekly.tickers, daily.close)
    states = assign_candidate_states(
        close,
        boundaries.frozen.resistance,
        mandatory.passed,
        confirmation.daily_confirmed,
    )
    scores = candidate_scores_from_panel(
        weekly,
        daily,
        boundaries,
        source,
        outperformance=outperformance,
        corrections=corrections,
        weights=weights,
        scorers=scorers,
    )
    return PanelCandidateStates(
        tickers=boundaries.tickers,
        dates=boundaries.dates,
        close=close,
        boundaries=boundaries,
        mandatory=mandatory,
        confirmation=confirmation,
        states=states,
        scores=scores,
    )
