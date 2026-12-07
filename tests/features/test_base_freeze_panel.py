"""Tests for the wrapper that carries weekly snapshots to daily sessions (#166).

Synthetic data (synthetic=True): every price below is hand-made, not from any
provider. Daily panels use real NYSE sessions; weekly panels are always built
from them with ``resample_weekly`` (completed weeks only).

Two set-ups:

* Carry-forward tests (March / April 2024) use a hand-built snapshot source.
  Week ends: Fri 03-08 (w0), Fri 03-15 (w1), Fri 03-22 (w2), Thu 03-28 (w3,
  Good Friday 03-29 is a holiday), Fri 04-05 (w4); 04-08..04-10 is the
  unfinished week. ``stepped`` snapshots differ per week: for week ``w``
  AAA has resistance 100+w, highest high 110+w, lowest low 90+w, duration
  10+w; BBB has 200+w, 210+w, 190+w, 20+w.
* No-look-ahead tests (2023) run the real ``ScoredSnapshotSource`` with one
  window length (7 weeks) so the chosen window is known by hand; see
  ``SCORED_VALUES`` below.
"""

import dataclasses
from datetime import date

import numpy as np
import pandas as pd
import pytest

from screener.calendars import NyseCalendar
from screener.data.classification import COLUMNS as CLASS_COLUMNS
from screener.data.classification import ClassificationLookup
from screener.data.gics_etf_mapping import COLUMNS as MAP_COLUMNS
from screener.data.gics_etf_mapping import EtfLookup
from screener.data.panel_loader import VALID, Panel
from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode
from screener.features.base_freeze import freeze_base_boundaries
from screener.features.base_freeze_panel import (
    ScoredSnapshotSource,
    WeeklySnapshot,
    frozen_boundaries_from_panel,
    live_boundaries_from_panel,
)
from screener.features.base_windows import UNAVAILABLE
from screener.features.benchmark_resolver import BenchmarkResolver
from screener.features.score_panel import score_candidates_from_panel

SYNTHETIC = True
CAL = NyseCalendar()
NAN = np.nan
STAMP = pd.Timestamp("2026-01-01", tz="UTC")


# --- builders -----------------------------------------------------------------


