"""Tests for the panel wrapper that builds score inputs per base window.

Synthetic data (synthetic=True): every price and volume below is hand-made.
Weekly panels are built by hand as in ``test_best_window_panel.py``, the daily
panel and the benchmark resolver as in ``test_relative_strength_line_panel.py``.

The stock AAA (60 weeks, index 0..59, decision week t = 59) is designed so
every feature can be worked out by hand:

* Weekly bars: ``high = close + 2``, ``low = close - 2`` and every weekly
  close change is at most 2, so every true range is exactly 4 and the weekly
  ATR(14) is exactly 4 from week 14 on. ATR% = 4 / close.
* Weeks 0..46 rise by 0.5 a week to close 52 at week 46 (no swing point
  before 46; week 46 is a swing high, H 54).
* Weeks 47..59 (the 13-week window) zigzag; closes and roles:

      week  47  48  49  50  51  52  53  54  55  56  57  58  59
      close 50  48  46  48  50  49  47  49  50  49  48  49  50
                    T1      P2      T2      P3      T3

  Swing highs P2 (51) and P3 (55), both H 52; swing lows T1 (49, L 44),
  T2 (53, L 45), T3 (57, L 46, confirmed at 59 = t).
* 13-week window 47..59: HH 52, LL 44, depth 8/52 = 0.1538. 14-week window
  46..59: HH 54, LL 44, depth 10/54 = 0.1852. With ``max_depth = 0.16`` only
  the 13-week window is eligible.

SPY (400) and XLK (150) are flat. AAA's sector maps to XLK, its industry has
no ETF.
"""

import datetime as dt
import math
from dataclasses import dataclass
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
from screener.features.benchmark_corrections import (
    BenchmarkCorrectionResult,
    CorrectionResult,
    CorrectionsResult,
)
from screener.features.benchmark_outperformance import (
    BenchmarkComparison,
    OutperformanceResult,
)
from screener.features.benchmark_resolver import BenchmarkResolver
from screener.features.best_window_panel import ScoredWindowRef
from screener.features.score import (
    BASE_STRUCTURE,
    DEFAULT_WEIGHTS,
    GROUPS,
    PRICE_POSITION,
    RELATIVE_STRENGTH,
    RESILIENCE,
    VOLATILITY,
    VOLUME,
    GroupFraction,
    score_candidate,
)
from screener.features.score_panel import (
    PanelWindowScorer,
    score_candidates_from_panel,
)

SYNTHETIC = True
STAMP = pd.Timestamp("2026-01-01", tz="UTC")
FIRST_FRIDAY = date(2023, 1, 6)
N = 60
WINDOW = {"min_weeks": 13, "max_weeks": 14, "max_depth": 0.16}

ZIGZAG = [50, 48, 46, 48, 50, 49, 47, 49, 50, 49, 48, 49, 50]  # weeks 47..59
AAA_CLOSE = [52 - 0.5 * (46 - i) for i in range(47)] + ZIGZAG
# Down runs 47-49, 52-53, 56-57 with declining volume; up weeks 1500.
AAA_VOLUME = [1000.0] * 47 + [
    1200, 1000, 800, 1500, 1500, 1000, 800, 1500, 1500, 1000, 800, 1500, 1500,
]  # fmt: skip


# --- builders -----------------------------------------------------------------


def fridays(n, first=FIRST_FRIDAY):
    return tuple(first + dt.timedelta(weeks=i) for i in range(n))


LAST = fridays(N)[-1]


def weekly(
    closes, volumes=None, n=N, incomplete=(), mode=AdjustmentMode.SPLIT_ADJUSTED
):
    """closes[ticker] = weekly closes; high = close + 2, low = close - 2."""
    tickers = tuple(closes)
    close = np.array([np.asarray(closes[t], dtype=float)[:n] for t in tickers])
    volumes = volumes or {}
    volume = np.array(
        [np.asarray(volumes.get(t, [1000.0] * n), dtype=float)[:n] for t in tickers]
    )
    ends = fridays(close.shape[1])
    complete = np.ones(close.shape, dtype=bool)
    for ticker, week in incomplete:
        complete[tickers.index(ticker), week] = False
    return WeeklyPanel(
        tickers=tickers,
        weeks=tuple(IsoWeek(*e.isocalendar()[:2]) for e in ends),
        week_end=ends,
        open=close.copy(), high=close + 2.0, low=close - 2.0, close=close,
        volume=volume,
        complete=complete,
        mode=mode,
        snapshot_id="snap",
        snapshot_hash="hash",
    )  # fmt: skip


