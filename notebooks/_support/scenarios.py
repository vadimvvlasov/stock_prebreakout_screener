"""Historical candidate scenarios: days on which a demo ticker was a candidate.

On current data the demo tickers are often not candidates, so notebooks 07 and
08 offer past days on which one was. The days are found by replaying the
screener on real data (``scan``), never invented, and are stored in
``historical_scenarios.csv`` next to this module. Regenerate the file with
``scripts/scan_notebook_scenarios.py`` after the data or the rules change.
"""

from __future__ import annotations

import csv
import datetime as dt
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from _support.pipeline import ScreenerRun, run_screener

SCENARIOS_CSV = Path(__file__).with_name("historical_scenarios.csv")
HISTORY_YEARS = 6  # history read before the as-of day, as in notebooks 07 and 08
FIELDS = ("ticker", "as_of", "state", "score", "base_weeks")


@dataclass(frozen=True)
class Scenario:
    """One replayed screen: ticker, decision day and what the screener said."""

    ticker: str
    as_of: dt.date
    state: str
    score: float | None
    base_weeks: int | None

    @property
    def is_candidate(self) -> bool:
        return self.state != "Not a candidate"

    @property
    def label(self) -> str:
        score = "" if self.score is None else f", score {self.score:.1f}"
        return f"{self.ticker} on {self.as_of:%Y-%m-%d}: {self.state}{score}"


def _window(frame: pd.DataFrame, as_of: dt.date, years: int) -> pd.DataFrame:
    """Bars from ``years`` before ``as_of`` up to it, attrs preserved."""
    start = as_of - dt.timedelta(days=round(years * 365.25))
    index = pd.DatetimeIndex(frame.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    day = index.normalize()
    out = frame[(day >= pd.Timestamp(start)) & (day <= pd.Timestamp(as_of))]
    out.attrs = dict(frame.attrs)
    return out


def screen_as_of(
    ticker: str,
    daily: pd.DataFrame,
    benchmarks: Mapping[str, pd.DataFrame | None],
    as_of: dt.date,
    years: int = HISTORY_YEARS,
) -> ScreenerRun:
    """The screener run that a notebook shows for ``as_of``."""
    trimmed = {
        name: None if frame is None else _window(frame, as_of, years)
        for name, frame in benchmarks.items()
    }
    return run_screener(ticker, _window(daily, as_of, years), trimmed, as_of=as_of)


def to_scenario(run: ScreenerRun, as_of: dt.date) -> Scenario:
    return Scenario(
        ticker=run.ticker,
        as_of=as_of,
        state=run.state_label,
        score=None if run.score is None else round(float(run.score.total), 1),
        base_weeks=None if run.best is None else run.best.weeks,
    )


def scan(
    ticker: str,
    daily: pd.DataFrame,
    benchmarks: Mapping[str, pd.DataFrame | None],
    days: Iterable[dt.date],
) -> Iterator[Scenario]:
    """Replay the screener on each day; yields every result, candidate or not."""
    for day in days:
        yield to_scenario(screen_as_of(ticker, daily, benchmarks, day), day)


def write_scenarios(scenarios: Iterable[Scenario], path: Path = SCENARIOS_CSV) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FIELDS)
        for s in scenarios:
            writer.writerow(
                [
                    s.ticker,
                    s.as_of.isoformat(),
                    s.state,
                    "" if s.score is None else f"{s.score:.1f}",
                    "" if s.base_weeks is None else s.base_weeks,
                ]
            )


def load_scenarios(path: Path = SCENARIOS_CSV) -> tuple[Scenario, ...]:
    """Stored scenarios, oldest first; empty when the file is missing."""
    if not path.exists():
        return ()
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    scenarios = (
        Scenario(
            ticker=row["ticker"],
            as_of=dt.date.fromisoformat(row["as_of"]),
            state=row["state"],
            score=float(row["score"]) if row["score"] else None,
            base_weeks=int(row["base_weeks"]) if row["base_weeks"] else None,
        )
        for row in rows
    )
    return tuple(sorted(scenarios, key=lambda s: (s.as_of, s.ticker)))
