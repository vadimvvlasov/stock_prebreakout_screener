"""Tests for the weekly breakout confirmation rule (task 47, spec 13, 14).

Hand-made arrays below are synthetic (synthetic=True). The resampling test
uses the task 5 generator and checks its ``synthetic`` marker.

Default set-up of ``_run``: 12 complete weeks, resistance 100, ATR 4, volume
1000 in every week, so ``required_close = 100 + 0.5 * 4 = 102`` and the
10-week average before week 10 or 11 is 1000.
"""

from datetime import date

import numpy as np
import pytest
from _support.synthetic_ohlcv import Flat, SeriesSpec, Trend, generate

from screener.calendars import NyseCalendar
from screener.data.panel_loader import VALID, Panel
from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode
from screener.features.atr import atr as weekly_atr
from screener.features.breakout_confirmation import (
    BreakoutConfirmation,
    confirm_breakouts,
)

NAN = np.nan
INF = np.inf
N_WEEKS = 12
LAST = N_WEEKS - 1


def _row(value, n=N_WEEKS, dtype=float):
    return np.full((1, n), value, dtype=dtype)


def _run(
    close=100.0,
    volume=1000.0,
    atr=4.0,
    resistance=100.0,
    complete=True,
    n=N_WEEKS,
    **params,
):
    """Broadcast scalars or rows to (1, n); returns the result."""

    def arr(value, dtype=float):
        return np.broadcast_to(np.asarray(value, dtype=dtype), (1, n)).copy()

    return confirm_breakouts(
        arr(close),
        arr(volume),
        arr(atr),
        arr(resistance),
        arr(complete, dtype=bool),
        **params,
    )


def _at_last(close=102.0, last_volume=1500.0, **kwargs):
    """Week LAST gets ``close`` and ``last_volume``; earlier weeks stay default."""
    closes = _row(100.0)
    closes[0, LAST] = close
    volumes = _row(1000.0)
    volumes[0, LAST] = last_volume
    return _run(close=closes, volume=volumes, **kwargs)


# --- price condition (spec 14.1) ---------------------------------------------


@pytest.mark.parametrize(
    ("close", "expected"),
    [
        (102.0, True),  # exactly 100 + 0.5 * 4
        (101.75, False),  # one step (0.25) below
        (102.25, True),  # one step above
    ],
)
def test_price_ok_boundary_is_inclusive(close, expected):
    out = _at_last(close=close)
    assert out.required_close[0, LAST] == 102.0
    assert out.price_ok[0, LAST] == expected
    assert out.confirmed[0, LAST] == expected  # volume 1500 = 1.5 * 1000 passes


def test_close_above_resistance_but_below_buffer_does_not_confirm():
    # 101.0 > resistance 100, but below 100 + 0.5 * 4 = 102.
    out = _at_last(close=101.0)
    assert out.price_ok[0, LAST] is np.False_
    assert out.confirmed[0, LAST] is np.False_


def test_buffer_multiple_can_be_overridden():
    # buffer 1.0: required 100 + 1.0 * 4 = 104; 102 now fails, 104 passes.
    assert _at_last(close=102.0, buffer_atr=1.0).price_ok[0, LAST] is np.False_
    out = _at_last(close=104.0, buffer_atr=1.0)
    assert out.required_close[0, LAST] == 104.0
    assert out.price_ok[0, LAST] is np.True_


# --- volume condition (spec 14.2, 14.3) --------------------------------------


@pytest.mark.parametrize(
    ("last_volume", "expected"),
    [
        (1500.0, True),  # exactly 1.5 * 1000
        (1499.0, False),  # one step below
        (1501.0, True),  # one step above
    ],
)
def test_volume_ok_boundary_is_inclusive(last_volume, expected):
    out = _at_last(last_volume=last_volume)
    assert out.avg_volume_10w[0, LAST] == 1000.0
    assert out.volume_ok[0, LAST] == expected


