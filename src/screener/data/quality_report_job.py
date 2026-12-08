"""Standalone quality report (#111): raw fetches to ``quality_report.json``.

Reads the fetch log, the corporate-actions store and the raw file of every
symbol whose latest log line is ``ok``, runs the bar-quality and jump checks
on the raw bars and returns the report from ``QualityReportBuilder``. The same
checks and assembly as ``build_directory``; nothing is adjusted or filled and
nothing is written here. Calendar and clock are injected.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from screener.calendars.protocol import TradingCalendar
from screener.data.bar_quality import BarQualityChecker
from screener.data.build_directory import (
    BuildDirectoryError,
    FetchLogIndex,
    RawBarsReader,
)
from screener.data.corporate_actions import CorporateActionsStore
from screener.data.jump_check import JumpChecker
from screener.data.panel_loader import BarsFormatError
from screener.data.quality_report import Clock
from screener.data.quality_report_assembly import ReportAssembler


class QualityReportJobError(ValueError):
    pass


@dataclass(frozen=True)
class QualityReportInputs:
    fetch_log_path: Path
    actions_path: Path
    calendar: TradingCalendar
    start: date
    end: date
    clock: Clock


class QualityReportJob:
    def __init__(
        self,
        reader: RawBarsReader | None = None,
        jump_checker: JumpChecker | None = None,
    ) -> None:
        self._reader = reader or RawBarsReader()
        self._assembler = ReportAssembler(jump_checker)

    def run(self, inputs: QualityReportInputs) -> dict[str, Any]:
        for label, path in (
            ("fetch log", inputs.fetch_log_path),
            ("corporate-actions store", inputs.actions_path),
        ):
            if not path.is_file():
                raise QualityReportJobError(f"{label} {path} is missing")
        log_bytes = inputs.fetch_log_path.read_bytes()
        lines = log_bytes.decode("utf-8", errors="replace").split("\n")
        index = FetchLogIndex(lines)
        symbols = index.ok_symbols()
        if not symbols:
            raise QualityReportJobError(
                f"fetch log {inputs.fetch_log_path} has no symbol with status ok"
            )
        actions = CorporateActionsStore(inputs.actions_path).read()
        try:
            raw = self._read_raw(symbols, index)
        except (BuildDirectoryError, BarsFormatError) as error:
            raise QualityReportJobError(str(error)) from error
        checker = BarQualityChecker(inputs.calendar)
        results = {s: checker.check(f) for s, f in raw.items()}
        return self._assembler.assemble(
            inputs.calendar,
            inputs.clock,
            inputs.start,
            inputs.end,
            raw,
            results,
            actions,
            symbols,
            lines,
        )

    def _read_raw(
        self, symbols: list[str], index: FetchLogIndex
    ) -> dict[str, pd.DataFrame]:
        raw: dict[str, pd.DataFrame] = {}
        for symbol in symbols:
            path = index.raw_path(symbol)
            if path is not None:
                raw[symbol] = self._reader.read(symbol, path)
        return raw
