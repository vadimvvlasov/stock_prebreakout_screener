"""Tests for best-window selection (ADR-013)."""

import dataclasses

import numpy as np
import pytest

from screener.features.base_windows import BaseWindows, enumerate_base_windows
from screener.features.best_window import BestWindow, select_best_window

NAN = np.nan


def _windows(eligible, lengths=None):
    """BaseWindows with only lengths and eligible meaningful."""
    eligible = np.asarray(eligible, dtype=bool)
    n_t, n_l = eligible.shape
    if lengths is None:
        lengths = np.arange(13, 13 + n_l, dtype=np.int64)
    lengths = np.asarray(lengths, dtype=np.int64)
    ints = np.full((n_t, n_l), -1, dtype=np.int64)
    flts = np.full((n_t, n_l), np.nan)
    return BaseWindows(
        lengths=lengths,
        start_idx=ints,
        highest_high=flts,
        lowest_low=flts,
        depth=flts,
        valid=eligible.copy(),
        eligible=eligible,
    )


def _one(eligible, scores, lengths=None):
    res = select_best_window(_windows([eligible], lengths), np.array([scores], float))
    return (
        int(res.duration_weeks[0]),
        int(res.column_idx[0]),
        float(res.score[0]),
        int(res.n_candidates[0]),
    )


def test_select_single_eligible_window_chosen_even_with_low_score():
    # Only column 2 (length 15) is eligible.
    assert _one([False, False, True], [9.0, 9.0, -5.0]) == (15, 2, -5.0, 1)


@pytest.mark.parametrize(
    ("scores", "length", "col"),
    [
        ([5.0, 3.0, 1.0], 13, 0),  # shortest is highest
        ([1.0, 3.0, 5.0], 15, 2),  # longest is highest
        ([1.0, 5.0, 3.0], 14, 1),  # middle is highest
    ],
)
def test_select_distinct_scores_highest_wins(scores, length, col):
    assert _one([True] * 3, scores) == (length, col, max(scores), 3)


def test_select_longest_52_wins_over_full_range():
    lengths = np.arange(13, 53)
    scores = np.arange(40, dtype=float)  # column 39 (52 weeks) is highest
    got = _one([True] * 40, scores, lengths)
    assert got == (52, 39, 39.0, 40)


def test_select_two_way_tie_for_top_chooses_shortest():
    # Lengths 13..16; top 4.0 at 14 and 16 -> shortest tied is 14.
    assert _one([True] * 4, [1.0, 4.0, 2.0, 4.0]) == (14, 1, 4.0, 4)


def test_select_three_way_tie_for_top_chooses_shortest():
    # Top 7.0 at 14, 15, 16 -> 14.
    assert _one([True] * 4, [1.0, 7.0, 7.0, 7.0]) == (14, 1, 7.0, 4)


def test_select_tie_below_top_does_not_change_result():
    # 2.0 ties at 13 and 14 but the top 5.0 sits at 15.
    assert _one([True] * 3, [2.0, 2.0, 5.0]) == (15, 2, 5.0, 3)


def test_select_result_independent_of_column_order():
    scores = np.array([[1.0, 4.0, 2.0, 4.0]])
    elig = np.ones((1, 4), dtype=bool)
    lengths = np.array([13, 14, 15, 16])
    base = select_best_window(_windows(elig, lengths), scores)
    perm = np.array([3, 1, 0, 2])
    shuffled = select_best_window(
        _windows(elig[:, perm], lengths[perm]), scores[:, perm]
    )
    assert base.duration_weeks[0] == shuffled.duration_weeks[0] == 14
    assert base.score[0] == shuffled.score[0]


@pytest.mark.parametrize("fill", [0.0, 100.0, -100.0, NAN, np.inf, -np.inf])
def test_select_ineligible_score_fill_does_not_matter(fill):
    # Column 1 is ineligible; whatever it holds, column 0 (3.0) wins over 2.0.
    assert _one([True, False, True], [3.0, fill, 2.0]) == (13, 0, 3.0, 2)


def test_select_higher_ineligible_score_ignored_for_lower_eligible():
    assert _one([False, True], [10.0, 1.0]) == (14, 1, 1.0, 1)


@pytest.mark.parametrize(
    "eligible",
    [[False, False, False], []],
    ids=["all-ineligible-or-invalid", "empty-row"],
)
def test_select_no_candidate_is_unavailable_without_error(eligible):
    n = len(eligible)
    got = _one(eligible, [1.0] * n)
    assert got[0] == -1 and got[1] == -1 and np.isnan(got[2]) and got[3] == 0


@pytest.mark.parametrize("bad", [NAN, np.inf, -np.inf])
def test_select_non_finite_eligible_score_never_chosen(bad):
    # Column 0 has the "best" non-finite value; column 1 (-1.0) is chosen.
    assert _one([True, True], [bad, -1.0]) == (14, 1, -1.0, 1)


