"""Tests for the benchmark outperformance wrapper that reads the daily Panel.

Synthetic data (synthetic=True): every price below is hand-made.

Daily panel: 260 weekday sessions from Monday 2023-01-02 to Friday
2023-12-29 (index 0..259), decision session t = 259. With the default
horizons only three closes matter: ``t - 252 = 7``, ``t - 126 = 133`` and
``t = 259``. Every series is constant on three segments

    index      0..7      8..133     134..259
    AAA         100        110         132
    SPY         100        100         110
    XLK          50         55        60.5
    SMH          20         20          23

so by hand (``ret[N] = close[t] / close[t-N] - 1``):

    ticker   ret 126              ret 252
    AAA      132/110 - 1 = 0.20   132/100 - 1 = 0.32
    SPY      110/100 - 1 = 0.10   110/100 - 1 = 0.10
    XLK      60.5/55 - 1 = 0.10   60.5/50 - 1 = 0.21
    SMH      23/20   - 1 = 0.15   23/20   - 1 = 0.15

Margins AAA - benchmark: SPY 0.10 / 0.22, XLK 0.10 / 0.11, SMH 0.05 / 0.17,
all positive, so AAA passes on every benchmark.
"""

import datetime as dt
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
from screener.features.benchmark_outperformance import benchmark_outperformance
from screener.features.benchmark_outperformance_panel import (
    PanelOutperformanceSource,
    benchmark_outperformance_from_panel,
)
from screener.features.benchmark_resolver import (
    BenchmarkResolution,
    BenchmarkResolver,
    ReasonSource,
    ResolvedBenchmark,
)
from screener.features.relative_strength_line_panel import NOT_IN_PANEL
from screener.features.score_panel import (
    OutperformanceSource,
    score_candidates_from_panel,
)

SYNTHETIC = True
STAMP = pd.Timestamp("2026-01-01", tz="UTC")
NAN = np.nan
N = 260
T = N - 1


# --- builders -----------------------------------------------------------------


def weekdays(n, first=date(2023, 1, 2)):
    days, day = [], first
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day += dt.timedelta(days=1)
    return tuple(days)


DAYS = weekdays(N)
LAST = DAYS[-1]  # Friday 2023-12-29


def segments(p252, p126, p0, n=N, t=T):
    """Constant on ``0..t-252``, ``t-251..t-126``, ``t-125..``; length ``n``."""
    idx = np.arange(n)
    return np.where(idx <= t - 252, p252, np.where(idx <= t - 126, p126, p0)).astype(
        float
    )


def default_closes(**overrides):
    closes = {
        "AAA": segments(100, 110, 132),
        "SPY": segments(100, 100, 110),
        "XLK": segments(50, 55, 60.5),
        "SMH": segments(20, 20, 23),
    }
    closes.update(overrides)
    return {k: v for k, v in closes.items() if v is not None}


def make_daily(closes=None, days=DAYS, mode=AdjustmentMode.SPLIT_ADJUSTED):
    """closes[ticker] = daily closes on ``days``; o = h = l = c."""
    closes = default_closes() if closes is None else closes
    tickers = tuple(closes)
    c = np.array([np.asarray(closes[t], dtype=float) for t in tickers])
    return Panel(
        tickers=tickers,
        dates=tuple(days),
        open=c.copy(), high=c.copy(), low=c.copy(), close=c,
        volume=np.full(c.shape, 1000.0),
        quality=np.full(c.shape, VALID, dtype=np.int8),
        mode=mode,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )  # fmt: skip


def resolver(industry="Semiconductors", class_from=date(2000, 1, 1), spy="SPY"):
    classes = pd.DataFrame(
        [("AAA", "Information Technology", industry, class_from, None, False,
          "test", "v1", STAMP)],
        columns=CLASS_COLUMNS,
    )  # fmt: skip
    rows = [
        ("sector", "Information Technology", "XLK", date(1998, 12, 22), None),
        ("industry", "Semiconductors", "SMH", date(2000, 5, 5), None),
    ]
    table = pd.DataFrame([(*r, "test", "v1", STAMP) for r in rows], columns=MAP_COLUMNS)
    return BenchmarkResolver(
        ClassificationLookup(classes),
        EtfLookup(table, known_industries={"Semiconductors", "Software"}),
        spy_ticker=spy,
    )


