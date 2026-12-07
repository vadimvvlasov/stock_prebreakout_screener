"""Builders of the golden base-detection charts (#54).

Synthetic data (synthetic=True): every chart comes from the task 5 generator
(``_support.synthetic_ohlcv``) with volatility 0, so every bar is exact. The
charts are written once to ``tests/fixtures/golden_base/*.csv`` (run
``uv run python -m tests.golden_base_charts``) and the golden test reads those
files; a second test rebuilds them here and compares, so a fixture can never
drift from its description.

Shape of a chart: one price level per ISO week, weeks 0..55 (Mon 2023-01-09 ..
Fri 2024-02-02), plus the decision Monday 2024-02-05 (week 56). Every session
of a week has open = high = low = close = the level of the week, so a weekly
high, low and close equal the level and all values below are read off the lists.
Days that are not NYSE sessions are left out with ``Missing``.

Stock levels (``STOCK``):

* weeks 0..42, the prior impulse: a 4-week zigzag that rises 12% per cycle.
  Cycle c (weeks 4c..4c+3) has base m_c = 18.4 x 1.12^c and levels
  m_c x (1.00, 1.15, 1.25, 1.05) rounded to 0.01. Peak (x1.25) and valley
  (x1.05) both rise from cycle to cycle, and the price stays above a rising
  30-week average. 13 weeks always add more than 25% to the price, so no
  13-week window of the impulse is a base (depth > 25%).
* weeks 43..55, the base: 13 hand-written levels (``BASE_*``).
* week 56, the decision Monday: one level (``MONDAY_*``).

Benchmark levels (SPY and the sector ETF XLK share one series): 400 flat, a
correction in weeks 10..14 (peak 420 in week 10, trough 340 in week 12), 400
again until week 42, then flat 400 in the base (``flat``) or +10 per week
(``rising``).
"""

from __future__ import annotations

import dataclasses
import sys
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path

from _support.synthetic_ohlcv import (
    Flat,
    Gap,
    Missing,
    Segment,
    Series,
    SeriesSpec,
    Trend,
    generate,
    write_csv,
)

from screener.calendars import NyseCalendar

SYNTHETIC = True
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "golden_base"
START = date(2023, 1, 9)  # Monday of week 0
N_WEEKS = 56  # weeks 0..55 are complete on the decision date
DECISION_DATE = START + timedelta(weeks=N_WEEKS)  # Monday 2024-02-05
BASE_START_WEEK = 43
CYCLE = (1.00, 1.15, 1.25, 1.05)
SEED = 54
DECIMALS = 6  # removes float noise of the generator, values stay exact levels

# Base levels, weeks 43..55 (index k = 0..12), see docs in the expectations.
BASE_CLEAN = (94, 94, 88, 94, 100, 90, 95, 99, 92, 96, 100, 97, 98)
BASE_FALLING_LOWS = (98, 96, 92, 97, 100, 90, 96, 99, 88, 95, 100, 99, 99)
BASE_ONE_TOUCH = (92, 92, 88, 96, 96, 90, 96, 96, 92, 100, 97, 97, 98)


def _with_k2(level: int) -> tuple[int, ...]:
    return BASE_CLEAN[:2] + (level,) + BASE_CLEAN[3:]


@dataclasses.dataclass(frozen=True)
class Chart:
    """Weekly levels of the stock and the benchmark plus the decision Monday."""

    name: str
    base: tuple[int, ...]
    monday: int
    benchmark: str  # "flat" or "rising"


CHARTS: tuple[Chart, ...] = (
    Chart("clean_base", BASE_CLEAN, 99, "flat"),
    Chart("too_deep", _with_k2(70), 99, "flat"),
    Chart("one_resistance_touch", BASE_ONE_TOUCH, 99, "flat"),
    Chart("falling_lows", BASE_FALLING_LOWS, 99, "flat"),
    Chart("rs_deteriorating", BASE_CLEAN, 99, "rising"),
    Chart("price_lower_half", BASE_CLEAN, 90, "flat"),
    Chart("depth_at_limit", _with_k2(75), 99, "flat"),
    Chart("depth_above_limit", _with_k2(74), 99, "flat"),
)
CHART_NAMES = tuple(chart.name for chart in CHARTS)


def benchmark_levels(kind: str) -> list[float]:
    """Weeks 0..55 of the benchmark (see the module docstring)."""
    levels = [400.0] * BASE_START_WEEK
    for week, level in {10: 420, 11: 370, 12: 340, 13: 370}.items():
        levels[week] = float(level)
    if kind == "flat":
        levels += [400.0] * (N_WEEKS - BASE_START_WEEK)
    elif kind == "rising":
        levels += [410.0 + 10 * k for k in range(N_WEEKS - BASE_START_WEEK)]
    else:
        raise ValueError(f"unknown benchmark kind {kind!r}")
    return levels


def stock_levels(chart: Chart) -> list[float]:
    """Weeks 0..56 of the stock: impulse, base, decision Monday."""
    impulse = [
        round(18.4 * 1.12 ** (week // 4) * CYCLE[week % 4], 2)
        for week in range(BASE_START_WEEK)
    ]
    return [*impulse, *map(float, chart.base), float(chart.monday)]


def _segments(levels: Sequence[float], calendar: NyseCalendar) -> list[Segment]:
    """One level per ISO week (the last item is the Monday of week 56)."""
    segments: list[Segment] = []
    prev = 100.0  # the generator's base price
    day, last = START, START + timedelta(weeks=len(levels) - 1)
    while day <= last:
        if day.weekday() < 5:
            if not calendar.is_session(day):
                segments.append(Missing(1))
            elif day.weekday() == 0 or _first_session_of_week(day, calendar):
                level = levels[(day - START).days // 7]
                move = level / prev - 1
                segments += [Gap(move), Trend(1, move, 0.0)]
                prev = level
            else:
                segments.append(Flat(1, 0.0))
        day += timedelta(days=1)
    return segments


def _first_session_of_week(day: date, calendar: NyseCalendar) -> bool:
    monday = day - timedelta(days=day.weekday())
    return not any(
        calendar.is_session(monday + timedelta(days=i)) for i in range(day.weekday())
    )


def build_series(levels: Sequence[float]) -> Series:
    """Generator series for the levels, rounded to ``DECIMALS``."""
    spec = SeriesSpec(START, SEED, tuple(_segments(levels, NyseCalendar())))
    series = generate(spec)
    bars = tuple(
        dataclasses.replace(
            bar,
            open=round(bar.open, DECIMALS),
            high=round(bar.high, DECIMALS),
            low=round(bar.low, DECIMALS),
            close=round(bar.close, DECIMALS),
        )
        for bar in series.bars
    )
    return Series(bars, series.metadata)


def benchmark_series(kind: str) -> Series:
    levels = benchmark_levels(kind)
    return build_series([*levels, levels[-1]])


def stock_series(chart: Chart) -> Series:
    return build_series(stock_levels(chart))


def fixture_files() -> dict[str, Series]:
    """File name -> series for every CSV in ``FIXTURE_DIR``."""
    files = {f"{chart.name}.csv": stock_series(chart) for chart in CHARTS}
    for kind in ("flat", "rising"):
        files[f"benchmark_{kind}.csv"] = benchmark_series(kind)
    return files


def write_fixtures(target: Path = FIXTURE_DIR) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for name, series in fixture_files().items():
        write_csv(series, target / name)


if __name__ == "__main__":
    write_fixtures(Path(sys.argv[1]) if len(sys.argv) > 1 else FIXTURE_DIR)
