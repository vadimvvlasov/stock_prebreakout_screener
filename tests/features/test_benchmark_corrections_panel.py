"""Tests for the benchmark corrections wrapper that reads a WeeklyPanel.

Synthetic data (synthetic=True): every price below is hand-made.

Panel: 14 weeks (index 0..13), decision week t = 13 on the last Friday.
Weekly bars have ``high = close + 1`` and ``low = close - 1``, so swing points
follow the closes.

SPY closes (one correction):

    week   0    1    2    3    4    5    6    7    8    9   10   11   12   13
    close 100  101  102  110  105  100   98   95   97   99  100  101  102  103
                        peak                trough

* Swing high at week 3 (H 111), confirmed at week 5. No other swing high.
* Swing low at week 7 (L 94), confirmed at week 9. No other swing low.
* Correction start: first week with close <= 110 * (1 - 0.075) = 101.75 once
  the peak is known (week >= 5): week 5 (close 100, 9.09% down).
* Trough = first swing low at or after week 5 = week 7.
* SPY drawdown = 1 - 95 / 110 = 15 / 110 = 0.13636.
* In the 52-week window at t when ``trough + 2 <= t``, i.e. from t = 9 on.
  Before that (t = 7, 8) the correction is ``ongoing``.

AAA closes are 50 every week except 48 at week 7, so AAA drawdown in that
correction = 1 - 48 / 50 = 0.04 <= 0.8 * 0.13636 = 0.1091 -> passed.

XLK (sector) and SMH (industry) are flat: no swing points, ``not_testable``.
"""

import datetime as dt
from datetime import date

import numpy as np
import pandas as pd
import pytest

from screener.calendars.protocol import IsoWeek
from screener.data.classification import COLUMNS as CLASS_COLUMNS
from screener.data.classification import ClassificationLookup
from screener.data.gics_etf_mapping import COLUMNS as MAP_COLUMNS
from screener.data.gics_etf_mapping import EtfLookup
from screener.data.panel_loader import VALID, Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode
from screener.features.benchmark_corrections import CorrectionResult
from screener.features.benchmark_corrections_panel import (
    PanelCorrectionsSource,
    benchmark_corrections_from_panel,
)
from screener.features.benchmark_resolver import (
    BenchmarkResolution,
    BenchmarkResolver,
    ReasonSource,
    ResolvedBenchmark,
)
from screener.features.relative_strength_line_panel import NOT_IN_PANEL
from screener.features.score import RESILIENCE
from screener.features.score_panel import score_candidates_from_panel
from screener.features.swing_points import detect_swing_points

SYNTHETIC = True
STAMP = pd.Timestamp("2026-01-01", tz="UTC")
FIRST_FRIDAY = date(2023, 1, 6)
N = 14

SPY_CLOSE = [100, 101, 102, 110, 105, 100, 98, 95, 97, 99, 100, 101, 102, 103]
AAA_CLOSE = [50.0] * 7 + [48.0] + [50.0] * 6
FLAT = [200.0] * N
SPY_DD = 15 / 110  # 1 - 95 / 110
AAA_DD = 2 / 50  # 1 - 48 / 50


# --- builders -----------------------------------------------------------------


def fridays(n, first=FIRST_FRIDAY):
    return tuple(first + dt.timedelta(weeks=i) for i in range(n))


FRIDAYS = fridays(N)
LAST = FRIDAYS[-1]


def weekly(closes=None, incomplete=(), mode=AdjustmentMode.SPLIT_ADJUSTED):
    """closes[ticker] = weekly closes; high = close + 1, low = close - 1."""
    closes = closes or default_closes()
    tickers = tuple(closes)
    close = np.array([np.asarray(closes[t], dtype=float) for t in tickers])
    ends = fridays(close.shape[1])
    complete = np.ones(close.shape, dtype=bool)
    for ticker, week in incomplete:
        complete[tickers.index(ticker), week] = False
    return WeeklyPanel(
        tickers=tickers,
        weeks=tuple(IsoWeek(*e.isocalendar()[:2]) for e in ends),
        week_end=ends,
        open=close.copy(), high=close + 1.0, low=close - 1.0, close=close,
        volume=np.full(close.shape, 1000.0),
        complete=complete,
        mode=mode,
        snapshot_id="snap",
        snapshot_hash="hash",
    )  # fmt: skip


