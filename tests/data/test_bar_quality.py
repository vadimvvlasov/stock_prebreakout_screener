"""Tests for bar-level quality checks.

All series are synthetic (synthetic=True): tiny hand-made bars, not provider data.
The calendar is a fake in-test Mon-Fri calendar, never NyseCalendar.
"""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from screener.calendars.protocol import (
    CalendarRangeError,
    CalendarSource,
    IsoWeek,
    TradingCalendar,
)
from screener.data.bar_quality import (
    BarQualityChecker,
    BarQualityConfig,
    BarReason,
    InvalidBarIndexError,
    MissingBarColumnsError,
    MissingSession,
)
from screener.domain.enums import BarQuality

SYNTHETIC = True
V, I, S, M = BarQuality.VALID, BarQuality.INVALID, BarQuality.STALE, BarQuality.MISSING
R = BarReason

# Mon 2024-01-01 is a holiday in this fake calendar; sessions start Tue 2024-01-02.
HOLIDAY = dt.date(2024, 1, 1)
LAST_SUPPORTED = dt.date(2024, 3, 29)


class FakeCalendar:
    """Mon-Fri sessions except HOLIDAY; supported up to LAST_SUPPORTED."""

    source = CalendarSource("fake", "0", "FAKE")

    def _check(self, day: dt.date) -> None:
        if day > LAST_SUPPORTED:
            raise CalendarRangeError(f"{day} outside range")

    def is_session(self, day: dt.date) -> bool:
        self._check(day)
        return day.weekday() < 5 and day != HOLIDAY

    def sessions(self, start: dt.date, end: dt.date) -> tuple[dt.date, ...]:
        days = (start + dt.timedelta(n) for n in range((end - start).days + 1))
        return tuple(d for d in days if self.is_session(d))

    def next_session(self, day: dt.date) -> dt.date:
        day += dt.timedelta(1)
        while not self.is_session(day):
            day += dt.timedelta(1)
        return day

    def week_sessions(self, week: IsoWeek) -> tuple[dt.date, ...]:
        return self.sessions(week.monday, week.sunday)

    def is_early_close(self, day: dt.date) -> bool:
        return False


def d(day: int) -> dt.date:
    """January 2024 day number: d(2)=Tue, d(3)=Wed, d(5)=Fri, d(8)=Mon."""
    return dt.date(2024, 1, day)


def bar(o=10.0, h=11.0, lo=9.0, c=10.5, v=100.0):
    return {"Open": o, "High": h, "Low": lo, "Close": c, "Volume": v}


def frame(days, rows=None):
    rows = rows if rows is not None else [bar() for _ in days]
    return pd.DataFrame(rows, index=pd.DatetimeIndex([pd.Timestamp(x) for x in days]))


def run(df, stale=3):
    return BarQualityChecker(FakeCalendar(), BarQualityConfig(stale)).check(df)


def statuses(df, stale=3):
    return list(run(df, stale).statuses)


def reasons(df, stale=3):
    return list(run(df, stale).reasons)


def stale_bars(days):
    """First bar has volume, later bars repeat its OHLC with zero volume."""
    rows = [bar(v=50.0)] + [bar(v=0.0) for _ in days[1:]]
    return frame(days, rows)


def test_fake_calendar_satisfies_protocol():
    assert isinstance(FakeCalendar(), TradingCalendar)


# --- clean / shape -------------------------------------------------------


def test_clean_series_is_all_valid_with_no_missing():
    result = run(frame([d(2), d(3), d(4), d(5)]))
    assert list(result.statuses) == [V] * 4
    assert list(result.reasons) == [()] * 4
    assert result.missing_sessions == ()


def test_result_keeps_input_index_order_and_leaves_input_untouched():
    df = frame([d(5), d(3), d(3)], [bar(), bar(h=np.nan), bar()])
    before = df.copy(deep=True)
    result = run(df)
    assert result.statuses.index.equals(df.index)
    assert result.reasons.index.equals(df.index)
    pd.testing.assert_frame_equal(df, before)  # NaN stays NaN, nothing reordered


def test_config_default_stale_run_length_is_three():
    assert BarQualityConfig().stale_run_length == 3


