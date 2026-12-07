"""Tests for the per-day candidate score on the boundary week (#188, ADR-019).

Synthetic data (synthetic=True). Two set-ups:

* ``tests/state_panels.py``: task 5 generator closes on NYSE sessions
  2024-04-01 .. 07-26 (weeks 0..16, day index ``day``). AAA breakout closes:
  100 up to Mon 07-15 (103), Tue 07-16 .. Thu 105, Fri 07-19 108, then 100.
  BBB is flat 100. The weekly scores come from ``ScenarioSource`` below (an
  injected fake of the protocols), whose week rule is:

      weeks 0..14 (week_end <= Fri 07-12): resistance 104, HH 105 + 0.1 w,
                                           LL 80, duration 10 + w
      weeks 15, 16 (week_end Fri 07-19, 07-26): resistance 110, HH 112,
                                           LL 85, duration 12

  AAA: first close above 104 is Tue 07-16 (105), which carries week 14
  (week_end Fri 07-12) -> frozen on week 14 = (104, 106.4, 80, 24). From
  Mon 07-22 on the live week is 15, a different window and level.
* ``tests/features/test_base_freeze_panel.py`` 2023 panel with the real
  ``ScoredWeekSource`` (one 7-week window length): week 26 has resistance 51
  and window start 20, week 27 has no resistance and window start 21.
"""

import dataclasses
from collections.abc import Mapping
from datetime import date

import numpy as np
import pytest

from screener.domain.enums import AdjustmentMode
from screener.features.base_freeze_panel import (
    frozen_boundaries_from_panel,
    snapshot_from_scores,
)
from screener.features.base_windows import UNAVAILABLE
from screener.features.best_window_panel import ScoredWindowRef
from screener.features.price_position import PricePositionResult
from screener.features.resistance import Resistance
from screener.features.score import (
    PRICE_POSITION,
    PricePositionScorer,
    ScoreInputs,
    score_candidate,
)
from screener.features.score_panel import PanelScores, TickerScore
from screener.filters.candidate_score_panel import candidate_scores_from_panel
from screener.filters.mandatory_panel import MandatoryInputsBuilder, ScoredWeekSource
from tests.features.test_base_freeze_panel import (
    DAYS_2023,
    SCORED_WINDOW,
    daily_2023,
    resolver,
)
from tests.features.test_base_freeze_panel import cut as cut_2023
from tests.features.test_score import pullback, vol_contraction, volume
from tests.filters.test_mandatory import corrections, lows, outperformance, rs_line
from tests.state_panels import (
    DAYS,
    FakeWeekSource,
    breakout_closes,
    cut,
    day,
    flat_closes,
    no_window_checks,
    panels,
    passing_checks,
)

SYNTHETIC = True
FREEZE_DAY = date(2024, 7, 16)  # AAA: first close 105 > 104
WINDOW_FIELDS = (
    "rs_line",
    "resistance",
    "base_depth",
    "rising_lows",
    "volume",
    "volatility",
    "pullback",
)
OUT_FIELDS = ("boundary_week_idx", "frozen", "window", "inputs", "results",
              "total", "resistance", "highest_high", "lowest_low",
              "duration_weeks")  # fmt: skip


def week_of(on: date) -> int:
    """Week index of a 2024 state-panel date (week 0 starts Mon 04-01)."""
    return (on - date(2024, 4, 1)).days // 7


def drift_rule(ticker, w):
    """Module docstring rule: (resistance, HH, LL, duration) of week ``w``."""
    if w <= 14:
        return 104.0, 105.0 + 0.1 * w, 80.0, 10 + w
    return 110.0, 112.0, 85.0, 12


def weekly_inputs(level, hh, ll, depth):
    """Fresh objects for every field; the weekly day-dependent ones must be replaced."""
    return ScoreInputs(
        outperformance=outperformance(passed=False),
        rs_line=rs_line(),
        resistance=Resistance(level=level, touches=3, meets_minimum=True),
        base_depth=depth,
        rising_lows=lows(),
        price_position=PricePositionResult("ok", 0.0, False, None, False, False),
        volume=volume(),
        volatility=vol_contraction(),
        pullback=pullback(),
        corrections=corrections(passed=False),
    )