def default_weekly(**kw):
    closes = {"AAA": AAA_CLOSE, "SPY": [400.0] * N, "XLK": [150.0] * N}
    closes.update(kw.pop("extra", {}))
    return weekly(closes, {"AAA": AAA_VOLUME}, **kw)


# Daily sessions of the last week (Mon..Fri) plus the next Monday and Tuesday.
DAYS = tuple(LAST - dt.timedelta(days=4 - i) for i in range(5)) + (
    LAST + dt.timedelta(days=3),
    LAST + dt.timedelta(days=4),
)


def daily(closes=None, days=DAYS, mode=AdjustmentMode.SPLIT_ADJUSTED, snap="hash"):
    """closes[ticker] = daily closes on ``days``; o = h = l = c."""
    closes = closes or {
        "AAA": [49.0, 49.5, 49.8, 49.9, 50.0, 80.0, 90.0],
        "SPY": [400.0] * len(days),
        "XLK": [150.0] * len(days),
    }
    tickers = tuple(closes)
    c = np.array([np.asarray(closes[t], dtype=float)[: len(days)] for t in tickers])
    return Panel(
        tickers=tickers,
        dates=tuple(days),
        open=c.copy(), high=c.copy(), low=c.copy(), close=c,
        volume=np.full(c.shape, 1000.0),
        quality=np.full(c.shape, VALID, dtype=np.int8),
        mode=mode,
        snapshot_id="snap",
        snapshot_hash=snap,
    )  # fmt: skip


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


def outperformance_result():
    """SPY and sector margins 5% (6m) and 10% (12m); industry unavailable."""
    horizons = (126, 252)
    benchmarks = {
        name: BenchmarkComparison(name, "ok", True, {}, {126: 0.05, 252: 0.10}, {})
        for name in ("spy", "sector")
    }
    benchmarks["industry"] = BenchmarkComparison(
        "industry", "unavailable", False, {}, {126: None, 252: None}, {}
    )
    return OutperformanceResult(horizons, True, {}, benchmarks, {}, True)


def corrections_result():
    """SPY and sector each tested twice: one passed, one failed."""
    items = (
        CorrectionResult(10, 14, "tested", 0.10, 0.05, True),
        CorrectionResult(30, 34, "tested", 0.10, 0.12, False),
    )
    benchmarks = {
        name: BenchmarkCorrectionResult(name, "tested", True, items, False)
        for name in ("spy", "sector")
    }
    return CorrectionsResult(benchmarks, True, False)


OUT = outperformance_result()
CORR = corrections_result()


@dataclass
class FakeSource:
    """Returns ``value`` for AAA, ``None`` otherwise; records calls."""

    value: object

    def __post_init__(self):
        self.calls = []

    def get(self, ticker, decision_date):
        self.calls.append((ticker, decision_date))
        return self.value if ticker == "AAA" else None


def run(weekly_panel=None, daily_panel=None, on=LAST, **kw):
    params = {**WINDOW, **kw}
    return score_candidates_from_panel(
        weekly_panel or default_weekly(),
        daily_panel or daily(),
        on,
        resolver(),
        **params,
    )


def entry(result, ticker):
    return next(e for e in result.tickers if e.ticker == ticker)


def ref(start, duration, hh, ll):
    return ScoredWindowRef(duration, start, hh, ll, (hh - ll) / hh)


W13 = ref(47, 13, 52.0, 44.0)
W14 = ref(46, 14, 54.0, 44.0)


# --- hand-computed example --------------------------------------------------------


