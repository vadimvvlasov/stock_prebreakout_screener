"""Tests for the weekly breakout confirmation read from the panels (#181).

Synthetic data (synthetic=True), see ``tests/state_panels.py``: NYSE sessions
2024-04-01 .. 07-26 (weeks 0..16), daily high/low = close +- 1, weekly
volume 5M unless overridden. The snapshot source is a fake (an injected
protocol); boundaries, ATR and confirmation are the real functions.

Weekly ATR(14) by hand: a flat week at 100 has H 101, L 99, previous close
100, so TR = 2. ATR seeds at week 14 with mean(TR[1..14]) = 2.0 and then
``ATR[w] = (13 * ATR[w-1] + TR[w]) / 14``.
"""

import dataclasses
from datetime import date

import numpy as np
import pytest

from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode
from screener.features.atr import atr
from screener.features.base_freeze_panel import frozen_boundaries_from_panel
from screener.features.breakout_confirmation_panel import (
    breakout_confirmation_from_panel,
)
from screener.features.panel_weeks import weekly_field
from tests.state_panels import (
    CAL,
    DAYS,
    PASSING_SNAPSHOT,
    FakeWeekSource,
    breakout_closes,
    cut,
    day,
    flat_closes,
    make_daily,
    panels,
)

SYNTHETIC = True
NAN = np.nan
BREAKOUT_VOLUME = {"AAA": {15: 10_000_000.0}}  # week 15 = 2 x the 5M average


def run(weekly, daily, source=None):
    source = source or FakeWeekSource(weekly.tickers)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    return boundaries, breakout_confirmation_from_panel(weekly, daily, boundaries)


def breakout_panels(**kw):
    closes = {"AAA": breakout_closes(), "BBB": flat_closes()}
    return panels(closes, volumes=BREAKOUT_VOLUME, **kw)


# --- weekly inputs --------------------------------------------------------------


def test_weekly_resistance_is_frozen_resistance_on_week_end_session():
    weekly, daily = breakout_panels()
    boundaries, out = run(weekly, daily)
    ends = [day(e) for e in weekly.week_end]
    np.testing.assert_array_equal(
        out.weekly_resistance, boundaries.frozen.resistance[:, ends]
    )
    # Hand values: week 0 ends Fri 04-05, no completed week before it -> NaN;
    # every later week_end carries (or froze at) the fake level 104.
    np.testing.assert_array_equal(out.weekly_resistance[0], [NAN] + [104.0] * 16)


def test_weekly_atr_equals_atr_on_cut_weekly_bars():
    weekly, daily = breakout_panels()
    _, out = run(weekly, daily)
    n = len(weekly.week_end)
    expected = atr(
        weekly_field(weekly, weekly.high, n),
        weekly_field(weekly, weekly.low, n),
        weekly_field(weekly, weekly.close, n),
        14,
    )[0]
    np.testing.assert_array_equal(out.weekly_atr, expected)
    # Hand values for AAA: NaN before week 14, 2.0 at week 14; week 15 has
    # H 109, L 102, previous close 100 -> TR 9 -> (13 * 2 + 9) / 14 = 2.5;
    # week 16 has H 101, L 99, previous close 108 -> TR 9 -> 41.5 / 14.
    assert np.isnan(out.weekly_atr[0, :14]).all()
    assert out.weekly_atr[0, 14:].tolist() == pytest.approx([2.0, 2.5, 41.5 / 14])


# --- daily flag -----------------------------------------------------------------


def test_daily_confirmed_only_on_week_end_session_of_confirming_week():
    weekly, daily = breakout_panels()
    _, out = run(weekly, daily)
    # Week 15: close 108 >= 104 + 0.5 * 2.5 = 105.25 and volume 10M >= 1.5 x
    # 5M (average of weeks 5..14) -> confirmed; no other week passes price.
    assert np.flatnonzero(out.confirmation.confirmed[0]).tolist() == [15]
    assert np.flatnonzero(out.daily_confirmed[0]).tolist() == [day(date(2024, 7, 19))]
    # Mon..Thu of that week stay False; BBB (flat 100) never confirms.
    week = slice(day(date(2024, 7, 15)), day(date(2024, 7, 18)) + 1)
    assert not out.daily_confirmed[0, week].any()
    assert not out.daily_confirmed[1].any()
    assert out.daily_confirmed.shape == (2, len(DAYS))


