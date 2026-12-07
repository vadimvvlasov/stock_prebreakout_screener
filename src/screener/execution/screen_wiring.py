"""Wiring of the daily scanner (#57): lookups, benchmark resolver, engine sources.

The scanner runs the engine of the backtest: ``candidate_states_from_panel``
with ``ScoredWeekSource``, ``PanelOutperformanceSource`` and
``PanelCorrectionsSource`` (``default_engine``). Everything it depends on is
injected through ``ScreenServices``, behind the ``ClassificationSource`` and
``EtfSource`` protocols and the ``EngineFactory`` callable, so a test or a later
task (#129 classification from data, #128 industry ETF rows) replaces one part
without touching the scan service or the CLI.

``default_services`` has no classification and no ETF mapping (#127 is not
done): every ticker's sector and industry benchmarks are unavailable, so every
ticker ends ``not_candidate``. That is the honest result, not a failure.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from screener.data.classification import ClassificationLookup
from screener.data.classification import empty_table as empty_classification
from screener.data.gics_etf_mapping import EtfLookup
from screener.data.gics_etf_mapping import empty_table as empty_mapping
from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.features.benchmark_corrections_panel import PanelCorrectionsSource
from screener.features.benchmark_outperformance_panel import (
    PanelOutperformanceSource,
)
from screener.features.benchmark_resolver import (
    BenchmarkResolution,
    BenchmarkResolver,
    ClassificationSource,
    EtfSource,
)
from screener.features.relative_strength_line_panel import BenchmarkResolving
from screener.features.score_panel import CorrectionsSource, OutperformanceSource
from screener.filters.candidate_state_panel import WeeklyCandidateSource
from screener.filters.mandatory_panel import ScoredWeekSource

RULE_VERSION = "rules-v1"  # ADR-014..019 rule set; bump when a rule changes


@dataclass(frozen=True)
class Listing:
    name: str | None = None
    exchange: str | None = None


class ListingSource(Protocol):
    def listing(self, ticker: str) -> Listing: ...


class NoListings:
    """No name or exchange known (universe snapshot not wired yet)."""

    def listing(self, ticker: str) -> Listing:
        return Listing()


@dataclass(frozen=True)
class EngineSources:
    """The three sources ``candidate_states_from_panel`` needs."""

    week_source: WeeklyCandidateSource
    outperformance: OutperformanceSource
    corrections: CorrectionsSource


EngineFactory = Callable[[WeeklyPanel, Panel, BenchmarkResolving], EngineSources]


class MemoResolver:
    """Remembers the answers of a resolver: same answer, fewer table scans."""

    def __init__(self, inner: BenchmarkResolving) -> None:
        self._inner = inner
        self._answers: dict[tuple[str, dt.date], BenchmarkResolution] = {}

    def resolve(self, ticker: str, on: dt.date) -> BenchmarkResolution:
        key = (ticker, on)
        if key not in self._answers:
            self._answers[key] = self._inner.resolve(ticker, on)
        return self._answers[key]


def default_engine(
    weekly: WeeklyPanel, daily: Panel, resolver: BenchmarkResolving
) -> EngineSources:
    """The engine the backtest uses (``run_backtest`` callers)."""
    outperformance = PanelOutperformanceSource(daily, resolver)
    corrections = PanelCorrectionsSource(weekly, resolver)
    return EngineSources(
        week_source=ScoredWeekSource(
            weekly,
            daily,
            resolver,
            outperformance=outperformance,
            corrections=corrections,
        ),
        outperformance=outperformance,
        corrections=corrections,
    )


@dataclass(frozen=True)
class ScreenServices:
    classification: ClassificationSource
    etf: EtfSource
    engine: EngineFactory = default_engine
    listings: ListingSource = field(default_factory=NoListings)

    def resolver(self) -> BenchmarkResolver:
        return BenchmarkResolver(self.classification, self.etf)


def default_services() -> ScreenServices:
    return ScreenServices(
        classification=ClassificationLookup(empty_classification()),
        etf=EtfLookup(empty_mapping()),
    )
