"""Tests for the candidate state wrapper over the panels (#181, ADR-018).

Synthetic data (synthetic=True), see ``tests/state_panels.py``: task 5
generator closes on NYSE sessions 2024-04-01 .. 07-26 (weeks 0..16, day
index ``day``), daily high/low = close +- 1, weekly volume 5M (week 15:
10M where stated). Fake sources (injected protocols) pass every window
check; the fake snapshot is resistance 104, HH 105, LL 80, duration 10.

Hand derivation of the AAA breakout path (closes 100 to Mon 07-15 = 103,
Tue..Thu 105, Fri 07-19 108, then 100):

* Days 0..18 (Mon 04-01 .. Thu 04-25): check 1 needs 20 daily rows -> not a
  candidate (days 0..4 also have no completed week). Day 19 (Fri 04-26) on:
  close 100, position (100 - 80) / 25 = 0.8 >= 0.75, every check passes.
* 100 and 103 <= 104 -> pre_breakout until Mon 07-15.
* Tue 07-16: 105 > 104 -> freeze, breakout_watch (Tue..Thu).
* Week 15 (Fri 07-19): weekly ATR (13 x 2 + 9) / 14 = 2.5, required close
  104 + 1.25 = 105.25 <= 108, volume 10M >= 1.5 x 5M -> confirmed on the
  Friday session; the Friday is a candidate -> confirmed_breakout.
* Mon 07-22 .. Fri 07-26: close back to 100 but confirmation stays.
"""

import dataclasses
from datetime import date

import numpy as np
import pytest

from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode, CandidateState
from screener.features.base_windows import UNAVAILABLE
from screener.features.score import PRICE_POSITION, PricePositionScorer
from screener.filters.candidate_score_panel import candidate_scores_from_panel
from screener.filters.candidate_state import assign_candidate_states
from screener.filters.candidate_state_panel import candidate_states_from_panel
from screener.filters.mandatory_panel import ScoredWeekSource
from tests.features.test_base_freeze_panel import (
    SCORED_WINDOW,
    daily_2023,
    resolver,
)
from tests.features.test_base_freeze_panel import cut as cut_2023
from tests.filters.test_candidate_score_panel import OUT_FIELDS, plain
from tests.state_panels import (
    CAL,
    DAYS,
    NO_SNAPSHOT,
    PASSING_SNAPSHOT,
    FakeWeekSource,
    RecordingCorrections,
    RecordingOutperformance,
    breakout_closes,
    cut,
    day,
    flat_closes,
    make_daily,
    no_window_checks,
    panels,
    passing_checks,
)

SYNTHETIC = True
PRE = CandidateState.PRE_BREAKOUT
WATCH = CandidateState.BREAKOUT_WATCH
CONF = CandidateState.CONFIRMED_BREAKOUT
BREAKOUT_VOLUME = {"AAA": {15: 10_000_000.0}}


def run(weekly, daily, source=None, *, perf=None, corr=None):
    source = source or FakeWeekSource(weekly.tickers)
    return candidate_states_from_panel(
        weekly,
        daily,
        source,
        outperformance=perf or RecordingOutperformance(),
        corrections=corr or RecordingCorrections(),
    )


def states_between(out, row, first, last):
    return out.states.state[row, day(first) : day(last) + 1].tolist()


def n_days(first, last):
    return day(last) - day(first) + 1


def breakout_panels(**kw):
    return panels(
        {"AAA": breakout_closes(), "BBB": flat_closes()},
        volumes=BREAKOUT_VOLUME,
        **kw,
    )


# --- end to end -----------------------------------------------------------------


def expected_aaa():
    return (
        [None] * n_days(date(2024, 4, 1), date(2024, 4, 25))
        + [PRE] * n_days(date(2024, 4, 26), date(2024, 7, 15))
        + [WATCH] * 3  # Tue 07-16 .. Thu 07-18
        + [CONF] * n_days(date(2024, 7, 19), date(2024, 7, 26))
    )


def test_hand_built_path_none_pre_watch_confirmed_and_stays_confirmed():
    weekly, daily = breakout_panels()
    out = run(weekly, daily)
    assert out.states.state[0].tolist() == expected_aaa()
    assert out.states.confirmed_day_idx.tolist() == [day(date(2024, 7, 19)), -1]
    # BBB, flat 100: no completed week / no 20 rows, then pre_breakout.
    assert out.states.state[1].tolist() == [None] * 19 + [PRE] * (len(DAYS) - 19)
    assert out.tickers == ("AAA", "BBB")
    assert out.dates == DAYS


