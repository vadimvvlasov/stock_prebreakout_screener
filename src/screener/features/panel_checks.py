"""Caller checks shared by the wrappers that read a weekly and a daily panel.

Both panels must be ``split_adjusted``, come from the same snapshot
(``snapshot_hash``) and every weekly-panel ticker must be in the daily panel.
A failed check raises ``ValueError``.
"""

from __future__ import annotations

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode

REQUIRED_MODE = AdjustmentMode.SPLIT_ADJUSTED


def check_panels(weekly: WeeklyPanel, daily: Panel) -> None:
    """Raise ``ValueError`` when the two panels cannot be read together."""
    for name, mode in (("weekly", weekly.mode), ("daily", daily.mode)):
        if mode != REQUIRED_MODE:
            raise ValueError(
                f"{name} panel mode must be {REQUIRED_MODE.value}, got {mode}"
            )
    if weekly.snapshot_hash != daily.snapshot_hash:
        raise ValueError(
            "weekly and daily panels come from different snapshots: "
            f"{weekly.snapshot_hash!r} != {daily.snapshot_hash!r}"
        )
    missing = [t for t in weekly.tickers if t not in daily.tickers]
    if missing:
        raise ValueError(
            f"weekly-panel tickers missing from the daily panel: {missing}"
        )