def test_average_excludes_breakout_week():
    # Weeks 0..10 hold volumes 100, 200, ..., 1100; week 11 has 1e9.
    volumes = np.array([[100.0 * (k + 1) for k in range(11)] + [1e9]])
    out = _run(volume=volumes)
    # Week 11 averages weeks 1..10: (200 + ... + 1100) / 10 = 6500 / 10 = 650.
    assert out.avg_volume_10w[0, 11] == 650.0
    # Week 10 averages weeks 0..9: (100 + ... + 1000) / 10 = 5500 / 10 = 550.
    assert out.avg_volume_10w[0, 10] == 550.0


def test_average_uses_only_previous_ten_weeks():
    base = _run().avg_volume_10w[0, LAST]
    volumes = _row(1000.0)
    volumes[0, LAST - 11] = 1e9  # week 0 is w-11 for w = 11
    out = _run(volume=volumes)
    # Weeks 1..10 are all 1000, so the average stays 1000.
    assert base == 1000.0
    assert out.avg_volume_10w[0, LAST] == 1000.0


def test_volume_multiple_and_lookback_can_be_overridden():
    # lookback 2, multiple 2.0: week 2 averages weeks 0, 1 = (1000 + 3000) / 2.
    volumes = np.array([[1000.0, 3000.0, 4000.0]])
    out = _run(volume=volumes, n=3, volume_multiple=2.0, lookback_weeks=2)
    assert np.isnan(out.avg_volume_10w[0, :2]).all()  # fewer than 2 prior weeks
    assert out.avg_volume_10w[0, 2] == 2000.0
    assert out.volume_ok[0, 2] is np.True_  # 4000 >= 2.0 * 2000


# --- both together -------------------------------------------------------------


@pytest.mark.parametrize(
    ("close", "last_volume", "price", "volume", "confirmed"),
    [
        (102.0, 1500.0, True, True, True),  # both met
        (102.0, 1499.0, True, False, False),  # only price
        (101.75, 1500.0, False, True, False),  # only volume
    ],
)
def test_confirmed_needs_price_and_volume(close, last_volume, price, volume, confirmed):
    out = _at_last(close=close, last_volume=last_volume)
    assert out.price_ok[0, LAST] == price
    assert out.volume_ok[0, LAST] == volume
    assert out.confirmed[0, LAST] == confirmed


# --- completed weeks only ------------------------------------------------------


def test_incomplete_week_never_confirms():
    complete = _row(True, dtype=bool)
    complete[0, LAST] = False
    out = _at_last(close=110.0, last_volume=5000.0, complete=complete)
    assert out.price_ok[0, LAST] is np.True_
    assert out.volume_ok[0, LAST] is np.True_
    assert out.confirmed[0, LAST] is np.False_


CAL = NyseCalendar()
# 20 ISO weeks, Mon 2024-06-03 .. Fri 2024-10-18. Week 19 (Oct 14-18) is the
# breakout week; Wed 2024-10-16 is mid-week.
START = date(2024, 6, 3)
BREAKOUT_MONDAY = date(2024, 10, 14)
MID_WEEK = date(2024, 10, 16)
WEEK_END = date(2024, 10, 18)
RESISTANCE = 101.0