def test_confirmation_on_non_candidate_day_is_ignored_later_week_confirms():
    # AAA as above, but corrections fail on Fri 07-19 (check 9), so the
    # confirming week 15 is ignored. Week 16 closes at 108 every day with
    # 10M volume: average of weeks 6..15 = (9 x 5M + 10M) / 10 = 5.5M,
    # 10M >= 8.25M; ATR (13 x 2.5 + 2) / 14 = 2.4643 (H 109, L 107, prev
    # close 108 -> TR 2), required 104 + 1.232 = 105.23 <= 108 -> confirms
    # on Fri 07-26.
    closes = breakout_closes()
    closes[day(date(2024, 7, 22)) :] = 108.0
    weekly, daily = panels(
        {"AAA": closes}, volumes={"AAA": {15: 10_000_000.0, 16: 10_000_000.0}}
    )
    corr = RecordingCorrections(fail={("AAA", date(2024, 7, 19))})
    out = run(weekly, daily, corr=corr)
    assert out.confirmation.daily_confirmed[0, day(date(2024, 7, 19))]
    assert out.confirmation.daily_confirmed[0, day(date(2024, 7, 26))]
    assert states_between(out, 0, date(2024, 7, 16), date(2024, 7, 26)) == (
        [WATCH] * 3 + [None] + [WATCH] * 4 + [CONF]
    )
    assert out.states.confirmed_day_idx.tolist() == [day(date(2024, 7, 26))]


def test_states_equal_direct_assign_candidate_states_call():
    weekly, daily = breakout_panels()
    out = run(weekly, daily)
    direct = assign_candidate_states(
        out.close,
        out.boundaries.frozen.resistance,
        out.mandatory.passed,
        out.confirmation.daily_confirmed,
    )
    np.testing.assert_array_equal(out.states.state, direct.state)
    np.testing.assert_array_equal(
        out.states.confirmed_day_idx, direct.confirmed_day_idx
    )
    np.testing.assert_array_equal(out.close, daily.close)


def test_default_sources_make_every_state_none():
    weekly, daily = breakout_panels()
    out = candidate_states_from_panel(weekly, daily, FakeWeekSource(weekly.tickers))
    assert (out.states.state == None).all()  # element-wise


def test_unavailable_snapshot_for_one_ticker_is_none_for_that_ticker_only():
    # Week 5 (decision date Fri 05-10): BBB has no window; days Mon 05-13 ..
    # Fri 05-17 carry week 5. AAA is unaffected.
    weekly, daily = panels({"AAA": flat_closes(), "BBB": flat_closes()})
    gap = weekly.week_end[5]

    def snap(ticker, on):
        return NO_SNAPSHOT if (ticker, on) == ("BBB", gap) else PASSING_SNAPSHOT

    def checks(ticker, on):
        if (ticker, on) == ("BBB", gap):
            return no_window_checks()
        return passing_checks()

    out = run(weekly, daily, FakeWeekSource(weekly.tickers, snap, checks))
    week6 = slice(day(date(2024, 5, 13)), day(date(2024, 5, 17)) + 1)
    assert not out.mandatory.passed[1, week6].any()
    assert out.states.state[1, week6].tolist() == [None] * 5
    assert out.states.state[0, week6].tolist() == [PRE] * 5
    # Before and after it, BBB is a candidate again.
    assert out.states.state[1, day(date(2024, 5, 10))] is PRE
    assert out.states.state[1, day(date(2024, 5, 20))] is PRE


# --- no look-ahead --------------------------------------------------------------


@pytest.mark.parametrize(
    "t",
    [
        date(2024, 7, 17),  # Wednesday inside the breakout week
        date(2024, 7, 19),  # Friday = week_end of the confirming week
        date(2024, 7, 22),  # Monday after
    ],
)
def test_no_look_ahead_cut_panel_equals_full_panel_up_to_t(t):
    weekly, daily = breakout_panels()
    full = run(weekly, daily)
    short_weekly, short_daily = cut(daily, t)
    short = run(short_weekly, short_daily)
    k = len(short_daily.dates)
    np.testing.assert_array_equal(full.states.state[:, :k], short.states.state)
    np.testing.assert_array_equal(full.mandatory.passed[:, :k], short.mandatory.passed)
    np.testing.assert_array_equal(
        full.confirmation.daily_confirmed[:, :k], short.confirmation.daily_confirmed
    )


