"""Tests for the mandatory checks per ticker-day of the panels (#181, ADR-018).

Synthetic data (synthetic=True). Two set-ups:

* ``tests/state_panels.py``: NYSE sessions 2024-04-01 .. 07-26 (weeks
  0..16) with fake window-checks / snapshot / outperformance / corrections
  sources (injected protocols). The fake snapshot is resistance 104, HH 105,
  LL 80, duration 10 unless a test overrides it. AAA breakout closes: 100 up
  to Mon 07-15 (103), Tue 07-16 .. Thu 105, Fri 07-19 108, then 100.
* ``tests/features/test_base_freeze_panel.py`` 2023 panel with the real
  ``ScoredWeekSource`` (one 7-week window length) for the default source.
"""

import dataclasses
from collections import Counter
from datetime import date

import numpy as np
import pytest

from screener.domain.enums import AdjustmentMode, CheckStatus, MandatoryCheckId
from screener.features.base_freeze_panel import (
    ScoredSnapshotSource,
    frozen_boundaries_from_panel,
)
from screener.features.base_windows import UNAVAILABLE
from screener.features.panel_weeks import weekly_field
from screener.features.prior_impulse import detect_prior_impulse
from screener.features.score_panel import (
    decision_week_features,
    score_candidates_from_panel,
)
from screener.filters.mandatory_panel import (
    MandatoryInputsBuilder,
    ScoredWeekSource,
    WindowChecks,
    boundary_week_idx,
    mandatory_checks_from_panel,
)
from tests.features.test_base_freeze_panel import (
    SCORED_WINDOW,
    daily_2023,
    resolver,
)
from tests.features.test_base_freeze_panel import cut as cut_2023
from tests.filters.test_mandatory import lows
from tests.state_panels import (
    DAYS,
    FakeWeekSource,
    RecordingCorrections,
    RecordingOutperformance,
    breakout_closes,
    day,
    flat_closes,
    panels,
    passing_checks,
)

SYNTHETIC = True
C = MandatoryCheckId
S = CheckStatus
FREEZE_DAY = date(2024, 7, 16)  # AAA: first close 105 > 104


def run(weekly, daily, source=None, *, outperformance=None, corrections=None):
    source = source or FakeWeekSource(weekly.tickers)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    out = mandatory_checks_from_panel(
        weekly,
        daily,
        boundaries,
        source,
        outperformance=outperformance or RecordingOutperformance(),
        corrections=corrections or RecordingCorrections(),
    )
    return boundaries, out


def status(out, row, on, check_id):
    result = out.results[row, day(on)]
    return next(c.status for c in result.checks if c.id == check_id)


def two_tickers():
    return panels({"AAA": breakout_closes(), "BBB": flat_closes()})


# --- boundary week --------------------------------------------------------------


def test_boundary_week_live_before_freeze_and_freeze_week_after():
    weekly, daily = two_tickers()
    boundaries, out = run(weekly, daily)
    live = boundaries.live.snapshot_week_idx
    freeze = day(FREEZE_DAY)
    assert boundaries.frozen.freeze_day_idx.tolist() == [freeze, UNAVAILABLE]
    # AAA: live before the freeze day; from Tue 07-16 on the week carried into
    # the freeze day (week 14), also on Mon 07-22 .. where live moves to 15.
    np.testing.assert_array_equal(out.boundary_week_idx[0, :freeze], live[:freeze])
    assert (out.boundary_week_idx[0, freeze:] == live[freeze]).all()
    assert live[freeze] == 14
    assert live[day(date(2024, 7, 22))] == 15
    # BBB never freezes: live everywhere, -1 on or before the first week_end.
    np.testing.assert_array_equal(out.boundary_week_idx[1], live)
    assert out.boundary_week_idx[1, : day(date(2024, 4, 5)) + 1].tolist() == [-1] * 5
    np.testing.assert_array_equal(boundary_week_idx(boundaries), out.boundary_week_idx)