@pytest.mark.parametrize("bad", [1, 0, -1, 2.5, True, None])
def test_config_stale_run_length_below_two_raises(bad):
    with pytest.raises(ValueError, match="stale_run_length"):
        BarQualityConfig(bad)


def test_empty_frame_returns_empty_result():
    result = run(pd.DataFrame())
    assert len(result.statuses) == 0
    assert result.missing_sessions == ()


def test_missing_column_raises():
    df = frame([d(2)]).drop(columns=["Volume"])
    with pytest.raises(MissingBarColumnsError, match="Volume"):
        run(df)


def test_non_datetime_index_raises():
    df = pd.DataFrame([bar()], index=[0])
    with pytest.raises(InvalidBarIndexError):
        run(df)


def test_calendar_range_error_propagates():
    with pytest.raises(CalendarRangeError):
        run(frame([d(2), dt.date(2025, 1, 2)]))


# --- duplicate / order / calendar ---------------------------------------


def test_duplicate_timestamp_marks_every_row_with_that_date():
    df = frame([d(2), d(3), d(3), d(4)])
    assert statuses(df) == [V, I, I, V]
    assert reasons(df)[1] == (R.DUPLICATE_TIMESTAMP,)


def test_out_of_order_row_is_invalid_and_not_sorted():
    df = frame([d(2), d(4), d(3), d(5)])
    assert statuses(df) == [V, V, I, V]
    assert reasons(df)[2] == (R.OUT_OF_ORDER,)
    assert list(run(df).statuses.index) == list(df.index)


def test_equal_to_previous_date_is_duplicate_not_out_of_order():
    assert reasons(frame([d(2), d(2)])) == [(R.DUPLICATE_TIMESTAMP,)] * 2


def test_weekend_bar_is_off_calendar():
    df = frame([d(5), d(6), d(8)])  # d(6) is Saturday
    assert statuses(df) == [V, I, V]
    assert reasons(df)[1] == (R.OFF_CALENDAR,)


def test_holiday_bar_is_off_calendar():
    df = frame([HOLIDAY, d(2)])
    assert statuses(df) == [I, V]


def test_off_calendar_bar_does_not_cover_a_session():
    # Sat bar between Fri and Tue: Mon d(8) is a session with no bar.
    result = run(frame([d(5), d(6), d(9)]))
    assert result.missing_sessions == (MissingSession(d(8)),)


# --- missing sessions ---------------------------------------------------


def test_missing_session_between_bars_is_reported_not_filled():
    result = run(frame([d(2), d(4)]))
    assert result.missing_sessions == (MissingSession(d(3), M, R.MISSING_SESSION),)
    assert len(result.statuses) == 2


def test_holiday_and_weekend_gaps_are_not_missing():
    # Fri d(5) -> Mon d(8): weekend is not missing.
    assert run(frame([d(5), d(8)])).missing_sessions == ()


def test_sessions_before_first_and_after_last_bar_not_reported():
    result = run(frame([d(4), d(5)]))
    assert result.missing_sessions == ()


def test_missing_sessions_ignore_off_calendar_edges():
    # Weekend bar after the last real bar does not extend the range.
    assert run(frame([d(4), d(5), d(6)])).missing_sessions == ()


# --- OHLC geometry ------------------------------------------------------


@pytest.mark.parametrize(
    "row",
    [
        bar(h=10.0, o=10.0, c=10.5, lo=9.0),  # High < Close
        bar(h=9.5, o=10.0, c=9.0, lo=9.0),  # High < Open
        bar(h=11.0, lo=10.8, o=10.0, c=10.9),  # Low > Open
        bar(h=11.0, lo=10.8, o=11.0, c=10.9, v=1.0) | {"Low": 11.5},  # Low > High
        bar(o=0.0, lo=0.0),
        bar(c=-1.0, lo=-1.0),
        bar(c=np.nan),
        bar(o="abc"),
    ],
)
def test_invalid_ohlc_geometry_is_invalid(row):
    df = frame([d(2)], [row])
    assert statuses(df) == [I]
    assert R.INVALID_OHLC in reasons(df)[0]


def test_flat_ohlc_with_volume_is_valid():
    df = frame([d(2)], [bar(10.0, 10.0, 10.0, 10.0)])
    assert statuses(df) == [V]


# --- volume --------------------------------------------------------------