class ScenarioSource:
    """Snapshot, window checks and scores from ``rule(ticker, w)``.

    ``rule`` returns (resistance, HH, LL, duration), ``None`` for no window,
    or ``"no inputs"`` for a window without inputs. Each ``TickerScore`` is
    built once per (ticker, week), so tests can compare object identity.
    Only ``scores`` calls are recorded.
    """

    def __init__(self, tickers, rule=drift_rule):
        self.tickers = tuple(tickers)
        self.rule = rule
        self.built: dict[tuple[str, int], TickerScore] = {}
        self.scores_calls: list[date] = []

    def ticker_score(self, ticker, w) -> TickerScore:
        if (ticker, w) not in self.built:
            values = self.rule(ticker, w)
            if values is None:
                score = TickerScore(ticker, None, None, None)
            elif values == "no inputs":
                score = TickerScore(
                    ticker, ScoredWindowRef(10, 0, 105.0, 80.0, 0.2), None, None
                )
            else:
                level, hh, ll, dur = values
                window = ScoredWindowRef(dur, w, hh, ll, 1.0 - ll / hh)
                inputs = weekly_inputs(level, hh, ll, window.depth)
                score = TickerScore(ticker, window, inputs, score_candidate(inputs))
            self.built[(ticker, w)] = score
        return self.built[(ticker, w)]

    def _scores(self, on):
        w = week_of(on)
        return PanelScores(None, tuple(self.ticker_score(t, w) for t in self.tickers))

    def scores(self, decision_date):
        self.scores_calls.append(decision_date)
        return self._scores(decision_date)

    def snapshot(self, decision_date):
        return snapshot_from_scores(self._scores(decision_date))

    def window_checks(self, decision_date):
        w = week_of(decision_date)
        checks = []
        for ticker in self.tickers:
            values = self.rule(ticker, w)
            if isinstance(values, tuple):
                checks.append(passing_checks(values[0]))
            else:
                checks.append(no_window_checks())
        return tuple(checks)


class KeyedOutperformance:
    """``OutperformanceSource``: one fresh result object per (ticker, date)."""

    def __init__(self):
        self.returned = {}
        self.calls = []

    def get(self, ticker, decision_date):
        self.calls.append((ticker, decision_date))
        key = (ticker, decision_date)
        if key not in self.returned:
            self.returned[key] = outperformance()
        return self.returned[key]


class KeyedCorrections:
    """``CorrectionsSource``: one fresh result object per (ticker, date)."""

    def __init__(self):
        self.returned = {}
        self.calls = []

    def get(self, ticker, decision_date):
        self.calls.append((ticker, decision_date))
        key = (ticker, decision_date)
        if key not in self.returned:
            self.returned[key] = corrections()
        return self.returned[key]


def run(weekly, daily, source, *, perf=None, corr=None, **kw):
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    source.scores_calls.clear()  # count only the calls of the score wrapper
    out = candidate_scores_from_panel(
        weekly,
        daily,
        boundaries,
        source,
        outperformance=perf if perf is not None else KeyedOutperformance(),
        corrections=corr if corr is not None else KeyedCorrections(),
        **kw,
    )
    return boundaries, out


def two_tickers(aaa=None):
    closes = breakout_closes() if aaa is None else aaa
    return panels({"AAA": closes, "BBB": flat_closes()})


def scenario_run(**kw):
    weekly, daily = two_tickers()
    source = ScenarioSource(weekly.tickers)
    boundaries, out = run(weekly, daily, source, **kw)
    return source, boundaries, out


# --- frozen window --------------------------------------------------------------


@pytest.mark.parametrize("on", [date(2024, 7, 22), date(2024, 7, 26)])
def test_frozen_day_keeps_freeze_week_window_when_later_week_differs(on):
    source, boundaries, out = scenario_run()
    d = day(on)
    # The live week on these days is 15 (110, 112, 85, 12): a different window.
    assert boundaries.live.snapshot_week_idx[d] == 15
    assert boundaries.live.resistance[0, d] == 110.0
    frozen_week = source.built[("AAA", 14)]
    later_week = source.built[("AAA", 15)]
    assert out.frozen[0, d]
    assert out.boundary_week_idx[0, d] == 14
    assert out.window[0, d] is frozen_week.window
    # Week 14 values: resistance 104, HH 105 + 1.4, LL 80, duration 10 + 14.
    assert out.duration_weeks[0, d] == 24
    assert out.resistance[0, d] == 104.0
    assert out.highest_high[0, d] == pytest.approx(106.4)
    assert out.lowest_low[0, d] == 80.0
    for name in WINDOW_FIELDS:
        got = getattr(out.inputs[0, d], name)
        assert got is getattr(frozen_week.inputs, name), name
        if name != "base_depth":  # floats may be interned; objects may not
            assert got is not getattr(later_week.inputs, name), name


