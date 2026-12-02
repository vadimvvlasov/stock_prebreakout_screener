import datetime as dt
import importlib.metadata
import json

import pandas as pd
import pytest

from screener.calendars import CalendarRangeError, IsoWeek, NyseCalendar


def d(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def ds(*texts: str) -> tuple[dt.date, ...]:
    return tuple(d(t) for t in texts)


@pytest.fixture(scope="module")
def cal() -> NyseCalendar:
    return NyseCalendar()


def test_sessions_new_year_range_skips_holiday_and_weekends(cal):
    # 2024-01-01 is New Year's Day; 6-7 and 13-14 Jan are weekends.
    assert cal.sessions(d("2024-01-01"), d("2024-01-12")) == ds(
        "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
        "2024-01-08", "2024-01-09", "2024-01-10", "2024-01-11", "2024-01-12",
    )  # fmt: skip


@pytest.mark.parametrize(
    "day",
    [
        "2024-07-04",  # Independence Day
        "2024-12-25",  # Christmas
        "2024-03-29",  # Good Friday
        "2024-06-19",  # Juneteenth
        "2024-03-30",  # Saturday
        "2024-03-31",  # Sunday
        "2025-01-09",  # National Day of Mourning (special closure)
    ],
)
def test_is_session_closed_day_is_false(cal, day):
    assert cal.is_session(d(day)) is False


@pytest.mark.parametrize("day", ["2024-03-28", "2024-04-01"])
def test_is_session_around_good_friday_is_true(cal, day):
    assert cal.is_session(d(day)) is True


def test_sessions_single_day_session_returns_one_element(cal):
    assert cal.sessions(d("2024-03-28"), d("2024-03-28")) == ds("2024-03-28")


def test_sessions_single_day_non_session_returns_empty(cal):
    assert cal.sessions(d("2024-03-30"), d("2024-03-30")) == ()


@pytest.mark.parametrize("day", ["2024-07-03", "2024-11-29", "2024-12-24"])
def test_half_day_is_session_and_early_close(cal, day):
    # Day before July 4th, day after Thanksgiving, Christmas Eve.
    assert cal.is_session(d(day)) is True
    assert d(day) in cal.sessions(d(day), d(day))
    assert cal.is_early_close(d(day)) is True


@pytest.mark.parametrize("day", ["2024-07-02", "2024-07-04"])
def test_is_early_close_normal_day_or_non_session_is_false(cal, day):
    assert cal.is_early_close(d(day)) is False


def test_sessions_across_year_boundary(cal):
    # 2023-12-30/31 weekend, 2024-01-01 holiday.
    assert cal.sessions(d("2023-12-27"), d("2024-01-03")) == ds(
        "2023-12-27", "2023-12-28", "2023-12-29", "2024-01-02", "2024-01-03"
    )


@pytest.mark.parametrize(("year", "count"), [(2023, 250), (2024, 252)])
def test_sessions_full_year_count(cal, year, count):
    assert len(cal.sessions(dt.date(year, 1, 1), dt.date(year, 12, 31))) == count


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2023-12-29", "2024-01-02"),  # Friday before weekend + holiday
        ("2022-12-30", "2023-01-03"),  # 2023-01-02 observed New Year
        ("2024-03-08", "2024-03-11"),  # Friday -> Monday
        ("2024-03-30", "2024-04-01"),  # Saturday
        ("2024-12-25", "2024-12-26"),  # holiday
        ("2024-03-12", "2024-03-13"),  # session is strictly before result
    ],
)
def test_next_session(cal, day, expected):
    assert cal.next_session(d(day)) == d(expected)


@pytest.mark.parametrize(
    ("week", "expected"),
    [
        # Thanksgiving week: Thursday closed, Friday half day.
        (IsoWeek(2024, 48), ("2024-11-25", "2024-11-26", "2024-11-27", "2024-11-29")),
        # Good Friday week: Mon-Thu.
        (IsoWeek(2024, 13), ("2024-03-25", "2024-03-26", "2024-03-27", "2024-03-28")),
        # Crosses year boundary; 2025-01-01 holiday.
        (IsoWeek(2025, 1), ("2024-12-30", "2024-12-31", "2025-01-02", "2025-01-03")),
        # Monday 2024-01-01 holiday.
        (IsoWeek(2024, 1), ("2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05")),
        # Normal week.
        (IsoWeek(2024, 10), ("2024-03-04", "2024-03-05", "2024-03-06", "2024-03-07", "2024-03-08")),
    ],
)  # fmt: skip
def test_week_sessions(cal, week, expected):
    assert cal.week_sessions(week) == ds(*expected)