def make_daily(days, closes, *, high_pad=0.0, snap="synthetic"):
    """closes[ticker] = list of daily closes or a constant; o = c, h/l = c +- pad."""
    tickers = tuple(closes)
    c = np.array(
        [
            np.broadcast_to(np.asarray(closes[t], dtype=float), len(days))
            for t in tickers
        ]
    ).reshape(len(tickers), len(days))
    return Panel(
        tickers=tickers,
        dates=tuple(days),
        open=c.copy(),
        high=c + high_pad,
        low=c - high_pad,
        close=c.copy(),
        volume=np.full(c.shape, 1000.0),
        quality=np.full(c.shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash=snap,
    )


def snapshot(res, hh, ll, dur):
    return WeeklySnapshot(
        resistance=np.asarray(res, dtype=float),
        highest_high=np.asarray(hh, dtype=float),
        lowest_low=np.asarray(ll, dtype=float),
        duration_weeks=np.asarray(dur, dtype=np.int64),
    )


class FakeSource:
    """``WeeklySnapshotSource`` over ``{decision_date: WeeklySnapshot}``; counts calls."""

    def __init__(self, snapshots):
        self.snapshots = snapshots
        self.calls = []

    def snapshot(self, decision_date):
        self.calls.append(decision_date)
        return self.snapshots[decision_date]


def stepped(weekly, overrides=None):
    """Week w: AAA (100+w, 110+w, 90+w, 10+w), BBB (200+w, 210+w, 190+w, 20+w)."""
    overrides = overrides or {}
    snaps = {}
    for w, end in enumerate(weekly.week_end):
        snaps[end] = overrides.get(
            w,
            snapshot(
                [100 + w, 200 + w], [110 + w, 210 + w], [90 + w, 190 + w],
                [10 + w, 20 + w],
            ),
        )  # fmt: skip
    return FakeSource(snaps)


DAYS_2024 = CAL.sessions(date(2024, 3, 4), date(2024, 4, 10))
WEEK_ENDS_2024 = (
    date(2024, 3, 8),
    date(2024, 3, 15),
    date(2024, 3, 22),
    date(2024, 3, 28),
    date(2024, 4, 5),
)


def panels_2024(closes=None):
    closes = closes or {"AAA": 50.0, "BBB": 50.0}
    daily = make_daily(DAYS_2024, closes)
    return resample_weekly(daily, CAL, DAYS_2024[-1]), daily


def col(day):
    return DAYS_2024.index(day)


def span(first, last):
    return slice(col(first), col(last) + 1)


# --- carry-forward --------------------------------------------------------------


def test_resampled_week_ends_are_the_hand_listed_dates():
    weekly, _ = panels_2024()
    assert weekly.week_end == WEEK_ENDS_2024


def test_carry_days_of_next_week_carry_previous_week_monday_after_carries_new():
    weekly, daily = panels_2024()
    live = live_boundaries_from_panel(weekly, daily, stepped(weekly))
    # Week w = w1 (ends Fri 03-15). Mon 03-18 .. Fri 03-22 (week w+1 = w2) all
    # carry w1: AAA 101 / 111 / 91 / 11, BBB 201. Mon 03-25 carries w2.
    days = span(date(2024, 3, 18), date(2024, 3, 22))
    assert live.snapshot_week_idx[days].tolist() == [1] * 5
    assert live.resistance[0, days].tolist() == [101.0] * 5
    assert live.highest_high[0, days].tolist() == [111.0] * 5
    assert live.lowest_low[0, days].tolist() == [91.0] * 5
    assert live.duration_weeks[0, days].tolist() == [11] * 5
    assert live.resistance[1, days].tolist() == [201.0] * 5
    monday = col(date(2024, 3, 25))
    assert live.snapshot_week_idx[monday] == 2
    assert live.resistance[:, monday].tolist() == [102.0, 202.0]


def test_carry_last_session_of_week_keeps_old_level_new_level_next_session():
    weekly, daily = panels_2024()
    live = live_boundaries_from_panel(weekly, daily, stepped(weekly))
    # Fri 03-22 = week_end[2]: w2 raises AAA resistance 101 -> 102, but the
    # day itself still carries w1 (101). Mon 03-25 is the first day with 102.
    friday, monday = col(date(2024, 3, 22)), col(date(2024, 3, 25))
    assert live.snapshot_week_idx[friday] == 1
    assert live.resistance[0, friday] == 101.0
    assert live.resistance[0, monday] == 102.0


def test_carry_holiday_short_week_next_monday_carries_that_week():
    weekly, daily = panels_2024()
    live = live_boundaries_from_panel(weekly, daily, stepped(weekly))
    # Good Friday 2024-03-29 is not a session: w3 ends Thu 03-28. Thu 03-28
    # carries w2 (102); Mon 04-01 carries w3 (103, duration 13).
    assert not CAL.is_session(date(2024, 3, 29))
    thursday, monday = col(date(2024, 3, 28)), col(date(2024, 4, 1))
    assert live.snapshot_week_idx[[thursday, monday]].tolist() == [2, 3]
    assert live.resistance[0, [thursday, monday]].tolist() == [102.0, 103.0]
    assert live.duration_weeks[0, monday] == 13


def test_carry_days_on_or_before_first_week_end_are_unavailable():
    weekly, daily = panels_2024()
    live = live_boundaries_from_panel(weekly, daily, stepped(weekly))
    # Mon 03-04 .. Fri 03-08 (= week_end[0]): no completed week before them.
    days = span(date(2024, 3, 4), date(2024, 3, 8))
    assert live.snapshot_week_idx[days].tolist() == [UNAVAILABLE] * 5
    assert (live.duration_weeks[:, days] == UNAVAILABLE).all()
    for arr in (live.resistance, live.highest_high, live.lowest_low):
        assert np.isnan(arr[:, days]).all()
    # The first day after it (Mon 03-11) carries w0.
    assert live.resistance[0, col(date(2024, 3, 11))] == 100.0


def test_carry_zero_weekly_weeks_every_day_unavailable_and_no_call():
    # Mon..Wed 2024-03-04..06 with as_of Wed: the week is not finished, so
    # the weekly panel has zero weeks.
    days = CAL.sessions(date(2024, 3, 4), date(2024, 3, 6))
    daily = make_daily(days, {"AAA": 50.0})
    weekly = resample_weekly(daily, CAL, days[-1])
    source = FakeSource({})
    out = frozen_boundaries_from_panel(weekly, daily, source)
    assert weekly.weeks == ()
    assert out.live.snapshot_week_idx.tolist() == [UNAVAILABLE] * 3
    assert out.live.duration_weeks.tolist() == [[UNAVAILABLE] * 3]
    assert np.isnan(out.live.resistance).all()
    assert np.isnan(out.live.highest_high).all()
    assert np.isnan(out.live.lowest_low).all()
    assert out.frozen.freeze_day_idx.tolist() == [UNAVAILABLE]
    assert source.calls == []


def test_carry_unfinished_current_week_carries_last_completed_week():
    weekly, daily = panels_2024()
    live = live_boundaries_from_panel(weekly, daily, stepped(weekly))
    # Mon 04-08 .. Wed 04-10: last week_end is Fri 04-05 (w4) -> AAA 104.
    days = span(date(2024, 4, 8), date(2024, 4, 10))
    assert live.snapshot_week_idx[days].tolist() == [4] * 3
    assert live.resistance[0, days].tolist() == [104.0] * 3
    assert live.duration_weeks[1, days].tolist() == [24] * 3


def test_carry_unavailable_snapshot_for_one_ticker_not_filled_from_earlier():
    weekly, daily = panels_2024()
    # w2: AAA normal (102 ...), BBB unavailable. BBB's w1 values (201) must
    # not leak into Mon 03-25 .. Thu 03-28.
    w2 = snapshot([102, NAN], [112, NAN], [92, NAN], [12, UNAVAILABLE])
    live = live_boundaries_from_panel(weekly, daily, stepped(weekly, {2: w2}))
    days = span(date(2024, 3, 25), date(2024, 3, 28))
    assert live.duration_weeks[1, days].tolist() == [UNAVAILABLE] * 4
    assert np.isnan(live.resistance[1, days]).all()
    assert np.isnan(live.highest_high[1, days]).all()
    assert np.isnan(live.lowest_low[1, days]).all()
    assert live.resistance[0, days].tolist() == [102.0] * 4
    # Before and after: BBB carries w1 (201) on Fri 03-22 and w3 (203) on 04-01.
    assert live.resistance[1, col(date(2024, 3, 22))] == 201.0
    assert live.resistance[1, col(date(2024, 4, 1))] == 203.0


def test_carry_window_without_resistance_nan_level_and_never_freezes():
    weekly, daily = panels_2024({"AAA": 500.0, "BBB": 50.0})
    # Every AAA snapshot has a window (duration 10+w) but no resistance. The
    # close 500 is above every highest high, yet nothing can freeze.
    overrides = {
        w: snapshot([NAN, 200 + w], [110 + w, 210 + w], [90 + w, 190 + w],
                    [10 + w, 20 + w])
        for w in range(len(WEEK_ENDS_2024))
    }  # fmt: skip
    out = frozen_boundaries_from_panel(weekly, daily, stepped(weekly, overrides))
    monday = col(date(2024, 3, 25))  # carries w2
    assert np.isnan(out.live.resistance[0]).all()
    assert out.live.duration_weeks[0, monday] == 12
    assert out.live.highest_high[0, monday] == 112.0
    assert out.live.lowest_low[0, monday] == 92.0
    assert not out.frozen.frozen[0].any()
    assert out.frozen.freeze_day_idx[0] == UNAVAILABLE


# --- snapshot source calls and shape ------------------------------------------


def test_source_called_once_per_week_with_week_end_dates_only():
    weekly, daily = panels_2024()
    source = stepped(weekly)
    frozen_boundaries_from_panel(weekly, daily, source)
    # 26 days but only 5 completed weeks are carried: one call each, in order.
    assert source.calls == list(WEEK_ENDS_2024)


def test_source_not_called_for_weeks_no_day_carries():
    # Daily panel ends Fri 03-22 = last week_end: w2 is carried by no day.
    days = CAL.sessions(date(2024, 3, 4), date(2024, 3, 22))
    daily = make_daily(days, {"AAA": 50.0, "BBB": 50.0})
    weekly = resample_weekly(daily, CAL, days[-1])
    source = stepped(weekly)
    live_boundaries_from_panel(weekly, daily, source)
    assert source.calls == [date(2024, 3, 8), date(2024, 3, 15)]


@pytest.mark.parametrize(
    "field", ["resistance", "highest_high", "lowest_low", "duration_weeks"]
)
@pytest.mark.parametrize("bad", [[1.0], [1.0, 2.0, 3.0], [[1.0, 2.0]]])
def test_source_snapshot_wrong_shape_raises(field, bad):
    weekly, daily = panels_2024()
    good = snapshot([100, 200], [110, 210], [90, 190], [10, 20])
    broken = dataclasses.replace(good, **{field: np.asarray(bad)})
    source = stepped(weekly, {0: broken})
    with pytest.raises(ValueError, match=field):
        live_boundaries_from_panel(weekly, daily, source)


# --- freeze ---------------------------------------------------------------------


def breakout_closes():
    """AAA closes 50 except 101.5 on Fri 03-22; BBB flat 50."""
    aaa = np.full(len(DAYS_2024), 50.0)
    aaa[col(date(2024, 3, 22))] = 101.5
    return {"AAA": aaa, "BBB": 50.0}


def test_freeze_equals_direct_call_and_uses_values_carried_into_breakout_day():
    weekly, daily = panels_2024(breakout_closes())
    out = frozen_boundaries_from_panel(weekly, daily, stepped(weekly))
    live = out.live
    direct = freeze_base_boundaries(
        daily.close, live.resistance, live.highest_high, live.lowest_low,
        live.duration_weeks,
    )  # fmt: skip
    for field in dataclasses.fields(direct):
        np.testing.assert_array_equal(
            getattr(out.frozen, field.name), getattr(direct, field.name)
        )
    # Fri 03-22 carries w1 (101): 101.5 > 101 freezes there with w1 values.
    # Its own week w2 (resistance 102) would not have triggered.
    friday = col(date(2024, 3, 22))
    assert out.frozen.freeze_day_idx.tolist() == [friday, UNAVAILABLE]
    after = slice(friday, None)
    assert (out.frozen.resistance[0, after] == 101.0).all()
    assert (out.frozen.highest_high[0, after] == 111.0).all()
    assert (out.frozen.lowest_low[0, after] == 91.0).all()
    assert (out.frozen.duration_weeks[0, after] == 11).all()
    assert out.live.resistance[0, -1] == 104.0  # live keeps moving


def test_freeze_nan_close_on_would_be_breakout_day_does_not_freeze():
    closes = breakout_closes()
    closes["AAA"][col(date(2024, 3, 22))] = NAN
    weekly, daily = panels_2024(closes)
    out = frozen_boundaries_from_panel(weekly, daily, stepped(weekly))
    assert out.frozen.freeze_day_idx.tolist() == [UNAVAILABLE, UNAVAILABLE]
    assert not out.frozen.frozen.any()


# --- ScoredSnapshotSource and no look-ahead ----------------------------------------
#
# Daily bars 2023-01-03 .. 2023-08-16; every session of weekly index w closes
# at V[w], with high = close + 1 and low = close - 1, so the weekly bar is
# (V[w] + 1, V[w] - 1). Week 0 = ISO week 2023-01.
#
#   weeks 0..19: 40, 40.5, ..., 49.5 (rising 0.5, no swing high)
#   week  20 21 22 23 24 25 26   27   28   29 30 31 32
#   V     50 49 48 49 50 49 47.5 48.5 49.5 50 49 48 49
#
# Swing highs (high > two weeks each side): week 20 (51, confirmed at 22) and
# week 24 (51, confirmed at 26). Every true range is 2, except week 26 (2.5),
# so the weekly ATR is about 2 and the two 51s form one cluster: resistance
# median(51, 51) = 51 once both are confirmed and inside the window.
#
# One window length (7 weeks), max depth 0.25:
#   t = 25 (Fri 06-30): window 19..25, HH 51, LL 47 (week 22), only one
#                       confirmed swing high -> no resistance
#   t = 26 (Fri 07-07): window 20..26, HH 51, LL 46.5 (week 26), resistance 51
#   t = 27 (Fri 07-14): window 21..27, week 20 left the window -> no resistance

V = [40 + 0.5 * i for i in range(20)] + [
    50, 49, 48, 49, 50, 49, 47.5, 48.5, 49.5, 50, 49, 48, 49,
]  # fmt: skip
DAYS_2023 = CAL.sessions(date(2023, 1, 3), date(2023, 8, 16))
WEEK0_MONDAY = date(2023, 1, 2)
SCORED_WINDOW = {"min_weeks": 7, "max_weeks": 7, "max_depth": 0.25}
SCORED_VALUES = {  # week index: (resistance, HH, LL, duration)
    25: (NAN, 51.0, 47.0, 7),
    26: (51.0, 51.0, 46.5, 7),
    27: (NAN, 51.0, 46.5, 7),
}


def resolver():
    classes = pd.DataFrame(
        [("AAA", "Information Technology", "Software", date(2000, 1, 1), None,
          False, "test", "v1", STAMP)],
        columns=CLASS_COLUMNS,
    )  # fmt: skip
    rows = [("sector", "Information Technology", "XLK", date(1998, 12, 22), None)]
    table = pd.DataFrame([(*r, "test", "v1", STAMP) for r in rows], columns=MAP_COLUMNS)
    return BenchmarkResolver(
        ClassificationLookup(classes),
        EtfLookup(table, known_industries={"Software"}),
    )


def daily_2023(breakout=None):
    """AAA follows V; SPY 400 and XLK 150 are flat. ``breakout``: (day, close)."""
    aaa = np.array([V[(d - WEEK0_MONDAY).days // 7] for d in DAYS_2023])
    if breakout is not None:
        aaa[DAYS_2023.index(breakout[0])] = breakout[1]
    closes = {"AAA": aaa, "SPY": 400.0, "XLK": 150.0}
    return make_daily(DAYS_2023, closes, high_pad=1.0)


def cut(daily, t):
    """Daily panel with dates ``<= t`` and the weekly panel resampled at ``t``."""
    n = sum(1 for d in daily.dates if d <= t)
    short = dataclasses.replace(
        daily,
        dates=daily.dates[:n],
        **{
            f: getattr(daily, f)[:, :n]
            for f in ("open", "high", "low", "close", "volume")
        },
    )
    return resample_weekly(short, CAL, t), short


def scored(weekly, daily):
    source = ScoredSnapshotSource(weekly, daily, resolver(), **SCORED_WINDOW)
    return frozen_boundaries_from_panel(weekly, daily, source)


def as_tuple(snap, row=0):
    return (
        float(snap.resistance[row]),
        float(snap.highest_high[row]),
        float(snap.lowest_low[row]),
        int(snap.duration_weeks[row]),
    )


def test_scored_source_matches_score_candidates_from_panel():
    weekly, daily = cut(daily_2023(), DAYS_2023[-1])
    source = ScoredSnapshotSource(weekly, daily, resolver(), **SCORED_WINDOW)
    for w in (5, 25, 26, 27):
        on = weekly.week_end[w]
        snap = source.snapshot(on)
        scores = score_candidates_from_panel(
            weekly, daily, on, resolver(), **SCORED_WINDOW
        )
        for row, ts in enumerate(scores.tickers):
            if ts.window is None:
                expected = (NAN, NAN, NAN, UNAVAILABLE)
            else:
                level = ts.inputs.resistance.level
                expected = (
                    NAN if level is None else level,
                    ts.window.highest_high,
                    ts.window.lowest_low,
                    ts.window.duration_weeks,
                )
            np.testing.assert_equal(as_tuple(snap, row), expected)


@pytest.mark.parametrize("w", sorted(SCORED_VALUES))
def test_scored_source_hand_computed_window_and_resistance(w):
    weekly, daily = cut(daily_2023(), DAYS_2023[-1])
    source = ScoredSnapshotSource(weekly, daily, resolver(), **SCORED_WINDOW)
    np.testing.assert_equal(
        as_tuple(source.snapshot(weekly.week_end[w])), SCORED_VALUES[w]
    )


def test_scored_source_too_few_weeks_gives_unavailable():
    # t = 5: only 6 weeks of history, the 7-week window does not fit.
    weekly, daily = cut(daily_2023(), DAYS_2023[-1])
    source = ScoredSnapshotSource(weekly, daily, resolver(), **SCORED_WINDOW)
    snap = source.snapshot(weekly.week_end[5])
    assert snap.duration_weeks.tolist() == [UNAVAILABLE] * 3
    assert np.isnan(snap.resistance).all()


def assert_same_until(full, short, k):
    """Live and frozen arrays agree on the first ``k`` days."""
    assert full.tickers == short.tickers
    assert full.dates[:k] == short.dates
    np.testing.assert_array_equal(
        full.live.snapshot_week_idx[:k], short.live.snapshot_week_idx
    )
    for name in ("resistance", "highest_high", "lowest_low", "duration_weeks"):
        np.testing.assert_array_equal(
            getattr(full.live, name)[:, :k], getattr(short.live, name)
        )
    for name in ("frozen", "resistance", "highest_high", "lowest_low",
                 "duration_weeks"):  # fmt: skip
        np.testing.assert_array_equal(
            getattr(full.frozen, name)[:, :k], getattr(short.frozen, name)
        )


@pytest.fixture(scope="module")
def full_2023():
    return scored(*cut(daily_2023(), DAYS_2023[-1]))


@pytest.mark.parametrize(
    "t",
    [
        date(2023, 3, 15),  # Wednesday, inside week 10
        date(2023, 7, 6),  # Thursday, inside week 26 (week not complete yet)
        date(2023, 7, 7),  # Friday = last session of week 26
        date(2023, 7, 10),  # Monday after: week 26 now carried
        date(2023, 7, 19),  # Wednesday inside week 28
    ],
)
def test_no_look_ahead_cut_panel_equals_full_panel_up_to_t(full_2023, t):
    weekly, daily = cut(daily_2023(), t)
    short = scored(weekly, daily)
    assert_same_until(full_2023, short, len(daily.dates))


def test_no_look_ahead_week_completion_changes_window_and_resistance(full_2023):
    # Cut at Thu 07-06: week 26 is unfinished, the day carries week 25.
    weekly, daily = cut(daily_2023(), date(2023, 7, 6))
    short = scored(weekly, daily)
    assert len(weekly.weeks) == 26
    thursday = DAYS_2023.index(date(2023, 7, 6))
    monday = DAYS_2023.index(date(2023, 7, 10))
    live = full_2023.live
    np.testing.assert_equal(
        (live.resistance[0, thursday], live.lowest_low[0, thursday]), (NAN, 47.0)
    )
    np.testing.assert_equal(
        (short.live.resistance[0, -1], short.live.lowest_low[0, -1]), (NAN, 47.0)
    )
    # Completing week 26 confirms the second swing high and lowers the LL:
    # from Mon 07-10 on the full panel carries resistance 51 and LL 46.5.
    assert (live.resistance[0, monday], live.lowest_low[0, monday]) == (51.0, 46.5)


def test_no_look_ahead_breakout_after_t_does_not_change_days_up_to_t():
    # Tue 07-11 carries week 26 (resistance 51); a close of 60 breaks out.
    breakout_day = date(2023, 7, 11)
    full = scored(*cut(daily_2023((breakout_day, 60.0)), DAYS_2023[-1]))
    weekly, daily = cut(daily_2023((breakout_day, 60.0)), date(2023, 7, 10))
    short = scored(weekly, daily)
    assert_same_until(full, short, len(daily.dates))
    idx = DAYS_2023.index(breakout_day)
    assert full.frozen.freeze_day_idx[0] == idx
    assert full.frozen.resistance[0, idx] == 51.0
    assert short.frozen.freeze_day_idx[0] == UNAVAILABLE


# --- errors ---------------------------------------------------------------------


def _raw(panel):
    return dataclasses.replace(panel, mode=AdjustmentMode.RAW)


def _error_cases():
    weekly, daily = panels_2024()
    no_mid_friday = make_daily(
        [d for d in DAYS_2024 if d != date(2024, 3, 15)], {"AAA": 50.0, "BBB": 50.0}
    )
    early_weekly = resample_weekly(daily, CAL, date(2024, 3, 22))
    return {
        "weekly mode": (_raw(weekly), daily, "split_adjusted"),
        "daily mode": (weekly, _raw(daily), "split_adjusted"),
        "snapshot hash": (
            weekly, make_daily(DAYS_2024, {"AAA": 50.0, "BBB": 50.0}, snap="other"),
            "different snapshots",
        ),
        "missing ticker": (weekly, make_daily(DAYS_2024, {"AAA": 50.0}), "BBB"),
        "week_end not a daily date": (weekly, no_mid_friday, "2024, 3, 15"),
        # Daily goes to 04-10, weekly stops at 03-22: 03-25..04-10 spans ISO
        # weeks 13, 14 and 15, so completed weeks are missing.
        "missing completed week": (early_weekly, daily, "more than one ISO week"),
    }  # fmt: skip


@pytest.mark.parametrize("case", list(_error_cases()))
def test_errors_invalid_panels_raise_value_error(case):
    weekly, daily, match = _error_cases()[case]
    source = stepped(weekly)
    with pytest.raises(ValueError, match=match):
        frozen_boundaries_from_panel(weekly, daily, source)


# --- rows, columns, empty and mutation --------------------------------------------


def test_rows_follow_weekly_tickers_and_extra_daily_tickers_ignored():
    weekly, _ = panels_2024()
    # Daily order differs and has an extra ticker. AAA closes 150 (above its
    # resistance 100+w -> freezes on the first carried day Mon 03-11),
    # BBB 50 (below 200+w, no freeze), ZZZ would freeze but is not a row.
    daily = make_daily(DAYS_2024, {"ZZZ": 999.0, "BBB": 50.0, "AAA": 150.0})
    out = frozen_boundaries_from_panel(weekly, daily, stepped(weekly))
    assert out.tickers == out.live.tickers == ("AAA", "BBB")
    assert out.dates == DAYS_2024
    assert out.live.resistance.shape == (2, len(DAYS_2024))
    assert out.frozen.freeze_day_idx.tolist() == [col(date(2024, 3, 11)), -1]


def test_zero_tickers_give_empty_arrays():
    daily = make_daily(DAYS_2024, {})
    weekly = resample_weekly(daily, CAL, DAYS_2024[-1])
    out = frozen_boundaries_from_panel(weekly, daily, FakeSource({}))
    assert out.tickers == ()
    assert out.live.resistance.shape == (0, len(DAYS_2024))
    assert out.frozen.frozen.shape == (0, len(DAYS_2024))
    assert out.frozen.freeze_day_idx.shape == (0,)


def test_zero_days_give_empty_arrays():
    daily = make_daily((), {"AAA": 50.0, "BBB": 50.0})
    weekly = resample_weekly(daily, CAL, DAYS_2024[-1])
    out = frozen_boundaries_from_panel(weekly, daily, FakeSource({}))
    assert out.dates == ()
    assert out.live.snapshot_week_idx.shape == (0,)
    assert out.live.duration_weeks.shape == (2, 0)
    assert out.frozen.freeze_day_idx.tolist() == [UNAVAILABLE, UNAVAILABLE]


def test_inputs_not_mutated():
    weekly, daily = panels_2024(breakout_closes())
    source = stepped(weekly)
    before_daily = {f: getattr(daily, f).copy() for f in ("close", "high", "low")}
    before_weekly = weekly.close.copy()
    before_snap = source.snapshots[WEEK_ENDS_2024[1]].resistance.copy()
    frozen_boundaries_from_panel(weekly, daily, source)
    for name, arr in before_daily.items():
        np.testing.assert_array_equal(getattr(daily, name), arr)
    np.testing.assert_array_equal(weekly.close, before_weekly)
    np.testing.assert_array_equal(
        source.snapshots[WEEK_ENDS_2024[1]].resistance, before_snap
    )
