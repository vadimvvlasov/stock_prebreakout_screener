"""Tests for the RS line wrapper that reads a WeeklyPanel.

Synthetic data (synthetic=True): every price below is hand-made, not from any
provider. Weekly panels are built by hand; the end-to-end tests build them with
``resample_weekly`` from a daily panel and the real NYSE calendar.
"""

import datetime as dt
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from screener.calendars.nyse import NyseCalendar
from screener.calendars.protocol import IsoWeek
from screener.data.classification import COLUMNS as CLASS_COLUMNS
from screener.data.classification import ClassificationLookup
from screener.data.gics_etf_mapping import COLUMNS as MAP_COLUMNS
from screener.data.gics_etf_mapping import EtfLookup
from screener.data.panel_loader import FIELDS, VALID, Panel
from screener.data.weekly_resampler import WeeklyPanel, resample_weekly
from screener.domain.enums import AdjustmentMode
from screener.features.benchmark_resolver import BenchmarkResolver, ReasonSource
from screener.features.relative_strength_line import relative_strength_line
from screener.features.relative_strength_line_panel import (
    NOT_IN_PANEL,
    relative_strength_line_from_panel,
)

SYNTHETIC = True
STAMP = pd.Timestamp("2026-01-01", tz="UTC")
FIRST_FRIDAY = date(2023, 1, 6)
N = 60  # weeks in a default hand-made panel
BASE = 13


# --- builders -----------------------------------------------------------------


def resolver(industry="Semiconductors", class_from=date(2000, 1, 1), mapping=None):
    classes = pd.DataFrame(
        [("AAA", "Information Technology", industry, class_from, None, False,
          "test", "v1", STAMP)],
        columns=CLASS_COLUMNS,
    )  # fmt: skip
    rows = mapping or [
        ("sector", "Information Technology", "XLK", date(1998, 12, 22), None),
        ("industry", "Semiconductors", "SMH", date(2000, 5, 5), None),
    ]
    table = pd.DataFrame([(*r, "test", "v1", STAMP) for r in rows], columns=MAP_COLUMNS)
    return BenchmarkResolver(
        ClassificationLookup(classes),
        EtfLookup(table, known_industries={"Semiconductors", "Software"}),
    )


def fridays(n, first=FIRST_FRIDAY):
    return tuple(first + dt.timedelta(weeks=i) for i in range(n))


def weekly(closes, ends=None, mode=AdjustmentMode.SPLIT_ADJUSTED):
    """closes[ticker] = weekly close array; NaN means an incomplete week."""
    tickers = tuple(closes)
    close = np.array([np.asarray(closes[t], dtype=float) for t in tickers])
    ends = ends or fridays(close.shape[1])
    weeks = tuple(IsoWeek(*e.isocalendar()[:2]) for e in ends)
    nan = np.full(close.shape, np.nan)
    return WeeklyPanel(
        tickers=tickers,
        weeks=weeks,
        week_end=tuple(ends),
        open=nan, high=nan, low=nan,
        close=close,
        volume=nan,
        complete=~np.isnan(close),
        mode=mode,
        snapshot_id="snap",
        snapshot_hash="hash",
    )  # fmt: skip


def rising(n=N):
    """Stock rising 1% a week: ratio vs a flat ETF is at its maximum, slope > 0."""
    return 100.0 * 1.01 ** np.arange(n)


def flat(n=N, value=50.0):
    return np.full(n, value)


def default_panel(**overrides):
    closes = {"AAA": rising(), "SPY": flat(), "XLK": flat(), "SMH": flat()}
    closes.update(overrides)
    return weekly({k: v for k, v in closes.items() if v is not None})


LAST = fridays(N)[-1]


def run(panel=None, on=LAST, base=BASE, res=None, **kw):
    return relative_strength_line_from_panel(
        panel or default_panel(), "AAA", on, base, res or resolver(), **kw
    )


# --- resolution ---------------------------------------------------------------