class FakeResolver:
    """Fixed ETFs per benchmark name; records calls."""

    def __init__(self, etfs):
        self.etfs = etfs
        self.calls = []

    def resolve(self, ticker, on):
        self.calls.append((ticker, on))
        return BenchmarkResolution(
            ticker,
            on,
            {name: ResolvedBenchmark(name, etf) for name, etf in self.etfs.items()},
        )


class StaticResolver:
    """Returns the given ``ResolvedBenchmark`` per name for any ticker and date."""

    def __init__(self, benchmarks):
        self.benchmarks = benchmarks

    def resolve(self, ticker, on):
        return BenchmarkResolution(ticker, on, self.benchmarks)


class CountingResolver:
    """Wraps a real resolver and counts calls."""

    def __init__(self, inner):
        self.inner = inner
        self.calls = 0

    def resolve(self, ticker, on):
        self.calls += 1
        return self.inner.resolve(ticker, on)


def run(panel=None, on=LAST, res=None, ticker="AAA", **kw):
    return benchmark_outperformance_from_panel(
        panel or make_daily(), ticker, on, res or resolver(), **kw
    )


def with_nan(ticker, index):
    values = default_closes()[ticker].copy()
    values[index] = NAN
    return make_daily(default_closes(**{ticker: values}))


# --- hand-computed example ----------------------------------------------------


def test_hand_computed_returns_margins_and_pass():
    out = run().outperformance
    assert out.stock_returns == {126: pytest.approx(0.20), 252: pytest.approx(0.32)}
    expected = {
        "spy": (0.10, 0.22),
        "sector": (0.10, 0.11),
        "industry": (0.05, 0.17),
    }
    for name, (m126, m252) in expected.items():
        bench = out.benchmarks[name]
        assert bench.status == "ok"
        assert bench.margins == {126: pytest.approx(m126), 252: pytest.approx(m252)}
    assert out.passed is True


def test_equals_direct_call_on_hand_sliced_arrays():
    # Decision on session 200: closes 0..200 passed directly.
    closes = default_closes()
    direct = benchmark_outperformance(
        closes["AAA"][:201],
        {
            "spy": closes["SPY"][:201],
            "sector": closes["XLK"][:201],
            "industry": closes["SMH"][:201],
        },
    )
    out = run(on=DAYS[200])
    assert out.decision_day == DAYS[200]
    assert out.outperformance == direct


# --- resolution ---------------------------------------------------------------


def test_sector_and_industry_etfs_come_from_the_resolver():
    # XLK2 rises more than AAA (sector fails); XLK itself would pass.
    closes = default_closes(XLK2=segments(10, 10, 20), SMH2=segments(20, 20, 23))
    fake = FakeResolver({"spy": "SPY", "sector": "XLK2", "industry": "SMH2"})
    out = run(make_daily(closes), res=fake)
    assert fake.calls == [("AAA", LAST)]
    assert {n: b.etf_ticker for n, b in out.benchmarks.items()} == {
        "spy": "SPY", "sector": "XLK2", "industry": "SMH2",
    }  # fmt: skip
    # XLK2 ret 126 = 20/10 - 1 = 1.0 > AAA 0.20: margin -0.80.
    assert out.outperformance.benchmarks["sector"].margins[126] == pytest.approx(-0.8)
    assert out.outperformance.passed is False


def test_spy_comes_from_resolver_fixed_ticker():
    # IVV rises 50% on both horizons (AAA fails); SPY would pass.
    closes = default_closes(IVV=segments(100, 100, 150))
    out = run(make_daily(closes), res=resolver(spy="IVV"))
    assert out.benchmarks["spy"].etf_ticker == "IVV"
    # 0.20 - 0.50 = -0.30 on 126 sessions.
    assert out.outperformance.benchmarks["spy"].margins[126] == pytest.approx(-0.3)
    assert out.outperformance.passed is False


def test_industry_without_etf_keeps_resolver_reason_and_stock_passes():
    out = run(res=resolver(industry="Software"))
    industry = out.benchmarks["industry"]
    assert industry.etf_ticker is None
    assert industry.reason == "no_industry_etf"
    assert industry.reason_source is ReasonSource.MAPPING
    assert out.outperformance.benchmarks["industry"].status == "unavailable"
    assert out.outperformance.benchmarks["spy"].status == "ok"
    assert out.outperformance.benchmarks["sector"].status == "ok"
    assert out.outperformance.passed is True


