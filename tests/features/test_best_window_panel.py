"""Tests for the best-window wrapper that reads a WeeklyPanel.

Synthetic data (synthetic=True): every price below is hand-made. Panels use
short windows (``min_weeks=2``, ``max_weeks=4``) so HH, LL and depth can be
worked out by hand. Scorers are fakes; the real one comes with #168.
"""

import datetime as dt
import math
from datetime import date

import numpy as np
import pytest

from screener.calendars.protocol import IsoWeek
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode
from screener.features.base_windows import (
    DEFAULT_MAX_WEEKS,
    DEFAULT_MIN_WEEKS,
    UNAVAILABLE,
)
from screener.features.best_window import select_best_window
from screener.features.best_window_panel import (
    MappingWindowScores,
    ScoredWindowRef,
    select_best_window_from_panel,
)

SYNTHETIC = True
FIRST_FRIDAY = date(2024, 1, 5)
SHORT = {"min_weeks": 2, "max_weeks": 4, "max_depth": 0.25}

# AAA, 6 weeks, high 100 every week. Window L = last L weeks (indices 6-L..5):
#   L=2: lows 90, 90         -> LL 90, depth 0.10, eligible, start 4
#   L=3: lows 80, 90, 90     -> LL 80, depth 0.20, eligible, start 3
#   L=4: lows 70, 80, 90, 90 -> LL 70, depth 0.30, ineligible (> 0.25), start 2
AAA_HIGH = [100.0] * 6
AAA_LOW = [50.0, 50.0, 70.0, 80.0, 90.0, 90.0]
# BBB: low 60 every week -> depth 0.40 for every length, nothing eligible.
BBB_HIGH = [100.0] * 6
BBB_LOW = [60.0] * 6


# --- builders -----------------------------------------------------------------


def fridays(n, first=FIRST_FRIDAY):
    return tuple(first + dt.timedelta(weeks=i) for i in range(n))


def weekly(bars, ends=None, mode=AdjustmentMode.SPLIT_ADJUSTED, incomplete=()):
    """bars[ticker] = (highs, lows); ``incomplete`` lists (ticker, week index)."""
    tickers = tuple(bars)
    high = np.array([np.asarray(bars[t][0], dtype=float) for t in tickers])
    low = np.array([np.asarray(bars[t][1], dtype=float) for t in tickers])
    ends = ends or fridays(high.shape[1])
    weeks = tuple(IsoWeek(*e.isocalendar()[:2]) for e in ends)
    complete = np.ones(high.shape, dtype=bool)
    for ticker, week in incomplete:
        complete[tickers.index(ticker), week] = False
    close = (high + low) / 2
    return WeeklyPanel(
        tickers=tickers,
        weeks=weeks,
        week_end=tuple(ends),
        open=close.copy(), high=high, low=low, close=close,
        volume=np.full(high.shape, 1000.0),
        complete=complete,
        mode=mode,
        snapshot_id="snap",
        snapshot_hash="hash",
    )  # fmt: skip


def default_panel(**kw):
    return weekly({"AAA": (AAA_HIGH, AAA_LOW), "BBB": (BBB_HIGH, BBB_LOW)}, **kw)


LAST = fridays(6)[-1]


class RecordingScorer:
    """Returns ``table[(ticker, L)]`` (None if missing) and records every call."""

    def __init__(self, table=None):
        self.table = table or {}
        self.calls = []

    def score(self, ticker, decision_date, window):
        self.calls.append((ticker, decision_date, window))
        return self.table.get((ticker, window.duration_weeks))


class RaisingScorer:
    def score(self, ticker, decision_date, window):
        raise RuntimeError("scorer failed")


def run(panel=None, on=LAST, scorer=None, **kw):
    params = {**SHORT, **kw}
    return select_best_window_from_panel(
        panel or default_panel(), on, scorer or RecordingScorer(), **params
    )


def assert_same(a, b):
    for field in (
        "lengths", "start_idx", "highest_high", "lowest_low", "depth",
        "valid", "eligible",
    ):  # fmt: skip
        np.testing.assert_array_equal(
            getattr(a.windows, field), getattr(b.windows, field)
        )
    np.testing.assert_array_equal(a.scores, b.scores)
    for field in ("duration_weeks", "column_idx", "score", "n_candidates"):
        np.testing.assert_array_equal(getattr(a.best, field), getattr(b.best, field))
    assert a.decision_week == b.decision_week


# --- shape ----------------------------------------------------------------------


