import dataclasses
import json

import pytest

from screener.calendars import CalendarSource, IsoWeek, NyseCalendar, TradingCalendar


@pytest.mark.parametrize(
    ("year", "week"), [(2024, 0), (2024, 54), (2023, 53), (2024, -1)]
)
def test_iso_week_invalid_number_raises_value_error(year, week):
    with pytest.raises(ValueError):
        IsoWeek(year, week)


def test_iso_week_2020_has_53_weeks():
    # 2020 starts on a Wednesday, so it has 53 ISO weeks.
    assert IsoWeek(2020, 53).monday.isoformat() == "2020-12-28"


def test_iso_week_monday_and_sunday_cross_year_boundary():
    import datetime as dt

    week = IsoWeek(2025, 1)
    assert week.monday == dt.date(2024, 12, 30)
    assert week.sunday == dt.date(2025, 1, 5)


def test_calendar_source_is_immutable():
    source = CalendarSource("a", "1", "X")
    with pytest.raises(dataclasses.FrozenInstanceError):
        source.name = "b"  # type: ignore[misc]


def test_calendar_source_as_dict_is_json_serialisable():
    text = json.dumps(CalendarSource("a", "1", "X").as_dict())
    assert json.loads(text) == {"name": "a", "version": "1", "calendar": "X"}


def test_nyse_calendar_satisfies_trading_calendar_protocol():
    assert isinstance(NyseCalendar(), TradingCalendar)
