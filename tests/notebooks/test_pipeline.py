"""Tests for the notebook screening pipeline."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from _support.helpers import load_ticker_data
from _support.pipeline import (
    CORRECTIONS,
    FilterOutcome,
    ScreenerRun,
    run_screener,
)

from screener.domain.enums import CandidateState
from screener.features.score import DEFAULT_WEIGHTS


@pytest.fixture(scope="module")
def frames(tmp_path_factory: pytest.TempPathFactory) -> dict[str, pd.DataFrame]:
    root: Path = tmp_path_factory.mktemp("empty-data")
    return {
        name: load_ticker_data(name, "2018-01-01", "2024-12-31", data_dir=root)
        for name in ("AAA", "BBB", "SPY", "XLK")
    }


@pytest.fixture(scope="module")
def run(frames: dict[str, pd.DataFrame]) -> ScreenerRun:
    bench = {"spy": frames["SPY"], "sector": frames["XLK"], "industry": None}
    return run_screener("AAA", frames["AAA"], bench)


def test_empty_input_gives_no_state_and_a_note() -> None:
    result = run_screener("X", pd.DataFrame(), {})
    assert result.state is None
    assert result.filters == ()
    assert result.notes == ("No daily data",)
    assert result.groups == ()


def test_too_little_history_is_reported(frames: dict[str, pd.DataFrame]) -> None:
    result = run_screener("X", frames["AAA"].iloc[:40], {})
    assert result.state is None
    assert "needs 13" in result.notes[0]


def test_nine_checks_in_order(run: ScreenerRun) -> None:
    names = [f.name for f in run.filters]
    assert names == sorted(names)
    assert [n[:2] for n in names] == [f"{i}." for i in range(1, 10)]


def test_all_six_groups_are_reported(run: ScreenerRun) -> None:
    assert [g.key for g in run.groups] == list(DEFAULT_WEIGHTS)
    assert sum(g.nominal_weight for g in run.groups) == pytest.approx(100.0)
    assert sum(g.points for g in run.groups) == pytest.approx(run.score.total)


def test_synthetic_flag_comes_from_the_data(run: ScreenerRun) -> None:
    assert run.synthetic is True


def test_best_window_has_the_highest_score(run: ScreenerRun) -> None:
    if not run.windows:
        pytest.skip("synthetic series has no eligible base window")
    top = max(w.score.total for w in run.windows)
    assert run.best is not None
    assert run.best.score.total == pytest.approx(top)
    assert run.score is run.best.score


def test_missing_benchmark_is_unavailable_and_noted(
    frames: dict[str, pd.DataFrame],
) -> None:
    result = run_screener("AAA", frames["AAA"], {"spy": frames["SPY"]})
    assert any(n.startswith("sector:") for n in result.notes)
    outperformance = next(f for f in result.filters if f.name.startswith("7."))
    assert outperformance.passed is False
    assert "sector: unavailable" in outperformance.reason


def test_benchmark_not_covering_stock_is_unavailable(
    frames: dict[str, pd.DataFrame],
) -> None:
    short = frames["SPY"].iloc[-200:]
    bench = {"spy": short, "sector": frames["XLK"]}
    result = run_screener("AAA", frames["AAA"], bench)
    assert any("spy: does not cover" in n for n in result.notes)


def _run_with(filters: tuple[FilterOutcome, ...], base: ScreenerRun) -> ScreenerRun:
    return replace(base, filters=filters)


def test_mandatory_passed_needs_every_check(run: ScreenerRun) -> None:
    ok = tuple(FilterOutcome(f"{i}. x", True, "") for i in range(1, 9))
    assert _run_with(ok, run).mandatory_passed is True
    assert (
        _run_with((*ok, FilterOutcome("8. y", False, "")), run).mandatory_passed
        is False
    )
    assert (
        _run_with((*ok, FilterOutcome("8. y", None, "")), run).mandatory_passed is False
    )


def test_untestable_corrections_do_not_block(run: ScreenerRun) -> None:
    ok = tuple(FilterOutcome(f"{i}. x", True, "") for i in range(1, 9))
    untestable = FilterOutcome(CORRECTIONS, None, "not testable")
    assert _run_with((*ok, untestable), run).mandatory_passed is True


def test_state_labels(run: ScreenerRun) -> None:
    assert replace(run, state=None).state_label == "Not a candidate"
    pre = replace(run, state=CandidateState.PRE_BREAKOUT)
    assert pre.state_label == "Pre-breakout"
    watch = replace(run, state=CandidateState.BREAKOUT_WATCH)
    assert watch.state_label == "Breakout watch"


def test_as_of_truncates_stock_and_benchmarks(frames: dict[str, pd.DataFrame]) -> None:
    bench = {"spy": frames["SPY"], "sector": frames["XLK"], "industry": None}
    cutoff = frames["AAA"].index[-300].date()
    result = run_screener("AAA", frames["AAA"], bench, as_of=cutoff)
    assert result.weekly.index[-1].date() <= cutoff
    assert (
        result.daily_close
        == frames["AAA"].loc[: pd.Timestamp(cutoff)]["Close"].iloc[-1]
    )


def test_as_of_before_first_bar_reports_no_data(
    frames: dict[str, pd.DataFrame],
) -> None:
    result = run_screener(
        "AAA", frames["AAA"], {}, as_of=pd.Timestamp("1990-01-01").date()
    )
    assert result.state is None
    assert "No daily data on or before" in result.notes[0]
