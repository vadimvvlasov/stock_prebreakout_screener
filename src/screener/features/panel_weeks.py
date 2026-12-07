"""Decision-week rule shared by the ``WeeklyPanel`` wrappers.

Decision week ``t`` = last panel week with ``week_end <= decision_date``. Only
weeks ``0..t`` are used, so a panel built with a later ``as_of`` gives the
same result (no look-ahead), and a week still in progress on the decision
date is never used.
"""

from __future__ import annotations

import datetime as dt

from screener.data.weekly_resampler import WeeklyPanel


def weeks_until(weekly: WeeklyPanel, decision_date: dt.date) -> int:
    """Number of leading panel weeks with ``week_end <= decision_date``."""
    return sum(1 for end in weekly.week_end if end <= decision_date)