@pytest.mark.parametrize("bad", [NAN, np.inf, -np.inf])
def test_select_all_non_finite_scores_unavailable(bad):
    got = _one([True, True], [bad, bad])
    assert got[0] == -1 and got[1] == -1 and np.isnan(got[2]) and got[3] == 0


def test_select_negative_and_zero_scores_compared_normally():
    assert _one([True] * 3, [-3.0, -1.0, -2.0]) == (14, 1, -1.0, 3)
    assert _one([True] * 3, [-3.0, 0.0, -2.0]) == (14, 1, 0.0, 3)


def test_select_no_length_adjustment_best_lengths_vary_and_scores_returned_as_given():
    # Best scores sit at lengths 13, 15, 16, 14: chosen lengths are not all equal.
    scores = np.array(
        [
            [9.0, 1.0, 2.0, 3.0],
            [1.0, 2.0, 9.5, 3.0],
            [1.0, 2.0, 3.0, 9.25],
            [1.0, 9.0, 2.0, 3.0],
        ]
    )
    res = select_best_window(_windows(np.ones((4, 4), bool)), scores)
    assert res.duration_weeks.tolist() == [13, 15, 16, 14]
    assert res.score.tolist() == [9.0, 9.5, 9.25, 9.0]  # row maxima, unadjusted


def test_select_rows_are_independent():
    elig = [[True, True, True], [False, False, False], [True, False, True]]
    scores = [[1.0, 5.0, 2.0], [9.0, 9.0, 9.0], [3.0, 8.0, 3.0]]
    res = select_best_window(_windows(elig), np.array(scores))
    # Row 0: max 5 at 14. Row 1: none. Row 2: eligible cols 0,2 tie at 3 -> 13.
    assert res.duration_weeks.tolist() == [14, -1, 13]
    assert res.column_idx.tolist() == [1, -1, 0]
    assert res.n_candidates.tolist() == [3, 0, 2]
    assert res.score[0] == 5.0 and np.isnan(res.score[1]) and res.score[2] == 3.0


def test_select_zero_tickers_returns_empty_arrays():
    res = select_best_window(_windows(np.zeros((0, 3), bool)), np.zeros((0, 3)))
    for arr in (res.duration_weeks, res.column_idx, res.score, res.n_candidates):
        assert arr.shape == (0,)


def test_select_zero_lengths_is_unavailable():
    res = select_best_window(_windows(np.zeros((2, 0), bool)), np.zeros((2, 0)))
    assert res.duration_weeks.tolist() == [-1, -1]
    assert res.n_candidates.tolist() == [0, 0]


def test_select_result_is_frozen_dataclass_with_parallel_arrays():
    res = select_best_window(_windows([[True, True]]), np.array([[1.0, 2.0]]))
    assert isinstance(res, BestWindow)
    assert dataclasses.is_dataclass(res)
    with pytest.raises(dataclasses.FrozenInstanceError):
        res.score = np.zeros(1)  # type: ignore[misc]
    assert res.duration_weeks.dtype == np.int64


def test_select_shape_mismatch_raises_value_error():
    with pytest.raises(ValueError, match="shape mismatch"):
        select_best_window(_windows([[True, True]]), np.zeros((1, 3)))


def test_select_non_2d_scores_raise_value_error():
    with pytest.raises(ValueError, match="2-D"):
        select_best_window(_windows([[True, True]]), np.zeros(2))


def _panel(n_weeks):
    rng = np.random.default_rng(7)  # fixed seed: deterministic
    close = 100 + np.cumsum(rng.normal(0, 0.3, size=(2, n_weeks)), axis=1)
    return close + 1.0, close - 1.0


def _scores_for(windows):
    # Score depends only on the window's own data (depth), so it is point-in-time.
    return np.where(windows.eligible, -windows.depth, NAN)


def test_select_no_look_ahead_appending_weeks_keeps_decision_week_result():
    high, low = _panel(70)
    t = 59  # decision week index; weeks 0..t are known
    known = enumerate_base_windows(high[:, : t + 1], low[:, : t + 1])
    # Append weeks with very different values, then decide again at week t.
    high_ext = np.concatenate([high[:, : t + 1], high[:, t + 1 :] * 3.0], axis=1)
    low_ext = np.concatenate([low[:, : t + 1], low[:, t + 1 :] * 0.1], axis=1)
    assert high_ext.shape[1] > t + 1  # later weeks really exist
    again = enumerate_base_windows(high_ext[:, : t + 1], low_ext[:, : t + 1])
    res_a = select_best_window(known, _scores_for(known))
    res_b = select_best_window(again, _scores_for(again))
    assert res_a.n_candidates.min() > 0  # guard: real choices are compared
    for f in dataclasses.fields(BestWindow):
        np.testing.assert_array_equal(getattr(res_a, f.name), getattr(res_b, f.name))