def test_hand_computed_example_chooses_13_weeks_and_matches_every_group():
    out = run(outperformance=FakeSource(OUT), corrections=FakeSource(CORR))
    aaa = entry(out, "AAA")

    # Window: 14 weeks is too deep for max_depth 0.16, so 13 weeks is chosen.
    assert aaa.window == W13
    assert aaa.window.depth == pytest.approx(8 / 52)

    points = aaa.result.points
    assert set(points) == set(GROUPS)
    assert aaa.result.no_input == ()
    assert aaa.result.industry_absent is True

    # Relative strength (30): outperformance per benchmark mean(5%/10%, 10%/10%)
    # = 0.75 for SPY and sector -> 0.75. RS line vs flat SPY and XLK: ratio max
    # over 52 weeks at week 46 (52), distance 1 - 50/52 = 0.038 <= 0.05 (pass
    # and bonus), slope over 13 weeks > 0 -> 1.0. 30 * (0.5*0.75 + 0.5*1.0).
    assert points[RELATIVE_STRENGTH] == pytest.approx(26.25)

    # Base structure (25): depth ramp (0.25 - 8/52) / 0.15 = (5/52) / 0.15;
    # lows 44, 45, 46 rising -> share 1, slope > 0 -> 1.0; resistance two
    # touches at 52 (span 0 <= ATR 4), minimum but not plus -> 0.6.
    depth_fraction = (5 / 52) / 0.15
    base = 0.28 * depth_fraction + 0.32 * 1.0 + 0.40 * 0.6
    assert points[BASE_STRUCTURE] == pytest.approx(25 * base)

    # Price position (15): daily close 50, (50 - 44) / (52 - 44) = 0.75 ->
    # ramp (0.75 - 0.5) / 0.5 = 0.5; distance (52 - 50) / 52 = 0.038 <= 0.05
    # -> near. 15 * (2/3 * 0.5 + 1/3) = 10.
    assert points[PRICE_POSITION] == pytest.approx(10.0)

    # Volume (15): capped volumes = volumes (median 1200, cap 3600), baseline
    # 15600 / 13 = 1200. up_rel 1500/1200 = 1.25, down_rel 6600/7/1200 = 0.786,
    # ratio 1.59 >= 1.5 -> 1. Three down runs all declining -> 1. Pullback rel
    # 0.786 <= 0.8 -> 1. 15 * (0.4 + 1/3 + 4/15) = 15.
    assert points[VOLUME] == pytest.approx(15.0)

    # Volatility (10): ATR% = 4/close; first third weeks 47..50 (50, 48, 46,
    # 48), last third 56..59 (49, 48, 49, 50). ratio = mean(last)/mean(first)
    # ~ 0.979 -> ramp (1 - ratio) / 0.4. Only 2 pullbacks (P2->T2, P3->T3):
    # insufficient -> 0.
    ratio = (1 / 49 + 1 / 48 + 1 / 49 + 1 / 50) / (1 / 50 + 1 / 48 + 1 / 46 + 1 / 48)
    assert points[VOLATILITY] == pytest.approx(10 * 0.6 * (1 - ratio) / 0.4)

    # Resilience (5): SPY and sector each 1 of 2 passed -> 0.5.
    assert points[RESILIENCE] == pytest.approx(2.5)

    assert aaa.result.total == pytest.approx(
        26.25 + 25 * base + 10.0 + 15.0 + 10 * 0.6 * (1 - ratio) / 0.4 + 2.5
    )


def test_hand_computed_example_feature_values():
    inputs = entry(run(), "AAA").inputs
    assert inputs.base_depth == pytest.approx(8 / 52)
    assert inputs.resistance.level == 52.0
    assert inputs.resistance.touches == 2
    assert (inputs.rising_lows.n_lows, inputs.rising_lows.positive_share) == (3, 1.0)
    assert inputs.pullback.status == "insufficient"
    assert inputs.pullback.depths == pytest.approx((7 / 52, 6 / 52))
    assert inputs.price_position.position == pytest.approx(0.75)
    assert inputs.volume.baseline == pytest.approx(1200.0)
    assert inputs.volatility.n == 4
    assert inputs.volatility.first_mean == pytest.approx(
        (4 / 50 + 4 / 48 + 4 / 46 + 4 / 48) / 4
    )
    assert {n: c.status for n, c in inputs.rs_line.benchmarks.items()} == {
        "spy": "ok", "sector": "ok", "industry": "unavailable",
    }  # fmt: skip


# --- window scoring class -----------------------------------------------------------


def scorer(**kw):
    return PanelWindowScorer(default_weekly(), daily(), resolver(), **kw)


def test_scorer_score_is_score_candidate_total_of_its_inputs():
    s = scorer(outperformance=FakeSource(OUT), corrections=FakeSource(CORR))
    inputs = s.inputs("AAA", LAST, W13)
    assert s.score("AAA", LAST, W13) == score_candidate(inputs).total


