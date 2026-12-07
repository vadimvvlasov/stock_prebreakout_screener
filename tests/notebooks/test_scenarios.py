"""Tests for the stored historical scenarios and the as-of replay."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest
from _support.helpers import load_ticker_data
from _support.scenarios import (
    Scenario,
    load_scenarios,
    screen_as_of,
    write_scenarios,
)
from _support.ui import as_of_picker, history_start

AS_OF = dt.date(2023, 6, 16)  # a Friday, so its week is complete


@pytest.fixture(scope="module")
def frames(tmp_path_factory: pytest.TempPathFactory) -> dict[str, pd.DataFrame]:
    # An empty data dir makes load_ticker_data generate synthetic bars
    root: Path = tmp_path_factory.mktemp("empty-data")
    return {
        name: load_ticker_data(name, "2015-01-01", "2024-12-31", data_dir=root)
        for name in ("AAA", "SPY", "XLK")
    }


def _bench(frames: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame | None]:
    return {"spy": frames["SPY"], "sector": frames["XLK"], "industry": None}


def _cut(frame: pd.DataFrame, day: dt.date) -> pd.DataFrame:
    out = frame[frame.index.tz_localize(None).normalize() <= pd.Timestamp(day)]
    out.attrs = dict(frame.attrs)
    return out


def test_screen_as_of_ignores_bars_after_the_as_of_day(frames):
    full = screen_as_of("AAA", frames["AAA"], _bench(frames), AS_OF)
    cut = {name: _cut(frame, AS_OF) for name, frame in frames.items()}
    only_past = screen_as_of("AAA", cut["AAA"], _bench(cut), AS_OF)

    assert full.score.total == only_past.score.total
    assert full.state_label == only_past.state_label
    assert full.weekly.index.equals(only_past.weekly.index)


def test_screen_as_of_last_week_is_not_after_the_as_of_day(frames):
    run = screen_as_of("AAA", frames["AAA"], _bench(frames), AS_OF)
    assert run.weekly.index[-1].date() <= AS_OF


def test_scenarios_round_trip_through_csv_sorted_by_day(tmp_path):
    path = tmp_path / "scenarios.csv"
    later = Scenario("MSFT", dt.date(2018, 4, 20), "Pre-breakout", 67.8, 26)
    earlier = Scenario("AAPL", dt.date(2017, 2, 24), "Breakout watch", 65.2, 23)
    write_scenarios([later, earlier], path)

    assert load_scenarios(path) == (earlier, later)


def test_missing_scenario_file_gives_no_scenarios(tmp_path):
    assert load_scenarios(tmp_path / "absent.csv") == ()


def test_scenario_label_names_ticker_day_state_and_score():
    scenario = Scenario("MSFT", dt.date(2018, 4, 20), "Pre-breakout", 67.8, 26)
    assert scenario.label == "MSFT on 2018-04-20: Pre-breakout, score 67.8"


@pytest.mark.parametrize(
    ("state", "expected"),
    [("Pre-breakout", True), ("Breakout watch", True), ("Not a candidate", False)],
)
def test_scenario_is_candidate_only_with_a_candidate_state(state, expected):
    assert Scenario("X", AS_OF, state, None, None).is_candidate is expected


def test_history_start_counts_whole_years_back():
    # 2020-06-15 to 2021-06-15 has no 29 February: 365 days = 1 * 365.25 rounded
    assert history_start(dt.date(2021, 6, 15), 1) == dt.date(2020, 6, 15)


def test_as_of_picker_starts_on_the_given_day():
    assert as_of_picker(dt.date(2018, 4, 20)).value == dt.date(2018, 4, 20)


def test_stored_scenarios_are_all_candidate_days():
    stored = load_scenarios()
    assert stored  # the repository ships the scan result
    assert all(s.is_candidate for s in stored)