def test_no_classification_makes_sector_unavailable_and_fails():
    out = run(res=resolver(class_from=LAST + dt.timedelta(days=1)))
    for name in ("sector", "industry"):
        assert out.benchmarks[name].etf_ticker is None
        assert out.benchmarks[name].reason_source is ReasonSource.CLASSIFICATION
        assert out.benchmarks[name].reason is not None
        assert out.outperformance.benchmarks[name].status == "unavailable"
    assert out.outperformance.benchmarks["spy"].status == "ok"
    assert out.outperformance.passed is False


def test_sector_mapping_not_valid_on_date_is_unavailable_and_fails():
    res = StaticResolver(
        {
            "spy": ResolvedBenchmark("spy", "SPY"),
            "sector": ResolvedBenchmark(
                "sector", None, "not_valid_on_date", ReasonSource.MAPPING
            ),
            "industry": ResolvedBenchmark(
                "industry", None, "no_industry_etf", ReasonSource.MAPPING
            ),
        }
    )
    out = run(res=res)
    assert out.benchmarks["sector"].reason == "not_valid_on_date"
    assert out.benchmarks["sector"].reason_source is ReasonSource.MAPPING
    assert out.outperformance.benchmarks["sector"].status == "unavailable"
    assert out.outperformance.benchmarks["spy"].status == "ok"
    assert out.outperformance.passed is False


@pytest.mark.parametrize(
    ("missing", "name", "passed"),
    [("SMH", "industry", True), ("XLK", "sector", False), ("SPY", "spy", False)],
)
def test_resolved_etf_not_in_panel_is_unavailable_with_panel_reason(
    missing, name, passed
):
    out = run(make_daily(default_closes(**{missing: None})))
    bench = out.benchmarks[name]
    assert bench.etf_ticker == missing
    assert bench.reason == NOT_IN_PANEL
    assert bench.reason_source is ReasonSource.PANEL
    assert out.outperformance.benchmarks[name].status == "unavailable"
    # Industry is optional (ADR-007); SPY and sector are mandatory.
    assert out.outperformance.passed is passed


def test_same_etf_for_sector_and_industry_is_used_for_both():
    fake = FakeResolver({"spy": "SPY", "sector": "XLK", "industry": "XLK"})
    out = run(res=fake)
    sector = out.outperformance.benchmarks["sector"]
    industry = out.outperformance.benchmarks["industry"]
    assert sector.status == industry.status == "ok"
    assert industry.margins == sector.margins
    assert sector.margins == {126: pytest.approx(0.10), 252: pytest.approx(0.11)}
    assert out.outperformance.passed is True


# --- daily series and decision day --------------------------------------------


def test_extra_later_sessions_do_not_change_result():
    # Ten more sessions in which AAA crashes to 50: at the new last session
    # AAA fails, but the result on the original decision date is unchanged.
    days = weekdays(N + 10)
    extended = {
        k: np.concatenate([v, np.full(10, 50.0 if k == "AAA" else v[-1])])
        for k, v in default_closes().items()
    }
    longer = make_daily(extended, days=days)
    assert run(longer, on=LAST) == run(on=LAST)
    assert run(on=LAST).outperformance.passed is True
    assert run(longer, on=days[-1]).outperformance.passed is False


def test_weekend_decision_date_uses_previous_session():
    saturday = LAST + dt.timedelta(days=1)
    out = run(on=saturday)
    friday = run(on=LAST)
    assert out.decision_day == LAST
    assert out.outperformance == friday.outperformance
    assert out.benchmarks == friday.benchmarks


@pytest.mark.parametrize("index", [T, T - 126, T - 252])
@pytest.mark.parametrize(
    ("ticker", "name"), [("SPY", "spy"), ("XLK", "sector"), ("SMH", "industry")]
)
def test_nan_benchmark_close_at_horizon_point_is_invalid(ticker, name, index):
    out = run(with_nan(ticker, index)).outperformance
    assert out.benchmarks[name].status == "invalid"
    assert out.passed is False


@pytest.mark.parametrize("index", [T, T - 126, T - 252])
def test_nan_stock_close_at_horizon_point_makes_stock_invalid(index):
    out = run(with_nan("AAA", index)).outperformance
    assert out.stock_valid is False
    assert out.passed is False


def test_nan_stock_close_on_decision_day_is_not_skipped():
    # A NaN at t is not replaced by the close at t - 1.
    out = run(with_nan("AAA", T))
    assert out.decision_day == LAST
    assert out.outperformance.stock_returns == {126: None, 252: None}