@pytest.mark.parametrize(
    "week", [IsoWeek(1999, 52), IsoWeek(2031, 10), IsoWeek(2031, 1)]
)
def test_week_sessions_outside_range_raises(cal, week):
    # 2031-W01 starts 2030-12-30 but ends 2031-01-05, past the supported end.
    with pytest.raises(CalendarRangeError):
        cal.week_sessions(week)


def test_sessions_start_after_end_raises_value_error(cal):
    with pytest.raises(ValueError):
        cal.sessions(d("2024-03-08"), d("2024-03-01"))


@pytest.mark.parametrize("day", ["1999-12-31", "2031-01-01"])
def test_methods_out_of_range_raise(cal, day):
    with pytest.raises(CalendarRangeError):
        cal.sessions(d(day), d(day))
    with pytest.raises(CalendarRangeError):
        cal.is_session(d(day))
    with pytest.raises(CalendarRangeError):
        cal.next_session(d(day))
    with pytest.raises(CalendarRangeError):
        cal.is_early_close(d(day))


@pytest.mark.parametrize(
    ("start", "end"), [("1999-12-31", "2024-01-05"), ("2024-01-05", "2031-01-01")]
)
def test_sessions_one_end_out_of_range_raises(cal, start, end):
    with pytest.raises(CalendarRangeError):
        cal.sessions(d(start), d(end))


def test_next_session_after_last_supported_day_raises(cal):
    with pytest.raises(CalendarRangeError):
        cal.next_session(d("2030-12-31"))


def test_range_boundaries_are_inclusive(cal):
    # 2000-01-03 is the first Monday (Jan 1 holiday, Jan 2 Sunday-ish weekend).
    assert cal.sessions(d("2000-01-01"), d("2000-01-05"))[0] == d("2000-01-03")
    assert cal.sessions(d("2030-12-26"), d("2030-12-31"))[-1] == d("2030-12-31")


@pytest.mark.parametrize(
    "bad",
    [dt.datetime(2024, 1, 2), pd.Timestamp("2024-01-02"), "2024-01-02", None, 20240102],
)
def test_methods_reject_non_date_input(cal, bad):
    with pytest.raises(TypeError):
        cal.is_session(bad)
    with pytest.raises(TypeError):
        cal.next_session(bad)
    with pytest.raises(TypeError):
        cal.is_early_close(bad)
    with pytest.raises(TypeError):
        cal.sessions(bad, d("2024-01-05"))
    with pytest.raises(TypeError):
        cal.sessions(d("2024-01-02"), bad)


def test_results_are_plain_dates_and_repeatable(cal):
    first = cal.sessions(d("2024-01-01"), d("2024-01-12"))
    assert first == cal.sessions(d("2024-01-01"), d("2024-01-12"))
    assert all(type(x) is dt.date for x in first)
    assert type(cal.next_session(d("2024-01-01"))) is dt.date


def test_results_do_not_depend_on_local_timezone(monkeypatch):
    import time

    monkeypatch.setenv("TZ", "Pacific/Kiritimati")  # UTC+14
    time.tzset()
    try:
        fresh = NyseCalendar()
        assert fresh.sessions(d("2024-07-03"), d("2024-07-05")) == ds(
            "2024-07-03", "2024-07-05"
        )
    finally:
        monkeypatch.undo()
        time.tzset()


def test_source_name_and_version(cal):
    assert cal.source.name == "exchange_calendars"
    assert cal.source.version == importlib.metadata.version("exchange_calendars")


def test_source_as_dict_json_serialisable(cal):
    data = json.loads(json.dumps(cal.source.as_dict()))
    assert data == {
        "name": "exchange_calendars",
        "version": importlib.metadata.version("exchange_calendars"),
        "calendar": "XNYS",
    }
