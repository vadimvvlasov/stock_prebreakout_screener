"""Benchmark resolver: stock ticker + date -> SPY, sector ETF and industry ETF.

For one ticker and one date it returns, for each benchmark name (``spy``,
``sector``, ``industry``), the ETF ticker to compare against, or ``None`` with
the reason why there is none:

- ``spy`` is a fixed ticker (default ``"SPY"``), never taken from the mapping.
- ``sector`` and ``industry`` come from the classification valid on the date
  and the GICS-ETF mapping valid on the date (ADR-003). A missing
  classification makes both unavailable with the classification's reason; a
  mapping miss gives the mapping's reason (``no_industry_etf``,
  ``unknown_name``, ``not_valid_on_date``). No fallback from industry to sector.

The lookups are injected (any object with the ``as_of`` / ``lookup`` method).
The resolver reads no files and no clock, and knows nothing about the checks
that use its result (RS line, benchmark outperformance).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from screener.data.classification import ClassificationResult, LookupStatus
from screener.data.gics_etf_mapping import EtfResult, GicsLevel

SPY = "spy"
SECTOR = "sector"
INDUSTRY = "industry"
BENCHMARK_NAMES = (SPY, SECTOR, INDUSTRY)
DEFAULT_SPY_TICKER = "SPY"


class ReasonSource(StrEnum):
    """Where an ``unavailable`` reason comes from."""

    CLASSIFICATION = "classification"
    MAPPING = "mapping"
    PANEL = "panel"  # set by consumers that find the ETF missing from their data


class ClassificationSource(Protocol):
    def as_of(self, ticker: str, on: dt.date) -> ClassificationResult: ...


class EtfSource(Protocol):
    def lookup(self, level: GicsLevel, name: str, on: dt.date) -> EtfResult: ...


@dataclass(frozen=True)
class ResolvedBenchmark:
    """One benchmark: the ETF ticker, or ``None`` with the reason."""

    name: str
    etf_ticker: str | None
    reason: str | None = None
    reason_source: ReasonSource | None = None

    @property
    def available(self) -> bool:
        return self.reason is None


@dataclass(frozen=True)
class BenchmarkResolution:
    """Benchmarks of one ticker on one date, keyed by benchmark name."""

    ticker: str
    on: dt.date
    benchmarks: Mapping[str, ResolvedBenchmark]


class BenchmarkResolver:
    """Resolves SPY, sector and industry ETF for a ticker as of a date."""

    def __init__(
        self,
        classification: ClassificationSource,
        etf_lookup: EtfSource,
        spy_ticker: str = DEFAULT_SPY_TICKER,
    ) -> None:
        self._classification = classification
        self._etf_lookup = etf_lookup
        self._spy_ticker = spy_ticker

    def resolve(self, ticker: str, on: dt.date) -> BenchmarkResolution:
        spy = ResolvedBenchmark(SPY, self._spy_ticker)
        found = self._classification.as_of(ticker, on)
        if found.status is not LookupStatus.AVAILABLE:
            reason = _value(found.reason)
            sector, industry = (
                ResolvedBenchmark(name, None, reason, ReasonSource.CLASSIFICATION)
                for name in (SECTOR, INDUSTRY)
            )
        else:
            sector = self._etf(SECTOR, GicsLevel.SECTOR, found.gics_sector, on)
            industry = self._etf(INDUSTRY, GicsLevel.INDUSTRY, found.gics_industry, on)
        return BenchmarkResolution(
            ticker, on, {SPY: spy, SECTOR: sector, INDUSTRY: industry}
        )

    def _etf(
        self, name: str, level: GicsLevel, gics_name: str | None, on: dt.date
    ) -> ResolvedBenchmark:
        if not gics_name:
            return ResolvedBenchmark(
                name, None, "unknown_name", ReasonSource.CLASSIFICATION
            )
        result = self._etf_lookup.lookup(level, gics_name, on)
        if result.status is LookupStatus.AVAILABLE and result.etf_ticker:
            return ResolvedBenchmark(name, result.etf_ticker)
        return ResolvedBenchmark(
            name, None, _value(result.reason), ReasonSource.MAPPING
        )


def _value(reason: object) -> str:
    """Reason as a plain string; a miss without a reason is still a miss."""
    return str(reason) if reason is not None else "unavailable"