def test_scorer_uses_injected_weights_and_scorers():
    class Half:
        name = BASE_STRUCTURE

        def score(self, inputs):
            return GroupFraction(0.5, True)

    s = scorer(weights={BASE_STRUCTURE: 40.0}, scorers=(Half(),))
    assert s.score("AAA", LAST, W13) == 20.0


def test_scorer_features_computed_once_per_decision_date():
    s = scorer()
    first = s.features(LAST)
    s.score("AAA", LAST, W13)
    s.score("AAA", LAST, W14)
    assert s.features(LAST) is first
    assert first.n_weeks == N
    assert first.atr[0] == 4.0


def test_scorer_result_does_not_depend_on_window_order():
    a, b = scorer(), scorer()
    forward = [a.score("AAA", LAST, w) for w in (W13, W14)]
    backward = [b.score("AAA", LAST, w) for w in (W14, W13)][::-1]
    assert forward == backward
    assert forward[0] != forward[1]


def test_default_sources_give_none_and_resilience_without_input():
    inputs = scorer().inputs("AAA", LAST, W13)
    assert inputs.outperformance is None
    assert inputs.corrections is None
    result = score_candidate(inputs)
    assert result.no_input == (RESILIENCE,)
    assert result.redistributed == ()
    assert result.weights[RESILIENCE] == DEFAULT_WEIGHTS[RESILIENCE] == 5.0
    # RS line only: 30 * (0.5 * 0 + 0.5 * 1.0) = 15.
    assert result.points[RELATIVE_STRENGTH] == pytest.approx(15.0)


def test_fake_sources_reach_score_inputs_unchanged():
    out_src, corr_src = FakeSource(OUT), FakeSource(CORR)
    inputs = scorer(outperformance=out_src, corrections=corr_src).inputs(
        "AAA", LAST, W13
    )
    assert inputs.outperformance is OUT
    assert inputs.corrections is CORR
    assert out_src.calls == corr_src.calls == [("AAA", LAST)]


def test_nan_daily_close_on_decision_date_is_not_replaced_by_earlier_day():
    closes = {
        "AAA": [49.0, 49.5, 49.8, 49.9, math.nan, 80.0, 90.0],
        "SPY": [400.0] * 7,
        "XLK": [150.0] * 7,
    }
    s = PanelWindowScorer(default_weekly(), daily(closes), resolver())
    inputs = s.inputs("AAA", LAST, W13)
    assert inputs.price_position.status == "invalid"
    assert inputs.price_position.position is None
    assert PRICE_POSITION in score_candidate(inputs).no_input


def test_daily_close_is_last_session_on_or_before_decision_date():
    # Decision date Saturday after LAST: Friday's close 50 is used, not Monday.
    s = scorer()
    saturday = LAST + dt.timedelta(days=1)
    assert s.features(saturday).daily_close[0] == 50.0


# --- panel entry point ---------------------------------------------------------------


def test_entries_follow_panel_order_and_total_matches_selection_score():
    out = run(outperformance=FakeSource(OUT), corrections=FakeSource(CORR))
    assert tuple(e.ticker for e in out.tickers) == ("AAA", "SPY", "XLK")
    assert out.best.tickers == ("AAA", "SPY", "XLK")
    for row, e in enumerate(out.tickers):
        col = out.best.best.column_idx[row]
        assert e.result.total == pytest.approx(out.best.scores[row, col])
        assert e.window.duration_weeks == out.best.windows.lengths[col]


def test_ticker_without_eligible_window_gets_none_and_no_made_up_score():
    # Closes alternate 60/100: HH 102, LL 58, depth 44/102 = 0.43 everywhere.
    deep = [100.0 if i % 2 else 60.0 for i in range(N)]
    panel = default_weekly(extra={"BBB": deep})
    d = daily(
        {"AAA": [50.0] * 7, "SPY": [400.0] * 7, "XLK": [150.0] * 7, "BBB": [80.0] * 7}
    )
    out = run(panel, d)
    bbb = entry(out, "BBB")
    assert (bbb.window, bbb.inputs, bbb.result) == (None, None, None)
    assert np.isnan(out.best.scores[3]).all()
    assert entry(out, "AAA").window == W13


def test_too_short_history_gives_none():
    out = run(default_weekly(n=12), daily())
    assert all(
        (e.window, e.inputs, e.result) == (None, None, None) for e in out.tickers
    )


