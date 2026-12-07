"""No-look-ahead test of the screener entry point (task #53, after #181).

Synthetic data (synthetic=True): ``tests.state_panels`` breakout panel.
"""

import dataclasses
from datetime import date

import numpy as np
import pytest

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import resample_weekly
from screener.filters.candidate_state_panel import candidate_states_from_panel
from tests.lookahead import assert_no_lookahead
from tests.state_panels import (
    CAL,
    DAYS,
    FakeWeekSource,
    breakout_closes,
    cut,
    flat_closes,
    make_daily,
)

SYNTHETIC = True
VOLUMES = {"AAA": {15: 10_000_000.0}}


def daily_panel() -> Panel:
    return make_daily({"AAA": breakout_closes(), "BBB": flat_closes()}, volumes=VOLUMES)


def compute(daily: Panel):
    weekly = resample_weekly(daily, CAL, daily.dates[-1])
    return candidate_states_from_panel(weekly, daily, FakeWeekSource(weekly.tickers))


def truncate(daily: Panel, t: date) -> Panel:
    return cut(daily, t)[1]


def scramble(daily: Panel, t: date, rng: np.random.Generator) -> Panel:
    """Daily bars after t replaced by seeded random ones, high >= low >= 0."""
    n = sum(1 for d in daily.dates if d <= t)
    shape = daily.close[:, n:].shape
    low = rng.uniform(0.0, 150.0, size=shape)
    high = low + rng.uniform(0.0, 100.0, size=shape)
    fields = {}
    for name, tail in (
        ("open", low),
        ("high", high),
        ("low", low),
        ("close", high),
        ("volume", rng.uniform(0.0, 2e7, size=shape)),
    ):
        values = getattr(daily, name).copy()
        values[:, n:] = tail
        fields[name] = values
    return dataclasses.replace(daily, **fields)


def at_t(out, t: date):
    i = out.dates.index(t)
    return (
        out.states.state[:, i].tolist(),
        out.scores.total[:, i],
        out.mandatory.passed[:, i],
    )


# Mon 04-01 first session; Fri 06-14 before the breakout; Wed 07-17 watch;
# Fri 07-19 confirmation day; Fri 07-26 last session.
@pytest.mark.parametrize(
    "t",
    [
        DAYS[0],
        date(2024, 4, 26),
        date(2024, 6, 14),
        date(2024, 7, 15),
        date(2024, 7, 17),
        date(2024, 7, 19),
        DAYS[-1],
    ],
)
def test_candidate_state_and_score_at_t_ignore_later_data(t):
    assert_no_lookahead(
        compute,
        daily_panel(),
        t,
        extract=at_t,
        truncate=truncate,
        scramble=scramble,
    )