def test_all_mapped_uses_three_etfs_and_names_them():
    out = run()
    assert {n: b.etf_ticker for n, b in out.benchmarks.items()} == {
        "spy": "SPY", "sector": "XLK", "industry": "SMH",
    }  # fmt: skip
    assert all(c.status == "ok" for c in out.rs_line.benchmarks.values())
    # Ratio = 2 * 1.01^i: last week is the 52-week max -> distance 0;
    # slope of log(ratio) = log(1.01) per week.
    spy = out.rs_line.benchmarks["spy"]
    assert spy.distance == pytest.approx(0.0)
    assert spy.slope == pytest.approx(np.log(1.01))
    assert out.passed is True


def test_industry_without_etf_unavailable_and_stock_passes_on_spy_and_sector():
    out = run(res=resolver(industry="Software"))
    assert out.benchmarks["industry"].reason == "no_industry_etf"
    assert out.benchmarks["industry"].reason_source is ReasonSource.MAPPING
    assert out.rs_line.benchmarks["industry"].status == "unavailable"
    assert out.rs_line.benchmarks["spy"].passed is True
    assert out.rs_line.benchmarks["sector"].passed is True
    assert out.passed is True


def test_sector_etf_not_valid_on_decision_date_fails():
    # XLC exists from 2018-06-18; decision on Friday 2018-06-15.
    ends = fridays(N, first=date(2018, 6, 15) - dt.timedelta(weeks=N - 1))
    panel = weekly({"AAA": rising(), "SPY": flat(), "XLC": flat(), "SMH": flat()}, ends)
    mapping = [
        ("sector", "Information Technology", "XLC", date(2018, 6, 18), None),
        ("industry", "Semiconductors", "SMH", date(2000, 5, 5), None),
    ]
    out = run(panel, on=date(2018, 6, 15), res=resolver(mapping=mapping))
    assert out.benchmarks["sector"].etf_ticker is None
    assert out.benchmarks["sector"].reason == "not_valid_on_date"
    assert out.rs_line.benchmarks["sector"].status == "unavailable"
    assert out.passed is False


def test_ticker_without_classification_sector_industry_unavailable():
    # Classification starts after the decision date.
    out = run(res=resolver(class_from=LAST + dt.timedelta(days=1)))
    for name in ("sector", "industry"):
        assert out.benchmarks[name].reason == "not_valid_on_date"
        assert out.benchmarks[name].reason_source is ReasonSource.CLASSIFICATION
        assert out.rs_line.benchmarks[name].status == "unavailable"
    assert out.rs_line.benchmarks["spy"].passed is True
    assert out.passed is False


def test_mapped_etf_not_in_panel_is_unavailable_not_in_panel():
    out = run(default_panel(XLK=None))
    sector = out.benchmarks["sector"]
    assert (sector.etf_ticker, sector.reason) == ("XLK", NOT_IN_PANEL)
    assert sector.reason_source is ReasonSource.PANEL
    assert out.rs_line.benchmarks["sector"].status == "unavailable"
    assert out.passed is False


def test_optional_industry_etf_not_in_panel_does_not_fail():
    out = run(default_panel(SMH=None))
    assert out.benchmarks["industry"].reason == NOT_IN_PANEL
    assert out.passed is True


def test_spy_not_in_panel_fails():
    out = run(default_panel(SPY=None))
    assert out.benchmarks["spy"].reason == NOT_IN_PANEL
    assert out.rs_line.benchmarks["spy"].status == "unavailable"
    assert out.passed is False


def test_same_etf_for_sector_and_industry_used_for_both():
    mapping = [
        ("sector", "Information Technology", "XLK", date(1998, 12, 22), None),
        ("industry", "Semiconductors", "XLK", date(1998, 12, 22), None),
    ]
    out = run(default_panel(SMH=None), res=resolver(mapping=mapping))
    sector, industry = (out.rs_line.benchmarks[n] for n in ("sector", "industry"))
    assert out.benchmarks["industry"].etf_ticker == "XLK"
    assert (sector.status, industry.status) == ("ok", "ok")
    assert sector.slope == industry.slope == pytest.approx(np.log(1.01))
    assert out.passed is True


def test_mapping_row_valid_after_decision_date_not_used():
    # SMH row starts the day after the decision date.
    mapping = [
        ("sector", "Information Technology", "XLK", date(1998, 12, 22), None),
        ("industry", "Semiconductors", "SMH", LAST + dt.timedelta(days=1), None),
    ]
    out = run(res=resolver(mapping=mapping))
    assert out.benchmarks["industry"].etf_ticker is None
    assert out.benchmarks["industry"].reason == "not_valid_on_date"
    assert out.rs_line.benchmarks["industry"].status == "unavailable"