def test_decision_date_before_first_completed_week_gives_none():
    out = run(on=FIRST_FRIDAY - dt.timedelta(days=1))
    assert out.best.decision_week is None
    assert all(
        (e.window, e.inputs, e.result) == (None, None, None) for e in out.tickers
    )


def test_equal_window_scores_choose_shortest_window_adr013():
    class Constant:
        name = BASE_STRUCTURE

        def score(self, inputs):
            return GroupFraction(0.5, True)

    out = run(max_depth=0.25, max_weeks=15, scorers=(Constant(),))
    row = out.best.tickers.index("AAA")
    # All three windows (13, 14, 15) eligible and score 0.5 * 25 = 12.5.
    np.testing.assert_array_equal(out.best.scores[row], [12.5, 12.5, 12.5])
    assert entry(out, "AAA").window.duration_weeks == 13


def test_appending_later_weeks_and_sessions_gives_identical_result():
    base = run(outperformance=FakeSource(OUT), corrections=FakeSource(CORR))
    longer_close = AAA_CLOSE + [60.0, 70.0, 80.0, 90.0]
    longer = weekly(
        {"AAA": longer_close, "SPY": [400.0] * 64, "XLK": [150.0] * 64},
        {"AAA": AAA_VOLUME + [9000.0] * 4},
        n=64,
    )
    more_days = DAYS + tuple(LAST + dt.timedelta(days=d) for d in (5, 6, 7))
    later_daily = daily(
        {"AAA": [49.0, 49.5, 49.8, 49.9, 50.0, 80.0, 90.0, 95.0, 99.0, 1.0],
         "SPY": [400.0] * 10, "XLK": [150.0] * 10},
        days=more_days,
    )  # fmt: skip
    later = run(
        longer, later_daily,
        outperformance=FakeSource(OUT), corrections=FakeSource(CORR),
    )  # fmt: skip
    np.testing.assert_array_equal(base.best.scores, later.best.scores)
    for a, b in zip(base.tickers, later.tickers, strict=True):
        assert a.window == b.window
        assert repr(a.inputs) == repr(b.inputs)
        assert dict(a.result.points) == dict(b.result.points)


def test_incomplete_week_inside_window_makes_it_ineligible():
    # Week 50 is inside every window of 13+ weeks: nothing eligible, no filling.
    out = run(default_weekly(incomplete=[("AAA", 50)]))
    aaa = entry(out, "AAA")
    assert (aaa.window, aaa.inputs, aaa.result) == (None, None, None)


def test_incomplete_week_before_window_is_not_filled_and_features_report_it():
    # Week 46 incomplete: the 14-week window is invalid, the 13-week window is
    # chosen. TR 46 and 47 are NaN, only 12 valid TRs remain -> ATR at t is NaN;
    # volume needs close 46 -> invalid; RS line needs 52 closes -> stock invalid.
    out = run(default_weekly(incomplete=[("AAA", 46)]))
    aaa = entry(out, "AAA")
    assert aaa.window == W13
    assert out.best.windows.valid[0].tolist() == [True, False]
    inputs = aaa.inputs
    assert inputs.resistance.level is None
    assert inputs.rising_lows.passed is False
    assert inputs.rising_lows.enough_lows is False
    assert inputs.volatility.status == "invalid"
    assert inputs.volume.status == "invalid"
    assert inputs.rs_line.stock_valid is False
    assert set(aaa.result.no_input) >= {RELATIVE_STRENGTH, VOLUME, VOLATILITY}


# --- caller errors -------------------------------------------------------------------


@pytest.mark.parametrize("which", ["weekly", "daily"])
def test_non_split_adjusted_mode_raises(which):
    raw = AdjustmentMode.RAW
    w = default_weekly(mode=raw) if which == "weekly" else default_weekly()
    d = daily(mode=raw) if which == "daily" else daily()
    with pytest.raises(ValueError, match="split_adjusted"):
        run(w, d)


def test_different_snapshot_hash_raises():
    with pytest.raises(ValueError, match="different snapshots"):
        run(default_weekly(), daily(snap="other"))


def test_weekly_ticker_missing_from_daily_panel_raises():
    d = daily({"AAA": [50.0] * 7, "SPY": [400.0] * 7})
    with pytest.raises(ValueError, match="XLK"):
        run(default_weekly(), d)


def test_scorer_class_validates_panels_too():
    with pytest.raises(ValueError, match="different snapshots"):
        PanelWindowScorer(default_weekly(), daily(snap="other"), resolver())
