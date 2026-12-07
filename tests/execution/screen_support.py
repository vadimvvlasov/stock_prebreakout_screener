"""Shared builders for the daily scanner tests (#57).

Synthetic data (synthetic=True): panels from ``tests/state_panels.py``
(NYSE sessions 2024-04-01 .. 07-26, closes exact, open = close, high/low =
close +- 1), frozen to a tmp dir with provider name ``synthetic``.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from screener.cli import build_parser, make_screen_registrar, make_screen_run_registrar
from screener.data.classification import (
    ClassificationResult,
    LookupStatus,
    UnavailableReason,
)
from screener.data.gics_etf_mapping import EtfResult, GicsLevel
from screener.data.panel_loader import Panel
from screener.data.snapshot_freeze import SnapshotMetadata, SourceUrl, freeze
from screener.domain.enums import AdjustmentMode
from screener.execution.screen_wiring import EngineSources, ScreenServices
from tests.state_panels import (
    CAL,
    FakeWeekSource,
    RecordingCorrections,
    RecordingOutperformance,
    no_window_checks,
)

SPLIT = AdjustmentMode.SPLIT_ADJUSTED
SECTOR_ETF = "XLK"
NOT_A_CANDIDATE_TICKER = "NNN"


class FakeClassification:
    """Every stock is Software; ETFs and ``missing`` are unknown."""

    def __init__(self, missing=(), etfs=("SPY", SECTOR_ETF)):
        self.missing = set(missing) | set(etfs)

    def as_of(self, ticker, on):
        if ticker in self.missing:
            return ClassificationResult(
                LookupStatus.UNAVAILABLE, reason=UnavailableReason.UNKNOWN_NAME
            )
        return ClassificationResult(
            LookupStatus.AVAILABLE,
            gics_sector="Information Technology",
            gics_industry="Software",
        )


class FakeEtf:
    """Sector ETF XLK; no industry ETF."""

    def lookup(self, level: GicsLevel, name, on):
        if level is GicsLevel.SECTOR:
            return EtfResult(LookupStatus.AVAILABLE, etf_ticker=SECTOR_ETF)
        return EtfResult(
            LookupStatus.UNAVAILABLE, reason=UnavailableReason.NO_INDUSTRY_ETF
        )


def fake_engine(weekly, daily, resolver) -> EngineSources:
    """Hand-built window checks and passing benchmark sources (as the runner tests)."""

    def checks(ticker, on):
        return no_window_checks() if ticker == NOT_A_CANDIDATE_TICKER else None

    from tests.state_panels import NO_SNAPSHOT, PASSING_SNAPSHOT, passing_checks

    return EngineSources(
        week_source=FakeWeekSource(
            weekly.tickers,
            snap=lambda t, on: (
                NO_SNAPSHOT if t == NOT_A_CANDIDATE_TICKER else PASSING_SNAPSHOT
            ),
            checks=lambda t, on: checks(t, on) or passing_checks(),
        ),
        outperformance=RecordingOutperformance(),
        corrections=RecordingCorrections(),
    )


def services(engine=fake_engine, classification=None) -> ScreenServices:
    return ScreenServices(
        classification=classification or FakeClassification(),
        etf=FakeEtf(),
        engine=engine,
    )


def freeze_panel(
    tmp_path: Path,
    daily: Panel,
    modes=(SPLIT,),
    provider: str = "synthetic",
    root: str = "snapshots",
) -> tuple[Path, str]:
    """Freeze the panel; NaN-close bars are left out (no bar that session)."""
    build = tmp_path / "build"
    coverage = []
    index = pd.DatetimeIndex(list(daily.dates))
    for mode in modes:
        (build / "bars" / mode.value).mkdir(parents=True)
    (build / "bar_quality").mkdir(parents=True)
    for row, ticker in enumerate(daily.tickers):
        frame = pd.DataFrame(
            {
                "Open": daily.open[row],
                "High": daily.high[row],
                "Low": daily.low[row],
                "Close": daily.close[row],
                "Volume": daily.volume[row],
            },
            index=index,
        ).dropna(subset=["Close"])
        for mode in modes:
            frame.to_parquet(build / "bars" / mode.value / f"{ticker}.parquet")
        # Synthetic bars: every bar present in the file is marked valid.
        status = pd.Series(["valid"] * len(frame), index=frame.index, dtype="string")
        status.to_frame("status").to_parquet(
            build / "bar_quality" / f"{ticker}.parquet"
        )
        coverage.append(
            {
                "symbol": ticker,
                "first_date": frame.index.min().date().isoformat(),
                "last_date": frame.index.max().date().isoformat(),
                "expected_sessions": len(daily.dates),
                "present_sessions": len(frame),
            }
        )
    report = {"tickers": coverage, "failed_tickers": []}
    (build / "quality_report.json").write_text(json.dumps(report), encoding="utf-8")
    metadata = SnapshotMetadata(
        provider_name=provider,
        provider_version="1.0",
        source_urls=[SourceUrl("https://example.test/a", "2024-07-26T00:00:00+00:00")],
        universe_snapshot_id="u-1",
        adjustment_modes=list(modes),
        calendar_source=CAL.source,
        normalization_version="n-1",
    )
    snap = freeze(
        build,
        tmp_path / root,
        metadata,
        lambda: datetime(2024, 7, 26, tzinfo=UTC),
    )
    return snap.parent, snap.name


def run_cli(argv, svc: ScreenServices):
    """Run ``screen run`` with injected services; returns the exit code."""
    parser = build_parser(
        [make_screen_registrar([make_screen_run_registrar(lambda: svc)])]
    )
    args = parser.parse_args(["screen", *argv])
    return args.handler(args)


AS_OF = date(2024, 7, 22)
