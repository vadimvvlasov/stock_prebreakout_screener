"""Report assembly shared by the build directory and the quality-report command.

Runs the jump check on raw bars and hands the results to
``QualityReportBuilder``. Pure: no reads, no writes, no clock of its own.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import pandas as pd

from screener.calendars.protocol import TradingCalendar
from screener.data.bar_quality import BarQualityResult
from screener.data.jump_check import JumpChecker
from screener.data.quality_report import Clock, QualityReportBuilder, TickerQuality


class ReportAssembler:
    def __init__(self, jump_checker: JumpChecker | None = None) -> None:
        self._jumps = jump_checker or JumpChecker()

    def assemble(
        self,
        calendar: TradingCalendar,
        clock: Clock,
        start: date,
        end: date,
        raw: Mapping[str, pd.DataFrame],
        results: Mapping[str, BarQualityResult],
        actions: pd.DataFrame,
        symbols: Sequence[str],
        lines: Sequence[str],
    ) -> dict[str, Any]:
        tickers = [
            TickerQuality(s, results[s], self._jumps.check(s, f, actions))
            for s, f in raw.items()
        ]
        builder = QualityReportBuilder(calendar, clock)
        return builder.build(start, end, tickers, lines, symbols)