def test_freeze_day_already_reports_frozen_week_window():
    source, boundaries, out = scenario_run()
    d = day(FREEZE_DAY)
    assert boundaries.frozen.freeze_day_idx[0] == d
    assert out.frozen[0, d]
    assert not out.frozen[0, d - 1]  # Mon 07-15 (103 <= 104) not frozen yet
    assert out.boundary_week_idx[0, d] == 14
    assert out.window[0, d] is source.built[("AAA", 14)].window
    assert out.resistance[0, d] == 104.0


def test_frozen_ticker_falling_back_below_level_keeps_frozen_window():
    source, _, out = scenario_run()
    d = day(date(2024, 7, 23))  # close 100 < 104
    pp = out.inputs[0, d].price_position
    assert not pp.above_resistance
    # (100 - 80) / (106.4 - 80) = 20 / 26.4: inside the frozen range.
    assert pp.position == pytest.approx(20 / 26.4)
    assert out.window[0, d] is source.built[("AAA", 14)].window
    assert out.resistance[0, d] == 104.0
    assert out.inputs[0, d].resistance is source.built[("AAA", 14)].inputs.resistance


def test_before_freeze_and_never_frozen_follow_live_week():
    source, boundaries, out = scenario_run()
    live = boundaries.live.snapshot_week_idx
    freeze = day(FREEZE_DAY)
    for row, ticker, last in ((0, "AAA", freeze), (1, "BBB", len(DAYS))):
        for d in range(5, last):  # days 0..4 have no completed week
            week = source.built[(ticker, int(live[d]))]
            assert out.boundary_week_idx[row, d] == live[d]
            assert out.window[row, d] is week.window
            for name in WINDOW_FIELDS:
                assert getattr(out.inputs[row, d], name) is getattr(week.inputs, name)
    # BBB changes when a new week is carried in: Fri 07-19 still carries
    # week 14 (104, duration 24); Mon 07-22 carries week 15 (110, duration 12).
    friday, monday = day(date(2024, 7, 19)), day(date(2024, 7, 22))
    assert (out.resistance[1, friday], out.duration_weeks[1, friday]) == (104.0, 24)
    assert (out.resistance[1, monday], out.duration_weeks[1, monday]) == (110.0, 12)
    assert out.window[1, monday] is source.built[("BBB", 15)].window
    assert not out.frozen[1].any()


# --- day-dependent inputs -------------------------------------------------------


def test_price_position_equals_check_6_and_daily_sources_feed_the_day():
    weekly, daily = two_tickers()
    source = ScenarioSource(weekly.tickers)
    perf, corr = KeyedOutperformance(), KeyedCorrections()
    boundaries, out = run(weekly, daily, source, perf=perf, corr=corr)
    builder = MandatoryInputsBuilder(weekly, daily, boundaries, source)
    scored = 0
    for row, ticker in enumerate(weekly.tickers):
        for d, on in enumerate(DAYS):
            inputs = out.inputs[row, d]
            if inputs is None:
                continue
            scored += 1
            assert inputs.price_position == builder.inputs(row, d).price_position
            assert inputs.outperformance is perf.returned[(ticker, on)]
            assert inputs.corrections is corr.returned[(ticker, on)]
    assert scored == 2 * (len(DAYS) - 5)  # every day after the first week_end


def test_total_equals_score_candidate_of_the_day_inputs():
    _, _, out = scenario_run()
    for row in range(2):
        for d in range(5, len(DAYS)):
            expected = score_candidate(out.inputs[row, d])
            assert out.results[row, d] == expected
            assert out.total[row, d] == expected.total


def test_hand_computed_totals_on_two_days_of_same_frozen_week():
    # Fake source: resistance 104, HH 105, LL 80 every week. Only the price
    # position group, weight 15: total = 15 x (2/3 x ramp(pos, 0.5, 1)
    # + 1/3 x near), near = (104 - close) / 104 <= 0.05.
    # * Wed 05-01, close 100: pos 20/25 = 0.8 -> ramp 0.6, near (0.038)
    #   -> 15 x (0.4 + 1/3) = 11.0
    # * Mon 07-22 (frozen), close 100: same, 11.0
    # * Tue 07-23 (frozen), close 95: pos 15/25 = 0.6 -> ramp 0.2,
    #   distance 9/104 = 0.087 not near -> 15 x 2/3 x 0.2 = 2.0
    closes = breakout_closes()
    closes[day(date(2024, 7, 23))] = 95.0
    weekly, daily = panels({"AAA": closes})
    source = FakeWeekSource(weekly.tickers)
    weights = {PRICE_POSITION: 15.0}
    _, out = run(
        weekly, daily, source, weights=weights, scorers=(PricePositionScorer(),)
    )
    monday, tuesday = day(date(2024, 7, 22)), day(date(2024, 7, 23))
    assert out.frozen[0, monday] and out.frozen[0, tuesday]
    assert out.total[0, day(date(2024, 5, 1))] == pytest.approx(11.0)
    assert out.total[0, monday] == pytest.approx(11.0)
    assert out.total[0, tuesday] == pytest.approx(2.0)
    assert out.inputs[0, monday].price_position.position == pytest.approx(0.8)
    assert out.inputs[0, tuesday].price_position.position == pytest.approx(0.6)
    # Same frozen window object on both days.
    assert out.window[0, monday] == out.window[0, tuesday]