def test_breakout_on_week_end_session_confirms_against_level_frozen_that_day():
    # Fake snapshots: 104 for weeks 0..14; from week 15 (decision date Fri
    # 07-19) on the level would be 110. AAA closes 100 except Fri 07-19 = 108.
    closes = flat_closes()
    closes[day(date(2024, 7, 19))] = 108.0
    weekly, daily = panels({"AAA": closes}, volumes=BREAKOUT_VOLUME)
    friday = date(2024, 7, 19)

    def snap(ticker, on):
        return (110.0, 111.0, 80.0, 10) if on >= friday else PASSING_SNAPSHOT

    boundaries, out = run(weekly, daily, FakeWeekSource(("AAA",), snap=snap))
    # Fri 07-19 carries week 14 (104): 108 > 104 freezes on the Friday itself.
    assert boundaries.frozen.freeze_day_idx.tolist() == [day(friday)]
    assert out.weekly_resistance[0, 15] == 104.0
    # Week 15: H 109, L 99, previous close 100 -> TR 10 -> ATR 36 / 14;
    # required 104 + 0.5 * 36 / 14 = 105.29 <= 108 -> confirmed vs 104.
    assert out.confirmation.required_close[0, 15] == pytest.approx(104 + 18 / 14)
    assert out.daily_confirmed[0, day(friday)]
    # Without the freeze the next Monday would carry the week 15 level 110.
    assert boundaries.live.resistance[0, day(date(2024, 7, 22))] == 110.0


def _incomplete_week():
    weekly, daily = breakout_panels()
    volume = daily.volume.copy()
    volume[0, day(date(2024, 7, 17))] = NAN  # Wed of week 15: no full bar
    daily = dataclasses.replace(daily, volume=volume)
    return resample_weekly(daily, CAL, DAYS[-1]), daily, None


def _unfinished_week():
    weekly, daily = breakout_panels()
    weekly, daily = cut(daily, date(2024, 7, 18))  # Thu: week 15 not finished
    return weekly, daily, None


def _unknown_resistance():
    weekly, daily = breakout_panels()
    source = FakeWeekSource(weekly.tickers, snap=lambda t, on: (NAN, 105.0, 80.0, 10))
    return weekly, daily, source


@pytest.mark.parametrize(
    "case",
    [_incomplete_week, _unfinished_week, _unknown_resistance],
    ids=["incomplete week", "unfinished current week", "unknown resistance"],
)
def test_week_that_cannot_confirm_never_sets_daily_confirmed(case):
    weekly, daily, source = case()
    _, out = run(weekly, daily, source)
    assert not out.confirmation.confirmed.any()
    assert not out.daily_confirmed.any()
    assert out.daily_confirmed.shape == (2, len(daily.dates))


def test_unfinished_week_has_no_weekly_column():
    _, daily = breakout_panels()
    weekly, short = cut(daily, date(2024, 7, 18))
    _, out = run(weekly, short)
    # Weeks 0..14 only; week 15 (Mon 07-15 .. Thu 07-18 present) has no column.
    assert len(weekly.week_end) == 15
    assert out.weekly_resistance.shape == out.weekly_atr.shape == (2, 15)


# --- errors and edges -----------------------------------------------------------


def test_boundaries_from_other_panel_raise():
    weekly, daily = breakout_panels()
    boundaries, _ = run(weekly, daily)
    other_weekly, other_daily = panels({"AAA": flat_closes()})
    with pytest.raises(ValueError, match="tickers"):
        breakout_confirmation_from_panel(other_weekly, other_daily, boundaries)


def test_raw_panel_raises():
    weekly, daily = breakout_panels()
    boundaries, _ = run(weekly, daily)
    raw = dataclasses.replace(daily, mode=AdjustmentMode.RAW)
    with pytest.raises(ValueError, match="split_adjusted"):
        breakout_confirmation_from_panel(weekly, raw, boundaries)


def test_zero_weeks_gives_empty_weekly_arrays_and_no_flag():
    days = DAYS[:3]  # Mon..Wed 04-01..03: no completed week
    daily = make_daily({"AAA": flat_closes()}, days=days)
    weekly = resample_weekly(daily, CAL, days[-1])
    _, out = run(weekly, daily)
    assert out.weekly_resistance.shape == (1, 0)
    assert out.daily_confirmed.tolist() == [[False, False, False]]