def _synthetic_daily_panel(as_of: date) -> Panel:
    spec = SeriesSpec(
        start=START,
        seed=47,
        segments=(
            Flat(95, 0.01),  # 19 weeks Mon-Fri, closes within 100 +- 1%
            Trend(1, 0.20, 0.0),  # Mon Oct 14: close = previous close * 1.2
            Flat(4, 0.0),  # Tue-Fri: same close
        ),
    )
    series = generate(spec)
    assert series.metadata["synthetic"] is True
    # The generator has no holidays; keep only NYSE sessions up to as_of.
    sessions = set(CAL.sessions(START, as_of))
    bars = [b for b in series.bars if b.date in sessions]
    # Breakout-week volume is set by hand (the generator draws 0.9M-1.1M a day).
    volume = [2_000_000.0 if b.date >= BREAKOUT_MONDAY else b.volume for b in bars]

    def field(name):
        return np.array([[getattr(b, name) for b in bars]], dtype=float)

    return Panel(
        tickers=("SYN",),
        dates=tuple(b.date for b in bars),
        open=field("open"),
        high=field("high"),
        low=field("low"),
        close=field("close"),
        volume=np.array([volume]),
        quality=np.full((1, len(bars)), VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )


def _confirm_from_resampled(as_of: date):
    weekly = resample_weekly(_synthetic_daily_panel(as_of), CAL, as_of)
    atr_values, _ = weekly_atr(weekly.high, weekly.low, weekly.close, 14)
    out = confirm_breakouts(
        weekly.close,
        weekly.volume,
        atr_values,
        np.full(weekly.close.shape, RESISTANCE),
        weekly.complete,
    )
    return weekly, out


def test_resampled_unfinished_week_has_no_column_and_cannot_confirm():
    weekly, out = _confirm_from_resampled(MID_WEEK)
    # Only the 19 finished weeks exist; the last one ends Fri Oct 11.
    assert len(weekly.weeks) == 19
    assert weekly.week_end[-1] == date(2024, 10, 11)
    assert out.confirmed.shape == (1, 19)
    # Flat closes stay <= 101 = resistance, below any positive ATR buffer.
    assert not out.confirmed.any()


def test_resampled_finished_breakout_week_confirms():
    weekly, out = _confirm_from_resampled(WEEK_END)
    assert len(weekly.weeks) == 20
    assert weekly.week_end[-1] == WEEK_END
    # Hand bounds: flat weeks span at most 100 * 1.01^2 - 100 * 0.99^2 ~ 4.0 and
    # the breakout week's TR is <= ~22, so ATR(14) at week 19 is a few points
    # and required close ~ 101 + 0.5 * ATR < 105, while the week closes
    # >= 99 * 1.2 = 118.8. Volume 5 * 2M = 10M >= 1.5 * (<= 5.5M) = 8.25M.
    assert out.required_close[0, 19] < 105.0
    assert weekly.close[0, 19] >= 118.8
    assert out.price_ok[0, 19] is np.True_
    assert out.volume_ok[0, 19] is np.True_
    assert out.confirmed[0].tolist() == [False] * 19 + [True]


# --- unknown or invalid input never confirms -----------------------------------


def test_fewer_than_ten_prior_weeks_gives_nan_average():
    out = _run(close=110.0, volume=5000.0)
    # Weeks 0..9 have fewer than 10 weeks before them.
    assert np.isnan(out.avg_volume_10w[0, :10]).all()
    assert not out.volume_ok[0, :10].any()
    assert not out.confirmed[0, :10].any()
    assert out.avg_volume_10w[0, 10] == 5000.0  # first week with 10 prior weeks


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("complete", False),
        ("volume", NAN),
        ("volume", INF),
        ("volume", -1.0),
    ],
)
def test_unusable_prior_week_gives_nan_average(field, value):
    volumes = _row(1000.0)
    complete = _row(True, dtype=bool)
    target = volumes if field == "volume" else complete
    target[0, 5] = value  # week 5 is inside the window of weeks 10 and 11
    out = _at_last(close=110.0, last_volume=5000.0)  # baseline confirms
    assert out.confirmed[0, LAST] is np.True_
    closes = _row(110.0)
    volumes[0, LAST] = 5000.0
    out = _run(close=closes, volume=volumes, complete=complete)
    assert np.isnan(out.avg_volume_10w[0, LAST])
    assert out.volume_ok[0, LAST] is np.False_
    assert out.confirmed[0, LAST] is np.False_


def test_zero_average_volume_never_passes():
    volumes = _row(0.0)
    volumes[0, LAST] = 5000.0
    out = _run(close=110.0, volume=volumes)
    assert out.avg_volume_10w[0, LAST] == 0.0
    assert out.volume_ok[0, LAST] is np.False_
    assert out.confirmed[0, LAST] is np.False_


@pytest.mark.parametrize("value", [NAN, INF, -1500.0, 0.0])
def test_unusable_breakout_week_volume_fails(value):
    out = _at_last(close=110.0, last_volume=value)
    assert out.avg_volume_10w[0, LAST] == 1000.0
    assert out.volume_ok[0, LAST] is np.False_
    assert out.confirmed[0, LAST] is np.False_


