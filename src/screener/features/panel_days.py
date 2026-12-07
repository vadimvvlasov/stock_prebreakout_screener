"""Decision-day rule shared by the wrappers that read the daily ``Panel``.

Decision day ``d`` = last panel date ``<= decision_date``. A weekend or
holiday decision date uses the previous session. Only days ``0..d`` are used,
so a panel with later sessions gives the same result (no look-ahead).
"""

from __future__ import annotations

import datetime as dt

from screener.data.panel_loader import Panel


def days_until(daily: Panel, decision_date: dt.date) -> int:
    """Number of leading panel dates ``<= decision_date`` (0 before the first)."""
    return sum(1 for day in daily.dates if day <= decision_date)