# --- weekly series and decision week -------------------------------------------


def test_decision_date_cuts_off_later_weeks():
    # Stock collapses in the last 5 weeks; deciding 5 weeks earlier ignores it.
    stock = rising()
    stock[-5:] = 1.0
    on = fridays(N)[-6]
    out = run(default_panel(AAA=stock), on=on)
    assert out.decision_week == IsoWeek(*on.isocalendar()[:2])
    assert out.passed is True


def test_numbers_equal_direct_call_on_hand_sliced_arrays():
    # Zig-zag stock so distance and slope are non-trivial; decision at week 55.
    stock = rising() * (1 + 0.05 * np.sin(np.arange(N)))
    spy = flat() * 1.002 ** np.arange(N)
    panel = default_panel(AAA=stock, SPY=spy)
    out = run(panel, on=fridays(N)[55], base=20)
    k = 56  # weeks 0..55 are on or before the decision date
    direct = relative_strength_line(
        stock[:k], {"spy": spy[:k], "sector": flat(k), "industry": flat(k)}, 20
    )
    assert out.rs_line == direct


def test_incomplete_stock_week_inside_window_fails_every_benchmark():
    stock = rising()
    stock[-10] = np.nan
    out = run(default_panel(AAA=stock))
    assert out.rs_line.stock_valid is False
    assert all(
        c.passed is False and c.distance is None
        for c in out.rs_line.benchmarks.values()
    )
    statuses = {name: c.status for name, c in out.rs_line.benchmarks.items()}
    assert statuses == {"spy": "invalid", "sector": "invalid", "industry": "invalid"}
    assert out.passed is False


def test_incomplete_stock_week_with_etf_not_in_panel_stays_unavailable():
    stock = rising()
    stock[-10] = np.nan
    out = run(default_panel(AAA=stock, XLK=None))
    assert out.benchmarks["sector"].reason == NOT_IN_PANEL
    assert out.rs_line.benchmarks["sector"].status == "unavailable"
    assert out.rs_line.benchmarks["spy"].status == "invalid"
    assert out.passed is False


def test_incomplete_etf_week_inside_window_invalidates_that_benchmark():
    etf = flat()
    etf[-52] = np.nan  # oldest week of the 52-week window
    out = run(default_panel(XLK=etf))
    assert out.rs_line.benchmarks["sector"].status == "invalid"
    assert out.rs_line.benchmarks["spy"].status == "ok"
    assert out.passed is False


def test_incomplete_week_flag_is_respected_even_with_a_close_value():
    panel = default_panel()
    complete = panel.complete.copy()
    complete[1, -3] = False  # SPY week marked incomplete, close still present
    out = run(replace(panel, complete=complete))
    assert out.rs_line.benchmarks["spy"].status == "invalid"
    assert out.passed is False


def test_incomplete_week_older_than_window_does_not_change_result():
    stock, etf = rising(), flat()
    stock[N - 53] = np.nan  # one week before the 52-week window
    etf[0] = np.nan
    gapped = run(default_panel(AAA=stock, XLK=etf))
    assert gapped.rs_line == run().rs_line
    assert gapped.passed is True


@pytest.mark.parametrize("weeks", [51, 52])
def test_fewer_than_52_completed_weeks_invalid(weeks):
    # 51 weeks: invalid; 52 weeks: exactly enough.
    panel = weekly(
        {
            "AAA": rising(weeks),
            "SPY": flat(weeks),
            "XLK": flat(weeks),
            "SMH": flat(weeks),
        }
    )
    out = run(panel, on=fridays(weeks)[-1])
    assert out.rs_line.stock_valid is (weeks == 52)
    assert out.passed is (weeks == 52)


def test_decision_date_before_first_week_gives_no_decision_week():
    out = run(on=FIRST_FRIDAY - dt.timedelta(days=1))
    assert out.decision_week is None
    assert out.rs_line.stock_valid is False
    assert {c.status for c in out.rs_line.benchmarks.values()} <= {
        "invalid", "unavailable",
    }  # fmt: skip
    assert out.passed is False