def test_frozen_days_keep_window_checks_of_frozen_week():
    # Window checks from decision date Fri 07-19 (week 15) on fail rising lows.
    weekly, daily = two_tickers()

    def checks(ticker, on):
        if on >= date(2024, 7, 19):
            return dataclasses.replace(
                passing_checks(), rising_lows=lows(passed=False, share=0.5)
            )
        return passing_checks()

    source = FakeWeekSource(weekly.tickers, checks=checks)
    _, out = run(weekly, daily, source)
    later = [date(2024, 7, 22), date(2024, 7, 26)]  # days carrying week 15
    for on in later:
        # AAA froze on 07-16 with week 14: still passes everything.
        assert out.passed[0, day(on)]
        assert status(out, 0, on, C.RISING_LOWS) is S.PASSED
        # BBB follows the live week 15: rising lows failed.
        assert not out.passed[1, day(on)]
        assert status(out, 1, on, C.RISING_LOWS) is S.FAILED
        assert out.results[1, day(on)].failed_check_ids == (C.RISING_LOWS,)
    # Window checks were fetched only for weeks some day uses, once each.
    assert sorted(Counter(source.checks_calls).values()) == [1] * 16


def stepped(weekly):
    """Fake whose week ``w`` level is 100 + 0.2 w, HH 105, LL 80 (both protocols)."""
    level = {end: 100.0 + 0.2 * w for w, end in enumerate(weekly.week_end)}
    return FakeWeekSource(
        weekly.tickers,
        snap=lambda t, on: (level[on], 105.0, 80.0, 10),
        checks=lambda t, on: passing_checks(level[on]),
    )


def test_inputs_resistance_level_equals_frozen_resistance_every_day():
    weekly, daily = two_tickers()
    source = stepped(weekly)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    builder = MandatoryInputsBuilder(weekly, daily, boundaries, source)
    # AAA: week 14 level 102.8; Mon 07-15 close 103 > 102.8 freezes there.
    assert boundaries.frozen.freeze_day_idx[0] == day(date(2024, 7, 15))
    for row in range(2):
        for d in range(len(DAYS)):
            inputs = builder.inputs(row, d)
            level = boundaries.frozen.resistance[row, d]
            if builder.boundary_week_idx[row, d] == UNAVAILABLE:
                assert inputs.resistance is None
                assert np.isnan(level)
            else:
                assert inputs.resistance.level == level
    # Hand values: AAA keeps 102.8 after the freeze, BBB moves to 103.0
    # (week 15) on Mon 07-22.
    monday = day(date(2024, 7, 22))
    assert builder.inputs(0, monday).resistance.level == pytest.approx(102.8)
    assert builder.inputs(1, monday).resistance.level == pytest.approx(103.0)


# --- ScoredWeekSource -----------------------------------------------------------


@pytest.fixture(scope="module")
def panels_2023():
    return cut_2023(daily_2023(), date(2023, 8, 16))


class CountingOutperformance:
    """``OutperformanceSource`` returning nothing; counts calls per date."""

    def __init__(self):
        self.calls = Counter()

    def get(self, ticker, decision_date):
        self.calls[decision_date] += 1
        return None


def test_scored_week_source_snapshot_equals_scored_snapshot_source(panels_2023):
    weekly, daily = panels_2023
    week_source = ScoredWeekSource(weekly, daily, resolver(), **SCORED_WINDOW)
    snap_source = ScoredSnapshotSource(weekly, daily, resolver(), **SCORED_WINDOW)
    for w in (5, 25, 26, 27):
        on = weekly.week_end[w]
        mine, theirs = week_source.snapshot(on), snap_source.snapshot(on)
        for field in dataclasses.fields(mine):
            np.testing.assert_array_equal(
                getattr(mine, field.name), getattr(theirs, field.name)
            )


def test_scored_week_source_scores_once_per_decision_date(panels_2023):
    weekly, daily = panels_2023
    on = weekly.week_end[26]
    # One direct run: how many outperformance calls one scoring makes.
    direct = CountingOutperformance()
    score_candidates_from_panel(
        weekly, daily, on, resolver(), outperformance=direct, **SCORED_WINDOW
    )
    assert direct.calls[on] > 0
    recording = CountingOutperformance()
    source = ScoredWeekSource(
        weekly, daily, resolver(), outperformance=recording, **SCORED_WINDOW
    )
    source.snapshot(on)
    source.window_checks(on)
    source.snapshot(on)
    source.window_checks(on)
    assert recording.calls[on] == direct.calls[on]