def default_closes(**overrides):
    closes = {"AAA": AAA_CLOSE, "SPY": SPY_CLOSE, "XLK": FLAT, "SMH": FLAT}
    closes.update(overrides)
    return {k: v for k, v in closes.items() if v is not None}


def resolver(industry="Semiconductors", class_from=date(2000, 1, 1), spy="SPY"):
    classes = pd.DataFrame(
        [(t, "Information Technology", industry, class_from, None, False,
          "test", "v1", STAMP) for t in ("AAA", "BBB")],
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


class CountingResolver:
    """Wraps a real resolver and counts calls."""

    def __init__(self, inner):
        self.inner = inner
        self.calls = 0

    def resolve(self, ticker, on):
        self.calls += 1
        return self.inner.resolve(ticker, on)


def run(panel=None, on=LAST, res=None, ticker="AAA", **kw):
    return benchmark_corrections_from_panel(
        panel or weekly(), ticker, on, res or resolver(), **kw
    )


# --- hand-computed example ----------------------------------------------------


def test_hand_computed_spy_correction_tested_and_passed():
    out = run()
    spy = out.corrections.benchmarks["spy"]
    assert spy.status == "tested"
    assert spy.corrections == (
        CorrectionResult(
            3, 7, "tested", pytest.approx(SPY_DD), pytest.approx(AAA_DD), True
        ),
    )
    assert out.corrections.benchmarks["sector"].status == "not_testable"
    assert out.corrections.benchmarks["industry"].status == "not_testable"
    assert out.corrections.testable is True
    assert out.corrections.passed is True
    assert out.decision_week == weekly().weeks[13]


def test_stock_drawdown_above_ratio_fails():
    # AAA trough 40: drawdown 1 - 40 / 50 = 0.2 > 0.8 * 0.13636 = 0.1091.
    closes = default_closes(AAA=[50.0] * 7 + [40.0] + [50.0] * 6)
    out = run(weekly(closes))
    assert out.corrections.benchmarks["spy"].corrections[0].stock_drawdown == (
        pytest.approx(0.2)
    )
    assert out.corrections.passed is False


# --- resolution ---------------------------------------------------------------


def test_sector_and_industry_etfs_come_from_the_resolver():
    # XLK2 copies SPY (one correction), SMH2 is flat; XLK and SMH stay flat.
    closes = default_closes(XLK2=SPY_CLOSE, SMH2=FLAT)
    fake = FakeResolver({"spy": "SPY", "sector": "XLK2", "industry": "SMH2"})
    out = run(weekly(closes), res=fake)
    assert fake.calls == [("AAA", LAST)]
    assert {n: b.etf_ticker for n, b in out.benchmarks.items()} == {
        "spy": "SPY", "sector": "XLK2", "industry": "SMH2",
    }  # fmt: skip
    # Sector tested on XLK2's correction (XLK would be not_testable).
    assert out.corrections.benchmarks["sector"].status == "tested"
    assert out.corrections.benchmarks["industry"].status == "not_testable"


def test_spy_comes_from_resolver_fixed_ticker():
    # IVV has the correction, SPY is flat: resolver built with spy_ticker="IVV".
    closes = default_closes(SPY=FLAT, IVV=SPY_CLOSE)
    out = run(weekly(closes), res=resolver(spy="IVV"))
    assert out.benchmarks["spy"].etf_ticker == "IVV"
    assert out.corrections.benchmarks["spy"].status == "tested"


@pytest.mark.parametrize(
    ("missing", "name", "passed"),
    [("SMH", "industry", True), ("XLK", "sector", False), ("SPY", "spy", False)],
)
def test_resolved_etf_not_in_panel_is_unavailable_with_panel_reason(
    missing, name, passed
):
    out = run(weekly(default_closes(**{missing: None})))
    bench = out.benchmarks[name]
    assert bench.etf_ticker == missing
    assert bench.reason == NOT_IN_PANEL
    assert bench.reason_source is ReasonSource.PANEL
    assert out.corrections.benchmarks[name].status == "unavailable"
    # Industry is optional (ADR-012); SPY and sector are mandatory.
    assert out.corrections.passed is passed


def test_industry_without_etf_keeps_resolver_reason_and_stock_passes():
    out = run(res=resolver(industry="Software"))
    assert out.benchmarks["industry"].etf_ticker is None
    assert out.benchmarks["industry"].reason == "no_industry_etf"
    assert out.benchmarks["industry"].reason_source is ReasonSource.MAPPING
    assert out.corrections.benchmarks["industry"].status == "unavailable"
    assert out.corrections.passed is True


def test_no_classification_makes_sector_unavailable_and_fails():
    # Classification starts after the decision date.
    out = run(res=resolver(class_from=LAST + dt.timedelta(days=1)))
    for name in ("sector", "industry"):
        assert out.benchmarks[name].etf_ticker is None
        assert out.benchmarks[name].reason_source is ReasonSource.CLASSIFICATION
        assert out.benchmarks[name].reason is not None
        assert out.corrections.benchmarks[name].status == "unavailable"
    assert out.corrections.benchmarks["spy"].status == "tested"
    assert out.corrections.passed is False


# --- no look-ahead ------------------------------------------------------------


def truncated(n):
    return weekly({k: v[:n] for k, v in default_closes().items()})


@pytest.mark.parametrize("t", [5, 8, 9, 13])
def test_extra_later_weeks_do_not_change_result(t):
    assert run(on=FRIDAYS[t]) == run(truncated(t + 1), on=FRIDAYS[t])


def test_later_weeks_confirming_trough_do_not_end_correction_early():
    # At t = 8 the week-7 low is confirmed only at week 9: the correction is
    # still ongoing although the full panel holds the confirming week.
    out = run(on=FRIDAYS[8])
    spy = out.corrections.benchmarks["spy"]
    assert spy.corrections == (CorrectionResult(3, None, "ongoing", None, None, False),)
    assert spy.status == "not_testable"
    assert out.corrections.testable is False


def test_week_in_progress_on_decision_date_is_not_used():
    # Thursday before week 9's Friday: week 9 is in progress, t = 8.
    thursday = FRIDAYS[9] - dt.timedelta(days=1)
    out = run(on=thursday)
    assert out.decision_week == weekly().weeks[8]
    assert out.corrections == run(on=FRIDAYS[8]).corrections


# --- incomplete weeks ---------------------------------------------------------


def test_stock_incomplete_trough_week_makes_correction_invalid():
    out = run(weekly(incomplete=[("AAA", 7)]))
    spy = out.corrections.benchmarks["spy"]
    assert spy.status == "invalid"
    assert spy.corrections[0].status == "invalid"
    assert spy.corrections[0].stock_drawdown is None
    assert spy.corrections[0].benchmark_drawdown == pytest.approx(SPY_DD)
    assert out.corrections.passed is False


def test_etf_incomplete_week_is_nan_not_filled():
    # SPY week 7 incomplete: no swing low at 7 (NaN low) and none later
    # (rising), so the correction stays ongoing instead of using a filled bar.
    out = run(weekly(incomplete=[("SPY", 7)]))
    spy = out.corrections.benchmarks["spy"]
    assert spy.corrections == (CorrectionResult(3, None, "ongoing", None, None, False),)


# --- edge cases ---------------------------------------------------------------


def test_decision_before_first_week_gives_none():
    on = FRIDAYS[0] - dt.timedelta(days=1)
    out = run(on=on)
    assert out.corrections is None
    assert out.decision_week is None
    assert PanelCorrectionsSource(weekly(), resolver()).get("AAA", on) is None


def test_stock_not_in_panel_raises():
    with pytest.raises(ValueError, match="not in the weekly panel"):
        run(ticker="ZZZ")


def test_non_split_adjusted_panel_raises():
    with pytest.raises(ValueError, match="split_adjusted"):
        run(weekly(mode=AdjustmentMode.RAW))


# --- parameters ---------------------------------------------------------------


def test_threshold_is_passed_through():
    # SPY's max drawdown from the peak is 13.6% < 15%: no correction starts.
    out = run(threshold=0.15)
    assert out.corrections.benchmarks["spy"].corrections == ()
    assert out.corrections.benchmarks["spy"].status == "not_testable"


def test_ratio_is_passed_through():
    # ratio 0.2: limit 0.2 * 0.13636 = 0.0273 < AAA drawdown 0.04 -> fails.
    out = run(ratio=0.2)
    assert out.corrections.benchmarks["spy"].corrections[0].passed is False
    assert out.corrections.passed is False


def test_lookback_weeks_is_passed_through():
    # Lookback 4 at t = 13: window needs trough + 2 > 9; trough 7 -> excluded.
    out = run(lookback_weeks=4)
    assert out.corrections.benchmarks["spy"].corrections == ()


def test_source_passes_parameters_through():
    source = PanelCorrectionsSource(weekly(), resolver(), threshold=0.15)
    assert source.get("AAA", LAST) == run(threshold=0.15).corrections


# --- source and caching -------------------------------------------------------


def test_source_get_equals_direct_wrapper_result():
    source = PanelCorrectionsSource(weekly(), resolver())
    assert source.get("AAA", LAST) == run().corrections
    assert source.result("AAA", LAST) == run()


def test_source_caches_results_and_benchmark_swings():
    closes = default_closes(BBB=AAA_CLOSE)
    counting = CountingResolver(resolver())
    detected = []

    def detector(high, low):
        detected.append(high.shape)
        return detect_swing_points(high, low)

    source = PanelCorrectionsSource(weekly(closes), counting, swing_detector=detector)
    first = source.get("AAA", LAST)
    again = source.get("AAA", LAST)
    other = source.get("BBB", LAST)
    assert again is first
    assert other == first  # same closes, same benchmarks
    # One resolve per (ticker, date); swings once per ETF (SPY, XLK, SMH),
    # each on a single-row cut of 14 weeks.
    assert counting.calls == 2
    assert detected == [(1, N)] * 3
    source.get("AAA", FRIDAYS[10])
    assert counting.calls == 3
    assert detected[3:] == [(1, 11)] * 3


# --- integration with score_panel ---------------------------------------------


def daily(panel):
    c = panel.close[:, -1:].copy()
    return Panel(
        tickers=panel.tickers,
        dates=(LAST,),
        open=c.copy(), high=c.copy(), low=c.copy(), close=c,
        volume=np.full(c.shape, 1000.0),
        quality=np.full(c.shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="snap",
        snapshot_hash="hash",
    )  # fmt: skip


def test_source_feeds_resilience_input_of_score_panel():
    panel = weekly()
    source = PanelCorrectionsSource(panel, resolver())
    out = score_candidates_from_panel(
        panel, daily(panel), LAST, resolver(),
        corrections=source, min_weeks=13, max_weeks=14,
    )  # fmt: skip
    aaa = next(e for e in out.tickers if e.ticker == "AAA")
    expected = run().corrections
    assert aaa.inputs.corrections is not None
    assert aaa.inputs.corrections == expected
    # One tested SPY correction, passed -> full resilience points (ADR-015).
    assert RESILIENCE not in aaa.result.no_input
    assert aaa.result.points[RESILIENCE] == pytest.approx(
        aaa.result.weights[RESILIENCE]
    )
