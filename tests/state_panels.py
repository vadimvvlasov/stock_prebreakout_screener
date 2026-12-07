"""Shared builders for the #181 panel tests (candidate state inputs).

Synthetic data (synthetic=True): closes come from the task 5 generator
(``_support.synthetic_ohlcv``) with volatility 0, so every close is exact,
and are laid on real NYSE sessions Mon 2024-04-01 .. Fri 2024-07-26
(82 sessions, 17 weeks; Memorial Day 05-27, Juneteenth 06-19 and 07-04 make
weeks 8, 11 and 13 four sessions long).

Daily bars: open = close, high = close + 1, low = close - 1. Daily volume is
``weekly volume / sessions in the week``, so every weekly volume is exact
(5M by default) whatever the holidays.

Week index (w), first session index (day) and dates:

    w  0: day  0  04-01..04-05      w  8: day 40  05-28..05-31
    w  1: day  5  04-08..04-12      w  9: day 44  06-03..06-07
    w  2: day 10  04-15..04-19      w 10: day 49  06-10..06-14
    w  3: day 15  04-22..04-26      w 11: day 54  06-17..06-21
    w  4: day 20  04-29..05-03      w 12: day 58  06-24..06-28
    w  5: day 25  05-06..05-10      w 13: day 63  07-01..07-05
    w  6: day 30  05-13..05-17      w 14: day 67  07-08..07-12
    w  7: day 35  05-20..05-24      w 15: day 72  07-15..07-19
                                    w 16: day 77  07-22..07-26
"""

from __future__ import annotations

import dataclasses
from datetime import date

import numpy as np
from _support.synthetic_ohlcv import Flat, SeriesSpec, Trend, generate

from screener.calendars import NyseCalendar
from screener.data.panel_loader import VALID, Panel
from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode
from screener.features.base_freeze_panel import WeeklySnapshot
from screener.features.base_windows import UNAVAILABLE
from screener.features.best_window_panel import ScoredWindowRef
from screener.features.resistance import Resistance
from screener.features.score import ScoreInputs
from screener.features.score_panel import PanelScores, TickerScore
from screener.filters.mandatory_panel import WindowChecks
from tests.filters.test_mandatory import (
    best,
    corr_bench,
    corrections,
    impulse,
    lows,
    outperformance,
    rs_line,
    windows,
)

SYNTHETIC = True
CAL = NyseCalendar()
DAYS = CAL.sessions(date(2024, 4, 1), date(2024, 7, 26))
LEVEL, HH, LL, DURATION = 104.0, 105.0, 80.0, 10
WEEKLY_VOLUME = 5_000_000.0


def day(on: date) -> int:
    return DAYS.index(on)


def flat_closes(n: int = len(DAYS), price: float = 100.0) -> np.ndarray:
    return np.full(n, price)


def breakout_closes() -> np.ndarray:
    """100 to Mon 07-15, Mon 103, Tue-Thu 105, Fri 07-19 108, then 100.

    Built with the task 5 generator (volatility 0): ``Trend(1, r)`` ends at
    previous close x (1 + r) exactly up to float rounding.
    """
    series = generate(
        SeriesSpec(
            start=date(2024, 4, 1),
            seed=181,
            segments=(
                Flat(72, 0.0),  # days 0..71 (weeks 0..14): 100
                Trend(1, 0.03, 0.0),  # Mon 07-15: 103
                Trend(1, 105 / 103 - 1, 0.0),  # Tue 07-16: 105
                Flat(2, 0.0),  # Wed, Thu: 105
                Trend(1, 108 / 105 - 1, 0.0),  # Fri 07-19: 108
                Trend(1, 100 / 108 - 1, 0.0),  # Mon 07-22: 100
                Flat(4, 0.0),  # Tue..Fri: 100
            ),
        )
    )
    assert series.metadata["synthetic"] is True
    closes = np.array([bar.close for bar in series.bars])
    assert closes.shape == (len(DAYS),)
    return closes


def weekly_volumes(overrides: dict[int, float] | None = None) -> dict[int, float]:
    return {w: WEEKLY_VOLUME for w in range(17)} | (overrides or {})