def test_scored_week_source_window_checks_come_from_scores(panels_2023):
    weekly, daily = panels_2023
    on = weekly.week_end[26]
    source = ScoredWeekSource(weekly, daily, resolver(), **SCORED_WINDOW)
    checks = source.window_checks(on)
    scores = score_candidates_from_panel(weekly, daily, on, resolver(), **SCORED_WINDOW)
    features = decision_week_features(weekly, daily, on)
    n = features.n_weeks
    assert len(checks) == len(weekly.tickers) == 3
    for row, (mine, ticker) in enumerate(zip(checks, scores.tickers, strict=True)):
        assert ticker.window is not None  # 7-week window chosen for each row
        for name in ("resistance", "rising_lows", "rs_line"):
            np.testing.assert_equal(
                dataclasses.asdict(getattr(mine, name)),
                dataclasses.asdict(getattr(ticker.inputs, name)),
            )
        assert mine.weekly_atr == float(features.atr[row])
        keep = slice(row, row + 1)
        direct = detect_prior_impulse(
            weekly_field(weekly, weekly.high, n)[keep],
            weekly_field(weekly, weekly.low, n)[keep],
            weekly_field(weekly, weekly.close, n)[keep],
            np.array([ticker.window.start_idx]),
        )
        for field in dataclasses.fields(direct):
            np.testing.assert_array_equal(
                getattr(mine.prior_impulse, field.name), getattr(direct, field.name)
            )
        windows, best = scores.best.windows, scores.best.best
        np.testing.assert_array_equal(mine.base_windows.lengths, windows.lengths)
        for name in ("start_idx", "highest_high", "lowest_low", "depth", "valid",
                     "eligible"):  # fmt: skip
            np.testing.assert_array_equal(
                getattr(mine.base_windows, name), getattr(windows, name)[keep]
            )
        for field in dataclasses.fields(best):
            np.testing.assert_array_equal(
                getattr(mine.best_window, field.name), getattr(best, field.name)[keep]
            )
    # Hand value (see test_base_freeze_panel): AAA at week 26 has resistance 51.
    assert checks[0].resistance.level == 51.0


def test_scored_week_source_no_window_gives_only_base_and_best(panels_2023):
    weekly, daily = panels_2023
    # Week 5: six weeks of history, the 7-week window does not fit.
    source = ScoredWeekSource(weekly, daily, resolver(), **SCORED_WINDOW)
    checks = source.window_checks(weekly.week_end[5])
    for mine in checks:
        assert mine.best_window.column_idx.tolist() == [UNAVAILABLE]
        assert mine.base_windows.valid.shape == (1, 1)
        assert (mine.prior_impulse, mine.weekly_atr, mine.resistance) == (
            None, None, None,
        )  # fmt: skip
        assert (mine.rising_lows, mine.rs_line) == (None, None)


# --- daily inputs ---------------------------------------------------------------


def test_price_liquidity_flips_on_day_average_reaches_ten_million():
    # Close 10. Volume 900k/day ($9M) on days 0..19, 2.9M ($29M) from day 20
    # (Mon 04-29) on. 20-day average: day 18 has 19 rows -> unknown; day 19
    # = $9M -> failed; day 20 = (19 x 9 + 29) / 20 = $10.0M -> passed
    # (>= is inclusive); day 21 = $11M -> passed.
    weekly, daily = panels({"AAA": flat_closes(price=10.0)})
    volume = np.where(np.arange(len(DAYS)) < 20, 900_000.0, 2_900_000.0)
    daily = dataclasses.replace(daily, volume=volume[None, :].copy())
    _, out = run(weekly, daily)
    got = [status(out, 0, DAYS[d], C.PRICE_LIQUIDITY) for d in (18, 19, 20, 21)]
    assert got == [S.UNKNOWN, S.FAILED, S.PASSED, S.PASSED]