def test_result_rows_follow_panel_tickers_and_columns_follow_lengths():
    out = run(scorer=RecordingScorer({("AAA", 2): 1.0, ("AAA", 3): 2.0}))
    assert out.tickers == ("AAA", "BBB")
    assert out.decision_date == LAST
    assert out.decision_week == IsoWeek(*LAST.isocalendar()[:2])
    np.testing.assert_array_equal(out.windows.lengths, [2, 3, 4])
    assert out.scores.shape == (2, 3)
    # Hand-computed depths (see AAA_LOW / BBB_LOW comments).
    np.testing.assert_allclose(out.windows.depth, [[0.10, 0.20, 0.30], [0.4] * 3])
    np.testing.assert_array_equal(out.windows.start_idx, [[4, 3, 2], [4, 3, 2]])


def test_default_window_parameters_come_from_base_windows():
    panel = default_panel()
    out = select_best_window_from_panel(panel, LAST, RecordingScorer())
    # 13..52 weeks; with only 6 weeks of history every window is invalid.
    assert out.windows.lengths[0] == DEFAULT_MIN_WEEKS == 13
    assert out.windows.lengths[-1] == DEFAULT_MAX_WEEKS == 52
    assert not out.windows.valid.any()
    np.testing.assert_array_equal(out.best.duration_weeks, [UNAVAILABLE] * 2)


# --- scorer calls ---------------------------------------------------------------


def test_scorer_called_exactly_for_eligible_windows_with_their_values():
    scorer = RecordingScorer()
    run(scorer=scorer)
    # Only AAA L=2 and L=3 are eligible (depth 0.10, 0.20); L=4 and BBB are not.
    assert sorted((t, d, w.duration_weeks) for t, d, w in scorer.calls) == [
        ("AAA", LAST, 2), ("AAA", LAST, 3),
    ]  # fmt: skip
    refs = {w.duration_weeks: w for _, _, w in scorer.calls}
    assert refs[2] == ScoredWindowRef(2, 4, 100.0, 90.0, pytest.approx(0.10))
    assert refs[3] == ScoredWindowRef(3, 3, 100.0, 80.0, pytest.approx(0.20))


def test_ineligible_window_with_higher_fake_score_is_not_chosen():
    # L=4 (depth 0.30) is never asked; even a mapping score of 99 is ignored.
    scorer = MappingWindowScores({("AAA", 2): 1.0, ("AAA", 3): 2.0, ("AAA", 4): 99.0})
    out = run(scorer=scorer)
    assert math.isnan(out.scores[0, 2])
    assert out.best.duration_weeks[0] == 3
    assert out.best.score[0] == 2.0


@pytest.mark.parametrize("bad", [None, math.nan, math.inf, -math.inf])
def test_none_nan_or_inf_score_becomes_nan_and_is_not_chosen(bad):
    # L=2 returns the bad value and would win if treated as a number (inf);
    # L=3 scores 1.0 and is the only candidate.
    out = run(scorer=RecordingScorer({("AAA", 2): bad, ("AAA", 3): 1.0}))
    assert math.isnan(out.scores[0, 0])
    assert out.scores[0, 1] == 1.0
    assert out.best.duration_weeks[0] == 3
    assert out.best.n_candidates[0] == 1


def test_ticker_without_eligible_window_unavailable_while_other_is_scored():
    out = run(scorer=RecordingScorer({("AAA", 2): 5.0, ("AAA", 3): 1.0}))
    # BBB has depth 0.40 everywhere -> no candidate.
    assert out.best.duration_weeks[1] == UNAVAILABLE
    assert out.best.column_idx[1] == UNAVAILABLE
    assert math.isnan(out.best.score[1])
    assert np.isnan(out.scores[1]).all()
    # AAA: L=2 scores 5.0 > 1.0.
    assert out.best.duration_weeks[0] == 2
    assert out.best.score[0] == 5.0


def test_ticker_with_eligible_windows_but_no_finite_score_unavailable():
    out = run(scorer=RecordingScorer({("AAA", 2): math.nan}))
    assert out.best.duration_weeks[0] == UNAVAILABLE
    assert out.best.column_idx[0] == UNAVAILABLE
    assert math.isnan(out.best.score[0])
    assert out.best.n_candidates[0] == 0


def test_exact_tie_chooses_shortest_window_and_matches_selector():
    out = run(scorer=RecordingScorer({("AAA", 2): 3.0, ("AAA", 3): 3.0}))
    # Equal scores 3.0 -> shortest (L=2), ADR-013.
    assert out.best.duration_weeks[0] == 2
    assert out.best.column_idx[0] == 0
    expected = select_best_window(out.windows, out.scores)
    np.testing.assert_array_equal(out.best.duration_weeks, expected.duration_weeks)
    np.testing.assert_array_equal(out.best.column_idx, expected.column_idx)
    np.testing.assert_array_equal(out.best.score, expected.score)


def test_scorer_exception_propagates():
    with pytest.raises(RuntimeError, match="scorer failed"):
        run(scorer=RaisingScorer())