# --- no score -------------------------------------------------------------------


def _assert_no_score(out, row, d):
    assert out.window[row, d] is None
    assert out.inputs[row, d] is None
    assert out.results[row, d] is None
    assert np.isnan(out.total[row, d])


def test_days_without_boundary_week_have_no_score_and_no_source_calls():
    perf, corr = KeyedOutperformance(), KeyedCorrections()
    _, _, out = scenario_run(perf=perf, corr=corr)
    first_end = day(date(2024, 4, 5))  # first week_end: no completed week before
    for row in range(2):
        for d in range(first_end + 1):
            assert out.boundary_week_idx[row, d] == UNAVAILABLE
            _assert_no_score(out, row, d)
    called_days = {on for _, on in perf.calls} | {on for _, on in corr.calls}
    assert not called_days & set(DAYS[: first_end + 1])


@pytest.mark.parametrize("missing", [None, "no inputs"])
def test_week_without_window_or_inputs_gives_no_score(missing):
    # BBB has no window (or no inputs) in week 5 (week_end Fri 05-10); the
    # days Mon 05-13 .. Fri 05-17 carry that week.
    def rule(ticker, w):
        return missing if (ticker, w) == ("BBB", 5) else drift_rule(ticker, w)

    weekly, daily = two_tickers()
    source = ScenarioSource(weekly.tickers, rule)
    perf, corr = KeyedOutperformance(), KeyedCorrections()
    _, out = run(weekly, daily, source, perf=perf, corr=corr)
    week6 = DAYS[day(date(2024, 5, 13)) : day(date(2024, 5, 17)) + 1]
    for on in week6:
        _assert_no_score(out, 1, day(on))
        assert out.inputs[0, day(on)] is not None  # AAA unaffected
        assert ("BBB", on) not in perf.calls
        assert ("BBB", on) not in corr.calls
        assert ("AAA", on) in perf.calls
    assert out.inputs[1, day(date(2024, 5, 20))] is not None  # week 6 has one


def test_source_scores_called_once_per_distinct_boundary_week():
    source, _, out = scenario_run()
    weeks = sorted(set(out.boundary_week_idx.ravel().tolist()) - {UNAVAILABLE})
    assert weeks == list(range(16))  # weeks 0..15 are carried into some day
    weekly, _ = two_tickers()
    assert source.scores_calls == [weekly.week_end[w] for w in weeks]


# --- caller errors --------------------------------------------------------------


def test_boundaries_for_other_tickers_raise():
    weekly, daily = two_tickers()
    one_weekly, one_daily = panels({"AAA": breakout_closes()})
    source = ScenarioSource(weekly.tickers)
    boundaries = frozen_boundaries_from_panel(
        one_weekly, one_daily, ScenarioSource(one_weekly.tickers)
    )
    with pytest.raises(ValueError, match="tickers"):
        candidate_scores_from_panel(weekly, daily, boundaries, source)


def test_boundaries_for_other_dates_raise():
    weekly, daily = two_tickers()
    source = ScenarioSource(weekly.tickers)
    short_weekly, short_daily = cut(daily, date(2024, 7, 12))
    boundaries = frozen_boundaries_from_panel(short_weekly, short_daily, source)
    with pytest.raises(ValueError, match="dates"):
        candidate_scores_from_panel(weekly, daily, boundaries, source)


def test_raw_daily_panel_raises():
    weekly, daily = two_tickers()
    source = ScenarioSource(weekly.tickers)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    raw = dataclasses.replace(daily, mode=AdjustmentMode.RAW)
    with pytest.raises(ValueError, match="split_adjusted"):
        candidate_scores_from_panel(weekly, raw, boundaries, source)


@pytest.mark.parametrize("tickers", [("AAA",), ("BBB", "AAA"), ("AAA", "BBB", "C")])
def test_panel_scores_with_other_tickers_raise(tickers):
    weekly, daily = two_tickers()
    boundaries = frozen_boundaries_from_panel(
        weekly, daily, ScenarioSource(weekly.tickers)
    )
    with pytest.raises(ValueError, match="scores tickers"):
        candidate_scores_from_panel(weekly, daily, boundaries, ScenarioSource(tickers))