def test_negative_volume_is_invalid():
    df = frame([d(2)], [bar(v=-1.0)])
    assert statuses(df) == [I]
    assert reasons(df)[0] == (R.NEGATIVE_VOLUME,)


def test_zero_volume_outside_stale_run_is_invalid():
    df = frame([d(2), d(3)], [bar(v=0.0), bar()])
    assert statuses(df) == [I, V]
    assert reasons(df)[0] == (R.ZERO_VOLUME,)


def test_nan_volume_is_invalid():
    df = frame([d(2)], [bar(v=np.nan)])
    assert statuses(df) == [I]
    assert reasons(df)[0] == (R.INVALID_VOLUME,)


def test_positive_volume_is_valid():
    assert statuses(frame([d(2)], [bar(v=1.0)])) == [V]


# --- stale runs ----------------------------------------------------------


def test_stale_run_at_threshold_marks_all_bars_including_first():
    # first bar + 3 repeats (zero volume) = run of 3 repeats
    df = stale_bars([d(2), d(3), d(4), d(5)])
    assert statuses(df) == [S, S, S, S]
    assert reasons(df)[1] == (R.STALE,)  # zero_volume explained by stale


def test_stale_run_one_below_threshold_is_not_stale():
    df = stale_bars([d(2), d(3), d(4)])  # only 2 repeats
    assert statuses(df) == [V, I, I]
    assert reasons(df)[1] == (R.ZERO_VOLUME,)


def test_stale_run_length_is_configurable():
    df = stale_bars([d(2), d(3), d(4)])
    assert statuses(df, stale=2) == [S, S, S]


def test_unchanged_ohlc_with_volume_is_not_stale():
    df = frame([d(2), d(3), d(4), d(5), d(8)])
    assert statuses(df) == [V] * 5


def test_missing_session_breaks_stale_run():
    # d(3) missing: repeats d(4), d(5) are only 2, and d(4) is not linked to d(2).
    df = stale_bars([d(2), d(4), d(5), d(8)])
    assert statuses(df) == [V, I, I, I]


def test_stale_run_spans_weekend():
    df = stale_bars([d(4), d(5), d(8), d(9)])
    assert statuses(df) == [S, S, S, S]


def test_changed_ohlc_ends_stale_run():
    rows = [bar(v=50.0), bar(v=0.0), bar(v=0.0), bar(o=10.2, v=0.0)]
    df = frame([d(2), d(3), d(4), d(5)], rows)
    assert statuses(df) == [V, I, I, I]


# --- precedence ----------------------------------------------------------


def test_invalid_beats_stale_and_keeps_all_reasons():
    rows = [bar(v=-5.0)] + [bar(v=0.0) for _ in range(3)]
    df = frame([d(2), d(3), d(4), d(5)], rows)
    assert statuses(df) == [I, S, S, S]
    assert reasons(df)[0] == (R.NEGATIVE_VOLUME, R.STALE)


def test_zero_volume_in_stale_run_is_stale_with_only_stale_reason():
    df = stale_bars([d(2), d(3), d(4), d(5)])
    assert reasons(df)[3] == (R.STALE,)


def test_duplicate_stale_bar_is_invalid_with_both_reasons():
    df = stale_bars([d(2), d(3), d(4), d(5)])
    df = pd.concat([df, df.iloc[[1]]])  # repeat of d(3) at the end
    out = run(df)
    assert out.statuses.iloc[1] == I
    assert R.DUPLICATE_TIMESTAMP in out.reasons.iloc[1]


# --- look-ahead ----------------------------------------------------------


def test_appending_later_bars_does_not_change_earlier_statuses():
    base = frame([d(2), d(3), d(5)], [bar(), bar(v=-1.0), bar()])
    longer = pd.concat([base, frame([d(8), d(9)])])
    before = run(base)
    after = run(longer)
    assert list(after.statuses[:3]) == list(before.statuses)
    assert after.missing_sessions[:1] == before.missing_sessions[:1]
    assert before.missing_sessions == (MissingSession(d(4)),)


def test_stale_run_may_grow_into_earlier_bars_when_it_reaches_threshold():
    short = stale_bars([d(2), d(3), d(4)])
    longer = stale_bars([d(2), d(3), d(4), d(5)])
    assert statuses(short) == [V, I, I]
    assert statuses(longer) == [S, S, S, S]