def _statuses(out, k):
    return [
        [[c.status for c in r.checks] for r in row[:k]] for row in out.mandatory.results
    ]


@pytest.mark.parametrize("t", [date(2023, 7, 6), date(2023, 7, 7)])
def test_no_look_ahead_with_scored_week_source(t):
    # Thu 07-06 is mid-week 26, Fri 07-07 is its week_end (2023 panel of
    # test_base_freeze_panel; window and resistance change when week 26 closes).
    weekly, daily = cut_2023(daily_2023(), date(2023, 7, 14))
    full = candidate_states_from_panel(
        weekly, daily, ScoredWeekSource(weekly, daily, resolver(), **SCORED_WINDOW)
    )
    short_weekly, short_daily = cut_2023(daily_2023(), t)
    short = candidate_states_from_panel(
        short_weekly,
        short_daily,
        ScoredWeekSource(short_weekly, short_daily, resolver(), **SCORED_WINDOW),
    )
    k = len(short_daily.dates)
    assert _statuses(full, k) == _statuses(short, k)
    np.testing.assert_array_equal(
        full.mandatory.boundary_week_idx[:, :k], short.mandatory.boundary_week_idx
    )
    np.testing.assert_array_equal(full.states.state[:, :k], short.states.state)


# --- rows, mutation, errors, empty ----------------------------------------------


def test_rows_independent_and_daily_only_ticker_ignored():
    weekly, daily = breakout_panels()
    both = run(weekly, daily)
    for row, ticker in enumerate(("AAA", "BBB")):
        closes = {"AAA": breakout_closes(), "BBB": flat_closes()}[ticker]
        one_weekly, one_daily = panels({ticker: closes}, volumes=BREAKOUT_VOLUME)
        one = run(one_weekly, one_daily)
        np.testing.assert_array_equal(both.states.state[row], one.states.state[0])
        np.testing.assert_array_equal(
            both.mandatory.passed[row], one.mandatory.passed[0]
        )
    # A daily-only ticker (ZZZ, would break out) is not a row.
    extra = make_daily(
        {
            "AAA": breakout_closes(),
            "BBB": flat_closes(),
            "ZZZ": flat_closes(price=200.0),
        },
        volumes=BREAKOUT_VOLUME,
    )
    out = run(weekly, extra)
    assert out.tickers == ("AAA", "BBB")
    np.testing.assert_array_equal(out.states.state, both.states.state)


def test_inputs_not_mutated():
    weekly, daily = breakout_panels()
    before_daily = {f: getattr(daily, f).copy() for f in ("close", "volume", "high")}
    before_weekly = {
        f: getattr(weekly, f).copy() for f in ("close", "volume", "complete")
    }
    run(weekly, daily)
    for name, arr in before_daily.items():
        np.testing.assert_array_equal(getattr(daily, name), arr)
    for name, arr in before_weekly.items():
        np.testing.assert_array_equal(getattr(weekly, name), arr)


def _raw(panel):
    return dataclasses.replace(panel, mode=AdjustmentMode.RAW)


def _error_cases():
    weekly, daily = breakout_panels()
    other = make_daily({"AAA": flat_closes(), "BBB": flat_closes()}, snap="other")
    return {
        "weekly mode": (_raw(weekly), daily, "split_adjusted"),
        "daily mode": (weekly, _raw(daily), "split_adjusted"),
        "snapshot hash": (weekly, other, "different snapshots"),
        "missing ticker": (weekly, make_daily({"AAA": flat_closes()}), "BBB"),
    }


@pytest.mark.parametrize("case", ["weekly mode", "daily mode", "snapshot hash",
                                  "missing ticker"])  # fmt: skip
def test_invalid_panels_raise_value_error(case):
    weekly, daily, match = _error_cases()[case]
    with pytest.raises(ValueError, match=match):
        run(weekly, daily, FakeWeekSource(weekly.tickers))


def test_window_checks_of_wrong_length_raise():
    weekly, daily = breakout_panels()
    source = FakeWeekSource(("AAA",))  # one item per call, two weekly tickers
    source.snapshot = FakeWeekSource(weekly.tickers).snapshot
    with pytest.raises(ValueError, match="got 1"):
        run(weekly, daily, source)


def _assert_no_source_calls(source, perf, corr):
    assert source.snapshot_calls == source.checks_calls == []
    assert perf.calls == corr.calls == []


