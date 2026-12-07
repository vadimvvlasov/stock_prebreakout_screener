"""Tests for the notebook screening pipeline."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from _support.helpers import load_ticker_data
from _support.pipeline import ScreenerRun, _with_state, run_screener
from _support.tables import checks_frame, failed_checks

from screener.domain.enums import CandidateState, CheckStatus, MandatoryCheckId
from screener.features.resistance import Resistance
from screener.features.score import DEFAULT_WEIGHTS
from screener.filters.mandatory import MandatoryCheck, MandatoryChecksResult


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
    assert result.checks == ()
    assert result.mandatory_passed is False
    assert result.notes == ("No daily data",)
    assert result.groups == ()


def test_too_little_history_is_reported(frames: dict[str, pd.DataFrame]) -> None:
    result = run_screener("X", frames["AAA"].iloc[:40], {})
    assert result.state is None
    assert "needs 13" in result.notes[0]


def test_nine_checks_come_from_the_library_in_adr016_order(run: ScreenerRun) -> None:
    assert [c.id for c in run.checks] == list(MandatoryCheckId)


def test_checks_frame_numbers_checks_from_one(run: ScreenerRun) -> None:
    names = checks_frame(run)["Check"].tolist()
    assert names[0] == "1. Price and liquidity"
    assert names[-1] == "9. Correction resilience"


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
    check = next(c for c in result.checks if c.id is MandatoryCheckId.OUTPERFORMANCE)
    # sector is a mandatory benchmark (ADR-007): missing data makes it unknown.
    assert check.status is CheckStatus.UNKNOWN
    assert "unavailable" in check.reason


def test_benchmark_not_covering_stock_is_unavailable(
    frames: dict[str, pd.DataFrame],
) -> None:
    short = frames["SPY"].iloc[-200:]
    bench = {"spy": short, "sector": frames["XLK"]}
    result = run_screener("AAA", frames["AAA"], bench)
    assert any("spy: does not cover" in n for n in result.notes)


def _run_with(statuses: list[CheckStatus], base: ScreenerRun) -> ScreenerRun:
    checks = tuple(
        MandatoryCheck(cid, cid.value, status, "")
        for cid, status in zip(MandatoryCheckId, statuses, strict=True)
    )
    failed = tuple(
        c.id for c in checks if c.status in (CheckStatus.FAILED, CheckStatus.UNKNOWN)
    )
    return replace(base, mandatory=MandatoryChecksResult(checks, not failed, failed))


def test_mandatory_passed_is_the_library_verdict(run: ScreenerRun) -> None:
    assert run.mandatory_passed is run.mandatory.mandatory_passed


def test_failed_checks_lists_failed_and_unknown_but_not_not_applicable(
    run: ScreenerRun,
) -> None:
    statuses = [CheckStatus.PASSED] * 9
    statuses[1] = CheckStatus.FAILED
    statuses[4] = CheckStatus.UNKNOWN
    statuses[8] = CheckStatus.NOT_APPLICABLE
    assert failed_checks(_run_with(statuses, run)) == [
        "2. prior_impulse",
        "5. rising_lows",
    ]


def test_state_labels(run: ScreenerRun) -> None:
    assert replace(run, state=None).state_label == "Not a candidate"
    pre = replace(run, state=CandidateState.PRE_BREAKOUT)
    assert pre.state_label == "Pre-breakout"
    watch = replace(run, state=CandidateState.BREAKOUT_WATCH)
    assert watch.state_label == "Breakout watch"


def _candidate(run: ScreenerRun, close: float | None, level: float | None):
    """``run`` with all nine checks passed, a given close and resistance."""
    assert run.best is not None
    passed = _run_with([CheckStatus.PASSED] * 9, run)
    best = replace(run.best, resistance=Resistance(level=level, touches=2))
    return replace(passed, daily_close=close, best=best, state=None)


@pytest.mark.parametrize(
    ("close", "level", "expected"),
    [
        (99.0, 100.0, CandidateState.PRE_BREAKOUT),  # below the level
        (100.0, 100.0, CandidateState.PRE_BREAKOUT),  # equal, strict > (ADR-014)
        (100.01, 100.0, CandidateState.BREAKOUT_WATCH),  # one tick above
        (101.0, None, None),  # no resistance level: unknown input
        (None, 100.0, None),  # no close: unknown input
    ],
)
def test_with_state_uses_library_rule(
    run: ScreenerRun,
    close: float | None,
    level: float | None,
    expected: CandidateState | None,
) -> None:
    assert _with_state(_candidate(run, close, level)).state is expected


def test_with_state_failed_checks_is_not_a_candidate(run: ScreenerRun) -> None:
    statuses = [CheckStatus.PASSED] * 9
    statuses[0] = CheckStatus.FAILED
    failed = replace(
        _candidate(run, 101.0, 100.0), mandatory=_run_with(statuses, run).mandatory
    )
    assert _with_state(failed).state is None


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
