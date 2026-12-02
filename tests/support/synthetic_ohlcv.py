"""Deterministic synthetic daily OHLCV series for tests.

Three separate responsibilities:
- description: ``Trend``, ``Flat``, ``Gap``, ``Missing`` and ``SeriesSpec``
- generation: ``generate``
- writing: ``write_csv``

Sessions are Mon-Fri with no holidays (a real calendar is a separate task).
Every series is marked ``synthetic=True``; there is no switch to turn it off.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any

BASE_PRICE = 100.0
REPO_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CSV_MARKER = "# synthetic=True"
CSV_HEADER = "date,open,high,low,close,volume"


def _check_int(name: str, value: Any, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an int >= {minimum}, got {value!r}")


def _check_number(name: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, got {value!r}")  # noqa: TRY004 (spec requires ValueError)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")


def _check_volatility(value: Any) -> None:
    _check_number("volatility", value)
    if value < 0:
        raise ValueError(f"volatility must be >= 0, got {value!r}")


def _check_fraction(name: str, value: Any) -> None:
    _check_number(name, value)
    if value <= -1:
        raise ValueError(f"{name} must be > -1 (-100%), got {value!r}")


@dataclass(frozen=True)
class Trend:
    """``length`` sessions ending at previous close x (1 + total_return)."""

    length: int
    total_return: float
    volatility: float

    def __post_init__(self) -> None:
        _check_int("length", self.length, 1)
        _check_fraction("total_return", self.total_return)
        _check_volatility(self.volatility)


@dataclass(frozen=True)
class Flat:
    """``length`` sessions with closes within +-volatility of the start close."""

    length: int
    volatility: float

    def __post_init__(self) -> None:
        _check_int("length", self.length, 1)
        _check_volatility(self.volatility)
        if self.volatility >= 1:
            raise ValueError(f"flat volatility must be < 1, got {self.volatility!r}")


@dataclass(frozen=True)
class Gap:
    """Price gap applied to the open of the next bar produced."""

    fraction: float

    def __post_init__(self) -> None:
        _check_fraction("fraction", self.fraction)


@dataclass(frozen=True)
class Missing:
    """``length`` sessions with no bars."""

    length: int

    def __post_init__(self) -> None:
        _check_int("length", self.length, 1)


Segment = Trend | Flat | Gap | Missing
_KINDS = {"trend": Trend, "flat": Flat, "gap": Gap, "missing": Missing}
_NAMES = {cls: name for name, cls in _KINDS.items()}


@dataclass(frozen=True)
class SeriesSpec:
    """Declarative description of a series. Start date and seed are required."""

    start: date
    seed: int
    segments: tuple[Segment, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.start, date):
            raise ValueError(f"start must be a date, got {self.start!r}")  # noqa: TRY004 (spec requires ValueError)
        _check_int_seed(self.seed)
        segments = tuple(self.segments)
        if not segments:
            raise ValueError("segments must not be empty")
        for segment in segments:
            if type(segment) not in _NAMES:
                raise ValueError(f"unknown segment kind: {segment!r}")
        object.__setattr__(self, "segments", segments)

    def to_description(self) -> tuple[dict[str, Any], ...]:
        """Plain-data form of the segments (kind plus fields)."""
        return tuple({"kind": _NAMES[type(s)], **s.__dict__} for s in self.segments)


def _check_int_seed(seed: Any) -> None:
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an int, got {seed!r}")  # noqa: TRY004 (spec requires ValueError)


def spec_from_metadata(metadata: Mapping[str, Any]) -> SeriesSpec:
    """Rebuild the description that produced a series."""
    segments = []
    for item in metadata["description"]:
        fields = dict(item)
        kind = fields.pop("kind")
        if kind not in _KINDS:
            raise ValueError(f"unknown segment kind: {kind!r}")
        segments.append(_KINDS[kind](**fields))
    return SeriesSpec(metadata["start"], metadata["seed"], tuple(segments))


@dataclass(frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass(frozen=True)
class Series:
    bars: tuple[Bar, ...]
    metadata: Mapping[str, Any]


class _Sessions:
    """Mon-Fri session dates starting at or after ``start``."""

    def __init__(self, start: date) -> None:
        self._next = self._skip_weekend(start)

    @staticmethod
    def _skip_weekend(day: date) -> date:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        return day

    def take(self) -> date:
        day = self._next
        self._next = self._skip_weekend(day + timedelta(days=1))
        return day

    def skip(self, count: int) -> None:
        for _ in range(count):
            self.take()


def _closes(
    segment: Trend | Flat, start_close: float, rng: random.Random
) -> list[float]:
    n = segment.length
    if isinstance(segment, Flat):
        return [
            start_close * (1 + segment.volatility * rng.uniform(-1, 1))
            for _ in range(n)
        ]
    # Brownian bridge in log space: the last close hits start x (1 + r) exactly.
    noise = [rng.gauss(0, segment.volatility) for _ in range(n)]
    cumulative, total = [], 0.0
    for value in noise:
        total += value
        cumulative.append(total)
    drift = math.log1p(segment.total_return)
    closes = [
        start_close
        * math.exp(drift * (i + 1) / n + cumulative[i] - (i + 1) / n * total)
        for i in range(n)
    ]
    closes[-1] = start_close * (1 + segment.total_return)
    return closes


def generate(spec: SeriesSpec) -> Series:
    """Build the series. Bars are produced strictly left to right from one
    seeded generator, so appending a segment never changes earlier bars."""
    rng = random.Random(spec.seed)
    sessions = _Sessions(spec.start)
    bars: list[Bar] = []
    prev_close = BASE_PRICE
    pending_gap = 0.0
    for segment in spec.segments:
        if isinstance(segment, Gap):
            pending_gap = (1 + pending_gap) * (1 + segment.fraction) - 1
            continue
        if isinstance(segment, Missing):
            sessions.skip(segment.length)
            continue
        wick_scale = min(segment.volatility, 0.5)
        segment_start = prev_close
        for close in _closes(segment, segment_start, rng):
            open_ = prev_close * (1 + pending_gap)
            pending_gap = 0.0
            high = max(open_, close) * (1 + wick_scale * rng.random())
            low = min(open_, close) * (1 - wick_scale * rng.random())
            volume = rng.randint(900_000, 1_100_000)
            bars.append(Bar(sessions.take(), open_, high, low, close, volume))
            prev_close = close
    metadata = MappingProxyType(
        {
            "synthetic": True,
            "seed": spec.seed,
            "start": spec.start,
            "description": spec.to_description(),
        }
    )
    return Series(tuple(bars), metadata)


def _is_protected(path: Path) -> bool:
    resolved = path.resolve()
    data_dir = REPO_DATA_DIR.resolve()
    return resolved == data_dir or data_dir in resolved.parents


def write_csv(series: Series, path: str | Path) -> None:
    """Write ``series`` as CSV, refusing any path that resolves into repo ``data/``."""
    target = Path(path)
    if _is_protected(target):
        raise ValueError(f"refusing to write synthetic data under {REPO_DATA_DIR}")
    lines: Sequence[str] = [
        CSV_MARKER,
        CSV_HEADER,
        *(
            f"{b.date.isoformat()},{b.open!r},{b.high!r},{b.low!r},{b.close!r},{b.volume}"
            for b in series.bars
        ),
    ]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
