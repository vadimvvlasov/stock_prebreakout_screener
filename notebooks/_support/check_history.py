"""Mandatory checks replayed over past decision days, for notebook 09.

``replay`` runs the screener (``_support.scenarios.screen_as_of``) on a series
of past days; the frames below only arrange the library's check statuses.
Nothing here decides a status: ``unknown`` and ``not_applicable`` are shown as
the library returned them.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import pandas as pd

from _support.pipeline import ScreenerRun
from _support.scenarios import screen_as_of
from screener.domain.enums import CheckStatus
from screener.filters.mandatory import CHECKS

CHECK_NAMES: tuple[str, ...] = tuple(spec.name for spec in CHECKS)
BLOCKING = (CheckStatus.FAILED, CheckStatus.UNKNOWN)


@dataclass(frozen=True)
class ReplayedDay:
    """The screener run as it was on one past decision day."""

    as_of: dt.date
    run: ScreenerRun


def replay_days(end: dt.date, years: int, step_weeks: int) -> list[dt.date]:
    """Decision days from ``years`` before ``end`` up to ``end``, oldest first.

    Days are ``step_weeks`` apart and always include ``end`` itself.
    """
    if years < 1 or step_weeks < 1:
        raise ValueError("years and step_weeks must be >= 1")
    start = end - dt.timedelta(days=round(years * 365.25))
    step = dt.timedelta(weeks=step_weeks)
    days = []
    day = end
    while day >= start:
        days.append(day)
        day -= step
    return days[::-1]


def replay(
    ticker: str,
    daily: pd.DataFrame,
    benchmarks: Mapping[str, pd.DataFrame | None],
    days: Sequence[dt.date],
) -> list[ReplayedDay]:
    """One screener run per day; each run reads no bar after its day."""
    return [
        ReplayedDay(day, screen_as_of(ticker, daily, benchmarks, day)) for day in days
    ]


def status_matrix(history: Sequence[ReplayedDay]) -> pd.DataFrame:
    """Check status per day: rows are the nine checks, columns the days.

    A day on which the run stopped before the checks (too little data) has
    no statuses: its column holds ``None``.
    """
    columns = {}
    for item in history:
        statuses = [c.status for c in item.run.checks]
        columns[pd.Timestamp(item.as_of)] = statuses or [None] * len(CHECK_NAMES)
    return pd.DataFrame(columns, index=list(CHECK_NAMES), dtype=object)


def _sole_blocker(run: ScreenerRun) -> str | None:
    blocking = [c.name for c in run.checks if c.status in BLOCKING]
    return blocking[0] if len(blocking) == 1 else None


def summary_frame(history: Sequence[ReplayedDay]) -> pd.DataFrame:
    """Per check: days passed, failed, unknown, not applicable, sole blocker.

    "Only blocker" counts days on which this check was the one thing between
    the ticker and the candidate list. Days without checks are left out.
    """
    checked = [item.run for item in history if item.run.checks]
    sole = [_sole_blocker(run) for run in checked]
    rows = []
    for i, name in enumerate(CHECK_NAMES):
        statuses = [run.checks[i].status for run in checked]
        rows.append(
            {
                "Check": f"{i + 1}. {name}",
                "Passed": statuses.count(CheckStatus.PASSED),
                "Failed": statuses.count(CheckStatus.FAILED),
                "Unknown": statuses.count(CheckStatus.UNKNOWN),
                "Not applicable": statuses.count(CheckStatus.NOT_APPLICABLE),
                "Only blocker": sole.count(name),
            }
        )
    return pd.DataFrame(rows)


def candidate_days(history: Sequence[ReplayedDay]) -> int:
    """Days on which every check passed (ADR-012 exception included)."""
    return sum(item.run.mandatory_passed for item in history)
