"""Tests for base boundary freezing (ADR-014)."""

import dataclasses

import numpy as np
import pytest

from screener.features.base_freeze import FrozenBase, freeze_base_boundaries
from screener.features.base_windows import UNAVAILABLE, enumerate_base_windows

NAN = np.nan


def _live(n_days, res=100.0, hh=105.0, ll=80.0, dur=20, n_tickers=1):
    shape = (n_tickers, n_days)
    return (
        np.full(shape, res),
        np.full(shape, hh),
        np.full(shape, ll),
        np.full(shape, dur, dtype=np.int64),
    )


def _run(close, live):
    return freeze_base_boundaries(np.asarray(close, dtype=float), *live)


def test_freeze_close_above_on_day_k_carries_day_k_values_from_k_on():
    # Closes 99, 99, 101 -> first above 100 on day 2 (k = 2).
    res, hh, ll, dur = _live(5)
    res[0, 3:] = 120.0  # live level moves after the freeze
    hh[0, 2] = 106.0
    out = _run([[99, 99, 101, 102, 103]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [2]
    assert out.frozen.tolist() == [[False, False, True, True, True]]
    assert out.resistance[0].tolist() == [100, 100, 100, 100, 100]
    assert out.highest_high[0].tolist() == [105, 105, 106, 106, 106]


@pytest.mark.parametrize(
    ("close", "expected_idx"),
    [(100.00, -1), (100.01, 0), (99.99, -1)],
)
def test_freeze_close_vs_level_boundary_only_strictly_above_freezes(
    close, expected_idx
):
    out = _run([[close, 90.0]], _live(2))
    assert out.freeze_day_idx.tolist() == [expected_idx]


def test_freeze_live_values_change_after_freeze_output_stays_at_freeze_day():
    res, hh, ll, dur = _live(4)
    res[0, 2:] = 110.0
    hh[0, 2:] = 120.0
    ll[0, 2:] = 70.0
    dur[0, 2:] = 30
    out = _run([[99, 101, 130, 130]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [1]
    assert out.resistance[0, 1:].tolist() == [100.0, 100.0, 100.0]
    assert out.highest_high[0, 1:].tolist() == [105.0] * 3
    assert out.lowest_low[0, 1:].tolist() == [80.0] * 3
    assert out.duration_weeks[0, 1:].tolist() == [20, 20, 20]


def test_freeze_live_values_change_before_freeze_output_follows_them():
    res, hh, ll, dur = _live(4)
    res[0, :3] = [100.0, 101.0, 102.0]
    dur[0, :3] = [20, 21, 22]
    out = _run([[99, 99, 99, 105]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [3]
    assert out.resistance[0, :3].tolist() == [100.0, 101.0, 102.0]
    assert out.duration_weeks[0, :3].tolist() == [20, 21, 22]
    assert not out.frozen[0, :3].any()


def test_freeze_close_falls_back_below_level_stays_frozen():
    out = _run([[99, 101, 90, 80]], _live(4))
    assert out.frozen.tolist() == [[False, True, True, True]]
    assert out.resistance[0, 1:].tolist() == [100.0] * 3


def test_freeze_first_day_above_level_freezes_on_day_zero():
    out = _run([[101, 99]], _live(2))
    assert out.freeze_day_idx.tolist() == [0]
    assert out.frozen.tolist() == [[True, True]]


def test_freeze_never_above_level_output_equals_input_and_not_frozen():
    res, hh, ll, dur = _live(3)
    res[0] = [100.0, 101.0, 102.0]
    out = _run([[90, 95, 100]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [UNAVAILABLE]
    assert not out.frozen.any()
    np.testing.assert_array_equal(out.resistance, res)
    np.testing.assert_array_equal(out.highest_high, hh)
    np.testing.assert_array_equal(out.lowest_low, ll)
    np.testing.assert_array_equal(out.duration_weeks, dur)


def test_freeze_nan_close_on_would_be_day_does_not_freeze_next_valid_does():
    out = _run([[99, NAN, 101, 102]], _live(4))
    assert out.freeze_day_idx.tolist() == [2]
    assert out.frozen.tolist() == [[False, False, True, True]]


def test_freeze_nan_live_resistance_with_high_close_does_not_freeze():
    res, hh, ll, dur = _live(2)
    res[0, 0] = NAN
    out = _run([[500, 99]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [UNAVAILABLE]


def test_freeze_unavailable_duration_with_high_close_does_not_freeze():
    res, hh, ll, dur = _live(2)
    dur[0, 0] = UNAVAILABLE
    out = _run([[500, 99]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [UNAVAILABLE]


def test_freeze_infinite_close_never_freezes():
    out = _run([[np.inf, 99]], _live(2))
    assert out.freeze_day_idx.tolist() == [UNAVAILABLE]


def test_freeze_infinite_level_never_freezes():
    res, hh, ll, dur = _live(2)
    res[0, 0] = -np.inf  # close 101 > -inf would be true if not guarded
    out = _run([[101, 99]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [UNAVAILABLE]


def test_freeze_two_consecutive_days_above_first_one_wins():
    res, hh, ll, dur = _live(3)
    res[0, 2] = 200.0
    out = _run([[99, 101, 102]], (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [1]
    assert out.resistance[0, 2] == 100.0


def test_freeze_multi_ticker_rows_are_independent():
    # Row 0 freezes on day 2, row 1 never, row 2 on day 0.
    res, hh, ll, dur = _live(3, n_tickers=3)
    close = [[99, 99, 101], [90, 91, 92], [101, 99, 99]]
    out = _run(close, (res, hh, ll, dur))
    assert out.freeze_day_idx.tolist() == [2, UNAVAILABLE, 0]
    assert out.frozen.tolist() == [
        [False, False, True],
        [False, False, False],
        [True, True, True],
    ]


def test_freeze_zero_tickers_and_zero_days_return_empty_arrays():
    for shape in [(0, 5), (3, 0), (0, 0)]:
        live = (
            np.empty(shape),
            np.empty(shape),
            np.empty(shape),
            np.empty(shape, dtype=np.int64),
        )
        out = freeze_base_boundaries(np.empty(shape), *live)
        assert out.frozen.shape == shape
        assert out.resistance.shape == shape
        assert out.freeze_day_idx.shape == (shape[0],)
        assert (out.freeze_day_idx == UNAVAILABLE).all()


@pytest.mark.parametrize("bad", ["close_1d", "live_1d", "mismatch"])
def test_freeze_bad_shapes_raise_value_error(bad):
    close = np.ones((2, 3))
    live = _live(3, n_tickers=2)
    if bad == "close_1d":
        close = np.ones(3)
    elif bad == "live_1d":
        live = (live[0][0], *live[1:])
    else:
        live = _live(4, n_tickers=2)
    with pytest.raises(ValueError):
        freeze_base_boundaries(close, *live)


def test_freeze_inputs_are_not_mutated():
    close = np.array([[99.0, 101.0, 90.0]])
    live = _live(3)
    live[0][0, 2] = 150.0
    copies = [close.copy(), *(a.copy() for a in live)]
    freeze_base_boundaries(close, *live)
    for original, copy in zip([close, *live], copies, strict=True):
        np.testing.assert_array_equal(original, copy)


def _assert_same_prefix(short, long, t):
    for f in dataclasses.fields(FrozenBase):
        a, b = getattr(short, f.name), getattr(long, f.name)
        if f.name == "freeze_day_idx":
            continue
        np.testing.assert_array_equal(a[:, : t + 1], b[:, : t + 1])


def test_freeze_no_look_ahead_appending_days_keeps_prefix_result():
    t = 4
    close = np.array([[99, 99, 99, 99, 99, 160, 80, 130]], dtype=float)
    res, hh, ll, dur = _live(8)
    res[0, 5:] = 150.0  # later boundary change
    dur[0, 5:] = 40
    short = freeze_base_boundaries(
        close[:, : t + 1],
        res[:, : t + 1],
        hh[:, : t + 1],
        ll[:, : t + 1],
        dur[:, : t + 1],
    )
    long = freeze_base_boundaries(close, res, hh, ll, dur)
    assert long.freeze_day_idx.tolist() == [5]  # later breakout exists
    assert short.freeze_day_idx.tolist() == [UNAVAILABLE]
    _assert_same_prefix(short, long, t)


def test_freeze_no_look_ahead_with_real_window_chain():
    rng = np.random.default_rng(7)
    weeks = 70
    t = 59
    base = 100 + np.cumsum(rng.normal(0, 1, size=(2, weeks)), axis=1)
    high, low = base + 2.0, base - 2.0

    def live_from(weeks_known):
        # Hand-built daily live arrays: one day per week, carried from the
        # window enumeration of weeks 0..w-1 (13-week window, always eligible).
        hh_l, ll_l = [], []
        for w in range(13, weeks_known + 1):
            bw = enumerate_base_windows(high[:, :w], low[:, :w], max_depth=1.0)
            hh_l.append(bw.highest_high[:, 0])
            ll_l.append(bw.lowest_low[:, 0])
        hh = np.stack(hh_l, axis=1)
        ll = np.stack(ll_l, axis=1)
        res = hh - 1.0
        dur = np.full(hh.shape, 13, dtype=np.int64)
        return hh, ll, res, dur

    hh_s, ll_s, res_s, dur_s = live_from(t + 1)
    hh_l, ll_l, res_l, dur_l = live_from(weeks)
    n_short = hh_s.shape[1]
    close_long = (high + low)[:, 12:] / 2 + 1.5
    close_long[:, n_short:] *= 2.0  # later breakout in the extension
    short = freeze_base_boundaries(close_long[:, :n_short], res_s, hh_s, ll_s, dur_s)
    long = freeze_base_boundaries(close_long, res_l, hh_l, ll_l, dur_l)
    assert long.frozen.any()  # guard: freezing really happens
    _assert_same_prefix(short, long, n_short - 1)
