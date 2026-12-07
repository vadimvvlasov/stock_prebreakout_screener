import datetime as dt

import numpy as np
import pytest

from screener.calendars.nyse import NyseCalendar
from screener.calendars.protocol import CalendarRangeError, IsoWeek
from screener.data.panel_loader import FIELDS, VALID, Panel
from screener.data.weekly_resampler import OffCalendarDateError, resample_weekly
from screener.domain.enums import AdjustmentMode

# Synthetic data (synthetic=True): hand-made bars, not from any provider.
CAL = NyseCalendar()
D = dt.date


def make_panel(rows: dict[str, dict[dt.date, tuple]], dates) -> Panel:
    """rows[ticker][date] = (o, h, l, c, v); absent date means NaN bar."""
    tickers = tuple(rows)
    arrays = {f: np.full((len(tickers), len(dates)), np.nan) for f in FIELDS}
    for t, ticker in enumerate(tickers):
        for j, day in enumerate(dates):
            if day in rows[ticker]:
                for k, f in enumerate(FIELDS):
                    arrays[f][t, j] = rows[ticker][day][k]
    return Panel(
        tickers=tickers,
        dates=tuple(dates),
        quality=np.full(arrays["close"].shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.RAW,
        snapshot_id="snap",
        snapshot_hash="hash",
        **arrays,
    )


def bars_for(days, base=10.0):
    """Day i: open=base+i, high=base+i+5, low=base+i-5, close=base+i+1, vol=100*(i+1)."""
    return {
        d: (base + i, base + i + 5, base + i - 5, base + i + 1, 100.0 * (i + 1))
        for i, d in enumerate(days)
    }


WEEK = CAL.sessions(D(2024, 1, 8), D(2024, 1, 12))  # Mon-Fri, 5 sessions


def one(rows, dates, as_of):
    return resample_weekly(make_panel({"AAA": rows}, dates), CAL, as_of)


def test_full_week_aggregates_ohlcv_by_hand():
    # i=0..4: open 10, high max 14+5=19, low min 10-5=5, close 14+1=15, vol 100+..+500=1500
    out = one(bars_for(WEEK), WEEK, D(2024, 1, 12))
    assert out.weeks == (IsoWeek(2024, 2),)
    assert out.week_end == (D(2024, 1, 12),)
    assert out.complete.tolist() == [[True]]
    assert (out.open[0, 0], out.high[0, 0], out.low[0, 0]) == (10.0, 19.0, 5.0)
    assert (out.close[0, 0], out.volume[0, 0]) == (15.0, 1500.0)
    assert (out.mode, out.snapshot_id, out.snapshot_hash) == (
        AdjustmentMode.RAW,
        "snap",
        "hash",
    )


def test_holiday_week_thanksgiving_complete_with_first_existing_session_open():
    days = CAL.week_sessions(IsoWeek(2023, 47))  # Mon-Wed, Fri (Thu 23 Nov closed)
    assert len(days) == 4
    out = one(bars_for(days), days, D(2023, 11, 26))
    # open of Monday (i=0) 10; close of Friday (i=3) 14; volume 100+200+300+400
    assert out.complete.tolist() == [[True]]
    assert (out.open[0, 0], out.close[0, 0], out.volume[0, 0]) == (10.0, 14.0, 1000.0)


def test_monday_holiday_week_open_is_first_existing_session():
    days = CAL.week_sessions(IsoWeek(2024, 3))  # Mon 15 Jan is MLK day
    assert days[0] == D(2024, 1, 16)
    out = one(bars_for(days), days, D(2024, 1, 19))
    assert out.complete.tolist() == [[True]]
    assert out.open[0, 0] == 10.0


def test_early_close_session_counts_as_normal():
    days = CAL.week_sessions(IsoWeek(2023, 47))
    assert CAL.is_early_close(D(2023, 11, 24))
    out = one(bars_for(days), days, D(2023, 11, 24))
    assert out.complete.tolist() == [[True]]


@pytest.mark.parametrize("field", range(5))
def test_missing_session_week_is_incomplete_with_all_nan(field):
    rows = bars_for(WEEK)
    bar = list(rows[WEEK[2]])
    bar[field] = np.nan
    rows[WEEK[2]] = tuple(bar)
    out = one(rows, WEEK, D(2024, 1, 12))
    assert out.complete.tolist() == [[False]]
    for f in FIELDS:
        assert np.isnan(getattr(out, f)[0, 0])


def test_missing_session_in_one_ticker_does_not_affect_other():
    good, bad = bars_for(WEEK), bars_for(WEEK)
    del bad[WEEK[1]]
    out = resample_weekly(make_panel({"A": good, "B": bad}, WEEK), CAL, D(2024, 1, 12))
    assert out.complete.tolist() == [[True], [False]]
    assert out.volume[0, 0] == 1500.0
    assert np.isnan(out.volume[1, 0])  # NaN, not 0


def test_first_partial_week_is_incomplete():
    dates = WEEK[2:]  # starts Wednesday
    out = one(bars_for(dates), dates, D(2024, 1, 12))
    assert out.complete.tolist() == [[False]]
    assert np.isnan(out.open[0, 0])


def test_panel_ending_before_week_end_with_later_as_of_is_incomplete_not_dropped():
    dates = WEEK[:3]
    out = one(bars_for(dates), dates, D(2024, 1, 12))
    assert out.weeks == (IsoWeek(2024, 2),)
    assert out.complete.tolist() == [[False]]


def test_in_progress_week_is_dropped():
    nxt = CAL.sessions(D(2024, 1, 15), D(2024, 1, 19))
    dates = WEEK + nxt
    rows = {**bars_for(WEEK), **bars_for(nxt, base=50.0)}
    out = one(rows, dates, D(2024, 1, 17))  # Wednesday of the second week
    assert out.weeks == (IsoWeek(2024, 2),)
    assert out.week_end == (D(2024, 1, 12),)


def test_as_of_equal_to_last_session_includes_week_with_that_close():
    out = one(bars_for(WEEK), WEEK, D(2024, 1, 12))
    assert out.close[0, 0] == 15.0  # close of Friday, i=4


def test_as_of_one_session_earlier_drops_week():
    out = one(bars_for(WEEK), WEEK, D(2024, 1, 11))
    assert out.weeks == ()
    assert out.open.shape == (1, 0)


@pytest.mark.parametrize("as_of", [D(2024, 1, 13), D(2024, 1, 14)])
def test_as_of_on_weekend_behaves_as_friday(as_of):
    out = one(bars_for(WEEK), WEEK, as_of)
    assert out.weeks == (IsoWeek(2024, 2),)
    assert out.complete.tolist() == [[True]]


def test_as_of_on_holiday_behaves_as_previous_session():
    days = CAL.sessions(D(2023, 11, 20), D(2023, 11, 22))  # Mon-Wed before holiday
    out = one(bars_for(days), days, D(2023, 11, 23))  # Thanksgiving, no Fri yet
    assert out.weeks == ()


def test_year_boundary_iso_week_is_one_week():
    # ISO week 2020-W53 spans 2020-12-28 .. 2021-01-03; Jan 1 is closed, so
    # the sessions are Mon 28 .. Thu 31 Dec (4 sessions), all in one week.
    days = CAL.week_sessions(IsoWeek(2020, 53))
    assert days == CAL.sessions(D(2020, 12, 28), D(2020, 12, 31))
    assert len(days) == 4
    out = one(bars_for(days), days, D(2021, 1, 3))
    assert out.weeks == (IsoWeek(2020, 53),)
    assert out.week_end == (days[-1],)
    assert out.complete.tolist() == [[True]]
    assert out.volume[0, 0] == 1000.0  # 100+200+300+400


def test_no_look_ahead_truncating_panel_gives_identical_result():
    nxt = CAL.sessions(D(2024, 1, 15), D(2024, 1, 19))
    dates = WEEK + nxt
    rows = {**bars_for(WEEK), **bars_for(nxt, base=500.0)}
    as_of = D(2024, 1, 12)
    full = one(rows, dates, as_of)
    cut = one({d: rows[d] for d in WEEK}, WEEK, as_of)
    assert full.weeks == cut.weeks
    for f in (*FIELDS, "complete"):
        np.testing.assert_array_equal(getattr(full, f), getattr(cut, f))


def test_as_of_before_first_week_returns_empty_weekly_panel():
    out = one(bars_for(WEEK), WEEK, D(2024, 1, 1))
    assert out.weeks == () and out.week_end == ()
    assert out.complete.shape == (1, 0)


def test_as_of_beyond_panel_gives_incomplete_weeks_without_data():
    out = one(bars_for(WEEK), WEEK, D(2024, 1, 26))
    assert out.weeks == (IsoWeek(2024, 2), IsoWeek(2024, 3), IsoWeek(2024, 4))
    assert out.complete.tolist() == [[True, False, False]]


def test_as_of_outside_calendar_range_raises():
    with pytest.raises(CalendarRangeError):
        one(bars_for(WEEK), WEEK, D(2031, 6, 1))


def test_ticker_without_bars_is_incomplete_everywhere():
    out = resample_weekly(
        make_panel({"A": bars_for(WEEK), "B": {}}, WEEK), CAL, D(2024, 1, 12)
    )
    assert out.complete.tolist() == [[True], [False]]
    assert np.isnan(out.close[1]).all()


def test_off_calendar_panel_date_raises():
    dates = [D(2024, 1, 13)]  # Saturday
    with pytest.raises(OffCalendarDateError, match="2024-01-13"):
        one(bars_for(dates), dates, D(2024, 1, 14))


def test_empty_panel_without_dates_returns_empty_shaped_arrays():
    panel = make_panel({"A": {}}, [])
    out = resample_weekly(panel, CAL, D(2024, 1, 12))
    assert out.tickers == ("A",)
    assert out.weeks == ()
    assert out.open.shape == out.complete.shape == (1, 0)


def test_empty_panel_without_tickers_returns_empty_shaped_arrays():
    out = resample_weekly(make_panel({}, WEEK), CAL, D(2024, 1, 12))
    assert out.tickers == ()
    assert out.close.shape == out.complete.shape == (0, 0)
    assert out.complete.dtype == bool


def test_input_panel_is_not_modified():
    panel = make_panel({"A": bars_for(WEEK)}, WEEK)
    before = {f: getattr(panel, f).copy() for f in FIELDS}
    resample_weekly(panel, CAL, D(2024, 1, 12))
    for f in FIELDS:
        np.testing.assert_array_equal(getattr(panel, f), before[f])