def test_zero_tickers_give_empty_results_without_source_calls():
    daily = make_daily({})
    weekly = resample_weekly(daily, CAL, DAYS[-1])
    source, perf, corr = (
        FakeWeekSource(()),
        RecordingOutperformance(),
        RecordingCorrections(),
    )
    out = run(weekly, daily, source, perf=perf, corr=corr)
    assert out.states.state.shape == (0, len(DAYS))
    assert out.mandatory.results.shape == (0, len(DAYS))
    assert out.confirmation.daily_confirmed.shape == (0, len(DAYS))
    _assert_no_source_calls(source, perf, corr)


def test_zero_days_give_empty_results_without_source_calls():
    daily = make_daily({"AAA": flat_closes()}, days=())
    weekly = resample_weekly(daily, CAL, DAYS[0])
    source, perf, corr = (
        FakeWeekSource(("AAA",)),
        RecordingOutperformance(),
        RecordingCorrections(),
    )
    out = run(weekly, daily, source, perf=perf, corr=corr)
    assert out.states.state.shape == (1, 0)
    assert out.states.confirmed_day_idx.tolist() == [UNAVAILABLE]
    _assert_no_source_calls(source, perf, corr)


def test_zero_weeks_give_all_none_without_source_calls():
    days = DAYS[:3]  # Mon..Wed 04-01..03: no completed week
    daily = make_daily({"AAA": flat_closes()}, days=days)
    weekly = resample_weekly(daily, CAL, days[-1])
    source, perf, corr = (
        FakeWeekSource(("AAA",)),
        RecordingOutperformance(),
        RecordingCorrections(),
    )
    out = run(weekly, daily, source, perf=perf, corr=corr)
    assert out.states.state.tolist() == [[None, None, None]]
    assert out.mandatory.passed.tolist() == [[False, False, False]]
    assert out.confirmation.weekly_resistance.shape == (1, 0)
    _assert_no_source_calls(source, perf, corr)


# --- scores (#188, ADR-019) -----------------------------------------------------


def _assert_scores_equal(got, expected):
    assert got.tickers == expected.tickers
    assert got.dates == expected.dates
    for name in OUT_FIELDS:
        np.testing.assert_equal(
            plain(getattr(got, name)), plain(getattr(expected, name)), err_msg=name
        )


def test_scores_equal_direct_candidate_scores_call_with_same_inputs():
    weekly, daily = breakout_panels()
    out = run(weekly, daily)
    source = FakeWeekSource(weekly.tickers)
    direct = candidate_scores_from_panel(
        weekly,
        daily,
        out.boundaries,
        source,
        outperformance=RecordingOutperformance(),
        corrections=RecordingCorrections(),
    )
    _assert_scores_equal(out.scores, direct)
    # Hand check: AAA frozen from Tue 07-16 on with resistance 104; days
    # 0..4 (on or before the first week_end) have no score.
    assert out.scores.frozen[0, day(date(2024, 7, 22))]
    assert out.scores.resistance[0, day(date(2024, 7, 22))] == 104.0
    assert np.isnan(out.scores.total[:, :5]).all()
    assert np.isfinite(out.scores.total[:, 5:]).all()


def test_scores_use_given_weights_and_scorers():
    # Only the price position group, weight 15. Wed 05-01, close 100 in LL 80
    # / HH 105 with level 104: position 0.8 -> ramp 0.6, near (4/104 <= 5%)
    # -> 15 x (2/3 x 0.6 + 1/3) = 11.0.
    weekly, daily = breakout_panels()
    out = candidate_states_from_panel(
        weekly,
        daily,
        FakeWeekSource(weekly.tickers),
        weights={PRICE_POSITION: 15.0},
        scorers=(PricePositionScorer(),),
    )
    assert out.scores.total[0, day(date(2024, 5, 1))] == pytest.approx(11.0)


def test_scored_week_source_scores_equal_direct_call():
    weekly, daily = cut_2023(daily_2023((date(2023, 7, 11), 60.0)), date(2023, 7, 21))
    source = ScoredWeekSource(weekly, daily, resolver(), **SCORED_WINDOW)
    out = candidate_states_from_panel(weekly, daily, source)
    direct = candidate_scores_from_panel(weekly, daily, out.boundaries, source)
    _assert_scores_equal(out.scores, direct)
    assert out.scores.frozen[0, -1]  # froze on Tue 07-11 (close 60 > 51)
