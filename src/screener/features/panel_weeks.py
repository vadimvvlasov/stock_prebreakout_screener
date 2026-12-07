"""Decision-week rule shared by the ``WeeklyPanel`` wrappers.

Decision week ``t`` = last panel week with ``week_end <= decision_date``. Only
weeks ``0..t`` are used, so a panel built with a later ``as_of`` gives the
same result (no look-ahead), and a week still in progress on the decision
date is never used.

``weekly_field`` is the shared cut: the first ``n`` weeks of a field with
incomplete ticker-weeks as ``NaN`` (nothing is filled).
"""

from __future__ import annotations

import datetime as dt

import numpy as np

from screener.data.weekly_resampler import WeeklyPanel
from screener.features.base_windows import FloatArray


def weeks_until(weekly: WeeklyPanel, decision_date: dt.date) -> int:
    """Number of leading panel weeks with ``week_end <= decision_date``."""
    return sum(1 for end in weekly.week_end if end <= decision_date)


def weekly_field(weekly: WeeklyPanel, values: np.ndarray, n: int) -> FloatArray:
    """First ``n`` weeks of a field; incomplete ticker-weeks become ``NaN``."""
    field = np.asarray(values[:, :n], dtype=np.float64)
    complete = np.asarray(weekly.complete[:, :n], dtype=bool)
    return np.where(complete, field, np.nan)