# --- no look-ahead --------------------------------------------------------------


def look_ahead_closes():
    """AAA freezes Tue 07-16 (see top); EARLY closes 105 on Wed 05-15 only.

    EARLY freezes on Wed 05-15, which carries week 5 (104, 105.5, 80, 15).
    """
    early = flat_closes()
    early[day(date(2024, 5, 15))] = 105.0
    return {"AAA": breakout_closes(), "EARLY": early}


def plain(value):
    """Dataclasses and mappings as nested dicts, so ``assert_equal`` sees arrays/NaN."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, tuple | list):
        return [plain(v) for v in value]
    if isinstance(value, np.ndarray) and value.dtype == object:
        return [plain(v) for v in value.tolist()]
    return value


def assert_same_until(full, short, k):
    assert full.tickers == short.tickers
    assert full.dates[:k] == short.dates
    for name in OUT_FIELDS:
        np.testing.assert_equal(
            plain(getattr(full, name)[:, :k]), plain(getattr(short, name)), err_msg=name
        )


@pytest.mark.parametrize(
    "t",
    [
        date(2024, 6, 12),  # EARLY frozen before t, AAA freezes after t
        date(2024, 7, 16),  # AAA's freeze day
        date(2024, 7, 19),  # week_end of week 15
    ],
)
def test_no_look_ahead_cut_panel_equals_full_panel_up_to_t(t):
    weekly, daily = panels(look_ahead_closes())
    _, full = run(weekly, daily, ScenarioSource(weekly.tickers))
    short_weekly, short_daily = cut(daily, t)
    short_boundaries, short = run(
        short_weekly, short_daily, ScenarioSource(short_weekly.tickers)
    )
    assert_same_until(full, short, len(short_daily.dates))
    early_freeze = day(date(2024, 5, 15))
    assert full.frozen[1, early_freeze] and short.frozen[1, early_freeze]
    assert full.duration_weeks[1, -1] == 15  # EARLY keeps week 5 to the end
    aaa_freeze = short_boundaries.frozen.freeze_day_idx[0]
    assert aaa_freeze == (day(FREEZE_DAY) if t >= FREEZE_DAY else UNAVAILABLE)


@pytest.mark.parametrize("t", [date(2023, 7, 10), date(2023, 7, 11), date(2023, 7, 18)])
def test_no_look_ahead_with_scored_week_source(t):
    # 2023 panel, AAA breaks out Tue 07-11 (close 60 > 51 of week 26).
    daily_full = daily_2023((date(2023, 7, 11), 60.0))
    weekly, daily = cut_2023(daily_full, DAYS_2023[-1])
    full = scored_run(weekly, daily)[2]
    short_weekly, short_daily = cut_2023(daily_full, t)
    short = scored_run(short_weekly, short_daily)[2]
    assert_same_until(full, short, len(short_daily.dates))


# --- real ScoredWeekSource ------------------------------------------------------


def scored_run(weekly, daily):
    source = ScoredWeekSource(weekly, daily, resolver(), **SCORED_WINDOW)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    out = candidate_scores_from_panel(weekly, daily, boundaries, source)
    return source, boundaries, out


def test_scored_week_source_frozen_breakout_keeps_week_26_window():
    # Tue 07-11 carries week 26 (resistance 51, window 20..26, LL 46.5); the
    # close 60 freezes it. From Mon 07-17 the live week is 27 (window 21..27,
    # no resistance). AAA keeps week 26's window and resistance object.
    weekly, daily = cut_2023(daily_2023((date(2023, 7, 11), 60.0)), DAYS_2023[-1])
    source, boundaries, out = scored_run(weekly, daily)
    week26 = source.scores(weekly.week_end[26]).tickers[0]
    week27 = source.scores(weekly.week_end[27]).tickers[0]
    assert (week26.window.start_idx, week27.window.start_idx) == (20, 21)
    d = DAYS_2023.index(date(2023, 7, 18))
    assert boundaries.live.snapshot_week_idx[d] == 27
    assert out.frozen[0, d]
    assert out.boundary_week_idx[0, d] == 26
    assert out.window[0, d] is week26.window
    assert (out.resistance[0, d], out.lowest_low[0, d]) == (51.0, 46.5)
    for name in WINDOW_FIELDS:
        assert getattr(out.inputs[0, d], name) is getattr(week26.inputs, name)
    assert out.total[0, d] == score_candidate(out.inputs[0, d]).total