def make_daily(
    closes: dict[str, np.ndarray],
    *,
    days=DAYS,
    volumes: dict[str, dict[int, float]] | None = None,
    snap: str = "synthetic",
) -> Panel:
    """Daily panel over ``days``; volumes[ticker][week] = weekly volume."""
    tickers = tuple(closes)
    c = np.array([np.asarray(closes[t], dtype=float)[: len(days)] for t in tickers])
    c = c.reshape(len(tickers), len(days))
    weeks = [_week_idx(d) for d in days]
    vol = np.zeros(c.shape)
    for row, ticker in enumerate(tickers):
        weekly = weekly_volumes((volumes or {}).get(ticker))
        vol[row] = [weekly[w] / _sessions_in_week(w) for w in weeks]
    return Panel(
        tickers=tickers,
        dates=tuple(days),
        open=c.copy(),
        high=c + 1.0,
        low=c - 1.0,
        close=c.copy(),
        volume=vol,
        quality=np.full(c.shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash=snap,
    )


def _week_idx(on: date) -> int:
    return (on - date(2024, 4, 1)).days // 7


def _sessions_in_week(w: int) -> int:
    return sum(1 for d in DAYS if _week_idx(d) == w)


def panels(closes: dict[str, np.ndarray], *, as_of: date | None = None, **kw):
    """(weekly, daily) with the daily panel cut at ``as_of`` (default: last day)."""
    as_of = as_of or DAYS[-1]
    days = tuple(d for d in DAYS if d <= as_of)
    daily = make_daily(closes, days=days, **kw)
    return resample_weekly(daily, CAL, as_of), daily


def cut(daily: Panel, t: date):
    """Daily panel with dates ``<= t`` and the weekly panel resampled at ``t``."""
    n = sum(1 for d in daily.dates if d <= t)
    short = dataclasses.replace(
        daily,
        dates=daily.dates[:n],
        **{
            f: getattr(daily, f)[:, :n]
            for f in ("open", "high", "low", "close", "volume")
        },
    )
    return resample_weekly(short, CAL, t), short


# --- fakes for the injected protocols -------------------------------------------


def passing_checks(level: float = LEVEL) -> WindowChecks:
    """Hand-built window checks that pass, with resistance ``level``."""
    return WindowChecks(
        base_windows=windows(),
        best_window=best(0),
        prior_impulse=impulse(),
        weekly_atr=2.0,
        resistance=Resistance(level=level, touches=3, meets_minimum=True),
        rising_lows=lows(),
        rs_line=rs_line(),
    )


def no_window_checks() -> WindowChecks:
    """Base windows computed but no window chosen (best column unavailable)."""
    return WindowChecks(base_windows=windows(), best_window=best(UNAVAILABLE))


PASSING_SNAPSHOT = (LEVEL, HH, LL, DURATION)
NO_SNAPSHOT = (np.nan, np.nan, np.nan, UNAVAILABLE)


def fake_ticker_score(ticker, snap, checks) -> TickerScore:
    """``TickerScore`` matching a fake snapshot row and window checks.

    Window: duration, HH and LL of the snapshot, start 0, depth 1 - LL / HH.
    Inputs: resistance, rising lows and RS line of the checks, that depth;
    every other field ``None``. No window when the duration is unavailable.
    """
    _, hh, ll, duration = snap
    if duration == UNAVAILABLE:
        return TickerScore(ticker, None, None, None)
    window = ScoredWindowRef(duration, 0, hh, ll, 1.0 - ll / hh)
    inputs = ScoreInputs(
        resistance=checks.resistance,
        rising_lows=checks.rising_lows,
        rs_line=checks.rs_line,
        base_depth=window.depth,
    )
    return TickerScore(ticker, window, inputs, None)


class FakeWeekSource:
    """``WeeklySnapshotSource`` + ``WindowChecksSource`` + ``WeeklyScoresSource``.

    ``snap(ticker, decision_date)`` -> (resistance, HH, LL, duration);
    ``checks(ticker, decision_date)`` -> ``WindowChecks``;
    ``score(ticker, decision_date)`` -> ``TickerScore`` (default
    ``fake_ticker_score`` of the two). Records calls. ``scores`` returns no
    best-window selection (``best`` ``None``): only ``tickers`` is read.
    """

    def __init__(self, tickers, snap=None, checks=None, score=None):
        self.tickers = tuple(tickers)
        self.snap = snap or (lambda ticker, on: PASSING_SNAPSHOT)
        self.checks = checks or (lambda ticker, on: passing_checks())
        self.score = score or (
            lambda ticker, on: fake_ticker_score(
                ticker, self.snap(ticker, on), self.checks(ticker, on)
            )
        )
        self.snapshot_calls: list[date] = []
        self.checks_calls: list[date] = []
        self.scores_calls: list[date] = []

    def snapshot(self, decision_date):
        self.snapshot_calls.append(decision_date)
        values = [self.snap(t, decision_date) for t in self.tickers]
        return WeeklySnapshot(
            resistance=np.array([v[0] for v in values], dtype=float),
            highest_high=np.array([v[1] for v in values], dtype=float),
            lowest_low=np.array([v[2] for v in values], dtype=float),
            duration_weeks=np.array([v[3] for v in values], dtype=np.int64),
        )

    def window_checks(self, decision_date):
        self.checks_calls.append(decision_date)
        return tuple(self.checks(t, decision_date) for t in self.tickers)

    def scores(self, decision_date):
        self.scores_calls.append(decision_date)
        return PanelScores(
            best=None,
            tickers=tuple(self.score(t, decision_date) for t in self.tickers),
        )


class RecordingOutperformance:
    """``OutperformanceSource``: passing result unless ``fail`` has the call."""

    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls: list[tuple[str, date]] = []

    def get(self, ticker, decision_date):
        self.calls.append((ticker, decision_date))
        return outperformance(passed=(ticker, decision_date) not in self.fail)


class RecordingCorrections:
    """``CorrectionsSource``: passing result unless ``fail`` has the call."""

    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls: list[tuple[str, date]] = []

    def get(self, ticker, decision_date):
        self.calls.append((ticker, decision_date))
        if (ticker, decision_date) in self.fail:
            return corrections(spy=corr_bench("spy", passed=False), passed=False)
        return corrections()
