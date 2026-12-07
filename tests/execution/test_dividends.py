"""Tests for dividend events and the holding-window rule (task 50, ADR-022)."""

import math
from datetime import date

import pytest

from screener.execution.dividends import (
    DividendEvent,
    dividends_in_window,
    validate_dividend_events,
)

ENTRY_DATE = date(2024, 1, 1)
EXIT_DATE = date(2024, 1, 10)


@pytest.mark.parametrize(
    ("ex_date", "expected"),
    [
        (date(2023, 12, 29), 0.0),  # before the entry
        (ENTRY_DATE, 0.0),  # on the entry date: bought on the ex-date
        (date(2024, 1, 5), 0.5),  # inside
        (EXIT_DATE, 0.5),  # on the exit date: held at the previous close
        (date(2024, 1, 11), 0.0),  # one day after the exit
    ],
    ids=["before_entry", "on_entry", "inside", "on_exit", "after_exit"],
)
def test_window_counts_entry_exclusive_exit_inclusive(ex_date, expected):
    events = [DividendEvent(ex_date, 0.5)]
    assert dividends_in_window(events, ENTRY_DATE, EXIT_DATE) == expected


def test_several_dividends_in_window_are_summed():
    # 0.25 + 0.5 inside, 1.0 after the exit -> 0.75
    events = [
        DividendEvent(date(2024, 1, 3), 0.25),
        DividendEvent(date(2024, 1, 8), 0.5),
        DividendEvent(date(2024, 1, 12), 1.0),
    ]
    assert dividends_in_window(events, ENTRY_DATE, EXIT_DATE) == 0.75


def test_no_events_is_zero():
    assert dividends_in_window([], ENTRY_DATE, EXIT_DATE) == 0.0


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 0.0, -0.5], ids=repr)
def test_non_finite_or_non_positive_amount_raises(bad):
    with pytest.raises(ValueError, match="amount"):
        DividendEvent(date(2024, 1, 5), bad)


def test_non_number_amount_raises():
    with pytest.raises(TypeError, match="amount"):
        DividendEvent(date(2024, 1, 5), "0.5")  # type: ignore[arg-type]


def test_non_date_ex_date_raises():
    with pytest.raises(TypeError, match="ex_date"):
        DividendEvent("2024-01-05", 0.5)  # type: ignore[arg-type]


def test_duplicate_ex_date_for_one_signal_raises():
    events = [
        DividendEvent(date(2024, 1, 5), 0.5),
        DividendEvent(date(2024, 1, 5), 0.25),
    ]
    with pytest.raises(ValueError, match="duplicate"):
        validate_dividend_events(events)


def test_non_event_item_raises():
    with pytest.raises(TypeError, match="DividendEvent"):
        validate_dividend_events([(date(2024, 1, 5), 0.5)])


def test_distinct_ex_dates_are_valid():
    events = [
        DividendEvent(date(2024, 1, 5), 0.5),
        DividendEvent(date(2024, 4, 5), 0.5),
    ]
    validate_dividend_events(events)
    assert dividends_in_window(events, ENTRY_DATE, date(2024, 4, 5)) == 1.0