@pytest.mark.parametrize(
    ("field", "value", "required_nan"),
    [
        ("atr", NAN, True),
        ("atr", INF, True),
        ("atr", 0.0, True),
        ("atr", -4.0, True),
        ("resistance", NAN, True),
        ("resistance", INF, True),
        ("resistance", 0.0, True),
        ("resistance", -100.0, True),
        ("close", NAN, False),
        ("close", INF, False),
    ],
)
def test_unusable_price_input_fails(field, value, required_nan):
    values = {"atr": _row(4.0), "resistance": _row(100.0), "close": _row(110.0)}
    values[field][0, LAST] = value
    volumes = _row(1000.0)
    volumes[0, LAST] = 5000.0
    out = _run(volume=volumes, **values)
    assert np.isnan(out.required_close[0, LAST]) == required_nan
    assert out.price_ok[0, LAST] is np.False_
    assert out.confirmed[0, LAST] is np.False_


def test_first_weekly_atr_bars_are_nan_and_never_confirm():
    # Wilder ATR(14) is NaN for weeks 0..13 (TR[0] is NaN, seed at week 14).
    n = 16
    high = np.full((1, n), 104.0)
    low = np.full((1, n), 100.0)
    close = np.full((1, n), 102.0)
    atr_values, _ = weekly_atr(high, low, close, 14)
    out = _run(close=110.0, volume=5000.0, atr=atr_values, n=n)
    assert np.isnan(out.required_close[0, :14]).all()
    assert not out.price_ok[0, :14].any()
    # Week 14: every TR = 104 - 100 = 4, ATR = 4, required = 100 + 2 = 102.
    assert out.required_close[0, 14] == 102.0
    assert out.price_ok[0, 14] is np.True_


@pytest.mark.parametrize("shape", [(0, 0), (0, 5), (3, 0)])
def test_empty_inputs_give_empty_arrays(shape):
    f = np.empty(shape)
    out = confirm_breakouts(f, f, f, f, np.empty(shape, dtype=bool))
    for arr in (
        out.confirmed,
        out.price_ok,
        out.volume_ok,
        out.required_close,
        out.avg_volume_10w,
    ):
        assert arr.shape == shape


# --- which resistance is used --------------------------------------------------


def test_each_week_uses_its_own_resistance_column():
    # Weeks 10 and 11 both close at 106 with volume 1500 (avg 1000), ATR 4.
    # Week 10 resistance 103 -> required 105, passes; week 11 resistance 105
    # -> required 107, fails.
    resistance = _row(100.0)
    resistance[0, 10], resistance[0, 11] = 103.0, 105.0
    volumes = _row(1000.0)
    volumes[0, 10:] = 1500.0
    out = _run(close=106.0, volume=volumes, resistance=resistance)
    assert out.required_close[0, 10:].tolist() == [105.0, 107.0]
    assert out.confirmed[0, 10:].tolist() == [True, False]


# --- no memory, no look-ahead, independence -----------------------------------


def test_failed_week_does_not_block_later_week_and_several_weeks_confirm():
    n = 23
    closes = np.full((1, n), 100.0)
    closes[0, 20:] = 110.0
    volumes = np.full((1, n), 1000.0)
    volumes[0, 20] = 1000.0  # week 20 fails on volume (avg 1000, needs 1500)
    volumes[0, 21] = 2000.0  # week 21: avg of 11..20 = 1000 -> passes
    volumes[0, 22] = 2000.0  # week 22: avg of 12..21 = 1100 -> 1650, passes
    out = _run(close=closes, volume=volumes, n=n)
    assert out.price_ok[0, 20:].tolist() == [True, True, True]
    assert out.avg_volume_10w[0, 22] == 1100.0
    assert out.confirmed[0, 20:].tolist() == [False, True, True]


def _random_inputs(seed: int, n_tickers: int = 3, n_weeks: int = 30):
    rng = np.random.default_rng(seed)
    close = rng.uniform(95.0, 115.0, (n_tickers, n_weeks))
    volume = rng.uniform(500.0, 2500.0, (n_tickers, n_weeks))
    volume[rng.random((n_tickers, n_weeks)) < 0.02] = NAN
    atr = rng.uniform(1.0, 6.0, (n_tickers, n_weeks))
    resistance = np.full((n_tickers, n_weeks), 100.0)
    complete = rng.random((n_tickers, n_weeks)) < 0.98
    return close, volume, atr, resistance, complete