# --- adapter --------------------------------------------------------------------


def test_mapping_scores_returns_value_by_ticker_and_length_and_none_when_missing():
    scores = MappingWindowScores({("AAA", 2): 1.5})
    ref2 = ScoredWindowRef(2, 4, 100.0, 90.0, 0.1)
    ref3 = ScoredWindowRef(3, 3, 100.0, 80.0, 0.2)
    assert scores.score("AAA", LAST, ref2) == 1.5
    assert scores.score("AAA", LAST, ref3) is None
    assert scores.score("BBB", LAST, ref2) is None


# --- decision week and data -----------------------------------------------------


@pytest.mark.parametrize("mode", [AdjustmentMode.RAW, AdjustmentMode.TOTAL_RETURN])
def test_panel_mode_other_than_split_adjusted_raises(mode):
    panel = default_panel(mode=mode)
    with pytest.raises(ValueError, match="split_adjusted"):
        run(panel)


def test_decision_date_before_first_week_unavailable_and_scorer_not_called():
    scorer = RecordingScorer({("AAA", 2): 1.0})
    out = run(on=FIRST_FRIDAY - dt.timedelta(days=1), scorer=scorer)
    assert out.decision_week is None
    assert scorer.calls == []
    assert not out.windows.valid.any()
    assert np.isnan(out.scores).all()
    np.testing.assert_array_equal(out.best.duration_weeks, [UNAVAILABLE] * 2)
    assert np.isnan(out.best.score).all()


@pytest.mark.parametrize(
    ("offset_days", "week_idx"),
    [(0, 5), (-1, 4), (3, 5)],  # on Friday 5, Thursday before it, Monday after it
)
def test_decision_week_is_last_week_ending_on_or_before_decision_date(
    offset_days, week_idx
):
    on = LAST + dt.timedelta(days=offset_days)
    out = run(on=on)
    assert out.decision_week == default_panel().weeks[week_idx]
    assert out.decision_date == on


def test_incomplete_week_becomes_nan_and_invalidates_windows_containing_it():
    # AAA week 3 incomplete (2 weeks back from week 5): L=2 (weeks 4..5) stays
    # valid; L=3 and L=4 contain week 3 and become invalid.
    panel = default_panel(incomplete=[("AAA", 3)])
    scorer = RecordingScorer({("AAA", 2): 1.0, ("AAA", 3): 9.0})
    out = run(panel, scorer=scorer)
    np.testing.assert_array_equal(out.windows.valid[0], [True, False, False])
    np.testing.assert_array_equal(out.windows.start_idx[0], [4, -1, -1])
    assert [w.duration_weeks for _, _, w in scorer.calls] == [2]
    assert out.best.duration_weeks[0] == 2


def test_inputs_are_not_mutated():
    panel = default_panel(incomplete=[("AAA", 3)])
    high, low, complete = panel.high.copy(), panel.low.copy(), panel.complete.copy()
    run(panel, scorer=RecordingScorer({("AAA", 2): 1.0}))
    np.testing.assert_array_equal(panel.high, high)
    np.testing.assert_array_equal(panel.low, low)
    np.testing.assert_array_equal(panel.complete, complete)


# --- no look-ahead --------------------------------------------------------------


def test_appending_later_weeks_does_not_change_result_for_decision_date():
    table = {("AAA", 2): 1.0, ("AAA", 3): 2.0, ("BBB", 2): 4.0}
    before = run(scorer=RecordingScorer(table))
    # 5 later weeks: AAA high 200 / low 10 and BBB high 100 / low 95 would change
    # HH, LL and depth (and BBB's eligibility) if they were used.
    later = weekly(
        {
            "AAA": (AAA_HIGH + [200.0] * 5, AAA_LOW + [10.0] * 5),
            "BBB": (BBB_HIGH + [100.0] * 5, BBB_LOW + [95.0] * 5),
        }
    )
    after = run(later, scorer=RecordingScorer(table))
    assert_same(before, after)
    assert before.best.duration_weeks[0] == 3


def test_week_ending_after_decision_date_is_ignored():
    # Decision on Wednesday of week 6: week 6 (ends Friday) is still in progress.
    on = LAST + dt.timedelta(days=5)
    table = {("AAA", 2): 1.0, ("AAA", 3): 2.0}
    with_partial = weekly(
        {
            "AAA": (AAA_HIGH + [300.0], AAA_LOW + [5.0]),
            "BBB": (BBB_HIGH + [100.0], BBB_LOW + [99.0]),
        }
    )
    a = run(with_partial, on=on, scorer=RecordingScorer(table))
    b = run(default_panel(), on=on, scorer=RecordingScorer(table))
    assert_same(a, b)
    assert a.decision_week == default_panel().weeks[5]