@pytest.mark.parametrize(
    ("close", "expected"),
    [
        (100.0, S.PASSED),  # (100 - 85) / (105 - 85) = 0.75 exactly
        (99.99, S.FAILED),  # 14.99 / 20 = 0.7495, one tick below
        (100.01, S.PASSED),  # 0.7505, one tick above
    ],
)
def test_price_position_uses_day_close_and_day_boundaries(close, expected):
    weekly, daily = panels({"AAA": flat_closes(price=close)})
    source = FakeWeekSource(weekly.tickers, snap=lambda t, on: (104.0, 105.0, 85.0, 10))
    _, out = run(weekly, daily, source)
    on = date(2024, 5, 1)  # any day with a boundary week
    assert status(out, 0, on, C.PRICE_POSITION) is expected


def test_price_position_follows_the_close_of_each_day():
    # LL 85, HH 105: close 100 on Wed 05-01 (0.75 passes), 99.99 on Thu
    # 05-02 (fails), 100 again on Fri 05-03 (passes).
    closes = flat_closes()
    closes[day(date(2024, 5, 2))] = 99.99
    weekly, daily = panels({"AAA": closes})
    source = FakeWeekSource(weekly.tickers, snap=lambda t, on: (104.0, 105.0, 85.0, 10))
    _, out = run(weekly, daily, source)
    got = [
        status(out, 0, date(2024, 5, d), C.PRICE_POSITION) for d in (1, 2, 3)
    ]
    assert got == [S.PASSED, S.FAILED, S.PASSED]


def test_daily_sources_called_with_session_date_for_days_with_a_week():
    weekly, daily = two_tickers()
    perf, corr = RecordingOutperformance(), RecordingCorrections()
    run(weekly, daily, outperformance=perf, corrections=corr)
    # Days 0..4 (on or before the first week_end Fri 04-05) have no week:
    # no call. Every later session: one call per ticker with its own date.
    expected = [(t, d) for t in ("AAA", "BBB") for d in DAYS[5:]]
    assert perf.calls == expected
    assert corr.calls == expected


def test_default_sources_leave_outperformance_and_corrections_unknown():
    weekly, daily = two_tickers()
    source = FakeWeekSource(weekly.tickers)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    out = mandatory_checks_from_panel(weekly, daily, boundaries, source)
    on = date(2024, 5, 1)
    for row in range(2):
        assert status(out, row, on, C.OUTPERFORMANCE) is S.UNKNOWN
        assert status(out, row, on, C.CORRECTION_RESILIENCE) is S.UNKNOWN
    assert not out.passed.any()


def test_days_without_boundary_week_fail_with_window_checks_unknown():
    weekly, daily = two_tickers()
    _, out = run(weekly, daily)
    friday = date(2024, 4, 5)  # first week_end: no completed week before it
    assert not out.passed[:, : day(friday) + 1].any()
    assert status(out, 0, friday, C.BASE_WINDOW) is S.UNKNOWN
    assert status(out, 0, friday, C.OUTPERFORMANCE) is S.UNKNOWN


# --- errors ---------------------------------------------------------------------


@pytest.mark.parametrize("n_items", [1, 3])
def test_window_checks_of_wrong_length_raise(n_items):
    weekly, daily = two_tickers()
    source = FakeWeekSource(weekly.tickers)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    source.window_checks = lambda on: (WindowChecks(),) * n_items
    with pytest.raises(ValueError, match=f"got {n_items}"):
        mandatory_checks_from_panel(weekly, daily, boundaries, source)


def test_raw_daily_panel_raises():
    weekly, daily = two_tickers()
    source = FakeWeekSource(weekly.tickers)
    boundaries = frozen_boundaries_from_panel(weekly, daily, source)
    raw = dataclasses.replace(daily, mode=AdjustmentMode.RAW)
    with pytest.raises(ValueError, match="split_adjusted"):
        mandatory_checks_from_panel(weekly, raw, boundaries, source)


def test_boundaries_for_other_dates_raise():
    weekly, daily = two_tickers()
    source = FakeWeekSource(weekly.tickers)
    short_weekly, short_daily = panels(
        {"AAA": breakout_closes(), "BBB": flat_closes()}, as_of=date(2024, 7, 12)
    )
    boundaries = frozen_boundaries_from_panel(short_weekly, short_daily, source)
    with pytest.raises(ValueError, match="dates"):
        mandatory_checks_from_panel(weekly, daily, boundaries, source)