def test_young_etf_with_leading_nan_is_invalid_without_fallback():
    # XLK history starts at index 10, 249 sessions before t (< 253).
    young = default_closes()["XLK"].copy()
    young[:10] = NAN
    out = run(make_daily(default_closes(XLK=young)))
    assert out.outperformance.benchmarks["sector"].status == "invalid"
    assert out.benchmarks["sector"].etf_ticker == "XLK"
    assert out.outperformance.passed is False


@pytest.mark.parametrize(("index", "status"), [(251, "invalid"), (252, "ok")])
def test_fewer_than_253_sessions_is_invalid(index, status):
    # Decision on session 251 leaves 252 sessions (< 253); 252 leaves 253.
    out = run(on=DAYS[index]).outperformance
    assert out.stock_valid is (status == "ok")
    assert out.benchmarks["spy"].status == status
    if status == "invalid":
        assert out.passed is False


def test_decision_before_first_date_gives_none():
    on = DAYS[0] - dt.timedelta(days=1)
    out = run(on=on)
    assert out.decision_day is None
    assert out.outperformance is None
    assert out.benchmarks["sector"].etf_ticker == "XLK"
    assert PanelOutperformanceSource(make_daily(), resolver()).get("AAA", on) is None


def test_horizons_are_passed_through():
    # Horizons (5, 10): closes at t-10..t all on the last segment -> every
    # return 0, margins 0, not > 0 -> fails (passes with the defaults).
    out = run(horizons=(5, 10)).outperformance
    assert out.horizons == (5, 10)
    assert out.stock_returns == {5: 0.0, 10: 0.0}
    assert out.passed is False


# --- caller errors ------------------------------------------------------------


def test_stock_not_in_panel_raises():
    with pytest.raises(ValueError, match="not in the daily panel"):
        run(ticker="ZZZ")


def test_non_split_adjusted_panel_raises():
    with pytest.raises(ValueError, match="split_adjusted"):
        run(make_daily(mode=AdjustmentMode.RAW))


# --- source and caching -------------------------------------------------------


def test_source_get_equals_direct_wrapper_result():
    source = PanelOutperformanceSource(make_daily(), resolver())
    assert source.get("AAA", LAST) == run().outperformance
    assert source.result("AAA", LAST) == run()


def test_source_passes_horizons_through():
    source = PanelOutperformanceSource(make_daily(), resolver(), horizons=(5, 10))
    assert source.get("AAA", LAST) == run(horizons=(5, 10)).outperformance


def test_source_caches_per_ticker_and_date():
    counting = CountingResolver(resolver())
    source = PanelOutperformanceSource(make_daily(), counting)
    first = source.get("AAA", LAST)
    again = source.get("AAA", LAST)
    assert again is first
    assert counting.calls == 1
    source.get("AAA", DAYS[200])
    assert counting.calls == 2


def test_source_satisfies_outperformance_source_protocol():
    source: OutperformanceSource = PanelOutperformanceSource(make_daily(), resolver())
    assert source.get("AAA", LAST).passed is True


# --- integration with score_panel ---------------------------------------------


CAL = NyseCalendar()


def test_source_feeds_outperformance_input_of_score_panel():
    # Same synthetic snapshot: daily panel on NYSE sessions, weekly panel
    # resampled from it, so both carry the same snapshot hash.
    days = CAL.sessions(date(2022, 12, 1), date(2023, 12, 29))
    n = len(days)
    closes = {
        "AAA": segments(100, 110, 132, n=n, t=n - 1),
        "SPY": segments(100, 100, 110, n=n, t=n - 1),
        "XLK": segments(50, 55, 60.5, n=n, t=n - 1),
        "SMH": segments(20, 20, 23, n=n, t=n - 1),
    }
    daily = make_daily(closes, days=days)
    last = days[-1]
    weekly = resample_weekly(daily, CAL, last)
    source = PanelOutperformanceSource(daily, resolver())
    out = score_candidates_from_panel(
        weekly, daily, last, resolver(),
        outperformance=source, min_weeks=13, max_weeks=14,
    )  # fmt: skip
    aaa = next(e for e in out.tickers if e.ticker == "AAA")
    expected = benchmark_outperformance_from_panel(daily, "AAA", last, resolver())
    assert aaa.inputs is not None
    assert aaa.inputs.outperformance is not None
    assert aaa.inputs.outperformance == expected.outperformance
    assert aaa.inputs.outperformance.passed is True
