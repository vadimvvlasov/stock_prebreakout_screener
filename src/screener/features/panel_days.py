"""Decision-day rule shared by the wrappers that read the daily ``Panel``.

Decision day ``d`` = last panel date ``<= decision_date``. A weekend or
holiday decision date uses the previous session. Only days ``0..d`` are used,
so a panel with later sessions gives the same result (no look-ahead).

``daily_field`` picks the rows of given tickers out of a daily field, so the
wrappers can align daily values to the weekly-panel ticker order.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

import numpy as np

from screener.data.panel_loader import Panel
from screener.features.base_windows import FloatArray


def days_until(daily: Panel, decision_date: dt.date) -> int:
    """Number of leading panel dates ``<= decision_date`` (0 before the first)."""
    return sum(1 for day in daily.dates if day <= decision_date)


def daily_field(daily: Panel, tickers: Sequence[str], values: np.ndarray) -> FloatArray:
    """``values`` shaped ``(len(tickers), days)``, rows in ``tickers`` order; a copy."""
    rows = [daily.tickers.index(t) for t in tickers]
    field = np.asarray(values, dtype=np.float64)
    return field[rows, :].reshape(len(rows), len(daily.dates))