@pytest.mark.parametrize("base", [-1, 12, 53])
def test_base_weeks_unavailable_or_out_of_range_invalid(base):
    out = run(base=base)
    assert out.rs_line.stock_valid is False
    assert out.passed is False


def test_base_weeks_13_and_52_accepted():
    assert run(base=13).passed is True
    assert run(base=52).passed is True


def test_tolerance_is_passed_through():
    # Stock falls 0.1% a week vs flat ETFs: the 52-week ratio max is the
    # oldest window week, distance = 1 - 0.999^51 ~ 0.0498 <= 0.10 (ok);
    # slope = log(0.999) ~ -0.0010 fails tolerance 0, passes tolerance 0.002.
    stock = 100.0 * 0.999 ** np.arange(N)
    panel = default_panel(AAA=stock)
    assert run(panel).passed is False
    assert run(panel, tolerance=0.002).passed is True


# --- caller errors ------------------------------------------------------------


def test_stock_not_in_panel_raises():
    with pytest.raises(ValueError, match="ZZZ"):
        relative_strength_line_from_panel(
            default_panel(), "ZZZ", LAST, BASE, resolver()
        )


@pytest.mark.parametrize("mode", [AdjustmentMode.RAW, AdjustmentMode.TOTAL_RETURN])
def test_mode_other_than_split_adjusted_raises(mode):
    panel = weekly({"AAA": rising(), "SPY": flat()}, mode=mode)
    with pytest.raises(ValueError, match="split_adjusted"):
        run(panel)


# --- end to end with resample_weekly and the NYSE calendar -----------------------

CAL = NyseCalendar()
DAILY_START = date(2023, 1, 3)
DAILY_END = date(2024, 4, 26)


def daily_panel(crash_after=None):
    """Daily bars (o=h=l=c, vol 1000). Stock +0.2% a session, ETFs flat at 50.

    ``crash_after``: from the session after this date, the stock closes at 1.
    """
    days = CAL.sessions(DAILY_START, DAILY_END)
    stock = 100.0 * 1.002 ** np.arange(len(days))
    if crash_after is not None:
        stock[[d > crash_after for d in days]] = 1.0
    closes = np.array([stock, np.full(len(days), 50.0), np.full(len(days), 50.0)])
    arrays = {f: closes.copy() for f in FIELDS}
    arrays["volume"] = np.full(closes.shape, 1000.0)
    return Panel(
        tickers=("AAA", "SPY", "XLK"),
        dates=days,
        quality=np.full(arrays["close"].shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
        **arrays,
    )


def e2e(on, as_of, crash_after=None):
    weekly_panel = resample_weekly(daily_panel(crash_after), CAL, as_of)
    return relative_strength_line_from_panel(weekly_panel, "AAA", on, BASE, resolver())


def test_e2e_later_as_of_gives_same_result_as_decision_date():
    # Stock crashes after the decision date: a later panel must not see it.
    on = date(2024, 3, 15)
    early = e2e(on, as_of=on)
    late = e2e(on, as_of=DAILY_END, crash_after=on)
    assert late.decision_week == early.decision_week == IsoWeek(2024, 11)
    assert late.rs_line == early.rs_line
    assert early.rs_line.benchmarks["spy"].status == "ok"
    assert early.passed is True


def test_e2e_mid_week_decision_uses_previous_completed_week():
    # Wednesday 2024-03-20 is in ISO week 12; week 11 ended Friday 2024-03-15.
    out = e2e(date(2024, 3, 20), as_of=DAILY_END)
    assert out.decision_week == IsoWeek(2024, 11)
    assert out.rs_line == e2e(date(2024, 3, 15), as_of=DAILY_END).rs_line


@pytest.mark.parametrize(
    ("on", "week"),
    [
        (date(2024, 3, 22), IsoWeek(2024, 12)),  # ordinary Friday
        (date(2024, 3, 28), IsoWeek(2024, 13)),  # Thursday before Good Friday
    ],
)
def test_e2e_last_session_of_week_is_decision_week(on, week):
    out = e2e(on, as_of=DAILY_END)
    assert out.decision_week == week
    assert out.benchmarks["industry"].reason == NOT_IN_PANEL  # SMH not loaded
    assert out.passed is True
