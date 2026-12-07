"""Tests for the mandatory checks replay behind notebook 09."""

from __future__ import annotations

import datetime as dt
import itertools
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import pytest
from _support.charts import status_heatmap
from _support.check_history import (
    CHECK_NAMES,
    ReplayedDay,
    candidate_days,
    replay,
    replay_days,
    status_matrix,
    summary_frame,
)
from _support.helpers import load_ticker_data
from _support.pipeline import ScreenerRun

from screener.domain.enums import CheckStatus
from screener.filters.mandatory import CHECKS, MandatoryCheck, MandatoryChecksResult

P, F, U, NA = (
    CheckStatus.PASSED,
    CheckStatus.FAILED,
    CheckStatus.UNKNOWN,
    CheckStatus.NOT_APPLICABLE,
)


def _run(statuses: list[CheckStatus] | None) -> ScreenerRun:
    """A run whose nine checks have ``statuses``; None means no checks."""
    mandatory = None
    if statuses is not None:
        checks = tuple(
            MandatoryCheck(spec.id, spec.name, status, "reason")
            for spec, status in zip(CHECKS, statuses, strict=True)
        )
        blocking = tuple(c.id for c in checks if c.status in (F, U))
        mandatory = MandatoryChecksResult(checks, not blocking, blocking)
    return ScreenerRun(
        ticker="AAA",
        synthetic=True,
        weekly=pd.DataFrame(),
        daily_close=None,
        swings=None,
        bases=None,
        windows=(),
        best=None,
        outperformance=None,
        corrections=None,
        mandatory=mandatory,
        score=None,
        state=None,
    )


ALL_PASS = [P] * 8 + [NA]
ONLY_IMPULSE_FAILS = [P, F, P, P, P, P, P, P, P]
IMPULSE_AND_RS_BLOCK = [P, F, P, P, P, P, P, U, P]
ONLY_RS_UNKNOWN = [P, P, P, P, P, P, P, U, P]


@pytest.fixture
def history() -> list[ReplayedDay]:
    statuses = [ALL_PASS, ONLY_IMPULSE_FAILS, IMPULSE_AND_RS_BLOCK, ONLY_RS_UNKNOWN]
    days = [dt.date(2024, 1, 5) + dt.timedelta(weeks=i) for i in range(5)]
    runs = [_run(s) for s in statuses] + [_run(None)]
    return [ReplayedDay(day, run) for day, run in zip(days, runs, strict=True)]


def test_replay_days_are_step_apart_and_end_on_the_last_day():
    days = replay_days(dt.date(2024, 1, 5), years=1, step_weeks=4)
    # Start is 365 days back, 2023-01-05; 13 steps of 28 days reach 2023-01-06,
    # a 14th would pass the start. So 14 days.
    assert len(days) == 14
    assert days[0] == dt.date(2023, 1, 6)
    assert days[-1] == dt.date(2024, 1, 5)
    assert {b - a for a, b in itertools.pairwise(days)} == {dt.timedelta(weeks=4)}


@pytest.mark.parametrize(("years", "step"), [(0, 4), (1, 0)])
def test_replay_days_with_a_zero_period_or_step_raises(years, step):
    with pytest.raises(ValueError, match=">= 1"):
        replay_days(dt.date(2024, 1, 5), years=years, step_weeks=step)


def test_status_matrix_has_checks_as_rows_and_days_as_columns(history):
    matrix = status_matrix(history)
    assert list(matrix.index) == list(CHECK_NAMES)
    assert list(matrix.columns) == [pd.Timestamp(item.as_of) for item in history]
    assert matrix.iloc[1, 1] is F  # prior impulse on the second day
    assert matrix.iloc[8, 0] is NA  # corrections on the first day


def test_status_matrix_day_without_checks_has_no_statuses(history):
    assert status_matrix(history).iloc[:, 4].isna().all()


def test_summary_frame_counts_statuses_per_check(history):
    summary = summary_frame(history).set_index("Check")
    # Day 5 has no checks, so four days count.
    impulse = summary.loc["2. Prior impulse"]
    assert impulse[["Passed", "Failed", "Unknown"]].tolist() == [2, 2, 0]
    rs = summary.loc["8. Relative strength line"]
    assert rs[["Passed", "Failed", "Unknown"]].tolist() == [2, 0, 2]
    corrections = summary.loc["9. Correction resilience"]
    assert corrections[["Passed", "Not applicable"]].tolist() == [3, 1]


def test_summary_frame_only_blocker_counts_days_with_a_single_blocking_check(
    history,
):
    summary = summary_frame(history).set_index("Check")
    # Day 2: impulse alone fails. Day 3: impulse and RS both block, so neither
    # counts. Day 4: RS alone is unknown, which blocks like a failure.
    assert summary.loc["2. Prior impulse", "Only blocker"] == 1
    assert summary.loc["8. Relative strength line", "Only blocker"] == 1
    assert summary["Only blocker"].sum() == 2


def test_candidate_days_counts_not_applicable_corrections_as_passing(history):
    assert candidate_days(history) == 1


def test_replay_runs_never_read_a_week_after_their_day(tmp_path: Path):
    # An empty data dir makes load_ticker_data generate synthetic bars
    frames = {
        name: load_ticker_data(name, "2015-01-01", "2024-12-31", data_dir=tmp_path)
        for name in ("AAA", "SPY", "XLK")
    }
    bench = {"spy": frames["SPY"], "sector": frames["XLK"], "industry": None}
    days = replay_days(dt.date(2023, 6, 16), years=1, step_weeks=26)

    history = replay("AAA", frames["AAA"], bench, days)

    assert [item.as_of for item in history] == days
    assert all(item.run.weekly.index[-1].date() <= item.as_of for item in history)


def test_status_heatmap_labels_every_check_and_the_all_passed_row(history):
    fig = status_heatmap(
        status_matrix(history),
        [item.run.mandatory_passed for item in history],
        "AAA",
        synthetic=True,
    )
    labels = [t.get_text() for t in fig.axes[0].get_yticklabels()]
    plt.close(fig)
    assert labels == [f"{i}. {n}" for i, n in enumerate(CHECK_NAMES, 1)] + [
        "All passed"
    ]