def _all_parts(out: BreakoutConfirmation, cols=slice(None), rows=slice(None)):
    """Every output array as nested lists (NaN as -1 so lists compare equal)."""
    parts = (
        out.confirmed,
        out.price_ok,
        out.volume_ok,
        np.nan_to_num(out.required_close, nan=-1.0),
        np.nan_to_num(out.avg_volume_10w, nan=-1.0),
    )
    return [p[rows][:, cols].tolist() for p in parts]


@pytest.mark.parametrize("w", [0, 9, 10, 15, 28])
def test_no_look_ahead_later_weeks_appended_or_altered(w):
    inputs = _random_inputs(seed=1)
    full = confirm_breakouts(*inputs)
    truncated = confirm_breakouts(*(a[:, : w + 1] for a in inputs))
    altered = [a.copy() for a in inputs]
    for a in altered[:4]:
        a[:, w + 1 :] = 1e6
    altered[4][:, w + 1 :] = False
    changed = confirm_breakouts(*altered)

    prefix = slice(0, w + 1)
    assert full.confirmed.any()  # the comparison is not trivially all False
    assert _all_parts(truncated) == _all_parts(full, prefix)
    assert _all_parts(changed, prefix) == _all_parts(full, prefix)


def test_rows_are_independent():
    inputs = _random_inputs(seed=3)
    full = confirm_breakouts(*inputs)
    altered = [a.copy() for a in inputs]
    for a in altered[:4]:
        a[1] = NAN
    altered[4][1] = False
    changed = confirm_breakouts(*altered)
    assert not changed.confirmed[1].any()
    others = [0, 2]
    assert _all_parts(changed, rows=others) == _all_parts(full, rows=others)


def test_inputs_are_not_mutated():
    inputs = _random_inputs(seed=2)
    copies = [a.copy() for a in inputs]
    confirm_breakouts(*inputs)
    for original, copy in zip(inputs, copies, strict=True):
        np.testing.assert_array_equal(original, copy)


def test_result_is_frozen():
    out = _run()
    assert isinstance(out, BreakoutConfirmation)
    with pytest.raises(AttributeError):
        out.confirmed = None  # type: ignore[misc]


# --- validation ----------------------------------------------------------------


def _valid_arrays(shape=(1, 3)):
    return {
        "close": np.full(shape, 100.0),
        "volume": np.full(shape, 1000.0),
        "atr": np.full(shape, 4.0),
        "resistance": np.full(shape, 100.0),
        "complete": np.ones(shape, dtype=bool),
    }


@pytest.mark.parametrize("bad", ["volume", "atr", "resistance", "complete"])
def test_shape_mismatch_raises(bad):
    arrays = _valid_arrays()
    arrays[bad] = _valid_arrays((1, 2))[bad]
    with pytest.raises(ValueError, match=f"shape mismatch: {bad}"):
        confirm_breakouts(*arrays.values())


@pytest.mark.parametrize("bad", ["close", "volume", "atr", "resistance", "complete"])
def test_not_2d_raises(bad):
    arrays = _valid_arrays()
    arrays[bad] = arrays[bad][0]  # 1-D
    with pytest.raises(ValueError, match=f"{bad} must be 2-D"):
        confirm_breakouts(*arrays.values())


@pytest.mark.parametrize("bad", [np.array([[1.0, NAN, 0.0]]), np.array([[1, 1, 0]])])
def test_non_bool_complete_raises(bad):
    # A float NaN would cast to True; unknown completeness must not pass.
    arrays = _valid_arrays()
    arrays["complete"] = bad
    with pytest.raises(ValueError, match="complete must be a bool array"):
        confirm_breakouts(*arrays.values())


@pytest.mark.parametrize(
    "params",
    [
        {"buffer_atr": -0.5},
        {"buffer_atr": NAN},
        {"volume_multiple": INF},
        {"volume_multiple": -1.0},
        {"lookback_weeks": 0},
    ],
)
def test_invalid_parameters_raise(params):
    with pytest.raises(ValueError, match="must be"):
        confirm_breakouts(*_valid_arrays().values(), **params)
